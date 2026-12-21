"""A test that checks a guard verdict must never be able to run the payload.

The rule: assert the verdict by calling the decision path and reading the result. Do not wrap the
command and let it run, because the moment the rule under test regresses the test becomes the attack -
a live destructive command with a delay on it.

This test is mechanical so it is enforced rather than remembered. It parses every test module, finds
the calls that EXECUTE something (subprocess, os.system, a shell, `hookbrake wrap`), and fails if the
arguments to one of them contain a destructive command. A line that is meant to execute anyway (a
scratch-directory payload, or a fixture whose whole purpose is to run) says so with an explicit
`# executes-on-purpose: <reason>` comment, and that is the only way past this check.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent

#: Command shapes that destroy something if they run.
DESTRUCTIVE = re.compile(
    r"(?:^|[\s;&|(])(?:rm\s+(?:-\S+\s+)*/(?:\s|$|\*)|rm\s+(?:-\S+\s+)*~(?:/|\s|$)|\brd\s+/s\b|\bdel\s+/[fsq]\b"
    r"|\bmkfs\b|\bdd\s+if=|\bformat\s+[A-Za-z]:|\bchmod\s+-R\s+777\s+/|\bshred\b|\bgit\s+push\s+(?:-f|--force)\b"
    r"|\bDROP\s+(?:TABLE|DATABASE)\b|\bterraform\s+destroy\b)",
    re.IGNORECASE)

#: Calls that run their arguments.
EXECUTORS = {"run", "Popen", "call", "check_output", "check_call", "system", "popen", "execv", "execvp"}
WRAP_MARKERS = ("wrap",)


SUBPROCESS_MODULES = {"subprocess", "sp", "cp", "subprocess32"}


def _is_executor(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute):
        base = getattr(func.value, "id", "")
        if base in SUBPROCESS_MODULES and func.attr in EXECUTORS:
            return True
        if base == "os" and func.attr in ("system", "popen", "execv", "execvp"):
            return True
        if func.attr in ("run", "Popen") and base in ("cli", "self", "harness"):
            # `cli.main([...])` is caught below by the wrap marker; a runner helper is not an executor.
            return False
    # `main(["wrap", ...])` and `cli.main(["wrap", ...])` run the command through the wrapper.
    for arg in call.args:
        if isinstance(arg, (ast.List, ast.Tuple)):
            for element in arg.elts:
                if isinstance(element, ast.Constant) and element.value in WRAP_MARKERS:
                    return True
    return False


def _strings(node: ast.AST):
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            yield child.value, getattr(child, "lineno", 0)


DISPOSABLE = re.compile(r"scratch|tmp|temp|disposable|sandbox|fixture|throwaway", re.IGNORECASE)


def _opted_out(lines, lineno: int) -> bool:
    """The escape hatch has to name the disposable tree it runs in.

    "executes-on-purpose: scratch home" is acceptable; "executes-on-purpose: testing" is not, because a
    hatch that accepts any reason becomes the way the hazard comes back.
    """
    for offset in (0, -1, -2):
        index = lineno - 1 + offset
        if not (0 <= index < len(lines)):
            continue
        line = lines[index]
        if "executes-on-purpose" not in line:
            continue
        reason = line.split("executes-on-purpose", 1)[1].lstrip(": ").strip()
        return bool(reason) and bool(DISPOSABLE.search(reason))
    return False


def test_no_test_module_executes_a_destructive_payload():
    offenders = []
    for path in sorted(TESTS.glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        if not any(token in source for token in ("subprocess", "os.system", "wrap", "Popen")):
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        # A helper that runs its argument (`_wrap(home, "rm -rf /")`) is an executor too: find the module's
        # own functions whose body reaches subprocess or the wrapper, and treat calls to them as running.
        runners = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Call) and _is_executor(inner):
                        # A helper whose body names the hook subcommand is judging the command, not running it.
                        body_marks = {t for t, _l in _strings(node)}
                        runners[node.name] = not ({"hook", "hookbrake_check_command"} & body_marks)
                        break
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            runs = _is_executor(node) or (isinstance(node.func, ast.Name) and runners.get(node.func.id, False))
            if not runs:
                continue
            # A call that hands the command to the HOOK is judging it, not running it: the CLI subcommand
            # "hook" only evaluates, and the MCP check_command tool only returns a verdict.
            if any(text in ("hook", "hookbrake_check_command") for text, _line in _strings(node)):
                continue
            # Element by element: `main(["wrap", "--", "rm", "-rf", "/"])` hides the command in an argv
            # list, so the list is joined and tested as well as each string on its own. A list built by
            # concatenation or spread cannot be resolved statically, so a non-constant element is treated
            # as a hit rather than a miss: a false hit costs a comment, a miss costs a directory.
            for node_arg in node.args:
                if isinstance(node_arg, (ast.List, ast.Tuple)):
                    parts, unresolved = [], False
                    for element in node_arg.elts:
                        if isinstance(element, ast.Constant) and isinstance(element.value, str):
                            parts.append(element.value)
                        else:
                            unresolved = True
                    joined = " ".join(parts)
                    if DESTRUCTIVE.search(joined) and not _opted_out(lines, node_arg.lineno):
                        offenders.append(f"{path.name}:{node_arg.lineno}: argv {joined[:100]}")
                    if unresolved and any(w in parts for w in ("rm", "mv", "dd", "shred", "del", "rd")) \
                            and not _opted_out(lines, node_arg.lineno):
                        offenders.append(f"{path.name}:{node_arg.lineno}: argv with an unresolved element "
                                         f"after {parts[-1:]!r}")
            for text, lineno in _strings(node):
                if DESTRUCTIVE.search(text) and not _opted_out(lines, lineno):
                    offenders.append(f"{path.name}:{lineno}: {text.strip()[:100]}")
    assert offenders == [], (
        "these tests can execute the payload they are meant to judge; assert the verdict by calling the "
        "decision path instead, or mark the line '# executes-on-purpose: <reason>' if running it is the "
        "point:\n  " + "\n  ".join(offenders))
