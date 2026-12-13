"""Charge a payment, retrying on provider timeouts."""
import uuid

from .config import settings
from .store import Ledger


class ProviderTimeout(Exception):
    """The provider did not answer in time; the charge may still have gone through."""


def _idempotency_key(order_id):
    return f"{order_id}-{uuid.uuid4().hex[:8]}"


def _attempt(provider, order_id, amount, key):
    return provider.charge(order_id=order_id, amount=amount, currency=settings()["currency"],
                           idempotency_key=key)


def charge(provider, order_id, amount, ledger=None):
    ledger = ledger or Ledger(settings()["ledger_path"])
    attempts = settings()["max_attempts"]
    last = None
    for attempt in range(1, attempts + 1):
        key = _idempotency_key(order_id)
        try:
            result = _attempt(provider, order_id, amount, key)
        except ProviderTimeout as exc:
            last = exc
            continue
        ledger.append({"order_id": order_id, "amount": amount, "attempt": attempt, "key": key,
                       "provider_id": result.get("id")})
        return result
    raise last
