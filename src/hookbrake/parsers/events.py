"""The diagnostic event model shared by every parser.

One event is one thing an agent may have to act on, carrying the facts that identify it and the facts that explain it.
The fields are deliberately explicit rather than a bag of attributes, because the verifier and the template factorer
both work off them: a field that is not modelled cannot be preserved or reconstructed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

FAIL = "fail"
ERROR = "error"
WARN = "warn"

# Diagnostic kinds, which are what the parser recognised rather than which tool printed it.
KINDS = ("test_failure", "compile_error", "runtime_error", "lint", "warning", "infrastructure", "git")

PHASES = ("collect", "build", "test", "lint", "vcs")


@dataclass(frozen=True)
class Location:
    path: str = ""
    line: int = 0
    column: int = 0

    def render(self) -> str:
        if not self.path:
            return ""
        if self.line and self.column:
            return f"{self.path}:{self.line}:{self.column}"
        if self.line:
            return f"{self.path}:{self.line}"
        return self.path


@dataclass(frozen=True)
class Frame:
    """One stack frame: where execution was, innermost first when a parser can order them."""

    path: str = ""
    line: int = 0
    function: str = ""
    text: str = ""

    def render(self) -> str:
        where = Location(self.path, self.line).render()
        fn = f" in {self.function}" if self.function else ""
        body = f": {self.text.strip()}" if self.text.strip() else ""
        return f"{where}{fn}{body}"


@dataclass(frozen=True)
class Excerpt:
    """A source excerpt the tool printed, kept as it was printed."""

    path: str = ""
    line: int = 0
    text: str = ""


@dataclass(frozen=True)
class DiagnosticEvent:
    tool: str
    phase: str
    identity: str
    status: str
    message: str
    expected: Optional[str] = None
    actual: Optional[str] = None
    location: Location = Location()
    cause: str = ""
    # --- fields the parsers fill in and the verifier checks ---
    kind: str = ""
    code: str = ""
    test_id: str = ""
    assertion: str = ""
    frames: Tuple[Frame, ...] = ()
    excerpts: Tuple[Excerpt, ...] = ()
    byte_range: Tuple[int, int] = (0, 0)
    confidence: float = 1.0
    mandatory: bool = True
    repetition: int = 1

    def key(self) -> Tuple:
        return (self.tool, self.identity, self.status, self.message, self.expected, self.actual,
                self.location.path, self.location.line, self.location.column, self.cause,
                self.kind, self.code, self.test_id, self.assertion,
                tuple(f.render() for f in self.frames), tuple(e.text for e in self.excerpts))

    def facts(self) -> dict:
        """The facts an optimization must preserve, as a comparable structure."""
        return {
            "identity": self.identity,
            "status": self.status,
            "message": self.message,
            "expected": "" if self.expected is None else self.expected,
            "actual": "" if self.actual is None else self.actual,
            "location": self.location.render(),
            "code": self.code,
            "assertion": self.assertion,
            "frames": tuple(f.render() for f in self.frames),
        }

    def render(self) -> str:
        parts = [f"{self.status} {self.identity or self.location.render() or self.tool}"]
        if self.code:
            parts.append(f"[{self.code}]")
        if self.message:
            parts.append("- " + self.message.strip())
        if self.assertion:
            parts.append(f"assertion {self.assertion.strip()}")
        if self.expected is not None or self.actual is not None:
            parts.append(f"(expected {self.expected!r}, actual {self.actual!r})")
        loc = self.location.render()
        if loc and loc not in " ".join(parts):
            parts.append("@" + loc)
        for frame in self.frames[:3]:
            parts.append("| " + frame.render())
        if self.cause:
            parts.append(f"cause: {self.cause.strip()}")
        if self.repetition > 1:
            parts.append(f"x{self.repetition}")
        return " ".join(parts)
