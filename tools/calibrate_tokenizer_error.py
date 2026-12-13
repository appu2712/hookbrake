#!/usr/bin/env python3
"""Measure the token estimator against an exact tokenizer over the calibration corpus.

Standard library only: with no exact counter for the requested model this prints that the error is unmeasured and
exits non-zero. It never substitutes one provider's encoding for another's, and it never reports a zero error it did
not measure.

    python3 tools/calibrate_tokenizer_error.py --model gpt-4o
    python3 tools/calibrate_tokenizer_error.py --model gpt-4o --side heldout --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import calibration  # noqa: E402
from hookbrake.tokenizers import provider_for  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Measure token-estimator error against an exact local tokenizer.")
    ap.add_argument("--model", required=True, help="model name the counter is resolved for")
    ap.add_argument("--side", choices=("calibration", "heldout", "all"), default="all",
                    help="which split to measure (default: both, reported together)")
    ap.add_argument("--json", action="store_true", help="machine-readable report")
    args = ap.parse_args(argv)

    provider = provider_for(args.model)
    if not (provider.available and provider.exact and provider.counter is not None):
        ident = calibration.provider_identity(args.model)
        sys.stderr.write(
            f"No exact counter for {args.model!r} ({provider.reason}).\n"
            f"Identity: {json.dumps(ident, sort_keys=True)}\n"
            "Error is unmeasured for this model, not zero. Install the optional tokenizer package for its family, or "
            "pass a model whose family has a local encoding.\n")
        return 2

    samples = calibration.corpus()
    cal, held = calibration.split(samples)
    chosen = {"calibration": cal, "heldout": held, "all": samples}[args.side]
    report = calibration.measure(provider.counter, chosen, identity=calibration.provider_identity(args.model))
    if args.json:
        payload = report.to_dict()
        payload["side"] = args.side
        payload["corpus_total"] = len(samples)
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(calibration.format_report(report, side=args.side))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
