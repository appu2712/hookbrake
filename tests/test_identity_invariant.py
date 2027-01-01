"""Every path that can emit a digest either names every failure or emits the log unchanged.

Two identity holes were found by accident in one night: the hook path named 8 failures out of 1,200, and a log with no
pytest summary block left 40 of 60 failures unnamed because the id list only read summary lines. Both were one path
each. This is the property that covers the class, over a spread of logs and every path that can compact:

    for any log, and any path, the output names every failure the log contains, or the output is the log unchanged.

There is no third outcome. A digest that names some failures and not others cannot be acted on: the reader does not
know whether the unnamed ones matter, and has to fetch the whole log anyway.
"""
from __future__ import annotations

import io
import os
import re
import sqlite3
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import wrapper  # noqa: E402
from hookbrake.compactor import compact_output  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402


def _failure_ids(text: str):
    """Every failure the log names, from its summary block or, without one, from its section headers."""
    ids = [re.sub(r"^(?:FAILED|FAIL|ERROR|--- FAIL:|not ok)\s+", "", ln.strip()).split(" - ", 1)[0]
           for ln in text.splitlines() if re.match(r"^(?:FAILED|FAIL|ERROR|--- FAIL:|not ok)\s+\S", ln)]
    if ids:
        return sorted({i.split("::")[-1] for i in ids})
    return sorted({ln.strip("_ ").strip() for ln in text.splitlines()
                   if re.match(r"^_+ \S.* _+$", ln) and not re.match(r"^=+ ", ln)})


def _log(failures: int, *, summary: bool = True, long_ids: bool = False, nested: bool = False,
         passing: int = 3000) -> str:
    pad = "x" * 90 if long_ids else ""
    body = ["=== test session starts ==="]
    for i in range(failures):
        name = f"test_case_{i}{pad}"
        body += [f"____ {name} ____", f">       assert compute({i}) == {i + 1}", f"E       assert {i} == {i + 1}"]
        if nested:
            body += ["----- Captured stdout call -----", "=== FAILURES ===", "____ inner ____",
                     f"E   InnerOnly{i}", "=== 1 failed in 0s ==="]
        body += [f"tests/test_mod.py:{i}: AssertionError"]
    body.append(f"=== {failures} failed in 1.0s ===")
    if summary:
        body.append("=== short test summary info ===")
        body += [f"FAILED tests/test_mod.py::test_case_{i}{pad} - AssertionError: assert {i} == {i + 1}"
                 for i in range(failures)]
    head = "\n".join(f"tests/test_ok_{i}.py PASSED [{i % 100}%]" for i in range(passing))
    return head + "\n" + "\n".join(body) + "\n"


CASES = [
    pytest.param(_log(1), id="one-failure"),
    pytest.param(_log(3), id="three-failures"),
    pytest.param(_log(10), id="ten-failures"),
    pytest.param(_log(60), id="sixty-failures"),
    pytest.param(_log(60, summary=False), id="sixty-no-summary"),
    pytest.param(_log(40, long_ids=True), id="forty-long-ids"),
    pytest.param(_log(6, nested=True), id="six-nested-reports"),
    pytest.param(_log(400, passing=6000), id="four-hundred-failures"),
    pytest.param(_log(1500, passing=6000), id="fifteen-hundred-failures"),
]


def _assert_identity(raw: str, out: str, where: str) -> None:
    ids = _failure_ids(raw)
    assert ids, "the fixture must name failures, or this test proves nothing"
    missing = [i for i in ids if i not in out]
    if not missing:
        return
    assert out == raw, (f"{where}: {len(missing)} of {len(ids)} failures are unnamed and the log was not passed "
                        f"through unchanged (first missing: {missing[0]})")


@pytest.mark.parametrize("raw", CASES)
@pytest.mark.parametrize("shapes", (False, True))
def test_the_library_path_names_every_failure_or_changes_nothing(tmp_path, raw, shapes):
    r = compact_output(raw, threshold_chars=2500, artifacts_dir=tmp_path, shapes=shapes)
    _assert_identity(raw, r.text, f"compact_output(shapes={shapes})")


@pytest.mark.parametrize("raw", [CASES[3].values[0], CASES[4].values[0], CASES[5].values[0]])
@pytest.mark.parametrize("mode", ("hold", "stream"))
def test_the_wrapper_path_names_every_failure_or_changes_nothing(tmp_path, raw, mode):
    script = tmp_path / "emit.py"
    script.write_text("import sys, pathlib\n"
                      f"sys.stdout.buffer.write(pathlib.Path({str(tmp_path / 'log.txt')!r}).read_bytes())\n"
                      "sys.stdout.flush()\n")
    (tmp_path / "log.txt").write_text(raw)
    cfg = HookBrakeConfig(home_dir=tmp_path / "hb")
    cfg.compact_threshold_chars = 2500
    cfg.prefetch_definitions = False
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": mode}):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", io.StringIO()):
            wrapper.run_wrapped_command([sys.executable, str(script)], session_id="s", cwd=str(tmp_path),
                                        compact=True, config=cfg)
    _assert_identity(raw, out.getvalue(), f"wrapper mode={mode}")


@pytest.mark.parametrize("raw", [CASES[3].values[0], CASES[4].values[0], CASES[5].values[0]])
def test_the_hook_path_names_every_failure_or_changes_nothing(tmp_path, raw):
    """The path the first identity hole was found on: the replacement a host receives."""
    import json
    import subprocess

    import test_wiring_matrix as W

    home = W._home(tmp_path, "generic")
    proc = W._hook(home, "generic", W._post("generic", raw))
    assert proc.returncode == 0, (proc.returncode, proc.stderr[:400])
    payload = json.loads(proc.stdout)
    node = payload
    for key in W.REPLACEMENT_FIELD["generic"]:
        node = node.get(key, "") if isinstance(node, dict) else ""
    _assert_identity(raw, node or "", "hook path (generic replacement)")
