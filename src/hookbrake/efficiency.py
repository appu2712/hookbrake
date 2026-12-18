"""P08 08.3: execution-efficiency analysis over real traces.

What this answers, and what it refuses to answer. It counts, in a trace of actual tool calls, the places where an
agent spent a call it did not need to spend: the same deterministic read repeated with nothing changed in between, a
read polled in a tight loop, several independent reads in one turn that a single batch could have carried, and
environment probes repeated after the answer was already known. It separates those from calls the optimizer itself
caused (recovery, retrieval, wake plumbing), because a tool that inflates the trace it is measuring has not saved
anything.

What it does not do: it does not claim a latency or a token saving. An avoided call is a counterfactual, and offline
there is no provider to charge for it. Every number here is a count of calls in a trace that already happened,
labelled modelled where it implies a future saving, and the live ablation is what would settle it.

Safety: writes are barriers. A write ends a batchable run, is never proposed for batching, and a repeat that follows a
write is a legitimate re-read rather than a duplicate, because the state it reads may have changed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

#: Commands that change state. Any of these ends a batchable run and makes a following repeat legitimate.
#: Matched as whole words or exact phrases, never as substrings: "~/work/hb-arm" is not an `rm`.
WRITE_PATTERNS: Tuple["re.Pattern[str]", ...] = tuple(re.compile(p) for p in (
    r"(^|[|&;(]\s*)(rm|mv|cp|mkdir|touch|chmod|chown|truncate|unlink|kill|pkill|tee|install|zip|unzip|tar)\b",
    r"\bsed\s+-i\b",
    r"(^|[^0-9])>{1,2}\s*\S",                      # a redirection to a file
    r"\bgit\s+(add|commit|push|checkout|reset|merge|rebase|stash|apply|clean)\b",
    r"\b(pip|pip3)\s+install\b",
    r"\bnpm\s+install\b",
    r"\bapt-get\b",
    r"\btools\s+workspace\s+put\b",
    r"\bagent_message\s+send\b",
    r"\bwake_schedule\b",
    r"\bwake_subscription\b",
    r"\bgoogle-drive\s+(upload|download)\b",
    r"\btodos\b",
    r"\bvault\b",
))

#: The programme's own machinery. Calls that touch it are attributed to the optimizer, not to the workload.
RECOVERY_PATTERNS: Tuple["re.Pattern[str]", ...] = tuple(re.compile(p) for p in (
    r"\bhookbrake\s+(artifact|retrieve|query|log|doctor|wrap|hook)\b",
    r"/tmp/tool-async\b",
    r"\btools\s+async\b",
    r"\bhb-[0-9a-f]{12}\b",                         # a stored artifact handle, not a path
    r"\btools\s+workspace\s+put\b",
    r"\bwake_(schedule|subscription)\b",
))

#: Inline programs whose side effects this analysis cannot see: a heredoc script, `python3 -c`, `bash -c`, `sed -i`
#: is already a write. They are treated as barriers, which is the conservative choice: excluding a real read from a
#: batch costs a modelled saving, including a real write in one would be a false recommendation.
OPAQUE_PATTERNS: Tuple["re.Pattern[str]", ...] = tuple(re.compile(p) for p in (
    r"<<-?\s*['\"]?[A-Za-z_]+['\"]?",
    r"\bpython3?\s+-c\b",
    r"\bbash\s+-c\b",
    r"\bsh\s+-c\b",
))

ENV_PROBES = ("which ", "env", "python -V", "python3 -V", "node -v", "pwd", "uname", "ls ~", "echo $HOME")

CATEGORIES: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    ("test", re.compile(r"\b(pytest|tox|nox|jest|go test|cargo test|unittest)\b")),
    ("build", re.compile(r"\b(go build|cargo build|make|tsc|gcc|clang|mvn|gradle|dotnet)\b")),
    ("git", re.compile(r"\bgit\b")),
    ("python", re.compile(r"\bpython3?\b")),
    ("inspect", re.compile(r"\b(ls|cat|sed|head|tail|grep|rg|find|wc|jq|awk|sort|uniq|diff|stat)\b")),
)

#: A poll is the same read three or more times with gaps no wider than this.
POLL_GAP_S = 120.0
#: Two independent reads inside this window could have been one batch.
BATCH_WINDOW_S = 60.0


#: Zone abbreviations that appear in our own reports, with their fixed offsets. `%Z` in strptime matches only the
#: LOCAL zone name, so a report written on an IST machine could not be read on a UTC one: every format failed and the
#: value raised. A report's timestamp is data, and its zone has to be read from the data.
_ZONE_OFFSETS = {
    "UTC": 0, "GMT": 0, "Z": 0,
    "IST": 330,      # India, +05:30 - the zone our reports are written in
    "BST": 60, "CET": 60, "CEST": 120, "EST": -300, "EDT": -240, "CST": -360, "CDT": -300,
    "MST": -420, "MDT": -360, "PST": -480, "PDT": -420, "JST": 540, "AEST": 600,
}

_HUMAN_TS = re.compile(r"^(?P<body>.+?)\s+(?P<zone>[A-Z]{1,5})$")


def _ts(value) -> datetime:
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    # `%A, %B %d, %Y, %I:%M:%S %p ZONE`, with the zone read from the table rather than from the local clock.
    m = _HUMAN_TS.match(text)
    if m and m.group("zone") in _ZONE_OFFSETS:
        try:
            naive = datetime.strptime(m.group("body"), "%A, %B %d, %Y, %I:%M:%S %p")
        except ValueError:
            naive = None
        if naive is not None:
            return naive.replace(tzinfo=timezone(timedelta(minutes=_ZONE_OFFSETS[m.group("zone")])))
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:  # pragma: no cover - defensive
        raise ValueError(f"unparseable timestamp: {value!r}") from exc


@dataclass(frozen=True)
class Call:
    ts: datetime
    command: str
    tool: str = "bash"

    @property
    def normalised(self) -> str:
        return re.sub(r"\s+", " ", self.command).strip()

    @property
    def is_write(self) -> bool:
        return any(rx.search(self.normalised) for rx in WRITE_PATTERNS)

    @property
    def is_recovery(self) -> bool:
        return any(rx.search(self.normalised) for rx in RECOVERY_PATTERNS)

    @property
    def is_opaque(self) -> bool:
        """An inline program whose side effects are not visible in the command line. Treated as a barrier."""
        return any(rx.search(self.normalised) for rx in OPAQUE_PATTERNS)

    @property
    def is_barrier(self) -> bool:
        return self.is_write or self.is_opaque or self.is_recovery

    @property
    def is_env_probe(self) -> bool:
        head = self.normalised.split("&&")[-1].strip()
        return any(head.startswith(probe) for probe in ENV_PROBES)

    @property
    def category(self) -> str:
        for name, rx in CATEGORIES:
            if rx.search(self.normalised):
                return name
        return "other"

    @property
    def identity(self) -> str:
        """Exact command, whitespace-normalised. Deliberately not fuzzy: two similar commands are two commands."""
        return self.normalised


@dataclass
class Opportunity:
    kind: str
    identity: str
    count: int
    avoidable: int
    first_ts: datetime
    last_ts: datetime
    note: str = ""


@dataclass
class Report:
    total: int = 0
    reads: int = 0
    writes: int = 0
    opaque: int = 0
    recovery_calls: int = 0
    by_category: Dict[str, int] = field(default_factory=dict)
    duplicates: List[Opportunity] = field(default_factory=list)
    polls: List[Opportunity] = field(default_factory=list)
    batches: List[Opportunity] = field(default_factory=list)
    env_probes: List[Opportunity] = field(default_factory=list)

    @property
    def avoidable_calls(self) -> int:
        """Modelled: calls a perfect batcher and deduplicator would not have made. Not a latency claim."""
        return sum(o.avoidable for o in self.duplicates) + sum(o.avoidable for o in self.batches)


def analyse(calls: Sequence[Call]) -> Report:
    ordered = sorted(calls, key=lambda c: c.ts)
    report = Report(total=len(ordered))
    for call in ordered:
        report.by_category[call.category] = report.by_category.get(call.category, 0) + 1
        if call.is_write:
            report.writes += 1
        elif call.is_opaque:
            report.opaque += 1
        else:
            report.reads += 1
        if call.is_recovery:
            report.recovery_calls += 1

    # Duplicates: the same read twice with no write in between. A repeat after a write is a re-read of changed state.
    seen: Dict[str, List[Call]] = {}
    last_write_ts: Optional[datetime] = None
    for call in ordered:
        if call.is_barrier:
            last_write_ts = call.ts
            continue
        if call.is_recovery:
            continue
        bucket = seen.setdefault(call.identity, [])
        if bucket and (last_write_ts is None or last_write_ts < bucket[-1].ts):
            bucket.append(call)
        elif not bucket:
            bucket.append(call)
    for identity, group in seen.items():
        if len(group) > 1:
            report.duplicates.append(Opportunity(
                kind="duplicate", identity=identity, count=len(group), avoidable=len(group) - 1,
                first_ts=group[0].ts, last_ts=group[-1].ts,
                note="same read repeated with no write in between"))

    # Polls: a duplicate group whose gaps are all short. Already counted as duplicates, so avoidable stays 0 here.
    for dup in report.duplicates:
        group = [c for c in seen[dup.identity]]
        gaps = [(b.ts - a.ts).total_seconds() for a, b in zip(group, group[1:])]
        if len(group) >= 3 and gaps and max(gaps) <= POLL_GAP_S:
            report.polls.append(Opportunity(
                kind="poll", identity=dup.identity, count=len(group), avoidable=0,
                first_ts=group[0].ts, last_ts=group[-1].ts,
                note=f"polled {len(group)} times, widest gap {max(gaps):.0f}s"))

    # Batchable runs: consecutive independent reads inside the window with no write and no repeat between them.
    run: List[Call] = []
    def flush() -> None:
        if len(run) >= 2:
            idents = {c.identity for c in run}
            report.batches.append(Opportunity(
                kind="batch", identity=" | ".join(sorted(idents))[:200], count=len(run), avoidable=len(run) - 1,
                first_ts=run[0].ts, last_ts=run[-1].ts,
                note=f"{len(run)} independent reads within {(run[-1].ts - run[0].ts).total_seconds():.0f}s"))
        run.clear()

    for call in ordered:
        if call.is_barrier or call.is_env_probe:
            flush()
            continue
        if run and (call.identity in {c.identity for c in run}
                    or (call.ts - run[-1].ts).total_seconds() > BATCH_WINDOW_S):
            flush()
        run.append(call)
    flush()

    # Environment discovery: probes repeated after the first answer.
    probes: Dict[str, List[Call]] = {}
    for call in ordered:
        if call.is_env_probe and not call.is_write:
            probes.setdefault(call.identity, []).append(call)
    for identity, group in probes.items():
        if len(group) > 1:
            report.env_probes.append(Opportunity(
                kind="env-probe", identity=identity, count=len(group), avoidable=len(group) - 1,
                first_ts=group[0].ts, last_ts=group[-1].ts, note="environment rediscovered"))
    return report


def parse_corpus(lines: Iterable[str]) -> List[Call]:
    """One JSON object per line: {"ts": ..., "command": ..., "tool": optional}."""
    import json

    calls: List[Call] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        calls.append(Call(ts=_ts(obj["ts"]), command=obj["command"], tool=obj.get("tool", "bash")))
    return calls
