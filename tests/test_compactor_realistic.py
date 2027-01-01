"""Realistic log shapes: the compactor must keep the failure evidence and the final summary. Cases found by audit
(rustc, npm, Java, tsc, segfault, fatal, many failures) were losing it before the marker set was widened."""
import unittest

from hookbrake.compactor import compact_output, _shape_budget

pad = lambda n, p="log line": "\n".join(f"{p} {i} doing ordinary work here" for i in range(n))


class TestRealisticLogs(unittest.TestCase):
    def check(self, name, text, must):
        r = compact_output(text, 4000)
        for m in must:
            with self.subTest(case=name, needle=m):
                self.assertIn(m, r.text)

    def test_cases(self):
        run = self.check
        run("rustc error[E0308]", pad(150)+"\nerror[E0308]: mismatched types\n --> src/main.rs:10:5\n"+pad(150), ["E0308","src/main.rs:10:5"])
        run("go panic", pad(150)+"\npanic: runtime error: index out of range [5] with length 3\n\ngoroutine 1 [running]:\nmain.main()\n\t/app/main.go:12 +0x1d\n"+pad(150), ["panic: runtime error","main.go:12"])
        run("npm ERR", pad(150)+"\nnpm ERR! code ELIFECYCLE\nnpm ERR! errno 1\n"+pad(150), ["ELIFECYCLE"])
        run("java exception", pad(150)+"\nException in thread \"main\" java.lang.NullPointerException\n\tat com.x.Foo.bar(Foo.java:42)\n"+pad(150), ["NullPointerException","Foo.java:42"])
        run("tsc error", pad(150)+"\nsrc/a.ts(12,5): error TS2322: Type 'string' is not assignable to type 'number'.\n"+pad(150), ["TS2322"])
        run("mypy error", pad(150)+"\nsrc/a.py:12: error: Incompatible types in assignment\n"+pad(150), ["Incompatible types"])
        run("gcc error", pad(150)+"\nmain.c:12:5: error: expected ';' before 'return'\n"+pad(150), ["expected ';'"])
        run("ld undefined", pad(150)+"\nundefined reference to `foo'\ncollect2: error: ld returned 1 exit status\n"+pad(150), ["undefined reference"])
        run("segfault", pad(150)+"\nSegmentation fault (core dumped)\n"+pad(150), ["Segmentation fault"])
        run("FATAL lowercase", pad(150)+"\nfatal: not a git repository\n"+pad(150), ["fatal: not a git"])
        run("docker build fail", pad(150)+"\nERROR: failed to solve: process \"/bin/sh -c pip install x\" did not complete successfully: exit code: 1\n"+pad(150), ["failed to solve"])
        run("pip no matching", pad(150)+"\nERROR: No matching distribution found for foo==9\n"+pad(150), ["No matching distribution"])
        run("exit code line", pad(300)+"\nProcess exited with code 137 (OOM killed)\n", ["137"])
        run("warning only deprecation", pad(150)+"\nDeprecationWarning: x is removed in 2.0, use y\n"+pad(150), ["DeprecationWarning"])
        run("pytest failure", "============ test session starts ============\n"+"\n".join(f"tests/test_{i}.py ....................  [{i}%]" for i in range(100))+"\n=== FAILURES ===\n___ test_x ___\n    def test_x():\n>       assert f(1) == 2\nE       assert 3 == 2\n\ntests/test_x.py:9: AssertionError\n=== short test summary info ===\nFAILED tests/test_x.py::test_x - assert 3 == 2\n=== 1 failed, 500 passed in 3.2s ===", ["assert 3 == 2","1 failed, 500 passed","test_x.py:9"])
        fails="".join(f"___ test_{i} ___\n    def t():\n>       assert a == b\nE       assert {i} == 0\n\ntests/test_f.py:{i}: AssertionError\n" for i in range(120))
        run("120 failures summary kept", "=== test session starts ===\n=== FAILURES ===\n"+fails+"=== short test summary info ===\n"+"\n".join(f"FAILED tests/test_f.py::test_{i}" for i in range(120))+"\n=== 120 failed, 0 passed in 9s ===", ["120 failed, 0 passed"])
        run("120 failures last failure kept", "=== test session starts ===\n=== FAILURES ===\n"+fails+"=== 120 failed in 9s ===", ["test_119"])
        run("jest failure ●", "\n".join(f"PASS src/a{i}.test.js" for i in range(200))+"\nFAIL src/b.test.js\n  ● suite › does thing\n    expect(received).toBe(expected)\n    Expected: 2\n    Received: 3\nTests: 1 failed, 200 passed", ["Expected: 2","Received: 3"])
        run("unittest FAIL", ("."*80+"\n")*30+"======\nFAIL: test_a (t.T)\n----\nTraceback (most recent call last):\n  File \"t.py\", line 3\nAssertionError: 1 != 2\n\nRan 2400 tests in 3s\n\nFAILED (failures=1)", ["1 != 2","FAILED (failures=1)"])
        run("dedup distinct ts only", "\n".join(f"2026-01-01 00:00:{i%60:02d} retrying connection to db host-a" for i in range(60))+"\nERROR connection refused\n", ["connection refused"])
        run("line ending ok hides error text", pad(100)+"\nwarning: config key deprecated ... ok\ntest db_migration ... ok\n"+pad(100), [])
        run("PASS line with failure words", "\n".join(f"PASS src/a{i}.test.js" for i in range(150))+"\nPASS src/err.test.js (console.error: Unhandled promise rejection token expired)\n", ["Unhandled promise rejection"])
        run("verbose PASSED line w/ data", "\n".join(f"tests/t.py::test_{i} PASSED" for i in range(300))+"\ntests/t.py::test_slow PASSED  [warn: took 45s, flaky]\n", [])
        run("CRLF failure", pad(200).replace("\n","\r\n")+"\r\nFAILED tests/x.py::t - boom\r\n"+pad(10), ["boom"])
        run("big jest PASS w/ unhandled rejection", "\n".join(f"PASS src/a{i}.test.js" for i in range(300))+"\nPASS src/err.test.js (console.error: Unhandled promise rejection token expired)\n", ["Unhandled promise rejection"])
        run("big verbose PASSED w/ warn", "\n".join(f"tests/t.py::test_{i} PASSED" for i in range(300))+"\ntests/t.py::test_slow PASSED  [warn: took 45s, flaky]\n", ["took 45s"])

def _pytest_run(n):
    fl = "".join(f"___ test_f{i} ___\n    def t():\n        x = {i}\n>       assert x == 0\nE       assert {i} == 0\n\ntests/test_f.py:{i}: AssertionError\n" for i in range(n))
    ok = "\n".join(f"tests/test_ok_{i}.py ....................  [{i // 4}%]" for i in range(400))
    return ("=== test session starts ===\n" + ok + "\n=== FAILURES ===\n" + fl + "=== short test summary info ===\n"
            + "\n".join(f"FAILED tests/test_f.py::test_f{i} - assert {i} == 0" for i in range(n)) + f"\n=== {n} failed, 400 passed in 9s ===")


class TestManyFailures(unittest.TestCase):
    def test_summary_always_kept_and_every_failure_listed_when_it_fits(self):
        for n in (15, 20, 30, 40, 100):
            with self.subTest(n=n):
                log = _pytest_run(n)
                r = compact_output(log, 4000)
                self.assertIn(f"{n} failed, 400 passed", r.text)
                from hookbrake.compactor import _strip_id_block
                # The bound is 40% of the log, and the complete id block rides outside it (v3b).
                self.assertLessEqual(len(_strip_id_block(r.text)), _shape_budget(len(log)))
                shown = sum(1 for i in range(n) if f"test_f{i}" in r.text)
                if shown < n:
                    self.assertIn("lines that look like failures", r.text)  # explicit signal when not all fit
                if n <= 20:
                    self.assertEqual(shown, n)

    def test_single_huge_line_keeps_the_error(self):
        text = "start\n" + "x" * 200000 + " ERROR: disk full at block 7 " + "y" * 200000 + "\nend"
        r = compact_output(text, 4000)
        self.assertIn("disk full", r.text)
        self.assertLess(r.final_chars, 4000)


if __name__ == "__main__":
    unittest.main()
