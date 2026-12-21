"""Every host we install a hook for, against the payload shape that host actually sends.

This file exists because of a real outage: 0.5.5's antigravity mapper blanked the command on the Agent Plugins
payload, the event became unjudgeable, unjudgeable denies, and every Antigravity tool call was blocked. The suite
missed it for a whole release because exactly one test happened to cover that host's other shape. The shapes live in
tests/attack_corpus/host_shapes.json, next to the command corpus, so adding a host means adding rows rather than
writing another test.

Three assertions per row: the parser keeps the tool name and the command, the hook entry point does not answer
`unreadable-payload`, and every harness the enum knows about has at least one row. The last one is what makes this
file grow when a host is added instead of quietly covering the hosts someone remembered.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from hookbrake import cli  # noqa: E402
from hookbrake.adapters import HarnessType, parse_hook_event  # noqa: E402

SHAPES = json.loads((HERE / "attack_corpus" / "host_shapes.json").read_text(encoding="utf-8"))["shapes"]


def _hook(payload, hint):
    """Run the real hook entry point the installer wires, exactly as the host would."""
    home = tempfile.mkdtemp(prefix="hb-shapes-")
    env = {"HOOKBRAKE_HOME": home, "HOOKBRAKE_DISABLE": ""}
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
            mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
        code = cli.main(["hook", "--harness", hint])
    return code, out.getvalue(), err.getvalue()


class HostShapeTests(unittest.TestCase):
    def test_every_harness_has_a_row(self):
        covered = {row["host"] for row in SHAPES}
        known = {h.value for h in HarnessType}
        self.assertEqual(known - covered, set(),
                         f"no payload shape for {sorted(known - covered)}: a host with no row is a host nobody tested")

    def test_the_parser_keeps_the_tool_and_the_command(self):
        for row in SHAPES:
            with self.subTest(host=row["host"], note=row["note"]):
                ev = parse_hook_event(json.dumps(row["payload"]), row["hint"])
                self.assertEqual(ev.tool_name, row["expect_tool"])
                if row["expect_command"] is not None:
                    self.assertEqual(ev.tool_input.get("command", ev.tool_input.get("CommandLine")),
                                     row["expect_command"])

    def test_no_host_answers_unreadable_payload(self):
        """A shape in this file that the hook cannot judge denies every call from that host."""
        for row in SHAPES:
            with self.subTest(host=row["host"], note=row["note"]):
                code, out, err = _hook(row["payload"], row["hint"])
                self.assertNotIn("unreadable-payload", out + err,
                                 f"{row['host']} ({row['note']}) is unjudgeable: the hook would block every call")
                self.assertIn(code, (0, 2))


if __name__ == "__main__":
    unittest.main()
