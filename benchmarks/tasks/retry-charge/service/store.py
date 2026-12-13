"""A tiny append-only ledger, so the tests can count what was actually charged."""
import json
import pathlib


class Ledger:
    def __init__(self, path="ledger.jsonl"):
        self.path = pathlib.Path(path)

    def append(self, entry):
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")

    def entries(self):
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def count(self, order_id):
        return len([e for e in self.entries() if e.get("order_id") == order_id])
