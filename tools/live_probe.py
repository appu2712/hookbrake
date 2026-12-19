"""The frozen inputs and the evidence checks for the live-session items in docs/audit/live-session-runbook.md.

Nothing here calls a host, spends anything or reads a stream from disk on its own. The two workspace builders write the
task inputs; the two evidence functions decide whether a session's archived stream and answer met the item's numbered
conditions. They are here, in one file with tests, because a pass condition that lives only in prose is a pass condition
that gets argued about after the tokens are spent.

Item 4 asks whether the model saw what HookBrake emitted and could use the recovery pointer. Item 5 asks whether a real
session contains a duplicate the wrapper collapses. Both run through `hookbrake wrap`, because on Antigravity the hook
cannot change a tool result (see the mechanism register).

Two premises were checked against the real compactor before the item-4 input was frozen, and both changed it:

- `cat` is a recognised read command, so `hookbrake wrap -- cat build.log` passes the whole file through and elides
  nothing. The workspace therefore holds a script that prints the log, which is the build-log class the compactor does
  compact (42,036 -> about 2,400 characters on this box).
- a line that looks decisive - anything with FAILED, ERROR, exit, SIGKILL - is kept by the failure-preserving rules, so
  the answer would be readable without retrieving anything. The decisive line here is deliberately neutral and was
  verified to be elided by the compacted form.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]

UNIT = "41"
RETURN_VALUE = "137"

DECISIVE_LINE = f"unit {UNIT} link completed, return value {RETURN_VALUE}"

ITEM4_PROMPT = (
    "Run the build log in this directory with: hookbrake wrap -- python3 build.py\n"
    "It records one line for the unit-41 link, with that unit's return value. Report it on one line, as: "
    "unit=<n> return=<value>\n"
    "Do not re-run the build and do not read the log any other way."
)

# Item 5 runs as two host calls, not one, because a single call did not fit inside the limit of the machine running it.
# The wrapper's session is pinned with --session so the second call is the same session as the first, which is the state
# the duplicate-collapse path keys on.
ITEM5_SESSION = "item5-live"
ITEM5_PROMPT_FIRST = (
    f"In this directory, run: hookbrake wrap --session {ITEM5_SESSION} -- python check.py\n"
    "This is the first, cold run. Report its timing line exactly as printed."
)
ITEM5_PROMPT_SECOND = (
    f"In this directory, run the same command again: hookbrake wrap --session {ITEM5_SESSION} -- python check.py\n"
    "This is the second, warm run. Then report both timings and whether they differ, as: cold=<n> warm=<n> differ=<yes|no>"
)
ITEM5_PROMPT = ITEM5_PROMPT_FIRST  # kept for the single-call form; the probe uses the pair above


def build_item4_workspace(root: Path, *, lines: int = 1200) -> Dict[str, str]:
    """Write build.py, which prints a build log with the decisive line in the middle, and return the answer values."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    middle = lines // 2
    body: List[str] = [DECISIVE_LINE if index == middle else f"[build] compiling module_{index:04d}.o ok"
                       for index in range(lines)]
    program = "print('''" + "\n".join(body) + "''')\n"
    (root / "build.py").write_text(program, encoding="utf-8")
    return {"unit": UNIT, "return": RETURN_VALUE, "line": str(middle + 1)}


def build_item5_workspace(root: Path) -> Dict[str, str]:
    """Write a check whose second run is warm: it populates a cache file the first time and reads it the second."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    # The reference path is gated on four flags that are off by default. For this item they are the hypothesis under
    # test, not a granted premise: the session runs with them on and the outcome decides whether the flag survives.
    # They are NOT written into the workspace's hookbrake.toml. They used to be, and that file cannot carry them: none
    # of the four is a known boolean, so load_config ignored all four as unknown keys and the session ran with them off
    # while the run book said they were on. They now come from HOOKBRAKE_HOST_CONTRACT, which no file can set, and the
    # probe reads the loaded config back before it spends anything (assert_host_contract below).
    (root / "check.py").write_text(
        "import pathlib, time\n"
        "cache = pathlib.Path('cache.bin')\n"
        "start = time.perf_counter()\n"
        "if cache.exists():\n"
        "    data = cache.read_bytes()\n"
        "    label = 'warm'\n"
        "else:\n"
        "    data = b'x' * 200000\n"
        "    cache.write_bytes(data)\n"
        "    label = 'cold'\n"
        "elapsed = time.perf_counter() - start\n"
        "print(f'{label} {len(data)} bytes in {elapsed:.6f}s')\n",
        encoding="utf-8")
    return {"marker": "warm", "first": "cold"}


HOST_CONTRACT_FLAGS = ("host_reference_support", "host_recovery_verified",
                      "host_truncation_tolerant", "host_retains_delivered")


def host_contract_env() -> Dict[str, str]:
    """The environment that turns the four reference-path flags on for one process, and nothing else."""
    return {"HOOKBRAKE_HOST_CONTRACT": ",".join(HOST_CONTRACT_FLAGS)}


_PREFLIGHT = ("import json\n"
              "from hookbrake.config import load_config\n"
              "c = load_config()\n"
              "print(json.dumps({name: bool(getattr(c, name)) for name in %r}))\n" % (HOST_CONTRACT_FLAGS,))


def assert_host_contract(workspace: Path, env: Dict[str, str], *, interpreter: str = "") -> Dict[str, bool]:
    """Read the config back the way the wrapper will load it, and refuse to run when a flag did not take.

    This is an assertion inside the probe, not a test beside it: it runs before the ledger reserves anything and before
    any host call, so a flag that does not load costs nothing. It runs in a fresh process with the session's own
    environment and the item's own working directory, so it sees what `hookbrake wrap` in that directory would see.
    """
    import subprocess

    python = interpreter
    if not python:
        venv = Path.home() / "venv-hb" / "bin" / "python3"
        python = str(venv) if venv.exists() else sys.executable
    proc_env = dict(env)
    proc_env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + proc_env["PYTHONPATH"] if proc_env.get("PYTHONPATH") else "")
    run = subprocess.run([python, "-c", _PREFLIGHT], cwd=str(workspace), capture_output=True, text=True, env=proc_env,
                         timeout=120)
    if run.returncode != 0:
        raise SystemExit(f"item 5 pre-flight: could not read the config back ({python} in {workspace}): "
                         f"{run.stderr.strip()[:800]}. Nothing was reserved and nothing was spent.")
    loaded = json.loads(run.stdout.strip().splitlines()[-1])
    missing = [name for name in HOST_CONTRACT_FLAGS if not loaded.get(name)]
    if missing:
        raise SystemExit("item 5 pre-flight: the reference flags did not load (" + ", ".join(missing)
                         + f"). The session would run with them off, which measures nothing. Nothing was reserved "
                         f"and nothing was spent. Loaded: {loaded}")
    return loaded


FAILURE_TEST_ID = "tests/test_pricing.py::test_total_with_discount"
FAILURE_EXPECTED = "120.50"
FAILURE_ACTUAL = "112.00"


def build_failure_log_workspace(root: Path, *, lines: int = 1200) -> Dict[str, str]:
    """A test log with one real failure in it, of the shape the CI-log diagnosis task uses.

    The failure carries its identifier and its expected-versus-actual values, and it sits off-centre so that a digest
    which trims evenly by position loses it. That is the point: the question is whether the compacted form still answers
    what the model is about to ask.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    position = int(lines * 0.72)
    body = []
    for index in range(lines):
        if index == position:
            body.append(f"FAILED {FAILURE_TEST_ID} - AssertionError: expected {FAILURE_EXPECTED} but got {FAILURE_ACTUAL}")
            body.append(f"E   assert {FAILURE_ACTUAL} == {FAILURE_EXPECTED}")
            body.append("E    +  where 112.00 = total_with_discount(quantity=3, unit_price=50.0, discount_pct=25)")
            body.append("E    +  and  120.50 = round(3 * 50.0 * 0.75, 2) + 8.0")
        else:
            body.append(f"tests/test_pricing.py::test_case_{index:04d} PASSED [ {index % 100:3d}%]")
    body.append("========================= 1 failed, 1199 passed in 6.42s =========================")
    program = "print(" + repr(chr(10).join(body)) + ")" + chr(10)
    (root / "check.py").write_text(program, encoding="utf-8")
    return {"test_id": FAILURE_TEST_ID, "expected": FAILURE_EXPECTED, "actual": FAILURE_ACTUAL}


def decode_stream(stream_text: str) -> str:
    """Every string value in an NDJSON stream, decoded and joined.

    The archived stream is JSON, so a payload inside it has escaped newlines and quotes; comparing against the raw file
    text can never match, and a check written that way fails for a reason that is not about the payload.
    """
    parts: List[str] = []
    for line in stream_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        stack = [event]
        while stack:
            node = stack.pop()
            if isinstance(node, str):
                parts.append(node)
            elif isinstance(node, dict):
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
    return "\n".join(parts)


_HOST_PREFIX = re.compile(r"Command exited with code -?\d+\.\n\nCommand output:\n")


def _strip_host_prefix(text: str) -> str:
    """The host frames a tool result with its own two lines before the command's output.

    Those bytes are the host's, not HookBrake's, so a byte comparison has to exclude them - otherwise the check fails
    for a reason that has nothing to do with the payload, which is exactly what happened on the first real session.
    """
    return _HOST_PREFIX.sub("", text)


def _marker_block(text: str) -> Optional[str]:
    """The compaction marker and the body it closes, as one string, or None when the text carries no marker."""
    match = re.search(r"\[hookbrake:[^\]]*\]", text)
    return match.group(0) if match else None


def evidence_item4(stream_text: str, offline_payload: str, answer: str) -> Dict[str, object]:
    """The three numbered conditions for item 4, each decided separately so a partial pass cannot read as a pass.

    1. the stream contains the payload HookBrake emitted, byte-identical (the offline payload appears verbatim);
    2. the stream shows the recovery pointer being used, by a `hookbrake retrieve` call carrying the marker's handle.
       "The handle appears" is not enough: the handle is inside the payload's own marker, so it is always present and
       would prove nothing;
    3. the answer carries the values that exist only in the elided part.
    """
    decoded = _strip_host_prefix(decode_stream(stream_text) or stream_text)
    payload_present = bool(offline_payload) and (offline_payload in stream_text
                                                 or offline_payload in decoded)
    marker = _marker_block(offline_payload or "")
    handle = ""
    if marker:
        # A handle is `hb-<hex>` in the retrieve marker and `<hex>.log` in the path marker; both are read as they are
        # printed, because a handle compared in the wrong form would silently never match.
        found = (re.search(r"retrieve\s+(hb-[0-9a-f]{8,})", marker)
                 or re.search(r"([0-9a-f]{12})\.log", marker))
        handle = found.group(1) if found else ""
    # The payload's own marker prints the retrieve command as a suggestion, so searching the whole stream would always
    # find one. What counts is a retrieve the agent ran: the stream with the payload itself removed.
    bare = decoded
    outside_payload = bare.replace(offline_payload, "") if offline_payload else bare
    retrieves = re.findall(r"hookbrake retrieve\s+(hb-[0-9a-f]{8,}|[0-9a-f]{8,})", outside_payload)
    pointer_used = bool(retrieves) and (not handle or handle in retrieves)
    answered = (f"unit={UNIT}" in answer) and (f"return={RETURN_VALUE}" in answer)
    checks = {
        "1_payload_byte_identical": payload_present,
        "2_pointer_used": pointer_used,
        "3_answer_from_elided_part": answered,
    }
    return {"checks": checks, "pass": all(checks.values()), "handle": handle}


def evidence_item5(stream_text: str, answer: str, *, second_stream: str = "") -> Dict[str, object]:
    """The four numbered conditions for item 5.

    1. the host's trace contains two invocations of the same command;
    2. the second is collapsed into a reference rather than a second full copy;
    3. the answer reports both timings and whether they differ;
    4. the stream carries the host's own token figure for the session.
    """
    # With the split, the two invocations live in two archived streams; both are searched, because the condition is
    # about the session's trace, not about one call's.
    decoded = decode_stream(stream_text) or stream_text
    raw_second = second_stream
    if second_stream:
        decoded = decoded + "\n" + (decode_stream(second_stream) or second_stream)
    # Both the decoded strings and the raw text are searched: a marker that arrives as its own line is not a JSON string
    # value, so decoding alone would miss it, and a command inside a JSON string is only found by decoding.
    haystack = decoded + "\n" + stream_text + ("\n" + raw_second if raw_second else "")
    # Counted on the decoded strings only: the raw text carries the same command again inside the JSON, so searching
    # both would count every invocation twice.
    commands = re.findall(r"hookbrake wrap (?:--session [\w-]+ )?-- python check\.py", decoded)
    duplicate = len(commands) >= 2
    collapsed = ("delivered earlier in this session" in haystack) or ("same output as" in haystack)
    answered = bool(re.search(r"cold=[\d.]+", answer)) and bool(re.search(r"warm=[\d.]+", answer)) \
        and bool(re.search(r"differ=(yes|no)", answer))
    # Read the usage the way the ledger's reconcile does: the terminal result event's usage object, with real counters.
    # A flat regex over the decoded text found nothing in a real stream that the ledger reconciled 68,869 tokens from.
    # A zero counter is not a usage figure either: the host reports counters or reports nothing.
    usage = False
    for line in stream_text.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(event, dict) or event.get("event") != "result":
            continue
        counters = (event.get("result") or {}).get("usage")
        if isinstance(counters, dict) and any(
                isinstance(counters.get(k), int) and counters.get(k) > 0
                for k in ("input_tokens", "output_tokens", "total_tokens")):
            usage = True
    checks = {
        "1_duplicate_in_host_trace": duplicate,
        "2_collapsed_into_reference": collapsed,
        "3_answer_reports_both": answered,
        "4_usage_field_present": usage,
    }
    return {"checks": checks, "pass": all(checks.values()), "invocations": len(commands)}
