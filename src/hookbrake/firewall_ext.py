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
        r"|\bdocker\s+(?:volume|system|container|image|network|builder)\s+prune\b"
        r"|\bdocker\s+volume\s+rm\b", re.IGNORECASE),
        "Wipes a Redis or MongoDB dataset, prunes docker data, or removes volumes."),
    ("ext-find-delete-root", re.compile(
        r"\bfind\s+(?:/|" + _HOME + r")(?:\s|/\s)[^\n;|&]{0,200}?-delete\b", re.IGNORECASE),
        "find -delete starting at the filesystem root or home."),
    ("ext-shred-keys", re.compile(
        r"\bshred\b[^\n;|&]{0,100}?(?:\.ssh|\.aws|\.gnupg|\.kube|/etc/|/dev/)", re.IGNORECASE),
        "shred on key, credential or device files."),
]


def check_extended(cmd: str, search_only: bool = False) -> Tuple[str, str]:
    """Return (rule_id, message) for the first matching rule, or ("", "")."""
    for rule_id, pat, msg in RULES:
        if search_only and rule_id in ("ext-sql-wipe", "ext-datastore-wipe"):
            continue
        if pat.search(cmd):
            return rule_id, msg
    return "", ""
