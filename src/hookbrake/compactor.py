"""Lossless-pointer structured compactor for noisy test runners, lockfiles, and logs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import List, Optional, Set, Tuple

from .retrieval import handle_for_path
from .owneronly import restrict_to_owner
from .shapes import _no_duplicate_keys, _no_nonfinite, compact_json, compact_shape, shape_preservation
from .tokens import estimate_tokens, is_smaller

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
_WEAK_MARKER = re.compile(r"\bno such file\b|\bunauthori[sz]ed\b|\bforbidden\b|\bconnection reset\b|\bcertificate problem\b|\bquota exceeded\b|\bunhandled\b|\boomkilled\b|\bout of memory\b"
                        r"|\bcrashloop\w*|\bbackoff\b|\bevicted\b|\bnotready\b|\bdegraded\b|\bunhealthy\b", re.IGNORECASE)
_WARNING_KEYS = ("warn", "deprecat", "err", "not ok", "skipped")


def _line_is_failure(ln: str) -> bool:
    low = ln.lower()
    if not (any(k in low for k in _FAILURE_KEYS) or low.lstrip().startswith("at ")):
        return False
    return bool(_FAILURE_MARKER.search(ln)) and not _ZERO_ERRORS.search(ln)


def _line_is_weak(ln: str) -> bool:
    return bool(_WEAK_MARKER.search(ln)) and not _ZERO_ERRORS.search(ln)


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
    # Local token estimates (inferred, not a provider count): the fail-closed gate compares these.
    original_tokens: int = 0
    final_tokens: int = 0
    # Stable retrieve handle for the stored original, when it was saved (see retrieval.py).
    handle: Optional[str] = None
    # What the candidate provably keeps, when the mechanism can say: "lexical-lossless" for a JSON document whose
    # values and lexemes are unchanged, "" when the mechanism makes no such claim. The controller verifies against this.
    preservation: str = ""

    @property
    def chars_saved(self) -> int:
        """Signed: a replacement larger than the original reports a negative saving (audit A2).

        The 0.5.x property floored this at zero, so a payload that grew recorded no cost at all.
        """
        return self.original_chars - self.final_chars


_SUMMARY_LINE = re.compile(r"\b\d+\s+(?:failed|passed|error)", re.IGNORECASE)
_CHECKED_LINE = re.compile(r"checked\s+\d+\s+codes|\bdisagree\b", re.IGNORECASE)


def lean_digest_text(ordinary: str) -> str:
    """A digest with no head or tail context: failure lines, failure ids, counts and the retrieve pointer.

    Used only when the caller has decided it is smaller than the output the agent would have produced for itself (see
    `lean_digest` in the config). Everything that is context rather than evidence - the head of the log, the tail, blank
    lines, progress rows - is dropped; every line that names a failure and every counts line is kept, because a digest
    that loses a failure id costs a whole turn to recover from.
    """
    kept = []
    for line in ordinary.splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("[hookbrake:"):
            kept.append(line)
            continue
        if _line_is_failure(line) or _SUMMARY_LINE.search(line) or _CHECKED_LINE.search(line):
            kept.append(line)
    return "\n".join(kept)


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

# v3f decisive lines: the digest must never fold the lines that decide what to do next. A recorded run
# (10 Dec 2026, free model) kept the pass/fail counts but dropped the assertion, the model read the
# output as truncated and spent six turns re-reading files it had already read; the task cost 1.33x
# bare. So the test id, the assertion line and the expected-vs-actual lines are kept verbatim at any
# size, whatever budget the digest is working to.
_DECISIVE_LINE = re.compile(
    r"(?:^\s*(?:FAILED|FAIL|ERROR|--- FAIL:|not ok)\b"          # test ids
    r"|^\s*>?\s*(?:E\s+)?assert\b"                            # assertion lines (pytest "E   assert", bare assert)
    r"|^\s*E\s+\w+Error\b"                                    # the exception line under an assertion
    r"|^\s*(?:Expected|Actual|Received)\b"                      # pytest/jest expected vs actual
    r"|^\s*[A-Za-z_][\w.]*(?:Error|Exception|Warning)\s*:"      # a Python exception line, however qualified
    r"|^\s*raise\s+\w"                                          # the raise site inside a traceback
    r"|^\s*(?:panic:|Caused by:|fatal:)"                          # Go, Java and git
    r"|but got\b)"                                              # generic expected-vs-actual prose
)


# The decisive block rides outside the documented size bound, up to this share of the raw output. Past it the
# digest is no longer saving enough to justify the extra lines, and the whole output passes through untouched.
#: A digest has to be worth its place, on two conditions that always apply together:
#:
#: 1. it saves at least _DIGEST_MIN_SAVED_CHARS characters on the file, and
#: 2. it is at most _DIGEST_MAX_FRACTION of the file.
#:
#: Neither alone says what we mean. A fraction alone cannot govern a cost that is fixed: every digest carries about
#: 820 characters before a single failure line (footer ~157, raw-log hint ~367, head/tail ~300), so on a 6,800-char log
#: the digest is a third of the file while still saving 4,500 characters - a quarter bound would refuse that, and did,
#: on 655 tests. An absolute saving alone would let a digest that is most of the file through on a small log. Together
#: they say "a saving worth making" and "a summary that is genuinely shorter".
#:
#: Measured against the only thing actually in front of us: the file is what the model receives if we do nothing. There
#: is deliberately no ratio against a grep of the same text - HookBrake sits at delivery, not where the agent decides
#: what to run. The command has already run and the output already exists, so passing through does not make the model
#: spend what a grep would have cost, it makes it spend the whole output. And the case where the agent really would
#: have grepped - redirect to a file and grep the file - never reaches us, because there is no big output to see. Each
#: file's grep baseline is recorded in the measurement table as a reported number, never as a gate.
#:
#: Measured 2026-12-31 on real logs: a 153,740-char Codex verify.sh output digests to 3,562 chars (2.3% of the file,
#: 150,178 saved) and compacts; a 30,750-char CI log to 2,334 (7.6%, 28,416 saved) and compacts; a 13,329-char pytest
#: output to 2,578 (19.3%, 10,751 saved) and compacts; a 12,600-char Go build to 2,398 (19.0%, 10,202 saved) and compacts.
_DIGEST_MIN_SAVED_CHARS = 2000
_DIGEST_MAX_FRACTION = 0.50
#: The strategies that are failure-preserving digests of a log. Shapes (JSON, tables, diffs) are not: their contract is
#: structural and a fraction of the file says nothing about them.
_DIGEST_STRATEGY_MARKERS = ("pytest_digest", "head_tail", "failure_detail", "log_dedup", "test_output")


def _is_digest_strategy(strategy: str) -> bool:
    return any(marker in strategy for marker in _DIGEST_STRATEGY_MARKERS)


def grep_baseline_chars(text: str) -> int:
    """The size, in characters, of `grep -E 'FAILED|Error|assert'` run on this text.

    Reported, never a gate: it is what a grep of the same log would have returned, which is useful in a measurement
    table and misleading as a rule (see the note above _DIGEST_MIN_SAVED_CHARS).
    """
    return sum(len(line) + 1 for line in text.splitlines() if _DIGEST_BASELINE_RX.search(line))


_DIGEST_BASELINE_RX = re.compile(r"FAILED|Error|assert")


def digest_is_worth_it(digest_chars: int, file_chars: int) -> bool:
    """Whether a digest of this size is a saving worth making on this file."""
    if file_chars - digest_chars < _DIGEST_MIN_SAVED_CHARS:
        return False
    return digest_chars <= _DIGEST_MAX_FRACTION * file_chars


_DECISIVE_MAX_RATIO = 0.9
#: How large a digest may be, as a share of the raw log. The threshold answers "is this output big enough to bother
#: with"; it does not answer "how large may the digest be", and tying the two together meant the logs with the most
#: failures - the ones a summary helps most - could never fit one. Measured on this project's own full suite output
#: (73,815 chars, 615 lines, 34 failure sections): a 2 x threshold budget (5,000 chars) fit no shape, every candidate
#: was larger, and the log reached the model whole. At 40% of the log (29,526) the pytest shape fits and produces
#: 28,003 chars, 38% of the file - a 45,812-char saving on a log that previously saved nothing.
#: The worth-it gate (compactor.digest_is_worth_it) is still the outer bound: at most half the file, and at least
#: 2,000 characters saved.
#: Shapes that summarise the input rather than slice it. When one of these fits the budget it wins over head_tail even
#: when head_tail is shorter: a summary says what is in the output, two arbitrary slices do not.
_STRUCTURED_SHAPES = frozenset({"json", "diff", "diagnostics", "table", "env", "listing"})

_DIGEST_SHAPE_BUDGET_FRACTION = 0.40


def _shape_budget(orig_len: int) -> int:
    """The character budget a digest shape may fill, derived from the log it summarises."""
    return max(1, int(_DIGEST_SHAPE_BUDGET_FRACTION * orig_len))


_DECISIVE_HEAD = "... [hookbrake: decisive lines kept verbatim below"


_TRACEBACK_HEAD = "Traceback (most recent call last):"


def _traceback_tails(lines: "List[str]") -> "List[int]":
    """Line numbers of the exception line of each Python traceback, and the raise line just above it.

    A traceback's answer is its last line - `pkg.errors.InsufficientFunds: account 9912 has balance 0` - and
    the frame that raised it. In a long frame list that line sits in the middle of the output, where a
    head-and-tail fold drops it. The class name is not known in advance (`InsufficientFunds` is not an
    `Error`), so the shape is what is matched: the first line after the frame block that is not indented.
    """
    out: "List[int]" = []
    for i, ln in enumerate(lines):
        if ln.strip() != _TRACEBACK_HEAD:
            continue
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j][:1] in (" ", "\t")):
            j += 1
        if j >= len(lines):
            continue
        out.append(j)
        k = j - 1
        while k > i and not lines[k].strip():
            k -= 1
        if k > i and lines[k].lstrip().startswith("raise "):
            out.append(k)
    return out


def _decisive_indexed(text: str) -> "List[tuple[int, str]]":
    """(line number, line) for every decisive line, in log order (duplicates dropped)."""
    out: "List[tuple[int, str]]" = []
    seen = set()
    lines = text.splitlines()
    tails = set(_traceback_tails(lines))
    for i, ln in enumerate(lines):
        if i not in tails and not _DECISIVE_LINE.search(ln):
            continue
        key = ln.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append((i, ln))
    return out


def _decisive_lines(text: str) -> List[str]:
    """The lines that must survive any fold, verbatim and in log order (duplicates dropped)."""
    return [ln for _, ln in _decisive_indexed(text)]


def _missing_failure_ids(candidate: str, text: str, budget: "Optional[int]" = None) -> "Optional[str]":
    """The failed-test ids the digest does not name, as a block, "" when it names every one, or None when it cannot.

    None means the missing ids do not fit the id list's own cap, and the caller must pass the log through rather than
    emit a digest that names some failures and not others: a digest that says "8 of 1,200" cannot be acted on, and the
    reader has to fetch the rest anyway.

    The complete id list is the one thing the size budget does not get to spend: an id line costs tens of characters
    while the retrieval it prevents costs a whole turn, and a digest that names 8 failures out of 1,200 cannot be acted
    on. The shape keeps every id when it has room; when it does not, this puts the rest back inside the id list's own
    8,000-character cap. Measured on the hook path with a 79,015-character log of 400 failures: the replacement the host
    received printed "this block prints 8 of 1201" and named no failure from the summary at all.
    """
    budget = _ID_LIST_BUDGET if budget is None else budget
    present = candidate
    ids: List[str] = []
    seen = set()
    for ln in text.splitlines():
        if not _FAILURE_ID_LINE.match(ln):
            continue
        ident = re.sub(r"^(?:FAILED|FAIL|ERROR|--- FAIL:|not ok)\s+", "", ln.strip()).split(" - ", 1)[0][:160]
        if ident in seen or ident.split("::")[-1] in present:
            continue
        seen.add(ident)
        ids.append(ident)
    if not ids:
        # A log with no pytest summary block names its failures only in the section headers, so those are the identity
        # to check: the v3b tests found 40 of 60 failures unnamed on exactly this shape.
        # Section headers are the identity a summary-less log has, and they are read line by line rather than through
        # _pytest_outer_sections, which declines a log whose sections start far down the file: measured on a 60-failure
        # log with 3,000 passing lines in front, it returned None and 57 of 60 failures went unnamed.
        for ln in text.splitlines():
            if not re.match(r"^_+ \S.* _+$", ln) or re.match(r"^=+ ", ln):
                continue
            name = ln.strip("_ ").strip()[:60]
            if name and name not in present and name not in seen:
                seen.add(name)
                ids.append(name)
    if not ids:
        return ""
    by_file: dict = {}
    order: List[str] = []
    for ident in ids:
        f, sep, nm = ident.partition("::")
        key = f if sep else ""
        if key not in by_file:
            by_file[key] = []
            order.append(key)
        by_file[key].append(nm if sep else f)
    lines = [(f"{k}: " if k else "") + ", ".join(by_file[k]) for k in order]
    head = (f"... [hookbrake: all {len(ids)} failed/errored tests, grouped by file; raw log only for source context] ...")
    out, used, left = [head], len(head) + 1, 0
    for ln in lines:
        if used + len(ln) + 1 > budget:
            left += 1
            continue
        out.append(ln)
        used += len(ln) + 1
    if left:
        # Identity that cannot be named is not something a digest may paper over: the caller passes the log through
        # whole instead, which is what the parent rule requires when the id list cannot fit its 8,000-character cap.
        return None
    return "\n".join(out)


def _drop_half_pairs(candidate: str, text: str) -> str:
    """Remove a decisive line whose neighbouring decisive line was cut, so a pair is never shown half.

    The shape caps each section's detail and the decisive block fills what is missing, so one half of an
    "Expected:"/"Received:" pair can survive in the body while the other is dropped. Showing half a pair is worse than
    showing neither: the reader draws a wrong conclusion from a comparison they cannot see. Dropping the survivor keeps
    the digest honest, and the retrieve pointer still reaches both lines.
    """
    idx = _decisive_indexed(text)
    present = {ln.strip() for ln in candidate.splitlines()}
    drop = set()
    for k, (i, ln) in enumerate(idx):
        if ln.strip() not in present:
            continue
        neighbours = []
        if k and idx[k - 1][0] == i - 1:
            neighbours.append(idx[k - 1][1])
        if k + 1 < len(idx) and idx[k + 1][0] == i + 1:
            neighbours.append(idx[k + 1][1])
        if neighbours and not any(n.strip() in present for n in neighbours):
            drop.add(ln.strip())
    if not drop:
        return candidate
    return "\n".join(ln for ln in candidate.splitlines() if ln.strip() not in drop)


def _decisive_plan(candidate: str, text: str, room: "Optional[int]" = None,
                   where: str = "the full output is behind the retrieve pointer") -> "Optional[str]":
    """The block that puts the decisive lines the candidate lost back, verbatim, or None when nothing was lost.

    Neighbouring decisive lines stay together, so the block never shows half of an "Expected:"/"Received:" pair, and
    the lines come back in log order. With `room` given, the block fits inside that many characters: whole groups are
    kept in log order while they fit and the ones that do not are counted in a closing line that says the full output is
    behind the retrieve pointer. Decisive lines are detail an agent acts on, not identity - identity (each failure's
    test id and first error line) is kept by the shape itself - so they share the one budget instead of riding outside
    it. Measured on this project's own full suite output, riding outside the budget turned a 37.4% digest into 86.8%
    of the log, which the worth-it gate then refused, and nobody got a digest at all.
    """
    present = {ln.strip() for ln in candidate.splitlines()}
    missing = [(i, ln) for i, ln in _decisive_indexed(text) if ln.strip() not in present]
    if not missing:
        return None
    groups: "List[List[tuple[int, str]]]" = []
    for item in missing:
        if groups and item[0] == groups[-1][-1][0] + 1:
            groups[-1].append(item)
        else:
            groups.append([item])
    kept: List[str] = []
    for group in groups:
        kept.extend(ln for _, ln in group)
    head = (f"... [hookbrake: decisive lines kept verbatim below (test id, assertion, expected vs actual); "
            f"the digest would have dropped {len(kept)} of them] ...")
    if room is None:
        return "\n".join([head] + kept)
    chosen: List[str] = []
    used = len(head) + 1
    dropped_groups = dropped_lines = 0
    for group in groups:
        lines_g = [ln for _, ln in group]
        cost = sum(len(ln) + 1 for ln in lines_g)
        if used + cost > room:
            dropped_groups += 1
            dropped_lines += len(lines_g)
            continue
        chosen.extend(lines_g)
        used += cost
    if not chosen:
        return None
    # Where the rest is depends on whether the raw log was saved at all; the caller passes what its own footer says,
    # because a note that promises a pointer when nothing was saved is the same false claim in a smaller place.
    note = (f"... [hookbrake: {dropped_lines} more decisive lines in {dropped_groups} groups did not fit this digest; "
            f"{where}] ...")
    if not dropped_lines:
        # Nothing was cut, so there is no count to report: the block is complete and says so in the usual words.
        return "\n".join([head] + chosen)
    head = (f"... [hookbrake: decisive lines kept verbatim below (test id, assertion, expected vs actual); "
            f"{len(chosen)} of {len(chosen) + dropped_lines} kept within the digest budget] ...")
    return "\n".join([head] + chosen + [note])


def _clip_line(line: str) -> str:
    """
    Bound a single line. A long line keeps its first 60 chars plus short windows around up to 3 failure markers
    (first, middle, last), with a count of what was clipped. With no marker it keeps the start.

    Never grows the line: when the clipped form with its notes would be at least as long as the line itself
    (lines just over the trigger, whose two notes cost more than the windows save), the line is returned
    unchanged instead.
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
        clipped = (line[:160] + f" ... [hookbrake clipped {mid - 40 - 160:,} chars] ... " + line[mid - 40:mid + 40]
                   + f" ... [hookbrake clipped {len(line) - 120 - (mid + 40):,} chars] ... " + line[-120:])
        return clipped if len(clipped) < len(line) else line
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
    return out if len(out) < len(line) else line


_PYTEST_SECTION_HEADER = re.compile(r"^_+ (.+?) _+$")
_PYTEST_BLOCK_START = re.compile(r"^=+ (?:FAILURES|ERRORS) =+$")
_PYTEST_BLOCK_END = re.compile(r"^=+ short test summary info =+$")
_PYTEST_FINAL_LINE = re.compile(r"^=+ .* in [\d.]+s.*=+$")
_PYTEST_E_LINE = re.compile(r"^E\s{2,}\S")


def _failure_signature(e_line: str) -> str:
    """
    Identity of a first error line: the full line after the "E" prefix and its padding, compared byte for byte
    (only leading and trailing whitespace is stripped). Nothing inside the message is normalised: numbers, quoted
    values, paths, addresses and inner whitespace all count. Computed on the full line, before display clipping.
    The cost is more groups when a message embeds a varying id, path or address.
    """
    return e_line.strip()[1:].strip() if e_line.strip().startswith("E") else e_line.strip()


def _display_line(e_line: str, sig: str) -> str:
    """Display form of a group's line: clipped at 150 chars with the full length and a short stable id of the full identity."""
    s = e_line.strip()
    if len(s) <= 150:
        return s
    import hashlib
    h = hashlib.sha1(sig.encode("utf-8", "replace")).hexdigest()[:6]
    return f"{s[:150]} ... [line clipped for display, {len(s)} chars, id {h}]"


def _failure_groups(lines: List[str]) -> List[Tuple[int, str, str, str]]:
    """
    Group pytest-style failure sections ("____ test_name ____" followed by E lines) by the first error line of each.
    Returns (count, first_example_name, last_example_name, representative_E_line), largest group first. Empty when the
    output has no such sections, so other formats are unchanged.
    """
    groups: dict = {}
    order: List[str] = []
    name = None
    seen_e = False
    in_block = False
    nested = 0
    last = max((i for i, x in enumerate(lines) if x.strip()), default=-1)
    # Tests that run pytest themselves print whole nested reports inside captured output, so only the last
    # "short test summary info" line (or a final summary as the very last line) closes the outer block.
    last_short = max((i for i, x in enumerate(lines) if _PYTEST_BLOCK_END.match(x)), default=-1)
    for idx, ln in enumerate(lines):
        if in_block and idx == last and _PYTEST_FINAL_LINE.match(ln):
            break
        if _PYTEST_BLOCK_START.match(ln):
            if in_block:
                nested += 1  # a test printed a whole pytest report: ignore it up to its own summary
            in_block, name = True, None
            continue
        if in_block and idx == last_short:
            in_block, name = False, None
            continue
        if in_block and nested and _PYTEST_BLOCK_END.match(ln):
            nested -= 1
            continue
        if not in_block or nested:
            continue
        m = _PYTEST_SECTION_HEADER.match(ln)
        if m:
            name, seen_e = m.group(1), False
            continue
        if name is not None and not seen_e and _PYTEST_E_LINE.match(ln):
            seen_e = True
            sig = _failure_signature(ln)
            g = groups.get(sig)
            if g is None:
                groups[sig] = g = [0, name, name, _display_line(ln, sig)]
                order.append(sig)
            g[0] += 1
            g[2] = name
    out = [(g[0], g[1], g[2], g[3]) for g in (groups[k] for k in order)]
    out.sort(key=lambda x: -x[0])
    return out


def _cap_middle(txt: str, cap: int) -> str:
    """Keep a digest near cap chars. The part before the first E line (the section header, the ">" line and the whole
    statement it starts) is never cut, because that is where a multi-line expected value lives. Only the E block is cut,
    from the middle, so its first and last lines stay. The cut says how many lines went."""
    if len(txt) <= cap:
        return txt
    ls = txt.split("\n")
    first_e = next((i for i, ln in enumerate(ls) if ln.startswith("E ") or ln == "E"), len(ls))
    pre, body = ls[:first_e], ls[first_e:]
    budget = max(cap - sum(len(x) + 1 for x in pre), 400) - 90
    if sum(len(x) + 1 for x in body) <= budget + 90:
        return txt
    head_b, tail_b = int(budget * 0.5), budget - int(budget * 0.5)
    h, t, used = 0, len(body), 0
    while h < t and used + len(body[h]) + 1 <= head_b:
        used += len(body[h]) + 1
        h += 1
    used = 0
    while t > h and used + len(body[t - 1]) + 1 <= tail_b:
        used += len(body[t - 1]) + 1
        t -= 1
    cut = f"... [hookbrake: {t - h} lines cut from the middle of this failure's E block; the rest is in the raw log] ..."
    return "\n".join(pre + body[:h] + [cut] + body[t:])


#: How far down the file a pytest failure section may start (and how many lines may follow it) before the shape stops
#: believing the log is a pytest run. Structural evidence validates the shape; this only rejects a log that quotes one.
_PYTEST_HEADER_MAX_LINES = 500

#: Retained for callers that still ask whether a log has "few" sections. The shape itself no longer refuses on the
#: count: it keeps every failure's identity and spends what budget is left on detail.
_DIGEST_MAX_SECTIONS = 8
_FULL_KEEP_MAX_SECTIONS = 3  # candidate value, chosen from pilot logs, not validated

#: How large the whole of a few failures may be before the digest stops keeping them whole and starts cutting detail.
#: A summary that cuts the only failure it exists to show is worse than no summary - the reader cannot act on it and has
#: to fetch the rest anyway - so a handful of failures is kept whole even when that is more than the shape budget, and the
#: worth-it gate decides whether the result is worth emitting (it passes the log through when it is not). The limit is
#: measured: the single-failure fixture is 4,331 characters and reads in one pass, while a single failure carrying 2,000
#: lines of captured output is over 60,000 and must be digested. 20,000 sits between them with room either side.
_FULL_KEEP_MAX_CHARS = 20_000

#: How large the whole of a few failures may be before the digest stops keeping them whole and starts cutting detail.
#: A summary that cuts the only failure it exists to show is worse than no summary - the reader cannot act on it and has
#: to fetch the rest anyway - so a handful of failures is kept whole even when that is more than the shape budget, and the
#: worth-it gate decides whether the result is worth emitting (it passes the log through when it is not). The limit is
#: measured: the single-failure fixture is 4,331 characters and reads in one pass, while a single failure carrying 2,000
#: lines of captured output is over 60,000 and must be digested. 20,000 sits between them with room either side.
_DIGEST_SECTION_CHARS = 1200
_DIGEST_TOTAL_CHARS = 5000
_DIGEST_STATEMENT_LINES = 40
_DIGEST_E_HEAD = 15
_DIGEST_E_TAIL = 25
_DIGEST_INNER_E = 15
_PYTEST_SOURCE_MARK = re.compile(r"^>\s")
_PYTEST_LOCATION = re.compile(r"^\S+:\d+: \w+")


def _pytest_outer_sections(lines: List[str]):
    """
    Locate the outer FAILURES/ERRORS block of a pytest log: returns (block_start, block_end, [(header_index, end_index)])
    or None. Whole pytest reports printed by a test inside its captured output are part of the enclosing section.
    """
    last_short = max((i for i, x in enumerate(lines) if _PYTEST_BLOCK_END.match(x)), default=-1)
    last = max((i for i, x in enumerate(lines) if x.strip()), default=-1)
    start = None
    nested = 0
    heads: List[int] = []
    end = None
    for idx, ln in enumerate(lines):
        if start is not None and (idx == last_short or (idx == last and _PYTEST_FINAL_LINE.match(ln))):
            end = idx
            break
        if _PYTEST_BLOCK_START.match(ln):
            if start is None:
                start = idx
            else:
                nested += 1
            continue
        if start is None:
            continue
        if nested and _PYTEST_BLOCK_END.match(ln):
            nested -= 1
            continue
        if not nested and _PYTEST_SECTION_HEADER.match(ln):
            heads.append(idx)
    if start is None or not heads:
        return None
    if end is None:
        end = len(lines)
    return start, end, [(h, heads[k + 1] if k + 1 < len(heads) else end) for k, h in enumerate(heads)]


def _digest_section(body: List[str]) -> List[str]:
    """
    Keep what identifies a failure: each failing source line (marked ">") with the whole statement it starts, so a
    multi-line expected value or call is not cut, every E line (up to a cap), and the location line. Other lines (source
    context before the marker, captured output, nested reports) are dropped and counted.
    """
    keep: set = set()
    n = len(body)
    inner: set = set()  # lines of whole pytest reports printed by a test inside its captured output
    depth = 0
    for i, ln in enumerate(body):
        if _PYTEST_BLOCK_START.match(ln):
            depth += 1
        if depth:
            inner.add(i)
        if depth and _PYTEST_BLOCK_END.match(ln):
            depth -= 1
    e_idx = [i for i, ln in enumerate(body) if i not in inner and (_PYTEST_E_LINE.match(ln) or ln.rstrip() == "E")]
    e_keep = set(e_idx[:_DIGEST_E_HEAD]) | set(e_idx[-_DIGEST_E_TAIL:])
    e_taken = len(e_keep)
    # A test that runs pytest itself prints a whole report in its captured output. Its failing ">" line and E lines are
    # the actual result the outer assertion compared against, so keep them too (first and last _DIGEST_INNER_E of them).
    inner_e = [i for i in sorted(inner) if _PYTEST_E_LINE.match(body[i]) or body[i].rstrip() == "E"]
    inner_keep = set(inner_e[:_DIGEST_INNER_E]) | set(inner_e[-_DIGEST_INNER_E:])
    inner_keep |= {i for i in inner if _PYTEST_SOURCE_MARK.match(body[i])}
    for i, ln in enumerate(body):
        if i in inner:
            if i in inner_keep:
                keep.add(i)
            continue
        if _PYTEST_SOURCE_MARK.match(ln):
            keep.add(i)
            depth = sum(ln.count(c) for c in "([{") - sum(ln.count(c) for c in ")]}")
            j = i + 1
            while depth > 0 and j < n and j - i <= _DIGEST_STATEMENT_LINES:
                keep.add(j)
                depth += sum(body[j].count(c) for c in "([{") - sum(body[j].count(c) for c in ")]}")
                j += 1
        elif i in e_keep:
            keep.add(i)
        elif _PYTEST_LOCATION.match(ln):
            keep.add(i)
    out: List[str] = []
    prev = -1
    for i in sorted(keep):
        if i > prev + 1:
            out.append(f"... [hookbrake omitted {i - prev - 1} lines of source context or captured output] ...")
        out.append(_clip_line(body[i]))
        prev = i
    if prev < n - 1:
        out.append(f"... [hookbrake omitted {n - 1 - prev} lines of source context or captured output] ...")
    return out


def _pytest_failure_digest(text: str, budget: int = _DIGEST_TOTAL_CHARS) -> Optional[str]:
    """
    For a pytest log with a few failing tests (at most _DIGEST_MAX_SECTIONS), keep each failure's identifying lines in
    full (see _digest_section) instead of trimming line by line to the global budget. The result may be larger than
    the threshold: up to _DIGEST_SECTION_CHARS per failure and _DIGEST_TOTAL_CHARS overall. Returns None (use the
    normal trim) when the log has no such sections, more failures than the cap, or the digest would not be smaller.
    """
    lines = text.splitlines()
    loc = _pytest_outer_sections(lines)
    if loc is None:
        return None
    start, end, secs = loc
    # The header-position guard exists to stop a log that merely quotes pytest output from being read as a pytest run.
    # What validates the shape is the structure - sections, E lines, counts - not how far down the header sits, and a
    # header 75 lines in with 34 real sections is not a quoted report: measured on this project's own full suite output,
    # the old 60-line limit declined it and a 73,815-char log reached the model whole. The section count is no longer a
    # fixed cap either; the budget decides how much detail each section gets, with identity kept in every case.
    if start > _PYTEST_HEADER_MAX_LINES or len(lines) - end > _PYTEST_HEADER_MAX_LINES:
        return None
    head = [_clip_line(ln) for ln in lines[:start + 1]]
    tail = [_clip_line(ln) for ln in lines[end:]]
    if len(secs) <= _FULL_KEEP_MAX_SECTIONS and all(
        sum(1 for ln in lines[h:e] if _PYTEST_E_LINE.match(ln)) <= _DIGEST_E_HEAD + _DIGEST_E_TAIL for h, e in secs
    ):
        # With one to three failures, keep each failing section whole (lines clipped at the usual length) when all of
        # them fit the budget. A cut-off line inside the one failure that is left is the line an agent is most likely to
        # fetch back from the raw log, and that costs another turn. Sections whose E block is longer than the digest keeps
        # (head plus tail) still go through the digest, so that cap is unchanged.
        whole = "\n".join(head + [_clip_line(ln) for h, e in secs for ln in lines[h:e]] + tail)
        # With a handful of failures the digest keeps them whole even when that is more than the shape budget: a summary
        # that cuts the only failure it exists to show is worse than no summary, because the reader cannot act on it and
        # has to go back for the rest anyway. The worth-it gate is still the outer bound, so a log whose whole failures
        # exceed half of it passes through untouched instead. Measured on the single-failure fixture: whole is 4,331 of
        # 4,331 characters, the gate refuses, and the log passes through - where the budgeted path cut it to 647.
        if len(whole) <= len(text) and len(whole) <= _FULL_KEEP_MAX_CHARS:
            return whole
    fixed = sum(len(x) + 1 for x in head + tail)
    # Identity before detail: every failure keeps its section header (the test id) and its first error line, whatever the
    # budget; the rest of the section is detail and gives way as the section count grows. When identity alone does not
    # fit, the shape declines and the fallback runs - it never drops a failure to make the arithmetic work.
    ident: List[List[str]] = []
    for h, e in secs:
        first_e = next((ln for ln in lines[h + 1:e] if _PYTEST_E_LINE.match(ln)), "")
        ids = [_clip_line(lines[h])] + ([_clip_line(first_e)] if first_e else [])
        ident.append(ids)
    identity_cost = sum(sum(len(x) + 1 for x in ids) for ids in ident)
    if fixed + identity_cost > budget:
        return None
    share = (budget - fixed - identity_cost) // max(1, len(secs))
    reduced = False
    cap = max(200, share)
    # The shape's contract is to fit the budget it is given, so it shrinks the per-section cap until it does instead of
    # declining. Measured on this project's own full suite output (73,815 chars, 34 failure sections): the per-section
    # arithmetic landed a few hundred characters over a 29,526-char budget and the shape returned None, so a log that
    # could be summarised to 28,003 chars reached the model whole.
    for _ in range(12):
        out = list(head)
        for (h, e), ids in zip(secs, ident):
            seen = {x.strip() for x in ids}
            detail = _digest_section([ln for ln in lines[h + 1:e] if ln.strip() not in seen])
            det = _cap_middle("\n".join(detail), cap) if detail and cap > 0 else ""
            if det and det != "\n".join(detail):
                reduced = True
            out.append("\n".join(ids + ([det] if det else [])))
        out.extend(tail)
        res = "\n".join(out)
        if len(res) <= budget:
            break
        if cap <= 200:
            break
        cap = max(200, int(cap * 0.85))
    if reduced:
        # Says plainly that detail was reduced, and that identity was not.
        out = out[:len(head)] + ["... [hookbrake: every failure keeps its test id and first error line; detail "
                                 "reduced where the budget was tight] ..."] + out[len(head):]
        res = "\n".join(out)
    return res if len(res) < len(text) and len(res) <= budget else None


_REP_MAX = 4
_REP_SECTION_CHARS = 1200
_REP_TOTAL_CHARS = 5000


def _representative_digests(text: str, budget: int = _REP_TOTAL_CHARS, already: str = "") -> Optional[str]:
    """
    For a pytest log with more failures than the digest cap: the full identifying detail (see _digest_section) of the
    failures with the rarest symptom, appended after the budgeted body. A failure is keyed by its exact first E line
    AND its whole E block, so two tests with the same first E line but different E blocks both stay candidates (round 1
    one per first E line, then differing E blocks, then differing failing statements). At most _REP_MAX. The whole block (head line, labels, details,
    omitted-failure line) is at most `budget` chars: failures are dropped from the end of the pick order until it fits,
    and None is returned when not even the first one fits (a block would have no room). The block ends with a line
    that says how many failures got no detail and names some of them.

    `already` is the body the block is appended to. A line the body already carries is not repeated: the detail block
    exists to show what the body left out, and re-emitting a kept line showed one line twice while the block's own
    label said it was shown once (measured on a nested pytest report in captured output: `E   InnerOnly` at body line
    30 and again in the detail block, count 2 for a line that occurs once).
    """
    lines = text.splitlines()
    loc = _pytest_outer_sections(lines)
    if loc is None:
        return None
    start, end, secs = loc
    groups: dict = {}
    order: List[tuple] = []
    for h, e in secs:
        sig = None
        eblock = []
        stmt = ""
        for ln in lines[h + 1:e]:
            if not stmt and ln.startswith(">"):
                stmt = ln.strip()
            if _PYTEST_E_LINE.match(ln):
                if sig is None:
                    sig = _failure_signature(ln)
                eblock.append(ln)
        key = (sig if sig is not None else "\0" + str(h), hashlib.sha1("\n".join(eblock).encode("utf-8", "replace")).hexdigest()[:10],
               hashlib.sha1(stmt.encode("utf-8", "replace")).hexdigest()[:10])
        if key not in groups:
            groups[key] = [0, h, e]
            order.append(key)
        groups[key][0] += 1
    # Round 1: one failure per distinct exact first E line (rarest first). Round 2: failures that share a first E line
    # with an earlier pick but whose whole E block differs (rarest first). The E block is compared exactly, nothing is
    # normalised, so values that differ per test (paths, numbers) make blocks differ and only cost more candidates.
    by_first: dict = {}
    by_block: dict = {}
    for k in order:
        by_first.setdefault(k[0], []).append(k)
        by_block.setdefault(k[:2], []).append(k)
    cnt = lambda k: groups[k][0]
    # Round 1: one per distinct first E line, rarest line first. Round 2: one per distinct whole E block not yet picked.
    # Round 3: one per distinct failing statement (same E block, different ">" line). Within a round: rarest first, then
    # log order. Ties keep log order. All picks are cut from the END of this order until the block fits.
    r1 = sorted((min(ks, key=lambda k: (cnt(k), order.index(k))) for ks in by_first.values()),
                key=lambda k: (sum(cnt(x) for x in by_first[k[0]]), order.index(k)))
    r2 = sorted((min(ks, key=lambda k: (cnt(k), order.index(k))) for ks in by_block.values() if not any(x in r1 for x in ks)),
                key=lambda k: (sum(cnt(x) for x in by_block[k[:2]]), order.index(k)))
    r3 = sorted((k for k in order if k not in r1 and k not in r2), key=lambda k: (cnt(k), order.index(k)))
    picks = (r1 + r2 + r3)[:_REP_MAX]

    def name_of(h: int) -> str:
        return lines[h].strip("_ ").strip()[:60]

    def build(sel: List[tuple]) -> Optional[str]:
        sel = sorted(sel, key=lambda k: groups[k][1])
        shown_heads = {groups[k][1] for k in sel}
        present = {ln.strip() for ln in already.splitlines()} if already else set()
        sects = []
        for k in sel:
            cnt, h, e = groups[k]
            sect = [lines[h]] + _digest_section(lines[h + 1:e])
            if present:
                sect = [ln for ln in sect if ln.strip() not in present]
            # A section whose only remaining lines are omission markers has nothing left to show: emitting the
            # markers alone would announce a detail block that carries no detail.
            if any(ln.strip() and not ln.startswith("... [hookbrake omitted") for ln in sect):
                sects.append((k, sect))
        if not sects:
            return None
        # "not all failures are shown" is false when every failure got a block, so the clause is only added when it is
        # true. Measured on a 2-failure log: the header said "full detail of 2 of 2 failures ... not all failures are
        # shown" over a block that showed both.
        head = (f"... [hookbrake: full detail of {len(sects)} of {len(secs)} failures, rarest symptom first picked, "
                f"one per distinct first error line first, then different error blocks"
                + ("" if len(sects) == len(secs) else "; not all failures are shown") + "] ...")
        fixed = len(head) + sum(len(f"[{groups[k][0]}x with this error block; first one shown]") + 2
                                for k, _ in sects) + 200
        cap = (budget - fixed) // len(sects)
        if cap < 300:
            return None
        blocks = []
        for k, sect in sects:
            cnt = groups[k][0]
            blocks.append(f"[{cnt}x with this error block; first one shown]\n" + _cap_middle("\n".join(sect), cap))
        res = "\n".join([head] + blocks)
        # v3b call-reduction: the digest must inline everything a fix loop needs, because every archive
        # retrieval is an extra agent turn whose prefix re-billing dwarfs the compaction saving (measured on
        # LV3-typ: 3-7 retrieval calls per run, ~35-38k cached tokens per turn). So the COMPLETE failed-test
        # id list goes inline here, outside the representative budget: ids come from the short test summary
        # when present (full path::id), else from the section header names.
        ids: List[str] = []
        for ln in lines[end:]:
            if _FAILURE_ID_LINE.match(ln):
                ids.append(re.sub(r"^(?:FAILED|FAIL|ERROR|--- FAIL:|not ok)\s+", "", ln.strip()).split(" - ", 1)[0][:160])
        if not ids:
            ids = [name_of(h) for h, _ in secs]
        left = [name_of(h) for h, _ in secs if h not in shown_heads]
        if left:
            res = res + (f"\n... [hookbrake: full detail for {len(sel)} of {len(secs)} failures; "
                         f"all {len(ids)} failed ids listed below; shown blocks need no lookup] ...")
        if len(res) > budget:
            return None
        # Group by file so the shared path is written once (measured: one id per line cost ~25k chars on a
        # 288-failure log, more than the whole v2 digest; grouping keeps the complete list at about half that).
        by_file: dict = {}
        order_f: List[str] = []
        for i_ in ids:
            f_, sep, nm_ = i_.partition("::")
            key_ = f_ if sep else ""
            if key_ not in by_file:
                by_file[key_] = []
                order_f.append(key_)
            by_file[key_].append(nm_ if sep else f_)
        glines = [(f"{k_}: " if k_ else "") + ", ".join(by_file[k_]) for k_ in order_f]
        full_txt = "\n".join(glines)
        if len(full_txt) <= _ID_LIST_BUDGET:
            res = res + (f"\n... [hookbrake: all {len(ids)} failed/errored tests, grouped by file; "
                         f"raw log only for source context] ...\n") + full_txt
            return res
        # Too long to inline in full (measured: 18-25k chars for 288 failures, 2-3x the v2 digest). The failures a
        # fix loop must tell apart are the ones that do NOT share the dominant error. So when one first error line
        # covers more than half of all failures (and at least 30), those are counted with that line and the
        # remaining failures keep every test name; otherwise files with few failures keep names and big files count.
        first_e: dict = {}
        for h_, e_ in secs:
            for ln_ in lines[h_ + 1:e_]:
                if _PYTEST_E_LINE.match(ln_):
                    first_e[h_] = ln_.strip()[:140]
                    break
        from collections import Counter as _C
        cnt_e = _C(first_e.values())
        dom, dom_n = (cnt_e.most_common(1)[0] if cnt_e else (None, 0))
        if dom is not None and dom_n >= 30 and dom_n * 2 > len(secs):
            dom_names = {name_of(h_) for h_, _ in secs if first_e.get(h_) == dom}
            rest = [i_ for i_ in ids if i_.partition("::")[2].replace("::", ".")[:60] not in dom_names]
            by_f2: dict = {}
            of2: List[str] = []
            for i_ in rest:
                f_, sep, nm_ = i_.partition("::")
                k_ = f_ if sep else ""
                if k_ not in by_f2:
                    by_f2[k_] = []
                    of2.append(k_)
                by_f2[k_].append(nm_ if sep else f_)
            rl = [(f"{k_}: " if k_ else "") + ", ".join(by_f2[k_]) for k_ in of2]
            res = res + (f"\n... [hookbrake: {len(ids)} failed/errored tests, grouped by file; {dom_n} of them share "
                         f"the first error line `{dom}` and are counted, not listed; the other {len(rest)} are listed "
                         f"in full] ...\n") + "\n".join(rl)
            return res
        clines = []
        for k_ in order_f:
            if len(by_file[k_]) <= _ID_LIST_FILE_MAX or not k_:
                clines.append((f"{k_}: " if k_ else "") + ", ".join(by_file[k_]))
            else:
                clines.append(f"{k_}: {len(by_file[k_])} failed (names not listed; same file, see raw log)")
        res = res + (f"\n... [hookbrake: {len(ids)} failed/errored tests, grouped by file; files with more than "
                     f"{_ID_LIST_FILE_MAX} failures are counted, all other test names are listed in full] ...\n") + "\n".join(clines)
        return res

    for k in range(len(picks), 0, -1):
        out = build(picks[:k])
        if out is not None:
            return out
    return None


_FAILED_PATH_LINE = re.compile(r"^\s*(?:FAILED|ERROR)\s+((?:<REDACTED:[^>\s]*>|[^\s:<])+?\.[A-Za-z0-9]+)(?:::|\s|$)")


def _failing_files(lines: List[str], max_files: int = 8, max_chars: int = 600) -> Optional[str]:
    """
    Bounded inventory of which files the FAILED/ERROR lines name, with a count of lines per file, largest first.
    Counts distinct FAILED/ERROR test ids (the same id with or without a " - reason" counts once). Only pytest-style
    "FAILED path::test" lines are read; other formats (jest "FAIL path", pytest -v "path::t FAILED", paths with
    spaces, Windows paths) give no block rather than a wrong one. A long path is shown by its tail. At most max_files files and
    max_chars characters are listed; the rest are counted, not named. None when no such lines name a file.
    """
    counts: dict = {}
    seen = set()
    for ln in lines:
        m = _FAILED_PATH_LINE.match(ln)
        if not m:
            continue
        key = ln.strip().split(" - ", 1)[0]  # same test id with or without a reason counts once
        if key in seen:
            continue
        seen.add(key)
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    if len(counts) < 2:
        return None  # one file adds nothing the FAILED lines and the summary do not already say
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    total = sum(counts.values())
    shown: List[str] = []
    used = 0
    for path, c in ranked[:max_files]:
        item = f"{path if len(path) <= 80 else '...' + path[-77:]} {c}x"
        if used + len(item) + 2 > max_chars:
            break
        shown.append(item)
        used += len(item) + 2
    hidden = len(ranked) - len(shown)
    tail = f"; {hidden} more file(s) not named" if hidden else ""
    return (f"... [hookbrake: failing files, from pytest-style FAILED/ERROR lines ({total} distinct lines in {len(ranked)} file(s)): "
            + ", ".join(shown) + tail + "] ...")


def _failure_list_trim(lines: List[str], clipped: List[str], fail_idx: List[int], budget: int,
                       inventory: bool = True) -> Optional[str]:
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
    # Group failures by first error line: one line per distinct first error line, with how many tests share it. Not a root cause. This keeps the meaning
    # of the failures when the ids alone would use the whole budget. At most 45% of the budget goes to it.
    files_line = _failing_files(lines) if inventory else None
    group_lines: List[str] = []
    groups = _failure_groups(lines)
    if len(groups) >= 1:
        gbudget = int((budget - used) * 0.45)
        gused = 0
        listed_groups = 0
        for count, first, last, eline in groups:
            ex = first[:48] if first == last else f"{first[:48]}, ... {last[:48]}"
            txt = f"[{count}x] {eline}  (e.g. {ex})"
            if gused + len(txt) + 1 > gbudget:
                break
            group_lines.append(txt)
            gused += len(txt) + 1
            listed_groups += 1
        if group_lines:
            covered = sum(g[0] for g in groups[:listed_groups])
            total = sum(g[0] for g in groups)
            head_note = (f"... [hookbrake: failures grouped by first error line (E line text, padding stripped, otherwise exact; shown line is from the group's first test): {listed_groups} of "
                         f"{len(groups)} distinct first error lines shown, covering {covered} of {total} failure sections] ...")
            group_lines.insert(0, head_note)
            gused += len(head_note) + 1
            used += gused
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
    id_set = set(ids)
    others = [i for i in cand if i not in id_set]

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
    # The failing-files inventory is only worth its space when some ids end up unlisted, so try without it first.
    def _select(used0: int):
        full = sum(len(_text(i, False)) + 1 for i in ids)
        short_ = full > budget - used0
        keep_: List[int] = []
        u = used0
        for i in _alt(ids) + _alt(others):
            c = len(_text(i, short_)) + 1
            if u + c > budget:
                continue
            u += c
            keep_.append(i)
        keep_.sort()
        return short_, keep_

    short, keep = _select(used)
    # The inventory is charged to the output bound, not to the id/group budget: it must not push out ids or groups.
    if not (files_line and sum(1 for k in keep if k in id_set) < len(ids)):
        files_line = None
    # Say how many of the failure lines this block prints, and nothing about where the others went. The block used to
    # say "the rest are only in the raw log", which was false whenever the decisive-lines block (added by the caller,
    # after this runs) put them back: measured on a real 153,740-char Codex log, 29 were listed here and the other 11
    # appeared verbatim a few lines below, under a note saying they were only in the raw log. A count is true whatever
    # the caller does next, and a reader who wants the rest has the raw-log pointer in the footer.
    failures = set(fail_idx)
    emitted = {i for i in keep if i in failures} | {i for i in fixed if i in failures}
    shown = len(emitted)
    total = len(fail_idx)
    out = [clipped[i] for i in head]
    out.append(f"... [hookbrake: {total} lines that look like failures; "
               f"{f'this block prints {shown} of {total}' if shown < total else f'all {total} are printed below'}"
               f"{'; test ids shortened' if short else ''}] ...")
    if files_line:
        out.append(files_line)
    out.extend(group_lines)
    out.extend(_text(i, short) for i in keep)
    out.append("... [hookbrake: last lines] ...")
    out.extend(clipped[i] for i in tail)
    return "\n".join(out)


def _failure_preserving_trim(text: str, budget_chars: int, inventory: bool = True) -> str:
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
    warn_set = set(warn_idx)
    weak_idx = [i for i, ln in enumerate(lines) if i not in fail_set and i not in warn_set and _line_is_weak(ln)]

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
    # Weaker phrases (no such file, unauthorized, ...) come last so they can never push out a failure or a warning.
    for i in _alternate(weak_idx):
        _take(i)
    for i in range(n - 1, -1, -1):
        if i in selected:
            continue
        if not _take(i) and used >= budget * 0.9:
            break

    if fail_idx and shown_failures < len(fail_idx):
        compact = _failure_list_trim(lines, clipped, fail_idx, budget, inventory)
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


#: The failure block says either "this block prints 29 of 40" or "all 40 are printed below". Only the first form means
#: something is missing from the digest, and the raw-log hint is emitted for exactly that case, so the pattern matches
#: the first form and not the second. It used to match the words "the rest are only in the raw log", which was false
#: whenever the decisive-lines block put those lines back a few lines later.
#: The failure block says either "this block prints 29 of 40" or "all 40 are printed below". Only the first form means
#: the block printed a selection, and the raw-log hint is emitted for exactly that case, so the pattern matches the first
#: form and not the second. It used to match "the rest are only in the raw log", which was false whenever the
#: decisive-lines block put those lines back a few lines later.
#:
#: Answered (2026-12-31) by comparing the assembled digest against the raw log, never the block's count: the hint fires
#: only when a line the digest really left out looks like a failure. Section banners (`=== FAILURES ===`) are excluded,
#: because the digest drops them by design and counting one made the hint say "some failures are not shown here" over a
#: digest that showed all 300 of them.
#: A pytest section banner: `=== FAILURES ===`, `=== short test summary info ===`. Structure, not a failure. The
#: digest drops these by design, so counting one as an omitted failure made the raw-log hint say "some failures are not
#: shown here" over a digest that showed all 300 of them - measured on run(300): every FAILED line present (in the id
#: block or restored verbatim by the decisive block), one `=== FAILURES ===` banner absent, hint fired.
_SECTION_BANNER = re.compile(r"^\s*=+\s+\S.*?\s+=+\s*$")


def _line_is_section_banner(line: str) -> bool:
    return bool(_SECTION_BANNER.match(line))


def failures_omitted(text: str, candidate: str) -> bool:
    """Whether the digest leaves out a failure line the original carried.

    Answered by comparing the two texts, never by reading a note an earlier stage printed: the decisive-lines block is
    appended after the failure block writes its count, and it puts back lines the block called omitted. On the real
    153,740-char Codex log that meant the raw-log hint said "some failures are not shown here" over a digest that
    showed all 40 - 29 in the failure block and the other 11 verbatim in the decisive block below it. So this is asked
    of the assembled digest, which is the only text the reader sees.
    """
    present = {ln.strip() for ln in candidate.splitlines()}
    for line in text.splitlines():
        if (_line_is_failure(line) and not _line_is_section_banner(line)
                and line.strip() not in present):
            return True
    return False

_ID_BLOCK_START = "\n... [hookbrake: "
_ID_LIST_BUDGET = 8000
_ID_LIST_FILE_MAX = 12


def _strip_decisive_block(text: str) -> str:
    """Remove the v3f decisive-line block. Like the v3b id block it rides OUTSIDE the documented total cap: it is
    the assertion, the expected-vs-actual values and the test ids the fold would otherwise hide. Cap accounting
    therefore measures the bounded part only."""
    i = text.find(_DECISIVE_HEAD)
    if i == -1:
        return text
    j = text.find("\n[hookbrake: compacted", i)
    return text[:i] if j == -1 else text[:i] + text[j:]


def _strip_id_block(text: str) -> str:
    """Remove the v3b complete failed-test id block from an assembled output. The id block rides OUTSIDE the
    documented total cap (min(raw, 2 x threshold)): an id line costs tens of characters while the archive
    retrieval it prevents costs a whole agent turn (measured ~35-38k cached tokens on LV3-typ), so the list is
    always inlined in full. Cap accounting therefore measures everything except this block, and except the v3f
    decisive-line block (_strip_decisive_block), which rides outside the cap for the same reason."""
    text = _strip_decisive_block(text)
    k = text.find("failed/errored tests, grouped by file")
    if k == -1:
        return text
    i = text.rfind(_ID_BLOCK_START, 0, k + 1)
    if i == -1:
        return text
    j = text.find("\n[hookbrake: compacted", i)
    return text[:i] if j == -1 else text[:i] + text[j:]


def _pointer_display(artifact_path: Path, pointer_mode: str) -> str:
    """Model-visible recovery pointer (no leading separator). "path" prints the absolute path;
    "handle" prints the artifact-id retrieval command, disclosing no local layout."""
    if pointer_mode == "handle":
        return f"recover: hookbrake artifact {artifact_path.stem}"
    return f"raw log: {artifact_path}"


#: What the raw-log hint tells the reader to search for. It used to be `^(FAILED|ERROR|E  )`, which finds only the
#: failure lines that happen to start with one of those words: a log whose failures read "job failed with exit code 137"
#: was told to grep a pattern that returns nothing. This matches the words the digest itself treats as a failure, so the
#: command it prints finds the lines it is offered for.
_FAILURE_GREP = "failed|error|fatal|panic|exception|assert"


def _raw_log_hint_handle(artifact_id: str) -> str:
    """Handle-mode equivalent of _raw_log_hint: same guidance, no local path."""
    tail = ("Check the failures shown above first: this log is only needed for failures not shown or for "
            "source context. The size limit is the compact_threshold_chars setting.")
    how = ("to list the lines that mention a failure: "
           f"hookbrake artifact {artifact_id} --full | grep -inE '{_FAILURE_GREP}' "
           "(matching lines only, no surrounding context)")
    return f"[hookbrake: some failures are not shown here. {how}. {tail}]"


def _raw_log_hint(path: Path) -> str:
    """One-line note on how to find failure lines left out of the compacted text. The path is quoted for the shell."""
    tail = ("Check the failures shown above first: this log is only needed for failures not shown or for "
            "source context. The size limit is the compact_threshold_chars setting.")
    if os.name == "posix":
        how = (f"to list the lines that mention a failure: grep -inE '{_FAILURE_GREP}' {shlex.quote(str(path))} "
               "(matching lines only, no surrounding context)")
    else:
        how = f"the full log is at {path} (search it for lines starting with FAILED, ERROR or E)"
    return f"[hookbrake: some failures are not shown here. {how}. {tail}]"


def _artifact_failure(reason: str) -> None:
    """Say why a save failed safe, but only when HOOKBRAKE_ARTIFACT_DEBUG is set.

    The marker the caller prints does not change: it still says the output could not be saved. Without the reason,
    though, a failure on one platform and not another is a guess - the reuse path, the fallback path and a refused
    rename all end in the same sentence. The suite sets this variable, so a failing leg names the path it took; a user
    never sees it unless they ask.
    """
    if os.environ.get("HOOKBRAKE_ARTIFACT_DEBUG"):
        print(f"[hookbrake] artifact not saved: {reason}", file=sys.stderr)


def _dir_accepts_a_new_file(directory: Path) -> bool:
    """Whether a new file can be created in this directory right now. A probe, unlinked immediately."""
    try:
        if directory.is_symlink():
            return False
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / (".probe-" + os.urandom(6).hex())
        fd = os.open(str(probe), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_BINARY", 0), 0o600)
        os.close(fd)
        probe.unlink()
        return True
    except OSError:
        return False


def _write_artifact_with_fallback(text: str, artifacts_dir: Path) -> Optional[Path]:
    """Save to the configured directory, then to a per-user fallback, then give up and say where it would have gone.

    A sandbox can make the configured directory unwritable, and a pointer whose handle cannot be opened is worse than
    no pointer at all. The fallback is a per-user location outside any working tree, so the user can open it and the
    sandboxed model cannot read it; when no such location is writable either (a host whose sandbox allows writes only
    inside the tree), this returns None and the footer says so, naming the directory the output would have gone to.

    The fallback is for a location that cannot take a file, never for a save that was refused: a symlinked artifacts
    directory, a planted file at the content-derived name, a file owned by another user - those are decisions the
    writer made on purpose, and routing around them would turn a refusal into a redirect. So the fallback is only
    tried after a probe shows the configured directory cannot accept a new file.
    """
    saved = _write_artifact(text, artifacts_dir)
    if saved is not None:
        return saved
    if artifacts_dir.is_symlink():
        # A symlinked artifacts directory is refused outright. Falling back would route around a decision someone
        # made on purpose, and the pointer would name a store the operator did not configure.
        _artifact_failure(f"{artifacts_dir} is a symlink; refusing to fall back")
        return None
    if _dir_accepts_a_new_file(artifacts_dir):
        _artifact_failure(f"save into {artifacts_dir} was refused; not falling back past a refusal")
        return None
    try:
        from .config import artifact_fallback_dir

        fallback = artifact_fallback_dir()
    except Exception:  # noqa: BLE001 - a fallback we cannot compute is no fallback
        fallback = None
    if fallback is None or fallback == artifacts_dir:
        return None
    return _write_artifact(text, fallback)


def _write_artifact(text: str, artifacts_dir: Path) -> Optional[Path]:
    """
    Save already-redacted text under artifacts_dir as <sha256 prefix>.log, mode 0600, and return its path, or None
    when it cannot be saved safely (the caller then advertises "full output could not be saved"). Never raises for
    filesystem problems.

    Collision- and crash-safe: the content is written to a fresh temporary name in the same directory (O_EXCL,
    0600 from creation, never follows a link), closed, then hard-linked to the final name. A hard link fails
    rather than overwrite, so:
      - a reader never sees a partial file: the final name appears only after the temp file is fully written;
      - an existing file at the final name is never clobbered. If its content is identical (a concurrent or
        repeated write of the same output), it is kept and reused; if it differs (hash-prefix collision or a
        planted file), nothing is written and None is returned, so the marker honestly reports that the output
        could not be saved instead of pointing at foreign content;
      - a symlink planted at the final name is never written through.
    A symlinked artifacts_dir itself is refused. The content is always written fresh, not reused by name, so a
    partial temp file from an earlier crash is never advertised.
    """
    tmp = None
    try:
        if artifacts_dir.is_symlink():
            _artifact_failure(f"{artifacts_dir} is a symlink")
            return None
        existed = artifacts_dir.exists()
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        if os.name == "posix" and not existed:  # never chmod a pre-existing dir
            try:
                os.chmod(artifacts_dir, 0o700)
            except OSError:
                pass
        data = text.encode("utf-8", errors="replace")
        name = hashlib.sha256(data).hexdigest()[:12] + ".log"
        path = artifacts_dir / name
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        tmp = artifacts_dir / (".tmp-" + os.urandom(6).hex())
        fd = os.open(str(tmp), flags, 0o600)  # 0600 from creation, not chmod after
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        # Owner-only before the file has a public name: the hard link and the rename fallback both carry the
        # inode, so hardening the temporary covers the artifact under either route. On Windows this is a DACL;
        # a mode bit there would have been ignored and the log left readable by other accounts.
        restrict_to_owner(tmp)
        try:
            os.link(str(tmp), str(path))  # atomic, fails instead of overwriting
        except OSError as exc:
            if not isinstance(exc, FileExistsError):
                # A hard link needs a privilege or a filesystem Windows may not have, and when it failed the whole save
                # returned None: every compaction on such a host said "full output could not be saved" and the raw log
                # was lost. The fallback keeps both properties the hard link was there for: the final name is never
                # written through a partial file (the bytes are complete in the temp before the rename), and an
                # existing name is not overwritten - checked here, and refused by rename itself on Windows.
                if path.exists():
                    _artifact_failure(f"link refused ({exc!r}) and {path} already exists")
                    return None
                os.rename(str(tmp), str(path))
                tmp = None
                return path
            # Something already sits at the content-derived name. Inspect it through a
            # no-follow fd: only a regular file owned by this user with identical content is
            # reused (a concurrent or repeated write of the same output); its mode is tightened
            # to 0600 via fchmod on that fd if needed. Anything else - different content
            # (hash-prefix collision or plant), a symlink, another user's file - is left
            # untouched and the write fails safe with None.
            try:
                # O_BINARY: on Windows a text-mode fd translates CRLF to LF on read, so the identical-content
                # comparison failed for any log carrying the platform's own line endings and the second save of the
                # same output was refused - the raw log was lost on exactly the runs that repeat.
                efd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                              | getattr(os, "O_BINARY", 0))
            except OSError as exc:
                _artifact_failure(f"cannot open {path} for reuse: {exc!r}")
                return None
            try:
                est = os.fstat(efd)
                if not stat.S_ISREG(est.st_mode):
                    _artifact_failure(f"{path} is not a regular file")
                    return None
                if os.name == "posix" and est.st_uid != os.geteuid():
                    _artifact_failure(f"{path} belongs to another user")
                    return None
                existing = b""
                while True:
                    chunk = os.read(efd, 1 << 20)
                    if not chunk:
                        break
                    existing += chunk
                    if len(existing) > len(data):
                        _artifact_failure(f"{path} is longer than the content it is named for")
                        return None
                if existing != data:
                    _artifact_failure(f"{path} holds different content")
                    return None  # different content at the id: never clobber, advertise no file
                if os.name == "posix" and stat.S_IMODE(est.st_mode) != 0o600:
                    os.fchmod(efd, 0o600)  # same content, our file: tighten legacy loose mode
                return path
            finally:
                os.close(efd)
        finally:
            try:
                os.unlink(str(tmp))
            except OSError:
                pass
            tmp = None
        return path
    except OSError as exc:
        _artifact_failure(f"writing into {artifacts_dir} failed: {exc!r}")
        return None
    finally:
        if tmp is not None:
            try:
                os.unlink(str(tmp))
            except OSError:
                pass

def machine_readable(text: str) -> Optional[str]:
    """'json' for one JSON object/array, 'ndjson' for a payload whose every non-empty line is a JSON value, else None.

    A machine-readable payload is one a program is expected to parse, so the rules for it differ from a log's: an
    elision marker or a footer line turns it into something no parser accepts, and a dropped item changes its meaning.
    Detection is deliberately strict - the whole document must parse, and duplicate keys and NaN/Infinity are refused
    (as everywhere else), because "almost JSON" is not machine-readable.
    """
    stripped = text.strip(" \t\r\n")
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        parsed = json.loads(stripped, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_nonfinite)
    except (ValueError, RecursionError):
        parsed = None
    if isinstance(parsed, (dict, list)):
        return "json"
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    for ln in lines:
        try:
            json.loads(ln, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_nonfinite)
        except (ValueError, RecursionError):
            return None
    return "ndjson"


def _json_with_note(text: str, note: str) -> Optional[str]:
    """The same JSON document with the compaction note inside it, still valid JSON.

    An object carries the note under `_hookbrake`; an array cannot carry a key without changing its
    shape, so it is returned unchanged.
    """
    if not note:
        return text
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    data["_hookbrake"] = note
    indent = 2 if "\n" in text else None
    try:
        return json.dumps(data, indent=indent, ensure_ascii=False)
    except (TypeError, ValueError):
        return None


def _compact_machine_readable(text: str, kind: str, *, shapes: bool,
                              artifacts_dir: Optional[Path] = None) -> CompactionResult:
    """Only a transformation that keeps the payload parseable and value-identical is allowed here.

    For one JSON document that is whitespace removal, which is lexical-lossless and verified below. For NDJSON there is
    no such transformation - dropping or merging records changes the data - so it passes through. When the shapes
    feature is off nothing happens at all: a disabled feature must not fall back to a lossy path.
    """
    orig_len = len(text)

    def passthrough(reason: str) -> CompactionResult:
        return CompactionResult(text=text, was_compacted=False, original_chars=orig_len, final_chars=orig_len,
                                strategy=reason)

    if not shapes:
        return passthrough("machine_readable_shapes_off")
    if kind == "ndjson":
        return passthrough("machine_readable_ndjson_passthrough")
    out = compact_json(text)
    if out is None or len(out) >= orig_len:
        return passthrough("machine_readable_passthrough")
    from .invariants import verify as verify_invariants

    ok, _note = verify_invariants("lexical-lossless", text, out)
    if not ok:
        return passthrough("machine_readable_unverified_passthrough")
    return CompactionResult(text=out, was_compacted=True, original_chars=orig_len, final_chars=len(out),
                            strategy="json_whitespace", preservation="lexical-lossless")


TABLE_MIN_COLUMNS = 3
TABLE_MIN_ROWS = 3
_TABLE_STATED = re.compile(r"table rows left out of this view")


def _columns(line: str) -> int:
    return len([c for c in re.split(r"\s{2,}", line.strip()) if c])


def table_row_like(line: str) -> bool:
    """A line shaped like a table row: at least three aligned columns and at least one value in it."""
    return _columns(line) >= TABLE_MIN_COLUMNS and any(ch.isdigit() for ch in line)


def table_like(text: str) -> Optional[dict]:
    """An aligned table: a header of at least three columns and at least three rows shaped like it.

    A table is data but it is not a document: a parser cannot recover a row that was dropped, so no lexical rewrite
    keeps it whole. What it can do is say what was left out, which is what the stated-omission level is for.
    """
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < TABLE_MIN_ROWS + 1:
        return None
    header = lines[0]
    if _columns(header) < TABLE_MIN_COLUMNS or any(ch.isdigit() for ch in header):
        return None          # a header names its columns; a line with numbers in it is data, not a header

    rows = sum(1 for ln in lines[1:] if table_row_like(ln))
    if rows < TABLE_MIN_ROWS or rows < 0.6 * (len(lines) - 1):
        return None
    return {"columns": _columns(header), "rows": rows}


def _state_table_omission(text: str, res: "CompactionResult", info: dict) -> "CompactionResult":
    """A compacted table must state how many rows it left out, and that they are recoverable.

    If no artifact was written there is nothing to recover from, so the omission cannot be stated honestly and the
    original passes through instead. The count is of rows shaped like the header, in and out, so it is a number a
    reader can check against the payload they were given.
    """
    if not res.was_compacted:
        return res
    rows_out = sum(1 for ln in res.text.splitlines() if ln.strip() and table_row_like(ln))
    omitted = info["rows"] - rows_out
    if omitted <= 0:
        return res
    if res.handle is None:
        return CompactionResult(text=text, was_compacted=False, original_chars=len(text), final_chars=len(text),
                                strategy="table_omission_unrecoverable_passthrough")
    if _TABLE_STATED.search(res.text):
        res.preservation = "stated-omission"
        return res
    statement = ("\n[hookbrake: %d of %d table rows left out of this view; all recoverable with handle %s]"
                 % (omitted, info["rows"], res.handle))
    new_text = res.text.rstrip("\n") + statement + "\n"
    return CompactionResult(text=new_text, was_compacted=True, original_chars=res.original_chars,
                            final_chars=len(new_text), strategy=res.strategy + "+stated_rows",
                            artifact_path=res.artifact_path, original_tokens=res.original_tokens,
                            final_tokens=res.final_tokens, handle=res.handle, preservation="stated-omission")


def compact_output(
    text: str,
    threshold_chars: int = 4000,
    artifacts_dir: Optional[Path] = None,
    min_input_chars: int = 0,
    token_gate: bool = True,
    shapes: bool = False,
    pointer_mode: str = "path",
    banner: bool = False,
    command: str = "",
    exit_code: Optional[int] = None,
    lean_digest: bool = False,
    lean_compare_chars: int = 1600,
) -> CompactionResult:
    """
    Compact oversized tool outputs (see _compact_output_impl for the size contract).

    The failing-file inventory is extra to the id and group budget. If the fully assembled output (body, failure
    detail, footer and hint) would exceed the documented total cap, min(raw size, 2 x threshold), the whole
    compaction is redone without the inventory, so the result is then exactly what it was without that feature.
    """
    kind = machine_readable(text)
    if kind is not None:
        # A machine-readable payload never reaches the log path: an elision marker or a footer breaks its parser.
        return _compact_machine_readable(text, kind, shapes=shapes, artifacts_dir=artifacts_dir)
    res = _compact_output_impl(text, threshold_chars, artifacts_dir, min_input_chars, pointer_mode, True,
                               token_gate=token_gate, shapes=shapes, banner=banner,
                               command=command, exit_code=exit_code)
    table = table_like(text)
    if table is not None:
        res = _state_table_omission(text, res, table)
    if (res.was_compacted and len(_strip_id_block(res.text)) > min(res.original_chars, _shape_budget(res.original_chars))
            and "failing files, from pytest-style" in res.text):
        res = _compact_output_impl(text, threshold_chars, artifacts_dir, min_input_chars, pointer_mode, False,
                                   token_gate=token_gate, shapes=shapes, banner=banner,
                                   command=command, exit_code=exit_code)
    if lean_digest and res.was_compacted:
        lean = lean_digest_text(res.text)
        if lean and len(lean) < min(len(res.text), lean_compare_chars):
            res = replace(res, text=lean, final_chars=len(lean), strategy=res.strategy + "+lean")
        elif len(res.text) >= lean_compare_chars:
            # Neither the lean digest nor the ordinary one is smaller than what the agent would have produced for
            # itself on this command, so nothing fires and the original passes through untouched. A compaction that
            # hands the model more than its own habit would have is a cost dressed as a saving.
            return CompactionResult(text=text, was_compacted=False, original_chars=len(text),
                                    final_chars=len(text), strategy="lean-declined",
                                    artifact_path=None, original_tokens=res.original_tokens,
                                    final_tokens=res.original_tokens, handle=None)
    return res


def _compact_output_impl(
    text: str,
    threshold_chars: int,
    artifacts_dir: Optional[Path],
    min_input_chars: int,
    pointer_mode: str,
    _inventory: bool,
    token_gate: bool = True,
    shapes: bool = False,
    banner: bool = False,
    command: str = "",
    exit_code: Optional[int] = None,
) -> CompactionResult:
    """
    Compact oversized tool outputs while preserving failures and saving the full raw log
    to artifacts_dir when provided.

    Size contract: threshold_chars is the target for the compacted body (the kept lines, failure ids and grouped error
    lines). The footer (pointer line with the raw log path) and, when failures were left out, one hint line are added
    after the body: about 100 characters plus the path for the footer and about 450 plus the path for the hint. The
    "compacted A -> B chars" figure in the footer is the length of the whole output. A very small threshold is raised to
    a floor of 200 characters for the body. Exception for pytest logs with failure sections: the TOTAL output (body, failure detail, footer and hint) is at most min(raw size, 2 x threshold_chars). Up to 8 failures are kept as a digest (each failing statement whole, head and tail of its E lines, at most 1,200 chars each); with more failures, up to 4 representative digests (one per distinct first E line, rarest first, then failures whose E block differs) fill what is left of that bound after the budgeted body, and a line names the failures with no detail. If not even one fits, no detail block is added. The bound does not hold for very small thresholds: the body has a 200-char floor and the footer plus hint are about 600 chars plus the path twice, so with 2 x threshold below roughly 1,200 the output is that floor plus footer and hint (observed 1,136 chars at thresholds 50 to 500, no detail block). Verified for thresholds from 1,200 up (artifacts path up to about 200 characters, both pointer modes, on four test logs). Between 1,000 and 1,200 it can be exceeded: observed overruns were up to about 150 characters with a long artifacts path in path mode, about 22 with a short path and 3 in handle mode. The footer length counts the whole output. If the whole output would not be shorter than the input, the input is
    returned unchanged.

    v3b amendment: for pytest logs with failure sections, the COMPLETE list of failed/errored test ids is always
    inlined after the representative digests ("all N failed/errored tests, grouped by file") and is NOT counted against
    the 2 x threshold bound above (see _strip_id_block). Reason: an id line costs tens of characters, while the
    archive lookup it prevents costs a whole extra agent turn (about 35-38k cached tokens measured on a 10-pair
    Typer batch). The raw-log hint now says to check the shown failures first.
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

    # min_input_chars: outputs this small pass through unchanged, because a compaction that saves little can cost an
    # extra agent turn to fetch back what it cut. The config option compact_min_input_chars sets it; its default is 0 (off), and the library default here is also 0.
    if orig_len <= max(threshold_chars, min_input_chars) and lock_collapsed is None:
        return CompactionResult(
            text=text,
            was_compacted=False,
            original_chars=orig_len,
            final_chars=orig_len,
            strategy="passthrough",
        )

    # Content-type compaction (JSON, diff, aligned table) first, because the log path below rewrites lines and
    # would break structured text (a JSON document must stay parseable). Each shape is gated on the token
    # estimate and returns None when it cannot shrink the text, and then the log path handles it as before.
    shaped = False
    # A lexical-lossless shape leaves the token-run sequence identical to the input's, so the heuristic estimate
    # below cannot separate the two documents. That is a fact about the estimate, not a reason to decline the
    # candidate: the controller decides profitability on the complete payload (`candidate.admission_basis`).
    lexical_shaped = False
    # The shape candidate does not short-circuit the log path: it competes with it. A diff shape elides unchanged
    # context runs and can leave 40 KB where the log path leaves 2 KB, and taking the shape first meant turning the
    # feature ON produced a LARGER output than turning it OFF - the shape was gating the thing it was named for.
    shape_candidate: Optional[str] = None
    shape_name = ""
    if shapes and len(candidate) > threshold_chars:
        shape_result = compact_shape(candidate, command=command, exit_code=exit_code)
        if shape_result is not None:
            shape_candidate, shape_name = shape_result
            _pres = shape_preservation(shape_name)
            if _pres in ("lexical-lossless", "diagnostic-facts"):
                # A shape that provably keeps the facts takes precedence: it is not a size decision. The rest are
                # lossy candidates and have to earn their place against the log path below.
                candidate, strategy = shape_candidate, (shape_name if strategy == "none"
                                                         else f"{strategy}+{shape_name}")
                shaped = True
                shape_candidate = None
                if _pres == "lexical-lossless":
                    from .tokens import _TOKENISH
                    lexical_shaped = _TOKENISH.findall(candidate) == _TOKENISH.findall(text)
                else:
                    from .diagnostics import facts_preserved
                    lexical_shaped = facts_preserved(text, candidate)[0]

    if True:
        test_compacted = _compact_test_output(candidate)
        if test_compacted is not None:
            candidate = test_compacted
            strategy = "test_output" if strategy == "none" else f"{strategy}+test_output"

        deduped = _dedup_repeated_lines(candidate)
        if len(deduped) < len(candidate):
            candidate = deduped
            strategy = "log_dedup" if strategy == "none" else f"{strategy}+log_dedup"

    if not shaped and len(candidate) > threshold_chars:
        # Total-output bound: body + detail + footer + hint <= min(raw size, 2 x threshold). Estimate the footer and hint
        # at their largest (the artifact path length is known before the file is written).
        if pointer_mode not in ("path", "handle"):
            raise ValueError(f"unknown pointer_mode: {pointer_mode!r}")
        _fake = (artifacts_dir / ("0" * 12 + ".log")) if artifacts_dir is not None else None
        _overhead = len(f"\n[hookbrake: compacted {orig_len:,} -> {orig_len:,} chars (-100.0%)"
                        + (f" | retrieve full output: hookbrake retrieve {handle_for_path(_fake)}"
                           if _fake is not None else "")
                        + ((f" | raw log: {_fake}" if pointer_mode == "path" else f" | {_pointer_display(_fake, pointer_mode)}")
                           if _fake is not None else "") + "]")
        if _fake is not None:
            _fake_hint = _raw_log_hint(_fake) if pointer_mode == "path" else _raw_log_hint_handle(_fake.stem)
            _overhead += 1 + len(_fake_hint)
        else:
            _overhead += 1 + len("[hookbrake: no raw log saved; failures not shown cannot be recovered here, rerun to see them]")
        _cap = min(orig_len, _shape_budget(orig_len))
        _body_src = candidate

        def _body(budget: int) -> "tuple[str, str]":
            """The digested body for a total budget, and the strategy suffix it used."""
            digest = _pytest_failure_digest(_body_src, budget)
            if digest is not None:
                return (digest if len(digest) <= len(_body_src) else _body_src), "+pytest_digest"
            body = _failure_preserving_trim(_body_src, threshold_chars, inventory=_inventory)
            # The failure-preserving trim can overshoot its budget (it keeps every failing statement whole), so a
            # footer that grew (the retrieve handle) could push the total past the documented share-of-the-log bound.
            # Re-trim the body with a smaller budget until the assembled total fits.
            for _ in range(6):
                if len(body) + _overhead <= _cap:
                    break
                _budget = max(200, len(body) - max(100, len(body) + _overhead - _cap))
                if _budget >= len(body):
                    break
                body = _failure_preserving_trim(_body_src, _budget, inventory=_inventory)
            reps = _representative_digests(_body_src, budget - len(body) - 1, already=body)
            suffix = "+head_tail"
            if reps:
                body = body + "\n" + reps
                suffix += "+failure_detail"
            return body, suffix

        _base_strategy = strategy
        # Decisive lines take precedence over cosmetic detail, so their share is reserved before the shape spends the
        # budget: measured on a candidate with no detail, capped at 60% of the budget so detail always has room.
        _probe = _decisive_plan(_body_src, text)
        _reserve = min(len(_probe) + 1, int(_shape_budget(orig_len) * 0.6)) if _probe else 0
        _total_budget = _shape_budget(orig_len) - _overhead - _reserve
        candidate, _suffix = _body(_total_budget)
        strategy = (_suffix.lstrip("+") if _base_strategy == "none" else _base_strategy + _suffix)

        # v3f: the decisive lines the fold dropped come back verbatim - inside the one budget, not outside it. They are
        # detail an agent acts on, so they take precedence over cosmetic detail but they do not get to double the digest:
        # the shape left them a reserved share, and whatever does not fit is trimmed with a count and the retrieve
        # pointer. Identity (test id and first error line) is never trimmed, because the shape keeps it unconditionally.
        # The room leaves space for the closing note that counts what did not fit, so the note cannot push the total
        # past the budget it is describing.
        _room = _shape_budget(orig_len) - len(candidate) - _overhead - 220
        # Whether a raw log was saved is decided later in this function (the artifact is written once the candidate is
        # final), so the note is told what the footer will say: the artifact is saved whenever a path is configured.
        _where = ("the full output is behind the retrieve pointer" if artifacts_dir is not None
                  else "the full output was not saved; rerun to see the rest")
        _block = _decisive_plan(candidate, text, room=_room if _room > 0 else None, where=_where)
        if _block is not None and (len(_block) + len(candidate) + _overhead <= _shape_budget(orig_len)
                                   or _room > 0):
            if len(_block) + len(candidate) + _overhead > _shape_budget(orig_len):
                _block = _decisive_plan(candidate, text, room=max(0, _room), where=_where)
            if _block:
                candidate = candidate + "\n" + _block
                strategy += "+decisive"
        # Whatever was kept, a decisive line is never shown without its neighbour: the shape caps detail per section and
        # can cut one half of an Expected/Received pair, so the repair runs on every assembled candidate.
        candidate = _drop_half_pairs(candidate, text)
        # The failed-id list is exempt from the size budget, so whatever the shape could not name comes back here.
        _ids_block = _missing_failure_ids(candidate, text)
        if _ids_block is None:
            # The failures this digest does not name do not fit the id list's own cap. Naming some and not others is
            # worse than the whole log, so the log goes back untouched and the worth-it gate never sees a half-view.
            return CompactionResult(text=text, was_compacted=False, original_chars=orig_len,
                                    final_chars=orig_len, strategy="passthrough-ids-do-not-fit")
        if _ids_block:
            candidate = candidate + "\n" + _ids_block
            strategy += "+ids"

    # Smaller is not better when the larger shape carries structure. A shape that summarises the input (json, diff,
    # diagnostics, table, env, listing) tells the reader what is in it; head_tail is the fallback for output with no
    # structure to summarise, not a competitor on size. Measured on a `find` walk of 2,823 characters: head_tail won on
    # length with 510 characters of arbitrary head and tail and no summary, while the listing shape's 1,129-character
    # summary - which extensions, how many, what was elided - fit the budget and was the answer the reader can act on.
    # "Worth up to three times the arbitrary slice" is the measured line, not a taste: the listing summary of a `find`
    # walk costs 2.2x the head-and-tail slice and is the answer a reader can act on, while a diff shape costing 21x the
    # slice (38,015 against 1,803 on the cause4 fixture) is not a summary at all - it kept nearly everything and would
    # have made shapes-on worse than shapes-off, which no preference is allowed to do.
    _STRUCTURE_WORTH_FACTOR = 3
    # A lockfile collapse is itself a summary of structure, and the log path already applied it: a shape may still win
    # there by being smaller, but not by the preference. Measured: without this the diff shape beat the collapse and
    # printed the 40 generated lines the collapse exists to fold.
    _structured = (shape_candidate is not None and shape_name in _STRUCTURED_SHAPES and lock_collapsed is None)
    _worth_it = (shape_candidate is not None
                 and len(shape_candidate) <= _shape_budget(orig_len)
                 and len(shape_candidate) <= _STRUCTURE_WORTH_FACTOR * max(len(candidate), 1))
    if shape_candidate is not None and (len(shape_candidate) < len(candidate) or (_structured and _worth_it)):
        # A summarising shape wins when it fits the budget; otherwise the shorter candidate wins, and on a tie the log
        # path keeps it, because its output carries the failure-preserving guarantees.
        candidate = shape_candidate
        strategy = shape_name if strategy == "none" else f"{strategy}+{shape_name}"
        shaped = True
        _pres = shape_preservation(shape_name)
        if _pres == "lexical-lossless":
            from .tokens import _TOKENISH
            lexical_shaped = _TOKENISH.findall(candidate) == _TOKENISH.findall(text)
        elif _pres == "diagnostic-facts":
            # The diagnostics shape is verified by re-extracting every identity and expected/actual pair from the
            # original, so the compactor is not the place to veto it on a heuristic count: the controller decides
            # on the complete payload, as section 1 requires.
            from .diagnostics import facts_preserved
            lexical_shaped = facts_preserved(text, candidate)[0]

    if len(candidate) >= orig_len:
        return CompactionResult(
            text=text,
            was_compacted=False,
            original_chars=orig_len,
            final_chars=orig_len,
            strategy="passthrough",
        )

    # A digest must be worth its place: at most a quarter of the file, or the file goes over whole and nothing is said.
    if _is_digest_strategy(strategy) and not digest_is_worth_it(len(candidate), orig_len):
        return CompactionResult(
            text=text,
            was_compacted=False,
            original_chars=orig_len,
            final_chars=orig_len,
            strategy="passthrough-digest-rule",
        )

    artifact_path: Optional[Path] = (
        _write_artifact_with_fallback(text, artifacts_dir) if artifacts_dir is not None else None
    )
    # The stored file is named after the content hash, so the handle is stable and free (retrieval.py).
    handle: Optional[str] = handle_for_path(artifact_path) if artifact_path is not None else None
    if artifact_path is not None and handle is not None:
        # Index the artifact for bounded retrieval (fifth directive, section 8). Best effort: an indexing failure must
        # never cost the compaction, and the pointer plus `hookbrake retrieve <handle>` still works without it.
        try:
            from .artifacts import index_artifact
            from .diagnostics import parse_detailed

            parsed = parse_detailed(text)
            index_artifact(artifact_path.parent, handle, artifact_path, text,
                           events=parsed.events if parsed else (),
                           parser=parsed.parser if parsed else "")
        except Exception as exc:  # noqa: BLE001
            _artifact_failure(f"indexing {artifact_path} failed: {exc!r}")

    # The documented total bound: body + footer + hint <= min(raw size, 2 x threshold).
    _cap_total = min(orig_len, _shape_budget(orig_len))
    _hint_len = 0
    if artifact_path is not None and failures_omitted(text, candidate):
        _hint_len = 1 + len(_raw_log_hint(artifact_path) if pointer_mode == "path"
                            else _raw_log_hint_handle(artifact_path.stem))

    def _footer(final_len: int) -> str:
        pct = round((1.0 - (final_len / orig_len)) * 100.0, 1)
        head = f"\n[hookbrake: compacted {orig_len:,} -> {final_len:,} chars (-{pct}%)"
        tail = ""
        if artifact_path is not None:
            # Path mode prints the raw-log path; handle mode prints only the artifact id (no local layout).
            tail += (f" | raw log: {artifact_path}" if pointer_mode == "path"
                     else f" | {_pointer_display(artifact_path, pointer_mode)}")
        elif artifacts_dir is not None:
            tail += f" | full output could not be saved: it would go to {artifacts_dir}"
        tail += "]"
        hseg = ""
        if handle is not None and artifact_path is not None:
            cand_hseg = f" | retrieve full output: hookbrake retrieve {handle}"
            # Best effort under the documented bound (body + footer + hint <= 40% of the raw log): an output already
            # at its budget keeps the plain pointer rather than break the contract for one extra segment.
            if len(candidate) + len(head) + len(tail) + len(cand_hseg) + _hint_len <= _cap_total:
                hseg = cand_hseg
        ptr = head + hseg + tail
        if artifact_path is None and failures_omitted(text, candidate):
            ptr += "\n[hookbrake: no raw log saved; failures not shown cannot be recovered here, rerun to see them]"
        if artifact_path is not None and failures_omitted(text, candidate):
            ptr += "\n" + (_raw_log_hint(artifact_path) if pointer_mode == "path"
                          else _raw_log_hint_handle(artifact_path.stem))
        return ptr

    # The reported length is the length of the whole output (body plus footer and hint). The footer contains that
    # number, so settle it in a few passes (it only changes when a digit count changes).
    final_len = len(candidate)
    for _ in range(10):
        pointer = _footer(final_len)
        new_len = len(candidate) + len(pointer)
        if new_len == final_len:
            break
        final_len = new_len
    else:
        # No fixed point (oscillating digit count): search nearby values for a self-consistent one.
        for cand_len in range(final_len - 12, final_len + 13):
            if len(candidate) + len(_footer(cand_len)) == cand_len:
                final_len = cand_len
                break
    pointer = _footer(final_len)
    # Retrieve banner: the footer line at the end of a long output is easy to miss, so the handle is also
    # stated at the very top, next to the reason to use it. It is dropped when it would break the documented
    # total bound (body + footer + hint + banner <= min(raw, 2 x threshold)).
    banner_text = ""
    if banner and handle is not None and artifact_path is not None:
        banner_text = (f"[hookbrake: this output was trimmed from {orig_len:,} to {final_len:,} chars. "
                       f"Full output is saved: run `hookbrake retrieve {handle}` to read it. "
                       f"Do not re-run the command to see the rest.]\n")
        if len(candidate) + len(pointer) + len(banner_text) > _cap_total:
            banner_text = ""
    final_text = f"{banner_text}{candidate}{pointer}"
    if len(final_text) >= orig_len:
        return CompactionResult(
            text=text,
            was_compacted=False,
            original_chars=orig_len,
            final_chars=orig_len,
            strategy="passthrough",
        )
    # Fail-closed token gate: a shorter string is not automatically fewer tokens, and a replacement that
    # does not lower the local token estimate is not worth the risk of hiding something. Keep the original.
    if token_gate and not is_smaller(text, final_text) and not lexical_shaped:
        return CompactionResult(
            text=text,
            was_compacted=False,
            original_chars=orig_len,
            final_chars=orig_len,
            strategy="token_gate_passthrough",
            original_tokens=estimate_tokens(text),
            final_tokens=estimate_tokens(text),
        )
    return CompactionResult(
        text=final_text,
        was_compacted=True,
        original_chars=orig_len,
        final_chars=len(final_text),
        strategy=strategy,
        artifact_path=artifact_path,
        original_tokens=estimate_tokens(text),
        final_tokens=estimate_tokens(final_text),
        handle=handle,
    )


# Output signatures: content that is safe to digest regardless of the command that
# produced it (e.g. `cat run.log`). Test-runner output and compiler/build diagnostics.
_TESTLOG_RX = re.compile(r"test session starts|\d+ (passed|failed)|ERROR collecting|=+ (FAILURES|ERRORS) =+|short test summary|Traceback \(most recent")
_BUILDLOG_RX = re.compile(r"^\S+:\d+:\d+: (fatal error|error|warning):", re.M)


def digestable_log(text: str) -> bool:
    """True when output content is test-runner or build diagnostics, safe to compact
    even when the producing command is a plain file read (cat build.log)."""
    return bool(_TESTLOG_RX.search(text) or _BUILDLOG_RX.search(text))


# --- Command-aware compaction (v2) -------------------------------------------------
# Measured basis (LV1/LV2 rollouts, 2026-12-05): command-agnostic elision cut middles from
# full source-file reads the agent needed complete; it re-read the ranges (sed -n), adding
# +2.5 calls/round on Flask-WTF (ratio 1.181, a significant loss). Test-runner digests were
# the real win (Flask-Login 0.880). So: compact bulk/test output, never elide content the
# agent edits or reviews.
#: Readers whose output is content the agent reviews in full. The list is not POSIX-only: `type` is the Windows
#: shell's reader and `Get-Content` (with its `gc` alias) is PowerShell's, and without them a Windows read was
#: classified "unknown", compacted, and forced a re-read - a correctness gap and a token cost on the platform where the
#: command names differ. Matching is case-insensitive because Windows command names are.
_READ_CMD_RE = re.compile(
    r"^\s*(cat|bat|head|tail|less|more|type|get-content|gc|sed\s+-[a-zA-Z]*n\b|sed\s+--quiet\b|awk\b|"
    r"perl\s+-[a-zA-Z]*n)\b",
    re.IGNORECASE,
)
#: Content search, the same way: `findstr` is the Windows shell's, `Select-String` (with its `sls` alias) PowerShell's.
_SEARCH_CONTENT_RE = re.compile(r"^\s*(rg|grep|egrep|fgrep|ag|ack|findstr|select-string|sls)\b", re.IGNORECASE)
_GIT_REVIEW_RE = re.compile(r"^\s*git\s+(diff|show|blame|log)\b")
_BULK_RE = re.compile(
    r"(^|[\s/\\])(python[\d.]*\s+-m\s+)(pytest|py\.test|pip|build|unittest|coverage)\b"
    r"|(^|[\s/\\])(pytest|py\.test|tox|nosetests|coverage)\b"
    r"|(^|[\s/\\])(pip|pip3|pipx|uv)\s+(install|download|wheel)\b"
    r"|(^|[\s/\\])(npm|pnpm|yarn|bun|node)\s+(install|test|ci|run\s+test|build|run\s+build)\b"
    r"|(^|[\s/\\])(cargo|go)\s+(test|build|vet)\b"
    r"|(^|[\s/\\])(make|ninja|gradle|gradlew|mvn|mvnw|cmake)\b"
)
_SEG_SPLIT_RE = re.compile(r"&&|\|\||;|\n|(?<!-)\|")
_SHELL_C_RE = re.compile(r"^\s*(?:bash|sh|zsh|dash|ksh|pwsh|powershell(?:\.exe)?|cmd(?:\.exe)?)\s+(?:-c|/c)\s+", re.I)


#: Read-side allowlist: file names whose content is a stream the agent does not edit in place - a log, an output
#: capture, a dump. A read of one of these is compacted like any bulk output (digest, artifact, handle); a read of
#: anything else passes through byte-identical, because eliding source the agent edits forces a re-read.
#:
#: By name only. Sniffing the content would mean reading a file twice to decide whether to elide it, and a decision
#: that changes with the file's content cannot be explained in one line of docs. An unusually named log is not
#: compacted, which costs the saving and never costs the content; `read_compact_globs` extends the list.
DEFAULT_READ_COMPACT_GLOBS: tuple = ("*.log", "*.out", "*.txt")


def read_compact_globs(config: Any = None) -> tuple:
    """The effective read-side allowlist: the built-in names plus whatever the configuration adds."""
    extra = tuple(getattr(config, "read_compact_globs", ()) or ()) if config is not None else ()
    return DEFAULT_READ_COMPACT_GLOBS + extra


def _read_targets(seg: str) -> Optional[List[str]]:
    """The file operands of one read/search segment, or None when they cannot be told apart from its arguments.

    None is the honest answer for `cat` with no file (a pipe), for `grep pattern` with no path, and for a segment
    whose options swallow the operand. A caller that cannot name the file treats the read as ordinary content.
    """
    import shlex

    try:
        tokens = shlex.split(seg, posix=(os.name != "nt"))
    except ValueError:
        return None
    if not tokens:
        return None
    head = tokens[0].lower()
    rest = tokens[1:]
    # `sed -n '1,20p' file`: the first non-option token is the script, not a file.
    skip_first_operand = head in ("sed", "awk", "perl") or bool(
        re.match(r"^(rg|grep|egrep|fgrep|ag|ack|findstr|select-string|sls)$", head))
    operands: List[str] = []
    took_pattern = False
    skip_next = False
    for tok in rest:
        if skip_next:
            skip_next = False
            continue
        if tok.startswith("-"):
            # Options that take a separate value: `-e <pattern>`, `-f <file>`, `-m <n>`.
            if tok in ("-e", "-f", "-m", "--regexp", "--file"):
                skip_next = True
            continue
        if skip_first_operand and not took_pattern:
            took_pattern = True
            continue
        operands.append(tok)
    return operands or None


def _is_read_compact_name(path: str, globs: Sequence[str]) -> bool:
    """Whether a file name is on the read-side allowlist: a known stream extension, or no extension at all."""
    import fnmatch

    base = os.path.basename(path.replace("\\", "/")).lower()
    if not base:
        return False
    if "." not in base:
        # Extensionless: `cat build`, `tail -n 50 server` - a program's own log is usually named this way. A source
        # file without an extension is the cost of the rule, and it is the same cost the docs state.
        return True
    return any(fnmatch.fnmatch(base, pattern.lower()) for pattern in globs)


def command_compaction_class(cmd: str, read_globs: Optional[Sequence[str]] = None) -> str:
    """Classify a shell command for command-aware compaction.

    "never": output is content the agent edits or reviews in full (file reads of source, content
    searches, git diff/show/blame/log). Eliding it forces re-reads; pass byte-identical
    (up to the hard cap handled by callers). "bulk": test-runner/installer/build output, and a read of a
    file on the read-side allowlist (`DEFAULT_READ_COMPACT_GLOBS`, extensionless names, plus `read_compact_globs`),
    both safe for the failure-preserving digest. "unknown": anything else.
    """
    globs = tuple(read_globs) if read_globs is not None else DEFAULT_READ_COMPACT_GLOBS
    # Unwrap `bash -c <script>` (how wrap --cmd-file and most agent shell tools arrive):
    # classify the script, not the interpreter prefix.
    cmd = _SHELL_C_RE.sub("", cmd, count=1)
    segs = [t for t in _SEG_SPLIT_RE.split(cmd) if t.strip()]
    if not segs:
        return "unknown"
    read_stream = False
    for seg in segs:
        if _GIT_REVIEW_RE.match(seg):
            return "never"
        if _READ_CMD_RE.match(seg) or _SEARCH_CONTENT_RE.match(seg):
            # A read or a content search is a lookup result the agent navigates by, unless the file it reads is a
            # stream on the allowlist: then the output is a log, and a log is what the digest is for.
            targets = _read_targets(seg)
            if targets and all(_is_read_compact_name(t, globs) for t in targets):
                read_stream = True
                continue
            if not targets and read_stream:
                # A stage with no file operand (`... | grep -c ERROR`) reads the stream the earlier stage opened.
                continue
            return "never"
    if read_stream:
        return "bulk"
    for seg in segs:
        if _BULK_RE.search(seg):
            return "bulk"
    return "unknown"
