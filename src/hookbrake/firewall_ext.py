"""Extra destructive-command rules (optional, `extended_firewall = true`).

Covers gaps measured in the default and strict rule sets: Windows cmd deletes, cloud resource deletes
(AWS, gcloud, Azure), kubectl bulk deletes, SQL TRUNCATE / DELETE without WHERE, Redis and MongoDB wipes,
docker volume removal, recursive deletes from the filesystem root or home, and shred on key files.
Regex rules like the rest of the firewall: NOT a shell parser or a sandbox, and they can be bypassed.
Every pattern is bounded and linear (no nested open-ended repeats).
"""

from __future__ import annotations

import re
from typing import List, Tuple

_HOME = r"(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%|%HOMEPATH%|\$env:USERPROFILE)"
_WIN_ROOT = r"(?:[A-Za-z]:\\?(?=\s|$|\*)|[A-Za-z]:\\(?:Users|Windows|Program Files)\b|%SYSTEMROOT%|%WINDIR%|%USERPROFILE%)"
_Q = r"""['"]?"""

RULES: List[Tuple[str, re.Pattern, str]] = [
    ("ext-cmd-delete-root", re.compile(
        r"(?:\b(?:rd|rmdir)\s+(?:/[sq]\s+){1,3}" + _Q + _WIN_ROOT + r"|\bdel\s+(?:/[fsqaFSQA]\s+){1,4}" + _Q + _WIN_ROOT + r"|\bformat\s+[A-Za-z]:)", re.IGNORECASE),
        "Windows recursive delete or format of a drive, system folder or home."),
    ("ext-aws-s3-destroy", re.compile(
        r"\baws\s+s3\s+(?:rm|rb)\b[^\n;|&]{0,200}(?:--recursive\b|--force\b)", re.IGNORECASE),
        "aws s3 rm --recursive or rb --force deletes a whole prefix or bucket."),
    ("ext-aws-destroy", re.compile(
        r"\baws\s+(?:rds\s+delete-db-(?:instance|cluster)|ec2\s+terminate-instances|dynamodb\s+delete-table|cloudformation\s+delete-stack|eks\s+delete-cluster|s3api\s+delete-bucket|iam\s+delete-(?:user|role))\b", re.IGNORECASE),
        "AWS command that deletes a database, server, table, stack, cluster, bucket or identity."),
    ("ext-gcloud-azure-destroy", re.compile(
        r"\bgcloud\s+(?:projects|sql\s+instances|compute\s+instances|container\s+clusters|spanner\s+instances|firestore\s+databases)\s+delete\b|\baz\s+(?:vm|sql\s+(?:server|db)|aks|storage\s+account|keyvault|webapp)\s+delete\b", re.IGNORECASE),
        "Cloud command that deletes a project, database, server or cluster."),
    ("ext-kubectl-bulk-delete", re.compile(
        r"\bkubectl\s+delete\b[^\n;|&]{0,200}?(?:--all\b|--all-namespaces\b|\s-A\b)"
        r"|\bkubectl\s+delete\s+(?:namespace|ns|deploy(?:ment)?|statefulset|sts|daemonset|ds|service|svc|"
        r"ingress|pvc|pv|persistentvolumeclaim|persistentvolume|job|cronjob)\b", re.IGNORECASE),
        "kubectl delete of a whole namespace or of the objects a service runs on."),
    ("ext-sql-wipe", re.compile(
        r"\bTRUNCATE\s+(?:TABLE\s+)?[\w\"`.]+|\bDELETE\s+FROM\s+[\w\"`.]+?\s*(?:;|\"|'|$)"
        r"|\bDROP\s+(?:TABLE|DATABASE|SCHEMA|VIEW)\b", re.IGNORECASE),
        "SQL TRUNCATE, DROP, or DELETE FROM with no WHERE clause."),
    ("ext-datastore-wipe", re.compile(
        r"\b(?:redis-cli\b[^\n;|&]{0,100}\s)?FLUSH(?:ALL|DB)\b|\bdb(?:\.\w+)?\.drop(?:Database)?\s*\("
        # `docker image prune` and `docker network prune` are routine housekeeping; volumes and `system prune` are not.
        r"|\bdocker\s+(?:volume|system)\s+prune\b"
        r"|\bdocker\s+volume\s+rm\b", re.IGNORECASE),
        "Wipes a Redis or MongoDB dataset, prunes docker data, or removes volumes."),
    ("ext-find-delete-root", re.compile(
        r"\bfind\s+(?:/|" + _HOME + r")(?:\s|/\s)[^\n;|&]{0,200}?-delete\b", re.IGNORECASE),
        "find -delete starting at the filesystem root or home."),
    ("ext-shred-keys", re.compile(
        # No quotes in the gap: the sensitive path must be shred's own argument, not a path further along the line
        # (`script -qc 'shred -u src/app.py /tmp/out' /dev/null` matched on script's output file, not shred's target).
        r"\bshred\b[^\n;|&\"']{0,100}?(?:\.ssh|\.aws|\.gnupg|\.kube|/etc/|/dev/)", re.IGNORECASE),
        "shred on key, credential or device files."),
]


# Audit finding C16: these rules are lexical, so `git commit -m "docs: never run TRUNCATE TABLE users"` was flagged
# as a database wipe. The distinction that matters is data versus command: text inside a message argument or an echo is
# data, text inside a shell or a client's -c argument is a command. Only the former is masked before matching, so an
# ambiguous real command stays denied.
_MESSAGE_FLAG = re.compile(
    r"(?:^|[\s=])(?:-m|--message|-F|--file|--body|--title|--description|--summary|--notes?)(?:=|\s+)$")
_DATA_COMMAND = re.compile(
    r"(?:^|[;&|(]\s*)(?:echo|printf|cat|tee|grep|egrep|fgrep|rg|ag|ack|git\s+commit|git\s+tag|git\s+notes|"
    r"gh\s+pr\s+create|gh\s+issue\s+create|gh\s+release\s+create)\b")


def _quoted_spans(cmd: str) -> List[Tuple[int, int, int]]:
    """(start, end, segment_start) for each quoted span, honouring backslash escapes."""
    spans: List[Tuple[int, int, int]] = []
    i = 0
    seg = 0
    while i < len(cmd):
        ch = cmd[i]
        if ch in ";|&(":
            seg = i + 1
        if ch in "'\"":
            j = i + 1
            while j < len(cmd):
                if cmd[j] == "\\" and ch == '"':
                    j += 2
                    continue
                if cmd[j] == ch:
                    break
                j += 1
            spans.append((i, min(j + 1, len(cmd)), seg))
            i = j + 1
            continue
        i += 1
    return spans


def _mask_data_spans(cmd: str) -> str:
    """Replace quoted spans that are message data or echo text with a placeholder, keeping everything else."""
    out = cmd
    for start, end, seg in reversed(_quoted_spans(cmd)):
        prefix = cmd[seg:start]
        # A quoted verb is still the verb: `"echo" 'DROP DATABASE prod'` prints the text, it does not run it, and
        # testing the prefix with its quotes left in made the mask miss it.
        plain_prefix = prefix.replace('"', "").replace("'", "")
        if _MESSAGE_FLAG.search(prefix) or _DATA_COMMAND.search(plain_prefix + " ") \
                or _DATA_COMMAND.search(prefix + " "):
            out = out[:start] + '""' + out[end:]
    return out


def check_extended(cmd: str, search_only: bool = False) -> Tuple[str, str]:
    """Return (rule_id, message) for the first matching rule, or ("", "").

    Quoted message and echo data is masked first, so documentation that quotes a destructive command is not treated as
    one. A destructive command inside a shell or client argument is not masked and still matches.
    """
    # A comment is not a command: a line the shell discards must not be judged as one.
    lines = [ln for ln in cmd.splitlines() if not ln.lstrip().startswith("#")]
    if not lines:
        return "", ""
    masked = _mask_data_spans("\n".join(lines))
    for rule_id, pat, msg in RULES:
        if search_only and rule_id in ("ext-sql-wipe", "ext-datastore-wipe"):
            continue
        if pat.search(masked):
            return rule_id, msg
    return "", ""
