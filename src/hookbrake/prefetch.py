"""SO-D: search-definition prefetch (append-only).

When a wrapped command is an rg/grep definition search, attach the matched
definitions' source blocks to the tool result so the agent gets the symbol
detail in the same call and skips the follow-up read turn.

Hard caps (frozen in PREDICTION-SO1, S4):
  - at most 3 definition blocks
  - at most 2,000 chars per block
  - at most 5,000 chars total appended, marker and headers included

Append-only contract: the original tool output is a strict prefix of the
final result. Nothing is rewritten, reordered or removed.
"""

from __future__ import annotations

import os
import re
from typing import List, Optional, Tuple

MAX_DEFS = 3
MAX_DEF_CHARS = 2_000
MAX_TOTAL_CHARS = 5_000
MARKER = "[hookbrake: matched definitions inline]"

# Only plain search commands qualify: rg/grep/git grep as the first word.
_SEARCH_RX = re.compile(r"^\s*(?:rg|grep|git\s+grep)\b")
# v3f: compound shell lines qualify when ANY segment starts a search.
# Split on ;, &&, || and newlines - NOT on a bare | (quoted patterns use it).
_SEGMENT_SPLIT_RX = re.compile(r";|&&|\|\||\r?\n")
# Python-shaped definitions (v1 scope; the measured loss class is Python work).
_DEF_CONTENT_RX = re.compile(r"^\s*(?:async\s+def|def|class)\s+[A-Za-z_]\w*\s*[(:]")
# path:line:content (rg -n / grep -n style)
_MATCH_LN_RX = re.compile(r"^(.+?):(\d+):(.*)$")
# path:content (rg multi-file without line numbers)
_MATCH_PLAIN_RX = re.compile(r"^([^:\s][^:]*):(.*)$")


def is_definition_search(cmd_str: str) -> bool:
    """True when any shell segment is an rg/grep-family search (any pattern)."""
    return any(_SEARCH_RX.match(seg) for seg in _SEGMENT_SPLIT_RX.split(cmd_str or ""))


def _matches_from_output(output: str) -> List[Tuple[str, Optional[int], str]]:
    """(path, 1-based line or None, content) triples for definition-looking
    match lines in search output. Order preserved."""
    out: List[Tuple[str, Optional[int], str]] = []
    for line in (output or "").splitlines():
        if not line or line == "--":
            continue
        m = _MATCH_LN_RX.match(line)
        if m and _DEF_CONTENT_RX.match(m.group(3)):
            out.append((m.group(1), int(m.group(2)), m.group(3)))
            continue
        m = _MATCH_PLAIN_RX.match(line)
        if m and _DEF_CONTENT_RX.match(m.group(2)):
            out.append((m.group(1), None, m.group(2)))
    return out


def _extract_block(path: str, line_no: Optional[int], match_content: str) -> Optional[str]:
    """The definition block starting at the match: through the last line more
    indented than the def line. Truncated to MAX_DEF_CHARS. None on failure."""
    try:
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        if os.path.getsize(path) > 2_000_000:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return None
    # Locate the def line: at line_no when known, else the first line whose
    # text matches the matched content.
    idx = None
    if line_no is not None and 1 <= line_no <= len(lines) and lines[line_no - 1].strip() == match_content.strip():
        idx = line_no - 1
    else:
        needle = match_content.strip()
        for i, ln in enumerate(lines):
            if ln.strip() == needle:
                idx = i
                break
    if idx is None:
        return None
    def_indent = len(lines[idx]) - len(lines[idx].lstrip())
    block = [lines[idx]]
    for ln in lines[idx + 1:]:
        stripped = ln.strip()
        if stripped and not stripped.startswith("#"):
            indent = len(ln) - len(ln.lstrip())
            if indent <= def_indent:
                break
        block.append(ln)
    text = "\n".join(block)
    if len(text) > MAX_DEF_CHARS:
        text = text[:MAX_DEF_CHARS]
    return text


def prefetch_block(cmd_str: str, output: str, cwd: str) -> str:
    """The appended section (empty string when nothing qualifies). Always
    within MAX_TOTAL_CHARS, marker and headers included."""
    if not is_definition_search(cmd_str):
        return ""
    if os.environ.get("HOOKBRAKE_NO_PREFETCH") == "1":
        return ""
    matches = _matches_from_output(output)
    if not matches:
        return ""
    seen = set()
    blocks: List[Tuple[str, str]] = []
    for path, line_no, content in matches:
        if len(blocks) >= MAX_DEFS:
            break
        rpath = path if os.path.isabs(path) else os.path.join(cwd, path)
        key = (os.path.normpath(rpath), content.strip())
        if key in seen:
            continue
        seen.add(key)
        block = _extract_block(rpath, line_no, content)
        if block is None:
            continue
        loc = f", line {line_no}" if line_no is not None else ""
        header = f"--- {path}{loc} ---"
        blocks.append((header, block))
    if not blocks:
        return ""
    parts = [MARKER]
    used = len(MARKER) + 1
    for header, block in blocks:
        add = len(header) + 1 + len(block) + 1
        if used + add > MAX_TOTAL_CHARS:
            remaining = MAX_TOTAL_CHARS - used - len(header) - 2
            if remaining < 200:
                break
            parts.append(header + "\n" + block[:remaining])
            used = MAX_TOTAL_CHARS
            break
        parts.append(header + "\n" + block)
        used += add
    section = "\n".join(parts)
    if len(section) > MAX_TOTAL_CHARS:
        section = section[:MAX_TOTAL_CHARS]
    return "\n" + section + "\n"
