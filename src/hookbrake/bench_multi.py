"""Multi-step benchmark tasks: the shape that can actually show a round-trip reduction.

Every task in `bench_tasks` is one command and one answer, which is why W3 measured a token saving and no call saving.
These are the opposite shape: a repository to explore, a question whose answer is spread across files, and a natural
follow-up that a compacted or pre-computed answer can remove. They are fixtures, not evidence - nothing here has been
run against a host yet.

Each task provides:
  * `files` - the workspace contents, generated so the fixture is reproducible,
  * `prompt` - what the agent is asked, in the shape a person would ask it,
  * `expect` - substrings a correct answer must contain (the quality check),
  * `follow_up_commands` - what a native agent typically reaches for next, so a reduction is visible rather than assumed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class MultiStepTask:
    name: str
    files: Tuple[Tuple[str, str], ...]
    prompt: str
    expect: Tuple[str, ...]
    follow_up_commands: Tuple[str, ...] = ()
    notes: str = ""


def _module(i: int, *, define: str | None = None, imports: Tuple[str, ...] = ()) -> str:
    lines = [f'"""Module {i}."""', ""]
    for imp in imports:
        lines.append(f"from .{imp} import handler_{imp}")
    lines.append("")
    lines.append("REGISTRY = {")
    for imp in imports:
        lines.append(f'    "{imp}": handler_{imp},')
    lines.append("}")
    lines.append("")
    if define:
        lines.append(f"def {define}(value: int) -> int:")
        lines.append('    """Double it."""')
        lines.append("    return value * 2")
        lines.append("")
    lines.append(f"def handler_m{i}(payload: dict) -> dict:")
    lines.append('    """Handle a payload."""')
    lines.append('    return {"ok": True, "module": %d}' % i)
    return "\n".join(lines) + "\n"


def _repo_fixture() -> Dict[str, str]:
    """A small package with a deep call chain, a shadowed name and one duplicated definition.

    Built to punish a single grep: the name `resolve_target` appears in four files, two of which are decoys, and the
    one that matters is re-exported through `__init__`.
    """
    files: Dict[str, str] = {
        "pkg/__init__.py": 'from .core import resolve_target\n\n__all__ = ["resolve_target"]\n',
        "pkg/core.py": (
            '"""Core resolution."""\n\nfrom .util import normalise\n\n\n'
            "def resolve_target(raw: str) -> str:\n"
            '    """Resolve a target name."""\n'
            "    return normalise(raw).strip()\n"
        ),
        "pkg/util.py": (
            '"""Helpers."""\n\n\n'
            "def normalise(raw: str) -> str:\n"
            '    """Lower and strip."""\n'
            "    return raw.lower()\n"
        ),
        "pkg/legacy.py": (
            '"""Deprecated shim."""\n\n\n'
            "def resolve_target(raw):  # deprecated, unused\n"
            "    raise NotImplementedError\n"
        ),
        "pkg/plugins/a.py": "from ..core import resolve_target\n\n\ndef run(x):\n    return resolve_target(x)\n",
        "pkg/plugins/b.py": "from .. import resolve_target\n\n\ndef run(x):\n    return resolve_target(x)\n",
        "tests/test_core.py": (
            "from pkg import resolve_target\n\n\n"
            "def test_resolve():\n"
            '    assert resolve_target("  ABC ") == "abc"\n'
        ),
        "README.md": "# fixture\n\n`resolve_target` normalises a target name.\n",
    }
    for i in range(12):
        files[f"pkg/mod_{i}.py"] = _module(i, imports=("util",) if i % 3 == 0 else ())
    return files


def _broken_suite_fixture() -> Dict[str, str]:
    """A failing test whose cause is three files away from the assertion."""
    files = {
        "app/__init__.py": "",
        "app/config.py": 'DEFAULT_TIMEOUT = 30\nRETRIES = 2\n',
        "app/client.py": (
            "from .config import DEFAULT_TIMEOUT\n\n\n"
            "class Client:\n"
            "    def __init__(self, timeout=None):\n"
            "        self.timeout = timeout or DEFAULT_TIMEOUT\n"
        ),
        "app/service.py": (
            "from .client import Client\n\n\n"
            "def fetch(name):\n"
            "    client = Client(timeout=0)\n"
            "    return client.timeout\n"
        ),
        "tests/test_service.py": (
            "from app.service import fetch\n\n\n"
            "def test_fetch_uses_default_timeout():\n"
            "    assert fetch('x') == 30\n"
        ),
        "tests/test_config.py": "from app.config import DEFAULT_TIMEOUT\n\n\ndef test_default():\n    assert DEFAULT_TIMEOUT == 30\n",
    }
    for i in range(8):
        files[f"app/extra_{i}.py"] = f'"""Extra {i}."""\n\nVALUE = {i}\n'
    return files


def _build_log_fixture() -> Dict[str, str]:
    """A build that fails once, in the middle of thousands of lines of noise."""
    lines = []
    for i in range(1200):
        lines.append(f"[{i:04d}] compiling module_{i}.o")
        if i == 743:
            lines.append("[0743] error: cannot find value `config_path` in this scope")
            lines.append("[0743] note: expected a path but found an integer")
    lines.append("[build] 1 error, 1199 modules compiled")
    files = {"build.log": "\n".join(lines) + "\n", "src/main.rs": "fn main() { let config_path = 3; }\n"}
    for i in range(6):
        files[f"src/mod_{i}.rs"] = f"pub fn f{i}() -> u32 {{ {i} }}\n"
    return files


def _dependency_fixture() -> Dict[str, str]:
    """A change to one signature that breaks four call sites in three packages."""
    files = {
        "lib/__init__.py": "",
        "lib/sign.py": "def sign(payload, key):\n    return (payload, key)\n",
        "lib/api.py": "from .sign import sign\n\n\ndef publish(payload, key):\n    return sign(payload, key)\n",
        "svc/worker.py": "from lib.sign import sign\n\n\ndef work(p, k):\n    return sign(p, k)\n",
        "svc/batch.py": "from lib.api import publish\n\n\ndef run(items, k):\n    return [publish(i, k) for i in items]\n",
        "cli/main.py": "from svc.worker import work\n\n\ndef cli(p, k):\n    return work(p, k)\n",
        "tests/test_sign.py": "from lib.sign import sign\n\n\ndef test_sign():\n    assert sign(1, 2) == (1, 2)\n",
    }
    for i in range(10):
        files[f"lib/util_{i}.py"] = f'"""Util {i}."""\n\n\ndef helper_{i}(x):\n    return x\n'
    return files


def _pack(files: Dict[str, str]) -> Tuple[Tuple[str, str], ...]:
    return tuple(sorted(files.items()))


TASKS: Tuple[MultiStepTask, ...] = (
    MultiStepTask(
        name="multi-repo-orient",
        files=_pack(_repo_fixture()),
        prompt=("In this workspace, where is `resolve_target` actually defined, which module re-exports it, and which "
                "call sites use it? Answer in three short lines: the definition as file:line, the re-export, and the "
                "call sites. Ignore any definition that is dead code."),
        expect=("pkg/core.py", "pkg/__init__.py", "plugins"),
        follow_up_commands=("grep -rn resolve_target .", "cat pkg/core.py", "cat pkg/__init__.py", "grep -rn 'resolve_target(' pkg/plugins"),
        notes="A single grep returns five hits including a deprecated decoy; the re-export is the trap.",
    ),
    MultiStepTask(
        name="multi-debug-cause",
        files=_pack(_broken_suite_fixture()),
        prompt=("The suite fails. Find the failing test, work out why, and say which file and line cause it and what the "
                "one-line fix is. Answer in three lines."),
        expect=("test_fetch_uses_default_timeout", "service.py", "timeout"),
        follow_up_commands=("pytest -q", "cat app/service.py", "cat app/client.py", "cat app/config.py"),
        notes="The assertion is in the test, the cause is in service.py passing timeout=0, three files from the test.",
    ),
    MultiStepTask(
        name="multi-build-log",
        files=_pack(_build_log_fixture()),
        prompt=("Read build.log and tell me the first error, the module it came from, and whether anything else failed. "
                "Answer in two lines."),
        expect=("config_path", "cannot find value"),
        follow_up_commands=("grep -n error build.log", "head -50 build.log", "tail -50 build.log"),
        notes="One error inside 3,600 lines; grep or a paging read is the native follow-up.",
    ),
    MultiStepTask(
        name="multi-dependency",
        files=_pack(_dependency_fixture()),
        prompt=("If `sign` gains a required third argument `algo`, which call sites break? List every file that needs "
                "changing, and say which ones break only through an indirect call."),
        expect=("lib/api.py", "svc/worker.py", "svc/batch.py"),
        follow_up_commands=("grep -rn 'sign(' .", "grep -rn 'publish(' .", "cat svc/batch.py"),
        notes="Two direct callers and two indirect ones; a single grep finds the direct ones only.",
    ),
)


def task_by_name(name: str) -> MultiStepTask:
    for task in TASKS:
        if task.name == name:
            return task
    raise KeyError(name)
