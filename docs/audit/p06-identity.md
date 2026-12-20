# P06.1: session identity, and what may be shared between events

The graph and the dedup wiring were already in (`p06-graph.md`). What the directive puts next is the part that decides
whether any of that state is trustworthy: **what a session is**. This is that work.

## The defect it closes

Three ways the old key conflated different things, all of them live:

1. `adapters.py` used the host's conversation id **as** the session key. Two checkouts of the same repository, or one
   host id used from two integrations, then shared loop history, session caps, rerun baselines and dedup state.
2. `cli.py` had a per-directory default built from `os.getcwd()`, so the same path string on two machines, or a
   directory renamed into the same name, was one session; and the string itself was a path hash with no device, inode,
   worktree or branch in it.
3. `wrapper.run_wrapped_command` still carried `session_id: str = "wrap"` as its default. The directive names this
   exact mistake: never share a literal default session across users or projects. The CLI always passed a value, so it
   was latent rather than live, but it was one call away from putting every unscoped run in one bucket.

## What a scope is now (`src/hookbrake/session_identity.py`)

    scope = sha256( host session id
                  x exact project identity      (realpath + device + inode, never a basename)
                  x worktree identity           (a linked worktree has its own gitdir)
                  x branch
                  x integration / harness
                  x policy generation )[:16]

Three identity sources, in order of authority:

| Source | When | Stateful checks |
| --- | --- | --- |
| `host` | the host supplied a conversation/session id | allowed |
| `invocation` | no conversation, but an explicit scoped invocation identity exists (the wrap CLI's own project scope, a CI run id, an explicit `--session`) | allowed, keyed on the same project identity |
| `none` | nothing identifies the caller | **declined**, every event gets its own scope, the refusal is recorded |

Restarts, forks and concurrent sessions need no special case: a restarted agent has a new host id and so a new scope, a
fork derives its own unless the host says otherwise, and concurrent sessions differ in at least the host id or the
invocation identity.

### Decisions worth stating

- **The revision is recorded, not keyed on.** Keying on `HEAD` would throw the session's state away at every commit,
  which is the opposite of what that state is for. Recording it means evidence can be invalidated when the revision
  moves, without silently reusing it (that is the graph's job, not the key's).
- **Git state is read as files, never by running git.** `.git` directory or the `gitdir:` file of a linked worktree,
  then `HEAD` and the ref it names. No repository content is read, no subprocess is started, and nothing in an
  untrusted repository can execute.
- **The scope id is what may be shown.** `hb-s-` plus 16 hex. It spells out no path, no basename, no host id and no
  account id, so it is safe in model-visible text and in the edit-guard fire log. The human-readable components kept
  beside it are already safe by construction (a basename, a branch, a 12-character revision).
- **Falling back is not an identity.** A missing directory yields `exact=False` and still a deterministic scope; a
  missing host id yields a *new* scope per event rather than a shared one.

## Where it is wired

| Path | Before | After |
| --- | --- | --- |
| hook path (`adapters.py`) | host id as the key; `unscoped-<uuid>` when absent | `derive(host_session, cwd, integration=harness, policy_generation=...)`; `session_identity` and `stateful_allowed` come from the scope |
| wrap CLI (`cli.py::_default_wrap_session`) | `"wrap-" + sha256(os.getcwd() + CI vars)[:12]` | `derive(None, cwd, integration="wrap", invocation_id="cli:" + CI vars)` |
| `wrapper.run_wrapped_command` default | `"wrap"` | unchanged signature, but the CLI never passes a literal; the derived scope is what every call uses |

The hook path's `session_identity` field keeps its meaning ("host" / "none") and gains "invocation"; `stateful_reason`
carries the scope's own sentence when stateful checks are declined.

## Rows that moved, per row

| Row | Was | Now | Why |
| --- | --- | --- | --- |
| `test_b3_b4_b5::test_b5_host_identity_is_used_as_given` | asserted `session_id == "abc123"` | asserts the scope starts with `hb-s-`, contains no raw host id, is equal for one host id in one directory and different in another | the directive's namespacing requirement; the old row pinned the defect |
| `test_antigravity_autowrap::test_parse_antigravity_pre_tool` | asserted `session_id == "conv-1"` | asserts the same, on the antigravity adapter | same |
| `test_agy_editguard::test_notice_cap_per_session_and_fire_log` | asserted `session=conv-agy` in the fire log | asserts `session=hb-s-` and that the raw host id is absent | the fire log is a file on disk; a raw host id in it is the leak the scope exists to avoid |

No golden file moved. Nothing about compaction, retrieval or the candidate gate changed in this round.

## The regression matrix, as it applies to identity (06.7)

Thirteen tests in `tests/test_session_identity.py`, one per failure mode the directive lists:

two directories with the same basename · one host id in two integrations · a policy change · an unknown session ·
determinism · the wrap invocation scope · a branch change · a linked worktree · the revision recorded but not keyed ·
no path or host id in the scope id or its description · components shareable by construction · a directory with no VCS ·
a directory that does not exist.

## What this round does not claim

- **06.2 exposure records** are not extended yet: `Delivery` still carries session, hash, chars, command, sequence and
  time, but not the event ids, producer, operation contract, representation delivered, availability status,
  source/policy version or recovery availability the directive lists. That is the next item.
- **06.6 selection queries** are still only the graph's `siblings`/`describe`; "which evidence is stale because file A
  changed", "what has already been delivered and is still available", and "what is missing or mandatory" are not built.
- **No live host has been measured.** Nothing here is a token or cost claim, and P13 stays BLOCKED.
