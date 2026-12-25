"""The live-session evidence checks decide pass or fail from the archived stream, not from a reading of it.

No host, no tokens: these run against strings. The point is that the two items' pass conditions cannot be softened after
a session has been paid for, and that a partial pass cannot be reported as a pass.
"""
from __future__ import annotations

import importlib.util
import os
from unittest import mock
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
    full = offline + "\nnext: hookbrake retrieve hb-abc123def456\n" + answer
    result = lp.evidence_item4(full, offline, answer)
    assert result["pass"], result

    no_pointer = offline + "\n" + answer
    assert lp.evidence_item4(no_pointer, offline, answer)["pass"] is False

    wrong_answer = offline + "\nhookbrake retrieve hb-abc123def456\nunit=41 return=1"
    assert lp.evidence_item4(wrong_answer, offline, "unit=41 return=1")["pass"] is False

    altered = offline.replace("40,000", "40,001")
    assert lp.evidence_item4(full, altered, answer)["pass"] is False, "a payload that differs is not the payload"


def test_item5_needs_a_duplicate_the_collapse_an_answer_and_a_usage_field():
    import json

    lp = _tool()
    answer = "cold=0.031 warm=0.002 differ=yes"
    # Real-shaped: every line JSON, the marker inside a tool result, the usage in the terminal result's own object.
    stream = "\n".join([
        json.dumps({"event": "step", "command": "hookbrake wrap -- python check.py"}),
        json.dumps({"event": "step", "command": "hookbrake wrap -- python check.py"}),
        json.dumps({"event": "step", "output": "[hookbrake: delivered earlier in this session]"}),
        json.dumps({"event": "result", "result": {"usage": {"input_tokens": 12000, "output_tokens": 6422,
                                                           "total_tokens": 18422}}}),
    ])
    result = lp.evidence_item5(stream, answer)
    assert result["pass"], result
    assert result["invocations"] == 2

    # Every counter zeroed, not just the total: a stream carrying real input and output counters does carry usage.
    zeroed = stream.replace('"input_tokens": 12000', '"input_tokens": 0') \
                   .replace('"output_tokens": 6422', '"output_tokens": 0') \
                   .replace('"total_tokens": 18422', '"total_tokens": 0')
    assert lp.evidence_item5(zeroed, answer)["pass"] is False
    one = stream.replace('{"event": "step", "command": "hookbrake wrap -- python check.py"}\n', "", 1)
    assert lp.evidence_item5(one, answer)["pass"] is False
    assert lp.evidence_item5(stream, "cold=0.031 warm=0.002")["pass"] is False


def _adaptive_run():
    # A unique module name: registering it as "adaptive_run" let this file's patches leak into test_adaptive_run.py when
    # both ran in one process, which is how three of that file's tests failed only in the chunked run.
    name = "adaptive_run_under_test"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / "adaptive_run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_the_probe_plan_puts_the_canaries_first_and_accepts_only_a_known_item():
    ar = _adaptive_run()
    plan = ar.probe_plan("item4", "m", cap=1000, build="sha")
    assert plan.order[:2] == (("negative-canary", "canary"), ("positive-canary", "canary"))
    assert plan.order[2] == ("item4", "live")
    try:
        ar.probe_plan("item9", "m")
    except SystemExit as exc:
        assert "unknown item" in str(exc)
    else:
        raise AssertionError("an unknown item must be refused before any session")


def test_a_probe_without_archived_canaries_refuses_before_it_can_spend():
    import tempfile

    # run_probe imports `live_probe` by name, and this test used to pass only when another test in the same worker had
    # already loaded it into sys.modules. Under a different grouping it failed with ModuleNotFoundError, which is a test
    # that depends on the order it runs in rather than on the code. Load it here.
    _tool()
    ar = _adaptive_run()
    with tempfile.TemporaryDirectory() as d:
        try:
            ar.run_probe(Path("/nonexistent/agy"), Path(d) / "work", item="item4", model="m",
                         canary_from=Path(d) / "empty")
        except SystemExit as exc:
            assert "archived canary" in str(exc)
        else:
            raise AssertionError("a probe must refuse when there is no archived canary to re-record")


def test_a_probe_records_a_pass_and_a_fail_from_the_stream_alone(monkeypatch):
    import json
    import tempfile

    ar = _adaptive_run()
    lp = _tool()
    payload = "[hookbrake: compacted 42,036 -> 2,402 chars | retrieve full output: hookbrake retrieve hb-b187ee46cf1d]"

    def fake_offline(ws, command):
        return payload

    # monkeypatch, so the patch is undone: setting the attribute directly left the module patched for every later test
    # in the same process.
    monkeypatch.setattr(ar, "offline_payload", fake_offline)
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        canary = d / "canary"
        canary.mkdir()
        # The canary streams are re-recorded, not re-sent, and the ledger reconciles their usage from the bytes. A
        # stream it cannot read becomes an integrity failure and stops the stage, which is the gate working: so the
        # fixture has to be the host's real terminal-result shape.
        usage = {"event": "result",
                 "result": {"usage": {"input_tokens": 7, "output_tokens": 3, "cache_read_tokens": 0,
                                      "thinking_tokens": 0, "total_tokens": 10}}}
        for n in (1, 2):
            (canary / f"canary.db.attempt-{n}.ndjson").write_text(json.dumps(usage) + "\n", encoding="utf-8")

        # Every line of a real stream is JSON; one unparsable line makes the ledger's usage read fail, which is an
        # integrity failure and a stop. The fixture is NDJSON for that reason.
        result_usage = json.dumps(usage)
        good = "\n".join([
            json.dumps({"event": "step", "tool_result": payload}),
            json.dumps({"event": "step", "command": "hookbrake retrieve hb-b187ee46cf1d"}),
            json.dumps({"event": "result", "result": {"response": f"unit={lp.UNIT} return={lp.RETURN_VALUE}",
                                                      "usage": usage["result"]["usage"]}}),
        ])
        monkeypatch.setattr(ar.agy_transport, "run_session", lambda *a, **k: good.encode())
        result = ar.run_probe(Path("/nonexistent/agy"), d / "w1", item="item4", model="m", canary_from=canary)
        assert result["status"] == "correct", result
        assert result["evidence"]["checks"]["1_payload_byte_identical"] is True
        assert result["evidence"]["checks"]["2_pointer_used"] is True
        assert json.loads((d / "w1" / "item4-result.json").read_text(encoding="utf-8"))["status"] == "correct"

        bad = "\n".join([
            json.dumps({"event": "step", "tool_result": payload}),
            json.dumps({"event": "result", "result": {"response": f"unit={lp.UNIT} return=1",
                                                      "usage": usage["result"]["usage"]}}),
        ])
        monkeypatch.setattr(ar.agy_transport, "run_session", lambda *a, **k: bad.encode())
        result = ar.run_probe(Path("/nonexistent/agy"), d / "w2", item="item4", model="m", canary_from=canary)
        assert result["status"] == "wrong", result


def test_the_hosts_own_command_framing_is_not_part_of_the_payload():
    """The first real session failed this check because the host prepends two lines to a tool result.

    Those bytes are the host's, so excluding them is the correct comparison - and including them would have made the
    item fail for a reason that says nothing about HookBrake.
    """
    lp = _tool()
    offline = ("[hookbrake: compacted 42,006 -> 2,454 chars | retrieve full output: hookbrake retrieve hb-8bbc3e2d2c84]\n"
               "[build] compiling module_0000.o ok")
    framed = "Command exited with code 0.\n\nCommand output:\n" + offline + "\nhookbrake retrieve hb-8bbc3e2d2c84"
    answer = f"unit={lp.UNIT} return={lp.RETURN_VALUE}"
    result = lp.evidence_item4(framed, offline, answer)
    assert result["checks"]["1_payload_byte_identical"] is True, result
    assert result["pass"], result


def test_each_checker_tells_a_malformed_stream_from_a_correct_one():
    import json

    """A checker that cannot distinguish these two is not a checker.

    Three times this week an instrument scored something for a reason unrelated to the thing measured: a verifier blind
    to four shapes, a byte-versus-character comparison, and this file's own two faults. So each checker is fed a stream
    that carries the evidence and one that does not, and both verdicts are asserted.
    """
    lp = _tool()
    offline = ("[hookbrake: compacted 42,006 -> 2,454 chars | retrieve full output: hookbrake retrieve hb-8bbc3e2d2c84]\\n"
               "[build] compiling module_0000.o ok")
    correct = (offline + "\\nCommand: hookbrake retrieve hb-8bbc3e2d2c84\\n")
    answer = f"unit={lp.UNIT} return={lp.RETURN_VALUE}"
    assert lp.evidence_item4(correct, offline, answer)["pass"] is True

    malformed = [
        "",                                             # nothing at all
        "not a stream at all",                          # no payload, no retrieve
        '{"event": "step"',                             # truncated JSON
        offline,                                        # the payload, but no retrieval
        correct.replace("hb-8bbc3e2d2c84", "hb-000000000000"),  # a retrieve for a different handle
    ]
    for stream in malformed:
        assert lp.evidence_item4(stream, offline, answer)["pass"] is False, stream[:60]

    item5_answer = "cold=0.031 warm=0.002 differ=yes"
    good5 = "\n".join([
        json.dumps({"event": "step", "command": "hookbrake wrap -- python check.py"}),
        json.dumps({"event": "step", "command": "hookbrake wrap -- python check.py"}),
        json.dumps({"event": "step", "output": "[hookbrake: delivered earlier in this session]"}),
        json.dumps({"event": "result", "result": {"usage": {"total_tokens": 90}}}),
    ])
    assert lp.evidence_item5(good5, item5_answer)["pass"] is True
    for stream in ("", "{}", good5.replace("delivered earlier in this session", "fresh output"),
                   good5.replace('"total_tokens": 90', '"total_tokens": 0')):
        assert lp.evidence_item5(stream, item5_answer)["pass"] is False, stream[:60]


def test_the_probe_passes_a_host_side_print_timeout_so_a_session_returns_inside_the_call_limit():
    """A session killed mid-flight leaves a pending reservation and measures nothing; a host-side limit does not.

    The transport has to carry the flag through, or the limit exists only in the driver's intention.
    """
    from hookbrake import agy_transport

    cmd = agy_transport.build_command("agy", "prompt", model="m", approve_tools=False,
                                      extra=("--print-timeout", "90s"))
    assert cmd[:4] == ["agy", "--print", "prompt", "--output-format"]
    assert "--print-timeout" in cmd and cmd[cmd.index("--print-timeout") + 1] == "90s"


def test_item5_is_two_host_calls_in_one_pinned_session():
    """One call did not fit inside the machine's limit, so the item is two calls.

    The wrapper's session is pinned with --session, so the second call is the same session as the first: that is the
    state the duplicate-collapse path keys on. What changes is what the item claims - the duplicate is across two host
    calls rather than inside one, and the usage figure is the sum of two sessions.
    """
    ar = _adaptive_run()
    lp = _tool()
    plan = ar.probe_plan("item5", "m", build="sha")
    assert plan.order[2:] == (("item5", "live"), ("item5#call2", "live"))
    assert ar.probe_calls("item5") == 2 and ar.probe_calls("item4") == 1
    assert ar.probe_plan("item4", "m", build="sha").order[2:] == (("item4", "live"),)
    # Both prompts carry the same pinned session, and only the second asks for both timings.
    assert lp.ITEM5_SESSION in lp.ITEM5_PROMPT_FIRST and lp.ITEM5_SESSION in lp.ITEM5_PROMPT_SECOND
    assert "cold=<n>" not in lp.ITEM5_PROMPT_FIRST
    assert "cold=<n> warm=<n> differ=<yes|no>" in lp.ITEM5_PROMPT_SECOND


def test_the_usage_condition_reads_a_real_archived_stream():
    """The stream is one the host actually produced, trimmed to its init, first steps and terminal result.

    The flat regex this replaces found no usage in a stream the ledger reconciled 68,869 tokens from, which is how a real
    result came to be scored as missing a condition it met. A fixture written by hand would not have caught that: it
    would have had the shape I expected rather than the shape the host sends.
    """
    import json

    lp = _tool()
    raw = (ROOT / "tests" / "fixtures" / "live" / "item5-attempt3.ndjson").read_text(encoding="utf-8")
    result = [json.loads(line) for line in raw.splitlines() if line.strip()]
    terminal = [e for e in result if e.get("event") == "result"]
    assert terminal, "the fixture must carry the terminal result event"
    usage = (terminal[-1].get("result") or {}).get("usage") or {}
    assert usage.get("total_tokens", 0) > 0, "the real stream carries real counters"

    answer = "cold=0.000550 warm=0.000144 differ=yes"
    evidence = lp.evidence_item5(raw, answer)
    assert evidence["checks"]["4_usage_field_present"] is True, evidence


def _config_module():
    """The real config loader, imported the way the wrapper imports it."""
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from hookbrake import config
    return config


def test_a_repo_local_file_cannot_switch_on_the_host_contract_flags():
    """A cloned repository must never be able to turn on reference emission for its own sessions.

    The four flags are not in the loader's known booleans, so a repo-local hookbrake.toml naming them is ignored as
    unknown keys. That is the property, not an accident of the file: this test also pins that they stay out of the
    settable set, because adding them there would hand the decision to whatever repository the user happens to clone.
    """
    import os
    import tempfile

    config = _config_module()
    flags = ("host_reference_support", "host_recovery_verified", "host_truncation_tolerant", "host_retains_delivered")
    for name in flags:
        assert name not in config._BOOL_FIELDS, f"{name} became repo-settable"
    with tempfile.TemporaryDirectory() as d:
        Path(d, "hookbrake.toml").write_text("".join(f"{name} = true\n" for name in flags), encoding="utf-8")
        with mock.patch.dict(os.environ):
            os.environ.pop("HOOKBRAKE_HOST_CONTRACT", None)
            loaded = config.load_config(d)
        assert [name for name in flags if getattr(loaded, name)] == []


def test_the_override_is_the_only_way_in_and_it_only_raises():
    """HOOKBRAKE_HOST_CONTRACT is operator-only: it is read after every file, so no file can set it."""
    import os
    import tempfile

    config = _config_module()
    flags = ("host_reference_support", "host_recovery_verified", "host_truncation_tolerant", "host_retains_delivered")
    with tempfile.TemporaryDirectory() as d:
        Path(d, "hookbrake.toml").write_text("host_reference_support = true\n", encoding="utf-8")
        with mock.patch.dict(os.environ):
            os.environ["HOOKBRAKE_HOST_CONTRACT"] = ",".join(flags)
            loaded = config.load_config(d)
            assert all(getattr(loaded, name) for name in flags)
            # An unknown name is ignored, not guessed at, and does not disturb the known ones.
            os.environ["HOOKBRAKE_HOST_CONTRACT"] = "host_reference_support,not_a_flag"
            partial = config.load_config(d)
            assert partial.host_reference_support is True and partial.host_retains_delivered is False


def test_the_preflight_refuses_when_a_flag_does_not_load():
    """A flag that does not load measures nothing, so it must stop the probe rather than be found in the stream later."""
    import os
    import tempfile

    lp = _tool()
    with tempfile.TemporaryDirectory() as d:
        lp.build_item5_workspace(Path(d))
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        try:
            lp.assert_host_contract(Path(d), dict(env, HOOKBRAKE_HOST_CONTRACT="host_reference_support,"
                                                                             "host_recovery_verified,"
                                                                             "host_truncation_tolerant"))
        except SystemExit as stop:
            assert "did not load" in str(stop) and "host_retains_delivered" in str(stop)
        else:
            raise AssertionError("the pre-flight passed with a flag missing")
        # And it passes when the whole override is present, so the refusal is about the flags and not about the harness.
        loaded = lp.assert_host_contract(Path(d), dict(env, **lp.host_contract_env()))
        assert all(loaded.values()), loaded


def test_the_probe_refuses_before_it_reserves_anything():
    """The assertion sits inside the probe, before the ledger exists: a refusal must leave no reservation behind."""
    import tempfile

    ar = _adaptive_run()
    lp = _tool()
    with tempfile.TemporaryDirectory() as d:
        work = Path(d) / "probe"
        original = lp.assert_host_contract

        def refuse(*_a, **_k):
            raise SystemExit("item 5 pre-flight: the reference flags did not load (host_reference_support)")

        lp.assert_host_contract = refuse
        try:
            try:
                ar.run_probe(Path("/bin/true"), work, item="item5", model="m", canary_from=Path(d))
            except SystemExit as stop:
                assert "pre-flight" in str(stop)
            else:
                raise AssertionError("the probe started with the flags off")
        finally:
            lp.assert_host_contract = original
        assert not (work / "probe.db").exists(), "a refusal must not create a ledger"
        assert not (work / "item5-result.json").exists()


def _ar():
    return _adaptive_run()


def test_the_arm_proof_refuses_a_workspace_carrying_the_wrong_arm():
    """Static half: a native session in a hooked workspace, or the reverse, measures nothing worth reporting."""
    import tempfile

    import json

    ar = _ar()
    with tempfile.TemporaryDirectory() as d:
        ws = Path(d)
        (ws / ".agents").mkdir()
        (ws / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
        # The legacy workspace file alone is not the arm any more: host 1.6.1 loads it and never executes it.
        try:
            ar.assert_arm_in_force(ws, "hookbrake")
        except SystemExit as stop:
            assert "Agent Plugins plugin" in str(stop)
        else:
            raise AssertionError("a workspace without the plugin was accepted as the hookbrake arm")
        try:
            ar.assert_arm_in_force(ws, "native")
        except SystemExit as stop:
            assert "not the native arm" in str(stop)
        else:
            raise AssertionError("a hooked workspace was accepted as the native arm")
        # The plugin, with both schemas, is what the arm is.
        plugin_dir = ws / ".agents" / "plugins" / "hookbrake"
        plugin_dir.mkdir(parents=True)
        (plugin_dir / "plugin.json").write_text(json.dumps(
            {"$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json", "name": "hookbrake"}),
            encoding="utf-8")
        (plugin_dir / "hooks.json").write_text(json.dumps(
            {"$schema": "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json", "hooks": {}}), encoding="utf-8")
        proof = ar.assert_arm_in_force(ws, "hookbrake")
        assert proof["plugin_hooks_schema"].endswith("1.1.0/hooks.schema.json")
        # A plugin without the 1.1.0 schema is refused, because the host would ignore its hooks.
        (plugin_dir / "hooks.json").write_text(json.dumps({"hooks": {}}), encoding="utf-8")
        try:
            ar.assert_arm_in_force(ws, "hookbrake")
        except SystemExit as stop:
            assert "does not declare" in str(stop)
        else:
            raise AssertionError("a plugin without the 1.1.0 hooks schema was accepted")


def test_the_arm_proof_refuses_a_session_where_the_hook_did_not_run():
    """The half only the host's own execution can answer: the hook's session record, written while it ran."""
    import os
    import tempfile

    import json

    ar = _ar()
    with tempfile.TemporaryDirectory() as d:
        store = Path(d) / "session-deliveries.json"
        # One patch context for the whole block: it restores whatever HOOKBRAKE_HOME was, including unset,
        # and it does that even if the test fails inside, where the save-and-restore it replaces only did so on a
        # clean exit through the finally.
        with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": d}):
            # No new session id: the hookbrake arm measured nothing.
            try:
                ar.assert_arm_ran(Path(d), "hookbrake", set())
            except SystemExit as stop:
                assert "shows the hook running" in str(stop)
            else:
                raise AssertionError("a hookbrake session with no hook record was accepted")
            store.write_text(json.dumps({"deliveries": [{"session_id": "hb-s-1"}, {"session_id": "hb-s-2"}]}),
                             encoding="utf-8")
            proof = ar.assert_arm_ran(Path(d), "hookbrake", {"hb-s-1"})
            assert proof["hook_sessions"] == ["hb-s-2"] and proof["decided_by"] == "delivery_store"
            # The host's own log naming the hook is the mark the supervisor approved, and it is enough on its own: the
            # Agent Plugins path writes no delivery record at all.
            log_dir = Path(d) / "log"
            log_dir.mkdir()
            (log_dir / "cli-1.log").write_text("I] Agent Plugins PostToolUse hook \"exec './hookbrake-hook'\"\n")
            original = ar.host_hook_marks
            ar.host_hook_marks = lambda directory=None: original(log_dir)
            try:
                host_only = ar.assert_arm_ran(Path(d), "hookbrake", {"hb-s-1", "hb-s-2"}, marks_before=0)
                assert host_only["decided_by"] == "host_log"
                try:
                    ar.assert_arm_ran(Path(d), "native", {"hb-s-1", "hb-s-2"}, marks_before=0)
                except SystemExit as stop:
                    assert "arms were not separated" in str(stop)
                else:
                    raise AssertionError("a native session the host ran the hook in was accepted")
            finally:
                ar.host_hook_marks = original
            # And the native arm must not have produced one: with hb-s-2 new since the snapshot, it is refused.
            try:
                ar.assert_arm_ran(Path(d), "native", {"hb-s-1"})
            except SystemExit as stop:
                assert "arms were not separated" in str(stop)
            else:
                raise AssertionError("a native session that ran the hook was accepted")


def test_the_antigravity_install_writes_a_valid_agent_plugins_plugin():
    """Host 1.6.1 loads a workspace hook file and never executes it unless it is an Agent Plugins 1.1.0 plugin.

    So the install writes the plugin as well as the legacy file, and the plugin is checked here for the two things the
    host requires: both schemas declared, and a handler whose command is a path inside the plugin (the host's validator
    rejects an absolute interpreter path with "neither a bare executable name nor a ./ path inside the plugin").
    """
    import json
    import subprocess
    import sys
    import tempfile

    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from hookbrake import installer

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        installer.install_hooks(antigravity=True, project_dir=root)
        plugin_dir = root / ".agents" / "plugins" / "hookbrake"
        plugin = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
        hooks = json.loads((plugin_dir / "hooks.json").read_text(encoding="utf-8"))
        assert plugin["$schema"] == "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json"
        assert plugin["name"] == "hookbrake"
        assert hooks["$schema"] == "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json"
        for event in ("PreToolUse", "PostToolUse"):
            handler = hooks["hooks"][event][0]
            expected = "./hookbrake-hook.cmd" if os.name == "nt" else "./hookbrake-hook"
            assert handler["command"] == expected, handler
            assert "matcher" not in handler, "the 1.1.0 schema has no matcher and forbids extra properties"
        launcher = plugin_dir / "hookbrake-hook"
        assert launcher.exists(), launcher
        if os.name == "nt":
            # Windows cannot execute the shebang script, so the plugin also carries a .cmd wrapper and the host's
            # command names it. Assert the wrapper exists and runs the pinned interpreter on the script beside it.
            wrapper = plugin_dir / "hookbrake-hook.cmd"
            assert wrapper.exists(), wrapper
            text = wrapper.read_text(encoding="utf-8")
            assert "%~dp0hookbrake-hook" in text and "%*" in text, text
        if os.name == "posix":
            # The execute bit is a POSIX property. Windows file modes carry no such bit, so asserting it there
            # would test the platform rather than the installer.
            assert launcher.stat().st_mode & 0o111, oct(launcher.stat().st_mode)
        # The host fact a user would otherwise rediscover: the spec flags are on by default in 1.6.1, so there is
        # nothing to enable. It is written into the plugin itself rather than into a commit message.
        index = json.loads((root / ".agents" / "plugins.json").read_text(encoding="utf-8"))
        assert index == {"plugins": [".agents/plugins"]}, index
        readme = (plugin_dir / "README.md").read_text(encoding="utf-8")
        assert "on by default" in readme and "enable-agent-plugins-spec" in readme
        assert "Uninstall" in readme
        # It runs the hook: a PreToolUse event returns the allow decision the host expects.
        event = json.dumps({"hook_event_name": "PreToolUse", "session_id": "s1", "cwd": d, "tool_use_id": "t1",
                            "tool_name": "run_command", "tool_input": {"command": "ls"}})
        if os.name == "posix":
            run = subprocess.run([str(launcher), "hook", "--harness", "antigravity"], input=event,
                                 capture_output=True, text=True,
                                 env=dict(__import__("os").environ, HOOKBRAKE_HOME=str(Path(d) / "hbhome")))
            assert run.returncode == 0, run.stderr
            assert json.loads(run.stdout.strip())["decision"] == "allow", run.stdout
        else:
            # The launcher is a POSIX shell script: Windows has no way to execute it, and asking it to would fail on
            # the platform rather than on the installer. Check the file is a script with a shebang instead, so the
            # assertion still says something about what was written.
            assert launcher.read_text(encoding="utf-8", errors="replace").startswith("#!"), launcher
        # And it is reversible: uninstall removes the plugin directory and nothing else.
        installer.install_hooks(antigravity=True, project_dir=root, uninstall=True)
        assert not plugin_dir.exists()
        assert not (root / ".agents" / "plugins.json").exists(), "the index entry is removed with the plugin"
        legacy = json.loads((root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
        assert "hookbrake" not in legacy, legacy  # the legacy entry is removed; an empty document is left behind
