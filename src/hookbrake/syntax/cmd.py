"""A cmd.exe lexer and parser that produces the same tree as the other dialects.

cmd is small and its differences are exactly the ones a text matcher trips over:

* `^` escapes the next character, so `~^/.ssh^/id_rsa` names `~/.ssh/id_rsa`;
* `%VAR%` is a parameter, and `!VAR!` is one too when delayed expansion is on;
* `&`, `&&`, `||` separate commands, and a command may be `cmd /c "..."` with the whole thing
  quoted once more;
* quotes protect spaces but not `&` inside `cmd /c`.

The output is the shared Command/Pipeline/Chain tree, so every rule applies unchanged.
"""

from __future__ import annotations

import re
from typing import List, Optional

from .lexer import DQ, ESC, GLOB, LIT, PARAM, SQ, Part, Word
from .parse import Chain, Command, ParseError, Pipeline, Redirect

_OPS = ("&&", "||", "&", "|")


class CmdToken:
    __slots__ = ("kind", "text", "word", "position")

    def __init__(self, kind: str, text: str, word: Optional[Word] = None, position: int = 0):
        self.kind = kind
        self.text = text
        self.word = word
        self.position = position


class CmdLexer:
    def __init__(self, text: str):
        self.text = text
        self.i = 0
        self.n = len(text)

    def tokens(self) -> List[CmdToken]:
        out: List[CmdToken] = []
        while self.i < self.n:
            before = self.i
            c = self.text[self.i]
            if c == "\\" and self._continuation_length():
                # A backslash at the end of a line is a line continuation in the shell that wrote the payload, so it
                # is punctuation, not a path. Read as a word it became a delete operand of its own, which resolved to
                # the directory the command runs in and made an ordinary build clean-up look like a traversal.
                self.i += self._continuation_length()
                continue
            if c in " \t\r\n":
                self.i += 1
                continue
            start = self.i
            for op in _OPS:
                if self.text.startswith(op, self.i):
                    self.i += len(op)
                    out.append(CmdToken("OP", op, position=start))
                    break
            else:
                word = self._read_word()
                out.append(CmdToken("WORD", word.raw, word=word, position=start))
            if self.i == before:
                # A lexer that does not advance loops until the process runs out of memory. The PowerShell
                # lexer already refuses to make no progress; this one did not, and a redirect token did it.
                raise ParseError(f"no progress at character {before}", before)
        return out

    def _continuation_length(self) -> int:
        """Length of the line continuation starting here: 2 for `\\\n`, 3 for `\\\r\n`, else 0."""
        if self.text.startswith("\\\r\n", self.i):
            return 3
        if self.text.startswith("\\\n", self.i):
            return 2
        return 0

    def _read_word(self) -> Word:
        start = self.i
        parts: List[Part] = []
        buf: List[str] = []
        quoted = False

        def flush() -> None:
            if buf:
                parts.append(Part(SQ if quoted else LIT, "".join(buf)))
                buf.clear()

        while self.i < self.n:
            c = self.text[self.i]
            if not quoted and (c in " \t\r\n" or any(self.text.startswith(op, self.i) for op in _OPS)):
                break
            if not quoted and c == ">":
                # cmd.exe redirects with > and >>, and the target is the file the command writes. Read as part
                # of a word it was just text, so `echo x > C:\\Windows\\...\\hosts` named no write target
                # at all and no redirect rule could see it.
                if self.i == start:
                    self.i += 2 if self.text.startswith(">>", self.i) else 1
                break
            if c == '"':
                flush()
                quoted = not quoted
                self.i += 1
                continue
            if c == "^" and self.i + 1 < self.n:
                flush()
                parts.append(Part(ESC, self.text[self.i:self.i + 2]))
                self.i += 2
                continue
            if c == "%":
                end = self.text.find("%", self.i + 1)
                if end > self.i + 1:
                    flush()
                    parts.append(Part(PARAM, self.text[self.i:end + 1], name=self.text[self.i + 1:end]))
                    self.i = end + 1
                    continue
            if c == "!" and not quoted:
                end = self.text.find("!", self.i + 1)
                if end > self.i + 1:
                    flush()
                    parts.append(Part(PARAM, self.text[self.i:end + 1], name=self.text[self.i + 1:end]))
                    self.i = end + 1
                    continue
            if c in "*?" and not quoted:
                flush()
                parts.append(Part(GLOB, c))
                self.i += 1
                continue
            buf.append(c)
            self.i += 1
        flush()
        if not parts:
            parts.append(Part(LIT, self.text[start:self.i]))
        return Word(parts, self.text[start:self.i])


class CmdParser:
    def __init__(self, tokens: List[CmdToken]):
        self.toks = tokens
        self.i = 0

    def parse(self):
        if not self.toks:
            return None
        node = self._chain()
        if self.i < len(self.toks):
            tok = self.toks[self.i]
            raise ParseError(f"unexpected {tok.text!r}", tok.position)
        return node

    def _chain(self):
        parts = [self._pipeline()]
        ops: List[str] = []
        while self.i < len(self.toks) and self.toks[self.i].kind == "OP":
            ops.append(self.toks[self.i].text)
            self.i += 1
            if self.i >= len(self.toks):
                break
            parts.append(self._pipeline())
        return parts[0] if len(parts) == 1 else Chain(parts, ops)

    def _pipeline(self):
        stages = [self._command()]
        ops: List[str] = []
        while self.i < len(self.toks) and self.toks[self.i].text == "|":
            ops.append(self.toks[self.i].text)
            self.i += 1
            stages.append(self._command())
        return stages[0] if len(stages) == 1 else Pipeline(stages, ops)

    def _command(self) -> Command:
        cmd = Command()
        while self.i < len(self.toks) and self.toks[self.i].kind == "WORD":
            word = self.toks[self.i].word
            op, inline_target = _redirect_op(word.raw)
            if op is None:
                cmd.words.append(word)
                self.i += 1
                continue
            self.i += 1
            target = None
            if inline_target:
                target = Word([Part(LIT, inline_target)], inline_target)
            elif self.i < len(self.toks) and self.toks[self.i].kind == "WORD":
                target = self.toks[self.i].word
                self.i += 1
            elif self.i + 1 < len(self.toks) and self.toks[self.i].kind == "OP" \
                    and self.toks[self.i].text == "&":
                # `2>&1` duplicates a handle rather than writing a file: no target, nothing to judge.
                self.i += 2
                continue
            cmd.redirects.append(Redirect(op=op, target=target))
        if not cmd.words:
            tok = self.toks[self.i] if self.i < len(self.toks) else None
            raise ParseError(f"unexpected {tok.text if tok else 'end of input'!r}",
                             tok.position if tok else 0)
        return cmd


_REDIRECT_OPS = (">>", ">|", "2>", "1>", "&>", ">")


def _redirect_op(raw: str):
    """(">>" or ">", the target written inline or "") for a redirect word, else (None, "")."""
    text = raw or ""
    for op in _REDIRECT_OPS:
        if text == op:
            return op, ""
        if text.startswith(op) and len(text) > len(op):
            return op, text[len(op):]
    return None, ""


def parse_cmd(text: str):
    """Parse a cmd.exe command line into the shared tree."""
    return CmdParser(CmdLexer(text).tokens()).parse()
