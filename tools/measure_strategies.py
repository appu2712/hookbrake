"""Per-strategy local counts on a fixed corpus, so "this strategy is smaller" is not a claim about one payload.

    python tools/measure_strategies.py [--json]

Prints one row per candidate strategy: its preservation level, local characters, the exact local token count when a
tokenizer is installed, and the delta against the native baseline. These are local counts of a payload. They are not
provider tokens, not a session, and not a cost.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import diagnostics  # noqa: E402

CORPUS = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
FIXTURES = ["noisy_pytest_1fail59pass.txt", "build_gcc_interleaved_canary.txt"]


def _tokens(text: str):
    try:
        from hookbrake import tokens as t

        est = t.exact_estimate(text, "gpt-4o")
        return None if est is None else est.expected
    except Exception:
        return None


def rows():
    out = []
    for name in FIXTURES:
        path = CORPUS / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        base_tokens = _tokens(text)
        for strategy, payload in diagnostics.candidates(text):
            out.append({
                "fixture": name,
                "strategy": strategy,
                "preservation": "diagnostic-facts" if strategy != "native" else "byte-exact",
                "chars": len(payload),
                "chars_delta_vs_native": len(text) - len(payload),
                "exact_local_tokens": _tokens(payload),
                "token_delta_vs_native": (None if base_tokens is None or _tokens(payload) is None
                                          else base_tokens - _tokens(payload)),
            })
    return out


def main() -> int:
    data = rows()
    if "--json" in sys.argv:
        print(json.dumps(data, indent=2))
        return 0
    print(f"{'fixture':28} {'strategy':24} {'preservation':18} {'chars':>8} {'delta':>8} {'tokens':>8} {'tdelta':>8}")
    for r in data:
        print(f"{r['fixture'][:28]:28} {r['strategy'][:24]:24} {r['preservation']:18} {r['chars']:8,} "
              f"{r['chars_delta_vs_native']:8,} {str(r['exact_local_tokens']):>8} {str(r['token_delta_vs_native']):>8}")
    print("\nlocal characters and exact local tokens of a payload; not provider tokens, not a session, not a cost")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
