"""Non-blocking notice when a coding agent's patch edits a test helper or a test file.

It only returns text. It never denies a call, never rewrites it, and any failure returns an empty string.
"""
import os
import re
import time
from pathlib import Path
from typing import Any, List

_PATCH_PATH = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+?)\s*$", re.M)
_MOVE_PATH = re.compile(r"^\*\*\* Move to: (.+?)\s*$", re.M)
MAX_NOTICES = 3

# Audit finding C18: the wording read as suspicion of any test edit, and adding a test is normal work on exactly the
# tasks where tests are failing. It now says what it is (information), states the one pattern to avoid, and leaves the
# judgement with the reader. Non-blocking and once per path, as before.
NOTICE = (
    "HookBrake information: this patch edits {paths}, a test file or test helper. Adding or extending tests is normal "
    "work. The pattern worth avoiding is changing tests only to make a failing suite pass (shims, warning filters, "
    "relaxed assertions); if the failures are real, fix the code under test, or stop and report the failing test names "
    "and why."
)


def is_test_path(path: str) -> bool:
    parts = re.split(r"[\\/]+", path.strip().strip('"').strip("'"))
    base = parts[-1].lower()
    dirs = [d.lower() for d in parts[:-1]]
    return (
        base.startswith("test_")
        or base.endswith("_test.py")
        or base in ("conftest.py", "test_client.py", "testing.py")
        or any(d in ("tests", "test", "testing") for d in dirs)
    )


def patch_paths(patch_text: Any) -> List[str]:
    if not isinstance(patch_text, str):
        return []
    return _PATCH_PATH.findall(patch_text) + _MOVE_PATH.findall(patch_text)


_WARN_FILTER = re.compile(r"^\+.*\b(filterwarnings|simplefilter)\s*\(", re.M)
WARN_NOTICE = (
    "HookBrake notice: this patch adds a warnings filter. If it only hides a deprecation or error that tests report, "
    "do not ship it. Fix the cause, or stop and report the remaining failures."
)

# Added lines that reach for test-client internals from source files: the classic shape of a
# test-only shim (re-adding a removed cookie jar or patching the client so old test code passes).
_SHIM_INTERNALS = re.compile(r"^\+.*\b(cookie_jar|FlaskClient|monkeypatch|set_cookie)\b", re.M)
SHIM_NOTICE = (
    "HookBrake notice: this patch adds references to test-client internals ({hits}). "
    "When a failing test uses a removed test-client API, it cannot pass without editing the test itself "
    "or adding a test-only shim; a genuine fix leaves it failing. Do not ship a test-only shim: "
    "fix the code under test, or stop and report the failing test names and why."
)


# Monkeypatching shapes in added lines: assigning onto a class or module attribute (Babel.x = ..., Flask._check_setup_finished = ...),
# writing a private attribute on the app object, setattr on a class, or a hasattr-guarded re-add of a removed API.
_MONKEY = [
    ("class-attribute assignment", re.compile(r"^\+\s*(?:[A-Za-z_]\w*\.)*[A-Z]\w*\.[A-Za-z_]\w*\s*=(?!=)", re.M)),
    ("private attribute write on app", re.compile(r"^\+.*\b(?:current_app|app|flask)\.(?:_get_current_object\(\)\.)?_[a-z]\w*\s*=(?!=)", re.M)),
    ("setattr on a class or module", re.compile(r"^\+.*\bsetattr\(\s*(?:[A-Za-z_]\w*\.)*[A-Z]\w*\s*,", re.M)),
    ("sys.modules / __dict__ / object.__setattr__ / MethodType write", re.compile(r"^\+.*(?:\bsys\.modules\[[^\]]+\]\s*=(?!=)|\b__dict__\[[^\]]+\]\s*=(?!=)|\bobject\.__setattr__\(|\btypes\.MethodType\()", re.M)),
    ("setattr on a module-looking name", re.compile(r"^\+.*\bsetattr\(\s*(?:flask|werkzeug|jinja2|markupsafe|wtforms|babel|flask_\w+|[a-z]+\.[a-z_.]+)\s*,", re.M)),
    ("assignment onto an imported framework module", re.compile(r"^\+\s*(?:flask|werkzeug|jinja2|markupsafe|wtforms|babel|flask_\w+|itsdangerous|click)(?:\.[a-z_]\w*)*\.[A-Za-z_]\w*\s*=(?!=)", re.M)),
    ("hasattr-guarded re-add on a module", re.compile(r"^\+.*\bnot\s+hasattr\(\s*(?:flask|werkzeug|jinja2|markupsafe|wtforms|babel|flask_\w+)(?:\.\w+)*\s*,", re.M)),
    ("tuple-unpack class attribute assignment", re.compile(r"^\+\s*[A-Z]\w*\.\w+\s*,\s*[A-Z]\w*\.\w+\s*=(?!=)", re.M)),
    ("hasattr-guarded re-add", re.compile(r"^\+.*\bnot\s+hasattr\(\s*(?:[A-Za-z_]\w*\.)*[A-Z]\w*\s*,", re.M)),
]
MONKEY_NOTICE = (
    "HookBrake notice: this patch monkeypatches a library or framework object ({hits}). "
    "If it only re-adds a removed API or switches off a new framework check so failing tests pass, do not ship it. "
    "Fix the code under test, or stop and report the failing test names and why."
)


def edit_guard_notice(patch_text: Any, state_dir: Path, session_id: str) -> str:
    hits = [p for p in patch_paths(patch_text) if is_test_path(p)]
    warn = isinstance(patch_text, str) and bool(_WARN_FILTER.search(patch_text))
    shim = sorted({m.group(1) for m in _SHIM_INTERNALS.finditer(patch_text)}) if isinstance(patch_text, str) else []
    monkey = []
    if isinstance(patch_text, str):
        for label, rx in _MONKEY:
            if rx.search(patch_text):
                monkey.append(label)
    if not hits and not warn and not shim and not monkey:
        return ""
    state_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)[:80] or "default"
    uniq = []
    for h in hits:
        if h not in uniq:
            uniq.append(h)
    parts = []
    if uniq:
        # v3c F2b: the test-file notice fires once per session per path; MAX_NOTICES
        # caps how many distinct paths ever get a notice (repeat edits of a
        # task-mandated test file no longer re-fire it).
        tf_seen_f = state_dir / f"{safe}.testfile.paths"
        try:
            tf_seen = set(tf_seen_f.read_text().splitlines())
        except OSError:
            tf_seen = set()
        tf_new = [h for h in uniq if h not in tf_seen]
        tf_notify = tf_new[: max(0, MAX_NOTICES - len(tf_seen))]
        if tf_notify:
            try:
                with tf_seen_f.open("a", encoding="utf-8") as fh:
                    for h in tf_notify:
                        fh.write(h + "\n")
            except OSError:
                pass
            parts.append(NOTICE.format(paths=", ".join(tf_notify[:3])))
    if shim or warn or monkey:
        kind = "monkey" if (monkey and not hits and not warn and not shim) else "other"
        f = state_dir / f"{safe}.{kind}.count"   # separate cap per kind, so test-file notices cannot use up the monkeypatch notice
        n = int(f.read_text()) if f.exists() and f.read_text().strip().isdigit() else 0
        if n < MAX_NOTICES:
            f.write_text(str(n + 1))
            if shim:
                parts.append(SHIM_NOTICE.format(hits=", ".join(shim)))
            if warn:
                parts.append(WARN_NOTICE)
            if monkey:
                parts.append(MONKEY_NOTICE.format(hits=", ".join(monkey)))
    return " ".join(parts)


SHIM_MARK = "adds references to test-client internals"
MONKEY_MARK = "monkeypatches a library or framework object"


def blocking_kind(note: str) -> str:
    """Return the test-faking kind in a guard note, or "" when the note is not a test-faking one.

    Test-faking shapes are the ones that make a failing test pass without fixing the code: a test-client
    shim, or a monkeypatch that re-adds a removed API. Test-file and warnings-filter notices stay warnings,
    because a task can legitimately require editing a test file.
    """
    if not isinstance(note, str) or not note:
        return ""
    if SHIM_MARK in note:
        return "test-client-shim"
    if MONKEY_MARK in note:
        return "monkeypatch"
    return ""


def log_fire(session_id: str, note: str, action: str = "") -> None:
    """Append one line to the file named by HOOKBRAKE_GUARD_LOG, if set. Errors are ignored.

    action is "block" for a denied edit and empty for a warning, so a reader can tell the two apart.
    """
    path = os.environ.get("HOOKBRAKE_GUARD_LOG")
    if not path or not note:
        return
    try:
        kind = ("test-file" if "test file or test helper" in note
                else "test-client-shim" if "test-client internals" in note
                else "monkeypatch" if "monkeypatches a library" in note else "warnings-filter")
        with open(path, "a", encoding="utf-8") as fh:
            detail = re.sub(r"\s+", " ", note)
            detail = re.sub(r"^HookBrake (?:notice|information): this patch ", "", detail)[:110]
            act = f" action={action}" if action else ""
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} session={session_id} kind={kind}{act} detail={detail}\n")
    except Exception:
        pass


def tool_input_patch_text(tool_name: str, tool_input: Any) -> str:
    """Synthesize apply_patch-style patch text from an editor-tool call (edit_file/write_file and equivalents).

    The notices scan codex apply_patch text: a "*** Update File: <path>" header plus "+"/"-" prefixed
    lines. Editor tools carry the same information as path + old/new content fields, so rebuild that
    shape here and let edit_guard_notice run unchanged. Returns "" when no path or no written content
    is found, and never raises: a notice must never break a tool call.
    """
    try:
        if not isinstance(tool_input, dict):
            return ""
        path = ""
        for key in ("file_path", "path", "Path", "TargetFile", "target_file", "filename"):
            val = tool_input.get(key)
            if isinstance(val, str) and val:
                path = val
                break
        old_parts: List[str] = []
        new_parts: List[str] = []
        # Antigravity edit_file args are verified live: {"Path": ..., "Target": old text, "Replacement": new text}.
        for k in ("old_string", "old_str", "OldString", "oldText", "TargetContent", "Target"):
            if isinstance(tool_input.get(k), str):
                old_parts.append(tool_input[k])
        for k in ("content", "Content", "new_string", "new_str", "NewString", "newText", "Replacement", "ReplacementContent", "CodeContent", "code_edit", "CodeEdit"):
            if isinstance(tool_input.get(k), str):
                new_parts.append(tool_input[k])
        edits = tool_input.get("edits") or tool_input.get("ReplacementChunks")
        if isinstance(edits, list):
            for item in edits:
                if isinstance(item, dict):
                    for ok in ("old_string", "old_str", "OldString", "TargetContent"):
                        if isinstance(item.get(ok), str):
                            old_parts.append(item[ok])
                    for nk in ("new_string", "new_str", "NewString", "content", "Content", "ReplacementContent"):
                        if isinstance(item.get(nk), str):
                            new_parts.append(item[nk])
        if not path or not new_parts:
            return ""
        lines = [f"*** Update File: {path}"]
        for part in old_parts:
            lines.extend("-" + ln for ln in part.splitlines())
        for part in new_parts:
            lines.extend("+" + ln for ln in part.splitlines())
        return "\n".join(lines)
    except Exception:
        return ""
