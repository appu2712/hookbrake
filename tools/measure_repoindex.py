#!/usr/bin/env python3
"""Measure repository indexing on a real tree: time, memory and what a re-index costs when nothing changed.

    python3 tools/measure_repoindex.py --root . --json

The numbers are local wall-clock and resident-memory figures for this machine and this tree. They say nothing about
another machine, another tree, or about token savings.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import repoindex  # noqa: E402


def _rss_kb() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Measure repoindex time and memory on a real tree.")
    ap.add_argument("--root", default=".", help="tree to index")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    files = [p for p in root.rglob("*.py") if ".git" not in p.parts]
    lines = sum(len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in files)

    with tempfile.TemporaryDirectory() as tmp:
        import os
        os.environ["HOOKBRAKE_HOME"] = tmp
        before = _rss_kb()
        t0 = time.perf_counter()
        first = repoindex.index_repo(root, force=True)
        cold = time.perf_counter() - t0
        t1 = time.perf_counter()
        second = repoindex.index_repo(root)
        warm = time.perf_counter() - t1
        t2 = time.perf_counter()
        hits = repoindex.definitions(root, "index_repo")
        lookup = time.perf_counter() - t2
        stats = repoindex.stats(root)

    payload = {
        "root": str(root),
        "python_files": len(files),
        "python_lines": lines,
        "cold_index_secs": round(cold, 3),
        "warm_reindex_secs": round(warm, 3),
        "definition_lookup_secs": round(lookup, 4),
        "max_rss_kb": _rss_kb(),
        "rss_delta_kb": _rss_kb() - before,
        "cold_stats": first,
        "warm_stats": second,
        "index_stats": stats,
        "definitions_found": len(hits),
        "note": "local wall-clock and memory for this machine and this tree only; not a token or cost figure",
    }
    print(json.dumps(payload, indent=2) if args.json else "\n".join(f"{k}: {v}" for k, v in payload.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
