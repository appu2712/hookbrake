"""The one gate a live host call passes through.

Correction 9 asks that every live experiment depend on the mechanical authorisation, permission and stop gates. The ledger
already holds the authorisation (a frozen plan), the permission (a grant reference and an expiry), the budget (a token cap
and a positive reservation) and the stop (a durable row). What it did not do is make the host call itself impossible
without them: `run_session` could be called directly by anyone who imported it.

So a live call now needs a reservation token, and the only place a token exists is inside `dispatch` below, which enters it
for exactly the attempt the ledger is running and drops it when that attempt ends. The token is a value in a private set,
not a boolean, so it cannot be forged by passing True, and it is scoped to one ledger path and one attempt number.
"""
from __future__ import annotations

from contextlib import contextmanager

from .pilot import Blocked

_ACTIVE: set = set()


def _key(ledger_path, number):
    return (str(ledger_path), int(number))


@contextmanager
def hold(ledger_path, number):
    """Hold the reservation for one attempt. Used by `dispatch`, and by tests that need a real transport."""
    key = _key(ledger_path, number)
    if key in _ACTIVE:
        raise Blocked("a reservation is already held for this attempt")
    _ACTIVE.add(key)
    try:
        yield key
    finally:
        _ACTIVE.discard(key)


def require(token) -> None:
    """Refuse any host call that is not inside a live reservation."""
    if token is None or token not in _ACTIVE:
        raise Blocked("no live reservation held: a host call outside Ledger.dispatch is refused")


def dispatch(ledger, launch, transport, judge):
    """The only live entry point. `transport` is called as transport(spec, token)."""
    def guarded(spec):
        with hold(ledger.path, spec.number) as token:
            return transport(spec, token)
    return ledger.dispatch(launch, guarded, judge)
