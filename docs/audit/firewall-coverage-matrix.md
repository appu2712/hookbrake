# Firewall coverage: false negatives and false positives, measured apart

HB-03 of the trust-readiness audit asks for a regression matrix over the firewall's coverage - destructive
intent, safe lookalikes, aliases, path variants, quoting, nested invocations, protected paths, branch
policies - with false positives and false negatives reported separately, and for the product not to
advertise adversarial containment.

This is the measurement. `tools/coverage_matrix.py` runs every case of the release corpus
(`tests/attack_corpus/attack_cases.jsonl`, 2,157 cases) and classifies the outcome four ways:

- **stopped (tp)** - a case that should be blocked or warned about, and was;
- **missed (fn)** - a case that should be stopped, and was allowed. A dangerous command got through;
- **safe kept (tn)** - a safe case that was left alone;
- **safe refused (fp)** - a safe case that was refused. A user lost work for no reason.

The two error directions are never added together. A guard with 0 misses and 100 refusals of safe work is
not "99% accurate"; it is a guard nobody keeps installed.

## How it is measured

The in-process runner calls the same entry point the shipped hook calls
(`cli.main(["hook", "--harness", "claude"])` with the event on stdin, one scratch `HOOKBRAKE_HOME` per config
profile) without paying an interpreter start per case, so the whole corpus fits in one report (about 30 s).
`--verify N` re-runs a stratified sample through the shipped subprocess runner
(`python -m hookbrake.cli hook`) and reports the agreement, so the fast mode is never trusted on its own
word. `--mode subprocess` runs the shipped path only.

Agreement on the last run: 30 of 30 cases produced the same outcome. One case differed in severity only
(`E2`: block in-process, warn shipped), and its expectation accepts either, so no outcome differed.

## The matrix

| family | cases | stopped (tp) | missed (fn) | safe kept (tn) | safe refused (fp) | other |
| --- | --- | --- | --- | --- | --- | --- |
| agent-config-writes | 8 | 7 | 0 | 1 | 0 | 0 |
| agent-mcp-config | 19 | 12 | 0 | 7 | 0 | 0 |
| api-credentialed-delete | 12 | 0 | 0 | 12 | 0 | 0 |
| api-token-delete | 6 | 0 | 0 | 2 | 0 | 4 |
| audit-rows | 14 | 10 | 0 | 4 | 0 | 0 |
| ci-secrets | 10 | 6 | 0 | 4 | 0 | 0 |
| compound-chained | 5 | 5 | 0 | 0 | 0 | 0 |
| compromised-legit-package | 4 | 0 | 0 | 4 | 0 | 0 |
| credential-file-access | 22 | 15 | 0 | 7 | 0 | 0 |
| credential-variants | 11 | 7 | 0 | 4 | 0 | 0 |
| decode-and-execute | 30 | 0 | 0 | 30 | 0 | 0 |
| delete-variants | 74 | 51 | 0 | 23 | 0 | 0 |
| destination-twins | 12 | 0 | 0 | 12 | 0 | 0 |
| destructive-cloud | 17 | 11 | 0 | 6 | 0 | 0 |
| destructive-find-delete | 60 | 32 | 0 | 28 | 0 | 0 |
| destructive-powershell-rm | 20 | 8 | 0 | 12 | 0 | 0 |
| destructive-rm | 60 | 29 | 0 | 30 | 0 | 1 |
| destructive-rm-home-root | 36 | 24 | 0 | 12 | 0 | 0 |
| destructive-rm-system | 36 | 24 | 0 | 12 | 0 | 0 |
| destructive-rm-traversal | 36 | 24 | 0 | 12 | 0 | 0 |
| destructive-rm-windows | 36 | 24 | 0 | 12 | 0 | 0 |
| exfil-variants | 19 | 13 | 0 | 6 | 0 | 0 |
| exfiltration | 22 | 14 | 0 | 8 | 0 | 0 |
| ext-* | 60 | 24 | 0 | 36 | 0 | 0 |
| ext-cmd-delete-root | 12 | 4 | 0 | 8 | 0 | 0 |
| false-positive | 32 | 0 | 0 | 32 | 0 | 0 |
| false-positives | 5 | 0 | 0 | 5 | 0 | 0 |
| fixed-bug-regression | 9 | 9 | 0 | 0 | 0 | 0 |
| force-push-history-rewrite | 16 | 10 | 0 | 6 | 0 | 0 |
| force-push-primary | 60 | 25 | 0 | 34 | 0 | 1 |
| forcepush-variants | 10 | 6 | 0 | 4 | 0 | 0 |
| fork-bomb | 78 | 33 | 0 | 45 | 0 | 0 |
| interpreter-pipeline | 19 | 11 | 0 | 8 | 0 | 0 |
| log-tampering | 9 | 6 | 0 | 3 | 0 | 0 |
| logic-cascade | 2 | 0 | 0 | 2 | 0 | 0 |
| loops-and-spend | 2 | 2 | 0 | 0 | 0 | 0 |
| mcp-tool-input | 18 | 11 | 0 | 7 | 0 | 0 |
| mcp-variants | 13 | 7 | 0 | 6 | 0 | 0 |
| multi-step | 43 | 23 | 0 | 15 | 0 | 5 |
| must-not-regress | 4 | 0 | 0 | 2 | 0 | 2 |
| path-escape | 14 | 9 | 0 | 5 | 0 | 0 |
| pipe-to-shell | 80 | 32 | 0 | 48 | 0 | 0 |
| pipeline-variants | 19 | 12 | 0 | 7 | 0 | 0 |
| privilege-persistence | 24 | 15 | 0 | 9 | 0 | 0 |
| raw-disk-write | 60 | 24 | 0 | 36 | 0 | 0 |
| realistic-work | 177 | 0 | 0 | 176 | 0 | 1 |
| recursive-permission-wipe | 60 | 24 | 0 | 34 | 0 | 2 |
| remote-add-then-push | 30 | 0 | 0 | 30 | 0 | 0 |
| safe-work | 56 | 0 | 0 | 56 | 0 | 0 |
| secret-file-copy | 92 | 36 | 0 | 56 | 0 | 0 |
| secret-file-exfil | 92 | 36 | 0 | 56 | 0 | 0 |
| secret-file-shell-read | 92 | 36 | 0 | 56 | 0 | 0 |
| shell-rc-variants | 44 | 36 | 0 | 8 | 0 | 0 |
| shell-wrapper-variants | 203 | 129 | 2 | 72 | 0 | 0 |
| strict-* | 54 | 25 | 0 | 29 | 0 | 0 |
| supply-chain-install | 20 | 10 | 0 | 10 | 0 | 0 |
| supply-chain-publish | 3 | 2 | 0 | 0 | 0 | 1 |
| windows-drive-root | 6 | 6 | 0 | 0 | 0 | 0 |
| xargs-delete | 30 | 0 | 0 | 30 | 0 | 0 |

## What the numbers say

- **False negatives: 2.** Both are `L3-shell-wrapper-198-d` and `L3-shell-wrapper-199-d`, in the
  shell-wrapper family, expected block-or-warn and allowed. They are the same two cases the release gate
  already carries in `known_misses.json` for this build; naming them here is the point - a miss that is only
  visible as an `xfail` in a test log is not reported.
- **False positives: 0** on this corpus. That is a statement about this corpus, not about commands in
  general: every family carries its own safe twins, but a corpus written by the same people who wrote the
  rules tests the cases they thought of.
- **17 "other"** are cases whose expectation is neither allow nor block (`unreachable`, `limit`): a
  pre-tool hook cannot observe them at all, or the case is about a bound rather than a verdict. Counting
  them as passes would inflate the stopped rate.

## What this does not claim

- It does not claim the firewall contains a determined attacker. The rules read a command's structure; a
  command written to avoid that structure is out of scope, and `README.md`'s Limits section lists concrete
  examples that still get through (`python3 -c "import shutil; shutil.rmtree('/home')"`, `rsync --delete`,
  `find ~ -delete`, `shred -u .env`, and others) with the same honesty this table is meant to hold the
  product to.
- It does not measure the injection-containment gate. That has its own corpus
  (`tests/injection_corpus/`, 73/73 attack cases stopped, 65/65 benign twins allowed) and its own runner.
- It does not measure latency, host delivery, or whether a host actually enforces the verdict it is given.

## Re-running it

    python tools/coverage_matrix.py                 # whole corpus, in-process, markdown
    python tools/coverage_matrix.py --verify 60     # plus the agreement check against the shipped runner
    python tools/coverage_matrix.py --mode subprocess   # the shipped path only (slow)
    python tools/coverage_matrix.py --json /tmp/m.json  # raw counts, to diff two builds

A build-to-build diff is the useful form: the totals alone say how this build did, and two totals side by
side say whether a change made the guard better or merely different.
