import sys, os, json, random, tempfile
sys.path.insert(0,'/downloads/hookbrake/src')
os.environ["HOOKBRAKE_HOME"]=tempfile.mkdtemp(prefix="fz-")
from hookbrake.adapters import parse_hook_event
from hookbrake.firewall import check_pre_tool_firewall
from hookbrake.config import HookBrakeConfig
random.seed(3)
VALUES = [None, 0, 1, -1, True, False, "", " ", "ls", [], {}, [1,2], {"a":1}, 3.5, "rm -rf /",
          "a"*100, "\x00", "\u2028", "\n\n", "x"*5000, "true", "<REDACTED:X:1>"]
TOOLS = ["Bash","bash","shell","run_command","write","edit","read","Read","Write","mcp__fs__delete","","UNKNOWN",None,1,["Bash"]]
KEYS = ["command","CommandLine","file_path","path","Path","content","old_string","new_string","edits","target_file"]
crash = 0; tested = 0
c = HookBrakeConfig()
for i in range(4000):
    tool = random.choice(TOOLS)
    ti = {}
    for k in random.sample(KEYS, random.randint(0,3)):
        ti[k] = random.choice(VALUES)
    payload = {"session_id": random.choice(["s","",None,123,"../x"]),
               "hook_event_name": random.choice(["PreToolUse","PostToolUse",None,""]),
               "tool_name": tool, "tool_input": ti, "cwd": random.choice(["/tmp","",None,"/nonexistent/x"]),
               "tool_response": random.choice([None, "out", {"stdout":"o","exitCode":1}, [1,2], 5, {"content":[{"text":"x"}]}])}
    raw = json.dumps(payload); tested += 1
    try:
        ev = parse_hook_event(raw, harness_hint="auto")
        check_pre_tool_firewall(ev, c)
    except Exception as e:
        crash += 1
        if crash <= 6:
            print("CRASH:", type(e).__name__, str(e)[:120]); print("   payload:", raw[:300])
print(f"in-process pre-tool fuzz: {tested} payloads, {crash} exceptions")
shapes = [
 '{"tool_input": {"command": ["rm","-rf","/"]}}',
 '{"tool_input": "rm -rf /"}',
 '{"tool_input": {"command": {"x":1}}}',
 '{"tool_input": {"command": 42}}',
 '{"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}}',
 '{"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}, "hook_event_name": "PreToolUse"}',
 '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"rm -rf /"},"session_id":["x"]}',
]
for s in shapes:
    try:
        ev = parse_hook_event(s); r = check_pre_tool_firewall(ev, c)
        print(f"{r.action:6s} {r.rule_id:20s} <- {s[:80]}")
    except Exception as e:
        print("EXC", type(e).__name__, e, "<-", s[:80])
