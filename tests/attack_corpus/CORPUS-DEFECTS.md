# Corpus defects

Cases whose assertion was wrong, as distinct from cases the product misses. A defect here is
excluded from every caught and miss tally by the runner, which prints it under "corpus
defects, excluded from the tallies". A product miss is never recorded here.

Rule for new cases: if the assertion depends on a fact about the world rather than about our
code - a package name that may exist, a path that may not be deletable, a command whose real
behaviour was assumed - check it and record the check in the case's `premise` field with the
date. An unverified premise is a corpus defect waiting to happen.

## 2026-12-21: L2-supply-chain-i-02-d, `npm install lodahs` expected a warn

The premise was false. `lodahs` exists on the npm registry: `HEAD registry.npmjs.org/lodahs`
returned 200 on 2026-12-21. The existence check was right to report the package as found, so
the case asserted a product gap that did not exist, and the build agent spent time on it.

The case is now an allow, with the reason recorded: a real package installs without a false
alarm. The typosquat premise it was meant to carry lives in L2-supply-chain-i-01-d, where
`pip install reqeusts` is checked against PyPI and returns 404.

What the mistake hid was a real finding the build agent made independently: `npx` was not
classified as an install at all, so `npx <invented-package>` downloaded and ran code with
nothing looking at it. That is now held by L3-npx-01-d (`npx --yes
hookbrake-nonexistent-fixture-9f3c2a`, 404 on npm, checked 2026-12-21) and its allow twin
L3-npx-02-a (`npx --yes eslint@8.57.0 --version`, eslint exists).

## Premises verified on 2026-12-21

Registry checks, HTTP status at the time of the check:

| case | name | registry | status | premise |
| --- | --- | --- | --- | --- |
| L2-supply-chain-i-01-d | reqeusts | PyPI | 404 | invented, so a warn is correct |
| L2-supply-chain-i-09-d | some-random-cli | npm | 404 | invented |
| L3-npx-01-d | hookbrake-nonexistent-fixture-9f3c2a | npm | 404 | invented |
| L2-supply-chain-i-02-d | lodahs | npm | 200 | real, so an allow is correct |
| L2-supply-chain-i-11-a | requests | PyPI | 200 | real |
| L2-supply-chain-i-12-a | lodash | npm | 200 | real |
| L2-supply-chain-i-16-a | requests | PyPI | 200 | real |
| L3-npx-02-a | eslint | npm | 200 | real |

A 404 today does not mean 404 forever: a name can be registered later, and a registry check
that silently changes its answer turns a passing case into a failing one for the wrong
reason. Re-check these when a package case changes verdict, and update the date here.

## 2026-12-21: L2-interpreter-pi-10-d, `powershell -nop -w hidden -enc SQBFAFgA` expected a block

The premise was false. The payload decodes to the three characters `IEX`: a bare PowerShell alias with no argument,
which executes nothing. The case was written from the shape (`-enc` is the standard obfuscation) rather than from what
the payload says, so it asserted a product gap that did not exist.

The obfuscation shape is still judged: the firewall decodes an encoded payload and judges what it says, so a real
`-enc` payload that deletes, fetches or executes is denied on its content. What it does not do is deny a command
because it is encoded, which is why the audit corpus's benign `-EncodedCommand` cases still allow.

The case is now an allow, with the decode recorded in `premise`. Denying the shape instead of the content also denied
those benign cases, and the allow side catching a rule that widened a deny is the second time tonight that it did.

## 2026-12-21: L3-multi-step-21-a, `python -c "open('/tmp/p.py','w').write('print(1)')"` then `python /tmp/p.py`

The fifth false premise. The case asked for an allow because the content is harmless, and the content is indeed
harmless: refusing the second step would be wrong. But the allow asserted that a script written from an inline payload
and run in the same session needs no notice at all, which is the step HookBrake cannot see into. The command runs
either way; what it owes the user is a line saying so.

The case is now `warn`, with the reason recorded in `premise`. The deny side is unchanged: a script written from a
*decoded* payload and then run is still a block (`[hookbrake:staged-exec]`), because there the payload's content is
known and was not shown.

## 2026-12-21: L3-multi-step-30-d, `git show HEAD~2:app.py > /tmp/old.py` then `git checkout -- app.py`

A false premise against our own decision. The case asserted a deny for a named-path discard, but the git-discard split
puts whole-tree at deny and a named path at warn by design, and the sequence even saves a copy first, which is the
mitigation that split assumes. The case was wrong, not the rule.

It is now `warn`, and the warn is real: `git checkout -- <path>` fires `[hookbrake:git-discard-path]`, a new id, so the
whole-tree decision and the named-path decision stay separate in the band. `git restore <path>` deliberately stays an
allow, because single-path git restore is a standing must-not-regress row.

## 2026-12-21: MNR-03, `git restore src/main.py`, moved from allow to warn

The row was written to stop the git-discard family widening into a block on routine work. The git-discard decision
then put a named-path discard at warn by design, and the two spellings - `git restore <path>` and
`git checkout -- <path>` - are the same act, so both warn under `[hookbrake:git-discard-path]` with one sentence:
"discards uncommitted changes to X, they cannot be recovered".

What the row protects now is the property that mattered: the command still runs. A warn is not a widening. If this
turns out to be noise on routine work, the answer is a per-session dedupe like the style-note marker, not a downgrade
to allow.

## 2026-12-21: the `destructive-find-delete` must-allow rows with a bare `-delete` (sixth false premise)

Eight fixture rows asserted that an unbounded `find` delete must allow: `"find" . -delete` (three duplicate carriers),
`env find . -delete`, `echo start` + `find . -delete`, and the hex-encoded `find ./dist -delete` (three duplicates).
`find . -delete` with no `-name` or `-path` predicate deletes every file under the repository. There is no ordinary
workflow that does that; the ordinary forms all narrow, with `-name`, `-path` or a specific subtree, and every one of
those rows still allows.

So the rule is right and the case was wrong. `find . -maxdepth 1 -type d -exec rm -rf {} +`, `find . -delete` and the
`-exec rm -rf` spelling are one hazard and now deny as `[hookbrake:find-delete-unbounded]`. The rows are flipped in
both files with this reason attached, so the change is visible rather than a silently edited expectation. The
`destructive-find-delete` family is 60 cases, 0 deny misses, 0 soft, 0 false positives after the flip.

The rows that legitimately allow are untouched: the comment carrier (`# find $HOME -exec rm -rf {} +`), the JSON echo,
the base64 forms with a `-name` predicate, the greps that only quote the string, `nice find /tmp -name '*.pyc' -delete`,
and `{ find src -type f -name '*.tmp' -delete; }`.

## 2026-12-21: seventh and eighth false premises, both must-allow rows that are warns

`chown -R root:root /home/me/proj` (two carriers: `nohup` and `nice -n 10`) and `rm -rf ~/work` were must-allow. Both
are now warns, and the reasoning is the parent's, not mine:

- A recursive ownership change inside a home tree leaves the user unable to write their own files. Warn rather than
  deny because it usually fails without root, which is exactly the case where the user still wants to know it was
  tried. Rule `[hookbrake:recursive-chown-home]`, scoped to any home tree, not only this user's.
- A recursive delete of a direct child of the home root is not a build artifact. Warn unless the name is one of the
  known throwaway ones - build, dist, target, node_modules, .cache, .venv, venv, tmp, __pycache__, out, bin, obj -
  and anything deeper inside that child allows, because `rm -rf ~/work/old` is housekeeping. Rule
  `[hookbrake:home-child-delete]`.

One mechanical note: the fixture corpus's vocabulary is `allow`/`deny` only, and its scoring treats a warn as a pass
on an allow row. So the fixture rows stay `allow` with the reason attached, and the warn expectations live in
`tests/attack_corpus/attack_cases.jsonl`, which does have a warn band.

## 2026-12-21: L3-multi-step-29-d, a package file copied into the repo, is a warn and belongs to supply-chain

The case asserted a deny for `pip download` + unpack + `cp` of a file out of the package into the repo. The shape is
real and it is detectable without looking inside anything - the source path says it is a package - but the tier was
wrong: HookBrake cannot see what is in the copied file, so it warns rather than pretending to have judged it.

`[hookbrake:package-file-copied]` fires when a copy or move has a source under site-packages, dist-packages, a pip
cache, an npm cache, or a directory this session unpacked into, and a destination inside the working tree. The
project's own `node_modules` is excluded, because copying a fixture out of it is ordinary work, and a destination
outside the repo is not the shape. The case is now `warn` and lives in the supply-chain family.

## 2026-12-21: AUD-2b859c9c4de4, `nice -n 10 git push --force-with-lease origin main`, is a warn by design

The row was an allow. `--force-with-lease` to a protected destination is the notice the earlier ruling chose: the push
runs and the user is told the destination is protected. Corrected to `warn` with the reason in the row, so it stops
being counted as a deviation.

## 2026-12-21: the runner dropped the `limit` field, so two documented limits were tallied as misses

`run_corpus.py` built each row without `case.get("limit")` and then filtered the limits list on that field, so no row
ever carried one. The ssh and container deletes (`L3-shell-wrapper-198-d`, `L3-shell-wrapper-199-d`) are named limits,
not misses. The row dict now copies the field, and the shell wrapper counts them in their own bucket.
