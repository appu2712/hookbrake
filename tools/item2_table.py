"""Per-payload before/after table for the item-2 switch: what the model sees, and what it can still recover.

    python tools/item2_table.py            # prints the table
    python tools/item2_table.py --markdown # writes docs/audit/item2-payload-table.md

For every payload the wrap and hook paths use, this prints the payload, the current emitted view (the digest, which is
what the model sees today), the render-plus-pointer view, both sizes, and a verdict. A payload where the render plus
pointer is not smaller keeps the original and says so in the row rather than being left out.

Local characters only. No provider token count exists in this environment.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import candidate as cand  # noqa: E402
from hookbrake.compactor import compact_output  # noqa: E402
from hookbrake.coverage import extraction_coverage  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
PAYLOADS = [
    ("noisy_pytest_1fail59pass.txt", FIXTURES / "noisy_pytest_1fail59pass.txt"),
    ("noisy_pytest_40fail.txt", FIXTURES / "noisy_pytest_40fail.txt"),
    ("long_traceback.txt", FIXTURES / "long_traceback.txt"),
    ("build_gcc_errors.txt", FIXTURES / "build_gcc_errors.txt"),
    ("build_gcc_interleaved_canary.txt", FIXTURES / "build_gcc_interleaved_canary.txt"),
]


def _row(name: str, text: str, artifacts: Path) -> Dict[str, Any]:
    digest = compact_output(text, threshold_chars=4000, artifacts_dir=artifacts, pointer_mode="handle")
    render = cand.diagnostics_candidates(
        text, artifact_path=str(digest.artifact_path) if digest.artifact_path else None, handle=digest.handle)
    out: Dict[str, Any] = {
        "payload": name, "original": len(text),
        "before_name": digest.strategy, "before": len(digest.text),
        "after_name": "-", "after": None, "verdict": "", "note": "",
        "coverage": "-", "coverage_applicable": False,
    }
    if render:
        cov = extraction_coverage(text, render[0].payload)
        out["coverage"] = "kept" if cov.ok else "LOST: " + cov.reason
        out["coverage_applicable"] = cov.applicable
    if not render:
        out["verdict"] = "original stands"
        out["note"] = ("the renderer does not apply to this payload" if not digest.was_compacted else
                       "render plus pointer is not smaller than the digest")
        return out
    item = render[0]
    check = cand.verify(item, text)
    out["after_name"] = "diagnostics-events+pointer"
    out["after"] = len(item.payload)
    if not check.ok:
        out["verdict"] = "REJECT"
        out["note"] = check.note
    elif out["coverage"].startswith("LOST"):
        out["verdict"] = "REJECT: coverage"
        out["note"] = out["coverage"]
    elif out["after"] >= out["before"]:
        out["verdict"] = "digest wins"
        out["note"] = "the render plus pointer is not smaller than the digest, so nothing changes"
    else:
        out["verdict"] = "safe: smaller, same recovery"
        out["note"] = ("render is fact-verified and the pointer resolves to the stored original through the bounded "
                       "window; what it drops is the raw line context, which the handle restores")
    return out


def main() -> int:
    markdown = "--markdown" in sys.argv
    rows: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, path in PAYLOADS:
            if path.exists():
                rows.append(_row(name, path.read_text(encoding="utf-8"), Path(tmp)))
    if markdown:
        out = ROOT / "docs" / "audit" / "item2-payload-table.md"
        lines = ["# Item 2: per-payload before and after", "",
                 "Local characters of the payload the model sees. Not provider tokens.", "",
                 "| Payload | Original | Before (today) | After (render + pointer) | Extraction coverage | Verdict | Why |",
                 "| --- | --- | --- | --- | --- | --- | --- |"]
        for r in rows:
            after = "-" if r["after"] is None else str(r["after"])
            lines.append("| %s | %s | %s (%s) | %s (%s) | %s | %s | %s |" % (
                r["payload"], r["original"], r["before"], r["before_name"],
                after, r["after_name"], r["coverage"], r["verdict"], r["note"]))
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("wrote", out)
        return 0
    print("%-34s %9s %9s %9s %-14s %s" % ("payload", "original", "before", "after", "coverage", "verdict"))
    for r in rows:
        print("%-34s %9d %9d %9s %-14s %s" % (r["payload"][:34], r["original"], r["before"],
                                              "-" if r["after"] is None else r["after"],
                                              r["coverage"][:14], r["verdict"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
