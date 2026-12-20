#!/usr/bin/env python3
"""Run one benchmark arm, or one task family, with the pinned starting states.

    python3 tools/run_bench.py --list
    python3 tools/run_bench.py --plan --repeats 3
    python3 tools/run_bench.py --arm native --family testing --repeats 1
    python3 tools/run_bench.py --arm hookbrake --all-families --json

The figures this prints are local: characters emitted and a character-derived token estimate. Provider usage stays
None, because nothing here talks to a provider. A session-level token or cost claim needs a live host and is not made
here.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import bench_tasks, harness  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402


def _config_for(settings: harness.ArmSettings) -> HookBrakeConfig:
    """A fresh default config with only the arm's switched features changed.

    Built from HookBrakeConfig() rather than load_config() so a developer's own ~/.hookbrake/config.toml cannot leak
    into one arm and not another.
    """
    cfg = HookBrakeConfig()
    for field_name, value in settings.config_overrides.items():
        setattr(cfg, field_name, value)
    return cfg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run a benchmark arm over the pinned task set.")
    ap.add_argument("--list", action="store_true", help="list arms, families and tasks")
    ap.add_argument("--plan", action="store_true", help="print the first-run plan as JSON")
    ap.add_argument("--arm", action="append", default=[], help="arm name (repeatable); default: every arm")
    ap.add_argument("--family", action="append", default=[], help="task family (repeatable)")
    ap.add_argument("--all-families", action="store_true", help="every family, negative controls included")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.list:
        print("arms:", ", ".join(harness.ARMS))
        print("families:", ", ".join(bench_tasks.FAMILIES))
        print("negative controls:", ", ".join(harness.NEGATIVE_CONTROLS))
        print("tasks:", ", ".join(t.name for t in bench_tasks.TASKS))
        return 0
    if args.plan:
        print(json.dumps(bench_tasks.first_run_plan(repeats=args.repeats), indent=2))
        return 0

    families = list(bench_tasks.FAMILIES) if (args.all_families or not args.family) else args.family
    unknown = [f for f in families if f not in bench_tasks.FAMILIES]
    if unknown:
        sys.stderr.write(f"unknown family: {', '.join(unknown)}\n")
        return 2
    tasks = [t for f in families for t in bench_tasks.tasks_for(f)]
    if not tasks:
        sys.stderr.write("no tasks selected\n")
        return 2
    results = []
    for arm in harness.arm_plan(args.arm or None):
        settings = harness.settings_for_arm(str(arm["name"]))
        config = _config_for(settings)
        for round_index in range(max(1, args.repeats)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for task in tasks:
                    bench_tasks.materialise(task, root)
                res = harness.run_arm([harness.Task(name=t.name, command=list(t.command), expect_exit=t.expect_exit,
                                                    expect_substring=t.expect_substring,
                                                    family=bench_tasks.family_of(t)) for t in tasks],
                                      arm=str(arm["name"]), wrap=settings.wrap, cwd=str(root),
                                      compact=settings.compact, redact=settings.redact, config=config,
                                      session_prefix=f"bench-{arm['name']}-{round_index}")
            results.append({"arm": arm["name"], "round": round_index, "tasks": res.tasks,
                            "settings": {"wrap": settings.wrap, "compact": settings.compact,
                                         "redact": settings.redact,
                                         "config_overrides": dict(settings.config_overrides),
                                         "always_on": list(settings.always_on),
                                         "unwired": list(settings.unwired)},
                            "succeeded": res.succeeded, "failed": res.failed,
                            "chars_emitted": res.chars_emitted,
                            "tokens_emitted_local_estimate": round(res.tokens_emitted, 1),
                            "tokens_per_successful_task_local_estimate":
                                None if res.tokens_per_successful_task is None
                                else round(res.tokens_per_successful_task, 1),
                            "provider_usage_tokens": res.provider_usage_tokens,
                            "notes": res.notes})
    if args.json:
        print(json.dumps({"families": families, "results": results,
                          "note": "local character counts only; no provider usage was measured"}, indent=2))
    else:
        for row in results:
            s = row["settings"]
            print(f"{row['arm']:<24} round {row['round']} tasks {row['tasks']} ok {row['succeeded']} "
                  f"failed {row['failed']} chars {row['chars_emitted']} "
                  f"local tokens/task {row['tokens_per_successful_task_local_estimate']} "
                  f"provider_usage {row['provider_usage_tokens']} "
                  f"wrap={s['wrap']} compact={s['compact']} redact={s['redact']} "
                  f"config={s['config_overrides'] or '{}'} always_on={s['always_on'] or '()'} "
                  f"unwired={s['unwired'] or '()'}")
        print("local estimates only: no provider usage was measured, so no session-level saving is claimed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
