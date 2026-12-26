# Wrapper semantic fidelity: what it changes and what it does not

HB-05 of the trust-readiness audit asks for differential tests of `hookbrake wrap` against the same command
run without it, and a named behaviour for every case where the two differ. This is the measurement;
`tests/test_wrapper_fidelity.py` is the test that holds it.

Method: the same command is run twice in the same scratch home and working directory, once directly and
once through `hookbrake wrap -- <command>`, and stdout, stderr and exit status are compared byte for byte.
Eighteen cases across quoting, pipes, redirects, stdin, environment expansion, the working directory,
non-UTF-8 output, exit codes and signals.

## Identical

| Case | What it exercises |
| --- | --- |
| `exit-0`, `exit-1`, `exit-42` | exit status and stream separation |
| `quoting-double`, `quoting-single`, `quoting-dollar` | double quotes, single quotes with an embedded quote, `$VAR` expansion |
| `pipe` | a three-stage pipeline (`printf | sort | head`) |
| `redirect` | `>`, then reading the file back |
| stdin | a command that reads its input from a pipe, compared byte for byte |
| `env` | a variable whose value contains spaces |
| `cwd` | the child's working directory |
| `stderr-only` | a command that writes only to stderr |
| `no-trailing-newline` | output without a final newline is not given one |
| `empty-output` | a command that prints nothing prints nothing |
| non-UTF-8 output | bytes that are not valid UTF-8 pass through unchanged (the wrapper's byte mode) |

The wrapper does not rewrite the command line: it resolves the executable, runs it with the same argv, and
relays the streams. Quoting therefore behaves exactly as it does without the wrapper, because the shell has
already done the quoting by the time the wrapper sees argv.

## Named differences

1. **A child killed by a signal.** On POSIX, Python reports `-15` for SIGTERM and `-2` for SIGINT; the
   wrapper reports `143` and `130`, the shell's `128 + signal` convention. Both are correct in their own
   frame, and the wrapper is the process a shell sees. Asserted in
   `test_a_signal_is_reported_in_the_shells_convention` and `test_sigint_is_reported_as_130`.
   **Windows has no signal exit status at all**: a process ends with an exit code, so SIGTERM arrives as
   exit code `15` and the wrapper passes `15` through, and a console interrupt surfaces as the
   interpreter's own `2`, not `130`. The tests assert those values on Windows and say why; nothing is
   skipped.
2. **A command that cannot be launched.** The status matches (`126` for not executable, `127` for not found);
   the message is HookBrake's own one line instead of a Python `OSError` repr, because the wrapper is
   explaining the failure to a model that would otherwise read a traceback as the command's output. Asserted
   in `test_a_command_that_cannot_be_launched_keeps_its_status_and_gets_one_line`.

## Differences that are features, and are measured elsewhere

- **Compaction.** Above the configured size an output is replaced by a digest with a recovery pointer. That
  is the product, not a fidelity defect; the failure-preservation tests
  (`tests/test_compactor_real_outputs.py`, `tests/test_compactor_realistic.py`) hold the decisive lines, and
  `benchmarks/run_benchmarks.py` asserts the sentinel survives in four workload shapes.
- **Redaction.** A matched secret is replaced with `<REDACTED:...>` and a note is written to stderr. That is
  the product; `docs/audit/secret-data-path.md` is the map of where it applies.
- **Notes.** `[hookbrake: ...]` lines on stderr describe a decision. They are additive and never replace the
  command's own output.

## Bypass routes

A wrapper only guards what is routed through it. Named, because a fidelity claim that ignores them would be
the same overstatement the audit objected to:

- a host that does not wrap the command (the hook path, covered separately by `hookbrake selfcheck`);
- a command run from a session whose PATH does not put the shim first (`hookbrake shim check --live` proves
  this per session);
- a process the agent starts that outlives the wrapped call (a daemon), which the wrapper never sees again;
- `exec` replacing the shell: the wrapper's own process is replaced, so it cannot report on what follows.

The last two are properties of the process model, not bugs in the wrapper, and no test here claims otherwise.

## What this does not measure

- Latency. `hookbrake wrap` costs one Python start; the figure for this build is not measured here.
- Host delivery. Whether a host runs the wrapped command at all is a host question, and the support matrix
  says which hosts have been proven.
- Windows beyond the cases named above. These tests were written and run on Linux; the first Windows run
  of the file (3.12) failed three cases, which are now platform-aware: stdin is compared in binary because
  a text-mode pipe translates line endings on both sides, and the two signal cases assert the Windows exit
  codes with the reason stated. The quoting cases still go through `sh`, so they measure whatever `sh` the
  platform provides; a Windows shell that is not a POSIX shell is not covered here.
