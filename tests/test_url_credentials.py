"""Passwords inside scheme://user:password@host URLs. Synthetic values only."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from hookbrake.redactor import redact_secrets

SRC = str(Path(__file__).resolve().parents[1] / "src")


def red(text, strict=False):
    return redact_secrets(text, strict=strict).text


class TestUrlCredentials(unittest.TestCase):
    def test_password_in_remote_is_redacted_and_host_kept(self):
        r = red("origin\thttps://deploy:S3cr3tP4ss@git.example.test/org/repo.git (fetch)")
        self.assertNotIn("S3cr3tP4ss", r)
        self.assertIn("https://deploy:<REDACTED:URL_CREDENTIALS:", r)
        self.assertIn("@git.example.test/org/repo.git", r)

    def test_scheme_case_and_other_schemes(self):
        for url in ("HTTPS://u:hunter2pw@h.test/r", "Https://u:hunter2pw@h.test/r", "ftp://u:hunter2pw@h.test/x",
                    "sftp://u:hunter2pw@h.test/x", "ssh://u:hunter2pw@h.test/r", "git://u:hunter2pw@h.test/r",
                    "git+https://u:hunter2pw@h.test/r", "wss://u:hunter2pw@h.test/s", "smb://d:hunter2pw@fs.test/s",
                    "amqps://u:hunter2pw@h.test", "rediss://u:hunter2pw@h.test:6380/0"):
            with self.subTest(url=url):
                self.assertNotIn("hunter2pw", red(url))

    def test_json_escaped_slashes(self):
        r = red('{"remote":"https:\\/\\/user:hunter2pw@host.test\\/r.git"}')
        self.assertNotIn("hunter2pw", r)
        self.assertIn("@host.test", r)

    def test_ipv4_ipv6_and_underscore_hosts(self):
        for url in ("https://u:hunter2pw@10.0.0.5:8443/x", "https://u:hunter2pw@[::1]:8443/x",
                    "https://u:hunter2pw@[2001:db8::1]/x", "https://u:hunter2pw@build_host.test/x"):
            with self.subTest(url=url):
                self.assertNotIn("hunter2pw", red(url))

    def test_short_passwords_are_masked_too(self):
        for pw in ("x", "ab"):
            self.assertNotIn(f":{pw}@", red(f"https://u:{pw}@h.test/r"))

    def test_raw_at_sign_inside_password_leaves_no_tail(self):
        r = red("https://user:SEC@RET@host.test/r")
        self.assertNotIn("SEC", r)
        self.assertNotIn("RET", r)
        self.assertIn("@host.test/r", r)

    def test_query_after_host_is_not_swallowed(self):
        r = red("https://u:hunter2pw@a.example.test?email=me@z.example.test")
        self.assertNotIn("hunter2pw", r)
        self.assertIn("@a.example.test?email=me@z.example.test", r)

    def test_two_urls_on_one_line(self):
        r = red("a https://u:firstpw1@h1.test/x b https://v:secondpw2@h2.test/y")
        self.assertNotIn("firstpw1", r)
        self.assertNotIn("secondpw2", r)

    def test_percent_encoded_and_long_passwords(self):
        self.assertNotIn("p%40ss%2Fw0rd", red("https://u:p%40ss%2Fw0rd@h.test/r"))
        self.assertNotIn("x" * 300, red("https://u:" + "x" * 300 + "@h.test/r"))

    def test_ordinary_text_is_untouched(self):
        for line in ("see https://example.test:8080/path?a=1 for details",
                     "https://github.com/org/repo/issues/3",
                     "contact a:b@c.example.test and visit http://host.test:80/",
                     "http://localhost:3000/api/x user@mail.example.test",
                     "https://user@example.test/repo.git",
                     "https://TOKEN-LOOKING-NAME@example.test/repo.git",   # token-only userinfo is not matched (documented)
                     "ssh://git@github.com:22/org/repo.git",
                     "time 12:30:45@host and key:value@thing",
                     "std::map<int,int>://not a url"):
            with self.subTest(line=line):
                self.assertEqual(red(line), line)

    def test_known_token_pattern_and_db_pattern_still_win(self):
        tok = "ghp_" + "a1B2c3D4e5F6g7H8i9J0kLmNoPqRsTuVwXyZ"
        r = red(f"https://x-access-token:{tok}@github.com/o/r.git")
        self.assertNotIn(tok, r)
        self.assertIn("DB_URL_PASSWORD", red("postgres://u:pw1234@db:5432/a"))

    def test_strict_mode_matches_default(self):
        s = "https://u:hunter2pw@h.test/r"
        self.assertNotIn("hunter2pw", red(s, strict=True))

    def test_marker_in_user_part_is_not_mangled(self):
        tok = "ghp_" + "a1B2c3D4e5F6g7H8i9J0kLmNoPqRsTuVwXyZ"
        r = red(f"https://{tok}@github.com/o/r.git")
        self.assertEqual(r.count("<REDACTED:"), 1)
        self.assertRegex(r, r"^https://<REDACTED:GITHUB_PAT:[0-9a-f]{6}>@github\.com/o/r\.git$")
        again = red(r)
        self.assertEqual(again, r)

    def test_unmatched_delimiter_passwords_are_left_whole(self):
        for line in ("https://u:ab?cd@h.test/r", "https://u:ab#cd@h.test/r", "https://u:ab/cd@h.test/r"):
            with self.subTest(line=line):
                self.assertEqual(red(line), line)

    def test_strict_is_fast_on_keyword_free_text(self):
        for s in ("http://u:p@" + "a." * 500000, "a-" * 500000, "word " * 200000):
            t0 = time.time()
            red(s, strict=True)
            self.assertLess(time.time() - t0, 3.0)

    def test_strict_assignment_still_redacts_with_keyword_present(self):
        r = red('x = 1\napi_key = "abcdefghijkl1234"\n' + "pad " * 1000, strict=True)
        self.assertNotIn("abcdefghijkl1234", r)

    def test_adversarial_inputs_are_fast(self):
        cases = ["https://a:" * 30000, "http://u:" + "@" * 100000, "http://u:" + "x" * 500000, "x://a:@" * 30000,
                 "ab://" * 50000, "http://" + "u:" * 100000]
        for s in cases:
            t0 = time.time()
            red(s)
            self.assertLess(time.time() - t0, 2.0, s[:20])


@unittest.skipUnless(os.name == "posix", "runs the wrapper")
class TestWrapIntegration(unittest.TestCase):
    def _run(self, strict):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            if strict:
                Path(home, ".hookbrake").mkdir()
                Path(home, ".hookbrake", "config.toml").write_text("strict_policy = true\n")
            code = ("print('\\n'.join(f'line {i} padding text for the log' for i in range(200))); "
                    "print('remote https://deploy:hunter2pw@git.example.test/o/r.git'); "
                    "print('\\n'.join(f'tail {i} padding text for the log' for i in range(200)))")
            # HOOKBRAKE_HOME pins the state: the default location is outside the home directory
            # now, so a test that invents a HOME has to say where its state lives.
            env = {**os.environ, "HOME": home, "HOOKBRAKE_HOME": str(Path(home, ".hookbrake")),
                   "PYTHONPATH": SRC}
            p = subprocess.run([sys.executable, "-m", "hookbrake.cli", "wrap", "--", sys.executable, "-c", code],
                               cwd=work, env=env, capture_output=True, text=True)
            logs = [f.read_text(encoding='utf-8') for f in Path(home, ".hookbrake", "artifacts").glob("*.log")]
            return p, logs

    def test_stdout_and_raw_log_never_hold_the_password(self):
        for strict in (False, True):
            with self.subTest(strict=strict):
                p, logs = self._run(strict)
                self.assertNotIn("hunter2pw", p.stdout + p.stderr)
                self.assertTrue(logs, "compaction should have saved a raw log")
                for text in logs:
                    self.assertNotIn("hunter2pw", text)
                    self.assertIn("URL_CREDENTIALS", text)


if __name__ == "__main__":
    unittest.main()
