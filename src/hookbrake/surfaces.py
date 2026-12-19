"""Mediated and native tool surfaces, kept independent on purpose.

Correction 8: the two surfaces are investigated separately and round-trip work is not confined to one host or to hosts
without a shell. That is a discipline, not a preference, so it lives here as code that refuses the moves which would blur
them:

  * a finding carries the surface it was measured on, and cannot be attached to another one;
  * findings are never pooled across surfaces;
  * a surface whose capabilities have not been observed cannot produce a finding at all - it is BLOCKED, not negative.

Nothing here runs anything. It is the bookkeeping that makes a later measurement mean what it says.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

from .pilot import Blocked

NATIVE = "native"
MEDIATED = "mediated"


@dataclass(frozen=True)
class Surface:
    """One way an agent reaches tools. `verified` means the capabilities were observed on this host, not assumed."""
    name: str                      # 'native' or 'mediated'
    host: str
    tool_surface: str              # 'native-tools', 'mcp', ...
    has_shell: bool
    can_chain_calls: bool
    verified: bool
    evidence: str = ""             # where the capability claim comes from

    def __post_init__(self):
        if self.name not in (NATIVE, MEDIATED):
            raise Blocked("unknown surface class")
        if self.verified and not self.evidence:
            raise Blocked("a verified surface must name its evidence")


@dataclass(frozen=True)
class Finding:
    """A measurement, bound to the surface it was made on. There is no unbound finding."""
    surface: Surface
    claim: str
    detail: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self):
        if not self.surface.verified:
            raise Blocked("capabilities not observed on this surface: a finding here would be BLOCKED, not negative")
        if not self.claim.strip():
            raise Blocked("a finding needs a claim")


def compare(a: Finding, b: Finding) -> dict:
    """Two findings may be reported side by side; they may not be pooled into one number."""
    if a.surface.name != b.surface.name:
        raise Blocked("findings from different surfaces are not pooled")
    return {"surface": a.surface.name, "host": a.surface.host, "left": a.claim, "right": b.claim}


def pool(findings: Sequence[Finding]) -> dict:
    """Pool only within one surface. Anything else is the mistake this module exists to prevent."""
    if not findings:
        raise Blocked("nothing to pool")
    names = {f.surface.name for f in findings}
    hosts = {f.surface.host for f in findings}
    if len(names) != 1:
        raise Blocked("cannot pool across surfaces")
    if len(hosts) != 1:
        raise Blocked("cannot pool across hosts without saying so; report them separately")
    return {"surface": names.pop(), "host": hosts.pop(), "n": len(findings),
            "claims": [f.claim for f in findings]}


def implies(a: Surface, b: Surface) -> bool:
    """Whether a result on one surface may be read as a result on another. It never may; that is the whole point."""
    return False


def observed_from_init(events, host: str) -> Surface:
    """Read a host's own init event and describe the surface it actually offered.

    This exists because we assumed a shell and had no evidence for it. The archived canary stream from this host lists
    only permission tools in its init event, which is not a native shell surface however the session was launched.
    """
    tools = []
    for event in events:
        if isinstance(event, dict) and event.get("event") == "init":
            init = event.get("init") or {}
            tools = list(init.get("tools") or [])
            break
    has_shell = any(name in ("shell", "bash", "run_command", "terminal", "exec") for name in tools)
    return Surface(MEDIATED if not has_shell else NATIVE, host, "native-tools" if has_shell else "unknown",
                   has_shell, False, True, evidence=f"init event tools={tools}")
