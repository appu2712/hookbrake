"""Lossless-pointer structured compactor for noisy test runners, lockfiles, and logs."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Set, Tuple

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
    "=== RUN",
    "test result:",
    "PASS ",
    "FAIL ",
    "Tests:",
    " ... ok",
    " PASSED",
)

_PYTEST_PROGRESS_LINE = re.compile(r"^[^\s]+\.py\s+[.sFxE]+(?:\s+\[\s*\d+%\])?$")
_PYTEST_VERBOSE_PASS = re.compile(r"^.+\s+(?:PASSED|SKIPPED|XFAIL)(?:\s+\[\s*\d+%\])?$")
_CARGO_PASS = re.compile(r"^test\s+\S+\s+\.\.\.\s+ok$")
_JEST_FILE_PASS = re.compile(r"^PASS\s+\S+")
_FAILURE_MARKER = re.compile(
    r"(?:^=== FAILURES ===|^FAIL\b|^FAILED\b|^--- FAIL:|AssertionError|Traceback \(most recent call last\)|^E\s+assert\b|Error:|^\s*×\s)",
    re.IGNORECASE,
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
        is_noisy = any(name in header or ".min.js" in header for name in _LOCKFILE_NAMES)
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
    """Preserve failure frames, assertions, and summary while collapsing passing test noise."""
    if not any(tok in text for tok in _TEST_INDICATORS):
        return None

    lines = text.splitlines()
    kept: List[str] = []
    skipped_pass = 0
    i = 0

    while i < len(lines):
        stripped = lines[i].strip()
        # Go test verbose: strip "=== RUN   TestX" only when paired immediately with "--- PASS: TestX"
        if stripped.startswith("=== RUN") and i + 1 < len(lines) and lines[i + 1].strip().startswith("--- PASS:"):
            skipped_pass += 1
            i += 2
            continue
        if re.fullmatch(r"[.sFxE]+", stripped) and len(stripped) > 10 and "F" not in stripped and "E" not in stripped:
            skipped_pass += len(stripped)
            i += 1
            continue
        if _PYTEST_PROGRESS_LINE.match(stripped) and "F" not in stripped.split()[1] and "E" not in stripped.split()[1]:
            skipped_pass += len(stripped.split()[1])
            i += 1
            continue
        if (
            _PYTEST_VERBOSE_PASS.match(stripped)
            or _CARGO_PASS.match(stripped)
            or _JEST_FILE_PASS.match(stripped)
            or stripped.startswith("PASSED ")
            or stripped.startswith("ok ")
            or stripped.endswith("... ok")
            or stripped.endswith("...ok")
            or stripped.startswith("--- PASS:")
            or re.match(r"^[✓√✔]\s+", stripped)
        ) and "FAIL" not in stripped:
            skipped_pass += 1
            i += 1
            continue
        kept.append(lines[i])
        i += 1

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

    def _flush() -> None:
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


def _failure_preserving_trim(text: str, budget_chars: int) -> str:
    """
    Trim oversized text to budget_chars while pinning any failure/traceback lines
    anywhere in the output (head, middle, or tail) before filling remaining budget with head/tail context.
    """
    if len(text) <= budget_chars:
        return text

    lines = text.splitlines()
    n = len(lines)
    if n <= 4:
        head_len = int(budget_chars * 0.35)
        tail_len = budget_chars - head_len
        omitted = len(text) - head_len - tail_len
        return f"{text[:head_len]}\n\n... [hookbrake omitted {omitted:,} middle chars] ...\n\n{text[-tail_len:]}"

    # 1. Identify pinned failure indices (+2 lines before, +5 lines after)
    pinned: Set[int] = set()
    for idx, ln in enumerate(lines):
        if _FAILURE_MARKER.search(ln):
            for k in range(max(0, idx - 2), min(n, idx + 6)):
                pinned.add(k)

    # Always pin first 3 lines and last 8 lines if possible
    for k in range(min(3, n)):
        pinned.add(k)
    for k in range(max(0, n - 8), n):
        pinned.add(k)

    # Build pinned segments within budget
    selected: Set[int] = set()
    used_chars = 0
    for idx in sorted(pinned):
        line_cost = len(lines[idx]) + 1
        if used_chars + line_cost <= budget_chars:
            selected.add(idx)
            used_chars += line_cost

    # 2. Spend remaining character budget on tail then head lines
    for idx in range(n - 1, -1, -1):
        if idx in selected:
            continue
        line_cost = len(lines[idx]) + 1
        if used_chars + line_cost <= budget_chars:
            selected.add(idx)
            used_chars += line_cost
        elif used_chars >= budget_chars * 0.9:
            break

    # 3. Render contiguous chunks with omission markers
    sorted_idx = sorted(selected)
    if not sorted_idx:
        head_len = int(budget_chars * 0.35)
        tail_len = budget_chars - head_len
        omitted = len(text) - head_len - tail_len
        return f"{text[:head_len]}\n\n... [hookbrake omitted {omitted:,} middle chars] ...\n\n{text[-tail_len:]}"

    out: List[str] = []
    prev_idx = -1
    for idx in sorted_idx:
        if prev_idx != -1 and idx > prev_idx + 1:
            skipped = idx - prev_idx - 1
            out.append(f"... [hookbrake omitted {skipped} non-failing lines] ...")
        out.append(lines[idx])
        prev_idx = idx
    if sorted_idx[-1] < n - 1:
        out.append(f"... [hookbrake omitted {n - 1 - sorted_idx[-1]} trailing lines] ...")
    return "\n".join(out)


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
        candidate = _failure_preserving_trim(candidate, threshold_chars)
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
        _existed = artifacts_dir.exists()
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "posix" and not _existed:  # never chmod a pre-existing dir
                os.chmod(artifacts_dir, 0o700)
        except OSError:
            pass
        digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:12]
        artifact_path = artifacts_dir / f"{digest}.log"
        if artifact_path.exists():
            try:
                if os.name == "posix":
                    os.chmod(artifact_path, 0o600)  # tighten files written by older versions
            except OSError:
                pass
        else:
            artifact_path.write_text(text, encoding="utf-8", errors="replace")
            try:
                if os.name == "posix":
                    os.chmod(artifact_path, 0o600)
            except OSError:
                pass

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
