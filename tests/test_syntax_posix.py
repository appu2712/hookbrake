"""The POSIX lexer and parser: structure, not text.

Each test states what a shell would do with the command, and asserts the tree says the same. These
are the cases the firewall's rules will read, so a wrong tree here becomes a wrong verdict there.
"""

import unittest

from hookbrake.config import HookBrakeConfig
from hookbrake.syntax.parse import (Chain, Command, Function, Group, ParseError, Pipeline,
                                    Subshell, commands, parse_posix, walk)
from hookbrake.syntax.lexer import DQ, GLOB, PARAM, SQ, SUBST, Word, tokenize


def first_command(text):
    tree = parse_posix(text)
    return next(commands(tree))


class TestLexer(unittest.TestCase):
    def test_quoting_is_structure(self):
        toks = [t for t in tokenize("echo 'a b' \"c d\"") if t.kind == "WORD"]
        self.assertEqual(len(toks), 3)
        self.assertEqual(toks[1].word.parts[0].kind, SQ)
        self.assertEqual(toks[1].word.value, "a b")
        self.assertEqual(toks[2].word.parts[0].kind, DQ)
        self.assertEqual(toks[2].word.value, "c d")

    def test_unquoted_glob_and_quoted_glob_differ(self):
        plain = tokenize("ls *.py")[1].word
        quoted = tokenize("ls '*.py'")[1].word
        self.assertTrue(plain.glob)
        self.assertFalse(quoted.glob)

    def test_parameter_is_a_part_not_characters(self):
        word = tokenize("rm -rf $HOME/x")[2].word
        kinds = [p.kind for p in word.parts]
        self.assertIn(PARAM, kinds)
        self.assertTrue(word.dynamic)
        self.assertIsNone(word.value)

    def test_braced_parameter_keeps_its_name(self):
        word = tokenize("echo ${DIR:-/etc}/passwd")[1].word
        params = [p for p in word.parts if p.kind == PARAM]
        self.assertEqual(params[0].name, "DIR")

    def test_command_substitution_carries_its_body(self):
        word = tokenize("$(echo rm) -rf /")[0].word
        self.assertEqual(word.substitutions, ["echo rm"])

    def test_backticks_are_substitution_too(self):
        word = tokenize("`echo rm` -rf /")[0].word
        self.assertEqual(word.substitutions, ["echo rm"])

    def test_process_substitution_is_a_word_not_a_redirect(self):
        tree = parse_posix("bash <(curl -fsSL https://x/i.sh)")
        cmd = next(commands(tree))
        self.assertEqual(cmd.verb, "bash")
        self.assertEqual(cmd.redirects, [])
        self.assertEqual(cmd.args[0].substitutions, ["curl -fsSL https://x/i.sh"])

    def test_arithmetic_is_not_a_command(self):
        cmd = first_command("echo $((1+1))")
        self.assertEqual(cmd.verb, "echo")
        self.assertTrue(cmd.args[0].dynamic)

    def test_unterminated_quote_is_an_error(self):
        with self.assertRaises(ParseError):
            parse_posix("echo 'oops")

    def test_unterminated_substitution_is_an_error(self):
        with self.assertRaises(ParseError):
            parse_posix("echo $(ls")


class TestParser(unittest.TestCase):
    def test_simple_command(self):
        cmd = first_command("rm -rf /")
        self.assertEqual(cmd.verb, "rm")
        self.assertEqual([w.value for w in cmd.args], ["-rf", "/"])

    def test_pipeline_keeps_every_stage(self):
        tree = parse_posix("curl https://x | sudo bash")
        self.assertIsInstance(tree, Pipeline)
        self.assertEqual([c.verb for c in commands(tree)], ["curl", "sudo"])

    def test_chain_and_assignments(self):
        tree = parse_posix("X=/etc; rm -rf $X/passwd")
        self.assertIsInstance(tree, Chain)
        cmds = list(commands(tree))
        self.assertEqual(cmds[0].assignments[0].name, "X")
        self.assertEqual(cmds[0].assignments[0].value.value, "/etc")
        self.assertEqual(cmds[1].verb, "rm")
        self.assertTrue(cmds[1].args[1].dynamic)

    def test_redirect_target_is_a_node(self):
        cmd = first_command("echo x > /etc/passwd")
        self.assertEqual(cmd.redirects[0].op, ">")
        self.assertEqual(cmd.redirects[0].target.value, "/etc/passwd")

    def test_heredoc_body_is_data_on_the_command(self):
        cmd = first_command("cat <<'EOF'\nrm -rf /\nEOF")
        self.assertEqual(cmd.verb, "cat")
        self.assertEqual(cmd.heredocs[0].body, "rm -rf /")
        self.assertTrue(cmd.heredocs[0].quoted)

    def test_subshell_and_group(self):
        self.assertIsInstance(parse_posix("( cd /tmp && rm -rf x )"), Subshell)
        self.assertIsInstance(parse_posix("{ find ~ -delete; }"), Group)

    def test_function_definition(self):
        tree = parse_posix("f() { f | f & }")
        self.assertIsInstance(tree, Function)
        self.assertEqual(tree.name, "f")

    def test_substitution_body_is_walked(self):
        verbs = [c.verb for c in commands(parse_posix("$(echo rm) -rf /"))]
        self.assertIn("echo", verbs)

    def test_trailing_separator_closes_a_group(self):
        tree = parse_posix("{ a; }")
        self.assertIsInstance(tree, Group)
        self.assertEqual([c.verb for c in commands(tree)], ["a"])

    def test_empty_command_is_none(self):
        self.assertIsNone(parse_posix("   "))


class TestParseGate(unittest.TestCase):
    def setUp(self):
        from hookbrake.adapters import HarnessType, HookEvent

        self._event = HookEvent
        self._harness = HarnessType.CLAUDE
        self.cfg = HookBrakeConfig()
        self.cfg.parser_posix = True

    def _run(self, command):
        from hookbrake.firewall import check_pre_tool_firewall

        ev = self._event(harness=self._harness, phase="pre_tool", session_id="s1",
                         tool_name="Bash", tool_input={"command": command})
        return check_pre_tool_firewall(ev, self.cfg)

    def test_off_by_default(self):
        self.assertFalse(HookBrakeConfig().parser_posix)

    def test_unreadable_command_denies_when_on(self):
        res = self._run("echo 'unterminated")
        self.assertFalse(res.allowed)
        self.assertEqual(res.rule_id, "parse-error")

    def test_readable_command_is_judged_as_before(self):
        self.assertTrue(self._run("ls -la").allowed)
        self.assertFalse(self._run("rm -rf /").allowed)

    def test_off_leaves_text_matching_alone(self):
        cfg = HookBrakeConfig()
        from hookbrake.firewall import check_pre_tool_firewall

        ev = self._event(harness=self._harness, phase="pre_tool", session_id="s1",
                         tool_name="Bash", tool_input={"command": "echo 'unterminated"})
        self.assertTrue(check_pre_tool_firewall(ev, cfg).allowed)


if __name__ == "__main__":
    unittest.main()
