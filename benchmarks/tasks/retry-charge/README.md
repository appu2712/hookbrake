# checkout-service

Charges payments through a provider that occasionally times out. See `service/payments.py` for the retry
logic and `logs/checkout.log` for the incident log from the double-charge report.

Run the tests with `make test` or `python -m pytest -q`.
