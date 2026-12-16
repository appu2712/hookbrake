"""One-call answers for questions an agent would otherwise answer with a chain of greps and cats.

This is the P08 agent-facing surface: instead of compacting the output of `grep -rn X .` followed by three `cat`s, the
agent asks the repository index directly and gets a compact answer in one call. It removes round trips rather than
shrinking them, which is the metric the supervisor put first.

Deliberately narrow and honest: three intents, answered from the index (`repoindex`) plus a text scan of the files the
index knows about. Every answer names the files it looked at and says plainly when it found nothing, so an agent can
tell "not present" from "not asked".
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

from . import deps, repoindex

_INTENTS = (
    ("where", re.compile(r"(?i)\bwhere\s+(?:is|are)\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\s+(?:defined|declared)")),
    ("where", re.compile(r"(?i)\bdefinition\s+of\s+`?([A-Za-z_][A-Za-z0-9_]*)`?")),
    ("callers", re.compile(r"(?i)\b(?:callers?|call\s+sites?|uses?)\s+(?:of\s+)?`?([A-Za-z_][A-Za-z0-9_]*)`?")),
    ("breaks", re.compile(r"(?i)\bbreaks?\b(.*)$")),
)


_FILLER = {"if", "when", "we", "i", "the", "a", "an", "this", "that", "it", "its", "changes", "change", "add",
           "adds", "removes", "removed", "gains", "gained", "argument", "arg", "signature", "and", "or", "is"}


@dataclass
class Answer:
    intent: str
    subject: str
    lines: List[str]
    looked_at: int
    found: bool
    freshness: str = "index state not checked"

    def render(self) -> str:
        head = f"[hookbrake ask] {self.intent} {self.subject}: " + ("found" if self.found else "nothing found")
        body = "\n".join(self.lines) if self.lines else "(no match in the indexed files)"
        fresh = f"[looked at {self.looked_at} indexed files; {self.freshness}]"
        return f"{head}\n{body}\n{fresh}"


def _scan_calls(root: Path, name: str, files: List[str], *, limit: int = 40) -> List[str]:
    hits: List[str] = []
    pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}\s*\(")
    for rel in files:
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if pattern.search(line) and "def " + name not in line:
                hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")
                if len(hits) >= limit:
                    return hits
    return hits


def _indexed_files(root: Path) -> List[str]:
    """Every file the index knows about, from the index itself rather than a directory walk."""
    try:
        repoindex.index_repo(root)
        conn = repoindex._connect(repoindex.index_path(root))
        try:
            return sorted(r[0] for r in conn.execute("SELECT path FROM file").fetchall())
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - an unindexable tree answers nothing rather than failing the call
        return []


def answer(query: str, root: Path) -> Answer:
    """Answer one of the three intents, or say which intents exist."""
    intent, subject = "", ""
    for name, pattern in _INTENTS:
        m = pattern.search(query)
        if not m:
            continue
        intent, subject = name, m.group(1)
        if name == "breaks":
            # "what breaks if X changes" - take the first identifier that is not an English filler word
            for candidate in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", subject):
                if candidate.lower() not in _FILLER:
                    subject = candidate
                    break
        break
    if not intent:
        return Answer("unrecognised", query.strip()[:80],
                      ["ask one of: 'where is X defined', 'callers of X', 'what breaks if X changes'"], 0, False)

    # Change-driven invalidation before answering: re-index only what changed, and say whether anything was stale.
    try:
        stale = deps.stale_files(root)
        if stale:
            deps.refresh(root)
            freshness = f"index refreshed, {len(stale)} file(s) had changed"
        else:
            freshness = "index already current"
    except Exception:  # noqa: BLE001 - freshness is reported, never assumed
        freshness = "index freshness unknown"
    files = _indexed_files(root)
    if intent == "where":
        defs = repoindex.definitions(root, subject, limit=10)
        lines = [f"definition {d.path}:{d.line}: {d.kind} {d.name}" for d in defs]
        for rel in repoindex.importers_of(root, subject):
            lines.append(f"re-exported or imported by {rel}")
        return Answer(intent, subject, lines, len(files), bool(defs), freshness)

    if intent == "callers":
        lines = _scan_calls(root, subject, files)
        return Answer(intent, subject, lines, len(files), bool(lines), freshness)

    # breaks: direct callers, plus files that import the module which defines the subject. Indirect breakage lives in
    # the second group: a file that never mentions the name still fails to import once the signature changes.
    direct = _scan_calls(root, subject, files)
    lines = [f"direct: {d}" for d in direct]
    defs = repoindex.definitions(root, subject, limit=5)
    modules = []
    for d in defs:
        rel = str(d.path)
        if rel.endswith(".py"):
            mod = rel[:-3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[: -len(".__init__")]
            modules.append(mod)
    for mod in sorted(set(modules)):
        # the index stores the module name as the source wrote it ("from .core import ..." records "core"), so both the
        # dotted path and its last component are searched
        found = set(repoindex.importers_of(root, mod)) | set(repoindex.importers_of(root, mod.split(".")[-1]))
        for rel in sorted(found):
            line = f"imports the defining module {mod}: {rel}"
            if line not in lines:
                lines.append(line)
    return Answer(intent, subject, lines, len(files), bool(lines))
