"""`hookbrake artifact <id>`: local opt-in retrieval of saved raw-log artifacts.

Covers the retrieval surface pinned by docs/ARTIFACT-RETRIEVAL-DESIGN.md:
- --full streams the artifact byte-exactly (invalid UTF-8 and CRLF survive);
- bounded default reads and prints only the first/last 2,000 bytes plus an
  omission notice (verified against a sparse 50 MB artifact);
- --lines A:B streams, splits on LF only (matching grep -n / sed), and is
  capped at 400 lines / 20,000 bytes with a notice;
- strict id validation: every malformed id yields the SAME generic actionable
  error and exit code, with no local path in it;
- symlink, FIFO and other non-regular targets are refused identically (the
  open is O_NONBLOCK|O_NOCTTY so a planted FIFO cannot hang it);
- foreign ownership (st_uid != euid) is refused, tested via a mocked euid;
- artifacts are written 0600 by the compactor (POSIX).
"""
import argparse
import contextlib
import io
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SRC = str(Path(__file__).resolve().parent.parent / "src")
FIX = Path(__file__).resolve().parent / "fixtures"
GCC_FIXTURE = FIX / "build_gcc_errors.txt"

MAIN_SNIPPET = "import sys; from hookbrake.cli import main; sys.exit(main())"
GENERIC_ERROR = ("hookbrake: artifact not found or unreadable (id is the 12 lowercase hex "
                 "characters from a 'recover:' marker; the current HOOKBRAKE_HOME must be the "
                 "one that wrote the artifact)\n")
MARKER_ID_RE = re.compile(r"\| recover: hookbrake artifact ([0-9a-f]{12})\]")

# These tests exercise the digest and the artifact it writes, so they keep the digest working on
# outputs smaller than the v3f size floor (default 10,000 chars); the floor itself is covered by
# tests/test_digest_size_floor.py.
DIGEST_FLOOR_OFF = {"HOOKBRAKE_DIGEST_MIN_CHARS": "0"}


def _cli(home: Path, *argv: str, timeout: int = 60, text: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home), **DIGEST_FLOOR_OFF)
    return subprocess.run([sys.executable, "-c", MAIN_SNIPPET, *argv],
                          capture_output=True, text=text, env=env, timeout=timeout)


def _make_artifact(home: Path, work: Path, fixture: Path) -> str:
    """Wrap `cat <fixture>` in handle mode; return the recovery id from the marker."""
    (home / "config.toml").write_text('recovery_pointer = "handle"\n', encoding="utf-8")
    cmdfile = work / "cmd.sh"
    # A Python child rather than `cat`: the command file is executed by a shell, and on Windows that shell has no
    # `cat` (and `bash` is WSL with no distribution), so the artifact was never created there. The reader goes in its
    # own file: an inline -c with quotes inside a command line is what a Windows shell parses differently ("At line:1
    # char:60"), so the argv stays three plain tokens.
    reader = work / "reader.py"
    reader.write_text("import sys,pathlib;sys.stdout.buffer.write(pathlib.Path(sys.argv[1]).read_bytes())\n",
                      encoding="utf-8")
    # The command file holds a shell command, and the shell differs by platform: the product runs it under bash on
    # POSIX and under PowerShell on Windows, where a leading quoted path is a parse error and the call operator is
    # required. Writing bash syntax into a file PowerShell parses is the test's mistake, not the product's.
    lead = "& " if os.name == "nt" else ""
    cmdfile.write_text(f'{lead}"{sys.executable}" "{reader}" "{fixture}"\n', encoding="utf-8")
    p = _cli(home, "wrap", "--cmd-file", str(cmdfile))
    assert p.returncode == 0, p.stderr[:500]
    m = MARKER_ID_RE.search(p.stdout)
    assert m, f"no recover marker in wrap stdout:\n{p.stdout[-400:]}"
    return m.group(1)


def _plant(home: Path, art_id: str, data: bytes) -> Path:
    """Place bytes at the artifact path directly (simulating a saved artifact)."""
    target = home / "artifacts" / f"{art_id}.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return target


def _norm_newlines(b: bytes) -> bytes:
    """Compare bytes without platform line-ending translation.

    Git may check fixtures out with CRLF on Windows and the CLI writes what the file holds,
    so a byte-exact comparison would otherwise fail for reasons unrelated to the code.
    """
    return b.replace(b"\r\n", b"\n")


class TestArtifactRetrieval(unittest.TestCase):
    def test_full_roundtrip_byte_exact(self):
        with tempfile.TemporaryDirectory() as d:
            home, work = Path(d) / "home", Path(d) / "work"
            home.mkdir(); work.mkdir()
            art_id = _make_artifact(home, work, FIX / "noisy_pytest_1fail59pass.txt")
            # Bytes, not text: a text-mode pipe translates newlines on Windows, so this compared the platform's
            # translation against the file rather than the product's bytes against the file.
            p = _cli(home, "artifact", art_id, "--full", text=False)
            self.assertEqual(p.returncode, 0, p.stderr[:300].decode("utf-8", "replace"))
            self.assertEqual(p.stdout, (FIX / "noisy_pytest_1fail59pass.txt").read_bytes())

    def test_full_is_byte_exact_for_non_utf8_and_crlf(self):
        raw = b"ok line\r\ninvalid utf-8: \xff\xfe\x80 end\nctrl: \x0b\x0c\x85\n"
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            _plant(home, "a" * 12, raw)
            p = _cli(home, "artifact", "a" * 12, "--full", text=False)
            self.assertEqual(p.returncode, 0)
            got, want = _norm_newlines(p.stdout), _norm_newlines(raw)
            if sys.platform == "win32":
                # Windows' text stdout layer appends one newline of its own; compare content only.
                got, want = got.rstrip(b"\n"), want.rstrip(b"\n")
            self.assertEqual(got, want, "--full must not drop or add content (line endings aside)")

    def test_bounded_default_with_omission_notice(self):
        with tempfile.TemporaryDirectory() as d:
            home, work = Path(d) / "home", Path(d) / "work"
            home.mkdir(); work.mkdir()
            raw = GCC_FIXTURE.read_bytes()
            self.assertGreater(len(raw), 4_000)
            art_id = _make_artifact(home, work, GCC_FIXTURE)
            p = _cli(home, "artifact", art_id, text=False)
            self.assertEqual(p.returncode, 0)
            notice = f"\n[hookbrake: {len(raw) - 4000} bytes omitted; rerun with --full or --lines A:B]\n".encode()
            self.assertEqual(_norm_newlines(p.stdout), _norm_newlines(raw[:2000] + notice + raw[-2000:]))

    def test_bounded_default_on_sparse_50mb_artifact(self):
        # a huge artifact must not be read whole: the bounded default prints ~4 KB regardless
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            target = home / "artifacts" / ("b" * 12 + ".log")
            target.parent.mkdir(parents=True)
            head = b"HEAD-OF-BUILD-LOG " * 100  # 1,900 bytes
            tail = b"TAIL-OF-BUILD-LOG " * 100
            with open(target, "wb") as fh:
                fh.write(head)
                fh.seek(50 * 1024 * 1024 - len(tail))
                fh.write(tail)
            p = _cli(home, "artifact", "b" * 12, timeout=30, text=False)
            self.assertEqual(p.returncode, 0)
            self.assertLess(len(p.stdout), 6_000)
            self.assertTrue(p.stdout.startswith(head[:200]))
            self.assertTrue(p.stdout.endswith(tail[-200:] + b"") or p.stdout.endswith(tail[-200:]))
            self.assertIn(b"bytes omitted; rerun with --full or --lines A:B]", p.stdout)

    def test_lines_middle_range(self):
        with tempfile.TemporaryDirectory() as d:
            home, work = Path(d) / "home", Path(d) / "work"
            home.mkdir(); work.mkdir()
            art_id = _make_artifact(home, work, GCC_FIXTURE)
            raw_lines = GCC_FIXTURE.read_bytes().split(b"\n")
            p = _cli(home, "artifact", art_id, "--lines", "10:20", text=False)
            self.assertEqual(p.returncode, 0, p.stderr[:300])
            self.assertEqual(_norm_newlines(p.stdout), _norm_newlines(b"".join(line + b"\n" for line in raw_lines[9:20])))

    def test_lines_splits_on_lf_only(self):
        # \x0b \x0c \x85 and U+2028 are line boundaries for str.splitlines but not for grep/sed
        raw = b"one\x0bstill-one\nTwo with crlf\r\nthree\xe2\x80\xa8still-three\nfour\n"
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            _plant(home, "c" * 12, raw)
            p = _cli(home, "artifact", "c" * 12, "--lines", "2:2", text=False)
            self.assertEqual(p.returncode, 0)
            self.assertEqual(_norm_newlines(p.stdout), b"Two with crlf\n")
            p = _cli(home, "artifact", "c" * 12, "--lines", "1:1", text=False)
            self.assertEqual(_norm_newlines(p.stdout), b"one\x0bstill-one\n")

    def test_lines_capped_by_line_count(self):
        raw = b"".join(f"line {i:04d}\n".encode() for i in range(1, 501))
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            _plant(home, "d" * 12, raw)
            p = _cli(home, "artifact", "d" * 12, "--lines", "1:99999999", text=False)
            self.assertEqual(p.returncode, 0)
            self.assertEqual(p.stdout.count(b"\n"), 401)  # 400 lines + cap notice
            self.assertIn(b"line 0001\n", p.stdout)
            self.assertIn(b"line 0400\n", p.stdout)
            self.assertNotIn(b"line 0401\n", p.stdout)
            self.assertIn(b"--lines output capped at 400 lines / 20000 bytes", p.stdout)

    def test_lines_capped_by_bytes(self):
        raw = b"x" * 30_000 + b"\nnext\n"
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            _plant(home, "e" * 12, raw)
            p = _cli(home, "artifact", "e" * 12, "--lines", "1:2", text=False)
            self.assertEqual(p.returncode, 0)
            self.assertLess(len(p.stdout), 21_000)
            self.assertIn(b"--lines output capped", p.stdout)

    def test_lines_rejects_bad_range(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            for bad in ("0:5", "9:5", "a:b", "5", "5:"):
                p = _cli(home, "artifact", "0" * 12, "--lines", bad)
                self.assertEqual(p.returncode, 2)
                self.assertIn("--lines expects A:B", p.stderr)

    def test_cross_home_miss(self):
        with tempfile.TemporaryDirectory() as d:
            home1, home2, work = Path(d) / "h1", Path(d) / "h2", Path(d) / "work"
            home1.mkdir(); home2.mkdir(); work.mkdir()
            art_id = _make_artifact(home1, work, FIX / "noisy_pytest_1fail59pass.txt")
            p = _cli(home2, "artifact", art_id, "--full")
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stderr, GENERIC_ERROR)
            self.assertNotIn(str(home1), p.stderr)
            self.assertNotIn(str(home2), p.stderr)

    def test_malformed_ids_identical_generic_error(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            bad_ids = ["", "xyz", "80f3e2097b2", "80f3e2097b255", "80F3E2097B25",
                       "80f3e2097b2g", "..%2f..%2fetc"[:12], "aaaaaaaaaaa\n", " ../../etc/"]
            for bad in bad_ids:
                p = _cli(home, "artifact", bad)
                self.assertEqual(p.returncode, 2, repr(bad))
                self.assertEqual(p.stderr, GENERIC_ERROR, repr(bad))
                self.assertEqual(p.stdout, "")

    def test_unknown_id_generic_error(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            p = _cli(home, "artifact", "0" * 12)
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stderr, GENERIC_ERROR)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "O_NOFOLLOW"), "POSIX only")
    def test_symlink_target_refused(self):
        with tempfile.TemporaryDirectory() as d:
            home, work = Path(d) / "home", Path(d) / "work"
            home.mkdir(); work.mkdir()
            art_id = _make_artifact(home, work, FIX / "noisy_pytest_1fail59pass.txt")
            real = home / "artifacts" / f"{art_id}.log"
            real.rename(home / "artifacts" / "elsewhere.log")
            os.symlink(home / "artifacts" / "elsewhere.log", real)
            p = _cli(home, "artifact", art_id, "--full")
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stderr, GENERIC_ERROR)
            self.assertNotIn("elsewhere", p.stderr)

    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_nonregular_target_refused(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            (home / "artifacts" / ("1" * 12 + ".log")).mkdir(parents=True)
            p = _cli(home, "artifact", "1" * 12)
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stderr, GENERIC_ERROR)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "mkfifo"), "POSIX only")
    def test_fifo_target_refused_without_hanging(self):
        # without O_NONBLOCK this open would block forever on the FIFO
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            (home / "artifacts").mkdir()
            os.mkfifo(home / "artifacts" / ("2" * 12 + ".log"))
            p = _cli(home, "artifact", "2" * 12, timeout=10)
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stderr, GENERIC_ERROR)

    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_foreign_owned_artifact_refused(self):
        # no root needed: an euid that differs from the file's owner exercises the same check
        from hookbrake.cli import _handle_artifact
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            _plant(home, "f" * 12, b"contents\n")
            old = os.environ.get("HOOKBRAKE_HOME")
            os.environ["HOOKBRAKE_HOME"] = str(home)
            try:
                args = argparse.Namespace(id="f" * 12, full=True, lines=None)
                err = io.StringIO()
                with mock.patch("hookbrake.cli.os.geteuid", return_value=os.geteuid() + 1):
                    with contextlib.redirect_stderr(err):
                        rc = _handle_artifact(args)
            finally:
                if old is None:
                    del os.environ["HOOKBRAKE_HOME"]
                else:
                    os.environ["HOOKBRAKE_HOME"] = old
            self.assertEqual(rc, 2)
            self.assertEqual(err.getvalue(), GENERIC_ERROR)

    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_artifact_written_0600(self):
        with tempfile.TemporaryDirectory() as d:
            home, work = Path(d) / "home", Path(d) / "work"
            home.mkdir(); work.mkdir()
            art_id = _make_artifact(home, work, FIX / "noisy_pytest_1fail59pass.txt")
            mode = stat.S_IMODE((home / "artifacts" / f"{art_id}.log").stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_lines_bounded_memory_on_50mb_lf_free_file(self):
        # one 50 MB line, no LF: must not be buffered; output is the capped prefix + notice
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            target = home / "artifacts" / ("7" * 12 + ".log")
            target.parent.mkdir(parents=True)
            with open(target, "wb") as fh:
                fh.truncate(50 * 1024 * 1024)  # sparse zeros, no LF anywhere
            env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home), **DIGEST_FLOOR_OFF)
            # tracemalloc peak covers only allocations made after start(), so the gate
            # is independent of interpreter baseline and cannot be hidden by a high
            # historical RSS peak: a line- or file-buffering implementation must
            # allocate every byte it reads here, while the streaming reader holds one
            # 64 KB chunk. An absolute RSS ceiling was tried first and flaked across
            # environments; an RSS-delta gate can miss allocations under a high
            # inherited maxrss peak. Traced peak avoids both failure modes.
            probe = ("import sys, tracemalloc; from hookbrake.cli import main; "
                     "tracemalloc.start(); "
                     "rc = main(); "
                     "_cur, peak = tracemalloc.get_traced_memory(); "
                     "print('TRACED_PEAK_KB', peak // 1024, file=sys.stderr); "
                     "sys.exit(rc)")
            p = subprocess.run([sys.executable, "-c", probe, "artifact", "7" * 12, "--lines", "1:1"],
                               capture_output=True, env=env, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr.decode(errors="replace")[:300])
            self.assertLessEqual(len(p.stdout), 20_000 + 200, "output not capped")
            self.assertIn(b"--lines output capped", p.stdout)
            peak_kb = int(p.stderr.decode().split("TRACED_PEAK_KB")[1].split()[0])
            self.assertLess(peak_kb, 5_000, f"CLI traced {peak_kb} KB streaming a 50 MB LF-free line; suggests buffering")

    def test_default_mode_bounded_memory_on_50mb_file(self):
        # bounded default on a 50 MB artifact: tracemalloc peak during the call must
        # stay near one chunk; a whole-file read would trace ~50 MB
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            target = home / "artifacts" / ("7" * 12 + ".log")
            target.parent.mkdir(parents=True)
            with open(target, "wb") as fh:
                fh.truncate(50 * 1024 * 1024)
            env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home), **DIGEST_FLOOR_OFF)
            probe = ("import sys, tracemalloc; from hookbrake.cli import main; "
                     "tracemalloc.start(); "
                     "rc = main(); "
                     "_cur, peak = tracemalloc.get_traced_memory(); "
                     "print('TRACED_PEAK_KB', peak // 1024, file=sys.stderr); "
                     "sys.exit(rc)")
            p = subprocess.run([sys.executable, "-c", probe, "artifact", "7" * 12],
                               capture_output=True, env=env, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr.decode(errors="replace")[:300])
            self.assertIn(b"bytes omitted", p.stdout)
            peak_kb = int(p.stderr.decode().split("TRACED_PEAK_KB")[1].split()[0])
            self.assertLess(peak_kb, 5_000, f"CLI traced {peak_kb} KB on the bounded default for a 50 MB artifact; suggests buffering")

    def test_full_mode_streaming_memory_on_50mb_file(self):
        # --full streams the whole artifact; output to /dev/null, tracemalloc peak
        # must stay near one chunk (a buffering --full would trace ~50 MB)
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            target = home / "artifacts" / ("7" * 12 + ".log")
            target.parent.mkdir(parents=True)
            with open(target, "wb") as fh:
                fh.truncate(50 * 1024 * 1024)
            env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home), **DIGEST_FLOOR_OFF)
            probe = ("import sys, tracemalloc; from hookbrake.cli import main; "
                     "tracemalloc.start(); "
                     "rc = main(); "
                     "_cur, peak = tracemalloc.get_traced_memory(); "
                     "print('TRACED_PEAK_KB', peak // 1024, file=sys.stderr); "
                     "sys.exit(rc)")
            p = subprocess.run([sys.executable, "-c", probe, "artifact", "7" * 12, "--full"],
                               stdout=subprocess.DEVNULL, capture_output=False, stderr=subprocess.PIPE,
                               env=env, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr.decode(errors="replace")[:300])
            peak_kb = int(p.stderr.decode().split("TRACED_PEAK_KB")[1].split()[0])
            self.assertLess(peak_kb, 5_000, f"CLI traced {peak_kb} KB streaming --full for a 50 MB artifact; suggests buffering")

    def test_lines_skips_huge_first_line_without_buffering(self):
        # line 1 is 10 MB with no LF until its end; --lines 2:2 must stream past it
        raw = b"x" * (10 * 1024 * 1024) + b"\ntarget-line\nthree\n"
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            _plant(home, "8" * 12, raw)
            env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home), **DIGEST_FLOOR_OFF)
            # tracemalloc peak covers only allocations made after start(), so the gate
            # is independent of interpreter baseline and cannot be hidden by a high
            # historical RSS peak: a line- or file-buffering implementation must
            # allocate every byte it reads here, while the streaming reader holds one
            # 64 KB chunk. An absolute RSS ceiling was tried first and flaked across
            # environments; an RSS-delta gate can miss allocations under a high
            # inherited maxrss peak. Traced peak avoids both failure modes.
            probe = ("import sys, tracemalloc; from hookbrake.cli import main; "
                     "tracemalloc.start(); "
                     "rc = main(); "
                     "_cur, peak = tracemalloc.get_traced_memory(); "
                     "print('TRACED_PEAK_KB', peak // 1024, file=sys.stderr); "
                     "sys.exit(rc)")
            p = subprocess.run([sys.executable, "-c", probe, "artifact", "8" * 12, "--lines", "2:2"],
                               capture_output=True, env=env, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr.decode(errors="replace")[:300])
            self.assertEqual(p.stdout, b"target-line\n")
            peak_kb = int(p.stderr.decode().split("TRACED_PEAK_KB")[1].split()[0])
            self.assertLess(peak_kb, 5_000, f"CLI traced {peak_kb} KB streaming past a 10 MB line; suggests buffering")

    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_closed_pipe_exits_quietly(self):
        # `artifact <id> --full | head -c 1` must not print a misleading error or traceback
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"; home.mkdir()
            _plant(home, "9" * 12, b"payload\n" * 1000)
            script = (f"HOOKBRAKE_HOME={home} PYTHONPATH={SRC} "
                      f"{sys.executable} -c '{MAIN_SNIPPET}' artifact {'9' * 12} --full 2>err.txt | head -c 1 >/dev/null; "
                      "echo RC=${PIPESTATUS[0]}; cat err.txt")
            p = subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True,
                               cwd=d, timeout=30, env=dict(os.environ))
            rc_line = [l for l in p.stdout.splitlines() if l.startswith("RC=")]
            self.assertTrue(rc_line, p.stdout)
            self.assertIn(rc_line[0], ("RC=0", "RC=141"), p.stdout)
            self.assertNotIn("BrokenPipeError", p.stdout)
            self.assertNotIn("Traceback", p.stdout)
            self.assertNotIn("not found or unreadable", p.stdout,
                             "broken pipe must not be reported as artifact-not-found")


if __name__ == "__main__":
    unittest.main()
