"""Read-only setup report. It never changes files and never claims containment it cannot verify."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List

from .config import HookBrakeConfig

_TOOLS = {
    "claude": ".claude/settings.json",
    "gemini": ".gemini/settings.json",
    "cursor": ".cursor/hooks.json",
}



def _shim_row(state_home: Path, config: HookBrakeConfig) -> Dict[str, str]:
    """Involuntary mode, as its own row: a different claim about a different mechanism, never merged with the hook's."""
    from . import shimcheck

    if not getattr(config, "shim_enabled", False):
        return {"check": "involuntary mode", "status": "off",
                "detail": "off by default; `hookbrake features enable shim`, then `hookbrake shim run -- <host>`"}
    row = shimcheck.verdict(state_home)
    return {"check": "involuntary mode", "status": shimcheck.WORDS.get(row["state"], row["state"]),
            "detail": row["reason"]}


def run_doctor(home: Path, config: HookBrakeConfig) -> List[Dict[str, str]]:
    """Report what HookBrake can and cannot verify.

    `home` is the user's home directory, which is where the host settings files live. HookBrake's own state does not
    live there: the hook writes it under `config.home_dir` (~/.hookbrake, or HOOKBRAKE_HOME). Passing `home` to the
    state rows made doctor read an empty directory and report "none" on every real install, which is a check that
    reports green because it is looking in the wrong place - the exact defect these rows exist to catch.
    """
    state_home = Path(getattr(config, "home_dir", None) or home)
    rows: List[Dict[str, str]] = []
    for name, rel in _TOOLS.items():
        path = home / rel
        if not path.exists():
            status, note = "not installed", "settings file not found"
        else:
            try:
                text = path.read_text(encoding="utf-8")
                found = "hookbrake" in text
                status = "hook entry present" if found else "not installed"
                note = (
                    "file text mentions hookbrake; HookBrake did not run the tool to confirm the hook fires"
                    if found
                    else "settings file exists and does not mention hookbrake"
                )
            except OSError as exc:
                status, note = "unknown", f"unreadable: {exc.__class__.__name__}"
            except UnicodeDecodeError:
                status, note = "unknown", "unreadable: not valid UTF-8"
        rows.append({"check": f"{name} hook", "status": status, "detail": f"{path}: {note}"})
    rows.append(_shim_row(state_home, config))
    # Where the guard's state actually is, and whether it could be written. A run that could not be guarded by state
    # says so in the moment; this row is how a user finds out afterwards.
    try:
        from .config import workspace_state_dir

        ws_state = workspace_state_dir(Path.cwd(), create=False)
        db_parent = config.db_path.parent
        db_ok = os.access(db_parent if db_parent.exists() else db_parent.parent, os.W_OK)
        degraded = ws_state / "degraded.jsonl" if ws_state else None
        runs = 0
        if degraded and degraded.is_file():
            runs = sum(1 for line in degraded.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
        detail = (f"decisions in {config.db_path} ({'writable' if db_ok else 'NOT writable'}); "
                  f"session files in {ws_state or 'the global home (workspace not writable)'}")
        if runs:
            detail += f"; {runs} run(s) could not be guarded by state, see {degraded}"
        rows.append({"check": "state store", "status": "degraded" if runs else "ok", "detail": detail})
    except Exception as exc:  # noqa: BLE001 - doctor reports, it never fails
        rows.append({"check": "state store", "status": "unknown",
                     "detail": f"could not resolve the state locations: {exc.__class__.__name__}"})
    rows.append({"check": "codex cli hook", "status": "project-level", "detail": "written per project by `hookbrake install --codex` (.codex/hooks.json); run it in the project you want guarded"})
    rows.append({"check": "antigravity hook", "status": "project-level", "detail": "written per project by `hookbrake install --antigravity` (.agents/hooks.json); run it in the project you want guarded"})
    # The guard proof. A settings file that mentions hookbrake says nothing about whether the hook runs or whether the
    # host honours its deny, and that gap is what cost 592,771 tokens once. This row reports only what was proven, and
    # an empty store is reported as unchecked rather than green.
    try:
        from . import hostcheck

        for host in hostcheck.VERIFIABLE_HOSTS:
            state = hostcheck.verdict(host, state_home)
            if state["state"] == hostcheck.UNCHECKED:
                continue
            rows.append({"check": f"guard proof ({host})",
                         "status": {hostcheck.GUARDED: "proven live",
                                    hostcheck.OFFLINE_ONLY: "offline only",
                                    hostcheck.UNGUARDED: "not guarding"}.get(state["state"], state["state"]),
                         "detail": state["reason"] + " (see `hookbrake selfcheck`)"})
        if not any(r["check"].startswith("guard proof") for r in rows):
            rows.append({"check": "guard proof", "status": "never checked",
                         "detail": "run `hookbrake selfcheck` to prove the installed hook denies, and "
                                   "`hookbrake selfcheck --live --host <name>` to prove a host blocks it"})
    except Exception as exc:  # noqa: BLE001 - doctor reports, it never fails
        rows.append({"check": "guard proof", "status": "unknown",
                     "detail": f"could not read the self-check record: {exc.__class__.__name__}"})
    # The three guard states, in the order they can be established: is the entry on disk and current, has a host
    # actually started the hook, and did a rewrite the hook issued actually run. Each is its own row because the
    # difference between them is exactly what a user cannot see otherwise, and a probe counts for none of them.
    try:
        from . import hostcheck
        from .state import StateStore

        store = StateStore(config.db_path) if config.db_path.exists() else None
        for host in hostcheck.VERIFIABLE_HOSTS:
            inst = hostcheck.installed_state(host, Path.home(), project_dir=Path.cwd())
            if inst["state"] == hostcheck.NOT_INSTALLED_STATE:
                continue
            rows.append({"check": f"installed ({host})",
                         "status": {hostcheck.INSTALLED: "installed",
                                    hostcheck.STALE_COMMAND: "installed, stale command"}.get(
                                        inst["state"], inst["state"]),
                         "detail": inst["evidence"]})
            seen = hostcheck.host_run_state(host, state_home)
            rows.append({"check": f"host run ({host})",
                         "status": "seen" if seen["state"] == hostcheck.HOST_SEEN else "not verified",
                         "detail": seen["evidence"]})
        if store is not None:
            rewrite = store.rewrite_evidence()
            rows.append({"check": "rewrite (codex)",
                         "status": {"applied": "applied",
                                    "issued-never-ran": "issued, never ran",
                                    "ran-no-rewrite": "wrapped command ran, no rewrite",
                                    "none": "none issued yet"}.get(rewrite.get("state", ""), rewrite.get("state", "unknown")),
                         "detail": rewrite.get("evidence", "")})
    except Exception as exc:  # noqa: BLE001 - doctor reports, it never fails
        rows.append({"check": "guard states", "status": "unknown",
                     "detail": f"could not read the guard states: {exc.__class__.__name__}"})
    # The fail-closed state, reported specifically so the one command in the deny message actually explains it.
    try:
        from .cli import blocked_unreadable_hosts

        # The always-on record, written whatever the action log setting is. Reading the action log alone made this row
        # report "none" on every default install, which is the worst place for an empty answer: the deny message tells
        # the user to run doctor for exactly this.
        blocked = blocked_unreadable_hosts(state_home)
        if blocked:
            total = sum(int(v.get("n") or 0) for v in blocked.values() if isinstance(v, dict))
            last = max((str(v.get("last") or "") for v in blocked.values() if isinstance(v, dict)), default="")
            rows.append({"check": "unreadable hook payload", "status": f"{total} blocked",
                         "detail": ("HookBrake could not read the hook payload from " + ", ".join(sorted(blocked)) +
                                    f" and denied those calls (last: {last}). This usually means the host changed its "
                                    "payload shape. Update HookBrake, or run `hookbrake disable --host <name>` to "
                                    "switch the guard off for that host until this is fixed.")})
        else:
            rows.append({"check": "unreadable hook payload", "status": "none",
                         "detail": "no payload has failed to parse since HookBrake started recording them"})
    except Exception as exc:  # noqa: BLE001 - doctor reports, it never fails
        rows.append({"check": "unreadable hook payload", "status": "unknown", "detail": f"could not read the blocked-payload record: {exc.__class__.__name__}"})
    # The other half of the fail-closed story: a host whose payload this build cannot read is not guarding
    # anything. A user runs doctor precisely when something feels wrong, so this line has to be here even when
    # nothing was denied - an unmapped host never denies, it just stops protecting.
    try:
        from .cli import unmapped_payload_hosts

        unmapped = unmapped_payload_hosts(state_home)
        if unmapped:
            rows.append({"check": "installed but not judging", "status": ", ".join(sorted(unmapped)),
                         "detail": ("HookBrake cannot read this host's hook payload shape, so every call in the "
                                    "session runs unguarded, not only the one that warned; the warning is repeated "
                                    "every fifty calls. Update HookBrake, or run `hookbrake disable --host <name>` "
                                    "to stop installing a guard that is not there.")})
        else:
            rows.append({"check": "installed but not judging", "status": "none",
                         "detail": "every host that has sent a payload has sent one this build can read"})
    except Exception as exc:  # noqa: BLE001 - doctor reports, it never fails
        rows.append({"check": "installed but not judging", "status": "unknown",
                     "detail": f"could not read the unmapped-payload record: {exc.__class__.__name__}"})
    if getattr(config, "disabled_hosts", None):
        rows.append({"check": "guard disabled for", "status": "OFF", "detail": ", ".join(config.disabled_hosts) + " (re-enable with `hookbrake enable --host <name>`)"})
    rows.append({"check": "strict_policy", "status": "on" if config.strict_policy else "off", "detail": "extra deny rules and generic secret redaction"})
    for tool in ("claude sandbox", "gemini sandbox", "codex sandbox", "container or VM"):
        rows.append({"check": tool, "status": "unknown", "detail": "HookBrake cannot verify a tool's own sandbox or your container; a config flag does not prove enforcement"})
    return rows


def next_step(rows: List[Dict[str, str]]) -> str:
    """One plain-English line saying what to do next, based on what the report found."""
    installed = [r for r in rows if r["check"].endswith(" hook") and r["status"] == "hook entry present"]
    if installed:
        return (
            "Next: nothing to install. `hookbrake features list` shows the optional extras, "
            "`hookbrake stats` shows what HookBrake has done so far."
        )
    return (
        "Next: install a hook for your agent (`hookbrake install --claude`, or --gemini, --cursor, "
        "--antigravity, --codex), or guard a single command with no install: `hookbrake wrap -- <command>`. "
        "`hookbrake setup` picks sensible defaults for you."
    )


def format_report(rows: List[Dict[str, str]]) -> str:
    body = "\n".join(f"{r['check']:<18} {r['status']:<20} {r['detail']}" for r in rows)
    return body + "\n\n" + next_step(rows)
