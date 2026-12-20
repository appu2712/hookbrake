# The comparator fix: one standard, applied in one place

Committed **before** cohort 5 exists. No cohort 5 file had been generated, read or scored when this landed, so nothing
in it can be shaped by a result.

## The defect

Cohort 4's primary condition failed noninferiority by 110 local characters on one file. The whole gap was the omission
statement: the controller, held to `declared-class-with-count`, had to state how many facts it left out and where they
were recoverable, while the simple strategies in `tools/p11_eval.py::_simple` were held only to `declared-class` and
kept those characters. The preregistration says the comparator is evaluated "at the same standard", so the harness was
implementing a different rule than the one it had written down. A comparison where one arm pays a cost the other does
not is not a comparison.

## The fix

The standard is now applied by one function, `controller.apply_safety_standard(payload, *, facts_verified, note,
handle, standard)`, and both arms call it:

- the controller calls it on the candidate it selected;
- `_simple` calls it on each simple strategy's output before the comparison.

So a comparator cannot be held to a looser standard than the controller without changing the code that applies both.

Two properties matter for correctness rather than symmetry:

- **It takes the verdict, it does not compute one.** The function decides what a standard does with a fact-check
  result; the caller's own verifier stays authoritative. A test asserts the function contains no verification call, so a
  monkeypatched verifier in the controller's own tests keeps working and a comparator cannot quietly re-grade itself.
- **`facts_verified` is tri-state and the difference is load-bearing.** `True` means the check ran and all facts
  survived; `False` means the check ran and facts were lost; `None` means the check does not apply to that route (an
  artifact-recoverable candidate whose facts were never compared). Only `False` is an omission. The first version of this
  function collapsed `None` into `False` and started refusing candidates that had lost nothing - the controller's own
  suite caught it within a minute, which is why the tri-state is written into the function rather than assumed.

A refused comparator is now **reported as refused** (`verified: False` with the reason in the note) instead of being
dropped, because a dropped candidate made the harness's "did any candidate fail its verifier" check look inert.

## Evidence

`tests/test_p11_comparator_standard.py`, six rows:

1. the comparator's payload carries its own omission statement under the settled standard;
2. under the looser standard it does not, so the standards still differ in exactly the way they are supposed to;
3. under `facts-preserved` a comparator that loses facts is refused, and refused visibly;
4. for the same strategy and standard, the comparator and the controller emit **the same bytes** - the strongest form
   of the claim that both arms face one rule;
5. an unreadable omission count declines in both arms;
6. the function never verifies for itself.

## What this does not change

The cohort 4 verdict stands as recorded: primary condition failed its own noninferiority rule, preservation held with
zero exceptions, and that cohort cannot decide the question. Its files stay exactly as they are.

For diagnosis only, the fixed harness was run once over cohort 4 to confirm the arms are now symmetric: the comparator
totals 19,534 local characters against the controller's 12,411, so noninferior is now True on that cohort. **That number
is not a result.** It is a post-hoc re-read of a spent cohort with a changed comparator, it is not preregistered for that
cohort, and it is recorded here only so the symmetry claim has a number behind it. The question is decided on cohort 5,
preregistered before it runs.
