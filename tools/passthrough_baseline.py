"""The pass-through baseline: with nothing active, HookBrake must add nothing.

Measured, not argued. For each fixture the tool runs a bare child (no HookBrake) and then the same child through the
wrapper in both "nothing active" configurations, and reports the difference in characters, the pointer and notice
lines, the ledger rows, and whether any provider usage was recorded.

    python tools/passthrough_baseline.py            # table
    python tools/passthrough_baseline.py --json     # machine-readable

Two configurations count as "nothing active":

    disabled   compaction is off for this call (compact=False)
    under      compaction is on, and the payload is below the threshold (the default path for small output)

Both must add exactly zero characters, zero calls, and no pointer and no notice. Anything else is overhead.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import wrapper  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
#: Every fixture the cohorts were scored on, plus the noisy log the goldens use. The baseline is only a baseline if it
#: covers all of them: a fixture that changes under pass-through is a defect the cohorts would have hidden.
DEFAULT_FIXTURES = sorted(p.relative_to(FIXTURES).as_posix() for p in FIXTURES.glob("holdout*/*.txt")) + [
    "noisy_pytest_1fail59pass.txt",
]

CHILD = (
    "import pathlib, sys\n"
    "sys.stdout.buffer.write(pathlib.Path(sys.argv[1]).read_bytes())\n"
    "sys.stdout.flush()\n"
)


def _cfg(tmp_path: Path, threshold: int):
    """A configuration with every optional mechanism off, which is what 'nothing active' has to mean."""
    from hookbrake import config as cfgmod

    home = tmp_path / "home"
    (home / "art").mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        "compact_threshold_chars = %d\n"
        "digest_min_chars = 0\n"
        "controller_enabled = false\n"
        "artifacts_dir = '%s'\n" % (threshold, home / "art"),
        encoding="utf-8",
        newline="",
    )
    old = os.environ.get("HOOKBRAKE_HOME")
    os.environ["HOOKBRAKE_HOME"] = str(home)
    try:
        return cfgmod.load_config()
    finally:
        if old is None:
            os.environ.pop("HOOKBRAKE_HOME", None)
        else:
            os.environ["HOOKBRAKE_HOME"] = old


def _run(tmp_path: Path, fixture: Path, *, compact: bool, threshold: int):
    script = tmp_path / "child.py"
    script.write_text(CHILD, encoding="utf-8", newline="")
    cfg = _cfg(tmp_path, threshold)
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold"}):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = wrapper.run_wrapped_command([sys.executable, str(script), str(fixture)],
                                               session_id="baseline", cwd=str(tmp_path),
                                               compact=compact, config=cfg)
    rows = []
    db = Path(cfg.db_path)
    if db.exists():
        # Closed explicitly: `with sqlite3.connect(...)` commits but does not close, and on Windows the temp directory
        # cannot be removed while the handle is open, which failed this tool's own tests on the Windows runner
        # (WinError 32 on state.db).
        conn = sqlite3.connect(str(db))
        try:
            conn.row_factory = sqlite3.Row
            rows = [dict(r) for r in conn.execute("SELECT * FROM metrics")]
        finally:
            conn.close()
    return {"code": code, "out": out.getvalue(), "err": err.getvalue(), "rows": rows}


def measure(name: str) -> dict:
    fixture = FIXTURES / name
    raw = fixture.read_bytes()
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        disabled = _run(tmp, fixture, compact=False, threshold=2500)
        under = _run(tmp, fixture, compact=True, threshold=10 ** 7)
    # Bytes, not characters: a fixture with a non-ASCII glyph is longer in UTF-8 than in characters, and comparing a
    # byte count with a character count would report a loss that does not exist.
    result = {"fixture": name, "input_bytes": len(raw)}
    for label, run in (("disabled", disabled), ("under", under)):
        out = run["out"]
        pointer = out.count("[hookbrake:")
        notice = out.count("pre-tool hook") + out.count("Redacted")
        saved = sum(int(r.get("chars_saved") or 0) for r in run["rows"])
        provider = sum(1 for r in run["rows"] if r.get("provider_usage") not in (None, "", "null"))
        encoded = out.encode("utf-8")
        result[label] = {
            "output_bytes": len(encoded),
            "delta": len(encoded) - len(raw),
            "byte_identical": encoded == raw,
            "pointer_lines": pointer,
            "notice_lines": notice,
            "chars_saved_recorded": saved,
            "metric_rows": len(run["rows"]),
            "provider_usage_rows": provider,
            "exit_code": run["code"],
        }
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fixtures", nargs="*", default=DEFAULT_FIXTURES)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    results = [measure(name) for name in args.fixtures]
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print("%-34s %-9s %8s %8s %6s %7s %7s %6s" %
              ("fixture", "config", "in", "out", "delta", "pointer", "notice", "rows"))
        for r in results:
            for label in ("disabled", "under"):
                d = r[label]
                print("%-34s %-9s %8d %8d %+8d %7d %7d %6d" %
                      (r["fixture"], label, r["input_bytes"], d["output_bytes"], d["delta"],
                       d["pointer_lines"], d["notice_lines"], d["metric_rows"]))
    bad = [r["fixture"] + "/" + label for r in results for label in ("disabled", "under")
           if r[label]["delta"] != 0 or not r[label]["byte_identical"] or r[label]["pointer_lines"] or r[label]["notice_lines"]
           or r[label]["chars_saved_recorded"] or r[label]["provider_usage_rows"]]
    print()
    if bad:
        print("NOT a zero baseline:", ", ".join(bad))
        return 1
    print("zero baseline: %d fixtures x 2 configurations, no added characters, no pointer, no notice, no provider usage"
          % len(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
