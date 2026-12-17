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

from . import deps, factjoin, repoindex

_INTENTS = (
    ("where", re.compile(r"(?i)\bwhere\s+(?:is|are)\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\s+(?:defined|declared)")),
    ("where", re.compile(r"(?i)\bdefinition\s+of\s+`?([A-Za-z_][A-Za-z0-9_]*)`?")),
    ("callers", re.compile(r"(?i)\b(?:callers?|call\s+sites?|uses?)\s+(?:of\s+)?`?([A-Za-z_][A-Za-z0-9_]*)`?")),
    ("breaks", re.compile(r"(?i)\bbreaks?\b(.*)$")),
)


#: The join questions, in the wording a person uses. The setting is named, the symptom is quoted rather than located,
#: and the package that drifted is not named at all. The assisted forms (a route given, a package given) still work and
#: are reported under their own intent names so the difference between derived and handed-over information stays visible.
_SETTING_Q = re.compile(r"(?i)which\s+module\s+sets\s+(?:the\s+)?([A-Za-z_][A-Za-z0-9_]*)")
_ROUTE_IN_Q = re.compile(r"(?i)\broute\s+(/[A-Za-z0-9_/.-]+)")
_QUOTED = re.compile(r"['\"]([^'\"]{4,200})['\"]")
_REQUIREMENTS_IN_Q = re.compile(r"([\w./-]+\.txt)")


def _join_intent(query: str, root: Path):
    """Answer a join question, or return None so the symbol intents get their turn."""
    mentions_lockfile = re.search(r"(?i)lockfile", query) is not None
    mentions_contradiction = re.search(r"(?i)contradict", query) is not None
    if mentions_lockfile and mentions_contradiction:
        requirements = _REQUIREMENTS_IN_Q.search(query)
        if requirements:
            tail = query.strip().rstrip("?.!").strip()
            named = re.search(r"(?i)\bfor\s+`?([A-Za-z0-9_.-]+)`?\s*$", tail)
            joined = (factjoin.lockfile_conflict(root, requirements.group(1), named.group(1))
                      if named else factjoin.declaration_conflicts(root, requirements.group(1)))
            lines = list(joined.lines) + ([joined.note] if joined.note else [])
            kind = "lockfile-conflict" if named else "declaration-conflict"
            subject = f"{named.group(1)} in {requirements.group(1)}" if named else requirements.group(1)
            return Answer(kind, subject, lines, joined.looked_at, joined.found,
                          "every declared pin compared against every lockfile")
    setting_q = _SETTING_Q.search(query)
    if setting_q:
        setting = setting_q.group(1)
        route = _ROUTE_IN_Q.search(query)
        if route:
            joined = factjoin.module_setting_for_route(root, route.group(1), setting)
            lines = list(joined.lines) + ([joined.note] if joined.note else [])
            return Answer("route-setting", f"{route.group(1)} {setting}", lines, joined.looked_at, joined.found,
                          "route taken from the question")
        symptom = _QUOTED.search(query)
        if symptom:
            joined = factjoin.route_from_symptom(root, symptom.group(1), setting)
            lines = list(joined.lines) + ([joined.note] if joined.note else [])
            return Answer("symptom-route", f"{setting} for {symptom.group(1)[:40]!r}", lines, joined.looked_at,
                          joined.found, "route derived from the quoted symptom")
        return Answer("symptom-route", setting, [], 0, False,
                      "the question names a setting but quotes no symptom and names no route")
    return None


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
    if query.strip().startswith("reach "):
        from .semantic import answer as semantic_answer
        return semantic_answer(query, root)
    joined = _join_intent(query, root)
    if joined is not None:
        return joined
    if re.search(r"\b(?:or|and)\b", query, re.I):
        return Answer("unknown", "", ["UNKNOWN: ambiguous query; ask about one symbol at a time"], 0, False)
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

    # breaks: direct call sites, then files that break without naming the subject. The second group is the reason this
    # tool exists: a file that imports a module which calls the subject has to change too, and no grep for the name will
    # find it. Direct hits are counted in full and shown up to a bound, because a list truncated silently reads as a
    # complete list.
    direct = _scan_calls(root, subject, files, limit=10_000)
    defs_for_breaks = repoindex.definitions(root, subject, limit=3)
    direct_files = sorted({d.split(":", 1)[0] for d in direct})
    if not direct and not defs_for_breaks:
        return Answer(intent, subject, [], len(files), False, freshness)
    lines = ["Scope: lexical hit lines in indexed Python files; import relations are hints, not proof of breakage."]
    for d in defs_for_breaks:
        lines.append(f"definition {d.path}:{d.line}: {d.kind} {d.name}")
    if len(direct) == 10_000:
        return Answer("unknown", subject, ["UNKNOWN: lexical scan limit reached; complete total unavailable"], len(files), False, freshness)
    lines.append(f"direct: {len(direct)} call site(s) in {len(direct_files)} file(s)")
    for d in direct[:10]:
        lines.append(f"direct: {d}")
    if len(direct) > 10:
        lines.append(f"direct: ... and {len(direct) - 10} more call sites in "
                     f"{len(direct_files) - len({d.split(':', 1)[0] for d in direct[:10]})} further file(s)")
    defs = repoindex.definitions(root, subject, limit=5)
    defining_modules = set()
    for d in defs:
        rel = str(d.path)
        if rel.endswith(".py"):
            mod = rel[:-3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[: -len(".__init__")]
            defining_modules.add(mod)
    # The reverse import closure, breadth first: level 1 imports the defining module, level 2 imports a level-1 module,
    # and so on. A fixed two levels was not enough - a consumer that imports a package __init__ which itself imports the
    # defining module sits at level 2 and was being missed.
    def _module_of(rel: str) -> str:
        mod = rel[:-3].replace("/", ".") if rel.endswith(".py") else rel
        return mod[: -len(".__init__")] if mod.endswith(".__init__") else mod

    seen_levels = {0: set()}
    frontier = set()
    for mod in sorted(defining_modules):
        frontier |= set(repoindex.importers_of(root, mod)) | set(repoindex.importers_of(root, mod.split(".")[-1]))
    level = 1
    while frontier and level <= 3:
        seen_levels[level] = set(frontier)
        nxt = set()
        for rel in frontier:
            mod = _module_of(rel)
            nxt |= set(repoindex.importers_of(root, mod)) | set(repoindex.importers_of(root, mod.split(".")[-1]))
        frontier = {r for r in nxt if all(r not in seen_levels[k] for k in seen_levels)}
        level += 1
    for rel in sorted(seen_levels.get(1, set()) - set(direct_files)):
        lines.append(f"imports the defining module: {rel}")
    deeper = set().union(*[v for k, v in seen_levels.items() if k >= 2]) if len(seen_levels) > 1 else set()
    for rel in sorted(deeper - set(direct_files) - seen_levels.get(1, set())):
        lines.append(f"indirect: possible dependent via indexed imports: {rel}")
    return Answer(intent, subject, lines, len(files), bool(lines), freshness)
