"""A mode-bit assertion about a file is a claim about POSIX, so it must say so.

Three separate Windows failures came from the same shape: `assert (33206 & 511) == 384` on the session record, on the
config file, and on the `retrieve --out` export. 33206 is 0o100666, the mode every writable Windows file has, so the
assertion could never pass there - and on POSIX it would have passed whether or not the guarantee held, because a file
created 0600 reads 0600 even if nothing enforced it.

The convention this enforces, so the fourth instance is not written:

* a test that asserts a file is owner-only calls `hookbrake.owneronly.is_owner_only`, which reads the DACL on Windows
  and the mode bits on POSIX;
* a test that genuinely is about the mode bits - because the mode is the subject, not the permission - carries a POSIX
  guard, so it is skipped rather than failed on a platform where the number means nothing.

This is a grep over the test tree, made executable. It cannot tell intent; it can tell that a file compares a mode
without either of those two things, which is the state all three failures were written in.
"""
from __future__ import annotations

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent

# The shapes a POSIX guard actually takes in this tree.
GUARDS = (
    "requires_posix_permissions",
    'os.name == "posix"',
    'os.name != "nt"',
    'os.name == "nt"',
    'sys.platform != "win32"',
    'sys.platform == "win32"',
    "POSIX_ONLY",
    "skipUnless(os.name",
    "skipif(os.name",
    "skipif(sys.platform",
)

MODE_COMPARISON = re.compile(r"st_mode[^\n]*0o[0-7]{3}|0o[0-7]{3}[^\n]*st_mode")


def _offending_files() -> list[str]:
    offenders = []
    for path in sorted(TESTS.glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if not MODE_COMPARISON.search(text):
            continue
        if any(guard in text for guard in GUARDS):
            continue
        offenders.append(path.name)
    return offenders


def test_a_mode_assertion_is_guarded_or_absent():
    offenders = _offending_files()

    assert not offenders, (
        "these test files compare a file's st_mode against a literal mode with no POSIX guard, so on Windows they "
        "assert a number that means nothing (0o666 for every writable file). Use hookbrake.owneronly.is_owner_only, "
        f"or guard the file if the mode itself is the subject: {offenders}"
    )


def test_the_convention_is_what_the_tree_actually_does():
    """A guard that cannot see the pattern would pass on an empty tree. This proves it sees something.

    `tests/test_owneronly.py` asserts the mode bits on POSIX and is guarded; `tests/test_owneronly_runtime_files.py`
    uses is_owner_only. If the detector stops finding mode comparisons at all, this fails and says so rather than
    letting the check above pass vacuously.
    """
    files = [p.name for p in sorted(TESTS.glob("test_*.py")) if MODE_COMPARISON.search(p.read_text(encoding="utf-8"))]

    assert "test_owneronly.py" in files, f"the detector no longer sees a known mode comparison: {files[:5]}"
    assert _offending_files() == []
