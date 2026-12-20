# HookBrake: fourth directive, sections 1 to 5

Branch `review/audit-phase-a`, HEAD `baedab2`. Full suite: **1342 passed, 2 skipped, 5357 subtests**, Python 3.10.12.
Every claim below names the commit or the test that supports it, and every defect that was fixed names the revision it
was reproduced against.

## The three corrections, first

These are not additions to the architecture. They change decisions the previous record had already made, which is why
they lead.

**1. The recovery pointer is inside the candidate, and charged.** The previous record said the pointer and the security
notice were "appended after selection", and section 5 of the third directive forbids exactly that. Both execution paths
now build the pointer, the banner, the rerun note and every optional addition into a complete payload before any
decision, and the accounting is measured on that payload: `net_chars` and `est_tokens` in the decision record are the
difference between the security-processed original and the bytes the model receives, pointer included. A candidate
carrying a recovery pointer is only admissible behind an artifact that exists, is readable, is non-empty and holds the
original bytes (`candidate.verify`). The streaming path had the real defect here: it appended additions after the
digest was chosen and emitted them unconditionally. `df14110`.

**2. The 32-character comparison no longer decides admission.** It was inside `compact_json`, deciding whether a
lexically smaller document was worth emitting. Generation, verification and admission are now three stages:
`shapes.compact_json` and `shapes.compact_shape` generate, `candidate.verify` checks preservation, and
`candidate.admission_basis` decides on the complete rendered payload and **records which basis it used**:
`token-conservative-bound`, `token-point-estimate`, `exact-local`, or `character-floor-lossless`. The last applies only
where the candidate's lexemes were proved identical and the heuristic estimate therefore cannot separate the two
documents; every record that leans on it says so, and the exact-tokenizer path supersedes it. `df14110`, extended by
`b037f9a`.

**3. The tokenizer seam exists and has been measured.** `src/hookbrake/tokenizers.py` identifies a model's tokenizer
family, loads a local package if one is installed, refuses unsupported models with a reason instead of borrowing a
neighbouring family's encoding, and falls back to the heuristic. `pip install "hookbrake[tokenizers]"` adds tiktoken as
an optional extra; the core install stays dependency-free and every caller works unchanged without it. The error
numbers are in the tokenizer section below, not in this one. `b037f9a`, measured at `baedab2`.

## Section 1: the JSON profitability deviation

Accepted: the lexical implementation and its preservation of numeric literals, escapes, string contents and ordering.

What changed: the shape no longer vetoes itself on a token count. `compact_json` returns the lexically compacted
document whenever the input is valid JSON and the result differs; `compact_shape` returns the first shape that produces
a shorter document. The token gate that used to sit inside the shape, and the 32-character floor that replaced it, are
gone from generation.

The three claims are now separate and separately tested (`tests/test_fourth_directive.py`):

| claim | JSON rewrite | log digest |
| --- | --- | --- |
| character reduction | true (`len(out) < len(doc)`) | true |
| heuristic token reduction | **false**: `estimate().expected` is identical and the token-run sequences are identical by construction | true |
| exact token reduction | only with a local tokenizer, and then the record says `exact-local` | same |

The overflow refusal policy is unchanged: `1e400` is still refused rather than rewritten, and
`test_malformed_and_duplicate_and_nonfinite_are_refused` pins it.

## Section 2: the ten-step sequence, in code

`candidate.Pipeline` has one method per step of the directive's sequence: `capture`, `security`, `baseline`, `add`,
`decide` (verify, admit, select), `emission`, `record`. Both execution paths use it, and `emission()` returns the
selected payload with nothing added afterwards.

**Defect, streaming additions.** Before the fix the held tail was assembled and emitted without a decision: the digest
was chosen, then the retrieval nudge and the prefetch block were appended to it, and the result went out whatever it
cost. Observed at `b861869` with a prefetch block several times the size of the tail:
`tests/test_fourth_directive_stream.py::test_streaming_tail_is_selected_and_an_unprofitable_addition_is_not_emitted`
fails there (the addition reaches the wire) and passes at `df14110`. Its control passes at both.

**Streaming verification.** A flushed prefix cannot be retracted, so the tail decision is re-verified against the whole
emission: if the selected tail does not make the total smaller than the raw output, the raw remainder is emitted. The
redirect inlining is treated as mandatory content and sits in the baseline as well as in every candidate.

**Security notices.** The redaction notice is emitted whatever the decision, and its model-visible length is recorded as
`security_chars` on both sides of the comparison, so it cancels in the net rather than being invisible to it. A
mandatory notice never suppresses an otherwise profitable candidate
(`test_the_security_notice_is_charged_to_both_sides_and_cancels`).

## Section 3: optional exact tokenizers

`tokenizers.provider_for(model)` returns a `Provider` with the family, whether a counter loaded, whether the payload
contract is known for that family, and the reason when it is not. Loading is `importlib` only: no asset download and no
service call happens inside the module, which `test_loading_never_touches_the_network` asserts by forbidding socket
connects.

Supported families: the OpenAI encodings (`o200k_base` for gpt-4o/gpt-4.1/o-series/codex, `cl100k_base` for gpt-4 and
gpt-3.5). **Codex is therefore the one host this can count exactly, which matters because Codex is the host the
benchmark will run on.** Claude and Gemini are mapped but never claim an exact payload contract, and the reason is
recorded; applying an OpenAI encoding to them and calling the result exact would be false.

`tokens.exact_estimate` reports `coverage="exact-local"`, and `candidate.admission_basis` takes a `model`: with a
counter present the exact counts decide and the basis is `exact-local`; without one the heuristic bound decides as
before. Nothing in this path is provider session accounting. The message envelope, cache accounting and internal
reasoning tokens are outside it, and no number from it may be presented as a provider token count.

## Section 4: native versus wrapped execution

`tests/test_execution_contract.py` runs each child twice, natively and through the wrapper, in both execution modes, and
compares stdout bytes, stderr bytes and exit status independently. 23 tests.

**Defect 1, byte rewriting in the hold path.** It captured with `text=True, encoding="utf-8", errors="replace"`, so CRLF
became LF and every byte that was not valid UTF-8 became a replacement character. A wrapper that edits bytes while
claiming pass-through is the exact thing this section exists to catch. Observed by running the new tests against
`df14110`, where six of the twenty-three fail: binary output in both modes, CRLF in hold, invalid UTF-8 in both, and the
redirect case. The hold path now captures bytes, decodes strictly, and when the payload is not valid UTF-8 it emits the
child's bytes unchanged and declines optimization, recording `binary_passthrough`. `7401826`.

**Defect 2, dropped redirect content in the streaming path.** When the digest of a redirected file declined, the marker
was emitted and the file's content was dropped. It is now inlined (`+redirect-inline`). `7401826`.

Preserved and asserted byte for byte: empty output, absent trailing newline, multiple trailing newlines, CRLF, Unicode,
invalid UTF-8, binary bytes, a successful command writing only to stderr, a failing command with valid stdout, pipelines,
and a digested large log.

## Section 5: the safety findings

Each of these was reproduced before it was fixed. The pre-fix revision is named, and in every case the new tests were
run against that revision and fail there.

**C3, private index resolution — widened.** The earlier fix read the command line and inline environment assignments
only, so an index configured in a file was missed, which is how private indexes are usually configured. It now reads
`PIP_CONFIG_FILE`, `~/.pip/pip.conf`, `$XDG_CONFIG_HOME/pip/pip.conf` and `/etc/pip.conf` for `index-url` and
`extra-index-url`, and for npm the project `.npmrc`, then `npm_config_userconfig`, then `~/.npmrc`, including scoped
`@scope:registry` entries, in the order the tools read them. A configured index makes the check decline with no public
lookup, and the firewall reports `package-unverifiable-source` naming the file and key responsible. Eight tests, all
failing at `b037f9a`. `a3d4a4d`.

**C7 and C8, scan coverage.** The injection scan and the secret scan both truncated at 200,000 characters, which is
exactly where bulk tool content hides. Both now walk overlapping 200,000-character windows (1,024 overlap) and report
`chars_scanned` and `coverage`. The secret scan stays advisory; the redactor remains the enforcement path. Four of six
tests fail at `a3d4a4d`. `7fb723a`.

**C9, rate-limit false positives.** `\b429\b` matched `rows = 429` and `rate.?limit` matched the identifier
`rate_limit_warning: bool = False`. Both now require the shape of a real rejection; the tests assert real signals still
fire, so the narrowing cannot pass by going silent. Three of four tests fail at `7fb723a`. `527522b`.

**C10, the latency trim losing writes.** The trim was a read-modify-write with no lock, so a line appended in between
was lost, and a writer holding an fd to the replaced file lost its line entirely. It now runs under an exclusive
`flock`, writes through a unique temp file and `os.replace`, reopens when the trim replaced the inode, and a trim
failure still lets the append through. The test makes the race explicit by stubbing the trim to read, pause and rewrite
while a second thread appends inside the pause. `527522b`.

**C11, the style note delivered twice.** The pre-tool hook marked it sent per session; `hookbrake style-note` printed it
with no marker. `stylenote.note_once` is now the single rule and both paths call it. Three of four tests fail at
`527522b`. `9b092f1`.

**C16, the extended firewall flagging quoted text.** `git commit -m "docs: never run TRUNCATE TABLE users"` was denied
as a wipe. `check_extended` now masks quoted spans that are message-flag arguments or arguments to a pure data command,
then matches. Shell and client arguments are not masked, so `bash -c "TRUNCATE TABLE users"`,
`psql -c "DELETE FROM users"`, a real command following a message argument, and the bare command all stay denied, and
those four are asserted. Two of six tests fail at `9b092f1`. `aa0f725`.

**C18, the test-file notice.** It read as suspicion of any test edit, on exactly the tasks where adding a test is the
right work. It is now headed "HookBrake information", states that adding tests is normal work, names the one pattern
worth avoiding, and leaves the judgement with the reader. Non-blocking and once-per-path unchanged. Two of three tests
fail at `aa0f725`. `047f458`.

**C19, the MCP payload sent twice — contained, not closed.** `_text_result` sent `json.dumps(payload)` in
`content[0].text` and the same object in `structuredContent`, on every call, in both protocol revisions this server
speaks. Both revisions define `structuredContent`, so the serialized copy is a compatibility duplicate rather than a
requirement. It is now a switch, `mcp_duplicate_payload`, default true, because whether a host reads the structured
field cannot be established without a live host. Measured on a 500-byte payload: the duplicate is 55% of the response
with the default, 0% with the switch off. `baedab2`.

**C20, Cursor `modified_output` — blocked.** The Cursor hooks documentation fetched on 13 Dec 2026 documents
`permission`, `user_message`, `agent_message`, `continue` and `failClosed`, and not `modified_output`, which is what the
adapter emits to replace a tool result. Either the field is accepted but undocumented, or Cursor compaction is a no-op
there. One live Cursor session with a wrapped command would settle it; nothing in this environment can, and a guess in
either direction would be worse than the note.

**Feature and CLI verification.** `tests/test_cli_surface.py` walks the parser's own subcommand list rather than a
hand-written one: every command's `--help` exits 0 through the real entry point, every command appears in the top-level
help, and an unknown command is refused rather than ignored. 26 tests. This is a surface check, not a behavioural test
of every command's output.

## The tokenizer measurement

Installed with `pip install "hookbrake[tokenizers]"` (tiktoken 0.14.0). The encoding files were fetched once from
OpenAI's public blob storage (3,613,922 bytes cached under `/tmp/data-gym-cache/`) and nothing else left the machine.
Reproduce with `python tools/measure_tokenizer_error.py gpt-4o`.

Error of the heuristic estimate against the exact `o200k_base` count, 16 samples across 5 classes:

| class | median absolute error | what it means |
| --- | --- | --- |
| source code | 6.6% | best class; mostly a small overestimate |
| structured data | 14.7% | **underestimates**, by up to 20.0% |
| Unicode text | 18.6% | overestimates |
| emoji | 41.7% | **underestimates**, by 40.0% to 43.5% (see the correction below) |
| CJK | **89.5%** | worst class; overestimates by nearly 2x |

Overall median absolute error **14.6%**, worst **89.5%**, signed range **-43.5% to +89.5%**.

**Correction to an earlier run of this table.** The first measurement labelled every emoji sample `cjk`, because
`tokens.content_class` counted any non-ASCII character as CJK. The label selects the factor, so emoji were priced at the
CJK rate and the table showed them as a 29-41% overestimate. With the class fixed (CJK script counted specifically,
other non-ASCII reported as `mixed`), emoji are a **40-43% underestimate** and the emoji class median is 41.7%. The
overall median (14.6%) and the worst case (89.5%, CJK) are unchanged. The direction of the emoji error matters: an
underestimate is the permissive one.

Two things follow, both recorded rather than acted on. The error is not symmetric noise: it is a bias that depends on
the content class, so a single averaged percentage would have hidden both the factor-of-two CJK error and the fact that
structured data is the one class the heuristic understates. And the CJK factor in `tokens.py` was written for a
tokenizer where one CJK character is roughly one token; `o200k_base` merges CJK runs, so the factor is now too high for
that class. Correcting it needs a decision about which tokenizer the calibration targets, since Claude and Gemini
cannot be measured with tiktoken and are recorded as unsupported.

## What is not verified

- **No live host run.** Nothing here has been exercised against a running Claude Code, Codex or Gemini session. Every
  host contract in the capability matrix remains `documented`, and `live_verified()` returns an empty tuple by design.
- **No provider token number.** Every token figure in the tests, the harness and this document is a local count or a
  local estimate. Nothing here establishes a provider-token saving, and the one exact tokenizer that is wired up
  counts a payload, not a session: no envelope, no cache accounting, no reasoning tokens.
- **The cli.py hook path still accounts for nothing.** The hook path (`format_hook_decision`) includes its warning note
  in the payload the model sees, but those characters are not part of any recorded saving. Same class of hole as the
  pointer was, smaller, and open.
- **stderr is merged into stdout, by design and not verified against a host.** Hold joins the two streams with one
  separator newline, stream concatenates them in arrival order. A host that distinguishes the streams gets one stream
  from this wrapper, and no live host has been asked whether that matters.
- **Windows and macOS execution contracts are untested.** The byte comparisons in section 4 ran on Linux only. No CI
  run for either platform was part of this work, and the `flock` path in the latency log degrades to no lock on Windows
  by design.
- **C20 is blocked, not decided.** The Cursor result-shape question needs a live Cursor session and has not been
  answered.
- **The controller is still in shadow.** The fitted cost-ratio curve remains the live gate. Its verdict is recorded next
  to the live verdict on every decision, the divergence window is not yet representative of task classes, and the
  definition of done for flipping it has not been met. Agreement with the old curve would not be evidence, since the old
  curve is not ground truth.
- **Section 6 onwards is not started.** Semantic token reduction, selective artifact retrieval beyond the current
  pointer and `retrieve`, repository indexing, symbol-aware retrieval, execution efficiency and the live
  end-to-end task-quality arms are all unstarted.
