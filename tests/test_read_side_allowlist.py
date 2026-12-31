"""The read side: a read of a log is compacted like any bulk output; a read of source is not touched.

Before this, every read was classified "never" and passed through byte-identical, so the biggest thing an agent reads
in a session - the tail of a log, a captured output file - was also the thing HookBrake could not touch. The allowlist
is by file name only: content is never sniffed to decide whether to elide, because a decision that changes with the
file's content cannot be stated in one line of docs.
"""
from __future__ import annotations

import os

import pytest

from hookbrake import wrapper
from hookbrake.compactor import DEFAULT_READ_COMPACT_GLOBS, command_compaction_class, read_compact_globs

LOG_BODY = "\n".join(
    f"2026-12-31T18:{i % 60:02d}:00Z INFO worker {i} handled job payload size={i * 7} status=ok" for i in range(900))
PY_SOURCE = "\n".join(f"def function_{i}(value):\n    return value + {i}" for i in range(400))


def _home(tmp_path, monkeypatch, cfg: str = ""):
    home = tmp_path / "hb"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    monkeypatch.delenv("HOOKBRAKE_DB", raising=False)
    monkeypatch.chdir(tmp_path)
    (home / "config.toml").write_text(cfg)
    return home


class _Cfg:
    def __init__(self, globs=()):
        self.read_compact_globs = list(globs)


# --- the rule itself ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cmd", [
    "cat build.log",
    "tail -n 200 server.log",
    "head -100 out.txt",
    "grep -n 'error' build.log",
    "rg timeout capture.out",
    "sed -n '1,400p' out.txt",
    "cat BUILD",                      # extensionless: a program's own log
])
def test_a_read_of_an_allowlisted_name_is_digestible(cmd):
    assert command_compaction_class(cmd) == "bulk"


@pytest.mark.parametrize("cmd", [
    "cat src/main.py",
    "head -50 notes.md",
    "sed -n '1,20p' app.py",
    "grep -n error src/app.py",
    "git diff HEAD~1",
    "cat",                            # no file operand: cannot be told apart, so treat as content
    "cat config.json",
])
def test_a_read_of_anything_else_passes_through(cmd):
    assert command_compaction_class(cmd) == "never"


def test_the_configured_globs_add_to_the_built_in_list():
    assert read_compact_globs(_Cfg(["*.ndjson"])) == tuple(DEFAULT_READ_COMPACT_GLOBS) + ("*.ndjson",)
    assert command_compaction_class("cat events.ndjson", read_compact_globs(_Cfg(["*.ndjson"]))) == "bulk"
    assert command_compaction_class("cat events.ndjson") == "never"
    # The built-in names keep working when the configuration adds one.
    assert command_compaction_class("cat build.log", read_compact_globs(_Cfg(["*.ndjson"]))) == "bulk"


def test_a_pipeline_over_an_allowlisted_log_is_digestible():
    assert command_compaction_class("cat build.log | grep -c ERROR") == "bulk"
    assert command_compaction_class("cat src/app.py | grep -c ERROR") == "never"


# --- end to end through the wrapper ------------------------------------------------------------------------------

@pytest.mark.skipif(os.name == "nt", reason="the wrapper's own read path is driven with a POSIX reader here")
def test_reading_a_log_is_compacted_and_keeps_a_handle(tmp_path, monkeypatch, capfd):
    _home(tmp_path, monkeypatch, "digest_min_chars=0\n")
    log = tmp_path / "build.log"
    log.write_text(LOG_BODY, encoding="utf-8")
    assert wrapper.run_wrapped_command(["cat", str(log)], cwd=str(tmp_path)) == 0
    out = capfd.readouterr().out
    assert len(out) < len(LOG_BODY), "a read of an allowlisted log must be compacted"
    assert "hookbrake retrieve hb-" in out, "the compacted read must name its handle"
    artifacts = tmp_path / "hb" / "artifacts"
    assert list(artifacts.glob("*.log")), "the full read must be saved"


@pytest.mark.skipif(os.name == "nt", reason="the wrapper's own read path is driven with a POSIX reader here")
def test_reading_source_is_passed_through_byte_identical(tmp_path, monkeypatch, capfd):
    _home(tmp_path, monkeypatch, "digest_min_chars=0\n")
    src = tmp_path / "module.py"
    src.write_text(PY_SOURCE, encoding="utf-8")
    assert wrapper.run_wrapped_command(["cat", str(src)], cwd=str(tmp_path)) == 0
    assert capfd.readouterr().out.replace("\r\n", "\n") == PY_SOURCE
