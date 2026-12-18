"""Turn-level trace of an archived session stream, for reading one arm against another.

No host calls, no configuration: this reads the ndjson a session already left behind and turns it into a per-turn table
of what the model did, which tool it called, what that tool returned, and what the turn cost.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def turns(path: Path) -> list:
    """One entry per agent turn: its usage, its text, and the tool call it issued, if any."""
    events = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    out, pending = [], None
    for e in events:
        if e.get("event") != "step_update":
            continue
        su = e["step_update"]
        kind, state = su.get("step_type"), su.get("state")
        if kind == "agent_response":
            if su.get("text_delta"):
                if pending is None:
                    pending = {"index": su.get("step_index"), "text": "", "usage": None, "state": "ACTIVE", "tool": None}
                pending["text"] += su["text_delta"]
            if state == "DONE":
                if pending is None:
                    pending = {"index": su.get("step_index"), "text": "", "usage": None, "state": "DONE", "tool": None}
                pending["state"] = "DONE"
                pending["usage"] = su.get("usage")
                pending["duration"] = su.get("duration_seconds")
                out.append(pending)
                pending = None
        elif kind == "tool":
            info = su.get("tool_info") or {}
            entry = {"name": info.get("name"), "params": info.get("parameters"), "output": info.get("output"),
                     "state": state}
            if out and out[-1].get("tool") is None:
                out[-1]["tool"] = entry
            elif out and out[-1].get("tool") is not None and state == "DONE":
                out[-1]["tool"]["output"] = entry["output"]
                out[-1]["tool"]["state"] = state
            else:
                out.append({"index": None, "text": "", "usage": None, "state": "tool-only", "tool": entry})
    return out


def show(path: Path, label: str) -> None:
    print(f"\n=== {label}  ({path.name})")
    for n, t in enumerate(turns(path), 1):
        u = t.get("usage") or {}
        tool = t.get("tool") or {}
        out = tool.get("output") or ""
        params = json.dumps(tool.get("params"))[:200] if tool.get("params") else ""
        text = (t.get("text") or "").replace("\n", " ")[:200]
        print(f"{n:>2}. in={u.get('input_tokens','-'):>6} out={u.get('output_tokens','-'):>5} "
              f"cache={u.get('cache_read_tokens','-'):>6} think={u.get('thinking_tokens','-'):>5} "
              f"| tool={str(tool.get('name','-')):<14} out_chars={len(out):>6}")
        if params:
            print(f"     params: {params}")
        if text:
            print(f"     text: {text}")
        if out:
            print(f"     result: {out.replace(chr(10),' ')[:240]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--attempts", required=True, help="comma separated attempt numbers")
    args = ap.parse_args(argv)
    run = Path(args.run)
    for n in [int(x) for x in args.attempts.split(",")]:
        show(run / f"compare.db.attempt-{n}.ndjson", f"attempt {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
