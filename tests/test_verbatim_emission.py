"""A payload leaves the process exactly as it arrived.

On Windows `sys.stdout` is a text stream that translates every "\\n" to "\\r\\n" on write, so an 1,800-line payload left
1,800 characters longer than it arrived and every character count recorded beside it described the platform's line
endings rather than the payload. The tests here pin the boundary: bytes out are the bytes in, and no payload path may go
through a translating stream.
"""
from __future__ import annotations

import re
from pathlib import Path

from hookbrake import cli, execution

ROOT = Path(__file__).resolve().parents[1]


def test_a_payload_is_written_byte_for_byte(capsysbinary):
    payload = "line one\nline two\r\nline three\n"
    execution.emit_exact(payload)
    out = capsysbinary.readouterr().out
    assert out == payload.encode("utf-8"), "the emitted bytes must equal the payload's bytes, with no newline translation"


def test_a_payload_with_a_lot_of_lines_keeps_its_length(capsysbinary):
    payload = "".join("line %d\n" % i for i in range(1800))
    execution.emit_exact(payload)
    out = capsysbinary.readouterr().out
    assert len(out) == len(payload.encode("utf-8"))


def test_the_cli_payload_helper_uses_the_one_emitter(capsysbinary):
    cli.emit_payload("a\nb\n")
    assert capsysbinary.readouterr().out == b"a\nb\n"


def test_no_payload_path_writes_through_a_text_stream():
    """The guard: the only text-stream writes left are a replaced-stream fallback and a report line."""
    cli_source = (ROOT / "src" / "hookbrake" / "cli.py").read_text(encoding="utf-8")
    wrapper_source = (ROOT / "src" / "hookbrake" / "wrapper.py").read_text(encoding="utf-8")
    execution_source = (ROOT / "src" / "hookbrake" / "execution.py").read_text(encoding="utf-8")

    assert len(re.findall(r"sys\.stdout\.write\(", cli_source)) <= 1, "a CLI payload path writes through the text stream"
    assert len(re.findall(r"sys\.stdout\.write\(", wrapper_source)) <= 1, (
        "a wrapper payload path writes through the text stream")
    assert wrapper_source.count("execution.emit_exact(") >= 4, "the wrapper's payload writes should use the emitter"
    assert "def emit_exact(" in execution_source and "sys.stdout" in execution_source


def test_the_file_writers_do_not_translate_newlines():
    """A stored or exported payload is compared byte for byte, so its writer must not translate either."""
    for name, needle in (("cli.py", 'os.fdopen(fd, "w", encoding="utf-8")'),
                         ("latency.py", 'os.fdopen(fd_tmp, "w", encoding="utf-8")')):
        source = (ROOT / "src" / "hookbrake" / name).read_text(encoding="utf-8")
        assert needle not in source, f"{name} writes text with newline translation"
        assert needle.replace('"w", encoding="utf-8"', '"w", encoding="utf-8", newline=""') in source
