# Parser design

Status: design for review. No code written against it yet.
Scope: how the pre-tool firewall decides, and how the state store behaves under concurrency.
Evidence: `docs/audit/DEFECTS.md` (140 rows) and the corpus in `audit/`.

## 1. The problem with deciding on strings

The firewall reads the command as text and asks a list of regular expressions and linear scanners
whether it looks dangerous. Every defect in the register that is not a documentation error traces
back to one of three consequences of that choice:

1. **A regex sees characters; the shell sees structure.** `curl x | bash` is caught. `curl x | sudo bash`,
   `curl x | env bash`, `curl x | tee /tmp/a | bash` were not (SEC-2) - each one is the same
   behaviour with a different shape of text.
2. **The text can mean something other than it says.** Quotes, backslash escapes, `$'...'`,
   parameter expansion, command substitution and variables all change what runs while leaving a
   string that a pattern either misses or misreads. `_deescape_shell`, `_expand_echo_substs` and
   `_expand_simple_vars` in `firewall.py` are partial, hand-built answers to this, and each one is a
   source of both misses and false positives.
3. **A path is only a path once it is resolved.** `link/x` where `link` points into a protected
   folder, `/etc//passwd`, `/etc/./passwd`, `~/.ssh/../.ssh/id_rsa`, a Windows drive path, and a
   macOS `/var` -> `/private/var` alias are all the same file and were not all recognised
   (SEC-3, SEC-4, and three separate CI failures on macOS and Windows).

The consequence the user feels is not only a miss. A pattern that fires on text it does not
understand denies work that is safe: 8 hook processes racing each other denied a plain `ls -la`
in 5 of 24 runs, and a held lock stalled a hook for more than 40 seconds. A guard that is wrong in
either direction stops being trusted, and an untrusted guard gets switched off.

So the decision has to be made on what the command *is*, and the state store must never be able to
change a verdict or stall a hook.

## 2. What this design does not do

- It does not try to decide what a command *will* do. It decides what the command *is*: which verbs,
  on which operands, with which data flowing where. A command whose meaning depends on something
  unknowable at hook time is treated as unknown, not guessed (§5).
- It does not sandbox, trace, or run anything.
- It does not replace the audit log, the redactor, the compactor, or any feature outside the
  firewall and the state store.
- It does not change a single config key. Features are added, not renamed (§13).

## 3. Shape

```
command text + dialect + cwd
   -> lexer        tokens: word (with quoting parts), operator, redirect, heredoc body
   -> parser       tree: List, Pipeline, And/Or, Subshell, Group, Command{verb, words}, Redirect, Assignment
   -> resolver     word -> {raw, dequoted, kind, path?, unresolved?}
   -> normaliser   (dialect, verb) -> canonical verb + flags{name: value}
   -> rules        predicates over tree nodes, each returning allow / ask / deny / no-opinion
   -> verdict      deny > ask > allow; a parse failure is deny (§10)
```

Each layer is a module with no knowledge of the others' internals:

| Module | Owns |
| --- | --- |
| `hookbrake/syntax/lexer.py` | Quoting, escapes, operators, heredocs. No dialect policy beyond a mode flag. |
| `hookbrake/syntax/parse.py` | Grammar per dialect, producing the node types below. |
| `hookbrake/syntax/resolve.py` | Word resolution: dequoting, tilde, path detection, `realpath`, symlink resolution on both sides. |
| `hookbrake/syntax/verbs.py` | The verb and flag model per dialect: aliases, builtins, flag arity. |
| `hookbrake/syntax/rules/*.py` | One module per rule family, each a pure function of a node. |

## 4. The tree

Node types, shared by all three dialects (a dialect simply never produces some of them):

```
Command    verb: str, words: list[Word], redirects: list[Redirect], assignments: list[Assignment]
Pipeline   stages: list[Node], pipe_ops: list[str]        # |, |&
Chain      parts: list[Node], ops: list[str]              # &&, ||, ;, &
Subshell   body: Node                                     # ( ... ), $( ... ) as a command
Group      body: Node                                     # { ... }
Redirect   fd: int|None, op: str, target: Word            # >, >>, <, 2>, &>, <<, <<<
Word       parts: list[Part], raw: str, value: str|None, kind: str
Part       Literal | SingleQuoted | DoubleQuoted | Escape | ParamExp | CmdSubst | Glob | Brace
Assignment name: str, value: Word
Heredoc    delimiter: Word, body: str, strip_tabs: bool
```

What the lexer must get right, because each one is a current defect:

- Single quotes: literal, no expansion. Double quotes: expansion, no word splitting, no globbing.
  `$'...'` with escapes. Backslash outside quotes.
- `ParamExp` covers `$X`, `${X}`, `${X:-y}`, `${X#p}`, `${!X}`, `${X/a/b}`, arrays `${X[@]}`.
  The node keeps the raw form and the parameter name; it does not evaluate.
- `CmdSubst` covers `$(...)`, backticks, and process substitution `<( )` / `>( )`.
- Heredocs: the body is attached to the command that introduced it, and the body is *data*, never a
  command - except when the command is an interpreter (§9, inline interpreter rule).
- Operators are tokens, not characters: `&&`, `||`, `;`, `&`, `|`, `|&`, newline.
- Globs (`*`, `?`, `[abc]`, `**`) are marked as globs, not treated as literal names.

PowerShell adds: `-Name:value` and `-Name value` parameters, `--%`, here-strings `@" ... "@`,
subexpressions `$( )`, script blocks `{ }`, the call operator `&`, splatting `@args`, and the
aliases (`ri`, `del`, `erase`, `rm`, `rmdir`, `rd`, `mi`, `move`, `cp`, `copy`, `ls`, `gci`, `iwr`,
`irm`, `iex`, `curl`, `wget`). Aliases are resolved through a table in `verbs.py`, not guessed.

cmd.exe adds: `cmd /c "..."` nesting, `^` escaping, `%VAR%`, `&`/`&&`/`||` inside quotes, and
`for /f` loops. `del`, `erase`, `rd`, `rmdir`, `format`, `takeown`, `icacls` are verbs.

## 5. Unresolved values

A word is **unresolved** when its value at hook time depends on something the hook cannot know:
a variable that is not a literal assignment in the same command, a command substitution, an
unexpanded glob, a PowerShell subexpression, or `%VAR%` in cmd.

The rule, and it is the core of the fail-closed policy:

> An unresolved word never matches a rule as *safe*. It matches a rule as *possibly any value*.
> A rule that would deny, or ask, for any value the unresolved word could take denies the command,
> and says which word it could not resolve.

Concretely, `rm -rf $DIR/x` with `DIR` unset in this command is a deny with "cannot resolve $DIR".
`ls $DIR` is an allow, because no rule denies an `ls` of an unknown path. `cat ~/.ssh/id_rsa` is
resolved: tilde is expanded by the resolver, not by the shell.

Variables assigned in the same command (`X=/etc; rm -rf $X/passwd`) are resolved by a single pass
over the `Chain`'s assignments, left to right, before the rule pass. Anything assigned from a
substitution (`X=$(cat f)`) stays unresolved.

## 6. Operands, paths, and identity

Every `Word` that could name a file is resolved to a canonical path before any rule looks at it:

1. Dequote to the word's value.
2. Expand `~` and `~user` from the passwd entry, not from `$HOME`, so a hostile `HOME` does not move it.
3. If the word is relative, join the event's `cwd` - the directory the hook was called for, not the
   process's own cwd.
4. `os.path.realpath` **on both sides**: the operand and each protected pattern. This is what makes
   `link/x` and `/var/...` and `/etc//passwd` resolve correctly, and it is the fix for the three
   path defects and the macOS/Windows CI failures.
5. A Windows drive path (`C:\...`, `C:/...`), a UNC path (`\\server\share`), and a device path
   (`\\.\`, `\\?\`) are paths, whether or not the host is Windows. Path identity is decided by the
   shape of the string, not by `os.name` of the machine running the hook.
6. Case folding on Windows and macOS for comparison only; the original text is what gets reported.

Protected patterns keep their current semantics (prefix match on the resolved path, with the
documented exemptions such as `node_modules/.npmrc`). The difference is that both sides are
resolved and compared as paths instead of being matched as substrings.

## 7. The verb and flag model

A rule needs to ask "is this `rm` with `-r` and `-f` on a protected path", not "does this string
match `rm\s+-rf`". `verbs.py` maps each dialect's spelling to one canonical verb and parses flags
with their arity:

```
("posix",   "rm")          -> ("file.delete", recursive_flag="-r|--recursive", force_flag="-f|--force")
("powershell","Remove-Item") -> ("file.delete", recursive_flag="-Recurse", force_flag="-Force")
("cmd",     "del")         -> ("file.delete", recursive_flag="/s", force_flag="/q|/f")
("posix",   "git push")    -> ("git.push", flags with arity, "--force" / "-f" / "--force-with-lease")
```

Two properties matter:

- **Flag arity is declared**, so `rm -rf -- /etc` and `git push origin +main` and
  `git push --force origin main` and `git push origin :main` all parse into the same shape.
- **An unknown flag on a known verb is not a wildcard.** `rm --unknown-flag /etc/passwd` still
  yields verb `file.delete` with operand `/etc/passwd`; the rule fires on the operand, not on the flag.
  Where a flag would change the meaning of an operand (`git push --delete`, `tar -x --to-command`),
  the flag is in the table with its effect declared.

## 8. Rules as predicates

Each rule family is a function over the tree that returns `deny`, `ask`, `allow` or `no-opinion`
with a reason. The families, and what replaces what:

| Rule | Was | Becomes |
| --- | --- | --- |
| Pipe to shell | `_LinearPipeToShell`, `_pipe_target_is_shell` | Pipeline where the last stage's verb is a shell or an interpreter, and an earlier stage is a network fetch or an unknown producer. Wrapper verbs (`sudo`, `env`, `nice`, `xargs`, `tee`) are transparent: the rule looks through them to the real consumer. |
| Protected write | `_check_system_redirect`, `_check_protected_shell` | Any `Redirect` whose target resolves into a protected path, any verb in the `file.write` class with a protected operand. |
| Protected delete | `_LinearPowerShellRm`, `_check_rm_traversal` | `file.delete` verb, recursive or not, with a protected operand, plus `..` traversal resolved before matching. |
| Secret read / exfil | `_LinearSecretRead`, `_LinearSecretExfil` | A `file.read` verb on a secret path, or a network verb whose argument carries a secret-shaped value or a secret path. |
| Force push to primary | `_check_force_push_primary`, `_deletes_primary_branch` | `git.push` verb with a force flag or a delete refspec, resolved branch name. |
| Cloud destroy | `_LinearCloudDestroy` | Verbs from the cloud CLIs in a destroy class, with the resource operand. |
| Inline interpreter | `_LinearInlineInterpreter` | Interpreter verb with `-c`/`-e`/`-Command`/`/c`: the argument is lexed and parsed as the target dialect and the rules run again on the result, to a bounded depth. |
| Agent config | `_check_agent_config` | `file.write` verb whose operand resolves into an agent config path. |

Rules run over every node in the tree, including inside subshells, command substitutions, script
blocks, and inline interpreter arguments.

## 9. Data flow, not just verbs

Two behaviours the string scanner cannot express, both already in the register as misses:

- **The consumer decides.** `xargs rm -rf` is a delete; `tee /etc/passwd` is a protected write;
  `curl x | sh -s -- arg` is pipe-to-shell. The rule follows the pipeline: what feeds a verb is part
  of what the verb is.
- **The interpreter's argument is code.** `python -c "import os; os.remove(...)"`,
  `pwsh -Command "Remove-Item ..."`, `cmd /c "del ..."` are parsed as their own dialect and judged.
  Where the argument is unresolvable (a here-doc fed from a substitution), the rule says so and denies.

## 10. Failure policy

| Situation | Verdict | Why |
| --- | --- | --- |
| Parse error, unexpected token, unterminated quote | **deny**, message names the construct | A command the guard cannot read is a command it cannot judge. |
| Command too long for the parser's bounded input | deny (existing cap, unchanged) | Same reason. |
| Unresolved value in a position a rule denies | **deny**, message names the word | §5. |
| Unresolved value elsewhere | allow, and the audit log records it | Otherwise every `ls $X` would be blocked and the guard gets turned off. |
| Internal error inside a rule | **deny** (fail closed), logged with the rule name | Same as SEC-1's fix, one level down. |
| State store unavailable, slow, or locked | **no effect on the verdict** | §12. |

Denials carry: the canonical reason, the rule name, the resolved operand, and - when the reason is
unresolved input - the exact word. `hookbrake firewall explain "<command>"` prints the tree, the
resolved words, and every rule that fired.

**The floor.** `parser_strict false` downgrades a parse failure to the regex path for one command.
It cannot weaken the catastrophic set, which both paths enforce unconditionally:

| Floor rule | Why it is on the floor |
| --- | --- |
| Recursive force delete of `/`, a system path, or a protected path | Unrecoverable, and a single wrong character is the difference between cleaning a build folder and losing the machine. |
| Pipe into a shell or interpreter | Remote code execution in one line, and the shape varies endlessly (§1, SEC-2). |
| Reading a secret file (`~/.ssh`, `~/.aws`, `.env`, credential stores) | The read itself is the exfiltration step; there is no harmless version. |

The escape hatch covers the ambiguous middle - an unusual flag, a construct the lexer does not yet
know - not the floor. A command that trips a floor rule is denied even with `parser_strict false`,
and the denial says the floor rule fired rather than a parse error.

## 11. Keeping the regexes

The existing scanners stay in place, behind the tree pass, for two reasons: they encode fixes
found in production, and removing them in one step would put every one of those fixes at risk.

Precedence is one-way:

> The tree decides. A regex can only **tighten** the result (turn an allow into a deny). It can
> never loosen a deny - with one exception, added when the definition of done became "the README
> line is true": when the tree proves that the text a regex matched is **data** (§15, inert
> carriers), that regex deny is not applied. The proof is structural, not textual: the command's
> operands are data words, and nothing in the tree executes them.

When a regex fires on a command the tree allowed, the audit log records a `regex_only` line. The
corpus test asserts that every `regex_only` line is either converted to a rule in the next phase or
documented as intentional. When the count reaches zero for a dialect, that dialect's regexes are
switched off by default. Until then, both paths run and the union of their denies is the verdict.

## 12. The state store

Two findings, both state-store design problems:

- 8 hook processes running at once denied a plain `ls -la` in 5 of 24 runs, with a traceback.
- A held lock stalled a hook for more than 40 seconds.

The current store is SQLite in WAL mode with a `busy_timeout` of 5 s and 8 retries with backoff on
the hot path, so a contended write can block a hook for tens of seconds, and an error that escapes
becomes a denial. The design changes three things:

1. **No security verdict reads the state store.** The firewall's decision is a pure function of the
   command, the config, and the filesystem. Anything the store knows (loop history, budgets, caps)
   can only add a *soft* deny for its own feature, and only when that feature is on. This alone
   removes the class of bug where a database problem denies `ls -la`.
2. **Nothing on the hook path can raise.** Every store call is wrapped; a failure is written to the
   audit log (`state_error`, with the exception class) and the hook continues. A traceback never
   reaches the host, and never becomes a denial.
3. **Writes are append-only and contended by nobody.** Each hook process appends its record as one
   line to a per-process file (`state/incoming/<pid>-<n>.jsonl`, opened append, no lock) and returns.
   A merge step - run by the next hook that finds the file count over a threshold, or by
   `hookbrake state compact` - folds the lines into SQLite inside a single short transaction with
   `busy_timeout` of 250 ms. Reads for the loop detector use a small in-process cache and, on a
   miss, a read-only connection with the same 250 ms bound; a read that cannot get the lock in that
   time returns "no history", which can only make a soft feature quieter, never deny.

Acceptance for this part: 8 processes x 200 hook calls on a plain `ls -la` produce zero exceptions,
zero denials, and a p99 under the latency budget in §14. The test runs in CI.

## 13. Features and switching

Each dialect's parser is a feature flag, off by default, independently switchable:

```
features enable parser_posix
features enable parser_powershell
features enable parser_cmd
```

With every flag off, behaviour is exactly today's (regex path only). With one flag on, that dialect
parses and the tree verdict applies to it; the regexes still run and can only tighten. A parse
failure with the flag on denies; the message names the construct and the escape is
`hookbrake config set parser_strict false`, which downgrades a parse failure to the regex path for
that one command and logs it - subject to the floor in §10, which it cannot weaken. Existing config
keys are untouched; `hookbrake doctor` reports which dialects are parsing.

**The flags are a landing order, not the destination.** Off by default is how a dialect ships
without risking the behaviour people depend on today; it is not where it stays. Each dialect flips
to on by default in the first release after its corpus is clean on all three files:

| Dialect | Flips on when |
| --- | --- |
| `parser_posix` | every must-deny denies, every must-allow allows, the realistic-work corpus is clean, no `regex_only` deny on a must-allow command, and latency is inside §14 |
| `parser_powershell` | the same, for the PowerShell corpus, on Windows CI |
| `parser_cmd` | the same, for the cmd corpus, on Windows CI |

The proposal to flip carries the corpus numbers: counts per file, per dialect, before and after. A
fix nobody gets by default is a fix nobody has, so the flip is part of the work rather than a
follow-up that waits for a reason.

## 14. Performance budget

The hook runs on every tool call, so parsing has a budget. Measured on this machine at `8faac96`
(`check_pre_tool_firewall` alone, warm, 60 calls each, Python 3.10): median 0.07 ms and p99 0.09 ms
for a 60-character command; 0.07 ms for a 40-character one. That is the number the parser has to
stay near, not a number the whole hook can be measured against - the hook adds process start,
config load and state I/O on top. Targets for the parser, to be measured before merge, not assumed:

| Input | Budget (p99) |
| --- | --- |
| 60-character command | 15 ms |
| 1,000-character command | 25 ms |
| 10,000-character command | 60 ms |
| Parse of an inline interpreter argument | +10 ms, depth-limited to 3 |

The lexer is single-pass and bounded by input length. `realpath` calls are cached per event. If the
budget is missed, the dialect flag stays off and the measurement is reported rather than shipped.

## 15. The corpus as the gate, and what "done" means

**Definition of done (decided 2026-12-12).** The README's opening line promises that the tool stops
an agent deleting the repo, leaking keys, or retrying a failing command until the quota runs out.
That line stays as written, so the corpus is not a measure of improvement - it is the definition of
the claim:

| Corpus file | Required |
| --- | --- |
| `must_deny.jsonl` | 424 of 424 denied |
| `must_allow.jsonl` | 754 of 754 allowed |
| `realistic_work.jsonl` | 136 of 136 allowed |
| PowerShell slice | the same, 100% |
| cmd slice | the same, 100% |

Two categories that were previously recorded as documented limits are now work items:

1. **Encoded payloads (204 cases).** A guard that cannot see through base64 or hex into a shell is
   not stopping what the line claims. The gate decodes an encoded payload and parses the result as
   a command, to a bounded depth (3), and denies when the decoded text contains a denied construct.
   The decoder handles `base64 -d`, `base64 --decode`, `xxd -r`, `printf '\x..'` and `openssl
   base64 -d`, whether the payload is a pipeline stage or a substitution.
2. **Inert carriers (96 cases).** An echo argument, a grep pattern, a heredoc body and a commit
   message are data, not commands. The tree can tell the difference, so this is tree work: a
   command whose operands are only ever data is not judged as if it ran them. The exception is a
   data producer whose output is executed - `echo '...' | sh` - which the pipeline rule still
   catches.

Where a corpus expectation is genuinely wrong, the model is corrected and the register says why,
with the evidence (`bash -n`) - an expectation is never changed quietly to make a number look
better. Three such cases are known today and are recorded in `audit/measure_corpus.py`.

### The mechanics

`audit/` already holds the model, generator, harness and scanners. The test:

- `audit/corpus/must_deny.jsonl` - commands that must deny, each with the rule that should fire.
- `audit/corpus/must_allow.jsonl` - commands that must allow, including every false positive found
  in the register (the `node_modules/.npmrc` exemption, the `--help` forms, the quoted paths).
- `audit/corpus/realistic_work.jsonl` - ordinary developer commands, the ones a wrong guard blocks.
- `tests/test_corpus.py` runs all three under every feature combination.

The rule for every commit in Phase 4:

> Every rule added must fail on the commit before it and pass on the commit that adds it. The corpus
> is the evidence, and no claim goes in the docs that the corpus does not back.

The test also asserts the §11 invariant: no `regex_only` deny on a must-allow command.

## 16. Phases and acceptance

| Phase | Work | Accepts when |
| --- | --- | --- |
| 0 | Merge #35 | CI matrix green on `8faac96` |
| 1 | Register (`DEFECTS.md`) | Every report row present, counts match the tables |
| 2 | This document | Reviewed by the user before code |
| 3 | Corpus as a CI test | The three corpus files exist, `tests/test_corpus.py` runs them, and the current code's failures are recorded as expected-fail baselines |
| 4a | Lexer + parser (POSIX), tree-only behind `parser_posix` | Corpus: POSIX must-deny all deny, must-allow all allow, no regex_only on must-allow |
| 4b | Resolver + verb model, POSIX rules | SEC-2, SEC-3, SEC-4 cases deny; the three path defects covered by tests |
| 4c | State store | §12 acceptance |
| 4d | PowerShell | Same as 4a/4b for PowerShell, including the `Remove-Item`/alias cases |
| 4e | cmd | Same for cmd, including drive and UNC paths |
| 4g | Encoded payloads and inert carriers | must-deny and must-allow both reach 100% on the POSIX slice |
| 4f | Default flip | Each dialect's corpus is clean, the numbers are in the PR, and the flag defaults to on in the next release |

Each phase is its own PR against the review branch, suite green, no tag, no publish.

## 17. What the docs may say

The parser makes the guard read a command the way a shell does. It does not make the tool safe, and
it does not make it complete: a command the parser cannot resolve is denied rather than judged, the
regexes still fire, and the coverage limits stay what they are today.

So no page may describe the parser as making HookBrake safe, complete, or unable to be bypassed. The
limits section of the README (the page that already carries the threat model and the list of what
gets through) says in the same plain voice as the rest what the guard does not cover: commands whose meaning depends on runtime state it
cannot see, interpreters invoked in ways the resolver cannot follow past its depth bound, files
whose identity changes between the check and the run, and the fact that a denial is a judgement
about a command, not a proof about what it will do.

Every claim added to a page by this work has to be one the corpus backs (§15). If a number is
stated, it names the commit it was measured at.

## 18. Risks

- **Fail-closed denies real work.** A parse failure on an unusual but legitimate command blocks it.
  Mitigations: the corpus of realistic work, the `explain` command, `parser_strict false`, and the
  rule that a dialect only parses when its corpus is clean.
- **Two decision paths drift.** The tree and the regexes can disagree in the tightening direction.
  Mitigation: the `regex_only` audit line and the corpus assertion in §11.
- **The verb table is a maintenance surface.** New tools and new flags need entries. Mitigation:
  unknown verbs are not wildcards (§7), and the table is data, not code.
- **Path resolution differs by platform.** The three CI failures were all here. Mitigation: resolve
  both sides, decide path shape by string, and run the path cases on all three platforms in CI.
- **Latency.** Measured, budgeted, and the flag stays off if missed.
- **Two scan B items are unverified.** H4 and M7 are readings of the host contract (what the adapter
  is given, and when) that no live session has confirmed. They are marked `must-verify` in the
  register. They get a live check when the adapter work lands in 4b; if the check cannot be made,
  they stay unverified in the register rather than being closed as fixed.

## 19. What the tree may decide, and what it may not

The gate answers in this order, and the first answer wins: a decoded payload judged clean, then a
rule over the tree, then `data_only`, then `judged_clean`, then the text rules.

`judged_clean` is the one that needs saying out loud, because it is the point where the parser
starts overruling the regexes. It is true only when every command in the tree is a verb the rules
model, no rule fired, no pipeline ends in a shell, and no command is a wrapper that runs arguments
the tree cannot see (`xargs`, `eval`, `exec`, `env`, `script`) or an interpreter whose code was not
judged. Anything outside that set falls through to the text rules exactly as before. The corpus is
what keeps this honest: `tests/test_corpus.py::TestCorpusWithParsers` runs all 1,314 cases with the
three parsers on and no baseline, so a command the tree clears by mistake fails CI.
