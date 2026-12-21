import json, subprocess, os, sys, time
env = dict(os.environ, HOOKBRAKE_HOME="/tmp/hbmcp")
os.makedirs("/tmp/hbmcp", exist_ok=True)
def session(msgs, timeout=25):
    p = subprocess.run(["/downloads/venv/bin/hookbrake","mcp"], input=msgs, capture_output=True, text=True, env=env, timeout=timeout)
    return p.returncode, p.stdout, p.stderr
def line(o): return json.dumps(o)+"\n"
def call(name, args, rid=1):
    return line({"jsonrpc":"2.0","id":rid,"method":"tools/call","params":{"name":name,"arguments":args}})
init = line({"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"t","version":"1"}}})
print("== baseline ==")
rc,out,err = session(init + line({"jsonrpc":"2.0","id":1,"method":"tools/list"}) + call("hookbrake_check_command", {"command":"rm -rf /"}))
print("rc",rc)
for l in out.splitlines(): print(" ", json.dumps(json.loads(l))[:200])
print("stderr:", err[:150])
print("\n== hostile payloads ==")
cases = {
 "malformed json": "{not json}\n",
 "empty line": "\n\n",
 "batch array": json.dumps([{"jsonrpc":"2.0","id":1,"method":"tools/list"}])+"\n",
 "no id": json.dumps({"jsonrpc":"2.0","method":"tools/list"})+"\n",
 "unknown method": line({"jsonrpc":"2.0","id":1,"method":"nope"}),
 "missing params": line({"jsonrpc":"2.0","id":1,"method":"tools/call"}),
 "params not object": line({"jsonrpc":"2.0","id":1,"method":"tools/call","params":"x"}),
 "unknown tool": call("nope", {}),
 "args wrong type": call("hookbrake_check_command", "string-not-object"),
 "command not string": call("hookbrake_check_command", {"command": 123}),
 "command list": call("hookbrake_check_command", {"command": ["rm","-rf","/"]}),
 "extra props": call("hookbrake_check_command", {"command":"ls","x":1}),
 "huge command 300k": call("hookbrake_check_command", {"command":"a"*300000}),
 "nul byte": call("hookbrake_check_command", {"command":"ls\x00rm -rf /"}),
 "unicode": call("hookbrake_check_command", {"command":"rm -rf /\u0000\uffff"}),
 "retrieve traversal": call("hookbrake_retrieve", {"handle":"hb-../../etc/passwd"}),
 "retrieve neg offset": call("hookbrake_retrieve", {"handle":"hb-000000000000","offset":-5}),
 "retrieve huge limit": call("hookbrake_retrieve", {"handle":"hb-000000000000","limit":10**12}),
 "redact 250k": call("hookbrake_redact_text", {"text":"sk-proj-AbCdEf0123456789AbCdEf0123456789 "*6000}),
 "duplicate keys": '{"jsonrpc":"2.0","id":1,"id":2,"method":"tools/list"}\n',
}
for name, msg in cases.items():
    t0=time.time()
    try:
        rc,out,err = session(init+msg)
    except subprocess.TimeoutExpired:
        print(f"{name:22s} TIMEOUT"); continue
    dt=time.time()-t0
    last = out.splitlines()[-1] if out.splitlines() else ""
    print(f"{name:22s} rc={rc} {dt:5.2f}s last={last[:140]!r} err={err.strip()[:60]!r}")
print("\n== invalid utf8 payload ==")
p = subprocess.run(["/downloads/venv/bin/hookbrake","mcp"], input=init.encode()+b'{"jsonrpc":"2.0","id":9,"method":"tools/call","params":{"name":"hookbrake_check_command","arguments":{"command":"\xff\xfe"}}}\n', capture_output=True, env=env, timeout=25)
print("rc=",p.returncode,"out=",p.stdout[-200:],"err=",p.stderr[-150:])
