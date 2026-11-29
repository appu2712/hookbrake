#!/usr/bin/env python3
"""Validate one experiment run's artifacts against protocol v5.7 (offline, no model).

Inputs (run directory):
  meta.json        - {"arm": "raw"|"wrapped", "exit_code": int, "pinned_model": str,
                      "utility_models": [..], "chat_role": str, "hook_warnings": int,
                      "hook_loading": str (REQUIRED, e.g. "user-settings, workspace untrusted"),
                      "hooks_registered": int (REQUIRED, debug-log registry count, == 2),
                      "provenance": "live"|"mock" (REQUIRED; runner writes it from facts it
                      controls: "mock" whenever a base-URL override was in effect or the
                      endpoint was not the Google API host)}
  stdout.json      - parsed gemini-cli --output-format json object (stats: SessionMetrics)
  hook-log.jsonl   - before/after entries from the arm's hooks
  recording.json   - REQUIRED session recording (ConversationRecord + phase-grouped
                     tool_calls from assemble_recording v2)
  cmds/            - REQUIRED for wrapped runs: archived cmd files the hook named; the
                     validator resolves the logged absolute cmd path to cmds/<basename>
                     inside the run dir so archived runs re-validate anywhere.

Checks (protocol v5.7; missing or ambiguous evidence is NEVER valid or cost-eligible):
  1. exit_code == 0
  2. model allowlist: stats.models keys subset of {pinned} + utility_models; pinned present;
     the declared chat role must appear on the pinned model's provider role table and on
     no other model (a null/empty chat_role is invalid, never a skipped check).
  3. accounting completeness: stats present; per-model api.totalRequests/totalErrors present
     as ints; totalRequests >= 1 and tokens.total > 0 for cost eligibility;
     totalErrors == 0 for cost eligibility.
  4. shell-only before/after correlation; every before-entry carries a non-empty
     original_command (both arms); wrapped arm: every before-entry's rewritten command
     matches the constant wrapper form, and the archived cmd file's bytes equal
     original_command byte-for-byte.
  4b. phase-bound executed-string gate (recording REQUIRED). One tool call == one
     tool_call_id; ids unique; shell groups pair with before-log entries BY INDEX
     (protocol limitation: pairing is positional, single synchronous shell call scope).
     Each id: exactly one "scheduled" snapshot then exactly one terminal snapshot, in
     that order; terminal status must be "success". scheduled.args.command must equal
     the before-log original_command byte-for-byte (both arms). wrapped: terminal
     command matches wrapper form AND equals before-log rewritten byte-for-byte.
     raw: terminal == scheduled == original_command and not wrapper form.
     AfterTool tool_input_command must equal the terminal command byte-for-byte.
     G2 resolved ONLY for pinned rev 60f8082b / 0.73.0-nightly.20261123.gaafdfdfb5,
     single synchronous shell-call case.
  5. hook_warnings key present, int, == 0. stdout.json "error" key non-null => invalid;
     "warnings" non-empty => invalid.
  6. shell_calls >= 1 in BOTH arms.
  7. provenance: missing/unknown => INVALID. "mock" => structural validity allowed but
     cost_eligible is forced False, verdict carries provenance and a synthetic-usage
     note; mock usage never enters cost/usage records. For "live": debug.log (when
     present) must not reference loopback hosts, and stats must not match the mock
     server's fixed token signature. Self-reported meta can still lie: provenance is a
     guard against accidents, not tampering. Mock run dirs live under a separate root
     (runs-mock/); cost aggregation reads only provenance=="live" dirs.
  8. hooks_registered (runner-parsed debug-log registry count) must be present, int,
     and == 2 (the hook count was exactly the silent failure mode of 2026-11-29).

Output: JSON verdict on stdout; exit 0 = valid, exit 1 = invalid (reasons listed).
Artifact parse problems are an invalid verdict with a reason, never a traceback.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

WRAPPER_FORM = re.compile(r"^hookbrake wrap --cmd-file '([A-Za-z0-9_./-]+)'$")
EXPECTED_HOOKS = 2
MOCK_TOKEN_SIGNATURE = {"prompt_per_request": 5, "candidates_per_request": 1}


def _invalid(reason):
    return {"valid": False, "cost_eligible": False, "shell_calls": 0,
            "aftertool_semantics": "unknown", "provenance": "unknown",
            "reasons": [reason], "notes": []}


def validate(run_dir: str) -> dict:
    d = Path(run_dir)
    try:
        meta = json.loads((d / "meta.json").read_text())
        doc = json.loads((d / "stdout.json").read_text())
    except Exception as exc:
        return _invalid(f"artifact parse error: {exc}")
    try:
        log = [json.loads(l) for l in (d / "hook-log.jsonl").read_text().splitlines() if l.strip()]
    except Exception as exc:
        return _invalid(f"artifact parse error (hook-log.jsonl): {exc}")

    reasons = []
    notes = []
    arm = meta.get("arm")
    pinned = meta.get("pinned_model")

    # required meta schema
    if arm not in ("raw", "wrapped", "redactonly"):
        # redactonly (same-wrapper control, compaction disabled via HOOKBRAKE_HOME config)
        # takes the wrapped-arm checks: wrapper-form rewrite + cmd-file binding apply.
        reasons.append(f"meta.arm missing or not one of raw/wrapped/redactonly: {arm!r}")
    if not pinned or not isinstance(pinned, str):
        reasons.append("meta.pinned_model missing or empty")
    allowed = {pinned} | set(meta.get("utility_models", []))
    hl = meta.get("hook_loading")
    if not hl or not isinstance(hl, str):
        reasons.append("meta.hook_loading missing or empty; state how hooks were loaded "
                       "(e.g. 'user-settings, workspace untrusted')")
    provenance = meta.get("provenance")
    if provenance not in ("live", "mock"):
        reasons.append("meta.provenance missing or not live/mock; cost eligibility "
                       "requires explicit usage provenance")
        provenance = "unknown"
    hr = meta.get("hooks_registered")
    if not isinstance(hr, int) or isinstance(hr, bool):
        reasons.append("meta.hooks_registered missing or not an integer")
    elif hr != EXPECTED_HOOKS:
        reasons.append(f"hooks_registered={hr} != {EXPECTED_HOOKS}; run cannot count "
                       "(silent hook-load failure guard)")

    # check 1
    if meta.get("exit_code") != 0:
        reasons.append(f"exit_code={meta.get('exit_code')!r} != 0")

    # check 5
    hw = meta.get("hook_warnings")
    if not isinstance(hw, int) or isinstance(hw, bool):
        reasons.append("meta.hook_warnings missing or not an integer")
    elif hw != 0:
        reasons.append(f"hook_warnings={hw} (fail-open risk)")
    if doc.get("error") is not None:
        reasons.append(f"stdout.json carries a top-level error object: {str(doc['error'])[:200]}")
    if doc.get("warnings"):
        reasons.append(f"stdout.json carries {len(doc['warnings'])} warning(s); ambiguous evidence")

    # check 2/3
    stats = doc.get("stats")
    if not isinstance(stats, dict) or not isinstance(stats.get("models"), dict) or not stats["models"]:
        reasons.append("stats.models missing or empty")
        models = {}
    else:
        models = stats["models"]
    undeclared = sorted(m for m in models if m not in allowed)
    if undeclared:
        reasons.append(f"undeclared model(s) in stats: {undeclared}")
    if pinned and pinned not in models:
        reasons.append(f"pinned model {pinned} absent from stats.models")
    chat_role = meta.get("chat_role")
    if not chat_role or not isinstance(chat_role, str):
        reasons.append("meta.chat_role missing or empty; the provider role table must be "
                       "validated against the declared chat role, no null bypass")
    else:
        for name, m in models.items():
            if chat_role in (m.get("roles") or {}) and name != pinned:
                reasons.append(f"chat role '{chat_role}' carried by non-pinned model {name}")
        if pinned in models and chat_role not in (models[pinned].get("roles") or {}):
            reasons.append(f"chat role '{chat_role}' not found on pinned model {pinned}")

    total_errors = 0
    total_requests = 0
    total_tokens = 0
    schema_ok = True
    for name, m in models.items():
        api = m.get("api")
        tok = m.get("tokens")
        if not isinstance(api, dict) or not isinstance(api.get("totalErrors"), int) \
                or not isinstance(api.get("totalRequests"), int):
            reasons.append(f"model {name}: api.totalRequests/totalErrors missing or not int")
            schema_ok = False
            continue
        if not isinstance(tok, dict) or not isinstance(tok.get("total"), int):
            reasons.append(f"model {name}: tokens.total missing or not int")
            schema_ok = False
            continue
        total_errors += api["totalErrors"]
        total_requests += api["totalRequests"]
        total_tokens += tok["total"]

    # debug.log is required evidence for BOTH provenances once a run counts; the
    # registry count in it must agree with meta.hooks_registered (cross-check of
    # runner-reported meta against the log it came from)
    dbg = d / "debug.log"
    registry_counts = []
    if not dbg.exists():
        reasons.append("debug.log required in the run dir (both provenances)")
    else:
        try:
            registry_counts = [int(x) for x in re.findall(
                r"Hook registry initialized with (\d+) hook entries",
                dbg.read_text(errors="replace"))]
        except OSError:
            pass
        if len(registry_counts) != 1:
            reasons.append(f"expected exactly one hook-registry line in debug.log, "
                           f"found {len(registry_counts)}")
        elif isinstance(hr, int) and not isinstance(hr, bool) and registry_counts[0] != hr:
            reasons.append(f"debug.log registry count {registry_counts[0]} != "
                           f"meta.hooks_registered {hr}")
    # provenance cross-checks independent of self-reported meta (accident guard)
    if provenance == "live":
        if dbg.exists():
            try:
                text = dbg.read_text(errors="replace")
                if "127.0.0.1" in text or "localhost" in text:
                    reasons.append("provenance=live but debug.log references a loopback host")
            except OSError:
                pass
        for name, m in models.items():
            api, tok = m.get("api") or {}, m.get("tokens") or {}
            req = api.get("totalRequests")
            if isinstance(req, int) and req > 0 \
                    and tok.get("prompt") == MOCK_TOKEN_SIGNATURE["prompt_per_request"] * req \
                    and tok.get("candidates") == MOCK_TOKEN_SIGNATURE["candidates_per_request"] * req:
                reasons.append(f"provenance=live but model {name} token stats match the "
                               "synthetic mock signature")
    if provenance == "mock":
        notes.append("synthetic usage; excluded from cost records")

    cost_eligible = (schema_ok and total_errors == 0 and total_requests >= 1
                     and total_tokens > 0 and provenance == "live")

    # check 4: shell-only before/after correlation + wrapper form + archived cmd-file binding
    before = [e for e in log if e.get("event") == "before"]
    after_shell = [e for e in log if e.get("event") == "after" and e.get("tool_name") == "run_shell_command"]
    if len(before) != len(after_shell):
        reasons.append(f"shell before/after count mismatch: {len(before)} vs {len(after_shell)}")
    if len(before) < 1:
        reasons.append("zero shell calls: treatment never ran (both arms require >= 1)")
    for e in before:
        orig = e.get("original_command")
        if not orig or not isinstance(orig, str):
            reasons.append("before-entry lacks a non-empty original_command; "
                           "original-binding impossible (both arms)")
            break
    cmd_binding = "not-checked"
    seen_basenames = set()
    if arm in ("wrapped", "redactonly"):
        cmd_binding = "ok"
        for e in before:
            m = WRAPPER_FORM.match(e.get("rewritten", ""))
            if not m:
                reasons.append(f"wrapped-arm emitted non-wrapper command: {e.get('rewritten')!r}")
                cmd_binding = "failed"
                continue
            logged_path = m.group(1)
            original = e.get("original_command")
            if not original:
                continue  # already reported above
            # the run's live cmds dir must be recorded; the logged path must sit
            # exactly inside it, proving the bytes checked are the bytes executed
            live_dir = meta.get("live_cmds_dir")
            if not live_dir or not isinstance(live_dir, str):
                reasons.append("meta.live_cmds_dir missing; cmd-file binding unverifiable")
                cmd_binding = "failed"
                continue
            if os.path.dirname(logged_path) != live_dir:
                reasons.append(f"logged cmd path outside the run's live cmds dir: {logged_path}")
                cmd_binding = "failed"
                continue
            base = os.path.basename(logged_path)
            if not re.match(r"^cmd-\d{4}-\d+\.sh$", base):
                reasons.append(f"cmd basename does not match cmd-NNNN-PID.sh form: {base}")
                cmd_binding = "failed"
                continue
            if base in seen_basenames:
                reasons.append(f"duplicate cmd basename across calls: {base}")
                cmd_binding = "failed"
                continue
            seen_basenames.add(base)
            local = d / "cmds" / base
            if local.is_symlink() or not local.is_file():
                reasons.append(f"archived cmd file missing or not a regular file: cmds/{base}")
                cmd_binding = "failed"
                continue
            try:
                file_bytes = local.read_bytes()
            except OSError:
                reasons.append(f"archived cmd file unreadable: cmds/{base}")
                cmd_binding = "failed"
                continue
            if file_bytes != original.encode("utf-8", errors="surrogateescape"):
                reasons.append(f"cmd file bytes differ from the model's original command: {logged_path}")
                cmd_binding = "failed"

    # AfterTool semantics (informational; the binding check is in 4b)
    semantics = "unknown"
    if arm == "raw":
        semantics = "n/a (no rewrite)"
    elif after_shell and any("tool_input_command" in e for e in after_shell):
        saw_mutated = saw_original = False
        for i, e in enumerate(after_shell):
            tic = e.get("tool_input_command")
            if tic is None or i >= len(before):
                continue
            if WRAPPER_FORM.match(tic):
                saw_mutated = True
            elif tic == before[i].get("original_command"):
                saw_original = True
        if saw_mutated and saw_original:
            reasons.append("AfterTool tool_input inconsistent across calls (mixed pre/post rewrite)")
        elif saw_mutated:
            semantics = "mutated"
        elif saw_original:
            semantics = "original"

    # check 4b: phase-bound executed-string gate, recording REQUIRED
    rec_path = d / "recording.json"
    if not rec_path.exists():
        reasons.append("session recording absent; executed-command gate unverified")
    else:
        try:
            rec = json.loads(rec_path.read_text())
            tcs = [g for g in rec.get("tool_calls", [])
                   if g.get("name") == "run_shell_command"]
        except Exception as exc:
            return _invalid(f"artifact parse error (recording.json): {exc}")
        ids = [g.get("tool_call_id") for g in tcs]
        if len(ids) != len(set(ids)):
            reasons.append("duplicate tool_call_id in recording shell groups")
        if len(tcs) != len(before):
            reasons.append(f"recording shell-call count {len(tcs)} != before-log {len(before)}")
        for i, g in enumerate(tcs):
            snaps = g.get("snapshots") or []
            sched = [s for s in snaps if s.get("status") == "scheduled"]
            term = [s for s in snaps if s.get("status") not in (None, "scheduled", "awaiting_approval")]
            cid = g.get("tool_call_id")
            if len(sched) != 1 or len(term) != 1:
                reasons.append(f"call {cid}: expected exactly one scheduled and one terminal "
                               f"snapshot, got {len(sched)}/{len(term)}")
                continue
            if snaps.index(sched[0]) > snaps.index(term[0]):
                reasons.append(f"call {cid}: terminal snapshot precedes scheduled snapshot")
                continue
            tstat = term[0].get("status")
            if tstat != "success":
                reasons.append(f"call {cid}: terminal status {tstat!r} "
                               "!= success (error/cancelled/blocked)")
                continue
            sched_cmd = ((sched[0].get("args") or {}).get("command", ""))
            term_cmd = ((term[0].get("args") or {}).get("command", ""))
            orig = before[i].get("original_command") if i < len(before) else None
            if orig and sched_cmd != orig:
                reasons.append(f"scheduled recording command != before-log original_command "
                               f"byte-for-byte: {sched_cmd!r}")
                continue
            if arm in ("wrapped", "redactonly"):
                if not WRAPPER_FORM.match(term_cmd):
                    reasons.append(f"wrapped-arm EXECUTED non-wrapper command: {term_cmd!r}")
                    continue
                if i < len(before) and term_cmd != before[i].get("rewritten"):
                    reasons.append("terminal recording command != before-log rewritten "
                                   f"byte-for-byte: {term_cmd!r}")
                    continue
            elif arm == "raw":
                if WRAPPER_FORM.match(term_cmd):
                    reasons.append("raw-arm executed a wrapper-form command")
                    continue
                if orig and term_cmd != orig:
                    reasons.append(f"raw-arm terminal command != original_command: {term_cmd!r}")
                    continue
            if i < len(after_shell):
                tic = after_shell[i].get("tool_input_command")
                if tic is None:
                    reasons.append(f"after-log entry {i} lacks tool_input_command; "
                                   "executed-command binding fails closed")
                elif tic != term_cmd:
                    reasons.append(f"after-log tool_input_command != terminal recording "
                                   f"command: {tic!r} vs {term_cmd!r}")

    return {
        "valid": not reasons,
        "cost_eligible": cost_eligible and not reasons,
        "total_errors": total_errors,
        "total_requests": total_requests,
        "shell_calls": len(before),
        "cmd_file_binding": cmd_binding,
        "aftertool_semantics": semantics,
        "provenance": provenance,
        "reasons": reasons,
        "notes": notes,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    args = ap.parse_args()
    verdict = validate(args.run_dir)
    print(json.dumps(verdict, indent=2))
    sys.exit(0 if verdict["valid"] else 1)
