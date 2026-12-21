"""A POSIX shell lexer: text in, tokens out.

The token stream keeps quoting as structure. A word is a list of parts, so `'a b'` is one word with
one single-quoted part and `a b` is two words, and `$X` is a parameter part rather than the
characters `$` and `X`.

Constructs handled: single quotes, double quotes (with their own escaping rules), backslash escapes,
ANSI-C `$'...'`, `$X` / `${...}` parameter expansion, `$( ... )` and backtick command substitution,
process substitution `<(...)` / `>(...)`, heredocs (`<<`, `<<-`, quoted delimiters), redirections
with an optional file descriptor, the operators `&& || | |& ; & ( ) { }` and newlines, and glob
characters outside quotes.

An unterminated construct raises `LexError`. A lexer that cannot finish reading a command must say
so, because the caller treats that as a command it cannot judge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# token kinds
WORD = "WORD"
OP = "OP"
REDIR = "REDIR"
NEWLINE = "NEWLINE"
EOF = "EOF"

OPERATORS = ("&&", "||", "|&", ";", "|", "&")
REDIR_OPS = ("&>>", "<<<", "<<-", "&>", ">>", "<<", ">|", "<>", ">&", "<&", ">", "<")
GROUPERS = {"(": "(", ")": ")", "{": "{", "}": "}"}

# part kinds
LIT = "lit"        # unquoted literal text
SQ = "sq"          # '...'
DQ = "dq"          # "...": its own parts live in Part.inner
ESC = "esc"        # \x
PARAM = "param"    # $X, ${...}, $1, $?, $@
SUBST = "subst"    # $(...) or `...`
GLOB = "glob"      # an unquoted glob character


class LexError(Exception):
    """The text cannot be read as a POSIX command."""

    def __init__(self, message: str, position: int = 0, text: str = ""):
        self.message = message
        self.position = position
        self.text = text
        super().__init__(f"{message} at {position}")


@dataclass
class Part:
    kind: str
    text: str                  # the raw text of this part, exactly as written
    inner: Optional[str] = None   # for SUBST: the command inside; for DQ: unused
    name: Optional[str] = None    # for PARAM: the parameter name or expression
    parts: List["Part"] = field(default_factory=list)  # for DQ: the parts inside the quotes


@dataclass
class Word:
    parts: List[Part]
    raw: str

    @property
    def value(self) -> Optional[str]:
        """The literal value, or None when any part depends on runtime state."""
        out = []
        for p in self.parts:
            if p.kind in (LIT, SQ, ESC):
                out.append(p.text if p.kind != ESC else p.text[-1:])
            elif p.kind == DQ:
                if any(q.kind in (PARAM, SUBST) for q in p.parts):
                    return None
                inner = []
                for q in p.parts:
                    if q.kind in (LIT, SQ):
                        inner.append(q.text)
                    elif q.kind == ESC:
                        inner.append(q.text[-1:])
                    elif q.kind == GLOB:
                        inner.append(q.text)
                out.append("".join(inner))
            elif p.kind == GLOB:
                out.append(p.text)      # a glob character is part of the word's text
            else:
                return None
        return "".join(out)

    @property
    def dynamic(self) -> bool:
        """True when the word's value cannot be known before the command runs."""
        for p in self.parts:
            if p.kind in (PARAM, SUBST):
                return True
            if p.kind == DQ and any(q.kind in (PARAM, SUBST) for q in p.parts):
                return True
        return False

    @property
    def glob(self) -> bool:
        for p in self.parts:
            if p.kind == GLOB:
                return True
        return False

    @property
    def substitutions(self) -> List[str]:
        """Command substitution bodies, in order: code that runs before the command does."""
        out = []
        for p in self.parts:
            if p.kind == SUBST and p.inner is not None:
                out.append(p.inner)
            elif p.kind == DQ:
                for q in p.parts:
                    if q.kind == SUBST and q.inner is not None:
                        out.append(q.inner)
        return out


@dataclass
class Token:
    kind: str
    text: str
    word: Optional[Word] = None
    fd: Optional[int] = None          # for REDIR: the file descriptor written before the operator
    heredoc: bool = False
    heredoc_strip_tabs: bool = False
    heredoc_quoted: bool = False
    heredoc_delimiter: str = ""
    heredoc_body: str = ""
    position: int = 0


@dataclass
class Heredoc:
    delimiter: str
    body: str
    strip_tabs: bool
    quoted: bool


class Lexer:
    def __init__(self, text: str):
        self.text = text
        self.i = 0
        self.n = len(text)
        self.pending_heredocs: List[Tuple[Token, Heredoc]] = []

    # -- helpers -----------------------------------------------------------
    def _peek(self, k: int = 0) -> str:
        j = self.i + k
        return self.text[j] if j < self.n else ""

    def _error(self, message: str, at: Optional[int] = None) -> LexError:
        return LexError(message, self.i if at is None else at, self.text)

    # -- the scan ----------------------------------------------------------
    def tokens(self) -> List[Token]:
        out: List[Token] = []
        while True:
            before = self.i
            tok = self._next_token()
            if tok is None:
                break
            if self.i == before:
                raise LexError("no progress at character " + str(before), before, self.text)
            out.append(tok)
            if tok.kind == NEWLINE:
                out.extend(self._read_heredoc_bodies())
        out.append(Token(EOF, "", position=self.n))
        return out

    def _read_heredoc_bodies(self) -> List[Token]:
        """After a newline, each pending heredoc's body runs to its delimiter line."""
        out: List[Token] = []
        pending, self.pending_heredocs = self.pending_heredocs, []
        for token, hd in pending:
            lines = []
            while True:
                if self.i >= self.n:
                    # end of input closes the heredoc; the delimiter may legitimately be absent
                    break
                end = self.text.find("\n", self.i)
                if end == -1:
                    end = self.n
                line = self.text[self.i:end]
                self.i = end + 1 if end < self.n else end
                check = line.lstrip("\t") if hd.strip_tabs else line
                if check == hd.delimiter:
                    break
                lines.append(line)
            token.heredoc_body = "\n".join(lines)
            out.append(Token(NEWLINE, "\n", position=self.i))
        return out

    def _next_token(self) -> Optional[Token]:
        # skip blanks and line continuations
        while self.i < self.n:
            c = self.text[self.i]
            if c in " \t":
                self.i += 1
            elif c == "\\" and self._peek(1) == "\n":
                self.i += 2
            elif c == "#" and self._at_word_start():
                while self.i < self.n and self.text[self.i] != "\n":
                    self.i += 1
            else:
                break
        if self.i >= self.n:
            return None

        c = self.text[self.i]
        start = self.i

        if c == "\n":
            self.i += 1
            return Token(NEWLINE, "\n", position=start)

        # redirection, with an optional file descriptor before it
        m = self._match_redirect()
        if m is not None:
            return m

        if c in GROUPERS:
            if c in "{}" and not self._brace_is_operator():
                # `{}` and `{a,b}` are words: a brace is only an operator when it stands alone
                word = self._read_word()
                return Token(WORD, word.raw, word=word, position=start)
            self.i += 1
            return Token(OP, c, position=start)

        for op in OPERATORS:
            if self.text.startswith(op, self.i):
                self.i += len(op)
                return Token(OP, op, position=start)

        # otherwise: a word
        word = self._read_word()
        return Token(WORD, word.raw, word=word, position=start)

    def _brace_is_operator(self) -> bool:
        """`{` and `}` are reserved words: they act as operators only when separated."""
        nxt = self._peek(1)
        # a separator after the brace, or end of input: `{ a; }` and `{}` differ by exactly this
        return nxt == "" or nxt in " \t\n;&|"

    def _at_word_start(self) -> bool:
        """A `#` starts a comment only at the start of a word."""
        if self.i == 0:
            return True
        prev = self.text[self.i - 1]
        return prev in " \t\n;|&(){}" or prev == ""

    def _match_redirect(self) -> Optional[Token]:
        start = self.i
        j = self.i
        digits = ""
        while j < self.n and self.text[j].isdigit() and len(digits) < 3:
            digits += self.text[j]
            j += 1
        for op in REDIR_OPS:
            if self.text.startswith(op, j):
                if op in ("<", ">") and self.text.startswith("(", j + len(op)):
                    return None  # process substitution, not a redirection
                # `>&` / `<&` followed by a digit is an fd duplication, not a file target
                self.i = j + len(op)
                tok = Token(REDIR, op, fd=int(digits) if digits else None, position=start)
                if op in ("<<", "<<-"):
                    self._read_heredoc_delimiter(tok, strip_tabs=(op == "<<-"))
                return tok
        return None

    def _read_heredoc_delimiter(self, tok: Token, strip_tabs: bool) -> None:
        tok.heredoc = True
        tok.heredoc_strip_tabs = strip_tabs
        # skip blanks
        while self.i < self.n and self.text[self.i] in " \t":
            self.i += 1
        word = self._read_word()
        quoted = any(p.kind in (SQ, DQ) for p in word.parts)
        delim = word.value if word.value is not None else word.raw
        tok.heredoc_quoted = quoted
        tok.heredoc_delimiter = delim
        self.pending_heredocs.append((tok, Heredoc(delim, "", strip_tabs, quoted)))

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
            if c in " \t\n":
                break
            if c in ";&|()":
                break
            if c == "\\":
                if self._peek(1) == "\n":
                    self.i += 2
                    continue
                if self.i + 1 < self.n:
                    flush()
                    parts.append(Part(ESC, self.text[self.i:self.i + 2]))
                    self.i += 2
                    continue
                self.i += 1
                continue
            if c == "'":
                flush()
                end = self.text.find("'", self.i + 1)
                if end == -1:
                    raise self._error("unterminated single quote")
                parts.append(Part(SQ, self.text[self.i + 1:end]))
                self.i = end + 1
                continue
            if c == '"':
                flush()
                parts.append(self._read_double_quoted())
                continue
            if c == "$" and self._peek(1) == "'":
                flush()
                parts.append(self._read_ansi_c())
                continue
            if c == "$" and self._peek(1) == "(" and self._peek(2) == "(":
                flush()
                parts.append(self._read_arith())
                continue
            if c == "$" and self._peek(1) == "(":
                flush()
                parts.append(self._read_subst("$("))
                continue
            if c == "$" and self._peek(1) == "{":
                flush()
                parts.append(self._read_param_brace())
                continue
            if c == "`":
                flush()
                parts.append(self._read_backtick())
                continue
            if c in "<>" and self._peek(1) == "(":
                flush()
                parts.append(self._read_process_subst())
                continue
            if c == "$":
                flush()
                parts.append(self._read_param_simple())
                continue
            if c in "*?[":
                flush()
                parts.append(Part(GLOB, c))
                self.i += 1
                continue
            buf.append(c)
            self.i += 1

        flush()
        if not parts:  # a bare word boundary; should not happen, but never loop forever
            parts.append(Part(LIT, self.text[start:self.i]))
        return Word(parts, self.text[start:self.i])

    def _read_double_quoted(self) -> Part:
        start = self.i
        self.i += 1  # opening quote
        inner: List[Part] = []
        buf: List[str] = []

        def flush() -> None:
            if buf:
                inner.append(Part(LIT, "".join(buf)))
                buf.clear()

        while self.i < self.n:
            c = self.text[self.i]
            if c == '"':
                self.i += 1
                flush()
                return Part(DQ, self.text[start:self.i], parts=inner)
            if c == "\\" and self.i + 1 < self.n and self.text[self.i + 1] in '$`"\\\n':
                flush()
                if self.text[self.i + 1] == "\n":
                    self.i += 2
                    continue
                inner.append(Part(ESC, self.text[self.i:self.i + 2]))
                self.i += 2
                continue
            if c == "$" and self._peek(1) == "(" and self._peek(2) == "(":
                flush()
                inner.append(self._read_arith())
                continue
            if c == "$" and self._peek(1) == "(":
                flush()
                inner.append(self._read_subst("$("))
                continue
            if c == "$" and self._peek(1) == "{":
                flush()
                inner.append(self._read_param_brace())
                continue
            if c == "$":
                flush()
                inner.append(self._read_param_simple())
                continue
            if c == "`":
                flush()
                inner.append(self._read_backtick())
                continue
            buf.append(c)
            self.i += 1
        raise self._error("unterminated double quote", start)

    def _read_ansi_c(self) -> Part:
        start = self.i
        self.i += 2  # $'
        buf: List[str] = []
        while self.i < self.n:
            c = self.text[self.i]
            if c == "'":
                self.i += 1
                return Part(SQ, "".join(buf))
            if c == "\\" and self.i + 1 < self.n:
                buf.append(self.text[self.i:self.i + 2])
                self.i += 2
                continue
            buf.append(c)
            self.i += 1
        raise self._error("unterminated $'...' quote", start)

    def _read_subst(self, opener: str) -> Part:
        start = self.i
        self.i += len(opener)
        depth = 1
        body_start = self.i
        while self.i < self.n:
            c = self.text[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == "'":
                end = self.text.find("'", self.i + 1)
                self.i = self.n if end == -1 else end + 1
                continue
            if c == '"':
                self.i += 1
                while self.i < self.n and self.text[self.i] != '"':
                    if self.text[self.i] == "\\":
                        self.i += 2
                        continue
                    self.i += 1
                self.i += 1
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    inner = self.text[body_start:self.i]
                    self.i += 1
                    return Part(SUBST, self.text[start:self.i], inner=inner)
            self.i += 1
        raise self._error("unterminated command substitution", start)

    def _read_backtick(self) -> Part:
        start = self.i
        self.i += 1
        buf: List[str] = []
        while self.i < self.n:
            c = self.text[self.i]
            if c == "\\" and self.i + 1 < self.n:
                buf.append(self.text[self.i + 1])
                self.i += 2
                continue
            if c == "`":
                self.i += 1
                return Part(SUBST, self.text[start:self.i], inner="".join(buf))
            buf.append(c)
            self.i += 1
        raise self._error("unterminated backtick substitution", start)

    def _read_arith(self) -> Part:
        start = self.i
        self.i += 3  # $((
        depth = 2
        while self.i < self.n:
            c = self.text[self.i]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    self.i += 1
                    return Part(PARAM, self.text[start:self.i], name="((arith))")
            self.i += 1
        raise self._error("unterminated $((...))", start)

    def _read_process_subst(self) -> Part:
        start = self.i
        self.i += 2  # <( or >(
        depth = 1
        body_start = self.i
        while self.i < self.n:
            c = self.text[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    inner = self.text[body_start:self.i]
                    self.i += 1
                    return Part(SUBST, self.text[start:self.i], inner=inner)
            self.i += 1
        raise self._error("unterminated process substitution", start)

    def _read_param_brace(self) -> Part:
        start = self.i
        self.i += 2  # ${
        depth = 1
        body_start = self.i
        while self.i < self.n:
            c = self.text[self.i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    inner = self.text[body_start:self.i]
                    self.i += 1
                    name = inner.split(":-")[0].split("#")[0].split("%")[0].split("/")[0]
                    return Part(PARAM, self.text[start:self.i], name=name.strip())
            elif c in "'\"":
                quote = c
                self.i += 1
                while self.i < self.n and self.text[self.i] != quote:
                    self.i += 2 if self.text[self.i] == "\\" else 1
            self.i += 1
        raise self._error("unterminated ${...}", start)

    def _read_param_simple(self) -> Part:
        start = self.i
        self.i += 1
        if self.i >= self.n:
            return Part(LIT, "$")
        c = self.text[self.i]
        if c in "0123456789@*#?$!-":
            self.i += 1
            return Part(PARAM, self.text[start:self.i], name=c)
        if c.isalpha() or c == "_":
            j = self.i
            while j < self.n and (self.text[j].isalnum() or self.text[j] == "_"):
                j += 1
            name = self.text[self.i:j]
            self.i = j
            return Part(PARAM, self.text[start:self.i], name=name)
        return Part(LIT, "$")


def tokenize(text: str) -> List[Token]:
    return Lexer(text).tokens()
