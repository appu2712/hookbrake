"""Owner-only means owner-only on Windows too, not just where `chmod 0o600` works.

On POSIX the guarantee is the mode bits, and a file at 0600 owned by the current user is owner-only.
On Windows `chmod` only toggles the read-only bit: the permissions are a discretionary ACL inherited
from the directory, so a record written into a user's profile can be readable by another account
while `chmod` reports success and a mode assertion says 0600-shaped things about a number that does
not mean permissions at all (33206 & 0o777 is 0o666 on every writable Windows file).

These tests read the guarantee back through the same function the product uses, so they check what
the platform will actually enforce rather than what a mode number suggests.
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from hookbrake import config, configui, session_dedup
from hookbrake.owneronly import is_owner_only, restrict_to_owner

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits and chmod")


def test_restrict_to_owner_establishes_the_guarantee(tmp_path):
    target = tmp_path / "record.txt"
    target.write_text("delivered output", encoding="utf-8")
    target.chmod(0o644)

    assert restrict_to_owner(target) is True
    assert is_owner_only(target) is True


@posix_only
def test_posix_still_uses_the_mode_bits(tmp_path):
    target = tmp_path / "record.txt"
    target.write_text("delivered output", encoding="utf-8")

    assert restrict_to_owner(target) is True

    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert target.stat().st_uid == os.getuid()


@posix_only
def test_a_group_readable_file_is_not_owner_only(tmp_path):
    target = tmp_path / "record.txt"
    target.write_text("delivered output", encoding="utf-8")
    target.chmod(0o640)

    assert is_owner_only(target) is False


def test_a_missing_file_is_not_owner_only(tmp_path):
    assert is_owner_only(tmp_path / "never-written.txt") is False


@pytest.mark.skipif(os.name != "nt", reason="the ACL is the Windows mechanism")
def test_windows_reports_a_second_principal_as_not_owner_only(tmp_path):
    target = tmp_path / "record.txt"
    target.write_text("delivered output", encoding="utf-8")
    assert restrict_to_owner(target) is True

    # Grant the local Users group read access, which an owner-only file must not have.
    added = subprocess.run(["icacls", str(target), "/grant", "*S-1-5-32-545:(R)"],
                           capture_output=True, text=True)
    if added.returncode != 0:
        pytest.skip(f"icacls could not add an entry here: {added.stderr.strip()[:200]}")

    assert is_owner_only(target) is False


@pytest.mark.skipif(os.name != "nt", reason="the ACL is the Windows mechanism")
def test_windows_guarantee_is_an_acl_not_a_mode_bit(tmp_path):
    target = tmp_path / "record.txt"
    target.write_text("delivered output", encoding="utf-8")

    assert restrict_to_owner(target) is True

    listing = subprocess.run(["icacls", str(target)], capture_output=True, text=True)
    assert listing.returncode == 0, listing.stderr[:300]
    # Protected: the entries were replaced rather than inherited from the parent directory.
    assert "(I)" not in listing.stdout, listing.stdout


def test_the_config_the_user_writes_is_owner_only(tmp_path, monkeypatch):
    home = tmp_path / "hb"
    home.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    path = home / "config.toml"
    path.write_text("redact_secrets = true\n", encoding="utf-8")

    configui.set_value(config.load_config(), "action_log", True)

    assert is_owner_only(path) is True


def test_the_session_delivery_record_is_owner_only(tmp_path):
    store = session_dedup.SessionStore(tmp_path / "sessions.json")
    store.record("s1", "delivered output", "pytest -q")
    store.save()

    assert is_owner_only(store.path) is True
