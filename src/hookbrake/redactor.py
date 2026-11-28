"""Deterministic PostToolUse secret detection and stable-hash redactor."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import List, Tuple

_SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("PEM_PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")),
    ("ANTHROPIC_KEY", re.compile(r"\bsk-ant-(?:api\d+-)?[A-Za-z0-9_-]{20,}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}\b")),
    ("GITHUB_PAT", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("PYPI_TOKEN", re.compile(r"\bpypi-[A-Za-z0-9_-]{30,}\b")),
    ("STRIPE_KEY", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{15,}\b")),
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("HF_TOKEN", re.compile(r"\bhf_[A-Za-z0-9]{20,}\b")),
    ("REPLICATE_TOKEN", re.compile(r"\br8_[A-Za-z0-9]{20,}\b")),
    ("JWT_TOKEN", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,}\b")),
    ("DB_URL_PASSWORD", re.compile(r"((?:postgres|postgresql|mysql|mongodb\+srv|mongodb|redis|amqp)://[^:\s/@]*:)([^@\s/]+)(?=@)")),
    ("BEARER_TOKEN", re.compile(r"(?i)(?<=Bearer\s)[A-Za-z0-9._-]{24,}\b")),
]


@dataclass
class RedactionResult:
    text: str
    count: int
    types_found: List[str] = field(default_factory=list)


def redact_secrets(text: str) -> RedactionResult:
    """Scrub recognized provider secrets, tokens, and private keys before LLM ingestion."""
    if not text:
        return RedactionResult(text="", count=0)

    redacted = text
    total = 0
    found_types: List[str] = []

    for label, pattern in _SECRET_PATTERNS:
        def _replacer(match: re.Match[str], kind: str = label) -> str:
            nonlocal total
            total += 1
            if kind not in found_types:
                found_types.append(kind)
            if match.lastindex and match.lastindex >= 2:
                prefix, secret = match.group(1), match.group(2)
            else:
                prefix, secret = "", match.group(0)
            digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()[:6]
            return f"{prefix}<REDACTED:{kind}:{digest}>"

        redacted = pattern.sub(_replacer, redacted)

    return RedactionResult(text=redacted, count=total, types_found=found_types)
