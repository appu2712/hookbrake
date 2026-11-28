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
    r"(?:^=== FAILURES ===|^FAIL\b|^FAILED\b|^--- FAIL:|AssertionError|Traceback \(most recent call last\)|^E\s+assert\b|Error:|^\s*×\s"
    r"|\berror\b|\bfail(?:ed|ure|ures|ing)?\b|\bfatal\b|\bpanic\b|\bexception\b|\bsegmentation fault\b|\bERR!|\babort(?:ed)?\b"
    r"|\bkilled\b|\bpermission denied\b|\bconnection refused\b|\btimed? ?out\b|\bexit(?:ed)?(?: with)?(?: code| status)?\s*[1-9]\d*\b"
    r"|\bundefined reference\b|\bcannot\b|\bnot found\b|^\s*at\s+\S+\(.*:\d+\)|^\s*-->\s+\S+:\d+)",
    re.IGNORECASE,
)
# Weaker signals: pinned after failures, before plain head/tail filling.
# Cheap substring prefilter: every _FAILURE_MARKER alternative contains one of these (case-insensitively), or starts with "at ".
_FAILURE_KEYS = ("fail", "error", "fatal", "panic", "exception", "segmentation", "err!", "abort", "killed", "denied",
                 "refused", "time", "exit", "undefined", "cannot", "not found", "assert", "traceback", "\u00d7", "-->")
_WARNING_KEYS = ("warn", "deprecat", "err", "not ok", "skipped")


def _line_is_failure(ln: str) -> bool:
    low = ln.lower()
    if not (any(k in low for k in _FAILURE_KEYS) or low.lstrip().startswith("at ")):
        return False
    return bool(_FAILURE_MARKER.search(ln)) and not _ZERO_ERRORS.search(ln)


def _line_is_warning(ln: str) -> bool:
    low = ln.lower()
    return any(k in low for k in _WARNING_KEYS) and bool(_WARNING_MARKER.search(ln))


_WARNING_MARKER = re.compile(r"warn|deprecat|\bERR\b|\bnot ok\b|\bskipped\b", re.IGNORECASE)
_PASS_LINE_NOTE = re.compile(r"warn|deprecat|\\b(?:error|fatal|panic|exception)\\b\\s*[:(\\[]|unhandled|flaky|took \\d", re.IGNORECASE)
_ZERO_ERRORS = re.compile(r"\b0\s+(?:errors?|failed|failures)\b|\berrors?\s*[=:]\s*0\b", re.IGNORECASE)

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
        path = header.split(" b/")[-1] if " b/" in header else header
        base = path.rsplit("/", 1)[-1].strip().strip('"')
        is_noisy = base in _LOCKFILE_NAMES or base.endswith(".min.js")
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
        ) and "FAIL" not in stripped and not _PASS_LINE_NOTE.search(stripped):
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


_MAX_LINE = 400
_FAILURE_ID_LINE = re.compile(r"^\s*(?:FAILED|FAIL|ERROR|--- FAIL:|not ok)\b")


def _clip_line(line: str) -> str:
    """
    Bound a single line. A long line keeps its first 60 chars plus short windows around up to 3 failure markers
    (first, middle, last), with a count of what was clipped. With no marker it keeps the start.
    """
    if len(line) <= _MAX_LINE:
        return line
    pos: List[int] = []
    for m in _FAILURE_MARKER.finditer(line):
        if not pos or m.start() - pos[-1] >= 120:
            pos.append(m.start())
        if len(pos) >= 2000:
            break
    if not pos:
        # No marker anywhere: keep the start, the middle and the end, since nothing says where the cause is.
        mid = len(line) // 2
        return (line[:160] + f" ... [hookbrake clipped {mid - 40 - 160:,} chars] ... " + line[mid - 40:mid + 40]
                + f" ... [hookbrake clipped {len(line) - 120 - (mid + 40):,} chars] ... " + line[-120:])
    picks = sorted({pos[0], pos[len(pos) // 2], pos[-1]})
    wins = [(0, 60)]
    for p0 in picks:
        wins.append((max(0, p0 - 40), min(len(line), p0 + 100)))
    wins.sort()
    merged: List[List[int]] = []
    for lo, hi in wins:
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    out = ""
    prev = 0
    for lo, hi in merged:
        if lo > prev:
            out += f" ... [hookbrake clipped {lo - prev:,} chars] ... "
        out += line[lo:hi]
        prev = hi
    if prev < len(line):
        out += f" ... [hookbrake clipped {len(line) - prev:,} chars of this line]"
    return out


def _failure_list_trim(lines: List[str], clipped: List[str], fail_idx: List[int], budget: int) -> Optional[str]:
    """
    Used when the per-failure context view cannot show every failure. Lists failure lines back to back, in log order,
    with no gap marker between them (about 55 chars per failure instead of about 100), after the first 3 and before the
    last 8 lines. Identical failure lines are listed once. If even this does not fit, it lists as many as fit,
    alternating from both ends, and says how many were left out.
    """
    n = len(lines)
    head = list(range(min(3, n)))
    tail = [k for k in range(max(3, n - 8), n)]
    fixed = set(head) | set(tail)
    used = sum(len(clipped[i]) + 1 for i in fixed) + 2 * 46 + 90
    seen = set()
    cand: List[int] = []
    for i in fail_idx:
        if i in fixed:
            continue
        txt = lines[i].strip()
        if txt in seen:
            continue
        seen.add(txt)
        cand.append(i)
    ids = [i for i in cand if _FAILURE_ID_LINE.match(lines[i])]
    others = [i for i in cand if i not in set(ids)]

    def _alt(seq: List[int]) -> List[int]:
        res: List[int] = []
        lo, hi = 0, len(seq) - 1
        while lo <= hi:
            res.append(seq[lo])
            if hi != lo:
                res.append(seq[hi])
            lo, hi = lo + 1, hi - 1
        return res

    def _text(i: int, short: bool) -> str:
        t = clipped[i]
        if short and _FAILURE_ID_LINE.match(lines[i]) and " - " in t:
            t = t.split(" - ", 1)[0]
        return t[:160]

    # Identifier lines come first. If they do not all fit in full, shorten them to the bare test id.
    full = sum(len(_text(i, False)) + 1 for i in ids)
    short = full > budget - used
    keep: List[int] = []
    for i in _alt(ids) + _alt(others):
        c = len(_text(i, short)) + 1
        if used + c > budget:
            continue
        used += c
        keep.append(i)
    keep.sort()
    listed_all = len(keep) == len(cand)
    shown = len(keep) + sum(1 for i in fail_idx if i in fixed)
    out = [clipped[i] for i in head]
    out.append(f"... [hookbrake: {len(fail_idx)} lines that look like failures; listing {shown}"
               f"{'' if listed_all else ', the rest are only in the raw log'}"
               f"{'; test ids shortened' if short else ''}] ...")
    out.extend(_text(i, short) for i in keep)
    out.append("... [hookbrake: last lines] ...")
    out.extend(clipped[i] for i in tail)
    return "\n".join(out)


def _failure_preserving_trim(text: str, budget_chars: int) -> str:
    """
    Trim oversized text to about budget_chars. Order of priority: the last 8 and first 3 lines (final summary, command),
    one identifying line for every failure marker, then context around failures (alternating from both ends), warnings,
    and finally tail then head lines. If not every failure fits, say how many are shown.
    """
    if len(text) <= budget_chars:
        return text

    lines = text.splitlines()
    n = len(lines)
    clipped = [_clip_line(ln) for ln in lines]
    fail_idx = [i for i, ln in enumerate(lines) if _line_is_failure(ln)]
    fail_set = set(fail_idx)
    warn_idx = [i for i, ln in enumerate(lines) if i not in fail_set and _line_is_warning(ln)]

    selected: Set[int] = set()
    used = 0
    budget = max(200, budget_chars - 160)  # room for the trailing notes

    def _take(i: int) -> bool:
        nonlocal used
        if i < 0 or i >= n:
            return False
        if i in selected:
            return True
        cost = len(clipped[i]) + 1 + (0 if (i - 1 in selected or i + 1 in selected) else 46)  # 46 = a gap marker
        if used + cost <= budget:
            selected.add(i)
            used += cost
            return True
        return False

    for k in range(n - 1, max(-1, n - 9), -1):
        _take(k)
    for k in range(min(3, n)):
        _take(k)

    # One identifying line per failure, alternating from both ends so neither end starves.
    def _alternate(seq: List[int]) -> List[int]:
        out: List[int] = []
        lo, hi = 0, len(seq) - 1
        while lo <= hi:
            out.append(seq[lo])
            if hi != lo:
                out.append(seq[hi])
            lo, hi = lo + 1, hi - 1
        return out

    shown_failures = 0
    for i in _alternate(fail_idx):
        if _take(i):
            shown_failures += 1
    # Context around failures, nearest lines first, alternating ends.
    for i in _alternate(fail_idx):
        if i in selected:
            for k in (i + 1, i - 1, i + 2, i - 2, i + 3, i + 4, i + 5):
                _take(k)
    for i in _alternate(warn_idx):
        _take(i)
    for i in range(n - 1, -1, -1):
        if i in selected:
            continue
        if not _take(i) and used >= budget * 0.9:
            break

    if fail_idx and shown_failures < len(fail_idx):
        compact = _failure_list_trim(lines, clipped, fail_idx, budget)
        if compact is not None:
            return compact

    out: List[str] = []
    prev = -1
    for i in sorted(selected):
        if prev != -1 and i > prev + 1:
            out.append(f"... [hookbrake omitted {i - prev - 1} lines] ...")
        out.append(clipped[i])
        prev = i
    if selected and max(selected) < n - 1:
        out.append(f"... [hookbrake omitted {n - 1 - max(selected)} trailing lines] ...")
    if fail_idx and shown_failures < len(fail_idx):
        out.append(f"[hookbrake: showing {shown_failures} of {len(fail_idx)} lines that look like failures; the rest are in the raw log]")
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
