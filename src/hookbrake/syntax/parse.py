"""Turn the token stream into a tree.

Node types:

    Chain      parts: list[Node], ops: list[str]        # && || ; &
    Pipeline   stages: list[Node], ops: list[str]       # | |&
    Command    assignments: list[Assignment], words: list[Word], redirects: list[Redirect],
               heredocs: list[Heredoc]
    Subshell   body: Node                               # ( ... )
    Group      body: Node                               # { ... }
    Function   name: str, body: Node                    # name() { ... }
    Redirect   fd: int|None, op: str, target: Word|None, heredoc: Heredoc|None

Everything the shell would run is reachable from the root, including command substitutions and the
bodies of subshells and groups, so a rule that walks the tree cannot miss a branch.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, List, Optional, Union

from .lexer import (EOF, NEWLINE, OP, REDIR, WORD, Heredoc, LexError, Part, Token, Word,
                    tokenize)

CHAIN_OPS = ("&&", "||", ";", "&")
PIPE_OPS = ("|", "|&")


class ParseError(Exception):
    """The text cannot be read as a POSIX command."""

    def __init__(self, message: str, position: int = 0):
        self.message = message
        self.position = position
        super().__init__(message)


@dataclass
class Assignment:
    name: str
    value: Word


@dataclass
class Redirect:
    op: str
    target: Optional[Word] = None
    fd: Optional[int] = None
    heredoc: Optional[Heredoc] = None


@dataclass
class Command:
    assignments: List[Assignment] = field(default_factory=list)
    words: List[Word] = field(default_factory=list)
    redirects: List[Redirect] = field(default_factory=list)
    heredocs: List[Heredoc] = field(default_factory=list)

    @property
    def verb(self) -> Optional[str]:
        """The command name, when it is a literal. None when it is built at run time."""
        if not self.words:
            return None
        return self.words[0].value

    @property
    def args(self) -> List[Word]:
        return self.words[1:]

    @property
    def name_word(self) -> Optional[Word]:
        return self.words[0] if self.words else None


@dataclass
class Pipeline:
    stages: List["Node"] = field(default_factory=list)
    ops: List[str] = field(default_factory=list)


@dataclass
class Chain:
    parts: List["Node"] = field(default_factory=list)
    ops: List[str] = field(default_factory=list)


@dataclass
class Subshell:
    body: Optional["Node"] = None


@dataclass
class Group:
    body: Optional["Node"] = None


@dataclass
class Function:
    name: str = ""
    body: Optional["Node"] = None


Node = Union[Command, Pipeline, Chain, Subshell, Group, Function]


def walk(node: Optional[Node]) -> Iterator[Node]:
    """Every node in the tree, depth first, including substitution bodies parsed as their own trees."""
    if node is None:
        return
    yield node
    if isinstance(node, Chain):
        for part in node.parts:
            yield from walk(part)
    elif isinstance(node, Pipeline):
        for stage in node.stages:
            yield from walk(stage)
    elif isinstance(node, (Subshell, Group, Function)):
        yield from walk(node.body)
    elif isinstance(node, Command):
        for word in node.words:
            for body in word.substitutions:
                try:
                    yield from walk(parse_posix(body))
                except ParseError:
                    continue


def commands(node: Optional[Node]) -> Iterator[Command]:
    for n in walk(node):
        if isinstance(n, Command):
            yield n


class Parser:
    def __init__(self, tokens: List[Token]):
        self.toks = tokens
        self.i = 0

    # -- token helpers -----------------------------------------------------
    def _peek(self) -> Token:
        return self.toks[self.i]

    def _next(self) -> Token:
        tok = self.toks[self.i]
        self.i += 1
        return tok

    def _skip_newlines(self) -> None:
        while self._peek().kind == NEWLINE:
            self.i += 1

    def _expect_op(self, op: str) -> Token:
        tok = self._peek()
        if tok.kind != OP or tok.text != op:
            raise ParseError(f"expected {op!r}, found {tok.text or tok.kind!r}", tok.position)
        return self._next()

    # -- grammar -----------------------------------------------------------
    def parse(self) -> Optional[Node]:
        self._skip_newlines()
        if self._peek().kind == EOF:
            return None
        node = self._parse_chain()
        self._skip_newlines()
        if self._peek().kind != EOF:
            tok = self._peek()
            raise ParseError(f"unexpected {tok.text or tok.kind!r}", tok.position)
        return node

    def _parse_chain(self) -> Node:
        parts: List[Node] = [self._parse_pipeline()]
        ops: List[str] = []
        while True:
            tok = self._peek()
            if tok.kind == NEWLINE:
                # a newline separates commands like `;` does, unless a heredoc body is due
                save = self.i
                self._skip_newlines()
                nxt = self._peek()
                if nxt.kind in (EOF,) or (nxt.kind == OP and nxt.text in (")", "}")):
                    self.i = save
                    break
                if nxt.kind == REDIR or nxt.kind == WORD or (nxt.kind == OP and nxt.text in ("(", "{")):
                    ops.append(";")
                    parts.append(self._parse_pipeline())
                    continue
                self.i = save
                break
            if tok.kind == OP and tok.text in CHAIN_OPS:
                self.i += 1
                self._skip_newlines()
                nxt = self._peek()
                if nxt.kind == OP and nxt.text in (")", "}"):
                    break  # `{ a; }` and `( a; )`: the separator closes the list
                if nxt.kind == EOF:
                    break
                ops.append(tok.text)
                parts.append(self._parse_pipeline())
                continue
            break
        if len(parts) == 1:
            return parts[0]
        return Chain(parts, ops)

    def _parse_pipeline(self) -> Node:
        stages: List[Node] = [self._parse_command()]
        ops: List[str] = []
        while self._peek().kind == OP and self._peek().text in PIPE_OPS:
            ops.append(self._next().text)
            self._skip_newlines()
            stages.append(self._parse_command())
        if len(stages) == 1:
            return stages[0]
        return Pipeline(stages, ops)

    def _parse_command(self) -> Node:
        tok = self._peek()
        if tok.kind == OP and tok.text == "(":
            self.i += 1
            self._skip_newlines()
            body = self._parse_chain() if self._peek().kind != OP or self._peek().text != ")" else None
            self._skip_newlines()
            self._expect_op(")")
            return Subshell(body)
        if tok.kind == OP and tok.text == "{":
            self.i += 1
            self._skip_newlines()
            body = self._parse_chain()
            self._skip_newlines()
            self._expect_op("}")
            return Group(body)
        if tok.kind == WORD and self._is_function_definition():
            name = self._next().word
            self._expect_op("(")
            self._expect_op(")")
            self._skip_newlines()
            body = self._parse_command()
            return Function(name.value if name and name.value is not None else name.raw if name else "", body)
        return self._parse_simple_command()

    def _is_function_definition(self) -> bool:
        j = self.i + 1
        while j < len(self.toks) and self.toks[j].kind == NEWLINE:
            j += 1
        return (j + 1 < len(self.toks) and self.toks[j].kind == OP and self.toks[j].text == "("
                and self.toks[j + 1].kind == OP and self.toks[j + 1].text == ")")

    def _parse_simple_command(self) -> Command:
        cmd = Command()
        while True:
            tok = self._peek()
            if tok.kind == WORD:
                self._next()
                word = tok.word
                if word is None:
                    raise ParseError("word without parts", tok.position)
                if not cmd.words and self._is_assignment(word):
                    name, value = self._split_assignment(word)
                    cmd.assignments.append(Assignment(name, value))
                    continue
                cmd.words.append(word)
                continue
            if tok.kind == REDIR:
                self._next()
                redirect = self._parse_redirect(tok)
                cmd.redirects.append(redirect)
                if redirect.heredoc is not None:
                    cmd.heredocs.append(redirect.heredoc)
                continue
            break
        if not cmd.words and not cmd.assignments and not cmd.redirects:
            tok = self._peek()
            raise ParseError(f"unexpected {tok.text or tok.kind!r}", tok.position)
        return cmd

    def _parse_redirect(self, tok: Token) -> Redirect:
        if tok.heredoc:
            heredoc = Heredoc(tok.heredoc_delimiter, tok.heredoc_body,
                              tok.heredoc_strip_tabs, tok.heredoc_quoted)
            return Redirect(tok.text, target=None, fd=tok.fd, heredoc=heredoc)
        nxt = self._peek()
        if nxt.kind != WORD:
            raise ParseError(f"redirection {tok.text!r} has no target", nxt.position)
        self._next()
        return Redirect(tok.text, target=nxt.word, fd=tok.fd)

    @staticmethod
    def _is_assignment(word: Word) -> bool:
        if not word.parts or word.parts[0].kind != "lit":
            return False
        first = word.parts[0].text
        if "=" not in first:
            return False
        name = first.split("=", 1)[0]
        return bool(name) and (name[0].isalpha() or name[0] == "_") and all(
            ch.isalnum() or ch == "_" for ch in name)

    @staticmethod
    def _split_assignment(word: Word) -> tuple:
        first = word.parts[0].text
        name, _, rest = first.partition("=")
        parts = ([Part("lit", rest)] if rest else []) + list(word.parts[1:])
        value = Word(parts, "=".join([name] + [rest]) if False else (rest + "".join(p.text for p in word.parts[1:])))
        return name, value


def parse_posix(text: str) -> Optional[Node]:
    """Parse a POSIX command line into a tree. Raises ParseError when it cannot be read."""
    try:
        tokens = tokenize(text)
    except LexError as exc:
        raise ParseError(exc.message, exc.position) from exc
    return Parser(tokens).parse()
