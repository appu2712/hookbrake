"""Warn-only detector for secrets that have no known prefix (no sk-, ghp_, AKIA ...).

Two rules, both heuristic:
1. Context: a name that looks secret (password, secret, token, api_key, ...) assigned a value that is long
   enough, has enough character variety and is not a placeholder, path, URL or variable reference.
2. Standalone: a 32+ character token mixing upper, lower and digits with high entropy. Hex-only strings
   (git SHAs, checksums) and UUIDs are skipped on purpose.
It never redacts or blocks. Known-prefix secrets are the redactor's job. Expect false positives.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import List

_NAME = r"[A-Za-z0-9_.\-]*(?:password|passwd|pwd|secret|token|api[_\-]?key|apikey|access[_\-]?key|private[_\-]?key|auth|credential)[A-Za-z0-9_.\-]*"
_CTX = re.compile(r"(?i)\b(" + _NAME + r")\s*[:=]\s*[\"']?([^\s\"'`,;]{12,})")
_STANDALONE = re.compile(r"(?<![A-Za-z0-9+/_\-])([A-Za-z0-9+/_\-]{32,})(?![A-Za-z0-9+/_\-])")
_PLACEHOLDER = re.compile(r"(?i)(example|placeholder|changeme|your[_\-]|xxxx|\*{4,}|<[^>]*>|redacted|dummy|sample|test)")
_HEX = re.compile(r"^[0-9a-fA-F\-]+$")


def entropy(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in (s.count(ch) for ch in set(s)))


def _classes(s: str) -> int:
    return sum(bool(re.search(p, s)) for p in ("[a-z]", "[A-Z]", "[0-9]"))


@dataclass
class SecretScanResult:
    findings: List[str] = field(default_factory=list)  # kinds only, never the value

    @property
    def flagged(self) -> bool:
        return bool(self.findings)


def _plausible_ctx(v: str) -> bool:
    if v.startswith(("$", "${", "%", "/", "./", "http://", "https://", "{{", "os.", "env", "process.")):
        return False
    if _PLACEHOLDER.search(v) or "(" in v or "[" in v:
        return False
    return len(v) >= 12 and _classes(v) >= 2 and entropy(v) >= 3.0


def scan_text(text: str, max_chars: int = 200_000) -> SecretScanResult:
    res = SecretScanResult()
    if not text:
        return res
    text = text[:max_chars]
    for m in _CTX.finditer(text):
        if _plausible_ctx(m.group(2)):
            res.findings.append(f"value assigned to '{m.group(1)[:30]}'")
    for m in _STANDALONE.finditer(text):
        t = m.group(1)
        if _HEX.match(t) or _PLACEHOLDER.search(t) or "/" in t and t.count("/") > 2:
            continue
        if _classes(t) == 3 and entropy(t) >= 4.2:
            res.findings.append("long random-looking token")
    return res


def warning_for(res: SecretScanResult, source: str = "tool output") -> str:
    kinds = sorted(set(res.findings))
    return (f"[hookbrake] Possible unprefixed secret(s) in {source}: {len(res.findings)} match(es) ({'; '.join(kinds[:3])}). "
            "Heuristic, may be a false positive. Not redacted. Do not repeat these values in files, commits or messages.")
