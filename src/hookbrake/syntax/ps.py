"""A PowerShell lexer and parser that produces the same tree as the POSIX one.

PowerShell is not a shell with different keywords; its quoting and escaping rules are its own, and
the differences are exactly where a text matcher goes wrong:

* the backtick is the escape character, inside and outside double quotes;
* single quotes are literal and double the quote to escape it;
* `@" ... "@` and `@' ... '@` are here-strings whose body is data;
* `$( ... )`, `@( ... )` and `{ ... }` are subexpression, array subexpression and script block, and
  each contains code that runs;
* parameters are written `-Name:value` or `-Name value`, and a parameter may be abbreviated to any
  unambiguous prefix;
* `|`, `&&`, `||`, `;` and newlines separate commands, and `#` starts a comment.

The output is the same Command/Pipeline/Chain/Subshell/Group tree the rules already read, so a rule
written once covers both dialects.
"""

from __future__ import annotations

import re
from typing import List, Optional

from .lexer import DQ, ESC, GLOB, LIT, PARAM, SQ, SUBST, Part, Word
from .parse import (Chain, Command, Group, ParseError, Pipeline, Subshell)

CHAIN_OPS = ("&&", "||", ";", "&")
PIPE_OPS = ("|", "|&")
_HERESTRING = re.compile(r"^@([\"'])[ \t]*(?:\r?\n|$)")


class PSToken:
    __slots__ = ("kind", "text", "word", "position")

    def __init__(self, kind: str, text: str, word: Optional[Word] = None, position: int = 0):
        self.kind = kind
        self.text = text
        self.word = word
        self.position = position


class PSLexer:
    def __init__(self, text: str):
        self.text = text
        self.i = 0
        self.n = len(text)

    def _peek(self, k: int = 0) -> str:
        j = self.i + k
        return self.text[j] if j < self.n else ""

    def tokens(self) -> List[PSToken]:
        out: List[PSToken] = []
        while self.i < self.n:
            before = self.i
            tok = self._next()
            if tok is None:
                break
            if self.i == before:
                raise ParseError(f"no progress at character {before}", before)
            out.append(tok)
        return out

    def _next(self) -> Optional[PSToken]:
        while self.i < self.n and self.text[self.i] in " \t\r":
            self.i += 1
        if self.i >= self.n:
            return None
        c = self.text[self.i]
        start = self.i
        if c == "\n":
            self.i += 1
            return PSToken("NL", "\n", position=start)
        if c == "#":
            while self.i < self.n and self.text[self.i] != "\n":
                self.i += 1
            return self._next()
        if self.text.startswith("<#", self.i):
            end = self.text.find("#>", self.i + 2)
            self.i = self.n if end == -1 else end + 2
            return self._next()
        if c == "`":
            if self.i + 1 < self.n and self.text[self.i + 1] == "\n":
                self.i += 2    # line continuation between tokens
                return self._next()
            if self.i + 1 < self.n:
                # An escaped character between tokens starts a word: a backtick before the R of Remove-Item
                # is Remove-Item with its first letter escaped, which PowerShell runs as Remove-Item. Skipping
                # the backtick and the letter it escapes read the command as emove-Item, and a delete became
                # an unknown verb.
                word = self._read_word()
                return PSToken("WORD", word.raw, word=word, position=start)
            self.i += 1
            return self._next()
        for op in ("&&", "||", "|&"):
            if self.text.startswith(op, self.i):
                self.i += 2
                return PSToken("OP", op, position=start)
        if c in "|;(){}&":
            self.i += 1
            return PSToken("OP", c, position=start)
        word = self._read_word()
        return PSToken("WORD", word.raw, word=word, position=start)

    def _read_word(self) -> Word:
        start = self.i
        parts: List[Part] = []
        buf: List[str] = []

        def flush() -> None:
            if buf:
                parts.append(Part(LIT, "".join(buf)))
                buf.clear()

        while self.i < self.n:
            c = self.text[self.i]
            if c in " \t\r\n;|(){}":
                break
            if c == "`":
                flush()
                if self.i + 1 < self.n:
                    nxt = self.text[self.i + 1]
                    if nxt == "\n":
                        self.i += 2
                        continue
                    parts.append(Part(ESC, self.text[self.i:self.i + 2]))
                    self.i += 2
                    continue
                self.i += 1
                continue
            if c == "'":
                flush()
                self.i += 1
                out = []
                while self.i < self.n:
                    if self.text[self.i] == "'":
                        if self._peek(1) == "'":
                            out.append("'")
                            self.i += 2
                            continue
                        self.i += 1
                        break
                    out.append(self.text[self.i])
                    self.i += 1
                else:
                    raise ParseError("unterminated single quote", start)
                parts.append(Part(SQ, "".join(out)))
                continue
            if c == '"':
                flush()
                parts.append(self._read_double(start))
                continue
            if c == "$" and self._peek(1) == "(":
                flush()
                parts.append(self._read_subexpression("$(", start))
                continue
            if c == "@" and self._peek(1) in "(\"'" and self._at_herestring():
                flush()
                parts.append(self._read_herestring(start))
                continue
            if c == "@" and self._peek(1) == "(":
                flush()
                parts.append(self._read_subexpression("@(", start))
                continue
            if c == "$" and (self._peek(1).isalnum() or self._peek(1) in "_?$^"):
                flush()
                j = self.i + 1
                if self.text[j] == "{":
                    end = self.text.find("}", j)
                    if end == -1:
                        raise ParseError("unterminated ${...}", start)
                    parts.append(Part(PARAM, self.text[self.i:end + 1], name=self.text[j + 1:end]))
                    self.i = end + 1
                    continue
                while j < self.n and (self.text[j].isalnum() or self.text[j] in "_:?"):
                    j += 1
                parts.append(Part(PARAM, self.text[self.i:j], name=self.text[self.i + 1:j]))
                self.i = j
                continue
            if c in "*?[":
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

    def _at_herestring(self) -> bool:
        # `@'` opens a here-string when the quote is followed by a newline (or ends the text):
        # matching only a four-character window missed it and read the body as commands.
        return bool(_HERESTRING.match(self.text, self.i))

    def _read_herestring(self, start: int) -> Part:
        quote = self.text[self.i + 1]
        self.i += 2
        while self.i < self.n and self.text[self.i] in " \t":
            self.i += 1
        if self._peek() == "\n":
            self.i += 1
        close = f"\n{quote}@"
        end = self.text.find(close, self.i)
        if end == -1:
            raise ParseError("unterminated here-string", start)
        body = self.text[self.i:end]
        self.i = end + len(close)
        kind = SQ if quote == "'" else DQ
        return Part(kind, body, parts=[Part(LIT, body)])

    def _read_double(self, start: int) -> Part:
        self.i += 1
        inner: List[Part] = []
        buf: List[str] = []

        def flush() -> None:
            if buf:
                inner.append(Part(LIT, "".join(buf)))
                buf.clear()

        while self.i < self.n:
            c = self.text[self.i]
            if c == '"':
                if self._peek(1) == '"':      # doubled quote inside a double-quoted string
                    buf.append('"')
                    self.i += 2
                    continue
                self.i += 1
                flush()
                return Part(DQ, self.text[start:self.i], parts=inner)
            if c == "`" and self.i + 1 < self.n:
                flush()
                inner.append(Part(ESC, self.text[self.i:self.i + 2]))
                self.i += 2
                continue
            if c == "$" and self._peek(1) == "(":
                flush()
                inner.append(self._read_subexpression("$(", self.i))
                continue
            if c == "$":
                flush()
                j = self.i + 1
                while j < self.n and (self.text[j].isalnum() or self.text[j] in "_:?"):
                    j += 1
                if j > self.i + 1:
                    inner.append(Part(PARAM, self.text[self.i:j], name=self.text[self.i + 1:j]))
                    self.i = j
                    continue
            buf.append(c)
            self.i += 1
        raise ParseError("unterminated double quote", start)

    def _read_subexpression(self, opener: str, start: int) -> Part:
        self.i += len(opener)
        depth = 1
        body_start = self.i
        while self.i < self.n:
            c = self.text[self.i]
            if c == "`":
                self.i += 2
                continue
            if c == "'":
                self.i += 1
                while self.i < self.n:
                    if self.text[self.i] == "'":
                        if self._peek(1) == "'":
                            self.i += 2
                            continue
                        break
                    self.i += 1
                self.i += 1
                continue
            if c == '"':
                self.i += 1
                while self.i < self.n and self.text[self.i] != '"':
                    self.i += 2 if self.text[self.i] == "`" else 1
                self.i += 1
                continue
            if c in "({":
                depth += 1
            elif c in ")}":
                depth -= 1
                if depth == 0:
                    inner = self.text[body_start:self.i]
                    self.i += 1
                    return Part(SUBST, self.text[start:self.i], inner=inner)
            self.i += 1
        raise ParseError("unterminated subexpression", start)


class PSParser:
    def __init__(self, tokens: List[PSToken]):
        self.toks = tokens
        self.i = 0

    def _peek(self) -> Optional[PSToken]:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def _next(self) -> PSToken:
        tok = self.toks[self.i]
        self.i += 1
        return tok

    def _skip_nl(self) -> None:
        while self._peek() is not None and self._peek().kind == "NL":
            self.i += 1

    def parse(self):
        self._skip_nl()
        if self._peek() is None:
            return None
        node = self._parse_chain()
        self._skip_nl()
        tok = self._peek()
        if tok is not None:
            raise ParseError(f"unexpected {tok.text!r}", tok.position)
        return node

    def _parse_chain(self):
        parts = [self._parse_pipeline()]
        ops: List[str] = []
        while True:
            tok = self._peek()
            if tok is None:
                break
            if tok.kind == "NL":
                save = self.i
                self._skip_nl()
                nxt = self._peek()
                if nxt is None or (nxt.kind == "OP" and nxt.text in (")", "}")):
                    self.i = save
                    break
                ops.append(";")
                parts.append(self._parse_pipeline())
                continue
            if tok.kind == "OP" and tok.text in CHAIN_OPS:
                self.i += 1
                self._skip_nl()
                nxt = self._peek()
                if nxt is None or (nxt.kind == "OP" and nxt.text in (")", "}")):
                    break
                ops.append(tok.text)
                parts.append(self._parse_pipeline())
                continue
            break
        return parts[0] if len(parts) == 1 else Chain(parts, ops)

    def _parse_pipeline(self):
        stages = [self._parse_command()]
        ops: List[str] = []
        while True:
            tok = self._peek()
            if tok is None or tok.kind != "OP" or tok.text not in PIPE_OPS:
                break
            ops.append(self._next().text)
            self._skip_nl()
            stages.append(self._parse_command())
        return stages[0] if len(stages) == 1 else Pipeline(stages, ops)

    def _parse_command(self):
        tok = self._peek()
        if tok is not None and tok.kind == "OP" and tok.text == "&":
            self.i += 1                      # call operator: run what follows
            self._skip_nl()
            return self._parse_command()
        if tok is not None and tok.kind == "OP" and tok.text == "(":
            self.i += 1
            self._skip_nl()
            body = self._parse_chain()
            self._skip_nl()
            self._expect(")")
            return Subshell(body)
        if tok is not None and tok.kind == "OP" and tok.text == "{":
            self.i += 1
            self._skip_nl()
            body = self._parse_chain()
            self._skip_nl()
            self._expect("}")
            return Group(body)
        return self._parse_simple()

    def _expect(self, text: str) -> None:
        tok = self._peek()
        if tok is None or tok.kind != "OP" or tok.text != text:
            raise ParseError(f"expected {text!r}", tok.position if tok else 0)
        self.i += 1

    def _parse_simple(self) -> Command:
        from .parse import Assignment

        cmd = Command()
        while True:
            tok = self._peek()
            if tok is None or tok.kind != "WORD":
                break
            self.i += 1
            cmd.words.append(tok.word)
        # `$x = 'code'`: a variable assignment, so `iex $x` can be resolved
        if len(cmd.words) >= 3 and cmd.words[0].parts and cmd.words[0].parts[0].kind == "param" \
                and (cmd.words[1].value or "") == "=":
            name = cmd.words[0].parts[0].name or ""
            cmd.assignments.append(Assignment(name, cmd.words[2]))
            cmd.words = cmd.words[3:]
        if not cmd.words and not cmd.assignments:
            tok = self._peek()
            raise ParseError(f"unexpected {tok.text if tok else 'end of input'!r}",
                             tok.position if tok else 0)
        return cmd


def parse_powershell(text: str):
    """Parse a PowerShell command line into the shared tree."""
    tokens = PSLexer(text).tokens()
    return PSParser(tokens).parse()
