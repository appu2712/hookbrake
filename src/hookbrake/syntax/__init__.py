"""Command syntax: read a command the way a shell reads it.

The firewall decides on a tree rather than on a string, so that quoting, escaping, expansion,
substitution, redirection and chaining are structure instead of characters. See
docs/audit/PARSER-DESIGN.md.

Nothing in this package executes anything, and nothing in it reads the filesystem except
`resolve.py`, which only asks where a path really points.
"""

from __future__ import annotations

from .parse import Node, ParseError, parse_posix

__all__ = ["Node", "ParseError", "parse_posix"]
