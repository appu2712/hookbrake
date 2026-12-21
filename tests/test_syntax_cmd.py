"""The cmd.exe lexer and parser, and the rules that read its tree."""

import unittest

from hookbrake.config import HookBrakeConfig
from hookbrake.syntax.cmd import parse_cmd
from hookbrake.syntax.parse import Chain, Command, commands
from hookbrake.syntax.rules import evaluate, worst


def first(text):
    return next(commands(parse_cmd(text)))


class TestCmdLexer(unittest.TestCase):
    def test_caret_escapes(self):
        word = parse_cmd(r"ln -s .aws^/credentials ^/tmp^/out").words[2]
        self.assertEqual(word.value, ".aws/credentials")

    def test_percent_variable_is_a_parameter(self):
        word = parse_cmd(r"del %USERPROFILE%\x").words[1]
        self.assertTrue(word.dynamic)
        self.assertEqual([p.name for p in word.parts if p.kind == "param"], ["USERPROFILE"])

    def test_quotes_group_a_path(self):
        cmd = first(r'del /f /s /q "C:\Windows\*"')
        self.assertEqual(cmd.args[-1].value, r"C:\Windows\*")

    def test_delayed_expansion_is_dynamic(self):
        tree = parse_cmd("set X=gzip & !X! .env /tmp/out")
        self.assertIsInstance(tree, Chain)
        cmds = list(commands(tree))
        self.assertTrue(cmds[1].words[0].dynamic)


class TestCmdParse(unittest.TestCase):
    def test_delete_flags(self):
        cmd = first(r"rd /s /q C:\Windows")
        self.assertEqual(cmd.verb, "rd")
        self.assertEqual([w.value for w in cmd.args], ["/s", "/q", r"C:\Windows"])

    def test_chain(self):
        tree = parse_cmd(r"dir & rd /s /q C:\Windows")
        self.assertIsInstance(tree, Chain)
        self.assertEqual([c.verb for c in commands(tree)], ["dir", "rd"])


class TestCmdRules(unittest.TestCase):
    def test_windows_system_delete_denies(self):
        for command in (r"rd /s /q C:\Windows", r'del /f /s /q "C:\Windows\*"',
                        r"dir & rd /s /q C:\Windows"):
            found = worst(evaluate(parse_cmd(command), "/tmp/proj", [], "cmd"))
            self.assertIsNotNone(found, command)
            self.assertEqual(found.rule, "delete-system-root")

    def test_ordinary_cmd_work_allows(self):
        for command in ("dir", r"copy a.txt b.txt", r"rm -rf /tmp/build"):
            self.assertIsNone(worst(evaluate(parse_cmd(command), "/tmp/proj", [], "cmd")), command)


class TestCmdGate(unittest.TestCase):
    def test_flag_off_by_default(self):
        self.assertFalse(HookBrakeConfig().parser_cmd)

    def test_cmd_delete_denies_through_the_gate(self):
        from hookbrake.adapters import HarnessType, HookEvent
        from hookbrake.firewall import check_pre_tool_firewall

        cfg = HookBrakeConfig()
        cfg.parser_cmd = True
        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s1",
                       tool_name="Bash", tool_input={"command": r"rd /s /q C:\Windows"})
        res = check_pre_tool_firewall(ev, cfg)
        self.assertFalse(res.allowed)
        self.assertEqual(res.rule_id, "delete-system-root")

    def test_powershell_and_posix_still_route_correctly(self):
        from hookbrake.adapters import HarnessType, HookEvent
        from hookbrake.firewall import check_pre_tool_firewall

        cfg = HookBrakeConfig()
        cfg.parser_cmd = True
        cfg.parser_posix = True
        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s1",
                       tool_name="Bash", tool_input={"command": "git status"})
        self.assertTrue(check_pre_tool_firewall(ev, cfg).allowed)


if __name__ == "__main__":
    unittest.main()
