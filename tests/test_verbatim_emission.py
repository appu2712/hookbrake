"""A payload leaves the process exactly as it arrived.

On Windows `sys.stdout` is a text stream that translates every "\\n" to "\\r\\n" on write, so an 1,800-line payload left
1,800 characters longer than it arrived and every recorded saving was measured against that inflated number. The tests
here pin the boundary: bytes out are the bytes in, and no payload path may go through a translating stream.
"""
from __future__ import annotations

import re
from pathlib import Path

from hookbrake import cli

ROOT = Path(__file__).resolve().parents[1]


def test_a_payload_is_written_byte_for_byte(capsysbinary):
    payload = "line one\nline two\r\nline three\n"
    cli.emit_payload(payload)
    out = capsysbinary.readouterr().out
    assert out == payload.encode("utf-8"), "the emitted bytes must equal the payload's bytes, with no newline translation"
    assert b"\r\n" not in out.replace(b"line two\r\n", b""), "no newline was invented on the way out"


def test_a_payload_with_a_lot_of_lines_keeps_its_length(capsysbinary):
    payload = "".join("line %d\n" % i for i in range(1800))
    cli.emit_payload(payload)
    out = capsysbinary.readouterr().out
    assert len(out) == len(payload.encode("utf-8"))


def test_no_payload_path_writes_through_a_text_stream():
    """The guard: the only `sys.stdout.write` in the CLI is the fallback inside `emit_payload` itself."""
    source = (ROOT / "src" / "hookbrake" / "cli.py").read_text()
    writes = [m.start() for m in re.finditer(r"sys\.stdout\.write\(", source)]
    assert len(writes) <= 2, "a payload path is writing through the text stream again"
    helper = source.split("def emit_payload")[1].split("def main(")[0]
    assert "sys.stdout.write(" in helper


def test_the_file_writers_do_not_translate_newlines():
    """A stored or exported payload is compared byte for byte, so its writer must not translate either."""
    for name, needle in (("cli.py", 'os.fdopen(fd, "w", encoding="utf-8")'),
                         ("latency.py", 'os.fdopen(fd_tmp, "w", encoding="utf-8")')):
        source = (ROOT / "src" / "hookbrake" / name).read_text()
        assert needle not in source, f"{name} writes text with newline translation"
        assert needle.replace('"w", encoding="utf-8"', '"w", encoding="utf-8", newline=""') in source
