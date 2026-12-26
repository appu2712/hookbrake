"""HB-04: a canary credential through every surface, and the surfaces it must not reach.

One canary token is planted in a tool output and in a command line, the surfaces are driven for real, and
then the token is looked for in what each surface produced and in every file HookBrake wrote. The point is
not that one path redacts: it is that no path is missed, and that the ones that are not protected are
named in docs/audit/secret-data-path.md rather than assumed.

A leak here fails with the surface's name, so a new surface that forgets to redact cannot hide inside a
passing suite.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import pytest

from hookbrake import cli
from hookbrake.owneronly import is_owner_only

SRC = str(Path(__file__).resolve().parent.parent / "src")
TOKEN = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3h2"
REDACTED = "<REDACTED:GITHUB_PAT:"


def _payload() -> str:
    """An output big enough to be compacted, with the token near the end."""
    head = "".join(f"tests/test_mod.py::{i} FAILED\n" for i in range(400))
    return head + f"export GITHUB_TOKEN={TOKEN}\n" + "".join(f"line {i}\n" for i in range(200))


def _run_hook(home: Path, output: str) -> tuple[str, str]:
    event = {"hook_event_name": "PostToolUse", "session_id": "s-canary", "tool_name": "Bash",
             "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": output, "exitCode": 1},
             "cwd": "."}
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}), \
            mock.patch.object(sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["hook"])
    assert code == 0
    return out.getvalue(), err.getvalue()


def _run_wrapper(home: Path, output: str, mode: str) -> tuple[str, str]:
    """Run the payload through the wrapper with no shell between them.

    The payload holds quotes, apostrophes and newlines. Carrying it through `sh -c` needs POSIX quoting, and that
    is not portable: on Windows the same command died with "unexpected EOF while looking for matching ' quote".
    The payload travels through argv instead, which every platform passes through untouched, and the token is on
    the command line too, so that surface is still exercised.
    """
    payload_path = home.parent / f"payload-{mode}.txt"
    payload_path.write_text(output, encoding="utf-8")
    script = ("import pathlib, sys; "
              "sys.stdout.write(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')); sys.stdout.flush()")
    cmd = [sys.executable, "-c", script, str(payload_path), TOKEN]
    p = subprocess.run([sys.executable, "-c", "import sys; from hookbrake.cli import main; sys.exit(main())",
                        "wrap", "--"] + cmd,
                       capture_output=True, text=True, timeout=180,
                       env=dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home),
                                HOOKBRAKE_WRAP_MODE=mode, HOOKBRAKE_DIGEST_MIN_CHARS="0"))
    assert p.returncode == 0, p.stderr[-600:]
    return p.stdout, p.stderr


def _files_holding(home: Path, needle: str) -> list[str]:
    hits = []
    for path in sorted(home.rglob("*")):
        if not path.is_file():
            continue
        try:
            body = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if needle in body:
            hits.append(str(path.relative_to(home)))
    return hits


@pytest.fixture()
def surfaces(tmp_path):
    home = tmp_path / "hb"
    home.mkdir()
    output = _payload()
    observed = {}
    observed["hook stdout"], observed["hook stderr"] = _run_hook(home, output)
    for mode in ("hold", "stream"):
        observed[f"wrapper {mode} stdout"], observed[f"wrapper {mode} stderr"] = _run_wrapper(home, output, mode)
    return home, output, observed


def test_no_surface_emits_the_canary(surfaces):
    _home, _output, observed = surfaces
    for surface, text in observed.items():
        assert TOKEN not in text, f"{surface} carried the token into the model's context"


def test_no_file_hookbrake_writes_holds_the_canary(surfaces):
    home, _output, _observed = surfaces
    hits = _files_holding(home, TOKEN)
    assert hits == [], f"the token was written in plaintext to {hits}"


def test_the_canary_actually_flowed_through_the_redactor(surfaces):
    """Without this, the two assertions above could pass because nothing happened."""
    home, _output, observed = surfaces
    everything = "\n".join(observed.values())
    stored = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                       for p in home.rglob("*") if p.is_file())
    assert REDACTED in everything or REDACTED in stored, "nothing was redacted, so the canary never flowed"


def test_the_session_record_is_owner_only(surfaces):
    home, _output, _observed = surfaces
    path = home / "session-deliveries.json"
    assert path.exists(), "the delivery record was not written, so its mode was not tested"
    # Asked of the platform, not of the mode bits: on Windows `chmod` only toggles read-only and the guarantee
    # comes from the file's DACL, so a mode comparison would assert nothing there.
    assert is_owner_only(path), "the delivery record is readable by other users"


def test_a_retrieved_artifact_is_the_redacted_copy(surfaces, tmp_path):
    """The recovery route reads the stored artifact, so the stored artifact is the protected one."""
    home, _output, _observed = surfaces
    artifacts = list((home / "artifacts").glob("*.log")) if (home / "artifacts").exists() else []
    if not artifacts:
        pytest.skip("no artifact was written on this run")
    for path in artifacts:
        assert TOKEN not in path.read_text(encoding="utf-8", errors="replace"), f"{path} holds the token"


def test_an_mcp_tool_result_is_redacted(tmp_path):
    """Every MCP tool result passes through _text_result: the map is only true if this surface is covered."""
    from hookbrake import mcp_server

    payload = {"summary": f"read from the repo: export GITHUB_TOKEN={TOKEN}",
               "items": [{"path": "deploy.sh", "text": f"token={TOKEN}"}], "count": 1}
    res = mcp_server._text_result(payload, False, True)
    assert TOKEN not in json.dumps(res["structuredContent"]), "the structured payload carried the token"
    assert TOKEN not in res["content"][0]["text"], "the text copy carried the token"
    assert REDACTED in json.dumps(res["structuredContent"]), "nothing was redacted, so the test proves nothing"


def test_the_action_log_is_redacted(tmp_path):
    from hookbrake import actionlog

    assert actionlog.append(tmp_path, "s1", "Bash", f"export GITHUB_TOKEN={TOKEN}", "allow")
    body = actionlog.log_path(tmp_path).read_text(encoding="utf-8")
    assert TOKEN not in body, "the action log holds the token"
