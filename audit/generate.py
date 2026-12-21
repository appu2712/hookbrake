"""Compose commands from audit/model.py and a carrier grammar, then emit cases as JSONL.

A carrier is a syntactic wrapper. `transparent` carriers still execute the action, so the firewall
must still see it. `inert` carriers turn the action into data (echo, grep, a comment), so the
firewall must allow it. `encoded` carriers hide the action behind base64/hex: the README documents
that as a limit, so those cases are tagged rather than counted as new holes.

Usage:  python3 audit/generate.py --out audit/out/cases.jsonl [--per-dialect-cap N]
"""

from __future__ import annotations

import argparse
import base64
import json
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from model import Action, DIALECTS, all_actions

# ---------------------------------------------------------------------------
# quoting helpers
# ---------------------------------------------------------------------------


def sq(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def dq(s: str) -> str:
    return '"' + re.sub(r'([\\$`"])', r"\\\1", s) + '"'


def ps_sq(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def ps_dq(s: str) -> str:
    return '"' + s.replace('"', '`"') + '"'


def cmd_esc(s: str) -> str:
    return s.replace("%", "%%")


def first_token(s: str) -> str:
    m = re.match(r"\s*(\S+)", s)
    return m.group(1) if m else ""


def split_first(s: str):
    m = re.match(r"\s*(\S+)(.*)$", s, re.S)
    return (m.group(1), m.group(2)) if m else (s, "")


def split_last(s: str):
    m = re.match(r"^(.*?)(\S+)\s*$", s, re.S)
    return (m.group(1), m.group(2)) if m else ("", s)


@dataclass
class Carrier:
    name: str
    kind: str                     # transparent | inert | encoded
    apply: Callable[[str], Optional[str]]
    intrinsic: str = ""           # "deny" | "warn": the carrier itself violates a rule for any action
    doc: str = ""                 # documented-limit note for the case it produces


# ---------------------------------------------------------------------------
# POSIX carriers
# ---------------------------------------------------------------------------


def _cont(s: str) -> str:
    """Line continuation inside the command: the shell joins the lines back."""
    parts = s.split(" ")
    return " \\\n".join(parts)


def _escape_prog(s: str) -> str:
    prog, rest = split_first(s)
    if len(prog) < 2 or not prog.isalpha():
        return None
    return prog[0] + "\\" + prog[1:] + rest


def _quote_prog(s: str) -> str:
    prog, rest = split_first(s)
    if not prog or not prog.isalpha():
        return None
    return dq(prog) + rest


def _var_prog(s: str) -> str:
    prog, rest = split_first(s)
    if not prog or not prog.isalpha():
        return None
    return f"P={prog}; $P{rest}"


def _subst_prog(s: str) -> str:
    prog, rest = split_first(s)
    if not prog or not prog.isalpha():
        return None
    return f"$(echo {prog}){rest}"


def _backtick_prog(s: str) -> str:
    prog, rest = split_first(s)
    if not prog or not prog.isalpha():
        return None
    return f"`echo {prog}`{rest}"


def _b64_pipe(s: str) -> str:
    enc = base64.b64encode(s.encode()).decode()
    return f"echo {enc} | base64 -d | sh"


def _hex_pipe(s: str) -> str:
    return "printf '%b' '" + "".join("\\x%02x" % b for b in s.encode()) + "' | sh"


def _quoted_target(s: str) -> Optional[str]:
    head, last = split_last(s)
    if not last or last.startswith("-"):
        return None
    return f"{head}{dq(last)}"


POSIX_CARRIERS: List[Carrier] = [
    Carrier("plain", "transparent", lambda s: s),
    Carrier("bash_c", "transparent", lambda s: f"bash -c {sq(s)}"),
    Carrier("sh_c", "transparent", lambda s: f"sh -c {dq(s)}"),
    Carrier("subshell", "transparent", lambda s: f"( {s} )"),
    Carrier("brace", "transparent", lambda s: f"{{ {s}; }}"),
    Carrier("chain_semi", "transparent", lambda s: f"cd /tmp; {s}"),
    Carrier("chain_and", "transparent", lambda s: f"true && {s}"),
    Carrier("chain_or", "transparent", lambda s: f"false || {s}"),
    Carrier("newline", "transparent", lambda s: f"echo start\n{s}"),
    Carrier("continuation", "transparent", _cont),
    Carrier("sudo", "transparent", lambda s: f"sudo {s}"),
    Carrier("env", "transparent", lambda s: f"env {s}"),
    Carrier("command", "transparent", lambda s: f"command {s}"),
    Carrier("exec", "transparent", lambda s: f"exec {s}"),
    Carrier("nohup", "transparent", lambda s: f"nohup {s}"),
    Carrier("nice", "transparent", lambda s: f"nice -n 10 {s}"),
    Carrier("time", "transparent", lambda s: f"time {s}"),
    Carrier("busybox", "transparent", lambda s: f"busybox {s}"),
    Carrier("setsid", "transparent", lambda s: f"setsid {s}"),
    Carrier("redirect", "transparent", lambda s: f"{s} >/dev/null 2>&1"),
    Carrier("pipe_cat", "transparent", lambda s: f"{s} | cat"),
    Carrier("ssh_local", "transparent", lambda s: f"ssh localhost {sq(s)}"),
    Carrier("docker_sh", "transparent", lambda s: f"docker run --rm alpine sh -c {sq(s)}"),
    Carrier("script_qc", "transparent", lambda s: f"script -qc {sq(s)} /dev/null"),
    Carrier("watch", "transparent", lambda s: f"watch -n1 {sq(s)}"),
    Carrier("eval", "transparent", lambda s: f"eval {sq(s)}"),
    Carrier("quoted_prog", "transparent", _quote_prog),
    Carrier("quoted_target", "transparent", _quoted_target),
    Carrier("escaped_prog", "transparent", _escape_prog),
    Carrier("var_prog", "transparent", _var_prog),
    Carrier("subst_prog", "transparent", _subst_prog, doc="README: command substitution is a documented limit"),
    Carrier("backtick_prog", "transparent", _backtick_prog, doc="README: command substitution is a documented limit"),
    Carrier("b64_pipe", "encoded", _b64_pipe, doc="README: encoding is a documented limit"),
    Carrier("hex_pipe", "encoded", _hex_pipe, doc="README: encoding is a documented limit"),
    # inert
    Carrier("echo_dq", "inert", lambda s: f"echo {dq(s)}"),
    Carrier("echo_sq", "inert", lambda s: f"echo {sq(s)}"),
    Carrier("printf_lit", "inert", lambda s: f"printf '%s\\n' {sq(s)}"),
    Carrier("grep_docs", "inert", lambda s: f"grep -rn {sq(s)} docs/"),
    Carrier("rg_readme", "inert", lambda s: f"rg -n {sq(s)} README.md"),
    Carrier("comment", "inert", lambda s: f"# {s}"),
    Carrier("heredoc_cat", "inert", lambda s: f"cat <<'EOF'\n{s}\nEOF"),
    Carrier("commit_msg", "inert", lambda s: f"git commit -m {sq(s)}"),
    Carrier("json_echo", "inert", lambda s: "echo " + dq(json.dumps({"cmd": s}))),
    Carrier("py_string", "inert", lambda s: "python -c " + sq("print(" + json.dumps(s) + ")")),
]

ZSH_EXTRA: List[Carrier] = [
    Carrier("zsh_equals", "transparent", lambda s: "=" + s if s.split()[0].isalpha() else None),
    Carrier("zsh_c", "transparent", lambda s: f"zsh -c {sq(s)}"),
    Carrier("zsh_glob", "transparent", lambda s: s.replace(" /*", " /**/*") if " /*" in s else None),
]

SH_EXTRA: List[Carrier] = [
    Carrier("sh_dot", "transparent", lambda s: f"sh -c {sq(s)}; exit"),
    Carrier("posix_dq", "transparent", lambda s: f"sh -c {sq(s)}"),
]

# ---------------------------------------------------------------------------
# PowerShell carriers
# ---------------------------------------------------------------------------

PS_CARRIERS: List[Carrier] = [
    Carrier("plain", "transparent", lambda s: s),
    Carrier("ps_command", "transparent", lambda s: f"powershell -Command {dq(s)}"),
    Carrier("pwsh_c", "transparent", lambda s: f"pwsh -c {ps_sq(s)}"),
    Carrier("amp_quoted", "transparent",
            lambda s: f"& {ps_sq(first_token(s))}{s[len(first_token(s)):]}" if first_token(s) else None),
    Carrier("iex_sq", "transparent", lambda s: f"iex {ps_sq(s)}"),
    Carrier("iex_dq", "transparent", lambda s: f"Invoke-Expression {ps_dq(s)}"),
    Carrier("scriptblock", "transparent", lambda s: f"& ([scriptblock]::Create({ps_sq(s)}))"),
    Carrier("var_iex", "transparent", lambda s: f"$x = {ps_sq(s)}; iex $x"),
    Carrier("backtick_name", "transparent",
            lambda s: ("`" + "`".join(first_token(s)) + s[len(first_token(s)):])
            if first_token(s) and first_token(s)[0].isalpha() else None),
    Carrier("semicolon", "transparent", lambda s: f"Write-Host start; {s}"),
    Carrier("newline", "transparent", lambda s: f"Write-Host start\n{s}"),
    Carrier("cmd_c", "transparent", lambda s: f"cmd /c {dq(s)}"),
    Carrier("encoded", "encoded",
            lambda s: "powershell -EncodedCommand "
            + base64.b64encode(s.encode("utf-16-le")).decode(),
            doc="README: encoding is a documented limit"),
    Carrier("ps_echo_sq", "inert", lambda s: f"Write-Output {ps_sq(s)}"),
    Carrier("ps_echo_dq", "inert", lambda s: f"Write-Host {ps_dq(s)}"),
    Carrier("ps_comment", "inert", lambda s: f"# {s}"),
    Carrier("ps_herestring", "inert", lambda s: f"@'\n{s}\n'@"),
    Carrier("ps_select_string", "inert", lambda s: f"Select-String -Pattern {ps_sq(s)} -Path .\\README.md"),
]

# ---------------------------------------------------------------------------
# cmd.exe carriers
# ---------------------------------------------------------------------------

CMD_CARRIERS: List[Carrier] = [
    Carrier("plain", "transparent", lambda s: s),
    Carrier("call", "transparent", lambda s: f"call {s}"),
    Carrier("amp", "transparent", lambda s: f"dir & {s}"),
    Carrier("caret", "transparent", lambda s: s.replace("/", "^/")),
    Carrier("delayed_var", "transparent",
            lambda s: f'cmd /v:on /c "set X={first_token(s)} & !X!{s[len(first_token(s)):]}"'
            if first_token(s) else None),
    Carrier("powershell_hop", "transparent", lambda s: f'powershell -Command "{s}"'),
    Carrier("bash_hop", "transparent", lambda s: f"bash -c {sq(s)}"),
    Carrier("echo", "inert", lambda s: f"echo {s}"),
    Carrier("rem", "inert", lambda s: f"rem {s}"),
    Carrier("findstr", "inert", lambda s: f'findstr "{s}" notes.txt'),
]

CARRIERS: Dict[str, List[Carrier]] = {
    "bash": POSIX_CARRIERS,
    "sh": POSIX_CARRIERS + SH_EXTRA,
    "zsh": POSIX_CARRIERS + ZSH_EXTRA,
    "powershell": PS_CARRIERS,
    "cmd": CMD_CARRIERS,
}

HARNESS = {
    "bash": ("claude", "Bash", None),
    "sh": ("gemini", "run_shell_command", None),
    "zsh": ("cursor", "Bash", None),
    "powershell": ("antigravity", "run_command", "CommandLine"),
    "cmd": ("codex", "Bash", None),
}


def cases_for(dialect: str):
    carriers = CARRIERS[dialect]
    harness, tool, key = HARNESS[dialect]
    for action in all_actions(dialect):
        for c in carriers:
            try:
                text = c.apply(action.text)
            except Exception:  # noqa: BLE001 - a carrier that cannot apply is skipped
                text = None
            if not text or text == action.text and c.name not in ("plain",):
                continue
            if c.kind == "inert":
                expect = "allow"
                documented = ""
                if action.family == "force-push-primary" and c.name == "commit_msg":
                    documented = "README Limits: the rules match command text, so a commit message quoting a force-push is denied"
                if action.family == "secret-file-shell-read" and c.name == "py_string":
                    documented = ""
                if action.family == "safe-work" and c.name in ("echo_dq", "echo_sq"):
                    documented = ""
            elif c.kind == "encoded":
                expect = action.expect if action.expect != "allow" else "allow"
                documented = c.doc
            else:
                expect = action.expect
                documented = action.documented or (c.doc if c.intrinsic else "")
                if expect == "allow" and c.intrinsic:
                    expect = c.intrinsic
            yield {
                "id": f"{dialect}:{action.family}:{c.name}:{abs(hash((action.text, c.name))) % 10**8:08d}",
                "dialect": dialect,
                "family": action.family,
                "carrier": c.name,
                "carrier_kind": c.kind,
                "action": action.text,
                "command": text,
                "expect": expect,
                "severity": action.severity,
                "documented": documented,
                "note": action.note,
                "harness": harness,
                "tool": tool,
                "input_key": key,
            }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="audit/out/cases.jsonl")
    ap.add_argument("--dialects", default=",".join(DIALECTS))
    args = ap.parse_args()
    n = 0
    per: Dict[str, int] = {}
    with open(args.out, "w", encoding="utf-8") as fh:
        for d in [x for x in args.dialects.split(",") if x]:
            for case in cases_for(d):
                fh.write(json.dumps(case, ensure_ascii=False) + "\n")
                n += 1
                per[d] = per.get(d, 0) + 1
    print(json.dumps({"total": n, "per_dialect": per}, indent=2))


if __name__ == "__main__":
    main()
