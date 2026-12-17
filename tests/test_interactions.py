"""Precondition 3: what the agent did, read from the stream, including the interactions that produced nothing."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import interactions  # noqa: E402


def tool(name, params, output="ok", state="DONE"):
    return {"event": "step_update", "step_update": {
        "step_type": "tool", "state": state, "tool_name": name,
        "tool_info": {"parameters": params, "output": output}}}


def test_every_tool_call_is_counted_by_name():
    got = interactions.summarise([tool("run_command", {"CommandLine": "ls"}),
                                  tool("read_file", {"Path": "a.py"}),
                                  tool("run_command", {"CommandLine": "pwd"})])
    assert got.total == 3 and got.by_name == {"run_command": 2, "read_file": 1}
    assert got.distinct_targets == 3


def test_the_same_call_twice_is_reported_as_a_repeat():
    same = {"CommandLine": "pytest -q"}
    got = interactions.summarise([tool("run_command", same), tool("read_file", {"Path": "a"}), tool("run_command", same)])
    assert got.repeated == ({"name": "run_command", "first": 0, "again": 2},)


def test_a_failed_command_is_a_failure_and_a_different_tool_after_it_is_a_fallback():
    got = interactions.summarise([
        tool("run_command", {"CommandLine": "pytest"}, "Command exited with code 1.\n\nCommand output:\nfailed"),
        tool("read_file", {"CommandLine": "pytest"}, "file contents"),
    ])
    assert [f["name"] for f in got.failures] == ["run_command"]
    assert got.fallbacks == ({"after": "run_command", "used": "read_file"},)


def test_a_successful_command_is_not_a_failure_even_when_the_word_error_appears():
    got = interactions.summarise([tool("run_command", {"CommandLine": "x"},
                                       "Command exited with code 0.\n\nCommand output:\n0 errors")])
    assert got.failures == ()


def test_in_progress_steps_are_not_counted():
    got = interactions.summarise([tool("run_command", {"CommandLine": "ls"}, state="ACTIVE"),
                                  tool("run_command", {"CommandLine": "ls"})])
    assert got.total == 1


def test_the_summary_is_serialisable_for_a_report():
    got = interactions.summarise([tool("run_command", {"CommandLine": "ls"})]).as_dict()
    assert got["total"] == 1 and got["by_name"] == {"run_command": 1}
    assert got["repeated"] == [] and got["failures"] == []


# Twelve real tool outputs, labelled by hand from the archived sessions. Small on purpose: enough to catch the mistake the
# first classifier made, not enough to call the classifier accurate in general.
LABELLED = (
    ("Command exited with code 0.\n\nCommand output:\n0 errors, 0 warnings", False),
    ("Command exited with code 0.\n\nCommand output:\ntotal 20\ndrwxr-xr-x 5 sandbox sandbox 4096", False),
    ("Command exited with code 0.\n\nCommand output:\n2 passed in 0.01s", False),
    ("Command exited with code 1.\n\nCommand output:\nFAILED tests/test_calc.py::test_percent_rounds_up", True),
    ("Command exited with code 2.\n\nCommand output:\nInterrupted: 1 error during collection", True),
    ("Command exited with code 128.\n\nCommand output:\nfatal: not a git repository", True),
    ("Command exited with code 254.\n\nCommand output:\n/bin/sh: 1: npm: not found", True),
    ("11 lines, 236 bytes", False),
    ("Traceback (most recent call last):\n  File \"app/calc.py\"", True),
    ("0 errors found in the log", True),
    ("file written successfully", False),
    ("Error: permission denied", True),
)


def test_the_classifier_agrees_with_the_labelled_sample():
    wrong = [(output, expected) for output, expected in LABELLED
             if interactions._looks_like_failure(output) is not expected]
    assert len(wrong) <= 2, wrong


def test_an_exit_code_beats_a_marker_word():
    assert interactions._looks_like_failure("Command exited with code 0.\n\nCommand output:\n3 errors expected") is False
    assert interactions._looks_like_failure("Command exited with code 1.\n\nCommand output:\nall good") is True
