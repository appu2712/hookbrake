"""Measure the heuristic token estimate against an exact local tokenizer, per content class.

Run with the optional extra installed: `pip install "hookbrake[tokenizers]"`. The output is what the register quotes:
median absolute error, worst case, and which class is worst. A single averaged percentage hides the class that
matters, which is why this reports per class.

tiktoken downloads its encoding file (about 3.6 MB for o200k_base) from OpenAI's public blob storage on first use and
caches it locally; nothing else leaves the machine.
"""
from __future__ import annotations

import glob
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import tokenizers as tk  # noqa: E402
from hookbrake.tokens import content_class, estimate  # noqa: E402


def samples() -> dict:
    out = {name: [text] for name, text in tk.FIXTURES.items()}
    for path in sorted(glob.glob(str(Path(__file__).resolve().parents[1] / "src" / "hookbrake" / "*.py")))[:6]:
        out.setdefault("source_code", []).append(Path(path).read_text(encoding="utf-8"))
    out.setdefault("structured", []).append(
        json.dumps({"rows": [{"id": i, "price": 1.5000} for i in range(200)]}, indent=2))
    out.setdefault("structured", []).append(
        "".join("tests/test_mod.py::%d FAILED\nE   assert %d == %d\n" % (i, i, i + 1) for i in range(200)))
    out.setdefault("unicode", []).append("Größe: 42, café, naïve résumé, Ærøskøbing - quoted text\n" * 30)
    out.setdefault("cjk", []).append("日本語のテキストです。中文测试文本。한국어 텍스트입니다.\n" * 30)
    out.setdefault("emoji", []).append("deploy 🚀🔥✅👩‍💻🧪🧑‍🔧 failed ❌\n" * 30)
    return out


def main() -> int:
    model = sys.argv[1] if len(sys.argv) > 1 else "gpt-4o"
    rows = []
    for cls, texts in samples().items():
        for text in texts:
            exact = tk.count_exact(text, model)
            if exact is None:
                print("no exact counter for %s; install the optional extra: pip install 'hookbrake[tokenizers]'" % model)
                return 1
            heuristic = estimate(text).expected
            rows.append((cls, heuristic, exact, (heuristic - exact) / exact if exact else 0.0, content_class(text)))

    print("%-12s %10s %8s %9s %s" % ("class", "heuristic", "exact", "error", "content_class"))
    for cls, h, e, err, cc in sorted(rows):
        print("%-12s %10d %8d %+8.1f%%  %s" % (cls, h, e, err * 100, cc))
    errs = [abs(r[3]) for r in rows]
    by_class: dict = {}
    for cls, _h, _e, err, _cc in rows:
        by_class.setdefault(cls, []).append(abs(err))
    print("\nmedian absolute error %.1f%%, worst %.1f%%, n=%d" % (
        statistics.median(errs) * 100, max(errs) * 100, len(rows)))
    print("per-class median: " + ", ".join(
        "%s %.1f%%" % (k, statistics.median(v) * 100) for k, v in sorted(by_class.items())))
    print("worst class: %s" % max(by_class.items(), key=lambda kv: statistics.median(kv[1]))[0])
    print("signed range: %+.1f%% to %+.1f%%" % (min(r[3] for r in rows) * 100, max(r[3] for r in rows) * 100))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
