"""HB-16: the README's cost figure for the firewall scan has to be reproducible on the machine reading it.

`max_checked_command_chars` is a cost bound, so the number in the README is what a user decides with. It said
"about 0.9 ms per 1,000 characters" with three sample points, and none of them reproduced here: the same
measurement on this machine is about 3 ms per 1,000. These tests keep the figure tied to the script that
measures it, and keep the script's sizes tied to the README's.
"""
from __future__ import annotations

import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
SCRIPT = ROOT / "tools" / "firewall_bench.py"


def _cost_per_1k(chars: int, reps: int = 15) -> float:
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake.adapters import HarnessType, HookEvent
    from hookbrake.config import HookBrakeConfig
    from hookbrake.firewall import check_pre_tool_firewall

    cfg = HookBrakeConfig()
    event = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="claim", tool_name="Bash",
                      tool_input={"command": "echo " + "a" * chars}, cwd=".")
    timings = []
    for _ in range(reps):
        started = time.perf_counter()
        check_pre_tool_firewall(event, cfg)
        timings.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(timings) / (chars / 1000.0)


def test_the_readme_names_the_script_that_measures_it():
    assert "tools/firewall_bench.py" in README, "the README quotes a cost figure without naming how to get it"


def test_the_script_runs_and_prints_the_sizes_the_readme_quotes():
    result = subprocess.run([sys.executable, str(SCRIPT), "--reps", "3"], capture_output=True, text=True, timeout=300,
                            cwd=str(ROOT))
    assert result.returncode == 0, result.stderr[-400:]
    for size in ("200", "5000", "20000", "32000"):
        assert size in result.stdout, f"the script does not report the {size}-character figure the README quotes"


def test_the_readme_figure_is_not_below_what_the_code_costs():
    """The claim may be conservative, never optimistic: a figure half the measurement fails.

    The band is generous because the number is a machine-specific measurement and a loaded box is slower than an
    idle one. The direction is what matters: understating the cost is what makes someone raise a cap they cannot
    afford. The figure this replaced said 0.9 ms per 1,000 where the same code measures about 2.8 here.
    """
    measured = _cost_per_1k(20000)
    claimed = re.search(r"about (\d+(?:\.\d+)?) ms per 1,000 characters", README)
    assert claimed, "the README no longer states a per-1,000-character figure in the expected form"
    figure = float(claimed.group(1))
    assert figure >= measured / 2, f"the README says {figure} ms per 1,000; this machine measures {measured:.2f}"
