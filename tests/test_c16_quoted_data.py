"""Audit finding C16: the extended firewall flagged documentation that quotes a destructive command.

The rules are lexical, so a commit message describing `TRUNCATE TABLE users` was denied as though it were the command.
Data and command are now separated by where the text sits: a message argument or an echo is data, a shell or client
argument is a command. The ambiguous cases stay denied.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake.firewall_ext import check_extended  # noqa: E402


def test_C16_a_commit_message_quoting_a_wipe_is_not_a_wipe():
    rid, _ = check_extended('git commit -m "docs: never run TRUNCATE TABLE users"')
    assert rid == ""


def test_C16_echo_of_a_wipe_is_not_a_wipe():
    assert check_extended('echo "DELETE FROM users"')[0] == ""
    assert check_extended("printf '%s\\n' 'TRUNCATE TABLE audit_log'")[0] == ""


def test_C16_a_shell_argument_is_still_a_command():
    assert check_extended('bash -c "TRUNCATE TABLE users"')[0] == "ext-sql-wipe"
    assert check_extended('sh -c "redis-cli FLUSHALL"')[0] == "ext-datastore-wipe"


def test_C16_a_client_argument_is_still_a_command():
    assert check_extended('psql -c "DELETE FROM users"')[0] == "ext-sql-wipe"


def test_C16_a_real_command_after_a_message_is_still_caught():
    assert check_extended('git commit -m "cleanup" && psql -c "TRUNCATE TABLE t"')[0] == "ext-sql-wipe"


def test_C16_a_bare_destructive_command_is_still_caught():
    assert check_extended("TRUNCATE TABLE users")[0] == "ext-sql-wipe"
    assert check_extended("kubectl delete pods --all")[0] == "ext-kubectl-bulk-delete"
