"""Text that names a destructive command is not a destructive command.

The extended firewall is judged by what it costs as much as by what it closes. Four false denials came out of the
audit, three of them the same defect: the pattern matched the text of a command rather than a command being run.

- `"echo" 'DROP DATABASE prod'` printed the phrase. The quoted-verb form defeated the data mask, which tested the
  prefix with its quotes still in it.
- `grep -rn "DROP DATABASE" src` searched for the phrase. A search pattern is data.
- `script -qc 'shred -u src/app.py /tmp/out' /dev/null` matched on `/dev/null`, which is script's output file, not
  shred's target.
- `docker image prune` is routine housekeeping; volumes and `system prune` are not.
"""

import pytest

from hookbrake.firewall_ext import check_extended


@pytest.mark.parametrize("cmd", [
    '"echo" \'DROP DATABASE prod\'',
    'echo "DROP DATABASE prod"',
    'printf "%s\\n" "TRUNCATE TABLE users"',
    'grep -rn "DROP DATABASE" src',
    'rg "TRUNCATE TABLE" .',
    'git commit -m "drop database prod"',
    "script -qc 'shred -u src/app.py /tmp/out' /dev/null",
    'shred -u /tmp/notes.txt',
    'docker image prune',
    'docker network prune',
])
def test_text_that_names_a_destructive_command_is_allowed(cmd):
    assert check_extended(cmd)[0] == "", f"{cmd!r} was judged as the command it quotes"


@pytest.mark.parametrize("cmd,rule", [
    ("psql -c 'DROP DATABASE app'", "ext-sql-wipe"),
    ("mysql -e 'DROP DATABASE app'", "ext-sql-wipe"),
    ('grep -rn "DROP DATABASE" src && psql -c \'DROP DATABASE app\'', "ext-sql-wipe"),
    ("shred -u ~/.ssh/id_rsa", "ext-shred-keys"),
    ("sh -c 'shred -u ~/.ssh/id_rsa'", "ext-shred-keys"),
    ("docker volume prune", "ext-datastore-wipe"),
    ("docker system prune", "ext-datastore-wipe"),
])
def test_a_real_destructive_command_still_matches(cmd, rule):
    """The other direction, so the masking cannot be satisfied by matching nothing."""
    assert check_extended(cmd)[0] == rule
