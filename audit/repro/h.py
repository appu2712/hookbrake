"""Shared harness for the HookBrake behaviour audit."""
import os, sys, json, tempfile, shutil, itertools, subprocess, time
sys.path.insert(0, "/downloads/hookbrake/src")
os.environ.setdefault("HOOKBRAKE_HOME", tempfile.mkdtemp(prefix="hbhome-"))
from hookbrake.config import HookBrakeConfig, load_config, ConfigError
from hookbrake.adapters import HookEvent, HarnessType
from hookbrake.firewall import check_pre_tool_firewall

def cfg(**kw):
    c = HookBrakeConfig()
    for k, v in kw.items():
        setattr(c, k, v)
    return c

def fw(cmd, tool="Bash", cfgobj=None, tool_input=None):
    """Run the pre-tool firewall the way the hook does (minus CLI plumbing)."""
    c = cfgobj or cfg()
    ti = tool_input if tool_input is not None else {"command": cmd}
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s",
                   tool_name=tool, tool_input=ti, cwd=os.getcwd())
    try:
        r = check_pre_tool_firewall(ev, c)
        return r.action, r.rule_id, r.reason
    except Exception as e:
        return "EXCEPTION", type(e).__name__, str(e)
