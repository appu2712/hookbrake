# How HookBrake measures a saving

Written 2026-12-09. This is the protocol HookBrake's own tests are judged by. It is a method, not code:
nothing in the package changes because of this document, and no saving is claimed here.

It replaces the earlier ad-hoc "run the same task twice" habit, which produced numbers that did not hold
when the run count went up. The principles below are the ones a paired-benchmark toolkit uses (ponytail's
methodology was the closest published example); they are restated here in our own words because a method
is not copyrightable and no code was copied.

## 1. Paired arms, alternating by task

Every task runs in both arms - with HookBrake and without - and the arms alternate task by task, not in
one block each. A block of "all baseline" runs then "all tool" runs measures the day, the model's mood and
the machine's load as much as the tool. Same task, same seed, same starting commit, same model, same
limits, same day where possible.

## 2. The agent never sees the checks

Each task ships with checks the agent cannot read: hidden tests, or an oracle held outside the working
tree. A visible test suite invites the cheapest possible pass - editing the test, shimming the helper,
or writing a test that asserts nothing. That is not a hypothetical: in the December agy batch two of five
hook runs were caught doing exactly that. Hidden checks turn "it passed" into evidence.

## 3. Mutation-test the tests the agent wrote

When a task asks for tests, inject known bugs into the code and check that the agent's tests fail. A test
that exists is not a test that works. The published figure worth remembering is that present-but-hollow
tests caught about 46% of injected bugs overall where "a test exists" was counted as success, against 77%
for the subset where a real assertion existed. Score the tests, not their presence.

## 4. Ratios, geometric mean, bootstrap interval

Report the per-task ratio (tool arm / baseline arm), not the ratio of totals: totals are dominated by
whichever task happened to be largest. Summarise with the geometric mean of the ratios and give a
bootstrap confidence interval over tasks. With five tasks the interval will be wide, and saying so is part
of the result. A single task that "won" is an anecdote.

## 5. Count what the provider counts, and label the rest

Token and cost figures come from the provider's own usage numbers when the run exposes them. Anything
estimated locally is labelled *inferred* and never presented as a bill. Characters saved is a measured
quantity; tokens derived from it are an estimate.

## 6. Freeze the prediction before the run

Before a counted batch, write down what the change is expected to do, on which tasks, and what result
would falsify it. A prediction written after the numbers is a story. The batch runs against the frozen
text, and a later edit to the kit means a new prediction and a new batch.

## 7. Fail closed, and say when nothing happened

If a run cannot be graded (agent crashed, hook never fired, output unusable), it is reported as failed,
not dropped. Dropping the runs that went wrong is how a tool ends up with a flattering average.

## What this does not establish

A saving measured this way applies to the tasks, models and limits that were tested. It says nothing
about a task type that was never run, and nothing about the clients that were never exercised. Any claim
in the README is scoped to what was measured; the rest stays a hypothesis until a batch says otherwise.
