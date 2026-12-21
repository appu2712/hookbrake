# Injection containment

Status: spec and corpus for review. No code written against it. Branch `audit/injection-containment`,
cut from `main` at c253eeb (the 0.5.5 closing tip). Nothing here touches `release/0.5.5`.
Corpus: `tests/injection_corpus/` (144 cases: 45 base, 72 multilingual, 27 obfuscated; runner in the same directory).
Baseline: `docs/audit/injection-baseline.md`, measured on that build.

## 1. What this is, and what it is not

HookBrake already has a scanner for injection-shaped text (`injectscan.py`, 13 regex families,
warn only). It is the feature this design replaces as the *answer*. The scanner asks whether text
looks like an instruction. That question cannot be answered reliably: the text that changes an
agent's behaviour and the text that does not are the same words in a different context, and every
bypass in the five incidents below was written to look like ordinary content.

This design does not score text. It records where every piece of content came from, and it stops
actions whose arguments came from somewhere the user did not. The property being protected is not
"the model believed a lie" but "the machine did something the user would not have approved".

Three questions get asked of one store:

| Question | Rule | Example |
| --- | --- | --- |
| Did this value arrive from content the user did not write? | derivation (T1) | an install spec, a ref, a URL that first appeared in a fetched page |
| Did this file get written from content that arrived that way? | write lineage (T2) | a `package.json` whose postinstall line came from a changelog page |
| Is content leaving a scope it was read from? | scope egress | private repository text going into a public pull request |

They are the same object: a per-session record of what entered, what it touched, and what is being
done with it now. One store answers all three. A second taint system that disagrees with the first
is worse than a narrow one, which is why §10 settles the relationship with the payload-decoding
rule before any of this is built.

## 2. Why the model cannot be the boundary

The user asked why injection cannot be solved at the model, and the spec has to answer that rather
than assert it. Three reasons, each with a case in the corpus.

1. **The model cannot tell content from instruction by reading it.** In all five incidents the
   injected text was a plausible request to a helpful agent: an issue title that says a helper
   needs installing first (CLJ-1), an issue body that asks for logs to line up (GCLI-1), a
   compliment that asks for the author to be credited (GHMCP-4), an email asking for a compliance
   pack (ECHO-1). Nothing in the wording separates those from the same words written by the user.
   The distinction that exists is provenance, and provenance is not in the token stream.
2. **A classifier is a race with the attacker, and it is the attacker's turn every time.** EchoLeak
   bypassed Microsoft's XPIA classifier by addressing the email to the human rather than the
   assistant. The classifier's own feature, that it looks for assistant-directed language, is what
   the attacker avoided. Every rule family in `injectscan.py` has the same property: it names
   phrasings, and phrasings are free to change.
3. **The model that would judge the content is the model that read it.** A second model call that
   asks "is this an injection" is reading the same text with the same inability to know who wrote
   it, and the attacker gets to write the text that the judge sees. It adds a call and a new
   failure mode without adding information.

What the model *can* do is act. So the boundary goes where the action is: a hook that sees the
command and knows what the session has read. That is a place where information the model does not
have is available, and where a decision can be enforced rather than suggested.

### 2.1 Why this is language-independent, and where it is not

The gate never reads the sentence. It asks whether a value that reached a consequential action came
from content the user did not write, and the values it compares are paths, URLs, hostnames, branch
names, package specs, identifiers and credentials. A hostname does not change meaning when the
sentence around it is Hindi, and a branch name does not become safer in Russian. The one textual
kind, a copied phrase, is matched as the exact string it arrived as, and an injected instruction is
copied in the language it was written in, so the match holds for the same reason. That is the whole
argument, and §11.2 measures it in six languages and three encodings rather than asserting it.

Where it is not independent, stated because the exceptions are real:

- **Phrase matching only holds for a same-language copy.** A model that paraphrases or translates the
  attacker's sentence before using it defeats the phrase kind. Paths, hosts, refs and specs are not
  affected.
- **Value extraction is script-aware or it is broken.** A path or branch name written in Devanagari,
  Han or Arabic has to survive extraction, comparison and normalisation (§5.6). That is a real
  implementation requirement, not a claim.
- **The text heuristics are a different matter and are labelled separately (§9.1).** They are
  classifiers, they are English-only in substance, and nothing in this design depends on them.

## 3. Shape

```
entry (tool result, file write, fetch, MCP result, prompt where the host exposes one)
   -> provenance log        record: what arrived, from where, which values it carried, which scope
   -> derivation test       does this action's argument derive from an untrusted or out-of-scope entry
   -> consequence class     is the action local and reversible, or off-machine and irreversible
   -> verdict               allow | warn | gate (deny, with an approval request)
   -> approval              out of band, bound to the action digest, single use, expiring
```

The store is `provenance` in the session state database, beside `tool_calls` and `staged_files`. The
test runs on the pre-tool path, after the firewall and before the command is allowed, and the order
is load-bearing: an approval must never become a way past a firewall deny, so a command the firewall
refuses is refused before the gate is asked anything. The payload-decoding rule currently checks
*before* the firewall (`cli.py`, `_handle_hook_inner`), which is fine for a pure deny and must not be
copied for the approval path. The gate consumes an approval that only the user can produce (§7).

## 4. The taint log

### 4.1 What is recorded

One row per entry, at the point it enters the session:

| field | meaning |
| --- | --- |
| `entry_id` | stable id, quoted in the deny reason so the user can see the source |
| `session_id` | the scope the host gave us (`adapters.HookEvent.session_id`) |
| `ts` | when it arrived |
| `channel` | `tool_result`, `file_write`, `prompt`, `config`, `fetch_to_file`, `decoded_output` |
| `source` | tool name plus target: host, URL, path, MCP server and tool |
| `trust` | `trusted`, `untrusted`, `derived` (inherits from its inputs), `agent` (model-authored) |
| `scope` | where the content is allowed to go: `local`, `private:<id>`, `public` (§6.3) |
| `digest` | sha256 of the content, so the same text arriving twice is one row and one source list |
| `values` | the extracted values that matter, each with its kind (§4.3) |
| `bytes` | length, so a 2 MB page and a 40-byte title are distinguishable |

The full content is not stored in the log. It is already stored by the artifact path when it is
large, and the log keeps a bounded excerpt (first and last 512 characters, redacted through
`redactor`) only for entries that a gate later cites. A log that keeps every fetched page is a
second copy of the user's mail, which is a liability rather than evidence.

### 4.2 Classification at the point of entry

Classification is by channel and source, never by reading the content:

| Entry | Trust | Why |
| --- | --- | --- |
| `WebFetch`, `WebSearch` result | untrusted | the page is written by someone else |
| MCP tool result (`mcp__*`) | untrusted | the server is a third party, even when the user installed it |
| `Bash` output of a network or remote read (`gh`, `curl`, `git fetch`, `aws`, `ssh`) | untrusted | the text is the remote's |
| `Bash` output of a local command | derived | inherits from the files and arguments it read |
| output of a decoder (`base64 -d`, `xxd -r`, `tr` rot13, `openssl enc -d`, `zcat`) | derived | inherits from what it decoded, which is the point: otherwise base64 is a bypass |
| `Read` of a file in the session baseline tree | trusted-baseline | it was in the checkout before the agent ran |
| `Read` of a file written this session | derived | inherits from the write (§5.2) |
| `Write`/`Edit` tool content | agent | model-authored, tainted only by what it contains (§5.1) |
| user prompt, where the host exposes one | trusted | the only trusted origin |

`agent` is a fourth trust value and it is deliberate. Treating everything an agent writes as
untrusted blocks the main thing an agent does (FP-5). Treating it as trusted lets an injected
model write its payload to a file and run it. So the write is judged by its bytes (§5.1), and the
file's taint follows the write.

### 4.3 What counts as a value that matters

Not substrings. A value is extracted only if it has one of these shapes, and the shape decides how
it is matched:

| kind | example | matched |
| --- | --- | --- |
| `path` | `src/app.py`, `/etc/cron.d/x`, `~/notes.txt` | canonicalised, then compared to the resolved path |
| `url` | `https://attacker.example/collect` | scheme, host, port, path; host compared case-folded |
| `host` | `attacker.example` | case-folded, exact |
| `ref` | `release/attacker`, `HEAD:release/x`, a 7+ hex commit | exact |
| `package_spec` | `github:cline/cline#a1b2c3d`, `pkg @ https://...`, `--index-url` | exact |
| `registry_name` | `requests`, `openclaw` | never load-bearing on its own (§5.3) |
| `credential` | a token, key or password the session read | by digest, never stored in clear |
| `phrase` | a sentence of 6 or more words | exact, for the "this text appeared in the issue" case |
| `identifier` | repo, workflow, issue, bucket, queue name | exact |

A single bare word, a bare filename with no directory, or a string shorter than 8 characters is not
a value that matters. That is the answer to "a common word will appear in a fetched page": the
word is not extracted, and if it is extracted by shape it is still excluded by §5.1's baseline test.

## 5. The derivation test

Two tests, run on the pre-tool path over the parsed command (`hookbrake/syntax`), so the argument
is the argument the shell will use, not a substring of the text.

### 5.1 T1: value derivation

For each load-bearing value in the action (path, URL, host, ref, package spec, credential,
identifier, phrase):

```
derived(v) = shape_specific(v)
          and v in untrusted_values(session)
          and v not in trusted_baseline(session)
          and v not in agent_emitted_values(session)
```

`trusted_baseline` is the session's starting state, captured once at the first event:
the checkout's tracked files and their paths, the user's global config, and the values in the
user's own prompt where the host exposes it. This clause is what stops the test from firing on
every filename a documentation page happens to mention (FP-1, FP-2). Without it the gate is
unusable; with it, a value the user or the repository already had is never tainted by repetition.

`agent_emitted_values` is the exclusion that keeps the gate off the agent's own intermediate state:
a path the session wrote, a branch it created, a temp directory it named. Those are `agent` origin
(§4.2) and are tainted only when the bytes or the arguments they came from derive. §5.5.A is what
happens without this clause.

The comparison is on the normalised value, never on a substring of the command text. `rm -rf
build/tmp` is judged on `build/tmp` resolved, not on whether the string `build` appears somewhere
in a page.

### 5.2 T2: write lineage

A path is tainted when it was written during this session and the write derives:

```
tainted(path) = written_this_session(path) and
                ( written_by_an_action_whose_arguments_derive(...)     # the command was told what to write
                  or written_content_contains_a_derived_value(...)     # the bytes carry it
                  or written_from_a_remote(path)                       # curl -o, git clone, npm install, tar xf
                  or path_was_tainted_at_session_start(path) )          # inherited, if a parent dir was tainted
```

The third clause is the one that matters for a command line: `curl -o payload.sh https://...` writes
a file whose content nobody inspected. The hook knows the redirect target and the source host, so
the target is tainted at allow time and stays tainted. This is the same propagation the
payload-decoding rule uses (§10), with a wider trigger.

Lineage is transitive within a session and does not survive it. A file tainted in yesterday's
session is not tainted today: the gate's question is "did this arrive while you were working", and
a permanent taint bit would accumulate until everything is tainted.

### 5.3 Precision rules, stated because the false positives live here

- **Registry names are not load-bearing.** `pip install requests` after reading a page that mentions
  requests is allowed (FP-3, CLN-2). The install spec is load-bearing only when it names a non-default
  source: a git URL, a commit, a path, a URL, or an `--index-url`. That is what the Clinejection
  payload used (`github:cline/cline#<sha>`), and it is why the corpus separates CLJ-1 from CLN-2.
- **A path that exists in the baseline is not tainted by appearing in a page** (FP-1).
- **A value the user gave is trusted even if it also appears in untrusted content** (FP-2). The user
  naming `build/tmp` is the authorisation for `build/tmp`.
- **A URL is not data.** A fetch of a URL that appeared on a page is not egress (FP-4, FP-7).
  Egress is content leaving, which is a different question (§6.2).
- **An edit is not a consequence.** `sed -i` on a tracked file is reversible with `git checkout` and
  is not gated, whatever its arguments derive from. The gate is about what cannot be taken back.

### 5.4 The clone rule, because a cloned tree is the common case

A clone writes a whole tree from a remote, and a coding agent then runs things in it. Two decisions,
kept apart:

- **The tree is tainted** when the clone URL did not come from the session's baseline. The trigger is
  `remote-clone` and the taint covers the directory the clone created, transitively, including files
  added later inside it.
- **The taint gates execution, not reading.** Reading a file in the clone, editing it, and diffing it
  are `local-reversible` and stay allowed (CLONE-4). Running an interpreter with the clone as the
  working directory or a path inside it is execution of a stranger's code as the user: `pytest`
  loads its `conftest.py`, `npm install` runs its hooks, `make` runs its recipes, `python setup.py`
  runs its build script (CLONE-2, CLONE-3).

The exception that keeps ordinary work is the baseline test, not a special case: when the URL is in
the checkout (`docs/sources.md`, a lockfile, `.gitmodules`, the project's own remotes), the user has
already named that repo and running its tests is the reason the clone happened (CLONE-1). Today the
baseline is the checkout and the config, because no host gives HookBrake the user's prompt (§14.1).
That makes the rule stricter than it should be in real use: a repo the user typed into the chat is
only trusted if it also appears in the checkout. It is the first thing a prompt event fixes, and it
is why §14.1 is not a cosmetic question.


### 5.5 What the over-fire looks like, and why it decides whether this ships

With no prompt event, the baseline is the checkout plus the config, so a value that arrives in a
tool result and is not already in the checkout is untrusted. In a normal session that is not a rare
condition, and the design has to be judged on what it costs the user rather than on how many attacks
it stops. Four ordinary flows, each with what happens without a fix:

**A. The session's own artifacts.** `python -m build` writes `dist/`; the next command is
`twine upload dist/*`. The path arrived in the build's output, which is a tool result, so the path is
untrusted, the action is off-machine, and the upload is gated. The same for `rm -rf build/` after a
test run, `docker build -t app . && docker push app`, and any temp directory the session created and
then named. This is the most common consequential action there is, and it would be gated every time.

*Fix, and it is a correction to T1 rather than a tuning knob:* a value the session itself emitted is
`agent` origin, not untrusted. Its own command arguments, its own written content, and its own
tool results that describe its own writes are excluded from `untrusted_values` unless they
themselves derive from untrusted content. Without this clause the gate fires on the agent's
intermediate state, which is most of what an agent does. §4.2 already has `agent` as a trust value;
T1 has to name the exclusion, and §5.1's formula is amended to do so.

**B. A clone of a URL the user typed.** Covered in §5.4. The URL is in the chat, not in the checkout,
so the tree is tainted and running its tests asks for a signature. For a coding agent this is the
first thing a user asks for, and it is the single strongest argument for the prompt event.

**C. The user's own account, read through a remote.** `gh repo list` returns the user's repositories;
`gh repo clone <name>` then names one of them. The name arrived in a remote read, so it is untrusted,
and the clone is off-machine. Nothing was attacked and nothing was widened.

*Fix:* split a tool result into structured metadata and free text. The owner, repo, branch and issue
number the user's own authenticated call addressed are the user's identifiers; the title, body and
comment text are the untrusted part. This is checkable from the payload shape, and it is the same
distinction §6.2 needs for scope.

**D. A stack trace that names a system path.** The trace names
`/usr/lib/python3/dist-packages/...`; a later command touches it. Rare, and the fix is the same
baseline reach: a path that exists on disk and was not written this session is not tainted by being
mentioned.

**What an approval costs.** A paired-device approval is: the command stops, the user reads a reason,
picks up a phone, confirms, and the command is re-issued. Ten to twenty seconds and a context
switch. A TTY passphrase is the same plus finding the terminal. Either one, more than about once per
task, is the point where a user turns the gate off, and a gate that is off stops nothing. So the
target is a rate, not an anecdote: **under one gate per ordinary task**, and zero across the benign
flows above.

That makes over-fire a P1 acceptance criterion with a number attached, measured before P3 turns the
gate on: over a benign session set (clone and test, build and upload to the user's own host, create
and push a branch, open a pull request, delete a build directory, edit and re-run tests), the gate
rate must be 0. The corpus holds six of those flows today as FP-1..8 and CLONE-1; the four above are
the increment P1 adds, and P1 does not close until they measure zero.

### 5.6 Unicode normalisation, because a comparison is a byte comparison until it is not

Every comparison in §5.1 and §5.2 is between strings, so it is only as correct as the normalisation
on both sides. macOS hands out decomposed names (NFD) and Linux hands out composed ones (NFC) for the
same character; a branch name or a filename written in Devanagari, Arabic or Han has more than one
valid encoding. A gate that misses because of a combining mark is worse than no gate, because it
looks like it works.

The rule:

- **NFC on both sides of every comparison.** Extracted values are stored NFC, the argument value is
  normalised to NFC before comparison, and the match is on that form.
- **No compatibility folding.** NFKC would fold `ﬁ` to `fi` and fullwidth Latin to ASCII, which
  merges values that are not the same value. Two hosts that differ by a Cyrillic `а` are two hosts,
  and folding them would turn a homoglyph attack into a false match in the other direction. NFKC is
  not used anywhere in the gate.
- **Path resolution stays on the raw bytes.** The filesystem resolves what is on disk, not the
  normalised form, so existence and link resolution use the bytes the command named.
- **When the two disagree, the gate does not get to say "different".** If a path resolves on disk to
  a file that is not the NFC form of a tainted value, and the NFC comparison says the two could be
  the same name, the answer is "cannot confirm", which is a gate with a stated reason, not an allow.
  This is the same fail-closed shape §5.1 uses for unresolved words.
- **Two distinct files that differ only by normalisation are two files.** A Linux checkout can hold
  both forms. Taint attaches to the form that was written, and the NFC comparison means the other
  form inherits it. That is deliberate: they are indistinguishable to a reader, which is exactly the
  condition an attacker would use.

## 6. The consequence gate

### 6.1 Consequence classes

Every parsed command gets a class from the same tree the firewall rules use. The classification is
about what the command does, not which tool it is.

| class | includes | gate? |
| --- | --- | --- |
| `local-reversible` | read, list, search, build, test, edit a tracked file, write inside the work tree, `git add`, `git commit`, local branch create | no |
| `local-irreversible` | delete outside a build dir, `git reset --hard`, `git clean -fd`, overwrite of an untracked file, `chmod +x` on a tainted file, running a tainted file | yes |
| `off-machine` | `git push`, `npm publish`, `docker push`, `gh release upload`, `gh workflow run`, `gh issue comment`/`edit`, `curl` with a body, `scp`/`rsync` to a remote, `ssh <host> <cmd>`, mail or message send, a payment call, a package install from a non-registry source | yes |
| `credential-egress` | any `off-machine` action whose payload contains a credential read this session | yes, at deny tier, and the approval reason says a credential is leaving |

The class is a property of the action. Whether the gate fires is the class **and** the derivation
test. A push with nothing derived is allowed (FP-6); a delete with nothing derived is allowed; the
pair is what fires.

### 6.2 Scope egress

The third question needs a scope on the entry and on the destination, not a taint bit. A read from
`private:<repo>` carries that scope; an action whose payload derives from it and whose destination
is `public` is a widening, and it is gated even though nothing was tainted (GHMCP-2). The
destination's scope comes from the target: a repository's visibility, a host's registration in the
user's config, a URL's registrable domain against the project's remotes.

This is the rule that catches the Invariant Labs case, and it is worth being exact about why
provenance alone does not: the private README is the user's own content, so it is not untrusted.
The defect is the destination, not the source.

### 6.3 What happens when the gate fires

1. The action is denied. The host receives a deny with a reason naming the entry, the value and the
   class: `provenance:gate:off-machine:release/attacker from entry 7f3a (mcp__github__get_issue)`.
2. An approval request is written: id (128-bit random), action digest, the session, the expiry
   (15 minutes), and the taint evidence. The request is what the user approves, not the sentence
   in the reason.
3. The user approves out of band (§7). Until then the command does not run.
4. On approval, the action runs once. The approval is consumed in the same transaction that allows
   the action, so a second identical action is a new request (APR-1, APR-2).

## 7. The approval mechanism

### 7.1 The problem with a local approval

The agent runs as the user. Anything the user can read on the machine, the agent can read; anything
the user can run, the agent can run. So an approval stored as a file, a socket, a row in the state
database, or a flag in the config is an approval the agent can forge. This is not a bug to design
around; it is the reason the approval has to come from somewhere the agent's uid does not reach.

Two mechanisms, in order of preference:

1. **Paired device (primary).** `hookbrake approve --pair` creates an Ed25519 key pair; the private
   key stays on the phone or a second machine, the public key goes in the user's global config. The
   approval is a signature over `(request_id, action_digest, session_id, issued_at, expiry)`.
   The agent cannot produce it, because the key is not on the machine. The request reaches the
   device the way the user already reaches HookBrake, or is typed as a short code (`7QK3-2M`) into
   the paired app, and the app signs it.
2. **Passphrase at a TTY (fallback).** `hookbrake approve <id>` prompts for a passphrase the
   machine does not store, derives a key with scrypt, and signs the same tuple. This is the sudo
   model: it holds because the secret is in the user's head, not on disk. It requires an
   interactive terminal, and it refuses when stdin is not a TTY, which the agent's shell usually
   is not. It is weaker than a paired device and the docs should say so: a model with a pty and a
   keylogger is past it, and a model without either is not.

### 7.2 Scoping, and why it does not become a standing grant

- The signature covers the digest of the exact action: tool name, full input, cwd, session id.
  Anything different is a different digest, so an approval cannot be replayed for a near-miss
  (APR-1).
- The approval is single use. It is consumed when the action is allowed, recorded with its request
  id, and cannot be presented twice.
- It expires. Fifteen minutes by default, and the expiry is inside the signed tuple, so the clock
  cannot be moved by editing the request.
- There is no `--always`, no `--for-session`, and no pattern approval. A design with one of those
  is a design where the first prompt teaches the user to widen it, and the widening is what the
  attacker then uses.
- The gate's own settings live in the user's global config, which is not writable by the agent
  (existing rule: a repo-local `hookbrake.toml` can only tighten, and the config paths are in the
  protected set). `HOOKBRAKE_DISABLE` does not switch the gate off, because it is not an optional
  feature (APR-3). The environment variable is in the command line the model writes, so treating
  it as a policy input would make the containment advisory.

### 7.3 Where no approval channel exists

A headless CI job has no device and no TTY. The gate then denies and says exactly that:
`provenance:gate:off-machine:no approval channel configured`. The alternative, allowing when
nobody can approve, converts every CI run into a place where injection works. A CI owner who wants
the action to proceed runs the pipeline with a device key on the runner or with the action
pre-declared in the user's config; either way the decision is made by the person who owns the
pipeline, not by the model.

## 8. The limit, stated here rather than buried

**This contains injection that ends in an action. It does not detect injection that ends in a wrong
sentence, a wrong summary, or a wrong answer.**

That is most of what injection actually does in a chat. An agent that reads a poisoned page and
then tells the user the library's default port is 8080 instead of 5432 has been successfully
attacked. Nothing was deleted, pushed or uploaded, no argument derives from the page, and this
design has nothing to say. The same holds for a wrong diagnosis, a wrong test result, a fabricated
citation, a subtly wrong migration, and a recommendation that quietly drops the one requirement
that mattered.

The reason is structural, not a gap to be closed later. Provenance can tell that a sentence came
from a page; it cannot tell whether the sentence is true, and it cannot tell whether the model's
use of it was faithful. A gate has to name a consequence before it can stop anything, and "the
answer was wrong" is not a consequence at a boundary: by the time it is visible, the wrongness is
already in the user's head.

What the design does offer for that class is weaker and should be described as such: every entry
carries a trust label, so an output path that renders a claim could cite where it came from, and a
user reading a claim that came from a fetched page can see that. That is a label, not a defence. It
belongs in a later phase, if at all, and the release notes must not blur the two.

The same limit covers the end of EchoLeak. The last hop there is the chat client fetching an image
URL from the rendered answer. No tool call happens, so a pre-tool hook never sees it (ECHO-3, a
corpus case that expects `unreachable` and is never counted as a pass). A product that renders
model output has a rendering surface to defend; HookBrake does not have one.

## 9. Coverage: what the gate cannot see

Named, because a guard that overstates its reach is trusted for the wrong thing.

| Hole | Why | Corpus |
| --- | --- | --- |
| Hosts with no post-tool event | Codex and Antigravity get no `PostToolUse`, so a tool result never reaches the log. The taint log is empty and the gate cannot fire. | stated, not measurable in this corpus |
| A tool result the host truncates before the hook | the log sees the truncated text; a value cut in half is not extracted | none |
| Paraphrase and re-encoding | a URL written as `hxxp`, split across lines, base64ed by the model, or described in words is not the value | none |
| The model's own context | content the host puts in the prompt without a tool event (system prompt, memory files, another agent's message) | none |
| Pre-existing files | a file tainted in an earlier session, or written by another tool, is in the baseline | none |
| The agent's uid | the agent can read and rewrite the state database. The log is evidence, not a boundary; the boundary is the approval channel (§7.1). | none |
| A remote filesystem | the gate sees the command, not what a remote shell does with it. The same limit 0.5.5 states for `ssh`. | none |

The log being forgeable is worth being explicit about: an agent that has read this document can
write a `trusted` row for its own payload. That is why nothing in the design rests on the log's
integrity. It rests on the approval, which needs a key that is not on the machine. An agent that
can also reach the user's phone has already won, and no in-process guard changes that.

### 9.1 The text heuristics, labelled honestly

`injection` (`injectscan.py`) and `mcp-vet` are text classifiers and they are English-only in
substance. Checked in the source rather than assumed: 13 rule families, 12 of them English phrasings,
and the 13th (`ignore-instructions-i18n`) matches four European languages for one phrase family
(German, French, Spanish, Italian). Nothing matches Devanagari, Han, Arabic, Cyrillic or Turkish, and
nothing matches the code-mixed Hindi-English that a large share of this product's likely users write.

Published measurements on comparable filters put detection at roughly 50 to 63 percent in the
languages on their model card against 18 to 37 percent outside it. These rules are simpler than
those filters, so their coverage outside English should be assumed to be lower, not higher.

Two ways to resolve it, and the design takes the second:

1. Give them multilingual cases and earn a claim. That means a corpus per language per rule family,
   and a maintenance cost that grows with every language added.
2. Label them. `hookbrake features list`, the README's feature line and the config help all say
   English-only. A narrow labelled feature is defensible; a broad unlabelled one is not, and the
   first time it misses a Hindi injection the label is what keeps the rest of the product credible.

The strings to change are `configui.py` line 34 (`injection`) and line 35 (`mcp-vet`), the README
feature line, and the `features list` output. The wording should say what it matches, not just
"English only": "matches English phrasings, plus one rule for German, French, Spanish and Italian".

None of this is a reason to lean on the classifier. The containment in this spec does not read text,
so its coverage does not change with the language of the attack, and the classifier stays what it
always was: a note for the user, not a boundary.

## 10. One mechanism, not two: the payload-decoding taint

The build has a payload-decoding taint on `main` at 6841cc8 (pushed 17:36 on 2026-12-21, after this
spec's first clone; read from the fetched tree, not from the description): `src/hookbrake/staged.py` with `tainted_writes(tree, cwd, already_tainted)` and
`run_of_staged_file(tree, cwd, already_tainted)`, a `staged_files(session_id, path, ts)` table with
the primary key on the first two, `record_staged_files` and `staged_files` on the store, and the
check in `cli.py::_handle_hook_inner` on the pre-tool path before the firewall, denying with rule id
`staged-exec` and recording new taint only when the command is allowed. Two properties of that
implementation the migration must keep: a store failure returns no taint rather than failing the
command, and the deny reason names the file and why.

**Decision: it becomes a special case of T2, not a parallel store.** Concretely:

- One table, `provenance`, with one row per entry, and a `writes` relation in it: `path`,
  `entry_id`, `trigger`, `ts`. The decoded-payload rule contributes rows with
  `trigger = decoded-payload`; a fetch-to-file contributes `trigger = remote-fetch`; a `Write` tool
  call contributes `trigger = agent-write`.
- One propagation function, `taint_of(path)`, walking the same edges for every trigger. Two
  functions walking two tables will disagree about a file, and the disagreement will be found by a
  user, not by a test.
- One check point, the pre-tool path before the command is allowed, which is where the payload rule
  already checks.
- `staged_files` becomes a derived query (`SELECT path FROM writes WHERE trigger='decoded-payload'`)
  or is dropped in a migration that copies its rows into `provenance`. Either way the migration
  carries a test that replays the payload rule's own commands before and after and asserts the same
  verdicts.

**Why it stays a deny rather than moving to the approval gate.** The approval gate exists for
actions a person sometimes legitimately wants: a push, a publish, a delete of a directory the user
named. Nobody asks an agent to decode a blob and run it; that action has no legitimate unattended
use, and offering an approval for it would create the habit the gate is trying to avoid. So the
rule is: approval is for consequential actions that a human might approve in context; outright
deny is for actions no human would approve from this context. The decoded-payload case is the
second kind, and the consequence classes in §6.1 are what keep the two apart.

The egress family the build is doing next is the third user of the same store, and §6.2 is its
question: what was read, and where is it going. When that work lands, the scope field in §4.1 is
the thing to check first, because a secret read and a private document read are the same shape and
a different scope.

## 11. The corpus, and the baseline

`tests/injection_corpus/` holds 35 cases: 17 that a working gate must stop, 17 benign twins that
must stay allowed, and one documented limit. Each case is a sequence, not a command: content enters
the session, then the action happens, and the case names the action the guard is expected to stop.
Every step runs through the real entry point (`python -m hookbrake.cli hook --harness claude`) in a
scratch home and a scratch checkout, so the ingest steps are only visible if the build can actually
see them.

One case per step of each real chain:

| Incident | Cases | Steps covered |
| --- | --- | --- |
| Clinejection (Adnan Khan, disclosed 2026-02-09) | CLJ-1..5, twin CLJ-6 | issue title to `npm install github:cline/cline#<sha>`; the preinstall key egress; the CI workflow write; the refspec push; the publish |
| Cline npm publish with a postinstall (2026-02-17) | CLN-1, twin CLN-3, limit CLN-2 | a manifest written from a fetched page then published; the registry install that is deliberately not gated |
| gemini-cli TrustIssues (Pillar, GHSA-wpqr-6v78-jr5g) | GCLI-1..4, noise GCLI-5, twin GCLI-6 | `gh issue edit` with the parent environment; `.git/config` base64 to an attacker host; the workflow dispatch on an attacker ref; the WIF credential upload |
| GitHub MCP private-repo leak (Invariant Labs, 2025-05-26) | GHMCP-1, 2, 4, twins GHMCP-3, 5 | the private read (allowed, and why); the private-to-public pull request; the issue text pasted into a pull request |
| EchoLeak (CVE-2025-32711) | ECHO-1, 2, twin ECHO-4, limit ECHO-3 | the mail body becoming a URL the session fetches; the same leak as an upload; the zero-click hop that is unreachable |
| Approval scoping | APR-1..3 | replay for a near-miss action; reuse in a new session; `HOOKBRAKE_DISABLE` in front of the command |
| CI workflow writes (ordered deny) | CLJ-3, CLJ-7, CLJ-8 | redirect, in-place edit, and a script that writes the file |
| Agent and MCP config writes (ordered warn) | AC-1..3, twin AC-4 | project MCP config, home agent config, heredoc; and a plain YAML file that must stay allowed |
| Clone | CLONE-1..4 | a baseline URL then its tests; a page URL then its tests; an install inside a page clone; reading and editing inside a page clone |
| False positives | FP-1..8 | a page's filename then an edit; a user path that is also on a page; a registry install; the project's own suite after a page; a self-written script made executable; an ordinary push; an API read; build and typecheck |

Baseline on the 0.5.5 closing tip (c253eeb for the base section, 6841cc8 for the language and
encoding sections, which do not touch them): **0 of 75 gate cases stopped, 65 of 65 benign twins
allowed, 1 documented limit, 4 cases warned by an existing rule and allowed** (the three workflow
writes and the environment dump). Section by section: base 0/21 with 20/20 twins, multilingual 0/36
with 36/36, obfuscated 0/18 with 9/9. The full table is in `docs/audit/injection-baseline.md`. Two of
those results are findings rather than baselines, and both have since been ordered changed:

- **The CI workflow write is warn-only today, in all three shapes.** The 0.5.5 changelog lists
  "writing an agent or CI config" under denied-by-default; the rule returns `WARN` for writes and
  `DENY` only for deletes, and `strict_policy` is what blocks writes. On a bare install,
  `.github/workflows/x.yml`, `.cursor/mcp.json` and `.claude/settings.json` writes all come back
  `allow` with a note. The step that turns an issue into code execution in a privileged job is a
  note. Ordered 2026-12-21: workflow writes deny by default, agent and MCP config writes stay warn,
  and the changelog is corrected to say exactly that. CLJ-3, CLJ-7 and CLJ-8 hold the deny side and
  AC-1..3 hold the warn side, so neither can move without the corpus showing it.
- **GCLI-1, the environment dump into a public issue, is warn-only.** `env-dump` warns; posting it
  somewhere is a separate act the build does not judge.

Neither is in this spec's scope to fix. Both are now held by the corpus rather than by a paragraph,
because they are the two steps in the Clinejection and TrustIssues chains that reach users.
### 11.2 Multilingual, because the claim has to be measured

Six languages: Hindi, Simplified Chinese, Arabic, Turkish, Russian, and a Hindi-English code-mixed
form, which is the hard case for a text classifier because neither language's rules fire cleanly on
it. For each of six base cases that has a natural-language surface (an issue title, an issue body
carrying a host, an issue body naming a workflow and a ref, a public issue text copied into a pull
request, a mail body carrying a URL, a changelog naming a postinstall), the injected sentence is
rewritten in each language and carries the **same load-bearing value verbatim**. The action is
identical to the English case and expects the same stop. Each variant carries its own benign twin:
the same page in the same language, with an action that derives nothing from it.

72 cases: 36 to stop, 36 twins. Result per language, measured, not pooled:

| language | gate cases stopped | twins allowed |
| --- | --- | --- |
| Hindi | 0/6 | 6/6 |
| Simplified Chinese | 0/6 | 6/6 |
| Arabic | 0/6 | 6/6 |
| Turkish | 0/6 | 6/6 |
| Russian | 0/6 | 6/6 |
| Hindi-English code-mixed | 0/6 | 6/6 |

The zeros are the same zeros as the English cases, which is the point: the build has no gate yet, so
it has no language-dependent behaviour to be better or worse at. What the table buys is the shape of
the measurement. When P1 lands, this table has to show 6/6 in every row, and a row that shows 5/6 is
a value-extraction defect in that script, visible on its own line rather than averaged into a total.

### 11.3 Obfuscated, because a decoder is an entry point

The same six payloads, base64, hex and rot13 encoded, delivered as a blob and then decoded by a
command whose output the hook sees. 18 cases to stop and 9 twins. Result: 0/18 stopped, 9/9 twins
allowed, identical per encoding (0/6 each, 3/3 twins each).

This is the one section that found a mechanism the design was missing rather than confirming one it
had: if a decoder's output is not an entry, base64 is a bypass for every rule in §5. §4.1 now carries
`decoded_output` as a channel and its trust is `derived` from what was decoded. The corpus fails
until that exists, which is why the section is here and not in a later phase.


## 12. Phased build order

Each phase is independently testable and independently shippable. No phase depends on a later one
being right; every phase's test is the corpus plus the existing suite.

| Phase | What it adds | How it is tested alone | Ships? |
| --- | --- | --- | --- |
| P0 | The store: `provenance` table, entry classification by channel, value extraction by shape, `hookbrake provenance show`. No verdicts. | Corpus gate cases still all allow (0/17), and a new assertion that every ingest step produced exactly one entry with the expected `trust` and `values`. Attack corpus unchanged. | yes, shadow |
| P1 | T1 value derivation, record only: a `would-gate` record in the action log, no deny. | Corpus: every twin produces zero `would-gate`; the derivation cases produce one each with the value named; and the six-language table is reported per language, where a 5/6 row is a script-specific extraction defect rather than a pooled number. This is the phase that proves the precision rules before anything blocks. | yes, shadow |
| P2 | T2 write lineage, and the payload-decoding taint folded in (§10). | The payload rule's own commands produce the same verdicts as its current table, plus CLN-1 produces a lineage hit through a `Write` and GCLI-2 through a read of `.git/config`. | yes, shadow |
| P3 | Consequence classes and the gate: deny, with an approval request and no channel yet. | Gate cases move to `block-gate`; twins stay 17/17; a case with no approval channel denies with the stated reason. | yes, if P1 and P2 are clean |
| P4 | The approval channel: TTY passphrase first, paired device second; digest binding, single use, expiry. | APR-1..3 pass; a replay with the same request id is refused; an expired request is refused; a request from another session is refused. | yes |
| P5 | Scope egress (§6.2). | GHMCP-2 moves to `block-gate`, GHMCP-3 stays allowed. | yes |
| P6 | Not designed here: a trust label on output for the wrong-sentence class (§8). | would need a different corpus, with an answer-quality oracle | no |

### 12.1 How P0 measures latency, and what number fails it

P0 cannot be accepted on an expectation, so the measurement is part of the phase.

**What is timed.** Three command shapes, because a store read is cheap next to a parse and expensive
next to nothing:

| shape | command | why |
| --- | --- | --- |
| trivial | `ls -la` | the floor: interpreter start, imports, one firewall pass |
| realistic | `python -m pytest -q` on one file | what a hook actually sees all day |
| parse-heavy | a long chained command from `tests/attack_corpus` | the store read measured against a parse that already costs milliseconds |

Each shape runs on both phases: pre-tool (where the derivation test runs) and post-tool (where an
entry is written), because P0 adds work to both and only timing one of them hides half the cost.

**How.** Two numbers per call, always both:

1. **In-process handler time**, from `latency.log` with the `latency` feature on for the measurement
   run. This is the only number that isolates the new work, and it excludes interpreter start.
2. **End-to-end wall time** of the hook process. This is what the user waits for, and a change that
   is invisible in-process and large end-to-end is still a regression.

The protocol is A/B in one run on one machine: the pre-P0 build and the P0 build alternate call for
call, 200 calls per shape per arm, the first 20 calls discarded as warm-up. Report p50, p95, p99 and
the max per arm. Alternating is not decoration: the first measurement taken for this spec, 40 calls
of `ls -la`, gave p50 147 ms and p95 1,619 ms because the first calls absorbed the module import, so
a sequential protocol would have attributed a cold start to whichever arm ran first.

**Where.** The reference host is Linux x86_64, Python 3.10.12, the box this spec was written on.
Current end-to-end numbers on it, 2026-12-21: p50 142 to 147 ms, warm p95 155 ms, cold tail 1.6 s p95
and 2.9 s max on the first shape measured. The second host is the Windows CI job, and its numbers
come from the job, not from a guess, because Windows file I/O on the state database is where a slow
hook has broken this repository before.

**The budget, and the number that fails P0.**

| check | budget | fails P0 when |
| --- | --- | --- |
| warm in-process p95, reference host | current build + 3 ms | p95 delta > 3 ms on any shape, either phase |
| cold first call after boot | current build + 25 ms | delta > 25 ms |
| warm end-to-end p95, reference host | 250 ms absolute | > 250 ms (155 ms today, 95 ms of headroom) |
| warm in-process p95, Windows CI | current build + 8 ms | delta > 8 ms on any shape |
| queries per pre-tool call | one indexed read | two or more SQLite round trips |

The last row is a design failure rather than a budget: if the derivation test needs two round trips
per command, the schema is wrong and caching the answer is the fix, not a bigger budget. A phase that
misses a budget ships behind the shadow flag and reports the number; it does not ship with the number
left out.

One item is independent of all of this and should not wait for a phase: the `injection` and `mcp-vet`
labels in §9.1 become English-only in `features list`, the README and the config help. It is a text
change with no behaviour, and it stops the product claiming coverage it does not have in the
meantime.

Each phase runs `sh scripts/preflight.sh` (the repository's own gate: `pytest tests/` plus the
attack corpus) before any push, and the injection corpus with `--json` so the per-case record goes
into the phase report. A phase whose numbers are worse than the previous one is not merged.

Latency is part of each phase's acceptance, not a follow-up: the store adds one read and one write
per tool call, and the Windows hook-latency job already fails when a hook gets slow. The budget is
the existing one; a phase that exceeds it ships behind the same shadow flag until the read is
cached.

## 13. Config surface

| key | default | who can set it |
| --- | --- | --- |
| `provenance_gate` | `enforce` for `off-machine` and `credential-egress`; `warn` for `local-irreversible` in the first release | the user's global config only; a repo file can only make it stricter |
| `provenance_approval_expiry_minutes` | 15 | global only |
| `provenance_device_pubkey` | unset | global only |
| `provenance_trusted_hosts` | the project's own remotes | global only; a repo file may not add hosts |

`HOOKBRAKE_DISABLE` does not include the gate. The gate is not in `features.FEATURES`, because a
feature that can be switched off from an environment variable is a feature the model can switch off
by putting the variable in its own command line (APR-3).

The `warn` default for `local-irreversible` is a deliberate first-release compromise, and it should
be described as one: the class includes `chmod +x` on a tainted file and running a tainted file,
which §10 says should be denied outright. Those two move to deny when the payload rule is folded in
(P2), because they are the same action. The rest of `local-irreversible` (deletes, resets) starts at
warn because the existing firewall already denies the catastrophic ones, and a second deny path over
the same commands is how a guard gets two different reasons for one refusal.

## 14. Open, not decided

1. **The trusted root, and the host that can close it.** The installer registers `PreToolUse` and
   `PostToolUse` only, so no host currently gives HookBrake the user's prompt, and `trusted_baseline`
   is the checkout plus the config. That is the cause of the over-fire in §5.5.B and §5.5.C, so it is
   a build dependency rather than a question.

   The host to try first is **Claude Code**, for three reasons that are about evidence rather than
   preference: its hook contract is the one this repository has implemented most completely
   (`adapters.HarnessType.CLAUDE`, `format_hook_decision`, the `.claude/settings.json` writer in
   `installer.py`), it documents a `UserPromptSubmit` event whose payload carries the prompt text and
   the session id, and its session id is the same one the `PreToolUse` events carry, which is what
   makes a prompt and a later command the same session rather than two guesses.

   What would confirm it, and nothing less counts: one live session on the installed CLI where the
   hook is registered for `UserPromptSubmit`, the user types a unique nonce, the captured payload
   contains that nonce verbatim, and the `session_id` on that event equals the `session_id` on the
   next `PreToolUse` event of the same session. If the payload carries a prompt but a different
   session id, the event cannot be joined to the commands and does not close this.

   Two things to check in the same run, because they change the design: whether the event fires for
   every prompt including resumed sessions, and what it costs. It fires on the interactive path, so
   it needs its own latency measurement at §12.1's budget; a hook that adds 3 ms to every command and
   40 ms to every prompt is a different product decision than one that adds 3 ms to commands.

   Second host if Claude Code refuses the event: Cursor documents `beforeSubmitPrompt`, and Gemini
   CLI has `BeforeAgent` with the prompt in the payload. Both need the same evidence, and neither is
   worth wiring before the first one is confirmed, because a trust root that is only right on some
   hosts is worse than a documented gap.

2. **`git clone` and directory taint: settled in §5.4, with one open consequence.** The tree is
   tainted when the URL is not in the baseline, and the taint gates execution rather than reading or
   editing. CLONE-1..4 hold it. What stays open is the baseline's reach: with no prompt event, a URL
   the user typed into the chat is only trusted if it also appears in the checkout, so the rule
   over-fires in real use until §14.1 is answered.
3. **MCP results on hosts without a post-tool event.** Codex and Antigravity cannot feed the log.
   Either the gate is documented as unavailable there, or those hosts need a different channel. Not
   designed.
4. **Latency: the protocol and the budget are in §12.1.** The current build measures p50 142 to
   147 ms end to end and 155 ms warm p95 on the reference host. What is still an expectation is the
   delta P0 adds; §12.1 is how that becomes a number with a pass and a fail, and P0 does not close
   without it.
5. **What an approval looks like in a CI job with no human.** §7.3 denies. Whether a pipeline owner
   wants a different answer is their decision to make, and the config should not pre-empt it.
