"""TEMPORARY diagnostic: why does the join walk find no files on Windows?

Delete this file once the cause is known. It exists because the Windows runner reported

    [looked at 0 indexed files; source re-read; changed source declines]

for a fixture repository that has files, and the walk in factjoin._files has several places that can return nothing
without raising. The test prints what happens at each step so the Windows job log carries the answer, and it asserts
only that the walk is not silently empty on a POSIX box (so it stays useful rather than merely noisy).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from hookbrake import factjoin


def _report(root: Path) -> None:
    print(f"\n[walk-diag] platform={sys.platform} os.name={os.name}")
    print(f"[walk-diag] root as given     = {root!r}")
    print(f"[walk-diag] root exists={root.exists()} is_dir={root.is_dir()}")
    resolved = factjoin._resolved_root(root)
    print(f"[walk-diag] _resolved_root    = {resolved!r} exists={resolved.exists()} is_dir={resolved.is_dir()}")
    print(f"[walk-diag] resolved == given : {resolved == root}")
    try:
        print(f"[walk-diag] samefile           = {os.path.samefile(str(root), str(resolved))}")
    except OSError as exc:
        print(f"[walk-diag] samefile raised   = {exc!r}")

    levels = 0
    names = 0
    for dirpath, dirnames, filenames in os.walk(resolved, followlinks=False):
        levels += 1
        names += len(filenames)
        print(f"[walk-diag] walk level {levels}: dir={dirpath!r} dirs={sorted(dirnames)} files={sorted(filenames)}")
    print(f"[walk-diag] os.walk totals    = levels={levels} files={names}")

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        inside = factjoin._inside(resolved, path)
        print(f"[walk-diag] candidate {path.name}: is_symlink={path.is_symlink()} is_file={path.is_file()} "
              f"_inside={inside} realpath={os.path.realpath(path)!r} size={path.stat().st_size}")
    found = factjoin._files(root)
    print(f"[walk-diag] factjoin._files   = {len(found)} -> {[p.name for p in found]}")
    print(f"[walk-diag] MAX_FILE_BYTES={factjoin.MAX_FILE_BYTES} MAX_FILES={factjoin.MAX_FILES}")


def test_walk_diagnostic(tmp_path):
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "core.py").write_bytes(b"def f():\n    return 1\n")
    (root / "flows.py").write_bytes(b"from pkg.core import f\n")
    _report(root)
    # On POSIX this must never be empty: an empty walk here is the defect, not the environment.
    if os.name != "nt":
        assert factjoin._files(root), "the walk found nothing in a directory that has files"
