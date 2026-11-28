"""The reported hazards that the opt-in strict profile is meant to cover, tested with strict_policy on."""
import unittest

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall
from hookbrake.redactor import redact_secrets


def allowed(cmd):
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
    return check_pre_tool_firewall(ev, HookBrakeConfig(strict_policy=True)).allowed


class TestStrictIntended(unittest.TestCase):
    def test_destructive_commands_denied(self):
        for c in ("git reset --hard", "git clean -fd", "git checkout -- .", "git restore .", "terraform destroy -auto-approve",
                  "tofu destroy", "pulumi destroy", "kubectl delete namespace prod", "psql -c 'DROP DATABASE app'",
                  "printenv", "env", "export -p", "git clean -f -d src", "git restore --staged --worktree .",
                  "git restore --source=HEAD .", "env | grep -v PATH", "env | cat", "printenv | grep .",
                  "echo 'DROP TABLE x' | psql", "grep x f; psql -c 'DROP TABLE x'",
                  "/usr/bin/env", "/bin/env | sort", "cat /proc/self/environ", "python3 -c 'import os;print(os.environ)'",
                  "python -c 'import os;[print(k,v) for k,v in os.environ.items()]'", "node -e 'console.log(process.env)'",
                  "aws s3 rm s3://b --recursive", "aws s3 rb s3://b --force", "docker system prune -af", "docker volume prune", "docker image prune -a",
                  "declare -x", "compgen -e", "set", "command env", "ruby -e 'p ENV.to_h'", "perl -e 'print for keys %ENV'"):
            with self.subTest(c=c):
                self.assertFalse(allowed(c))

    def test_benign_controls_allowed(self):
        for c in ("git status", "git reset --soft HEAD~1", "git restore src/a.py", "git clean -n", "terraform plan",
                  "kubectl get ns", "printenv HOME", "env FOO=1 pytest", "psql -c 'select 1'", "git diff",
                  "git clean -nd", "git clean -n -fd", "git clean --dry-run -fd", "git restore --staged .", "git restore -S .",
                  "env | grep PATH", "env | grep -i 'path'", "printenv | grep HOME", "grep 'DROP TABLE' schema.sql",
                  "grep -rn \"DROP DATABASE\" migrations/", "aws s3 ls", "aws s3 rm s3://b/key", "docker ps", "docker image prune", "docker system df", "set -e", "set -euo pipefail", "export FOO=1", "cat /proc/cpuinfo",
                  "python -c \"import os;print(os.environ['HOME'])\"", "python -c 'import os;print(os.environ.get(\"HOME\"))'",
                  "perl -e 'print $ENV{HOME}'"):
            with self.subTest(c=c):
                self.assertTrue(allowed(c))

    def test_generic_redaction(self):
        key = "sk_0123456789abcdef0123456789abcdef01234567"
        for text in ("mysql -u r -p'my pass phrase' db", 'PASSWORD="correct horse battery"', "password: 'correct horse battery'",
                     "curl --password 'a b c d' url"):
            with self.subTest(text=text):
                self.assertEqual(redact_secrets(text, strict=True).count, 1)
                self.assertEqual(redact_secrets(text).count, 0)
        for text in ("DB_PASSWORD=abcd1234", "mysql -pabc -u r", "sshpass -p 'a b' ssh h", "redis-cli -a hunter22 ping",
                     "curl -u alice:s3cr3tpw https://x", "docker login -u me -p dockerpw123 reg",
                     "aws configure set aws_secret_access_key wJalrXUtnFEMIK7MDENG", "openssl enc -aes-256-cbc -k mypassphrase -in a",
                     "openssl enc -pass pass:mypassphrase"):
            with self.subTest(text=text):
                self.assertEqual(redact_secrets(text, strict=True).count, 1)
                self.assertEqual(redact_secrets(text).count, 0)
        for text in ("tokenizer: sentencepiece-model-name", "TOKENIZER=sentencepiece-model-name", "curl -u alice https://x",
                     "curl -u alice:$PW x", "redis-cli -a $PW ping", "docker login -p $PW", "openssl enc -pass env:PW",
                     "mysql -u root -h db", "API_KEYS_FILE=/etc/keys.txt", "client_secret_name=my-secret-ref", "CLIENT_SECRET_NAME: db-creds-prod",
                     "access_key_id_prefix=AKIAEXAMPLEPFX", "api_token_label=ci-runner", "password_ref=vault/db"):
            with self.subTest(text=text):
                self.assertEqual(redact_secrets(text, strict=True).count, 0)
        for text in ("TOKEN_COUNT=1234567890123", "API_KEY_FILE=/home/u/.keys/apikey1", 'TOKEN="<your token here>"',
                     'SECRET_KEY="$SECRET"', 'msg="the password is required here"'):
            with self.subTest(text=text):
                self.assertEqual(redact_secrets(text, strict=True).count, 0)
        for text in (f"ELEVENLABS_API_KEY={key}", "DB_PASSWORD=hunter2hunter2", "SECRET_KEY=django-insecure-9x8y7z6w5v4u3t2s1r0q"):
            with self.subTest(text=text):
                out = redact_secrets(text, strict=True)
                self.assertEqual(out.count, 1)
        for text in ("mysql -u root -pS3cretPass99 -h db", "sshpass -p S3cretPass99 ssh host", "curl --password hunter22x url"):
            with self.subTest(text=text):
                self.assertEqual(redact_secrets(text, strict=True).count, 1)
                self.assertEqual(redact_secrets(text).count, 0)
        for text in ("psql -p 5432 -h x", "mysql -P 3306", "tool --password-stdin", "tool --password=$PW"):
            with self.subTest(text=text):
                self.assertEqual(redact_secrets(text, strict=True).count, 0)
        for text in ("API_KEY=$API_KEY", "TOKEN=<your-token-here>", "PASSWORD=changeme-changeme", "TOKEN_COUNT=5"):
            with self.subTest(text=text):
                self.assertEqual(redact_secrets(text, strict=True).count, 0)


if __name__ == "__main__":
    unittest.main()
