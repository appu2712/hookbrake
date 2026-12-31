"""Behavioral acceptance, not inventory string matching."""

import os

import pytest

from hookbrake import actionlog, cli, profit, ratelimit, wrapper
from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.circuit_breaker import _hash_args
from hookbrake.config import load_config
from hookbrake.firewall import check_pre_tool_firewall
from hookbrake.state import StateStore



#: The read command this test drives, named per platform. `type` is the Windows shell's reader and is recognised by
#: `compactor._READ_CMD_RE` alongside `cat`, so the rule is exercised on both platforms rather than declared POSIX-only.
# `type` is a cmd builtin, not a program, so on Windows the command has to go through the shell - running ["type", path]
# directly fails with 127. The classifier reads the command string either way, which is what this test is about.
READ_CMD = ["cmd", "/c", "type"] if os.name == "nt" else ["cat"]

def _home(tmp_path, monkeypatch, cfg=''):
    home=tmp_path/'hb'
    home.mkdir(exist_ok=True)
    monkeypatch.setenv('HOOKBRAKE_HOME', str(home))
    monkeypatch.delenv('HOOKBRAKE_DB', raising=False)
    monkeypatch.chdir(tmp_path)
    (home/'config.toml').write_text(cfg)
    return home


def test_action_log_keep_archives_applies_to_cli_rotation(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    for _ in range(2):
        assert actionlog.append(home,'s','Read','synthetic','allow')
        assert cli.main(['log','rotate'])==0
    assert len(actionlog.archives(home)) == 2  # default does not prune at one
    (home/'config.toml').write_text('action_log_keep_archives = 1\n')
    assert actionlog.append(home,'s','Read','synthetic','allow')
    assert cli.main(['log','rotate'])==0
    assert len(actionlog.archives(home)) == 1


def test_command_aware_hard_cap_chars_changes_read_passthrough(tmp_path, monkeypatch, capfd):
    home = _home(tmp_path, monkeypatch, 'digest_min_chars=0\n')
    # A name the read-side allowlist does not carry (2026-12-31): a read of *.txt or an extensionless name is
    # digestible now, so the "never" class this test exercises needs a name that is not a log.
    p = tmp_path/'ordinary.py'
    # Repetitive file data, not classified as a build or test log.
    p.write_text('# ordinary fixture record\n' * 600)
    cmd = [*READ_CMD, str(p)]
    assert wrapper.run_wrapped_command(cmd, cwd=str(tmp_path)) == 0
    # The reader passes the file through unchanged, and on Windows the file itself is CRLF; the comparison is
    # about the read passing through, not about which line ending the platform writes.
    assert capfd.readouterr().out.replace('\r\n', '\n') == p.read_text(encoding='utf-8')
    (home/'config.toml').write_text('digest_min_chars=0\ncommand_aware_hard_cap_chars=1000\n')
    assert wrapper.run_wrapped_command(cmd, cwd=str(tmp_path)) == 0
    got = capfd.readouterr().out
    assert len(got) < len(p.read_text(encoding='utf-8')) and 'hookbrake' in got


def test_profit_gate_calls_after_controls_model_decision(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    cfg=load_config()
    assert cfg.profit_gate is False
    (home/'config.toml').write_text('profit_gate=true\nprofit_gate_calls_after=1\n')
    low=load_config()
    (home/'config.toml').write_text('profit_gate=true\nprofit_gate_calls_after=15\n')
    high=load_config()
    assert low.profit_gate and high.profit_gate
    assert not profit.gate(10_000,2_000,low.profit_gate_calls_after, 130_000, 90).compact
    assert profit.gate(10_000,2_000,high.profit_gate_calls_after, 130_000, 90).compact


def _event(kind, data, session='s'):
    return HookEvent(HarnessType.CLAUDE,'pre_tool',session,kind,data,cwd='')


def test_rate_limit_repeat_count_moves_trigger(tmp_path, monkeypatch):
    home=_home(tmp_path,monkeypatch,'rate_limit_warning=true\nrate_limit_repeat_count=5\n')
    store=StateStore(home/'state.db')
    data={'command':'echo synthetic'}
    for sid in ('higher','default'):
        for _ in range(2):
            store.record_call(sid,'Bash',_hash_args('Bash',data),'')
    assert not ratelimit.repeat_warning(_event('Bash',data,'higher'),store,load_config())
    (home/'config.toml').write_text('rate_limit_warning=true\n')
    assert '3 times' in ratelimit.repeat_warning(_event('Bash',data,'default'),store,load_config())


def test_ratelimit_failure_path_preserves_normal_result(tmp_path, monkeypatch):
    _home(tmp_path,monkeypatch,'rate_limit_warning=true\n')
    got = check_pre_tool_firewall(_event('Bash',{'command':'echo normal'}),load_config())
    assert got.allowed
    assert ratelimit.repeat_warning(_event('Bash',{'command':'echo normal'}),None,load_config()) == ''


def test_protected_paths_positive_and_negative_use_real_firewall(tmp_path, monkeypatch):
    _home(tmp_path,monkeypatch,'protected_paths=["/synthetic/keep"]\n')
    cfg=load_config()
    blocked=check_pre_tool_firewall(_event('Write',{'file_path':'/synthetic/keep/note.txt'}),cfg)
    allowed=check_pre_tool_firewall(_event('Write',{'file_path':'/synthetic/other/note.txt'}),cfg)
    assert blocked.action=='deny' and blocked.rule_id=='protected-path'
    assert allowed.action=='allow'


def test_protected_paths_malformed_config_declines_setup(tmp_path, monkeypatch):
    import pytest
    from hookbrake.config import ConfigError
    _home(tmp_path,monkeypatch,'protected_paths=[\n')
    with pytest.raises(ConfigError):
        load_config()


def test_new_rerun_directory_is_owner_only(tmp_path):
    import os
    import stat
    from hookbrake.rerun_delta import save_current
    if os.name != 'posix':
        import pytest
        pytest.skip('POSIX mode bits')
    state = tmp_path/'rerun'
    save_current(state,'session',str(tmp_path),'pytest',{'sample':'failure signature'})
    assert stat.S_IMODE(state.stat().st_mode)==0o700
