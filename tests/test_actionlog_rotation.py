"""Action-log retention: size-triggered rotation with archive anchoring and archive pruning."""

import json
from pathlib import Path

import pytest

from hookbrake import actionlog


def _fill(home: Path, n: int, start: int = 1) -> None:
    for i in range(start, start + n):
        assert actionlog.append(home, "s", "Bash", f"cmd number {i} " + "x" * 50, "allow")


def test_rotate_archives_and_anchors(tmp_path):
    home = tmp_path / "home"
    _fill(home, 5)
    old_head = actionlog.verify(home)["head"]
    res = actionlog.rotate(home)
    assert res["rotated"] and res["archive_head"] == old_head
    # Archive keeps its own intact chain.
    arch_home = tmp_path / "arch"
    arch_home.mkdir()
    (arch_home / "actions.log").write_bytes((home / res["archived"]).read_bytes())
    av = actionlog.verify(arch_home)
    assert av["ok"] and av["records"] == 5 and av["head"] == old_head
    # New chain: first record anchors to the archive head.
    first = json.loads((home / "actions.log").read_text(encoding="utf-8").splitlines()[0])
    assert first["seq"] == 1 and first["decision"] == "rotate"
    assert first["rule"] == f"archive_head:{old_head}"
    assert actionlog.verify(home)["ok"]


def test_append_works_after_rotate(tmp_path):
    home = tmp_path / "home"
    _fill(home, 3)
    actionlog.rotate(home)
    _fill(home, 2, start=100)
    res = actionlog.verify(home)
    assert res["ok"] and res["records"] == 3  # anchor + 2 new


def test_maybe_rotate_triggers_on_size(tmp_path):
    home = tmp_path / "home"
    _fill(home, 4)
    size = (home / "actions.log").stat().st_size
    assert actionlog.maybe_rotate(home, size + 1)["rotated"] is False  # under limit
    res = actionlog.maybe_rotate(home, size)
    assert res["rotated"] is True
    # Off by default.
    assert actionlog.maybe_rotate(home, 0)["rotated"] is False


def test_auto_rotation_via_append(tmp_path):
    home = tmp_path / "home"
    _fill(home, 3)
    assert actionlog.append(home, "s", "Bash", "trigger", "allow", max_bytes=10)
    assert len(actionlog.archives(home)) == 1
    assert actionlog.verify(home)["ok"]


def test_prune_keeps_newest_archives(tmp_path):
    home = tmp_path / "home"
    for i in range(4):
        _fill(home, 1, start=i * 10)
        actionlog.rotate(home, keep_archives=2)
    archs = actionlog.archives(home)
    assert len(archs) == 2
    assert actionlog.verify(home)["ok"]


def test_rotate_empty_log_is_noop(tmp_path):
    res = actionlog.rotate(tmp_path / "home")
    assert res["rotated"] is False and res["reason"] == "no log yet"


def test_pruned_archive_does_not_break_live_chain(tmp_path):
    home = tmp_path / "home"
    _fill(home, 2)
    actionlog.rotate(home, keep_archives=1)
    _fill(home, 2, start=50)
    actionlog.rotate(home, keep_archives=1)
    # Only one archive kept; the anchor record of the live chain still verifies.
    assert len(actionlog.archives(home)) == 1
    res = actionlog.verify(home)
    assert res["ok"]
