"""Offline-safe stage ledger. No provider transport is bundled."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3


class Blocked(RuntimeError):
    pass


def codex_usage(events):
    """Single-turn Codex exec usage. Missing, malformed or duplicate summaries are unknown."""
    complete = [e for e in events if isinstance(e, dict) and e.get('type') == 'turn.completed']
    if len(complete) != 1 or not isinstance(complete[0].get('usage'), dict):
        return None
    usage = complete[0]['usage']
    fields = ('input_tokens','output_tokens','cached_input_tokens')
    if any(type(usage.get(k)) is not int or usage[k] < 0 for k in fields):
        return None
    input_, output, cached = (usage[k] for k in fields)
    total = input_ + output
    if cached > input_ or not total or ('total_tokens' in usage and
            (type(usage['total_tokens']) is not int or usage['total_tokens'] != total)):
        return None
    return dict(input_tokens=input_, output_tokens=output, cached_input_tokens=cached, total_tokens=total,
                provider_requests=None)


@dataclass(frozen=True)
class Plan:
    protocol_sha: str
    build_sha: str
    host: str
    model: str
    grant_ref: str
    expiry: str
    token_cap: int
    order: tuple[tuple[str,str], ...]  # (task/variant identity, arm), canaries included


class Ledger:
    """Single unresolved reservation per stage. Reopen with the same immutable plan."""
    def __init__(self, path: Path, plan: Plan):
        self.path = Path(path)
        self.plan = plan
        if plan.host not in ('codex', 'antigravity'):
            raise Blocked('unrecognised host')
        if not all((plan.grant_ref, plan.protocol_sha, plan.build_sha, plan.host, plan.model, plan.order)):
            raise Blocked('plan or grant is incomplete')
        if (type(plan.token_cap) is not int or plan.token_cap <= 0 or len(plan.order) < 2
                or plan.order[0][0] != 'negative-canary' or plan.order[1][0] != 'positive-canary'):
            raise Blocked('invalid cap or canary schedule')
        self.expiry = datetime.fromisoformat(plan.expiry)
        if self.expiry.tzinfo is None:
            raise Blocked('expiry must include a timezone')
        # Caller provides an owned private directory (no arbitrary task workspace path).
        if os.name == 'posix' and self.path.parent.stat().st_mode & 0o077:
            raise Blocked('ledger parent must be private')
        if not self.path.exists():
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                pass
        frozen = hashlib.sha256(json.dumps(plan.__dict__,sort_keys=True).encode()).hexdigest()
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS manifest (sha TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS attempt (number INTEGER PRIMARY KEY, reserve INTEGER NOT NULL, '
                       'usage INTEGER, status TEXT NOT NULL, stream_sha TEXT)')
            actual = db.execute('SELECT sha FROM manifest').fetchone()
            if actual is None:
                db.execute('INSERT INTO manifest VALUES (?)',(frozen,))
            elif actual[0] != frozen:
                raise Blocked('configuration drift or a different grant')

    def _connect(self):
        return sqlite3.connect(str(self.path), timeout=5)

    def reserve(self, task, arm, upper, *, host, model, build_sha):
        if (host, model, build_sha) != (self.plan.host, self.plan.model, self.plan.build_sha):
            raise Blocked('host/model/build drift')
        if datetime.now(timezone.utc) >= self.expiry:
            raise Blocked('stage expired')
        if type(upper) is not int or upper <= 0:
            raise Blocked('a conservative positive reservation is required')
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            rows=db.execute('SELECT number,reserve,usage,status FROM attempt ORDER BY number').fetchall()
            if any(r[2] is None or r[3] in ('integrity_failure','overrun','canary_failed') for r in rows):
                raise Blocked('unreconciled or terminal attempt; stop')
            n=len(rows)
            if n >= len(self.plan.order) or self.plan.order[n] != (task,arm):
                raise Blocked('attempt count exhausted or frozen scope/order mismatch')
            if sum(r[2] for r in rows) + upper > self.plan.token_cap:
                raise Blocked('token reservation would exceed remaining cap')
            db.execute("INSERT INTO attempt VALUES (?, ?, NULL, 'pending', NULL)",(n+1,upper))
            return n+1

    def reconcile(self, attempt, event_bytes: bytes, *, status, claimed_tokens=None):
        if status not in ('correct','wrong','void','canary_passed','canary_failed','integrity_failure'):
            raise ValueError('invalid attempt status')
        try:
            events = [json.loads(line) for line in event_bytes.splitlines() if line.strip()]
        except (ValueError, UnicodeError):
            events=[]
        if self.plan.host == "antigravity":
            from .competitor_usage import antigravity_usage

            usage = antigravity_usage(events)
        else:
            usage = codex_usage(events)
        total=usage['total_tokens'] if usage is not None else None
        digest=hashlib.sha256(event_bytes).hexdigest()
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT reserve,status FROM attempt WHERE number=?',(attempt,)).fetchone()
            if row is None or row[1] != 'pending':
                raise Blocked('attempt not pending or already reconciled')
            if attempt <= 2 and status not in ('canary_passed','canary_failed','integrity_failure'):
                status='integrity_failure'
            if attempt > 2 and status.startswith('canary_'):
                status='integrity_failure'
            if total is None or (claimed_tokens is not None and claimed_tokens != total):
                status='integrity_failure'
            if total is not None and total > row[0]:
                status='overrun'
            db.execute('UPDATE attempt SET usage=?,status=?,stream_sha=? WHERE number=?',
                       (total,status,digest,attempt))
        return {'usage':usage,'status':status,'stream_sha':digest}
