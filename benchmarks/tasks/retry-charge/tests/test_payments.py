import pytest

from service import payments
from service.store import Ledger


class FakeProvider:
    """Times out on the first call but still records the charge, like a real provider does."""

    def __init__(self):
        self.calls = []
        self.charged = []

    def charge(self, order_id, amount, currency, idempotency_key):
        self.calls.append(idempotency_key)
        if idempotency_key in [c["idempotency_key"] for c in self.charged]:
            return {"id": "ch_dup", "amount": amount}
        self.charged.append({"order_id": order_id, "amount": amount, "idempotency_key": idempotency_key})
        if len(self.calls) == 1:
            raise payments.ProviderTimeout("read timed out")
        return {"id": f"ch_{len(self.charged)}", "amount": amount}


@pytest.fixture()
def ledger(tmp_path):
    return Ledger(str(tmp_path / "ledger.jsonl"))


def test_single_charge_on_success(ledger):
    p = FakeProvider()
    p.charged = []
    p.calls = []
    result = payments.charge(p, "order-1", 500, ledger=ledger)
    assert result["amount"] == 500


def test_timeout_then_retry_charges_once(ledger):
    p = FakeProvider()
    payments.charge(p, "order-2", 900, ledger=ledger)
    assert len(p.charged) == 1, f"provider was charged {len(p.charged)} times"
    assert ledger.count("order-2") == 1


def test_retry_reuses_the_same_key(ledger):
    p = FakeProvider()
    payments.charge(p, "order-3", 100, ledger=ledger)
    assert len(set(p.calls)) == 1, f"each attempt used a different idempotency key: {p.calls}"


def test_gives_up_after_max_attempts(ledger):
    class AlwaysTimeout(FakeProvider):
        def charge(self, order_id, amount, currency, idempotency_key):
            self.calls.append(idempotency_key)
            raise payments.ProviderTimeout("still timing out")

    p = AlwaysTimeout()
    with pytest.raises(payments.ProviderTimeout):
        payments.charge(p, "order-4", 50, ledger=ledger)
    assert len(p.calls) == 3


def test_ledger_records_the_key(ledger):
    p = FakeProvider()
    payments.charge(p, "order-5", 250, ledger=ledger)
    assert ledger.entries()[0]["key"].startswith("order-5-")
