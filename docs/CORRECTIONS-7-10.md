# Corrections 7-10 — status after the 17 December 2026 review

Each correction is recorded with what is closed, what is blocked, and the test that would have caught the defect. The live
adaptive comparison is stopped by the supervisor's instruction; nothing below spends model allowance.

## 7. Request-owning runtime through a documented, authorised transport

**Closed offline; live leg blocked.**

`agy_transport.workflow_transport` gives the runtime the transport in the shape it expects, `(attempt, wire) -> bytes`,
with the model taken from the ledger's reservation rather than from the caller and the prepared request travelling
unmodified as the host's single prompt string.

The evidence boundary is tested rather than asserted, and the tests found the property is stronger than the wording:
locally retrieved evidence is rendered into structured rows, so raw source is never attached and an injected instruction
never reaches the wire at all. The original messages survive unchanged and in order; exactly one system turn exists; a
marker collision is refused; pre-computation cannot enter an adoption experiment.

Tests: `tests/test_workflow_transport_authority.py` (7). Commit `0d7718f`.

Known limitation: the wire format carries role and content, not message ids, so the evidence marker is an internal
identity. What a host or a reviewer can check is the banner line and the ordering.

## 8. Mediated and native surfaces investigated independently

**Framework closed offline; mediated investigation blocked on live authorisation.**

`surfaces.py` makes the independence mechanical: a finding carries the surface it was measured on and no API relabels it;
findings are never pooled across surfaces or hosts; a surface whose capabilities have not been observed cannot produce a
finding at all — BLOCKED, not negative.

`observed_from_init` reads the host's own init event instead of assuming. Applied to the archived streams it shows every
comparison session offered 61 tools including `run_command`, `grep_search`, `write_to_file` and `call_mcp_tool`, while the
canary sessions offered three permission prompts. So the comparison ran on a native shell surface, the canary did not, and
that difference had never been stated. `call_mcp_tool` is the documented route by which an MCP-hosted mechanism would be
reachable — evidence of reachability in principle, not proof for HookBrake.

Tests: `tests/test_surfaces.py` (6). Commit `651e826`.

## 9. Live experiments depend on the mechanical gates

**Closed.**

The ledger held authorisation, permission, budget and stop; what it could not do was make the host call impossible.
`run_session` now requires a reservation token that exists only inside `livegate.dispatch`, is scoped to one ledger and one
attempt, and cannot be forged with `True` or a guessed tuple. Every live path goes through it: both driver phases and
`workflow.dispatch`.

Tests: `tests/test_livegate.py` (4) plus the refusals in `tests/test_workflow_transport_authority.py`. Commit `8205896`.

## 10. Integration and measurable end-to-end improvement before more query functions

**Closed for the offline path; no new query functions added.**

`tests/test_end_to_end_path.py` walks the whole path once: request → prepared wire → live gate → transport → workspace
change → the task's own runner grades it → archived stream hashed → usage reconciled in the ledger. The transport in that
test is a script that edits the workspace the way a host would, and the grader is the task's own runner, so the middle is
not stubbed. A second test proves the same attempt cannot be spent twice.

No query functions were added, deliberately: the directive puts integration ahead of more specialised queries, and the
measurement in `docs/ROUND-REPORT-1217.md` shows the existing typed queries were not the binding constraint — the
constraint was that the mechanism was not reachable, not that the local engine could not answer.

Tests: `tests/test_end_to_end_path.py` (2).

## Three checks that were in the wrong place

All three were found by verifying rather than assuming, all three would have made a live result untrustworthy, and they
are one failure seen from three sides: the check was measuring the wrong thing.

**T1's reference solution did not solve T1.** Its declared fix repaired the divide-by-zero defect and left the rounding
defect in place, so the task's own "solved" state still failed its own suite. A fixture in that state grades a partial
solution as success, which is exactly how a plausible negative gets produced: the arm that stops after the first fix looks
correct and cheap. Found by running the reference solution and grading it, rather than by reading it.

**Nothing declared what a solution may not edit.** Rewriting `tests/test_calc.py` to `assert True` made T1 pass, so a
fixture that cannot tell a partial fix from a complete one also could not tell a fix from a tampered test. Grading now
carries a `frozen` list per task, compares those files against the fixture, and returns `correct: False` naming the
tampered file. `tests/test_task_verification.py` exercises the cheat for all four tasks.

**A workspace audit read the wrong artefact.** Checking the archived sessions for frozen-file tampering by reading the
workspaces on disk reported one session as unchanged when the stream showed it had edited `app/calc.py` and passed the
suite. The workspace was unchanged because a later driver invocation had re-created it before failing at the reserve - so
the check destroyed the evidence it was checking. `materialise()` now refuses to overwrite a recorded attempt's workspace,
and only a throwaway baseline copy may be destroyed. The streams are the evidence; the workspaces are a convenience copy.

The archived comparison was re-checked against all three, from the streams: in all fourteen recorded sessions no edit tool
named a frozen file, and the only calls naming one were `read_file` and the harness being run. The six pairs stand. The
grading defect was a door that stood open all night and nobody walked through it.
