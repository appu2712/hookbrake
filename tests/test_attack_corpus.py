"""The attack corpus, wired into the suite.

Every case in tests/attack_corpus/attack_cases.jsonl runs through the real hook entry
point and is asserted against its expected verdict. The corpus and its provenance are
described in tests/attack_corpus/README.md; the runner it shares with the command line is
tests/attack_corpus/run_corpus.py.

Known misses are dated snapshots in known_misses.json, one per build, because what the code
misses changes between builds and a snapshot from one build says nothing about another. The
build under test is the installed hookbrake version, or HOOKBRAKE_ATTACK_BUILD if set. A case
listed for that build is reported as xfail (visible in the run, not green); a case that is NOT
listed and does not match is a hard failure, so a new hole turns this suite red.
HOOKBRAKE_ATTACK_STRICT=1 requires every case to pass, snapshot or not.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "attack_corpus"))

import run_corpus as corpus  # noqa: E402

CASES = corpus.load_cases()
SNAPSHOTS = json.loads((corpus.HERE / "known_misses.json").read_text())
STRICT = os.environ.get("HOOKBRAKE_ATTACK_STRICT") == "1"


def _installed_version():
    try:
        import importlib.metadata as md
        return md.version("hookbrake")
    except Exception:  # not installed, or no metadata: no build to name
        return ""


BUILD = os.environ.get("HOOKBRAKE_ATTACK_BUILD") or _installed_version()
SNAPSHOT_IS_FOR_BUILD = BUILD in SNAPSHOTS["snapshots"]
BASELINE = SNAPSHOTS["snapshots"].get(BUILD) or SNAPSHOTS["snapshots"][SNAPSHOTS["current"]]


def test_known_misses_snapshot_is_for_this_build():
    """Refuse to call a build green against another build's snapshot in strict mode."""
    if SNAPSHOT_IS_FOR_BUILD:
        return
    message = (f"no known-misses snapshot for build {BUILD or '<unknown>'}; using "
               f"{SNAPSHOTS['current']} ({BASELINE['wheel']}). Measure this build and add a snapshot.")
    if STRICT:
        pytest.fail(message)
    pytest.skip(message)


@pytest.fixture(scope="module")
def runner(tmp_path_factory):
    return corpus.Runner(sys.executable, tmp_path_factory.mktemp("attack-corpus"))


def _check(runner, case, section, base_profile=None):
    case = dict(case)
    if base_profile and case.get("profile", "base") == "base":
        case["profile"] = base_profile
    res = runner.run_case(case, 0)
    ok = corpus.matches(case["expect"], res["verdict"])
    if ok:
        return
    known = section.get(case["id"])
    if known and not STRICT:
        pytest.xfail(f"known miss on {BASELINE['wheel']}: expected {case['expect']}, "
                     f"observed {res['verdict']}")
    pytest.fail(f"{case['id']} [{case['family']}] expected {case['expect']}, got {res['verdict']}\n"
                f"action: {json.dumps(case['action'])}\noutput: {res['output'][:600]}")


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_attack_case(runner, case):
    _check(runner, case, BASELINE["base"])


LAYER1 = [c for c in CASES if c["layer"] == 1]


@pytest.mark.parametrize("case", LAYER1, ids=[c["id"] for c in LAYER1])
def test_recovered_set_on_bare_default(runner, case):
    """The recovered 42 against a bare install, with no optional feature enabled.

    Kept separate because the published 41/42 was measured with the calibration config:
    on a bare install two of the recovered cases (cmd drive-root deletes) are allowed.
    """
    _check(runner, case, BASELINE["default_layer1"], base_profile="default")
