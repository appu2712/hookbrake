"""Windows path semantics, exercised on any platform by giving the resolver a Windows view.

The Windows leg ran only on a runner, so a path bug there waited for a queue. These tests patch the resolver's view of
the platform with ntpath, which is the same trick the macOS cases use with a patched realpath: the shapes are checked
here, and the runner then confirms the whole hook end to end.

What went wrong on windows-latest before this: a POSIX-style absolute path was resolved with os.path, which on Windows
turns `/etc/passwd` into `D:\\etc\\passwd`. Every system-root and protected-path comparison then missed, so `rm -rf
/usr/*` and a delete through a symlink to a protected path were allowed.
"""
from __future__ import annotations

import ntpath
import os
import posixpath
import unittest
from unittest import mock

from hookbrake.syntax import resolve as R


class _WindowsOS:
    """The bits of `os` the resolver reads, seen from Windows."""

    name = "nt"
    sep = "\\"
    path = ntpath

    @staticmethod
    def getcwd() -> str:
        return "C:\\proj"

    @staticmethod
    def realpath(value: str) -> str:
        return ntpath.normpath(value)


def _as_windows(fn, *args, **kwargs):
    with mock.patch.object(R, "os", _WindowsOS()):
        return fn(*args, **kwargs)


class TestWindowsPathShape(unittest.TestCase):
    def test_a_posix_system_path_stays_posix_on_windows(self):
        self.assertEqual(_as_windows(R.canonical, "/etc/./nginx/../passwd", "C:\\proj"), "/etc/passwd")
        self.assertEqual(_as_windows(R.canonical, "/etc//passwd", "C:\\proj"), "/etc/passwd")

    def test_a_drive_path_is_normalised_with_ntpath(self):
        got = _as_windows(R.canonical, "C:\\x\\..\\y", "C:\\proj")
        self.assertEqual(got, ntpath.normcase(ntpath.normpath("C:\\y")))

    def test_a_relative_word_joins_the_windows_cwd(self):
        got = _as_windows(R.canonical, "sub/file.txt", "C:\\proj")
        self.assertEqual(got, "C:/proj/sub/file.txt")

    def test_a_system_root_still_matches_on_windows(self):
        from hookbrake.syntax.rules import _is_system_root
        resolved = _as_windows(R.resolve_word, R.Word([R.Word.__mro__[0] and __import__("hookbrake.syntax.lexer",
                                                                                          fromlist=["Word"]).Part(
            "lit", "/usr")], "/usr"), "C:\\proj")
        self.assertTrue(_is_system_root(resolved))


class TestWindowsDeleteRules(unittest.TestCase):
    def _evaluate(self, command: str, cwd: str = "C:\\proj"):
        from hookbrake.syntax.parse import parse_posix
        from hookbrake.syntax.rules import evaluate, worst
        return _as_windows(lambda: worst(evaluate(parse_posix(command), cwd, (), "posix")))

    def test_a_system_glob_delete_is_denied_on_windows(self):
        finding = self._evaluate("rm -rf /usr/*")
        self.assertIsNotNone(finding, "rm -rf /usr/* produced no finding under Windows semantics")
        self.assertEqual(finding.verdict, "deny")

    def test_deleting_the_working_directory_glob_is_denied_on_windows(self):
        finding = self._evaluate("rm -fr *")
        self.assertIsNotNone(finding, "rm -fr * in the working directory produced no finding under Windows semantics")
        self.assertEqual(finding.verdict, "deny")

    def test_an_ordinary_delete_still_allows_on_windows(self):
        finding = self._evaluate("rm -rf build")
        self.assertTrue(finding is None or finding.verdict != "deny", finding)


class TestWindowsStateContention(unittest.TestCase):
    """A file held by another process is retried, not raised.

    On windows-latest, `test_eight_processes_no_denials_no_exceptions` failed with
    `PermissionError: [WinError 32] The process cannot access the file because it is being used by another process`
    on state.db. That is the same contention SQLite calls a busy database, and it gets the same bounded retry.
    """

    def test_a_winerror_32_is_retried_then_succeeds(self):
        from hookbrake import state as S

        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError(
                    "[WinError 32] The process cannot access the file because it is being used by another process: "
                    "'C:\\\\Users\\\\runneradmin\\\\AppData\\\\Local\\\\Temp\\\\hb\\\\state.db'")
            return "ok"

        store = object.__new__(S.StateStore)
        store._repairing = False
        self.assertEqual(store._run_with_retry(flaky), "ok")
        self.assertEqual(calls["n"], 3)

    def test_a_real_error_is_not_retried(self):
        from hookbrake import state as S

        calls = {"n": 0}

        def broken():
            calls["n"] += 1
            raise ValueError("this is not a lock")

        store = object.__new__(S.StateStore)
        store._repairing = False
        with self.assertRaises(ValueError):
            store._run_with_retry(broken)
        self.assertEqual(calls["n"], 1)
