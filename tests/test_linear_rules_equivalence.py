"""The linear rewrites of four rules must give the same answer as the original single regexes."""
import random
import unittest

from hookbrake.firewall import (_LinearCloudDestroy, _LinearInlineInterpreter, _LinearNetworkUpload, _LinearPipeToShell, _LinearChain, _LinearPowerShellRm,
                                _LinearSecretExfil, _LinearSecretRead,
                                _exempt_node_modules_npmrc, _NODE_MODULES_NPMRC)
from tests.legacy_patterns import (LEGACY_CLOUD_DESTROY, LEGACY_ENV_DUMP_SCRIPT, LEGACY_PIPE_TO_SHELL, LEGACY_INLINE_INTERP, LEGACY_NETWORK_UPLOAD, LEGACY_NODE_MODULES_NPMRC, LEGACY_POWERSHELL_RM, LEGACY_SECRET_EXFIL,
                                   LEGACY_SECRET_READ)

_ENV_SCRIPT = _LinearChain(r"\b(?:python\d*|node|ruby|perl|php)\b", r"(?:os\.environ(?!\s*\[|\.get\b|\.setdefault\b)|process\.env(?!\.\w|\s*\[)|\bENV\.(?:to_h|to_a|each|inspect)|%ENV\b|\bgetenv\(\s*\))", 0)

TOKENS = [
    "rm", "ri", "del", "Remove-Item", "RM", "-Recurse", "-Force", "-force", "-Recurse2", "C:\\", "c:\\x", "~", "$HOME",
    "$env:USERPROFILE", "*", "cat", "head", "grep", "type", "gc", "base64", "sed", "<", "< ", "<\t", ".env", ".env.local",
    ".env.example", ".env.", ".ssh/id_rsa", ".ssh\\id_ed25519", ".aws/credentials", ".npmrc", ".netrc", ".pypirc",
    ".kube/config", "process.env", "import.meta.env", "curl", "wget", "nc", "ncat", "scp", "rsync", "python", "|", ";",
    "&&", " ", " ", " ", "\n", "\r\n", "\r", "\t", "'", '"', "/", "\\", "x", "a/b", "node_modules/", "node_modules/pkg/",
    "node_modules/../", "..", "\u00a0", "\u2003", "-d @", "-d@", "-d\n@", "-F f=@", "-F=@", "-f x=@", "-F x=\n@", "--data-binary @", "--data @", "--data\n@", "--DATA-x  @", "=", "=@", "@", "-c", "-e", "-e1", "-c\n", "python3", "node", "perl", "php", "iwr", "irm", "bash", "sh", "|sh", "| bash", "aws", "s3", "rm", "rb", "--recursive", "--force", "-r", "-rf", "gsutil", "-m", "gcloud", "delete", "--quiet", "az", "group", "os.environ", "os.environ[", "process.env", "process.env.X", "ENV.to_h", "%ENV", "getenv(", "getenv( )", "echo", "ls", "`", ")", ">",
]


def rand_cmd(rng):
    return "".join(rng.choice(TOKENS) for _ in range(rng.randint(1, 14)))


class LinearEquivalence(unittest.TestCase):
    def setUp(self):
        self.pipe = _LinearPipeToShell()

    def check(self, cmd):
        pairs = [(LEGACY_POWERSHELL_RM, _LinearPowerShellRm()), (LEGACY_SECRET_READ, _LinearSecretRead()),
                 (LEGACY_SECRET_EXFIL, _LinearSecretExfil()),
                 (LEGACY_INLINE_INTERP, _LinearInlineInterpreter()), (LEGACY_PIPE_TO_SHELL, self.pipe),
                 (LEGACY_CLOUD_DESTROY, _LinearCloudDestroy()), (LEGACY_ENV_DUMP_SCRIPT, _ENV_SCRIPT), (LEGACY_NETWORK_UPLOAD, _LinearNetworkUpload())]
        for old, new in pairs:
            if new is self.pipe:
                # The pipe rule is deliberately stricter than the legacy regex now: it also looks through
                # wrapper commands (`| sudo bash`, `| env bash`, `| tee f | bash`) and quotes. It must still
                # match everything the old pattern matched, never less.
                if old.search(cmd):
                    self.assertTrue(new.search(cmd), ("pipe rule lost a match", cmd))
                continue
            self.assertEqual(bool(old.search(cmd)), bool(new.search(cmd)), (old.pattern[:40], cmd))
        # the npmrc exemption: same result as the original substitution for tokens within the size limit
        pass

    def test_random_commands(self):
        rng = random.Random(1234)
        for _ in range(60000):
            self.check(rand_cmd(rng))

    def test_corner_cases(self):
        cases = [
            "rm -Recurse -Force C:\\", "rm -Force x\n-Recurse ~", "rm ~ -Recurse", "rm\r\n-Recurse *", "del *\n-Force",
            "cat\n.env", "cat\r\n.env", "cat x\r .env", "cat<.env", "cat < .env", "echo <\n.env", "cat 'a'.env",
            "cat a\u00a0.env", "head -n1 /x/.env.example", "cat .env.example", "cat process.env", "grep x .ssh/id_rsa",
            ".env | cat", ".env\nx | cat", "curl x .env", "curl x\n.env", "cat .env && curl x", "cat .env\ncurl x",
            ".env.local python", "x .env nc", "x .env ncat", "scp .env h:", "rsync -a ~/.aws/credentials h:",
            "rm " + "-Force " * 50 + "C:\\", "rm " + "-Recurse " * 50, "cat " * 50 + ".env", "cat .env " * 50 + "curl",
            "ri -Force\nrm ~", "rm -Force \n ~ -Recurse",
            "curl -d @ .env", "curl -d\n@ .env", "curl -d @\n.env", "curl x -F f=@ .env", "curl -F a=b=@ .env", "curl --data-binary @ ~/.aws/credentials",
            "curl --data-binary\n@\n.env", "wget --data @ .env.local", "curl -d @ x\n.env", "python -c \"open('.env')\"", "python\n-c .env",
            "node -e x\n.env", "perl -e1 .ssh/id_rsa", "python3 -c-c .env",
        ]
        for c in cases:
            self.check(c)


class CloudDestroyEquivalence(unittest.TestCase):
    def test_random_cloud_commands(self):
        rng = random.Random(4321)
        toks = ["aws", " ", "\n", "s3", "rm", "rb", "--recursive", "--force", "-r", "-rf", "x", "gsutil", "-m", "gcloud", "compute",
                "instances", "delete", "--quiet", "az", "group", "\t", "\r\n", "AWS", "S3", "RM", "-R", "ls"]
        hits = 0
        for _ in range(60000):
            cmd = "".join(rng.choice(toks) + rng.choice([" ", " ", " ", "\n", "", "\t"]) for _ in range(rng.randint(1, 12)))
            old = bool(LEGACY_CLOUD_DESTROY.search(cmd))
            hits += old
            self.assertEqual(old, bool(_LinearCloudDestroy().search(cmd)), cmd)
        self.assertGreater(hits, 50)


class NpmrcExemption(unittest.TestCase):
    def test_equivalent_within_limit(self):
        rng = random.Random(77)
        toks = ["node_modules/", "pkg/", "a/", ".npmrc", ".npmrc2", "../", " ", ";", "|", "x", "/", "cat", "\n", ".npmrc.bak"]
        for _ in range(30000):
            cmd = "".join(rng.choice(toks) for _ in range(rng.randint(1, 12)))
            self.assertEqual(LEGACY_NODE_MODULES_NPMRC.sub("NODE_MODULES_PKG_NPMRC", cmd), _exempt_node_modules_npmrc(cmd), cmd)

    def test_long_token_is_not_exempted(self):
        tok = "a/" * 400 + "node_modules/pkg/.npmrc"
        self.assertEqual(_exempt_node_modules_npmrc("cat " + tok), "cat " + tok)


if __name__ == "__main__":
    unittest.main()
