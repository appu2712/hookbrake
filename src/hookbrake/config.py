"""Configuration loader for HookBrake (Python 3.10+ zero-dependency)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]


def _default_home() -> Path:
    env_home = os.environ.get("HOOKBRAKE_HOME")
    if env_home:
        return Path(env_home)
    return Path.home() / ".hookbrake"


def _parse_toml_fallback(text: str) -> Dict[str, Any]:
    """Minimal key=value / section TOML subset parser for Python 3.10 compatibility."""
    root: Dict[str, Any] = {}
    current = root
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            target = root
            for part in section.split("."):
                target = target.setdefault(part.strip(), {})
            current = target
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip()
        if val.lower() == "true":
            current[key] = True
        elif val.lower() == "false":
            current[key] = False
        elif (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            current[key] = val[1:-1]
        else:
            try:
                current[key] = int(val)
            except ValueError:
                try:
                    current[key] = float(val)
                except ValueError:
                    current[key] = val
    return root


def _read_toml_file(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = path.read_bytes().decode("utf-8", errors="replace")
        if tomllib is not None:
            return tomllib.loads(raw)
        return _parse_toml_fallback(raw)
    except Exception as exc:
        sys.stderr.write(f"[hookbrake] Warning: ignoring malformed config '{path}': {exc}\n")
        return {}


@dataclass
class HookBrakeConfig:
    """Runtime policy and threshold configuration for HookBrake."""

    max_identical_retries: int = 3
    max_unchanged_rereads: int = 3
    max_ping_pong_cycles: int = 4
    compact_threshold_chars: int = 4000
    redact_secrets: bool = True
    block_destructive_commands: bool = True
    block_exfiltration: bool = True
    strict_tests: bool = False
    check_test_tampering: bool = True
    home_dir: Path = field(default_factory=_default_home)
    custom_block_patterns: List[str] = field(default_factory=list)

    @property
    def db_path(self) -> Path:
        env_db = os.environ.get("HOOKBRAKE_DB")
        if env_db:
            return Path(env_db)
        return self.home_dir / "state.db"

    @property
    def artifacts_dir(self) -> Path:
        return self.home_dir / "artifacts"


def load_config(cwd: str | Path | None = None) -> HookBrakeConfig:
    """Load configuration merging global (~/.hookbrake/config.toml) and local (hookbrake.toml)."""
    cfg = HookBrakeConfig()
    merged: Dict[str, Any] = {}

    global_cfg = cfg.home_dir / "config.toml"
    if global_cfg.is_file():
        merged.update(_read_toml_file(global_cfg))

    search_dir = Path(cwd) if cwd else Path.cwd()
    local_cfg = search_dir / "hookbrake.toml"
    if local_cfg.is_file():
        local_data = _read_toml_file(local_cfg)
        for k, v in local_data.items():
            if isinstance(v, dict) and isinstance(merged.get(k), dict):
                merged[k].update(v)
            else:
                merged[k] = v

    # Flatten nested [hookbrake] or [circuit_breaker] / [firewall] / [compactor] sections
    flat: Dict[str, Any] = {}
    for k, v in merged.items():
        if isinstance(v, dict):
            flat.update(v)
        else:
            flat[k] = v

    for field_name in (
        "max_identical_retries",
        "max_unchanged_rereads",
        "max_ping_pong_cycles",
        "compact_threshold_chars",
        "redact_secrets",
        "block_destructive_commands",
        "block_exfiltration",
        "strict_tests",
        "check_test_tampering",
        "custom_block_patterns",
    ):
        if field_name in flat:
            setattr(cfg, field_name, flat[field_name])

    return cfg
