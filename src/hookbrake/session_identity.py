"""P06.1: what a session *is*, and what may therefore be shared between events.

The directive is specific about the failure this closes. A session key built from a host conversation id alone is not an
identity: two checkouts of the same repository on one machine can share a conversation id, a project directory named
`app` exists on thousands of machines, and a literal default (`"wrap"`) made every unscoped run in the world one
bucket. Any of those silently shares loop history, rerun baselines and dedup state between things that are not the same
session.

So a scope is derived from every part that must agree before two events are the same session:

    host conversation id (when the host gives one)
  x exact project identity (realpath plus device and inode, not a basename)
  x worktree identity (a linked worktree is a different checkout with its own gitdir)
  x branch
  x integration / harness (the same conversation id in two integrations is not one session)
  x policy generation (state written under one policy is not reused under another)

and the derived value is an opaque digest. The digest is what state is keyed on and what may appear in model-visible
text: no path, no account id, no raw host id. The components are kept for operator diagnostics and are themselves
already safe (a basename, a branch, a short revision), never a filesystem path.

Three identity sources, in order of authority:

* **host** - the host gave a conversation/session id. Stateful checks are allowed.
* **invocation** - no conversation, but an explicit scoped invocation identity exists (the wrap CLI's own project
  scope, a CI run id, an explicit `--session`). Stateful checks are allowed, keyed on the same project identity, so
  two checkouts never share and one checkout keeps its own loop history.
* **none** - nothing identifies the caller. Every event gets its own scope and stateful checks are declined. The
  refusal is recorded rather than silent, and no default is invented.

Restarts, forks and concurrent sessions fall out of this rather than needing special cases: a restarted agent has a new
host id, so it gets a new scope and no cross-session reuse happens by construction; a forked agent inherits the parent's
host id only if the host says so, and otherwise derives its own; concurrent sessions differ in at least the host id or
the invocation identity.

The revision is *recorded* but deliberately not part of the key. Keying on it would throw the session's state away at
every commit, which is the opposite of what the state is for; recording it lets evidence be invalidated when the
revision moves without silently reusing it.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass, field
from typing import Dict, Optional

#: The scope-id prefix. Short, opaque, and safe to put in model-visible text.
SCOPE_PREFIX = "hb-s-"

HOST = "host"
INVOCATION = "invocation"
NONE = "none"


@dataclass(frozen=True)
class ProjectIdentity:
    """The exact identity of a working tree, with nothing that could be mistaken for another one."""

    root_key: str            # opaque digest of the exact filesystem identity
    label: str               # basename only, for operator logs
    exact: bool              # False when device/inode were unavailable and only the path was used
    vcs: str = "none"        # "git" | "none"
    worktree_key: str = ""   # opaque digest of the gitdir identity
    branch: str = ""
    revision: str = ""

    @property
    def shareable(self) -> Dict[str, str]:
        """What may be logged or recorded. Never a path, never a raw account id."""
        out = {"project": self.label, "exact": "yes" if self.exact else "no", "vcs": self.vcs}
        if self.branch:
            out["branch"] = self.branch
        if self.revision:
            out["revision"] = self.revision[:12]
        return out


@dataclass(frozen=True)
class SessionScope:
    """The identity a session's state is keyed on, plus why it is what it is."""

    scope_id: str
    source: str                      # HOST | INVOCATION | NONE
    stateful: bool
    reason: str
    project: ProjectIdentity
    integration: str = ""
    policy_generation: str = ""
    components: Dict[str, str] = field(default_factory=dict)

    @property
    def allows_cross_event_state(self) -> bool:
        return self.stateful

    def describe(self) -> str:
        """One operator-facing line. No path, no raw host id, no account id."""
        bits = [f"scope {self.scope_id}", self.source]
        if self.integration:
            bits.append(self.integration)
        if self.project.branch:
            bits.append("branch " + self.project.branch)
        if not self.stateful:
            bits.append("stateful declined: " + self.reason)
        return " | ".join(bits)


def _digest(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        h.update(part.encode("utf-8", "replace"))
        h.update(b"\x1f")
    return h.hexdigest()


def _find_git_dir(root: str) -> Optional[str]:
    """The gitdir for `root`, read from the filesystem. Never executes git, never reads repository content."""
    cur = root
    for _ in range(64):
        candidate = os.path.join(cur, ".git")
        try:
            if os.path.isdir(candidate):
                return os.path.realpath(candidate)
            if os.path.isfile(candidate):
                # A linked worktree: `.git` is a file naming the worktree's own gitdir.
                with open(candidate, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith("gitdir:"):
                            target = line.split(":", 1)[1].strip()
                            if not os.path.isabs(target):
                                target = os.path.join(cur, target)
                            return os.path.realpath(target)
        except OSError:
            return None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent
    return None


def _git_state(gitdir: str) -> tuple:
    """(branch, revision) from the gitdir, read as files. Empty strings when it cannot be read."""
    branch = revision = ""
    head_path = os.path.join(gitdir, "HEAD")
    try:
        with open(head_path, encoding="utf-8", errors="replace") as fh:
            head = fh.read().strip()
    except OSError:
        return branch, revision
    if head.startswith("ref:"):
        ref = head.split(":", 1)[1].strip()
        branch = ref.rsplit("/", 1)[-1] if ref.startswith("refs/heads/") else ref
        for base in (gitdir,):
            try:
                with open(os.path.join(base, ref), encoding="utf-8", errors="replace") as fh:
                    revision = fh.read().strip()
            except OSError:
                revision = ""
    else:
        revision = head  # detached HEAD
        branch = "detached"
    return branch, revision


def project_identity(cwd: str) -> ProjectIdentity:
    """The exact identity of the working tree `cwd` sits in."""
    try:
        root = os.path.realpath(cwd or ".")
        st = os.stat(root)
        root_key = _digest("dev:%d" % st.st_dev, "ino:%d" % st.st_ino)
        exact = True
    except OSError:
        root = os.path.realpath(cwd or ".")
        root_key = _digest("path:" + root)
        exact = False
    label = os.path.basename(root.rstrip(os.sep)) or root
    gitdir = _find_git_dir(root)
    if not gitdir:
        return ProjectIdentity(root_key=root_key, label=label, exact=exact)
    branch, revision = _git_state(gitdir)
    return ProjectIdentity(root_key=root_key, label=label, exact=exact, vcs="git",
                           worktree_key=_digest("gitdir:" + gitdir), branch=branch, revision=revision)


def derive(host_session: Optional[str] = None, cwd: Optional[str] = None, *,
           integration: str = "", policy_generation: str = "", invocation_id: str = "",
           project: Optional[ProjectIdentity] = None) -> SessionScope:
    """Derive the scope for one event. See the module docstring for the three identity sources."""
    proj = project or project_identity(cwd or os.getcwd())
    host_session = (host_session or "").strip()
    invocation_id = (invocation_id or "").strip()

    key_parts = [proj.root_key, proj.worktree_key, proj.branch, integration, policy_generation]
    if host_session:
        source, stateful = HOST, True
        key_parts.insert(0, "host:" + host_session)
        reason = "the host supplied a session identity"
    elif invocation_id:
        source, stateful = INVOCATION, True
        key_parts.insert(0, "inv:" + invocation_id)
        reason = "an explicit scoped invocation identity was supplied"
    else:
        source, stateful = NONE, False
        key_parts.insert(0, "unique:" + uuid.uuid4().hex)
        reason = ("no host session identity and no explicit invocation identity, so stateful checks are declined "
                  "for this event instead of being shared across projects")

    scope_id = SCOPE_PREFIX + _digest(*key_parts)[:16]
    components = {"source": source, **proj.shareable}
    if integration:
        components["integration"] = integration
    if policy_generation:
        components["policy_generation"] = policy_generation
    return SessionScope(scope_id=scope_id, source=source, stateful=stateful, reason=reason, project=proj,
                        integration=integration, policy_generation=policy_generation, components=components)


def invocation_scope(cwd: Optional[str] = None, *, integration: str = "wrap",
                     policy_generation: str = "") -> SessionScope:
    """The scope for a command-line invocation: the project itself, not a conversation.

    A wrap invocation has no conversation to be scoped by, and its state (loop history, rerun baselines) is per-project
    by design. The project identity above is exact - device and inode, worktree, branch - so two checkouts of the same
    repository never share, and the scope id is opaque so the state directory does not spell out a path.
    """
    return derive(None, cwd, integration=integration, policy_generation=policy_generation, invocation_id="cli")


#: The configuration fields that change what a delivery means. A policy version is a digest over these, so two
#: deliveries can be compared without recording the settings themselves.
_POLICY_FIELDS = (
    "compact_threshold_chars", "compact_min_input_chars", "digest_min_chars", "redact_secrets", "strict_policy",
    "recovery_pointer", "session_dedup", "host_reference_support", "host_recovery_verified",
    "host_truncation_tolerant", "host_retains_delivered", "admission_allow_character_floor", "prefetch_definitions",
)


def policy_fingerprint(config) -> str:
    """A short, stable digest of the settings that decide how a payload is treated.

    The exposure record needs to say which policy a delivery happened under, and recording the settings themselves would
    put configuration in an audit row. A digest answers "same policy or not" and nothing more, which is exactly what the
    record is for.
    """
    parts = []
    for name in _POLICY_FIELDS:
        value = getattr(config, name, None)
        parts.append(f"{name}={value!r}")
    return "p-" + _digest(*parts)[:12]


def source_version(cwd: str) -> str:
    """The project revision a delivery came from, or an empty string when there is no VCS to ask."""
    return project_identity(cwd).revision
