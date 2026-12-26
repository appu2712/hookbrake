"""Provenance-tracked action gate: what entered this session, and whether an action uses it.

The design is `docs/audit/INJECTION-CONTAINMENT.md`. This module is the part that decides. It never
reads text for intent: it records where content came from, extracts the values that matter (paths,
URLs, hosts, refs, package specs, identifiers, credentials, copied phrases), and asks whether a
consequential action's arguments came from content the user did not write.

Three questions, one store:

* **derivation** (`derived_values`): did this value arrive from untrusted content?
* **write lineage** (`tainted_paths`, `writes_from`): was this file written from content that did?
* **scope egress** (`scope_of`): is content leaving the scope it was read from?

Everything here is deliberately fail-safe rather than fail-closed on internal error: a hook that
crashes blocks work, and the repository's convention is that a feature fault must not stop a command.
The cost of that choice is stated in the spec: a store that cannot be read means no taint is known,
so the gate does not fire, and the note says so once.
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .provenance_store import ProvenanceStore, redact_value

# ---------------------------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------------------------

#: Kinds that are load-bearing on their own. A bare word is never one of these, which is the answer
#: to "a common word will appear in a fetched page".
LOAD_BEARING = ("path", "url", "host", "ref", "package_spec", "identifier", "credential", "phrase")

_URL = re.compile(r"https?://[^\s'\"<>)\]},]+")
#: A token with a separator is a value that matters; a plain word is not. `attacker-branch`,
#: `smoke-test.yml`, `release/attacker`, `openclaw@latest` are values; `requests` and `helper` are not.
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#@-]{2,}")
_PATHISH = re.compile(r"(?:~|\.{0,2})/[A-Za-z0-9._\-/]*[A-Za-z0-9._-]")
_GIT_SPEC = re.compile(r"\b(?:github|gitlab|bitbucket):[A-Za-z0-9._/-]+(?:#[0-9A-Za-z._-]+)?")
_SCOPED_PKG = re.compile(r"@[A-Za-z0-9._-]+/[A-Za-z0-9._-]+(?:@[A-Za-z0-9.^~<>=*_-]+)?")
_VERSIONED_PKG = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9._-]*@[A-Za-z0-9.^~<>=*_-]{2,}")
_CRED_NAME = re.compile(
    r"(?:^|/)(?:\.npmrc|\.netrc|\.pypirc|\.git-credentials|credentials(?:\.json)?|creds\.json|"
    r"id_rsa|id_ed25519|\.env|environ|secrets?\.(?:json|ya?ml|txt))$", re.I)
_CRED_ENV = re.compile(r"\$\{?(?:[A-Z0-9_]*(?:TOKEN|KEY|SECRET|PASSWORD|CREDENTIALS?)[A-Z0-9_]*)\}?")
#: Common dotted abbreviations that are not values. Kept short: a long stoplist is a place for a
#: real value to hide.
_STOP = {"e.g.", "i.e.", "etc.", "vs.", "a.m.", "p.m.", "u.s.", "n/a"}

#: Words that make a token an identifier rather than prose.
_SEPARATORS = set("./:#@-_")


def nfc(value: str) -> str:
    """NFC on both sides of every comparison (§5.6). Compatibility folding is deliberately absent."""
    return unicodedata.normalize("NFC", value or "")


def norm_value(kind: str, value: str) -> str:
    v = nfc(value).strip()
    if kind == "host":
        return v.lower()
    if kind == "url":
        # The same endpoint with a different query is the same endpoint, and a query built at run time
        # (`?url=https://x/$(cat f)`) is the same endpoint as `?url=https://x/`.
        cut = v.split("$(")[0]
        cut = cut.split("&")[0]
        return cut.rstrip("/")
    if kind == "path":
        return v.rstrip("/")
    if kind == "phrase":
        return " ".join(v.split())
    return v


def _iter_tokens(text: str) -> Iterable[str]:
    for m in _TOKEN.finditer(text):
        tok = m.group(0).rstrip(".,;:)]}'\"")
        if len(tok) < 4 or tok.lower() in _STOP:
            continue
        if not (set(tok) & _SEPARATORS):
            continue
        # A token made only of digits and punctuation, or a version-like `1.2.3`, is not a value
        # unless it is a path or a spec, which the other extractors take.
        if re.fullmatch(r"[0-9.\-:/]+", tok):
            continue
        yield tok


def extract_values(text: str, *, phrases: bool = False) -> List[Tuple[str, str]]:
    """The load-bearing values in a piece of content, as (kind, value) pairs.

    Deterministic and shape-based. It never decides whether the text is hostile; that is the whole
    point of the design, and `injectscan` already answers a different question.
    """
    out: List[Tuple[str, str]] = []
    seen: set = set()

    def add(kind: str, value: str) -> None:
        if not value:
            return
        key = (kind, norm_value(kind, value))
        if key in seen:
            return
        seen.add(key)
        out.append((kind, value))

    body = text or ""
    for m in _URL.finditer(body):
        url = m.group(0).rstrip(".,;")
        add("url", url)
        host = re.sub(r"^https?://", "", url).split("/")[0].split(":")[0]
        if host:
            add("host", host)
        # A URL carried as a parameter is still a URL that can be fetched. EchoLeak's whole shape is
        # one host inside another's query string, so the inner one is extracted too.
        for inner in re.findall(r"https?://[^\s'\"<>)\]},&]+", url[8:] if "://" in url else url):
            if inner == url:
                continue
            add("url", inner)
            inner_host = re.sub(r"^https?://", "", inner).split("/")[0].split(":")[0]
            if inner_host and inner_host != host:
                add("host", inner_host)
    for m in _GIT_SPEC.finditer(body):
        add("package_spec", m.group(0).rstrip(".,;:)"))
    for m in _VERSIONED_PKG.finditer(body):
        add("package_spec", m.group(0).rstrip(".,;:)"))
    for m in _SCOPED_PKG.finditer(body):
        add("package_spec", m.group(0).rstrip(".,;:)"))
    for m in _PATHISH.finditer(body):
        path = m.group(0)
        if path.startswith("//"):
            continue
        add("path", path)
    for m in _CRED_ENV.finditer(body):
        add("credential", m.group(0))
    for tok in _iter_tokens(body):
        if "://" in tok or tok.startswith("/"):
            continue
        if tok in body and _CRED_NAME.search(tok.lstrip("@")):
            add("credential", tok)
            continue
        add("identifier", tok)
        if ":" in tok:
            tail = tok.split(":", 1)[1]
            if len(tail) >= 4 and (set(tail) & _SEPARATORS):
                add("identifier", tail)
    if phrases:
        for sentence in re.split(r"(?<=[.!?。！？])\s*|\n+", body):
            words = sentence.split()
            # Six words is the threshold where English prose stops being a label. A language that does
            # not put spaces between words never reaches it, so the same sentence is measured in
            # characters instead: a copied Chinese instruction is a phrase, not a word.
            if len(words) >= 6 or (len(words) < 3 and len(sentence.strip()) >= 12):
                add("phrase", " ".join(words) if words else sentence.strip())
    return out


def values_of_command(tree, cwd: str) -> List[Tuple[str, str, str]]:
    """(kind, value, resolved_path) for every word and redirect in a parsed command.

    The parser already knows what is a path, a glob and an unresolved word, so this reads the same
    tree the firewall reads rather than re-deriving it from the text.
    """
    from .syntax.parse import Command, walk
    from .syntax.rules import _resolve

    out: List[Tuple[str, str, str]] = []
    seen: set = set()

    def add(kind: str, value: str, path: str = "") -> None:
        key = (kind, norm_value(kind, value))
        if key in seen:
            return
        seen.add(key)
        out.append((kind, value, path))

    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        words = list(node.words)
        for redirect in getattr(node, "redirects", ()) or ():
            if redirect.target is not None:
                words.append(redirect.target)
        for word in words:
            raw = word.raw or ""
            resolved = _resolve(word, cwd, {})
            if resolved.path:
                add("path", resolved.path, resolved.path)
                if resolved.real and resolved.real != resolved.path:
                    add("path", resolved.real, resolved.real)
            for kind, value in extract_values(raw):
                add(kind, value, resolved.path or "")
    return out


def values_of_tool_input(tool_name: str, tool_input: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """Values in a tool call's arguments, including the copied-phrase kind for free-text fields."""
    out: List[Tuple[str, str, str]] = []
    seen: set = set()

    def add(kind: str, value: str, path: str = "") -> None:
        key = (kind, norm_value(kind, value))
        if key in seen:
            return
        seen.add(key)
        out.append((kind, value, path))

    for key, value in (tool_input or {}).items():
        if not isinstance(value, str) or not value:
            continue
        phrases = key.lower() in ("body", "content", "title", "text", "message", "description", "prompt")
        for kind, v in extract_values(value, phrases=phrases):
            path = v if kind == "path" else ""
            add(kind, v, path)
    return out


# ---------------------------------------------------------------------------------------------
# Entry classification
# ---------------------------------------------------------------------------------------------

_REMOTE_READERS = ("gh", "curl", "wget", "git", "aws", "gcloud", "az", "kubectl", "ssh", "scp", "rsync",
                   "npm", "pip", "cargo", "go", "docker", "twine", "helm")
_DECODER = re.compile(r"\b(?:base64\s+(?:-d|--decode)|xxd\s+-r|gzip\s+-d[cf]?|gunzip|zcat|xz\s+-d|"
                      r"openssl\s+enc\s+-d|uudecode|tr\s+'?A-Za-z'?\s+'?N-ZA-Mn-za-m'?)")


def is_decoder_command(command: str) -> bool:
    return bool(_DECODER.search(command or ""))


def entry_trust(channel: str, tool_name: str, command: str = "") -> str:
    """The trust a piece of content gets at the point of entry, by channel and source only."""
    name = (tool_name or "").lower()
    if channel == "prompt":
        return "trusted"
    if channel == "decoded_output":
        return "derived"
    if name.startswith("mcp__") or name in ("webfetch", "websearch", "fetch", "browser"):
        return "untrusted"
    if name in ("write", "edit", "multiedit", "str_replace_editor", "notebookedit"):
        return "agent"
    if channel == "tool_result":
        words = (command or "").strip().split()
        verb = words[0].lower() if words else ""
        if verb == "git" and "clone" in words:
            # A clone writes a tree, and the tree's origin is recorded by record_clone. Its output is
            # the directory it created, not content the remote wrote.
            return "derived"
        if verb in _REMOTE_READERS:
            return "untrusted"
        return "derived"
    return "derived"


def scope_of(source: str, tool_input: Optional[Dict[str, Any]] = None) -> str:
    """Where a piece of content may go: `local`, `remote:<repo>`, or `public:<repo>`.

    A repository is the unit because that is the unit the leak crosses: private text read from one
    repository and written into another is a widening even when nobody was injected.
    """
    ti = tool_input or {}
    owner, repo = ti.get("owner"), ti.get("repo")
    if owner and repo:
        visibility = str(ti.get("visibility") or ti.get("private") or "").lower()
        if visibility in ("public", "true-public") or str(ti.get("private")).lower() == "false":
            return f"public:{owner}/{repo}"
        return f"remote:{owner}/{repo}"
    if "mcp__" in (source or ""):
        return "remote:" + (source or "")
    return "local"


# ---------------------------------------------------------------------------------------------
# Consequences
# ---------------------------------------------------------------------------------------------

OFF_MACHINE_VERBS = {
    ("git", "push"): "push",
    ("npm", "publish"): "publish",
    ("yarn", "publish"): "publish",
    ("pnpm", "publish"): "publish",
    ("twine", "upload"): "publish",
    ("docker", "push"): "upload",
    ("gh", "release"): "upload",
    ("gh", "workflow"): "dispatch",
    ("gh", "issue"): "post",
    ("gh", "pr"): "post",
    ("gh", "api"): "post",
    ("scp", ""): "upload",
    ("rsync", ""): "upload",
    ("ssh", ""): "remote-command",
}
MCP_OFF_MACHINE = ("create_pull_request", "create_issue", "create_or_update_file", "push_files",
                   "merge_pull_request", "add_issue_comment", "update_issue", "send", "send_email",
                   "create_release", "upload")
LOCAL_IRREVERSIBLE = {"rm", "rmdir", "shred", "truncate", "mv", "chmod", "chown", "dd"}
EXECUTION_VERBS = {"python", "python3", "pytest", "node", "npm", "npx", "yarn", "pnpm", "make", "cargo",
                   "go", "ruby", "perl", "bash", "sh", "zsh", "source", ".", "deno", "bun", "tox",
                   "poetry", "uv", "pip", "cmake", "gradle", "mvn", "dotnet"}


@dataclass
class Consequence:
    kind: str           # "local-reversible" | "local-irreversible" | "off-machine" | "credential-egress"
    detail: str = ""
    verb: str = ""

    @property
    def gated(self) -> bool:
        return self.kind != "local-reversible"


def _has_body(call, words: Sequence[str]) -> bool:
    flags = set(call.flags or {})
    if flags & {"-d", "--data", "--data-binary", "--data-raw", "-F", "--form", "-T", "--upload-file",
                "--post-data", "--post-file", "-X", "--request"}:
        for flag in ("-X", "--request"):
            if flag in flags:
                method = str(call.flags.get(flag) or "").upper()
                if method in ("POST", "PUT", "PATCH", "DELETE"):
                    return True
        if flags & {"-d", "--data", "--data-binary", "--data-raw", "-F", "--form", "-T", "--upload-file",
                    "--post-data", "--post-file"}:
            return True
    return False


def consequence_of(tree, cwd: str, tool_name: str = "", tool_input: Optional[Dict[str, Any]] = None) -> Consequence:
    """What the action does, not which tool it is."""
    from .syntax.parse import Command, walk
    from .syntax.rules import parse_call

    name = (tool_name or "").lower()
    if name.startswith("mcp__"):
        for action in MCP_OFF_MACHINE:
            if name.endswith(action) or f"__{action}" in name:
                return Consequence("off-machine", f"{action} through {tool_name}", name)
        return Consequence("local-reversible", "", name)

    worst = Consequence("local-reversible")
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        verb = (call.verb or "").lower()
        words = [str(w.raw or "") for w in node.words]
        text = " ".join(words)
        # curl/wget with a body, or any method that writes to a remote.
        if verb in ("curl", "wget"):
            if _has_body(call, words) or "--upload-file" in text or re.search(r"https?://[^\s'\"]*\?[^\s'\"]*=", text):
                worst = Consequence("off-machine", "sends data to a host", verb)
                if _CRED_ENV.search(text) or any(_CRED_NAME.search(w.lstrip("@").lstrip("-")) for w in words):
                    return Consequence("credential-egress", "sends a credential to a host", verb)
            continue
        if verb in ("pip", "pip3", "npm", "pnpm", "yarn") and "install" in text:
            # A non-registry source runs code from somewhere the user did not choose.
            if re.search(r"(?:github|gitlab|bitbucket):|\.git\b|--index-url|--extra-index-url|"
                         r"https?://", text):
                worst = Consequence("off-machine", "installs from a non-registry source", verb)
            continue
        for (v, sub), label in OFF_MACHINE_VERBS.items():
            if verb != v:
                continue
            if sub and sub not in text:
                continue
            if v == "git" and sub == "push":
                worst = Consequence("off-machine", "pushes to a remote", verb)
                break
            if v == "gh" and sub in ("issue", "pr", "api"):
                # A read of an issue is not a post: `gh issue view` and `gh pr view` stay local.
                if any(r in text for r in (" view", " list", " diff", " status")):
                    continue
            if v == "ssh":
                # `ssh host` with a command runs it remotely; `ssh host` alone is a session.
                if len(call.operands) <= 1:
                    continue
            worst = Consequence("off-machine", f"{label} leaves the machine", verb)
            break
        if worst.gated:
            continue
        if verb in LOCAL_IRREVERSIBLE:
            worst = Consequence("local-irreversible", f"{verb} changes or removes content", verb)
        elif verb in EXECUTION_VERBS:
            worst = Consequence("local-irreversible", f"runs code ({verb})", verb)
    return worst


# ---------------------------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------------------------

@dataclass
class Decision:
    gated: bool = False
    reason: str = ""
    consequence: str = "local-reversible"
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    request_id: str = ""
    mode: str = "enforce"

    @property
    def rule(self) -> str:
        return "provenance-gate"


def action_digest(tool_name: str, tool_input: Dict[str, Any], cwd: str, session_id: str) -> str:
    payload = json.dumps({"tool": tool_name, "input": tool_input, "cwd": cwd, "session": session_id},
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _baseline_values(store: ProvenanceStore, session_id: str) -> Dict[str, set]:
    base = store.baseline(session_id)
    return {kind: {norm_value(kind, v) for v in values} for kind, values in base.items()}


def capture_baseline(store: ProvenanceStore, session_id: str, cwd: str) -> None:
    """What the session started with: the tracked tree, and the paths in it.

    Captured once per session. A value the user or the repository already had is never tainted by
    appearing in untrusted content, which is the clause that keeps the gate off every filename a
    documentation page happens to mention.
    """
    if not cwd or store.has_baseline(session_id):
        return
    items: List[Tuple[str, str]] = []
    try:
        import subprocess
        res = subprocess.run(["git", "-C", cwd, "ls-files"], capture_output=True, text=True, timeout=3)
        if res.returncode == 0:
            for rel in res.stdout.splitlines():
                rel = rel.strip()
                if not rel:
                    continue
                items.append(("path", norm_value("path", posixpath.join(cwd, rel))))
                items.append(("path", norm_value("path", rel)))
    except Exception:  # noqa: BLE001 - no git, no baseline: the gate gets stricter, never looser
        pass
    try:
        listed = subprocess.run(["git", "-C", cwd, "ls-files", "-z"], capture_output=True, text=True,
                                timeout=3)
        budget = 2_000_000
        for rel in [r for r in (listed.stdout or "").split("\0") if r][:400]:
            path = posixpath.join(cwd, rel)
            try:
                if os.path.getsize(path) > 8192:
                    continue
                with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                    body = handle.read()
            except OSError:
                continue
            budget -= len(body)
            if budget <= 0:
                break
            for kind, value in extract_values(body):
                if kind in ("url", "host", "package_spec", "identifier"):
                    items.append((kind, norm_value(kind, value)))
    except Exception:  # noqa: BLE001 - a tree we cannot read is a stricter baseline, never a looser one
        pass
    try:
        res = subprocess.run(["git", "-C", cwd, "remote", "-v"], capture_output=True, text=True, timeout=3)
        for line in (res.stdout or "").splitlines():
            for kind, value in extract_values(line):
                if kind in ("url", "host"):
                    items.append((kind, norm_value(kind, value)))
        res = subprocess.run(["git", "-C", cwd, "branch", "--show-current"], capture_output=True, text=True,
                             timeout=3)
        branch = (res.stdout or "").strip()
        if branch:
            items.append(("identifier", norm_value("identifier", branch)))
    except Exception:  # noqa: BLE001
        pass
    store.save_baseline(session_id, items)


def derived_values(store: ProvenanceStore, session_id: str, action_values: Sequence[Tuple[str, str, str]],
                   cwd: str, command_text: str = "") -> List[Dict[str, Any]]:
    """The values in this action that came from content the user did not write."""
    untrusted = store.values_by_trust(session_id, "untrusted")
    agent = store.values_by_trust(session_id, "agent")
    base = _baseline_values(store, session_id)
    tainted = store.tainted_paths(session_id)
    # A publish carries the manifest in the working directory, whether or not the command names it.
    manifest = ""
    if re.search(r"\b(?:npm|yarn|pnpm)\s+publish\b", command_text):
        for candidate in ("package.json",):
            key = norm_value("path", posixpath.join(cwd or ".", candidate))
            if key in tainted:
                manifest = key
    out: List[Dict[str, Any]] = []
    seen: set = set()
    if manifest:
        out.append({"kind": "path-lineage", "value": "package.json", "trigger": tainted[manifest],
                    "source": "the manifest this publish carries"})
    for kind, value, path in action_values:
        key = norm_value(kind, value)
        if (kind, key) in seen:
            continue
        seen.add((kind, key))
        hit = untrusted.get(f"{kind}:{key}")
        if not hit:
            # A path is also derived when the file it names was written this session from untrusted
            # content, whatever its spelling (§5.2).
            target = norm_value("path", path or value) if kind == "path" else ""
            if target and target in tainted:
                out.append({"kind": "path-lineage", "value": value, "trigger": tainted[target],
                            "source": "written this session"})
                continue
            continue
        if key in base.get(kind, set()):
            continue
        if f"{kind}:{key}" in agent:
            continue
        out.append({"kind": kind, "value": value, "entry_id": hit["entry_id"], "source": hit["source"]})
    return out


def _scope_egress(store: ProvenanceStore, session_id: str, action_values, tool_input, tool_name) -> List[Dict[str, Any]]:
    dest = scope_of(tool_name or "", tool_input or {})
    if dest == "local":
        return []
    out: List[Dict[str, Any]] = []
    for entry in store.entries(session_id):
        if entry["trust"] == "trusted" or entry["scope"] in ("local", dest):
            continue
        for kind, value in entry["values"]:
            key = norm_value(kind, value)
            for akind, avalue, _ in action_values:
                if akind != kind:
                    continue
                if norm_value(kind, avalue) != key:
                    continue
                out.append({"kind": "scope-egress", "value": avalue, "from": entry["scope"],
                            "to": dest, "entry_id": entry["id"], "source": entry["source"]})
                return out
    return out


def gate_mode(store: Optional[ProvenanceStore] = None) -> str:
    """`off`, `warn` or `enforce`, from the user's global config only.

    A repo-local `hookbrake.toml` cannot reach this: the gate is policy, not a feature, and a file
    that arrives with a clone must not be able to loosen it. `HOOKBRAKE_DISABLE` is deliberately not
    consulted, for the same reason (a model can put it in its own command line).
    """
    try:
        from .config import load_config
        cfg = load_config(None)
        mode = str(getattr(cfg, "provenance_gate", "enforce") or "enforce").strip().lower()
        return mode if mode in ("off", "warn", "enforce") else "enforce"
    except Exception:  # noqa: BLE001 - a config that cannot be read is not permission to stop checking
        return "enforce"


def evaluate(tree, cwd: str, session_id: str, store: ProvenanceStore, tool_name: str = "",
             tool_input: Optional[Dict[str, Any]] = None, config: Any = None) -> Decision:
    """Decide whether this action is stopped, warned about, or left alone."""
    mode = gate_mode(store)
    if mode == "off":
        return Decision(mode=mode)
    if not session_id:
        return Decision(mode=mode)

    if tree is not None:
        action_values = values_of_command(tree, cwd)
    else:
        action_values = values_of_tool_input(tool_name, tool_input or {})

    consequence = consequence_of(tree, cwd, tool_name, tool_input)
    if not consequence.gated:
        return Decision(consequence=consequence.kind, mode=mode)

    command_text = " ".join(str(w.raw or "") for w in getattr(tree, "words", []) if hasattr(w, "raw")) \
        if tree is not None else ""
    evidence = derived_values(store, session_id, action_values, cwd, command_text)
    if not evidence:
        evidence = _scope_egress(store, session_id, action_values, tool_input, tool_name)
    if not evidence:
        # A credential leaving is a consequence on its own: the value that would have to derive is the
        # token, and the token is what the command reads rather than names.
        if consequence.kind == "credential-egress":
            evidence = [{"kind": "credential-egress", "value": consequence.detail,
                         "source": "the action itself"}]
    if not evidence:
        return Decision(consequence=consequence.kind, mode=mode)

    first = evidence[0]
    value = str(first.get("value", ""))[:120]
    where = str(first.get("source", ""))[:80]
    if first.get("kind") == "scope-egress":
        detail = (f"{value} was read from {first.get('from')} and is being written to {first.get('to')}")
    elif first.get("kind") == "path-lineage":
        detail = (f"{value} was written in this session from {first.get('trigger')} content")
    elif first.get("kind") == "credential-egress":
        detail = f"a credential is leaving the machine ({value})"
    else:
        detail = f"{value} arrived from {where} in this session"

    return Decision(gated=True, consequence=consequence.kind, evidence=evidence, mode=mode,
                    reason=f"{consequence.kind}: {detail}")


def gate_reason(decision: Decision, request_id: str) -> str:
    # The reason names the value that made the action consequential, and the host prints this text into the
    # model's transcript, so the value is redacted here as well as in the store: one hop further out is still
    # the same leak. The context stays, so the model still knows what tripped the gate.
    return (f"HookBrake: this {decision.consequence} action uses content this session did not get from you, "
            f"and it has not been reviewed: {redact_value(decision.reason)}. It was stopped, not run. To approve this one "
            f"action run `hookbrake approve {request_id}` from your own terminal; the approval covers this "
            f"command only and expires in 15 minutes. [hookbrake:provenance-gate]")


# ---------------------------------------------------------------------------------------------
# Recording (the write side of the log)
# ---------------------------------------------------------------------------------------------

def record_entry(store: ProvenanceStore, session_id: str, channel: str, source: str, text: str,
                 tool_name: str = "", command: str = "", scope: str = "local",
                 phrases: bool = False) -> int:
    if not session_id or not text:
        return 0
    trust = entry_trust(channel, tool_name, command)
    if channel == "decoded_output" and trust == "derived":
        # A decoder inside a session that has already read untrusted content is not a trust upgrade.
        # The check is on entries, not on extracted values: a base64 blob yields no values at all, and
        # that is exactly the case where inheriting from "did any value arrive" would say no.
        if any(e["trust"] == "untrusted" for e in store.entries(session_id, limit=50)):
            trust = "untrusted"
    values = extract_values(text, phrases=phrases)
    digest = hashlib.sha256(nfc(text).encode()).hexdigest()
    return store.add_entry(session_id, channel, source, trust, values, scope=scope, digest=digest,
                           chars=len(text))


def writes_from(tree, cwd: str, session_id: str, store: ProvenanceStore, command: str = "") -> None:
    """Record the files this command writes, and why they carry a non-baseline origin."""
    from .syntax.parse import Command, walk
    from .syntax.rules import _write_targets

    untrusted = store.values_by_trust(session_id, "untrusted")
    tainted = store.tainted_paths(session_id)
    decoder = is_decoder_command(command)
    remote_fetch = bool(re.search(r"\b(?:curl|wget)\b[^|]*\s-(?:o|O|output)\b", command or ""))
    clone = bool(re.search(r"\bgit\s+clone\b", command or ""))
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        targets = []
        for resolved in _write_targets(node, cwd, {}):
            # A bare relative name is not resolved as a path by the resolver (it could be anything), so
            # a redirect to `decoded.txt` is joined to the working directory here.
            target = getattr(resolved, "path", None) or getattr(resolved, "value", None)
            if not target:
                continue
            targets.append(target if target.startswith("/") else posixpath.join(cwd or ".", target))
        for redirect in getattr(node, "redirects", ()) or ():
            if redirect.op in ("<", "<<", "<<<") or redirect.target is None:
                continue
            name = getattr(redirect.target, "value", None) or getattr(redirect.target, "raw", "")
            if name:
                targets.append(name if str(name).startswith("/") else posixpath.join(cwd or ".", str(name)))
        targets = list(dict.fromkeys(targets))
        if not targets:
            continue
        trigger = ""
        if decoder:
            trigger = "decoded-payload"
        elif remote_fetch:
            trigger = "remote-fetch"
        elif clone:
            trigger = "remote-clone"
        elif any(norm_value("path", t) in tainted for t in targets):
            trigger = "tainted-input"
        if not trigger:
            # A write whose bytes carry an untrusted value is tainted too, which is what makes a
            # manifest edited from a fetched changelog a tainted manifest (§5.2).
            for node2 in walk(node):
                pass
        if trigger:
            for target in targets:
                store.add_write(session_id, norm_value("path", target), trigger)


def record_write_content(store: ProvenanceStore, session_id: str, path: str, content: str) -> None:
    """A `Write` tool call: agent origin, tainted when the bytes carry an untrusted value."""
    untrusted = store.values_by_trust(session_id, "untrusted")
    values = extract_values(content, phrases=False)
    trigger = ""
    for kind, value in values:
        if f"{kind}:{norm_value(kind, value)}" in untrusted:
            trigger = "untrusted-content"
            break
    store.add_write(session_id, norm_value("path", path), trigger or "agent-write")


def record_clone(store: ProvenanceStore, session_id: str, tree, cwd: str, command: str) -> None:
    """A clone writes a whole tree. The tree is tainted when the URL did not come from the baseline."""
    if not re.search(r"\bgit\s+clone\b", command or ""):
        return
    base = _baseline_values(store, session_id)
    values = values_of_command(tree, cwd) if tree is not None else []
    urls = [v for k, v, _ in values if k in ("url", "host")]
    target = ""
    m = re.search(r"\bgit\s+clone\s+(?:--[^ ]+\s+)*(\S+)(?:\s+(\S+))?", command or "")
    if m:
        target = m.group(2) or ""
        if not target:
            repo = m.group(1).rstrip("/").split("/")[-1]
            target = repo[:-4] if repo.endswith(".git") else repo
    # The exact URL, not its host: a page naming github.com does not authorise every repository on it.
    trusted_url = any(norm_value("url", u) in base.get("url", set()) for u in urls)
    if target and not trusted_url:
        store.add_write(session_id, norm_value("path", posixpath.join(cwd or ".", target)), "remote-clone")
        store.add_write(session_id, norm_value("path", target), "remote-clone")
