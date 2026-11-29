import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.circuit_breaker import _is_readonly_poll, evaluate_pre_tool_loop
from hookbrake.config import HookBrakeConfig
from hookbrake.state import StateStore, _is_generated_artifact, compute_git_state_hash


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})


def bump(path, text):
    path.write_text(text)
    t = time.time() + bump.n
    bump.n += 1
    os.utime(path, (t, t))


bump.n = 1


def ev(cmd, cwd):
    return HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                     tool_input={"command": cmd}, cwd=str(cwd))


class GeneratedArtifactFingerprint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, "init", "-q")
        (self.root / "app.py").write_text("x = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "init")

    def tearDown(self):
        self.tmp.cleanup()

    def test_rewritten_pyc_does_not_change_fingerprint(self):
        base = compute_git_state_hash(str(self.root))
        pyc = self.root / "__pycache__" / "app.cpython-310.pyc"
        pyc.parent.mkdir()
        bump(pyc, "a")
        h1 = compute_git_state_hash(str(self.root))
        bump(pyc, "bbbb")
        h2 = compute_git_state_hash(str(self.root))
        cache = self.root / ".pytest_cache" / "v" / "cache" / "lastfailed"
        cache.parent.mkdir(parents=True)
        bump(cache, "{}")
        h3 = compute_git_state_hash(str(self.root))
        self.assertEqual({base, h1, h2, h3}, {base})

    def test_real_changes_still_change_fingerprint(self):
        h0 = compute_git_state_hash(str(self.root))
        bump(self.root / "app.py", "x = 2\n")
        h1 = compute_git_state_hash(str(self.root))
        new = self.root / "new_module.py"
        bump(new, "a = 1\n")
        h2 = compute_git_state_hash(str(self.root))
        bump(new, "a = 22\n")
        h3 = compute_git_state_hash(str(self.root))
        self.assertEqual(len({h0, h1, h2, h3}), 4)

    def test_same_size_edit_changes_fingerprint(self):
        f = self.root / "app.py"
        st = f.stat()
        h0 = compute_git_state_hash(str(self.root))
        f.write_text("x = 9\n")
        # git itself can miss a same-size, same-mtime edit (racy index), so move mtime a little.
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 3_000_000_000))
        self.assertEqual(f.stat().st_size, st.st_size)
        self.assertNotEqual(h0, compute_git_state_hash(str(self.root)))

    def test_content_hash_sees_same_size_same_mtime_edit_under_constant_status(self):
        # Fix git's status output so the only signal is file content (no filesystem or index race).
        from unittest import mock
        f = self.root / "app.py"
        f.write_text("x = 1\n")
        t = 1_700_000_000
        os.utime(f, (t, t))
        real_run = subprocess.run

        def fake_run(cmd, *a, **k):
            if "status" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=" M app.py\n", stderr="")
            return real_run(cmd, *a, **k)

        with mock.patch("hookbrake.state.subprocess.run", side_effect=fake_run):
            h0 = compute_git_state_hash(str(self.root))
            f.write_text("x = 9\n")
            os.utime(f, (t, t))
            h1 = compute_git_state_hash(str(self.root))
            h2 = compute_git_state_hash(str(self.root))
        self.assertEqual(h1, h2)
        self.assertNotEqual(h0, h1)

    def test_artifact_policy_is_narrow(self):
        for p in ("__pycache__/a.pyc", "pkg/__pycache__/a.cpython-310.pyc", "x.pyc", ".pytest_cache/v/x", ".coverage",
                  "pkg.egg-info/PKG-INFO", "src\\__pycache__\\a.pyc"):
            self.assertTrue(_is_generated_artifact(p), p)
        for p in ("app.py", "new_module.py", "build/out.js", "dist/pkg.whl", "notes.txt", "pycache_notes.md", "tests/test_pyc.py",
                  "data/cache.json"):
            self.assertFalse(_is_generated_artifact(p), p)

    def test_self_dirtying_pytest_loop_is_blocked_on_third_identical_call(self):
        self.aux = tempfile.TemporaryDirectory()
        self.addCleanup(self.aux.cleanup)
        cfg = HookBrakeConfig(home_dir=Path(self.aux.name))
        store = StateStore(Path(self.aux.name) / "state.db")
        pyc = self.root / "__pycache__" / "app.cpython-310.pyc"
        pyc.parent.mkdir()
        decisions = []
        for i in range(3):
            bump(pyc, "run%d" % i)
            d, a, g, t = evaluate_pre_tool_loop(ev("pytest -q", self.root), store, cfg)
            decisions.append(d.allowed)
            if d.allowed:
                store.record_call("s", "Bash", a, g, target_key=t)
        self.assertEqual(decisions, [True, True, False])

    def test_committed_and_modified_pyc_does_not_hide_the_loop(self):
        pyc = self.root / "__pycache__" / "app.cpython-310.pyc"
        pyc.parent.mkdir()
        bump(pyc, "a")
        git(self.root, "add", "-f", "-A")
        git(self.root, "commit", "-qm", "pyc")
        h0 = compute_git_state_hash(str(self.root))
        bump(pyc, "changed")
        self.assertEqual(h0, compute_git_state_hash(str(self.root)))

    def test_source_edit_between_runs_resets_the_count(self):
        self.aux = tempfile.TemporaryDirectory()
        self.addCleanup(self.aux.cleanup)
        cfg = HookBrakeConfig(home_dir=Path(self.aux.name))
        store = StateStore(Path(self.aux.name) / "state.db")
        for i in range(6):
            bump(self.root / "app.py", "x = %d\n" % (i + 10))
            d, a, g, t = evaluate_pre_tool_loop(ev("pytest -q", self.root), store, cfg)
            self.assertTrue(d.allowed, i)
            store.record_call("s", "Bash", a, g, target_key=t)


class ReadonlyPollAllowlist(unittest.TestCase):
    def poll(self, cmd, cfg=None):
        return _is_readonly_poll(ev(cmd, "."), cfg)

    def test_status_commands_are_polls(self):
        for c in ("gh run view 123", "gh run view 123 --json status,conclusion", "gh run list --limit 5", "gh pr checks 7",
                  "gh pr status", "gh pr view 7 --json state", "kubectl get pods", "kubectl get pods -n prod",
                  "kubectl describe pod web-1", "docker ps", "docker ps -a", "docker compose ps", "docker compose ps --status running", "kubectl get pods -l app=web --no-headers", "kubectl get pods -o wide", "kubectl get pods --output=yaml",
                  "gh run view 1 --log-failed -j 5", "gh pr list --state open --limit 5", "git status"):
            self.assertTrue(self.poll(c), c)

    def test_side_effects_and_unverified_flags_are_not(self):
        for c in ("gh run view 123 --web", "gh pr checks 7 --watch", "gh run view 1 && rm x", "gh run rerun 123", "gh pr merge 7",
                  "gh api repos/x/y", "kubectl delete pod x", "kubectl get pods -f x.yaml", "kubectl get --raw /x",
                  "kubectl get pods --kubeconfig other", "kubectl exec x -- ls", "docker run x", "docker rm x",
                  "kubectl get pods > out.txt", "kubectl get pods $(x)", "gh run view " + "1" * 400,
                  "kubectl get pods -o jsonpath={.items}", "kubectl get pods -o jsonpath={.items}", "kubectl get pods -o custom-columns=A:.a", "kubectl get pods --watch-only", "kubectl get pods --output-watch-events", "kubectl get pods --context other", "kubectl get pods -s http://x",
                  "gh run view 1 --template x", "gh pr list --app x --unknown", "docker ps --format x", "docker compose ps --orphans=false",
                  "gh run view 1 -w", "gh run list -w ci", "kubectl get pods -wn x", "gh pr checks 7 -i 1"):
            self.assertFalse(self.poll(c), c)

    def test_user_poll_commands_are_literal_token_prefixes(self):
        cfg = HookBrakeConfig(readonly_poll_commands=["terraform plan", "ls -l build"])
        self.assertTrue(self.poll("terraform plan -out=x", cfg))
        self.assertTrue(self.poll("ls -l build", cfg))
        self.assertFalse(self.poll("terraform apply", cfg))
        self.assertFalse(self.poll("terraform plan; rm x", cfg))
        self.assertFalse(self.poll("lsof", HookBrakeConfig(readonly_poll_commands=["ls"])))

    def test_polls_have_a_finite_budget(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = HookBrakeConfig(home_dir=Path(d))
            store = StateStore(Path(d) / "s.db")
            allowed = 0
            for _ in range(40):
                dec, a, g, t = evaluate_pre_tool_loop(ev("gh run view 123", d), store, cfg, git_hash="same")
                if not dec.allowed:
                    break
                allowed += 1
                store.record_call("s", "Bash", a, g, target_key=t)
            self.assertEqual(allowed, 19)

    def test_failing_non_poll_loop_still_stops_at_three(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = HookBrakeConfig(home_dir=Path(d))
            store = StateStore(Path(d) / "s.db")
            res = []
            for _ in range(3):
                dec, a, g, t = evaluate_pre_tool_loop(ev("pytest -q", d), store, cfg, git_hash="same")
                res.append(dec.allowed)
                if dec.allowed:
                    store.record_call("s", "Bash", a, g, target_key=t)
            self.assertEqual(res, [True, True, False])


class RepoCannotSetPolls(unittest.TestCase):
    def test_repo_hookbrake_toml_is_ignored_for_poll_commands(self):
        from hookbrake.config import load_config
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as repo:
            (Path(repo) / "hookbrake.toml").write_text('readonly_poll_commands = ["rm -rf"]\n')
            old = os.environ.get("HOOKBRAKE_HOME")
            os.environ["HOOKBRAKE_HOME"] = home
            try:
                cfg = load_config(repo)
            finally:
                if old is None:
                    os.environ.pop("HOOKBRAKE_HOME")
                else:
                    os.environ["HOOKBRAKE_HOME"] = old
            self.assertEqual(cfg.readonly_poll_commands, [])


if __name__ == "__main__":
    unittest.main()


class PostRunBaseline(unittest.TestCase):
    """The command's own outputs must not look like progress; edits between calls must."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.aux = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, "init", "-q")
        (self.root / "app.py").write_text("x = 1\n")
        self.set_script("import sys, time\nopen('out.log', 'w').write(str(time.time_ns()))\nsys.exit(1)\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "i")
        self.cfg = HookBrakeConfig(home_dir=Path(self.aux.name))

    def set_script(self, body):
        (self.root / "run.py").write_text(body)

    def tearDown(self):
        self.tmp.cleanup()
        self.aux.cleanup()

    def run_wrapped(self):
        from hookbrake.wrapper import run_wrapped_command
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = run_wrapped_command([sys.executable, "run.py"], session_id="s", cwd=str(self.root), config=self.cfg)
        return code, err.getvalue()

    def test_command_writing_its_own_untracked_log_is_blocked_on_third_call(self):
        results = [self.run_wrapped() for _ in range(3)]
        self.assertEqual([c for c, _ in results[:2]], [1, 1])
        self.assertEqual(results[2][0], 2)
        self.assertIn("loop-breaker", results[2][1])

    def test_edit_between_calls_resets_the_count(self):
        for i in range(6):
            (self.root / "app.py").write_text("x = %d\n" % (i + 5))
            code, _ = self.run_wrapped()
            self.assertEqual(code, 1, i)

    def test_new_untracked_source_between_calls_resets_the_count(self):
        self.run_wrapped()
        self.run_wrapped()
        (self.root / "fix.py").write_text("y = 1\n")
        code, _ = self.run_wrapped()
        self.assertEqual(code, 1)


class UnknownState(unittest.TestCase):
    def test_unreadable_state_is_never_equal(self):
        self.assertNotEqual(compute_git_state_hash(""), compute_git_state_hash(""))
        self.assertNotEqual(compute_git_state_hash("/nonexistent/x"), compute_git_state_hash("/nonexistent/x"))

    def test_git_timeout_is_unknown_not_unchanged(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q")
            real = subprocess.run

            def slow(cmd, *a, **k):
                if "status" in cmd:
                    raise subprocess.TimeoutExpired(cmd, 1.5)
                return real(cmd, *a, **k)

            with mock.patch("hookbrake.state.subprocess.run", slow):
                self.assertNotEqual(compute_git_state_hash(d), compute_git_state_hash(d))

    def test_outside_git_fingerprint_is_stable_and_sees_changes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.py").write_text("x = 1\n")
            h0 = compute_git_state_hash(d)
            self.assertEqual(h0, compute_git_state_hash(d))
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "a.pyc").write_text("1")
            (root / "node_modules").mkdir()
            (root / "node_modules" / "m.js").write_text("1")
            self.assertEqual(h0, compute_git_state_hash(d))
            f = root / "a.py"
            st = f.stat()
            f.write_text("x = 2\n")
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))  # same size, same mtime
            h1 = compute_git_state_hash(d)
            self.assertNotEqual(h0, h1)
            (root / "new.py").write_text("")
            self.assertNotEqual(h1, compute_git_state_hash(d))

    def test_outside_git_caps_fall_back_to_unknown(self):
        from unittest import mock
        import hookbrake.state as S
        with tempfile.TemporaryDirectory() as d:
            for i in range(5):
                (Path(d) / f"f{i}.txt").write_text("x")
            with mock.patch.object(S, "_FS_MAX_FILES", 3):
                self.assertNotEqual(compute_git_state_hash(d), compute_git_state_hash(d))
            with mock.patch.object(S, "_FS_MAX_CONTENT_BYTES", 2):
                self.assertTrue(compute_git_state_hash(d).startswith("unknown-"))

    def test_outside_git_repeated_command_blocks_and_edit_resets(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as home:
            cfg = HookBrakeConfig(home_dir=Path(home))
            store = StateStore(Path(home) / "s.db")
            res = []
            for _ in range(3):
                dec, a, g, t = evaluate_pre_tool_loop(ev("pytest -q", d), store, cfg)
                res.append(dec.allowed)
                if dec.allowed:
                    store.record_call("s", "Bash", a, g, target_key=t)
            self.assertEqual(res, [True, True, False])
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as home:
            cfg = HookBrakeConfig(home_dir=Path(home))
            store = StateStore(Path(home) / "s.db")
            for i in range(6):
                (Path(d) / "a.py").write_text("x = %d\n" % i)
                dec, a, g, t = evaluate_pre_tool_loop(ev("pytest -q", d), store, cfg)
                self.assertTrue(dec.allowed)
                store.record_call("s", "Bash", a, g, target_key=t)


class RewrittenReportsStillBlock(PostRunBaseline):
    def test_tracked_junit_and_coverage_rewrites_do_not_hide_the_loop(self):
        self.set_script(
            "import sys, time\n"
            "for n in ('junit.xml', 'coverage.xml'):\n"
            "    open(n, 'w').write(str(time.time_ns()))\n"
            "sys.exit(1)\n"
        )
        (self.root / "junit.xml").write_text("0\n")
        (self.root / "coverage.xml").write_text("0\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "reports")
        codes = [self.run_wrapped()[0] for _ in range(3)]
        self.assertEqual(codes, [1, 1, 2])
