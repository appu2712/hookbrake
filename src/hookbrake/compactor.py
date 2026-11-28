"""Lossless-pointer structured compactor for noisy test runners, lockfiles, and logs."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

_LOCKFILE_NAMES = (
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    "Gemfile.lock",
    "composer.lock",
)

_TEST_INDICATORS = (
    "=== test session starts ===",
    "=== FAILURES ===",
    "Ran ",
    "FAILED (",
    "--- FAIL:",
    "--- PASS:",
    "test result:",
    "PASS ",
    "FAIL ",
    "Tests:",
    " ... ok",
)

_TS_PREFIX = re.compile(r"^\s*(?:\[\d{2,4}[-/:T.\s\dZ]+\]|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?)\s*")


@dataclass
class CompactionResult:
    text: str
    was_compacted: bool
    original_chars: int
    final_chars: int
    strategy: str
    artifact_path: Optional[Path] = None

    @property
    def chars_saved(self) -> int:
        return max(0, self.original_chars - self.final_chars)


def _collapse_lockfile_diffs(text: str) -> Optional[str]:
    """Collapse huge diff hunks for lockfiles and minified bundles while preserving code hunks."""
    if "diff --git " not in text:
        return None
    sections = re.split(r"(?=^diff --git )", text, flags=re.MULTILINE)
    out: List[str] = []
    changed = False
    for sec in sections:
        if not sec:
            continue
        header = sec.splitlines()[0]
        is_noisy = any(name in header or f".min.js" in header for name in _LOCKFILE_NAMES)
        lines = sec.splitlines()
        if is_noisy and len(lines) > 12:
            changed = True
            target = header.split(" b/")[-1] if " b/" in header else header
            out.append(f"{header}\n  [hookbrake: collapsed {len(lines)} lines of generated/lockfile diff in {target}]")
        else:
            out.append(sec.rstrip("\n"))
    if not changed:
        return None
    return "\n".join(out)


def _compact_test_output(text: str) -> Optional[str]:
    """Preserve failure frames, assertions, and summary while collapsing passing dot/line noise."""
    if not any(tok in text for tok in _TEST_INDICATORS):
        return None

    lines = text.splitlines()
    kept: List[str] = []
    skipped_pass = 0

    for line in lines:
        stripped = line.strip()
        # Collapse pytest/unittest pure dot lines or verbose PASSED lines
        if re.fullmatch(r"[.sFxE]+", stripped) and len(stripped) > 10:
            skipped_pass += len(stripped)
            continue
        if (
            stripped.endswith(" PASSED")
            or stripped.startswith("PASSED ")
            or stripped.startswith("ok ")
            or stripped.endswith("... ok")
            or stripped.endswith("...ok")
            or stripped.startswith("--- PASS:")
            or re.match(r"^[✓√✔]\s+", stripped)
        ) and "FAIL" not in stripped:
            skipped_pass += 1
            continue
        kept.append(line)

    if skipped_pass == 0 and len(kept) == len(lines):
        return None

    header_note = f"[hookbrake: collapsed {skipped_pass} passing test items; failure details preserved below]" if skipped_pass else ""
    body = "\n".join(kept)
    return f"{header_note}\n{body}".strip() if header_note else body


def _dedup_repeated_lines(text: str) -> str:
    """Fold consecutive identical/timestamp-identical log lines."""
    lines = text.splitlines()
    if len(lines) < 10:
        return text
    out: List[str] = []
    prev_norm: Optional[str] = None
    prev_raw: str = ""
    repeat_count = 0

    def _flush():
        if repeat_count > 1:
            out.append(f"{prev_raw}  [repeated {repeat_count}x]")
        elif prev_raw:
            out.append(prev_raw)

    for line in lines:
        norm = _TS_PREFIX.sub("", line).strip()
        if prev_norm is not None and norm == prev_norm and norm != "":
            repeat_count += 1
        else:
            if prev_norm is not None:
                _flush()
            prev_norm = norm
            prev_raw = line
            repeat_count = 1
    if prev_norm is not None:
        _flush()
    return "\n".join(out)


def _head_tail_trim(text: str, budget_chars: int) -> str:
    """Keep 35% head and 65% tail (errors/summaries sit at the bottom) when still over threshold."""
    if len(text) <= budget_chars:
        return text
    head_len = int(budget_chars * 0.35)
    tail_len = budget_chars - head_len
    omitted = len(text) - head_len - tail_len
    return f"{text[:head_len]}\n\n... [hookbrake omitted {omitted:,} middle chars] ...\n\n{text[-tail_len:]}"


def compact_output(
    text: str,
    threshold_chars: int = 4000,
    artifacts_dir: Optional[Path] = None,
) -> CompactionResult:
    """
    Compact oversized tool outputs while preserving failures and saving the full raw log
    to artifacts_dir when provided.
    """
    orig_len = len(text)
    if not text:
        return CompactionResult(text="", was_compacted=False, original_chars=0, final_chars=0, strategy="empty")

    strategy = "none"
    candidate = text

    lock_collapsed = _collapse_lockfile_diffs(candidate)
    if lock_collapsed is not None:
        candidate = lock_collapsed
        strategy = "lockfile_diff"

    if orig_len <= threshold_chars and lock_collapsed is None:
        return CompactionResult(
            text=text,
            was_compacted=False,
            original_chars=orig_len,
            final_chars=orig_len,
            strategy="passthrough",
        )

    test_compacted = _compact_test_output(candidate)
    if test_compacted is not None:
        candidate = test_compacted
        strategy = "test_output" if strategy == "none" else f"{strategy}+test_output"

    deduped = _dedup_repeated_lines(candidate)
    if len(deduped) < len(candidate):
        candidate = deduped
        strategy = "log_dedup" if strategy == "none" else f"{strategy}+log_dedup"

    if len(candidate) > threshold_chars:
        candidate = _head_tail_trim(candidate, threshold_chars)
        strategy = "head_tail" if strategy == "none" else f"{strategy}+head_tail"

    if len(candidate) >= orig_len:
        return CompactionResult(
            text=text,
            was_compacted=False,
            original_chars=orig_len,
            final_chars=orig_len,
            strategy="passthrough",
        )

    artifact_path: Optional[Path] = None
    if artifacts_dir is not None:
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:12]
        artifact_path = artifacts_dir / f"{digest}.log"
        if not artifact_path.exists():
            artifact_path.write_text(text, encoding="utf-8", errors="replace")

    pct = round((1.0 - (len(candidate) / orig_len)) * 100.0, 1)
    pointer = f"\n[hookbrake: compacted {orig_len:,} -> {len(candidate):,} chars (-{pct}%)"
    if artifact_path is not None:
        pointer += f" | raw log: {artifact_path}"
    pointer += "]"

    final_text = f"{candidate}{pointer}"
    return CompactionResult(
        text=final_text,
        was_compacted=True,
        original_chars=orig_len,
        final_chars=len(final_text),
        strategy=strategy,
        artifact_path=artifact_path,
    )
