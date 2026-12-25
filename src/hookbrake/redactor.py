"""Deterministic PostToolUse secret detection and stable-hash redactor."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import List, Tuple

_SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    # A key that is cut off is still a key: a truncated block printed its header and body and was not redacted
    # at all. PGP blocks are private keys too and were not matched by the RSA/EC spelling.
    ("PEM_PRIVATE_KEY", re.compile(r"-----BEGIN (?:[A-Z0-9 ]*PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----[\s\S]*?"
                                   r"(?:-----END (?:[A-Z0-9 ]*PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----|\Z)")),
    ("ANTHROPIC_KEY", re.compile(r"(?<![A-Za-z0-9])sk-ant-(?:api\d+-)?[A-Za-z0-9_-]{20,}(?![A-Za-z0-9])")),
    ("OPENAI_KEY", re.compile(r"(?<![A-Za-z0-9])sk-(?:(?:proj|svcacct|admin)-[A-Za-z0-9_-]{16,}|[A-Za-z0-9]{20,})(?![A-Za-z0-9])")),
    ("GITHUB_PAT", re.compile(r"(?<![A-Za-z0-9])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})(?![A-Za-z0-9])")),
    ("AWS_ACCESS_KEY", re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("AWS_SECRET_KEY", re.compile(r"(?i)((?:AWS_SECRET_ACCESS_KEY|aws_secret_access_key)\s*[=:]\s*[\"']?)([A-Za-z0-9/+=]{40})([\"']?)")),
    ("PYPI_TOKEN", re.compile(r"(?<![A-Za-z0-9])pypi-[A-Za-z0-9_-]{30,}(?![A-Za-z0-9])")),
    ("STRIPE_KEY", re.compile(r"(?<![A-Za-z0-9])(?:(?:sk|rk)_(?:live|test)|whsec)_[A-Za-z0-9]{16,}(?![A-Za-z0-9])")),
    ("SLACK_WEBHOOK", re.compile(r"https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+")),
    ("SLACK_TOKEN", re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[0-9A-Za-z-]{15,}(?![A-Za-z0-9])")),
    ("SENDGRID_KEY", re.compile(r"(?<![A-Za-z0-9])SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}(?![A-Za-z0-9])")),
    ("GOOGLE_API_KEY", re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9])")),
    ("GOOGLE_OAUTH", re.compile(r"(?<![A-Za-z0-9])ya29\.[A-Za-z0-9_-]{20,}(?![A-Za-z0-9])")),
    ("NPM_TOKEN", re.compile(r"(?:(?<![A-Za-z0-9_])|(?<=_)(?=npm_[A-Za-z]{0,19}[0-9]))npm_[A-Za-z0-9]{20,}(?![A-Za-z0-9])")),
    ("DOCKER_PAT", re.compile(r"(?<![A-Za-z0-9])dckr_pat_[A-Za-z0-9_-]{20,}(?![A-Za-z0-9])")),
    ("VERCEL_TOKEN", re.compile(r"(?:(?<![A-Za-z0-9_])|(?<=_)(?=vcp_[A-Za-z]{0,19}[0-9]))vcp_[A-Za-z0-9]{20,}(?![A-Za-z0-9])")),
    ("SUPABASE_KEY", re.compile(r"(?:(?:(?<![A-Za-z0-9_])|(?<=_)(?=sbp_[A-Za-z]{0,19}[0-9]))sbp_[A-Za-z0-9]{20,}|(?<![A-Za-z0-9])sb_secret_[A-Za-z0-9_-]{20,})(?![A-Za-z0-9])")),
    ("HF_TOKEN", re.compile(r"(?<![A-Za-z0-9])hf_(?=[^-\s\d]{0,64}\d[^-\s\d]{0,64}\d)[A-Za-z0-9]{20,}(?![A-Za-z0-9])")),
    ("REPLICATE_TOKEN", re.compile(r"(?<![A-Za-z0-9])r8_(?=[^-\s\d]{0,64}\d[^-\s\d]{0,64}\d)[A-Za-z0-9]{20,}(?![A-Za-z0-9])")),
    ("JWT_TOKEN", re.compile(r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,}(?![A-Za-z0-9])")),
    # The password runs to the last "@" that starts a host inside the same unbroken token: a password may contain
    # "@" (p@ssword123), and it may not run across a space into a later email address on the line, which is what
    # the old `(.+)` did.
    ("DB_URL_PASSWORD", re.compile(r"((?:postgres|postgresql|mysql|mongodb\+srv|mongodb|redis|amqp)://[^:\s/@]*:)(?!<REDACTED:)([^\s]+)(?=@[A-Za-z0-9._-]+)")),
    # scheme://user:password@host in any URL scheme (git remotes, clone logs, curl -v, JSON logs with "\/" escapes). The
    # scheme is case-insensitive. The password may contain "@" (the last "@" before a host starts the host) but no space,
    # quote, slash or backslash. A host is a name, IPv4 or a bracketed IPv6 address. Token-only userinfo ("https://TOKEN@host")
    # and "user@host" are NOT matched: they cannot be told apart from an ordinary user name.
    ("URL_CREDENTIALS", re.compile(r"(?i)((?<![a-z0-9+.-])[a-z][a-z0-9+.-]{1,15}:(?:\\?/){2}[^:\s/\\@\"'<>]+:)(?!<REDACTED:)([^\s/\\\"?#]+)(?=@(?:[A-Za-z0-9._-]|\[[0-9A-Fa-f:.]+\]))")),
    ("BASIC_AUTH", re.compile(r"(?i)(Authorization\s*:\s*Basic\s+)([A-Za-z0-9+/=]{12,})")),
    ("BEARER_TOKEN", re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9._+/=-]{14,})")),
]


_ASSIGNMENT_KEYWORD = re.compile(r"(?i)PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY")


_KEYWORD_AT = re.compile(r"(?i)(?=(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY))")
_START = re.compile(r"(?i)\b(?=[A-Z0-9_.-]*\Z)")  # a word boundary, then name characters up to the end


def _sub_assignment(pattern: "re.Pattern[str]", repl, text: str) -> str:
    """pattern.sub for the GENERIC_ASSIGNMENT patterns that does not try every word boundary.

    Every one of those patterns is: a word boundary, up to 40 name characters, a keyword, then a suffix that does not
    depend on where the match started. So for each keyword position the only start worth trying is the first word
    boundary inside the run of name characters that ends at the keyword (at most 40 back, and not before the previous
    replacement), and one pattern.match from there decides it. Keywords are visited left to right and the search
    resumes after each replacement, as sub does. Only the 40 characters before a keyword are looked at.
    Checked against pattern.sub in tests/test_redactor_assignment_equivalence.py."""
    out: List[str] = []
    last = 0
    start = _START.search
    for km in _KEYWORD_AT.finditer(text):
        k = km.start()
        if k < last:
            continue
        # leftmost word boundary within 40 characters before the keyword (not before the previous replacement) such
        # that everything from it through the keyword's first character is a name character
        sm = start(text, max(last, k - 40), k + 1)
        if not sm:
            continue
        j = sm.start()
        m = pattern.match(text, j)
        if not m:
            continue
        out.append(text[last:m.start()])
        out.append(repl(m))
        last = m.end()
    if not out:
        return text
    out.append(text[last:])
    return "".join(out)


@dataclass
class RedactionResult:
    text: str
    count: int
    types_found: List[str] = field(default_factory=list)


# Generic NAME=value secrets. Off by default because ordinary configuration text can match; enabled by strict_policy.
# Source code that merely mentions a secret-named variable: `password: Optional[str]`, `token = os.environ["X"]`, `key = settings.api_key`,
# `h = self.password_helper.hash(password)`. The value must be an identifier path (letters and underscores only, no digits) and one of:
#   1. a call or subscript: every paren and bracket it opens must balance. The assignment capture stops at `,`, `)`, `]` or whitespace,
#      so the closer can sit just past the match (`Optional[str` + `]`); look ahead in the source, up to 200 characters on the same
#      line, for the balance. A trailing opener that never closes, such as `swordfish(`, stays redacted.
#   2. a dotted attribute path rooted at a known code object, e.g. `settings.api_key` or `os.environ`. Bare dotted passphrases such as
#      `correct.horse.battery` and hostnames such as `mail.example.com` stay redacted.
# Residual false positives kept on purpose: bare PascalCase names (`SecretStr`), identifiers containing digits
# (`oauth2_scheme.tokenUrl`), calls whose closer sits past the look-ahead or on the next line, and any value whose bracket characters
# inside string literals unbalance the count; every one of these fails toward redaction, not disclosure.
_SEG = r"(?:[a-z_]+|_*[A-Z]?[a-z]{2,}(?:[A-Z][a-z]{2,})*_*)"      # snake_case word, or a word / PascalCase / camelCase name whose every hump has 2+ lowercase letters
_CODE_VALUE = re.compile(rf"({_SEG}(?:\.{_SEG})*)((?:[\[(].*)?)$", re.S)
_CODE_ROOTS = frozenset({"self", "cls", "os", "settings", "config", "cfg", "env", "args", "kwargs", "request", "secrets", "getpass", "vault"})


def _balanced_brackets(text: str) -> bool:
    depth = {"(": 0, "[": 0}
    closer = {")": "(", "]": "["}
    for ch in text:
        if ch in depth:
            depth[ch] += 1
        elif ch in closer:
            depth[closer[ch]] -= 1
            if depth[closer[ch]] < 0:
                return False
    return not depth["("] and not depth["["]


def _looks_like_code_value(match: "re.Match[str]") -> bool:
    parsed = _CODE_VALUE.match(match.group(2))
    if not parsed:
        return False
    head, tail = parsed.group(1), parsed.group(2)
    if "." in head and head.split(".", 1)[0] in _CODE_ROOTS:
        return True  # `self.password_helper.verify_and_update(` : the call may close on a later line
    if tail:
        pos = match.end(2)  # the capture stopped at a closer, comma or whitespace; the balancing closer can sit just past it
        while not _balanced_brackets(tail):
            if pos >= len(match.string) or match.string[pos] in "\r\n" or pos - match.end(2) >= 200:
                return False
            tail += match.string[pos]
            pos += 1
        return True
    return False

# More shapes of code that merely names a secret variable (each one fails toward redaction when in doubt):
#   * the value is the variable's own name and is followed by , ) } or ] (`{"password": password}`), or an upper-case constant `X_Y = "X_Y"`. A bare `PASSWORD=password` is still redacted.
#   * an annotation whose type name ends in Type or Protocol: `secret: SecretType`, `password_helper: PasswordHelperProtocol`.
#   * the separator is on the line after the name (`... token.\n    :attribute`), which is prose.
#   * the name sits inside a string literal that ends right at the separator, so the quote the pattern took for the opening quote of a value is really
#     the closing quote of that literal: `key_prefix: str = "fastapi_users_token:",`. Without this the quoted-value patterns redact up to the next quote,
#     which can be many lines of code.
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_TYPE_NAME = re.compile(r"[A-Z][A-Za-z]*(?:Type|Protocol)\Z")
_NAME_BEFORE_SEP = re.compile(r"([A-Za-z0-9_.-]+)[\"']?\s*[=:]\s*\\?[\"']?\Z")


def _open_string_delimiter(line_prefix: str):
    """Quote character of the single-line string literal still open at the end of line_prefix, else None. Triple quotes and comments give None (unknown: keep redacting)."""
    state = None
    i = 0
    while i < len(line_prefix):
        ch = line_prefix[i]
        if state is None:
            if line_prefix.startswith(('"""', "\'\'\'"), i):
                return None
            if ch == "#":
                return None
            if ch in "\"'":
                state = ch
        elif ch == "\\":
            i += 1
        elif ch == state:
            state = None
        i += 1
    return state


def _is_code_context(match: "re.Match[str]") -> bool:
    prefix, value = match.group(1), match.group(2)
    if prefix[-1:] in ("\"", "'") and prefix[-2:-1] != "\\":
        body = prefix[:-1]
        if not re.search(r"[\"']\s*[=:]\s*\Z", body):  # no closing quote between the name and the separator
            text = match.string
            line_start = max(text.rfind("\n", 0, match.start()) + 1, match.start() - 240)
            # Bounded look-back (a very long line cannot make this quadratic); a line that long and cut mid-string reads as unknown.
            if line_start > 0 and text[line_start - 1] != "\n" and match.start() - line_start >= 240:
                pass
            elif _open_string_delimiter(text[line_start:match.start()]) == prefix[-1]:
                return True
    if re.search(r"\n\s*[=:]\s*\\?[\"']?\Z", prefix):
        return True  # the name ended a previous line (`... token.`) and the separator is on the next one: prose, not an assignment
    nm = _NAME_BEFORE_SEP.search(prefix)
    if nm is not None:
        name = nm.group(1).split(".")[-1].strip("-")
        if _IDENT.match(value) and name and value.lower() == name.lower() and "." in nm.group(1) and nm.group(1).split(".", 1)[0] in _CODE_ROOTS:
            return True  # `self.password_helper = password_helper`
        if _IDENT.match(value) and name and value.lower() == name.lower():
            quoted = prefix[-1:] in ("\"", "'")
            if quoted and value.isupper() and "_" in value:
                return True  # X = "X" message-code constants
            if not quoted and match.string[match.end(2):match.end(2) + 1] in (",", ")", "}", "]"):
                return True  # `{"password": password}`, `f(password=password)`; `PASSWORD=password` on its own line stays redacted
        if prefix.rstrip().endswith(":") and _TYPE_NAME.match(value):
            return True
    return False


_BENIGN_NAME_SUFFIX = re.compile(r"(?i)(?:COUNT|LIMIT|LENGTH|SIZE|TTL|FILE|PATH|DIR|NAME|PREFIX|SUFFIX|LABEL|REF|SECONDS|AUDIENCE)[A-Z0-9_.-]{0,8}\\?[\"']?\s*[=:]\s*\\?[\"']?$")
# The suffixes that name a pointer rather than a value: MY_SECRET_NAME, PASSWORD_REF, API_KEY_FILE. Their values
# are kept only when they read like a reference - a path, a slug, a dotted or dashed name, an ALL_CAPS constant.
# A single lowercase blob assigned to one of these is a secret with a misleading name.
# A plain variable reference: $NAME, $NAME_2, ${NAME}. Not a literal that happens to start with "$".
_PLAIN_VAR = re.compile(r"^\$\{?[A-Za-z_][A-Za-z0-9_]*\}?$")


def _is_plain_reference(value: str) -> bool:
    """Is this value a variable reference rather than a literal?

    $DB_PASSWORD and $db_password are references. $ecretPass12345 is a literal that happens to begin with "$":
    a shell variable named that way would be unusual, and a mixed-case name with digits is what a secret looks
    like. The cost of getting it wrong one way is an unredacted secret; the other way it is a redacted
    reference, which the reader can still resolve.
    """
    if not _PLAIN_VAR.match(value or ""):
        return False
    name = value.lstrip("$").strip("{}")
    return name == name.lower() or name == name.upper()
_REFERENCE_SUFFIX = re.compile(r"(?i)(?:NAME|PREFIX|SUFFIX|LABEL|REF)[A-Z0-9_.-]{0,8}\\?[\"']?\s*[=:]\s*\\?[\"']?$")
_REFERENCE_VALUE = re.compile(r"[/\\:@.-]|^[A-Z0-9_.-]+$")


def _benign_assignment(prefix: str, value: str) -> bool:
    """Is this assignment a setting rather than a secret?"""
    if not _REFERENCE_SUFFIX.search(prefix):
        return True
    return bool(_REFERENCE_VALUE.search(value or ""))
_GENERIC_SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    # Order matters: the quoted-value patterns run before the unquoted one so a quoted value is redacted whole. The unquoted
    # pattern stops at the first character outside its charset and would leave the rest of a quoted value behind.
    (
        "PASSWORD_FLAG",
        re.compile(
            r"(?i)(\b(?:mysql|mysqldump|mariadb)\b[^\n]{0,200}?\s-p)(?!<REDACTED:|\$|<)([^\s'\"-][^\s'\"]*)"
        ),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\bsshpass\s+-p\s+)(?!<REDACTED:|\$|<)(\S{4,})"),
    ),
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_.-]{0,40}(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY)(?:[_.-][A-Z0-9_.-]{0,39})?[\"']?\s*[=:]\s*\")"
            r"(?!<REDACTED:|\$|\{\{|<|your[_-]|xxx|changeme|example|placeholder)((?:[^\"\\]|\\.){8,20000})(\")"
        ),
    ),
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_.-]{0,40}(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY)(?:[_.-][A-Z0-9_.-]{0,39})?[\"']?\s*[=:]\s*')"
            r"(?!<REDACTED:|\$|\{\{|<|your[_-]|xxx|changeme|example|placeholder)((?:[^'\\]|\\.){8,20000})(')"
        ),
    ),
    # JSON inside a JSON string (one level of escaping): {\"password\": \"value\"}. Deeper nesting is not covered.
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_.-]{0,40}(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY)(?:[_.-][A-Z0-9_.-]{0,39})?\\\"\s*[=:]\s*\\\")"
            r"(?!<REDACTED:|\$|\{\{|<|your[_-]|xxx|changeme|example|placeholder)((?:[^\\]|\\\\\\\"|\\\\(?!\\\")|\\(?![\\\"])){8,20000}?)(\\\")"
        ),
    ),
    # Fail closed: a quoted value with no closing quote within 20,000 characters is redacted to the end of the output
    # instead of leaving a marker followed by the rest of the secret.
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_.-]{0,40}(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY)(?:[_.-][A-Z0-9_.-]{0,39})?[\"']?\s*[=:]\s*\")"
            r"(?!<REDACTED:|\$|\{\{|<|your[_-]|xxx|changeme|example|placeholder)(?!(?:[^\"\\]|\\.){0,20000}\")([\s\S]{8,})\Z"
        ),
    ),
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_.-]{0,40}(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY)(?:[_.-][A-Z0-9_.-]{0,39})?[\"']?\s*[=:]\s*')"
            r"(?!<REDACTED:|\$|\{\{|<|your[_-]|xxx|changeme|example|placeholder)(?!(?:[^'\\]|\\.){0,20000}')([\s\S]{8,})\Z"
        ),
    ),
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_.-]{0,40}(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY)(?:[_.-][A-Z0-9_.-]{0,39})?[\"']?\s*[=:]\s*[\"']?)"
            r"(?!<REDACTED:|\$|\{\{|<|your[_-]|xxx|changeme|example|placeholder)([A-Za-z0-9/+_.~=-]{8,}[^\s\"',;}\])]*)([\"']?)"
        ),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\b(?:mysql|mysqldump|mariadb)\b[^\n]{0,200}?\s-p['\"])(?!<REDACTED:|\$|<)([^'\"\n]{4,})(['\"])"),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\bsshpass\s+-p\s+['\"])(?!<REDACTED:|\$|<)([^'\"\n]{1,200})(['\"])"),
    ),
    # A value that begins with "$" is normally a variable reference (PASSWORD=$DB_PASSWORD) and is left alone.
    # A literal that happens to begin with "$" is not: a mixed-case name with digits, or a hash such as a bcrypt
    # "$2b$12$..." value. Those are values, and they were skipped along with the references.
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_.-]{0,40}(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY)(?:[_.-][A-Z0-9_.-]{0,39})?[\"']?\s*[=:]\s*[\"']?)"
            r"(\$[^\s\"',;}\]]{4,})([\"']?)"
        ),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\bredis-cli\b[^\n]{0,200}?\s-a\s+)(?!<REDACTED:|\$|<|['\"])(\S+)"),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\bdocker\s+login\b[^\n]{0,200}?\s(?:-p|--password)[=\s]+)(?!<REDACTED:|\$|<|-|['\"])(\S+)"),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\bcurl\b[^\n]{0,200}?\s(?:-u|--user)[=\s]+['\"]?[^\s:'\"]+:)(?!<REDACTED:|\$|<)([^\s'\"]+)"),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\baws\s+configure\s+set\s+aws_secret_access_key\s+)(?!<REDACTED:|\$|<)(\S+)"),
    ),
    (
        "PASSWORD_FLAG",
        re.compile(r"(?i)(\bopenssl\b[^\n]{0,200}?\s(?:-k|-pass\s+pass:|-passin\s+pass:|-passout\s+pass:)\s*)(?!<REDACTED:|\$|<|-|env:|file:)(\S+)"),
    ),
    (
        "PASSWORD_OPTION",
        re.compile(r"(?i)(--(?:password|passwd|pass)(?:=|\s+)['\"])(?!<REDACTED:|\$|<)([^'\"\n]{4,})(['\"])"),
    ),
    (
        "PASSWORD_OPTION",
        re.compile(r"(?i)(--(?:password|passwd|pass)(?:=|\s+))(?!<REDACTED:|\$|<|-)([^\s'\"]{4,})"),
    ),
]


def _openai_legacy_needs_digits(match: "re.Match[str]", state: dict) -> bool:
    """The legacy `sk-` + 20 or more letters/digits form (no proj/svcacct/admin part) is only treated as a key when
    two digits follow `sk-` on the same line. That is what the pattern did before this check moved out of the regex
    (`(?=(?:.*\\d){2,})`, which rescanned the rest of the line for every candidate: quadratic on long lines). Same
    result, computed once per line. Returns True when the match should be redacted."""
    text = match.string
    start = match.start() + 3
    if start > state.get("end", -1) or state.get("text") is not text or start < state.get("from", 0):
        line_end = text.find("\n", start)
        if line_end < 0:
            line_end = len(text)
        seen = 0
        pos = -1
        i = line_end - 1
        while i >= start and seen < 2:
            if text[i].isdecimal():
                seen += 1
                pos = i
            i -= 1
        # pos is the index of the second-to-last digit when seen == 2 (digits at or after pos number at least 2)
        state.update(text=text, end=line_end, last2=pos if seen == 2 else -1, **{"from": start})
    last2 = state["last2"]
    return last2 >= start



def _bearer_needs_marker_char(match: "re.Match[str]", state: dict) -> bool:
    """A bearer value is only treated as a token when a digit or a token character ('.', '_', '-', '+', '/', '=') appears at or after its start on the
    same line. The pattern used to check this with `(?=.*[\\d._-])`, which rescanned the rest of the line for every
    candidate (quadratic on long lines). Same result, computed once per line. Returns True when the match is redacted."""
    text = match.string
    start = match.start(2)
    if state.get("text") is not text or not (state.get("ls", 1) <= start <= state.get("le", 0)):
        ls = text.rfind("\n", 0, start) + 1
        le = text.find("\n", start)
        if le < 0:
            le = len(text)
        last = -1
        i = le - 1
        while i >= ls:
            c = text[i]
            if c.isdecimal() or c in "._-+/=":
                last = i
                break
            i -= 1
        state.update(text=text, ls=ls, le=le, last=last)
    return state["last"] >= start


_DB_URL_PREFIX = re.compile(r"(?:postgres|postgresql|mysql|mongodb\+srv|mongodb|redis|amqp)://[^:\s/@]*:(?!<REDACTED:)")
_HOST_CHAR = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")


def _token_host_at(text: str, start: int, state: dict) -> int:
    """Index of the last "@" on the line of `start` that is followed by a host character, or -1. The DB URL pattern's
    greedy `(.+)(?=@host)` found it by scanning to the end of the line and backtracking for every candidate (quadratic on
    a long line with many candidates and no "@"). Computed once per line here."""
    if state.get("text") is not text or not (state.get("ls", 1) <= start <= state.get("le", 0)):
        ls = text.rfind("\n", 0, start) + 1
        le = text.find("\n", start)
        if le < 0:
            le = len(text)
        # Only the current token: a space ends the password, so the "@" of an email address further along the
        # line is not a candidate. Inside the token, the last qualifying "@" is where the host starts.
        run_end = start
        while run_end < le and not text[run_end].isspace():
            run_end += 1
        found = -1
        i = text.find("@", start, run_end)
        while i >= 0:
            if i + 1 < run_end and text[i + 1] in _HOST_CHAR:
                found = i
            i = text.find("@", i + 1, run_end)
        state.update(text=text, ls=ls, le=le, at=found)
    return state["at"]


def _sub_dburl(pattern: "re.Pattern[str]", replacer, text: str, state: dict) -> str:
    """pattern.sub for the DB URL pattern, with the same matches. A candidate without a following "@host" on its line
    is skipped by searching again from the next position (as the old regex did), not consumed."""
    out: List[str] = []
    last = 0
    pos = 0
    while True:
        m = _DB_URL_PREFIX.search(text, pos)
        if m is None:
            break
        start2 = m.end()
        at = _token_host_at(text, start2, state)
        # `.+` needs at least one character before the "@"
        if at < start2 + 1:
            pos = m.start() + 1
            continue
        full = pattern.match(text, m.start())
        if full is None:  # not expected; fall back to the old behaviour for this candidate
            pos = m.start() + 1
            continue
        out.append(text[last : m.start()])
        out.append(replacer(full))
        last = pos = full.end()
    out.append(text[last:])
    return "".join(out)


_PEM_BEGIN = re.compile(r"-----BEGIN (?:[A-Z0-9 ]*PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----")
_PEM_END = re.compile(r"-----END (?:[A-Z0-9 ]*PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----")


def _sub_pem(pattern: "re.Pattern[str]", replacer, text: str) -> str:
    """pattern.sub for the PEM pattern, with the same matches. The old pattern scanned to the end of the text for every
    BEGIN marker that had no END marker after it (quadratic on many BEGIN markers). If no END marker follows a BEGIN
    marker, none follows any later BEGIN marker either (a later BEGIN ends after this one), so the scan stops. An
    unterminated key is still not redacted, as before."""
    out: List[str] = []
    last = 0
    pos = 0
    while True:
        m = _PEM_BEGIN.search(text, pos)
        if m is None:
            break
        if _PEM_END.search(text, m.end()) is None:
            # Fail closed: a BEGIN marker with no END is a key whose output was cut off, and the body after it is
            # the key material. Redact to the end of the text rather than leave it in the clear.
            full = pattern.match(text, m.start())
            if full is None:
                break
            out.append(text[last:m.start()])
            out.append(replacer(full))
            last = full.end()
            break
        full = pattern.match(text, m.start())
        if full is None:  # not expected; keep the old behaviour for this candidate
            pos = m.start() + 1
            continue
        out.append(text[last : m.start()])
        out.append(replacer(full))
        last = pos = full.end()
    out.append(text[last:])
    return "".join(out)


def _sub_bearer(pattern: "re.Pattern[str]", replacer, text: str, state: dict) -> str:
    """pattern.sub for the bearer pattern, where a candidate that fails the marker-character check is skipped by
    searching again from the next position (as the old lookahead did), not consumed: its `\\s+` can run across a line
    break, so a later `Bearer` inside the skipped text must still be found."""
    out: List[str] = []
    last = 0
    pos = 0
    while True:
        m = pattern.search(text, pos)
        if m is None:
            break
        if not _bearer_needs_marker_char(m, state):
            pos = m.start() + 1
            continue
        out.append(text[last : m.start()])
        out.append(replacer(m))
        last = pos = m.end()
    out.append(text[last:])
    return "".join(out)


def redact_secrets(text: str, strict: bool = False) -> RedactionResult:
    """Scrub recognized provider secrets, tokens, and private keys before LLM ingestion."""
    if not text:
        return RedactionResult(text="", count=0)

    redacted = text
    total = 0
    found_types: List[str] = []

    patterns = _SECRET_PATTERNS + (_GENERIC_SECRET_PATTERNS if strict else [])
    # The assignment patterns scan up to 40 name characters from every word boundary, which costs about 14 s per MB
    # of keyword-free text. Every one of them needs a secret-like word, so skip them when the text has none.
    has_keyword = bool(_ASSIGNMENT_KEYWORD.search(text))
    openai_state: dict = {}
    bearer_state: dict = {}
    dburl_state: dict = {}
    for label, pattern in patterns:
        if label == "GENERIC_ASSIGNMENT" and not has_keyword:
            continue
        def _replacer(match: re.Match[str], kind: str = label) -> str:
            nonlocal total
            # Avoid false-matching English snake_case identifiers on Bearer unless mixed with digits/JWTs/dots
            if kind == "BEARER_TOKEN" and match.lastindex and match.lastindex >= 2:
                tok = match.group(2)
                if not any(ch.isdigit() for ch in tok) and not set(".-+/=") & set(tok):
                    return match.group(0)

            if kind == "OPENAI_KEY" and not match.group(0).startswith(("sk-proj-", "sk-svcacct-", "sk-admin-")):
                if not _openai_legacy_needs_digits(match, openai_state):
                    return match.group(0)

            if kind == "GENERIC_ASSIGNMENT" and match.lastindex and match.lastindex >= 2 \
                    and _is_plain_reference(match.group(2) or ""):
                return match.group(0)  # PASSWORD=$DB_PASSWORD is a reference, not a value
            if kind == "GENERIC_ASSIGNMENT" and _BENIGN_NAME_SUFFIX.search(match.group(1)):
                value = match.group(2) if match.lastindex and match.lastindex >= 2 else ""
                if _benign_assignment(match.group(1), value):
                    return match.group(0)  # settings such as TOKEN_COUNT=..., API_KEY_FILE=/path are not secrets
            if kind == "GENERIC_ASSIGNMENT" and match.lastindex and match.lastindex >= 2 and (_looks_like_code_value(match) or _is_code_context(match)):
                return match.group(0)  # code that names a secret variable, not a secret value
            total += 1
            if kind not in found_types:
                found_types.append(kind)
            if match.lastindex and match.lastindex >= 3:
                prefix, secret, suffix = match.group(1), match.group(2), match.group(3)
            elif match.lastindex and match.lastindex >= 2:
                prefix, secret, suffix = match.group(1), match.group(2), ""
            else:
                prefix, secret, suffix = "", match.group(0), ""
            digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()[:6]
            return f"{prefix}<REDACTED:{kind}:{digest}>{suffix}"

        if label == "GENERIC_ASSIGNMENT":
            redacted = _sub_assignment(pattern, _replacer, redacted)
        elif label == "BEARER_TOKEN":
            redacted = _sub_bearer(pattern, _replacer, redacted, bearer_state)
        elif label == "PEM_PRIVATE_KEY":
            redacted = _sub_pem(pattern, _replacer, redacted)
        elif label == "DB_URL_PASSWORD":
            redacted = _sub_dburl(pattern, _replacer, redacted, dburl_state)
        else:
            redacted = pattern.sub(_replacer, redacted)

    return RedactionResult(text=redacted, count=total, types_found=found_types)
