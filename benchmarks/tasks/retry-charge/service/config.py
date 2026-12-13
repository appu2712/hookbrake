"""Service settings, read once at import."""
import os

PROVIDER_URL = os.environ.get("PROVIDER_URL", "https://payments.example.test/charge")
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "3"))
TIMEOUT_SECONDS = float(os.environ.get("TIMEOUT_SECONDS", "2.0"))
CURRENCY = "INR"
LEDGER_PATH = os.environ.get("LEDGER_PATH", "ledger.jsonl")


def settings():
    return {
        "provider_url": PROVIDER_URL,
        "max_attempts": MAX_ATTEMPTS,
        "timeout_seconds": TIMEOUT_SECONDS,
        "currency": CURRENCY,
        "ledger_path": LEDGER_PATH,
    }
