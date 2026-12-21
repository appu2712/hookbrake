"""What the firewall reads must be a command the parser accepts, on any platform.

The wrapper runs the child from argv with no shell, so it has to hand the firewall a command line that names the same
arguments. Two joiners failed at that in different ways: joining with spaces dropped the quoting (`python -c
open(x).write(y)` arrived as bare parentheses and was refused as unreadable), and Windows' list2cmdline quotes only when
a space is present, so `print('hello')` arrived unquoted.

`shlex.join` is not platform-dependent, so the property is testable on Linux even though the bug it fixed was seen on
Windows: whatever the argv, the string the firewall gets parses, and the words it parses into are the argv.
"""
from __future__ import annotations

import unittest

from hookbrake.syntax.parse import Command, parse_posix, walk
from hookbrake.wrapper import command_line_for_firewall

CASES = [
    ["python", "-c", "print('hello')"],                      # no spaces, but parentheses and quotes
    ["cat", "/tmp/my file.txt"],                             # a path with a space
    ["python", "-c", "open(x).write(y)"],                    # a parenthesised argument, no quotes at all
    ["python", "-c", 'print("it\'s")'],                      # a double-quoted string containing a single quote
    ["sh", "-c", "echo $HOME && ls -la"],                    # a shell payload that must stay one argument
    ["grep", "-n", "a b", "src/x.py"],                       # two ordinary words and a spaced pattern
]


class TestTheFirewallSeesAParseableCommand(unittest.TestCase):
    def test_every_argv_parses(self):
        for argv in CASES:
            with self.subTest(argv=argv):
                line = command_line_for_firewall(argv)
                tree = parse_posix(line)
                self.assertIsNotNone(tree, f"the parser rejected {line!r}")

    def test_the_words_are_the_argv(self):
        for argv in CASES:
            with self.subTest(argv=argv):
                line = command_line_for_firewall(argv)
                tree = parse_posix(line)
                commands = [n for n in walk(tree) if isinstance(n, Command)]
                self.assertTrue(commands, f"no command in {line!r}")
                words = [getattr(w, "value", None) or getattr(w, "raw", "") for w in commands[0].words]
                self.assertEqual(words, argv, f"{line!r} parsed as {words!r}")

    def test_a_bare_parenthesised_argument_is_not_read_as_a_subshell(self):
        # The Windows bug: unquoted parentheses made the command look like a substitution to the reader.
        line = command_line_for_firewall(["python", "-c", "open(x).write(y)"])
        self.assertIn("'open(x).write(y)'", line)
