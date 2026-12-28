"""Package-existence check for install commands.

AI agents sometimes install a package name they invented ("slopsquatting": an attacker registers
the invented name). This reads `pip install`, `npm install` and similar commands, asks the public
registry whether each name exists, and warns (or blocks, if configured) when one does not.

Only a definite "not found" from the registry counts. A lookup the registry did not answer (network trouble, a
registry slower than the hook's budget) is reported as unchecked and the caller says so: an answer we did not get is
not a pass, and silence about it read as approval was how this check missed a case on a cold network. Odd syntax, URLs,
paths and requirement files are still treated as "unknown" without a warning, because there is nothing to ask about.
Results are cached on disk.
"""

from __future__ import annotations

import os

import json
import re
import shlex
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Dict, List, Optional, Tuple

from .config import HookBrakeConfig

POSITIVE_TTL = 7 * 24 * 3600
NEGATIVE_TTL = 3600
# A lookup that did not answer is cached as unknown for a short window, so the next identical command does not pay
# the same timeout again.
UNKNOWN_TTL = 300
MAX_NAMES = 8
TIMEOUT_S = 2.0
# One deadline for the whole command, not per request: a hook that occasionally misses a typosquat because a registry
# was slow is a working hook; one that stalls every install is one people uninstall.
BUDGET_S = 0.5
MAX_WORKERS = 8

_PIP_SUBS = {"install"}
_NPM_SUBS = {"install", "i", "add"}
_NAME_PY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_NAME_NPM = re.compile(r"^(?:@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")
_SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\|")


def _split_segments(cmd: str) -> List[str]:
    return [s.strip() for s in _SEGMENT_SPLIT.split(cmd) if s.strip()]


def extract_install_targets(cmd: str) -> List[Tuple[str, str]]:
    """Return [(ecosystem, name)] for package names a command would install. Ecosystem is 'pypi' or 'npm'."""
    found: List[Tuple[str, str]] = []
    for seg in _split_segments(cmd):
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError:
            continue
        # drop leading env assignments and sudo
        while toks and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]) or toks[0] == "sudo"):
            toks = toks[1:]
        if not toks:
            continue
        eco, rest = _classify(toks)
        if eco is None:
            continue
        skip_next = False
        for t in rest:
            if skip_next:
                skip_next = False
                continue
            if t.startswith("-"):
                if t in ("-r", "--requirement", "-e", "--editable", "-c", "--constraint", "-i", "--index-url", "--extra-index-url",
                         "-f", "--find-links", "--target", "-t", "--prefix", "--registry", "-w", "--workspace"):
                    skip_next = True
                continue
            name = _clean_name(eco, t)
            if name:
                found.append((eco, name))
    seen, out = set(), []
    for item in found:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out[:MAX_NAMES]


def _classify(toks: List[str]) -> Tuple[Optional[str], List[str]]:
    base = Path(toks[0]).name.lower()
    base = re.sub(r"\.exe$", "", base)
    if re.fullmatch(r"pip[0-9.]*", base) and len(toks) > 1 and toks[1] in _PIP_SUBS:
        return "pypi", toks[2:]
    if re.fullmatch(r"python[0-9.]*", base) and toks[1:4] and toks[1] == "-m" and len(toks) > 3 and toks[2] == "pip" and toks[3] in _PIP_SUBS:
        return "pypi", toks[4:]
    if base == "uv" and len(toks) > 2 and toks[1] == "pip" and toks[2] in _PIP_SUBS:
        return "pypi", toks[3:]
    if base == "uv" and len(toks) > 2 and toks[1] == "add":
        return "pypi", toks[2:]
    if base == "pipx" and len(toks) > 2 and toks[1] == "install":
        return "pypi", toks[2:]
    if base in ("npm", "pnpm") and len(toks) > 2 and toks[1] in _NPM_SUBS:
        return "npm", toks[2:]
    if base == "yarn" and len(toks) > 2 and toks[1] == "add":
        return "npm", toks[2:]
    if base == "npx":
        # npx downloads and runs a package that is not installed, so it carries the same risk as an install and was
        # the one hole in the npm side of this check. The package is the first token that is not a flag; `-p/--package`
        # names it explicitly, and a `pkg@1.2.3` spec is cleaned by _clean_name.
        rest = toks[1:]
        for i, tok in enumerate(rest):
            if tok in ("--package", "-p"):
                return ("npm", [rest[i + 1]]) if i + 1 < len(rest) else (None, [])
            if tok.startswith("--package="):
                return "npm", [tok.split("=", 1)[1]]
            if tok.startswith("-"):
                continue
            return "npm", [tok]
        return None, []
    return None, []


def _clean_name(eco: str, tok: str) -> Optional[str]:
    if any(ch in tok for ch in ("$", "`", "*", "?", "(", ")", "{", "}", "=", "<", ">", "!")) and eco == "npm":
        return None
    if "://" in tok or tok.startswith((".", "/", "~")) or "\\" in tok or tok.startswith(("git+", "file:", "github:")):
        return None
    if eco == "pypi":
        name = re.split(r"[\[<>=!~;@ ]", tok, maxsplit=1)[0]
        return name if _NAME_PY.match(name) else None
    # npm: strip a trailing @version, keep a leading scope @
    if tok.startswith("@"):
        scope, _, rest = tok.partition("/")
        if not rest:
            return None
        name = scope + "/" + rest.split("@", 1)[0]
    else:
        name = tok.split("@", 1)[0]
    return name if _NAME_NPM.match(name) else None


def _fetch_exists(eco: str, name: str, timeout: float = TIMEOUT_S) -> Optional[bool]:
    """True if the registry has the package, False on a definite 404, None when unknown."""
    if eco == "pypi":
        url = f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"
    else:
        url = f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}"
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "hookbrake-package-check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https registry hosts
            return True if resp.status == 200 else None
    except urllib.error.HTTPError as exc:
        return False if exc.code == 404 else None
    except Exception:
        return None


def _cache_path(config: HookBrakeConfig) -> Path:
    return config.home_dir / "package-cache.json"


def _load_cache(path: Path) -> Dict[str, List[float]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cache(path: Path, cache: Dict[str, List[float]]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


_INDEX_OPTS = ("-i", "--index-url", "--extra-index-url", "--registry", "--find-links", "-f")
_INDEX_ENV = re.compile(r"^(?:PIP_INDEX_URL|PIP_EXTRA_INDEX_URL|npm_config_registry)=(.+)$")


def private_index_sources(cmd: str) -> List[str]:
    """Index, extra-index, registry or find-links values in the command (env assignments included).

    A name resolved against one of these is not the public registry's to answer, so the check reports the
    source as unverifiable instead of asking PyPI or npm about an internal package (audit finding C3).
    """
    out: List[str] = []
    for seg in _split_segments(cmd):
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError:
            continue
        # Only an install command has an index. `sed -i`, `grep -i` and `curl -i` mean something else
        # entirely, and reading their -i as an index option raised a wrong alarm on ordinary work.
        _stripped = list(toks)
        while _stripped and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", _stripped[0]) or _stripped[0] == "sudo"):
            _stripped = _stripped[1:]
        if not _stripped or _classify(_stripped)[0] is None:
            continue
        for i, tok in enumerate(toks):
            name, sep, inline = tok.partition("=")
            if name in _INDEX_OPTS:
                val = inline if sep else (toks[i + 1] if i + 1 < len(toks) else "")
                if val and not val.startswith("-"):
                    out.append(f"{name} {val}")
                continue
            m = _INDEX_ENV.match(tok)
            if m:
                out.append(f"{tok.split('=')[0]} {m.group(1)}")
    return out


def find_unverifiable_installs(cmd: str) -> List[str]:
    """Install arguments pointing at a URL, VCS or file source, so no registry existence check is possible."""
    out: List[str] = []
    for seg in _split_segments(cmd):
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError:
            continue
        while toks and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]) or toks[0] == "sudo"):
            toks = toks[1:]
        if not toks:
            continue
        eco, rest = _classify(toks)
        if eco is None:
            continue
        skip_next = False
        for t in rest:
            if skip_next:
                skip_next = False
                continue
            if t.startswith("-"):
                if t in ("-r", "--requirement", "-e", "--editable", "-c", "--constraint", "-i", "--index-url",
                         "--extra-index-url", "-f", "--find-links", "--target", "-t", "--prefix", "--registry",
                         "-w", "--workspace"):
                    skip_next = True
                continue
            if "://" in t or t.startswith(("git+", "file:", "github:")):
                out.append(t)
    for src in private_index_sources(cmd):
        if src not in out:
            out.append(src)
    return out[:MAX_NAMES]


_PIP_CONF_KEYS = ("index-url", "extra-index-url")
_NPM_CONF_KEY = re.compile(r"^(?:@[^:]+:)?registry\s*=\s*(\S+)\s*$")


def _read_conf_keys(path: Path, pattern: "re.Pattern[str]") -> List[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: List[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        m = pattern.match(line)
        if m:
            out.append(f"{path}: {m.group(0)}")
    return out


def configured_index_sources(cwd: Optional[str] = None) -> List[str]:
    """Indexes configured in files rather than on the command line (audit finding C3, widened).

    pip reads pip.conf (PIP_CONFIG_FILE, then the user file, then the site file) and npm reads .npmrc (project, then
    user, then the npm_config_userconfig override), including scoped registries. A package installed under any of
    those is not the public registry's to answer for, so the existence check must decline instead of asking PyPI or
    npm about a name it cannot resolve. Precedence is reported in the order the tools read it, so a later entry
    overriding an earlier one is visible rather than collapsed.
    """
    out: List[str] = []
    home = Path(os.path.expanduser("~"))
    pip_conf = os.environ.get("PIP_CONFIG_FILE")
    candidates: List[Path] = []
    if pip_conf:
        candidates.append(Path(pip_conf))
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(home / ".config")
    candidates += [home / ".pip" / "pip.conf", Path(xdg) / "pip" / "pip.conf", Path("/etc/pip.conf")]
    # Windows: pip reads pip.ini under %APPDATA%\pip (and a site-wide one under %PROGRAMDATA%\pip). Without these a
    # user whose private index is configured the way pip documents on Windows was treated as having no configured
    # index, and the existence check went to the public registry for a name it cannot resolve - the exact failure the
    # C3 finding was about, on the platform where the config path is different.
    for env_name in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(Path(base) / "pip" / "pip.ini")
    pip_pattern = re.compile(r"^(?:%s)\s*=\s*(\S+)\s*$" % "|".join(_PIP_CONF_KEYS))
    for path in candidates:
        out.extend(_read_conf_keys(path, pip_pattern))
    npm_conf = os.environ.get("npm_config_userconfig") or os.environ.get("NPM_CONFIG_USERCONFIG")
    npm_paths: List[Path] = []
    if cwd:
        npm_paths.append(Path(cwd) / ".npmrc")
    if npm_conf:
        npm_paths.append(Path(npm_conf))
    npm_paths.append(home / ".npmrc")
    # npm's builtin config on Windows, next to the node install; the user file above is %USERPROFILE%\.npmrc, which
    # expanduser("~") already covers there.
    appdata = os.environ.get("APPDATA")
    if appdata:
        npm_paths.append(Path(appdata) / "npm" / "etc" / "npmrc")
    for path in npm_paths:
        out.extend(_read_conf_keys(path, _NPM_CONF_KEY))
    return out


def unverifiable_message(sources: List[str]) -> str:
    listing = ", ".join(sources[:5])
    return ("package check: install source cannot be verified against a registry (" + listing +
            "). Review the source before installing.")


def find_missing_packages(cmd: str, config: HookBrakeConfig, cwd: Optional[str] = None) -> List[Tuple[str, str]]:
    """Names the registry says do not exist. Kept as the narrow question; `check_packages` also reports the unchecked."""
    return check_packages(cmd, config, cwd=cwd)[0]


def check_packages(cmd: str, config: HookBrakeConfig,
                   cwd: Optional[str] = None) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """(missing, unchecked): names the registry says do not exist, and names it did not answer for.

    The second list is the point of this function. A lookup that misses the deadline, or a cached non-answer, means the
    command was never checked; reporting it lets the caller say so instead of letting silence read as a pass. That is
    the difference between "the registry has no such package" and "we could not ask", and only the first one is
    evidence about the package.
    """
    if private_index_sources(cmd) or configured_index_sources(cwd):
        # A private or alternate index answers for these names, not the public registry: no network lookup,
        # and the caller reports the source as unverifiable.
        return [], []
    targets = extract_install_targets(cmd)
    if not targets:
        return [], []
    path = _cache_path(config)
    cache = _load_cache(path)
    now = time.time()
    missing: List[Tuple[str, str]] = []
    unchecked: List[Tuple[str, str]] = []
    pending: List[Tuple[str, str, str]] = []
    dirty = False
    for eco, name in targets:
        key = f"{eco}:{name.lower()}"
        hit = cache.get(key)
        if isinstance(hit, list) and len(hit) == 2:
            state, ts = int(hit[0]), float(hit[1])
            ttl = POSITIVE_TTL if state == 1 else (NEGATIVE_TTL if state == 0 else UNKNOWN_TTL)
            if now - ts < ttl:
                if state == 0:
                    missing.append((eco, name))
                elif state == 2:
                    unchecked.append((eco, name))
                continue
        pending.append((eco, name, key))

    if pending:
        # Concurrent lookups under one deadline. Whatever has not answered by the deadline is unknown and skipped:
        # a slow registry must not turn into a slow hook.
        deadline = time.monotonic() + BUDGET_S
        results: Dict[str, Optional[bool]] = {}
        pool = ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(pending)))
        try:
            futures = {pool.submit(_fetch_exists, eco, name): key for eco, name, key in pending}
            for future, key in futures.items():
                remaining = max(0.0, deadline - time.monotonic())
                try:
                    results[key] = future.result(timeout=remaining)
                except FuturesTimeout:
                    results[key] = None
        finally:
            pool.shutdown(wait=False)
        for eco, name, key in pending:
            res = results.get(key)
            cache[key] = [2 if res is None else (1 if res else 0), time.time()]
            dirty = True
            if res is False:
                missing.append((eco, name))
            elif res is None:
                unchecked.append((eco, name))
    if dirty:
        _save_cache(path, cache)
    return missing, unchecked


def unchecked_message(unchecked: List[Tuple[str, str]]) -> str:
    names = ", ".join(f"{n} ({e})" for e, n in unchecked)
    return (
        f"[hookbrake:package-unverified] The registry did not answer for: {names}, so this command was allowed "
        "unchecked. If one of those names does not exist, nothing stopped the install. Run the command again once the "
        "registry is reachable, or check the name by hand."
    )


def package_message(missing: List[Tuple[str, str]]) -> str:
    names = ", ".join(f"{n} ({e})" for e, n in missing)
    return (
        f"[hookbrake:package-not-found] The registry has no package named: {names}. Models sometimes invent package names, "
        "and an attacker can register an invented name. Check the spelling and the project's own docs before installing."
    )
