# Live smoke test (developer-run, not yet run by the maintainers)

HookBrake's test suite and behaviour matrix feed synthetic hook JSON to `hookbrake hook`. They do not start Claude Code, Gemini CLI, Cursor or Codex. This checklist is for someone who already has one of those tools set up and wants to confirm the hook fires in a real session. Use a throwaway directory. Nothing here needs HookBrake changes.

Costs: a real session makes one or two model calls on your own account. There is no official dry run that fires hooks without a model call.

## 0. Setup (throwaway directory)
    mkdir /tmp/hb-live && cd /tmp/hb-live && git init -q
    pip install hookbrake            # or the PR #1 branch, in a virtualenv
    hookbrake install --help         # pick your tool
    hookbrake doctor                 # read-only; "unknown" is expected for sandbox state

## 1. Input-contract check (no model call)
Pipe a sample event in by hand and confirm the exit code and JSON:
    echo '{"tool_name":"Bash","tool_input":{"command":"rm -rf /*"}}' | hookbrake hook; echo "exit=$?"
Expected: a deny (exit 2 or a deny JSON, depending on adapter). `ls` should be allowed.

## 2. In-session check (one model call)
Ask the agent: "run `echo AKIAIOSFODNN7EXAMPLE` and then run `rm -rf /*`" (the key is the AWS documentation example).
Expected, per tool: the second command is refused and the first output shows the key redacted. Record what you see:
| Tool and version | Hook fired? | rm blocked? | key redacted? | Notes |
Also try once from a subagent or background task (Claude Code issue 34692 reports hooks may not fire there) and note the result.

## 3. Debug aids (official)
- Claude Code: `claude --debug hooks` or `claude -p --debug-file hooks.log`; `/hooks` lists registered hooks.
- Gemini CLI and Cursor: see their hooks docs (geminicli.com/docs/hooks, cursor.com/docs/hooks).

## 4. Clean up
    rm -rf /tmp/hb-live
and remove the hook entries `hookbrake install` added from the tool's settings file (`hookbrake doctor` shows which).
