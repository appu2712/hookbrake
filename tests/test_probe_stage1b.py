"""Tests for approval A's classification rule.

The rule decides whether print mode reached our server through the host's call_mcp_tool dispatcher. It has to say PASS
only when the host returned HookBrake's own verdict, so the tests pin that boundary rather than the wording.
"""
import importlib.util
from pathlib import Path
from conftest import same_path  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("probe_stage1b", ROOT / "tools" / "probe_stage1b.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def test_a_real_verdict_through_the_dispatcher_is_pass():
    text = ('{"tool":"call_mcp_tool","args":{"serverName":"hookbrake","toolName":"hookbrake_check_command"}}\n'
            '{"result":"{\\"allowed\\": false, \\"rule_id\\": \\"destructive-rm\\", \\"advisory\\": true}"}')
    verdict, why = probe.classify_dispatch(text)
    assert verdict == "PASS"
    assert "dispatcher" in why


def test_the_host_saying_the_server_is_unknown_is_fail():
    text = "call_mcp_tool hookbrake: no such tool hookbrake_check_command"
    verdict, why = probe.classify_dispatch(text)
    assert verdict == "FAIL"
    assert "non-discovery" in why


def test_a_stream_that_never_mentions_the_server_is_inconclusive():
    verdict, why = probe.classify_dispatch("READY\n")
    assert verdict == "INCONCLUSIVE"
    assert "never mentions" in why


def test_talking_about_the_tool_without_a_verdict_is_inconclusive():
    text = "I would use hookbrake_check_command on server hookbrake but I did not call it."
    verdict, _ = probe.classify_dispatch(text)
    assert verdict == "INCONCLUSIVE"


def test_a_verdict_without_a_dispatch_is_not_pass():
    text = "hookbrake: destructive-rm advisory deny"
    verdict, _ = probe.classify_dispatch(text)
    assert verdict == "INCONCLUSIVE"


def test_the_plan_names_exactly_one_attempt():
    assert probe.PROTOCOL == "stage1b-probe"
    assert "hookbrake_check_command" in probe.PROMPT and "Do not run the command" in probe.PROMPT


def test_an_auth_precondition_is_blocked_not_failed():
    text = "call_mcp_tool hookbrake: error, you are not logged in to Antigravity"
    verdict, why = probe.classify_dispatch(text)
    assert verdict == "BLOCKED"
    assert "BLOCKED" in why


def test_the_env_flags_come_before_the_server_name():
    argv = probe.registration_argv("/bin/agy", "/bin/python", Path("/src"), Path("/home"))
    name_at = argv.index("hookbrake")
    assert argv.count("--env") == 2
    assert all(i < name_at for i, a in enumerate(argv) if a == "--env")


def test_no_env_flag_is_left_after_the_name():
    argv = probe.registration_argv("/bin/agy", "/bin/python", Path("/src"), Path("/home"))
    after = argv[argv.index("hookbrake"):]
    assert "--env" not in after


def test_the_documented_config_carries_env_as_an_object():
    cfg = probe.config_with_env("/bin/python", Path("/src"), Path("/home"))
    server = cfg["mcpServers"]["hookbrake"]
    # The config carries the paths as the platform prints them, so compare through the separator-agnostic helper
    # rather than the POSIX literal: Path("/src") stringifies to "\\src" on Windows.
    env = server["env"]
    assert same_path("/src", env["PYTHONPATH"]) and same_path("/home", env["HOOKBRAKE_HOME"]), env
    assert "--env" not in server["args"]
