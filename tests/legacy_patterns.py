"""Original single-regex forms of two rules, kept only to check the linear rewrites against them."""
import re
from hookbrake.firewall import _SENSITIVE_TARGET

LEGACY_POWERSHELL_RM = re.compile(
    r"\b(?:Remove-Item|rm|ri|del)\b[^\n]*(?:-(?:Recurse|Force)\b[^\n]*(?:[A-Za-z]:\\|~|\$HOME|\$env:USERPROFILE|\*)|(?:[A-Za-z]:\\|~|\$HOME|\$env:USERPROFILE|\*)[^\n]*-(?:Recurse|Force)\b)",
    re.IGNORECASE,
)
LEGACY_SECRET_READ = re.compile(
    rf"(?:\b(?:cat|head|tail|less|more|sed|awk|grep|rg|type|Get-Content|gc|base64|xxd|od|strings)\b[^\n]*<\s*|<\s*|\b(?:cat|head|tail|less|more|sed|awk|grep|rg|type|Get-Content|gc|base64|xxd|od|strings)\b[^\n]*[\s\"'/\\]){_SENSITIVE_TARGET}",
    re.IGNORECASE,
)

LEGACY_SECRET_EXFIL = re.compile(
    rf"{_SENSITIVE_TARGET}[^\n]*(?:\||curl|wget|nc\b|scp\b|rsync\b|python)"
    rf"|\b(?:scp|rsync|curl|wget|nc)\b[^\n]*{_SENSITIVE_TARGET}",
    re.IGNORECASE,
)
LEGACY_NODE_MODULES_NPMRC = re.compile(r"(?:[^\s;|&<>]*/)?node_modules/(?:(?!\.\.(?:/|\s|$))[^\s/;|&<>]+/)*\.npmrc(?![\w.-])")

LEGACY_INLINE_INTERP = re.compile(
    rf"\b(?:python\d*|node|ruby|perl|php)\b[^\n]*(?:-c|-e)\b[^\n]*{_SENSITIVE_TARGET}", re.IGNORECASE)
LEGACY_NETWORK_UPLOAD = re.compile(
    rf"\b(?:curl|wget)\b[^\n]*(?:-d\s*@|-F\s*[^=]+=@|--data[^\s]*\s+@)[^\n]*{_SENSITIVE_TARGET}", re.IGNORECASE)

LEGACY_PIPE_TO_SHELL = re.compile(r"\b(?:curl|wget|iwr|irm)\b[^\n|]*\|\s*(?:sh|bash|zsh|pwsh|powershell|python\d?)\b", re.IGNORECASE)
LEGACY_CLOUD_DESTROY = re.compile(r"\baws\s+s3\s+rm\b[^\n]*--recursive|\baws\s+s3\s+rb\b[^\n]*--force|\baws\s+s3\s+rm\b[^\n]*\s-r\b|\bgsutil\s+(?:-m\s+)?rm\s+-r|\bgcloud\s+\S+\s+\S*\s*delete\b[^\n]*--quiet|\baz\s+group\s+delete\b", re.IGNORECASE)
LEGACY_ENV_DUMP_SCRIPT = re.compile(r"\b(?:python\d*|node|ruby|perl|php)\b[^\n]*?(?:os\.environ(?!\s*\[|\.get\b|\.setdefault\b)|process\.env(?!\.\w|\s*\[)|\bENV\.(?:to_h|to_a|each|inspect)|%ENV\b|\bgetenv\(\s*\))")
