# Read outlines (opt-in)

Status: implemented, off by default, not measured. This page says what it does, what it does not do, and what has and has not been checked.

## What it does
With `index_outline = "on"` (your own `~/.hookbrake/config.toml`; a repo `hookbrake.toml` can only keep it `"off"`), a `Read` of a Python file that has at least `index_min_lines` lines (default 400) and no `offset`/`limit` is answered with an outline instead of the body:

```
[hookbrake outline | derived: exact-ast | sha256:<12 hex> | 1,204 lines | bodies, docstrings and comments omitted]
imports: os, re, .config
L12-88 class Store
L20-31   def __init__(self, path: str) -> None
...
[hookbrake: outlined 41,882 -> 2,310 chars | raw log: <path> | to read lines use the Read tool with offset and limit, or the pointer above for the full text]
```

- The full text the Read returned (after secret redaction) is saved as an artifact with the same writer, pointer styles (`recovery_pointer` path or handle) and retrieval (`hookbrake artifact <id> [--full | --lines A:B]`) as compacted logs. If it cannot be saved, no outline is produced.
- Ranged reads are never outlined. A second whole-file read of the same content in the same session is never outlined: it means the body is wanted.
- Repeated searches (`Grep`) of one eligible file add a hint, after the second search: symbols whose names (not parameters or annotations) contain the pattern as a literal substring, with line ranges. It is added context only and never blocks a call.

## What it does not do
- It does not shrink test or log output (the compactor does that), model output, or the system prompt.
- It does not help when the whole body is needed, which is every edit of that file. It can add a round trip, so it can cost more tokens than it saves. That is why it is off by default.
- Python only. No other language, no call or caller information, no inferred facts, no docstrings or comments in the outline.
- An outline can hide the detail that explains a bug. The body is one call away.

## Safety
- Outline text and the saved original pass through the redactor first.
- Files whose path looks like credentials or key material (for example `.env*`, `*.pem`, `id_rsa*`, `credentials*`, `secrets*`, anything under `.ssh` or `.aws`, names containing `token`) are never outlined or cached.
- Parsing uses `ast.parse` only; the code is not imported or run. Files over 2 MB, with NUL bytes, not valid UTF-8, with a syntax error or with more than 300 symbols pass through unchanged.
- The outline is built from the file on disk and used only if it equals what the Read returned (line-number prefixes ignored); otherwise the original output passes through.
- The cache (`<home>/index/`, keyed by the sha256 of the file bytes and an index version) is owner-only, never follows links, and every entry is validated on read. A bad or poisoned entry is ignored and rebuilt. Delete the directory at any time. The cache holds signature text on disk exactly as parsed, before redaction; only redacted text is ever shown to the model or saved as an artifact. Entries are cleaned and length-capped again when loaded.

## Harness support
- Claude Code: hooks may replace a tool's output with `updatedToolOutput`. The Claude hooks documentation says to return a changed copy of `tool_response` with its shape kept (if the shape is broken, Claude gets the original output). HookBrake therefore replaces only `file.content` inside a copy of the Read `tool_response`. The exact `Read` `tool_response` shape was not available in the documentation pages checked, so this is tested against fixtures of the assumed shape only. Until it is confirmed in a live Claude Code session, treat replacement for Read as unverified; an unrecognised shape passes through unchanged.
- Gemini CLI: `AfterTool` can replace what the model sees with `decision: "deny"` plus a `reason` (documented). The shape of its read tool's input and output is not verified; the code accepts a `file_path`, `absolute_path` or `path` input and a plain-text result.
- Other harnesses: not claimed.

## Evidence
Offline tests only (`tests/test_read_outline.py`): outline content, fail-closed cases, cache poisoning, redaction, hint behaviour and the hook round trip. No token, step or correctness measurement has been run, and none is claimed.
