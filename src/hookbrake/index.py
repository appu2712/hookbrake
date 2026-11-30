"""Opt-in outline index for large Python source reads (default off).

When enabled, a Read of a large .py file is answered with an outline (symbol names, kinds, line ranges, imports)
instead of the body. The full text the Read returned is saved as an artifact (same store and retrieval as compacted
logs), so the body is one call away. Every line of an outline is derived from the file's AST and labelled so.

Deliberately small:
- Python only (stdlib ast). No other language, no call graph, no inferred facts, no model calls.
- Outlines carry no docstrings or comments (they are an injection channel) and no string literal values except
  short default expressions, which go through the redactor like all model-bound text.
- Fail closed: anything unexpected (unknown tool-response shape, unreadable or non-regular file, secret-looking
  path, parse error, content that differs from the file on disk, too many symbols) returns None and the original
  output passes through unchanged.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .adapters import HarnessType, HookEvent
from .compactor import _pointer_display, _write_artifact
from .config import HookBrakeConfig
from .redactor import redact_secrets

INDEX_VERSION = 1
READ_TOOLS = frozenset({"read", "read_file", "readfile"})
GREP_TOOLS = frozenset({"grep", "grep_search", "search_file_content"})
_MAX_FILE_BYTES = 2_000_000
_MAX_SYMBOLS = 300
_MAX_IMPORTS = 40
_MAX_SIG_CHARS = 140
_MAX_PATH_KEYS = ("file_path", "absolute_path", "path")
GREP_HINT_AFTER = 2  # prior searches of the same file in a session before a hint is added
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")

# Paths that are never outlined or cached: credentials and key material (matched on every path component).
_SECRET_NAMES = re.compile(
    r"(?i)(^\.env($|[._-])|^\.envrc$|\.(pem|key|p12|pfx|jks|keystore|kdbx|ppk|asc|gpg)$|^id_(rsa|dsa|ecdsa|ed25519)|"
    r"^\.(npmrc|netrc|pypirc|pgpass|git-credentials)$|^credentials?(\.|$)|^secrets?(\.|$)|^\.?secret|"
    r"^\.?(aws|ssh|gnupg|kube|docker)$|^service[-_]?account.*\.json$|token)"
)


def _is_secret_path(path: Path) -> bool:
    return any(_SECRET_NAMES.search(part) for part in path.parts)


@dataclass
class OutlineResult:
    text: str  # what the model sees instead of the Read body
    replacement: Any  # harness-shaped replacement (str, or a copy of a dict tool_response)
    chars_saved: int
    artifact_id: str


def _clean(s: str, limit: int = _MAX_SIG_CHARS) -> str:
    s = _CTRL.sub(" ", s).replace("\n", " ")
    return s if len(s) <= limit else s[: limit - 3] + "..."


def _sig(node: ast.AST) -> str:
    try:
        if isinstance(node, ast.ClassDef):
            bases = [ast.unparse(b) for b in node.bases]
            return _clean(f"class {node.name}" + (f"({', '.join(bases)})" if bases else ""))
        kw = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""  # type: ignore[attr-defined]
        return _clean(f"{kw} {node.name}({ast.unparse(node.args)}){ret}")  # type: ignore[attr-defined]
    except Exception:
        return _clean(f"{type(node).__name__} {getattr(node, 'name', '?')}")


def _start_line(node: ast.AST) -> int:
    decos = getattr(node, "decorator_list", []) or []
    return min([node.lineno] + [d.lineno for d in decos])  # type: ignore[attr-defined]


def build_outline(src: str) -> Optional[Tuple[List[Tuple[int, int, int, str]], List[str]]]:
    """([(depth, start, end, signature)], imports) from the AST, or None when it cannot be parsed or is too large."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    syms: List[Tuple[int, int, int, str]] = []
    imports: List[str] = []

    def visit(body: List[ast.stmt], depth: int) -> bool:
        for node in body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if len(syms) >= _MAX_SYMBOLS:
                    return False
                syms.append((depth, _start_line(node), int(node.end_lineno or node.lineno), _sig(node)))
                if isinstance(node, ast.ClassDef) and depth == 0 and not visit(node.body, 1):
                    return False
            elif depth == 0 and isinstance(node, ast.Import):
                imports.extend(a.name for a in node.names)
            elif depth == 0 and isinstance(node, ast.ImportFrom):
                imports.append(("." * node.level) + (node.module or ""))
        return True

    if not visit(tree.body, 0):
        return None
    seen: List[str] = []
    for m in imports:
        if m and m not in seen:
            seen.append(_clean(m, 60))
    return syms, seen[:_MAX_IMPORTS]


def format_outline(syms: List[Tuple[int, int, int, str]], imports: List[str], digest: str, n_lines: int) -> str:
    head = f"[hookbrake outline | derived: exact-ast | sha256:{digest[:12]} | {n_lines:,} lines | bodies, docstrings and comments omitted]"
    out = [head]
    if imports:
        out.append("imports: " + ", ".join(imports))
    for depth, a, b, sig in syms:
        out.append(f"L{a}-{b} {'  ' * depth}{sig}")
    return "\n".join(out)


# ---- cache: HOOKBRAKE_HOME/index/<sha256 prefix>-v<INDEX_VERSION>.json, owner-only, never followed through links

def _cache_dir(config: HookBrakeConfig) -> Path:
    return config.home_dir / "index"


def _cache_read(path: Path, digest: str) -> Optional[Dict[str, Any]]:
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > 2_000_000:
            return None
        if os.name == "posix" and st.st_uid != os.geteuid():
            return None
        data = json.loads(os.read(fd, st.st_size + 1).decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    if not isinstance(data, dict) or data.get("version") != INDEX_VERSION or data.get("sha256") != digest:
        return None
    s, im = data.get("symbols"), data.get("imports")
    if not (isinstance(s, list) and isinstance(im, list)):
        return None
    if len(s) > _MAX_SYMBOLS or len(im) > _MAX_IMPORTS:
        return None
    try:  # the stored digest is not authenticated: apply the same limits and cleaning as a fresh build
        syms = [(max(0, min(int(d), 1)), int(a), int(b), _clean(str(g))) for d, a, b, g in s]
        imps = [_clean(str(x), 60) for x in im]
    except (TypeError, ValueError):
        return None
    return {"symbols": syms, "imports": imps}


def _cache_write(path: Path, digest: str, syms, imports) -> None:
    tmp = None
    try:
        d = path.parent
        if d.is_symlink():
            return
        existed = d.exists()
        d.mkdir(parents=True, exist_ok=True)
        if os.name == "posix" and not existed:
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass
        data = json.dumps({"version": INDEX_VERSION, "sha256": digest, "symbols": syms, "imports": imports}).encode("utf-8")
        tmp = d / (".tmp-" + os.urandom(6).hex())
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        try:
            os.link(str(tmp), str(path))  # never overwrite; an existing entry is validated on read
        except FileExistsError:
            pass
    except OSError:
        pass
    finally:
        if tmp is not None:
            try:
                os.unlink(str(tmp))
            except OSError:
                pass


def _symbols_for(src_bytes: bytes, src: str, config: HookBrakeConfig):
    digest = hashlib.sha256(src_bytes).hexdigest()
    cpath = _cache_dir(config) / f"{digest[:16]}-v{INDEX_VERSION}.json"
    hit = _cache_read(cpath, digest)
    if hit is not None:
        return digest, hit["symbols"], hit["imports"]
    built = build_outline(src)
    if built is None:
        return digest, None, None
    _cache_write(cpath, digest, [list(s) for s in built[0]], built[1])
    return digest, built[0], built[1]


# ---- reading the harness event

def _event_path(event: HookEvent) -> Optional[Path]:
    for k in _MAX_PATH_KEYS:
        v = event.tool_input.get(k)
        if isinstance(v, str) and v:
            p = Path(v)
            return p if p.is_absolute() else Path(event.cwd) / p
    return None


def _is_ranged(event: HookEvent) -> bool:
    ti = event.tool_input
    return any(ti.get(k) not in (None, "", 0) for k in ("offset", "limit", "start_line", "end_line", "pages"))


_NUM_PREFIX = re.compile(r"^\s*\d+(?:\t|→|\||: ?| {2})")


def _strip_numbers(text: str) -> str:
    lines = text.split("\n")
    if lines and all(_NUM_PREFIX.match(l) for l in lines if l.strip()):
        return "\n".join(_NUM_PREFIX.sub("", l, count=1) for l in lines)
    return text


def _same_text(shown: str, disk: str) -> bool:
    a, b = shown.replace("\r\n", "\n").rstrip("\n"), disk.replace("\r\n", "\n").rstrip("\n")
    return a == b or _strip_numbers(a).rstrip("\n") == b


def _read_content(event: HookEvent) -> Optional[Tuple[str, Any]]:
    """(text the Read returned, rebuild(new_text) -> replacement) or None for an unknown shape.
    Claude's tool_response for Read is read as a dict with file.content (shape NOT verified against a live harness:
    unknown shapes pass through). A replacement keeps the original shape, as the hook docs require for updatedToolOutput."""
    resp = event.raw.get("tool_response") if isinstance(event.raw, dict) else None
    if isinstance(resp, dict):
        f = resp.get("file")
        if isinstance(f, dict) and isinstance(f.get("content"), str):
            def rebuild(new: str, resp=resp):
                c = json.loads(json.dumps(resp))
                c["file"]["content"] = new
                return c
            return f["content"], rebuild
        return None
    if isinstance(resp, str) and resp:
        return resp, (lambda new: new)
    if resp is None and event.tool_output:
        return event.tool_output, (lambda new: new)
    return None


def _eligible_file(path: Path) -> Optional[Tuple[bytes, str]]:
    if path.suffix != ".py" or _is_secret_path(path):
        return None
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_FILE_BYTES:
            return None
        data = os.read(fd, st.st_size + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(data) > _MAX_FILE_BYTES or b"\x00" in data:
        return None
    try:
        return data, data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def try_outline(event: HookEvent, config: HookBrakeConfig, store: Any) -> Optional[OutlineResult]:
    """Outline replacement for a large, unranged, eligible Python Read, else None (pass through). Never raises."""
    try:
        return _try_outline(event, config, store)
    except Exception:
        return None


def _try_outline(event: HookEvent, config: HookBrakeConfig, store: Any) -> Optional[OutlineResult]:
    if config.index_outline != "on" or event.tool_name.lower() not in READ_TOOLS or _is_ranged(event):
        return None
    path = _event_path(event)
    if path is None:
        return None
    got = _read_content(event)
    if got is None:
        return None
    shown, rebuild = got
    elig = _eligible_file(path)
    if elig is None:
        return None
    data, src = elig
    n_lines = src.count("\n") + (0 if src.endswith("\n") or not src else 1)
    if n_lines < config.index_min_lines or not _same_text(shown, src):
        return None
    digest, syms, imports = _symbols_for(data, src, config)
    if not syms:
        return None
    if store is not None:  # a second whole-file read of the same content means the agent wants the body: pass through
        try:
            if store.count_metric(event.session_id, "index_outlined", digest[:16]) > 0:
                return None
        except Exception:
            return None
    text = format_outline(syms, imports, digest, n_lines)
    if config.redact_secrets:
        text = redact_secrets(text, strict=config.strict_policy).text
        shown_red = redact_secrets(shown, strict=config.strict_policy).text
    else:
        shown_red = shown
    art = _write_artifact(shown_red, config.artifacts_dir)
    if art is None:
        return None  # recoverability is the rule: no saved original, no outline
    saved_len = len(shown_red)
    def footer(n: str) -> str:  # plain concatenation: the pointer may contain braces or other format characters
        return (f"\n[hookbrake: outlined {saved_len:,} -> " + n + " chars | " + _pointer_display(art, config.recovery_pointer) +
                " | to read lines use the Read tool with offset and limit, or the pointer above for the full text]")

    final = text + footer("0")
    for _ in range(6):  # settle the digit count in the footer
        nxt = text + footer(f"{len(final):,}")
        if nxt == final:
            break
        final = nxt
    if len(final) >= saved_len:
        return None
    if store is not None:
        try:
            store.record_metric(event.session_id, "index_outlined", chars_saved=saved_len - len(final), reason=digest[:16])
        except Exception:
            pass
    return OutlineResult(text=final, replacement=rebuild(final), chars_saved=saved_len - len(final), artifact_id=art.stem)


_NAME = re.compile(r"^(?:async def|def|class) ([A-Za-z_][A-Za-z_0-9]*)")


def _symbol_name(signature: str) -> str:
    m = _NAME.match(signature)
    return m.group(1) if m else ""


def grep_hint(event: HookEvent, config: HookBrakeConfig, store: Any) -> str:
    """Hint-only note for a repeated search of one eligible Python file: symbols whose names contain the pattern as a
    literal substring (never a regex). Empty string when not applicable. Never raises, never denies."""
    try:
        if config.index_outline != "on" or store is None or event.tool_name.lower() not in GREP_TOOLS:
            return ""
        path = _event_path(event)
        pat = event.tool_input.get("pattern") or event.tool_input.get("query")
        if path is None or not isinstance(pat, str) or not (1 <= len(pat) <= 64):
            return ""
        elig = _eligible_file(path)
        if elig is None:
            return ""
        data, src = elig
        n_lines = src.count("\n") + 1
        if n_lines < config.index_min_lines:
            return ""
        key = hashlib.sha256(str(path).encode("utf-8", "replace")).hexdigest()[:16]
        prior = store.count_metric(event.session_id, "index_grep_seen", key)
        store.record_metric(event.session_id, "index_grep_seen", reason=key)
        if prior < GREP_HINT_AFTER:
            return ""
        digest, syms, _imports = _symbols_for(data, src, config)
        if not syms:
            return ""
        needle = pat.lower()
        hits = [s for s in syms if needle in _symbol_name(s[3]).lower()][:8]
        if not hits:
            return ""
        lines = [f"L{a}-{b} {sig}" for _d, a, b, sig in hits]
        note = (f"[hookbrake outline hint | derived: exact-ast | sha256:{digest[:12]}] symbols in this file whose names contain "
                f"{_clean(pat, 64)!r} (name match only, bodies not searched):\n" + "\n".join(lines))
        return redact_secrets(note, strict=config.strict_policy).text if config.redact_secrets else note
    except Exception:
        return ""
