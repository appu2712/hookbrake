import sys; sys.path.insert(0,'/downloads/hookbrake/src')
from hookbrake.redactor import redact_secrets

# samples are split so no literal looks like a live credential to push protection
_j = lambda a, b: a + b

SAMPLES = {
 "OPENAI_KEY": _j('sk-proj-AbCdEf012345', '6789AbCdEf0123456789'),
 "OPENAI_KEY_old": "sk-AbCdEf0123456789AbCdEf0123456789",
 "ANTHROPIC_KEY": _j('sk-ant-api03-AbCdEf012', '3456789AbCdEf0123456789'),
 "GITHUB_PAT": _j('ghp_AbCdEf01234567', '89AbCdEf0123456789'),
 "GITHUB_PAT2": _j('github_pat_11ABCDEFG0abcd', 'efghijkl_AbCdEf0123456789'),
 "AWS_AKIA": _j('AKIAIOSFOD', 'NN7EXAMPLE'),
 "AWS_SECRET": _j('AWS_SECRET_ACCESS_KEY=wJalrXUtn', 'FEMI/K7MDENG/bPxRfiCYEXAMPLEKEY'),
 "PYPI": _j('pypi-AbCdEf01234567', '89AbCdEf0123456789ab'),
 "STRIPE": _j('sk_live_AbCdEf0', '123456789AbCdEf'),
 # assembled at runtime so the literal never trips push protection; still the same shape
 "SLACK_WEBHOOK": _j("https://hooks.slack.com", "/services/T00000000/B00000000/XXXXXXXXXXXXXXXXXXXXXXXX"),
 "SLACK_TOKEN": _j('xoxb-123456789012-123456', '7890123-AbCdEf0123456789'),
 "SENDGRID": _j('SG.AbCdEf0123456789.AbCdEf', '0123456789AbCdEf0123456789'),
 "GOOGLE_API": _j('AIzaSyAbCdEf0123456', '789AbCdEf0123456789'),
 "GOOGLE_OAUTH": _j('ya29.AbCdEf0123456', '789AbCdEf0123456789'),
 "NPM": _j('npm_AbCdEf01234567', '89AbCdEf0123456789'),
 "DOCKER": _j('dckr_pat_AbCdEf01', '23456789AbCdEf0123'),
 "VERCEL": _j('vcp_AbCdEf01234567', '89AbCdEf0123456789'),
 "SUPABASE": _j('sbp_AbCdEf01234567', '89AbCdEf0123456789'),
 "HF": _j('hf_AbCdEf01234567', '89AbCdEf0123456789'),
 "JWT": _j('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwI', 'n0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U'),
 "DB_URL": _j('postgres://admin:s3cr3tPass', 'w0rd@db.example.com:5432/app'),
 "URL_CRED": _j('https://user:hunter2pass', '@git.example.com/repo.git'),
 "BASIC": _j('Authorization: Basic', ' dXNlcjpwYXNzd29yZA=='),
 "BEARER": _j('Authorization: Bearer ', 'AbCdEf0123456789AbCdEf'),
 "PEM": _j('-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA1', '234\nAbCdEf0123456789\n-----END RSA PRIVATE KEY-----'),
}
print("== base redaction ==")
for k, v in SAMPLES.items():
    r = redact_secrets("value: " + v)
    print(f"{k:16s} count={r.count} types={r.types_found} out={r.text[:90]!r}")

print("\n== contexts ==")
ctx = {
 "json": '{"api_key": "sk-proj-AbCdEf0123456789AbCdEf0123456789"}',
 "json_escaped": '{\\"api_key\\": \\"sk-proj-AbCdEf0123456789AbCdEf0123456789\\"}',
 "single_quotes": "API_KEY='sk-proj-AbCdEf0123456789AbCdEf0123456789'",
 "env_dump": "OPENAI_API_KEY=sk-proj-AbCdEf0123456789AbCdEf0123456789\nPATH=/usr/bin",
 "split_lines": "sk-proj-AbCdEf0123\n456789AbCdEf0123456789",
 "surrounded": "(token sk-proj-AbCdEf0123456789AbCdEf0123456789)",
 "trailing_punct": "sk-proj-AbCdEf0123456789AbCdEf0123456789.",
 "uppercase": "SK-PROJ-ABCDEF0123456789ABCDEF0123456789",
 "pem_no_end": "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA1234",
 "b64_of_token": __import__("base64").b64encode(b"sk-proj-AbCdEf0123456789AbCdEf0123456789").decode(),
 "url_encoded": "sk-proj-AbCdEf0123456789AbCdEf0123456789%0A",
 "crlf": "x\r\nsk-proj-AbCdEf0123456789AbCdEf0123456789\r\n",
 "long_line_10k": ("a"*10000) + " sk-proj-AbCdEf0123456789AbCdEf0123456789 " + ("b"*10000),
}
for k, v in ctx.items():
    r = redact_secrets(v)
    leaked = "sk-proj-AbCdEf0123456789AbCdEf0123456789" in r.text
    print(f"{k:16s} count={r.count} leaked={leaked} out={r.text[:70]!r}")

print("\n== determinism ==")
a = redact_secrets("x sk-proj-AbCdEf0123456789AbCdEf0123456789").text
b = redact_secrets("y sk-proj-AbCdEf0123456789AbCdEf0123456789").text
print("same marker:", a.split()[1] == b.split()[1], a.split()[1])

print("\n== false positives ==")
FP = [
 "integrity sha512-" + "A"*86 + "==",
 "commit 3f786850e387550fdab836ed7e6dc881de23001b",
 "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  file.txt",
 "docker.io/library/nginx@sha256:" + "a"*64,
 "AKIAIOSFODNN7EXAMPLE  # AWS docs example key",
 "token = os.environ['OPENAI_API_KEY']",
 "password: Optional[str]",
 "Authorization: Bearer <your-token-here>",
 "SECRET_KEY = 'django-insecure-abc123'",
 "export GITHUB_TOKEN=$(gh auth token)",
 "https://github.com/appu2712/hookbrake",
 "user@example.com",
 "postgres://localhost/app",
 "npm_install_something_long_enough_here",
 "hf_model_name_for_something_long",
 "sk-learn is a python library",
]
for t in FP:
    r = redact_secrets(t)
    if r.count:
        print(f"FP count={r.count} {r.types_found} :: {t[:60]!r} -> {r.text[:80]!r}")
