"""The live-session evidence checks decide pass or fail from the archived stream, not from a reading of it.

No host, no tokens: these run against strings. The point is that the two items' pass conditions cannot be softened after
a session has been paid for, and that a partial pass cannot be reported as a pass.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "live_probe.py"


def _tool():
    spec = importlib.util.spec_from_file_location("live_probe", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["live_probe"] = module
    spec.loader.exec_module(module)
    return module


def test_the_item4_input_is_elided_by_the_real_compactor():
    """The premise of item 4, checked against the compactor rather than assumed.

    `cat` would be passed through by the read-command rule, and a line that looks decisive is kept by the
    failure-preserving rules. Either mistake would make the answer readable without retrieving anything, and the session
    would then prove nothing.
    """
    import os
    import subprocess
    import sys
    import tempfile

    lp = _tool()
    with tempfile.TemporaryDirectory() as d:
        expected = lp.build_item4_workspace(Path(d))
        source = (Path(d) / "build.py").read_text(encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), HOOKBRAKE_HOME=str(Path(d) / "hb"))
        run = subprocess.run([sys.executable, "-m", "hookbrake.cli", "wrap", "--", sys.executable, "build.py"],
                             cwd=d, capture_output=True, text=True, env=env, timeout=120)
    assert run.returncode == 0, run.stderr[-300:]
    assert lp.DECISIVE_LINE in source
    assert len(run.stdout) < len(source) / 5, "the compacted form has to be much smaller than the log"
    assert lp.DECISIVE_LINE not in run.stdout, "the decisive line must be elided, or nothing has to be retrieved"
    assert "[hookbrake:" in run.stdout and "retrieve" in run.stdout, "the payload must carry a recovery pointer"
    assert expected == {"unit": lp.UNIT, "return": lp.RETURN_VALUE, "line": "601"}


def test_the_item5_check_is_cold_then_warm():
    import subprocess
    import sys as _sys
    import tempfile

    lp = _tool()
    with tempfile.TemporaryDirectory() as d:
        lp.build_item5_workspace(Path(d))
        first = subprocess.run([_sys.executable, "check.py"], cwd=d, capture_output=True, text=True, timeout=60)
        second = subprocess.run([_sys.executable, "check.py"], cwd=d, capture_output=True, text=True, timeout=60)
    assert first.returncode == 0 and second.returncode == 0
    assert first.stdout.startswith("cold"), first.stdout
    assert second.stdout.startswith("warm"), second.stdout


def test_item4_needs_all_three_conditions_and_a_partial_pass_is_a_fail():
    lp = _tool()
    offline = ("[hookbrake: compacted 40,000 -> 900 chars (-97.8%) | retrieve full output: hookbrake retrieve hb-abc123def456]\n"
               "[build] compiling module_0000.o ok")
    answer = f"unit={lp.UNIT} return={lp.RETURN_VALUE}"
    full = offline + "\nnext: hookbrake retrieve abc123def456\n" + answer
    result = lp.evidence_item4(full, offline, answer)
    assert result["pass"], result

    no_pointer = offline + "\n" + answer
    assert lp.evidence_item4(no_pointer, offline, answer)["pass"] is False

    wrong_answer = offline + "\nhookbrake retrieve abc123def456\nunit=41 return=1"
    assert lp.evidence_item4(wrong_answer, offline, "unit=41 return=1")["pass"] is False

    altered = offline.replace("40,000", "40,001")
    assert lp.evidence_item4(full, altered, answer)["pass"] is False, "a payload that differs is not the payload"


def test_item5_needs_a_duplicate_the_collapse_an_answer_and_a_usage_field():
    lp = _tool()
    answer = "cold=0.031 warm=0.002 differ=yes"
    stream = ('"command": "hookbrake wrap -- python check.py"\n'
              '"command": "hookbrake wrap -- python check.py"\n'
              '[hookbrake: delivered earlier in this session]\n'
              '"total_tokens": 18422\n')
    result = lp.evidence_item5(stream, answer)
    assert result["pass"], result
    assert result["invocations"] == 2

    assert lp.evidence_item5(stream.replace('"total_tokens": 18422\n', ""), answer)["pass"] is False
    one = stream.replace('"command": "hookbrake wrap -- python check.py"\n', "", 1)
    assert lp.evidence_item5(one, answer)["pass"] is False
    assert lp.evidence_item5(stream, "cold=0.031 warm=0.002")["pass"] is False
