# The four host-contract flags: what each claims, and what would justify it

Written 19 December after item 5 failed. This is the page the decision should be made from: each flag, what turning it
on asserts to a user, what evidence would justify that assertion, and what items 4 and 5 have actually produced.

All four live in the wrapper's host contract. They are off by default because the host's behaviour has not been
verified, and the reference path - replacing a repeated output with a pointer to what was delivered earlier - is gated on
them. That gate is why item 5 could not collapse anything, which is the circularity recorded below.

## `host_reference_support`

**What it asserts to a user:** this host keeps a delivered output available, so a repeat can be answered with a
reference instead of the full text and nothing is lost.

**What would justify it:** one session in which a repeated identical command is answered by a reference, the agent uses
that reference and still answers the task correctly, and the host's own usage figure shows the repeat cost less than the
first delivery.

**What item 5 produced:** nothing for this flag. The duplicate was there (two invocations, same command, same pinned
session) and the collapse did not happen, because the flag was off. Setting the flag to test it would assume the thing
the test exists to establish.

## `host_recovery_verified`

**What it asserts to a user:** the agent can and does retrieve elided content through the recovery pointer, so an elided
output is recoverable by the party that needs it.

**What would justify it:** a session in which the agent runs `hookbrake retrieve <handle>` and answers from content that
exists only in the elided part.

**What item 4 produced:** evidence for this one. The agent ran the retrieve with the handle from the payload, received
`601:unit 41 link completed, return value 137`, and answered `unit=41 return=137` - and that line is in the elided
region, which the offline test pins. One session, one task, and the qualifier is that the host delivered the payload
with CRLF rather than byte-identically.

## `host_truncation_tolerant`

**What it asserts to a user:** the host does not silently cut a long output, so a payload that fits inside HookBrake's
own bounds will arrive whole.

**What would justify it:** the delivered payload measured against what HookBrake emitted at several sizes, including at
the host's own limit, with no truncation observed at any of them.

**What items 4 and 5 produced:** a partial observation and nothing more. Item 4's payload arrived complete at 2,454
characters - every line present, line endings changed - which says nothing about the host's limit. Nothing has been
tested near a size where truncation would show.

## `host_retains_delivered`

**What it asserts to a user:** the host keeps what it delivered, so a reference to it stays resolvable for as long as
the agent might need it.

**What would justify it:** a session in which a reference is emitted early and resolved late, with the host's retention
window evidenced rather than assumed.

**What items 4 and 5 produced:** nothing. This flag has no evidence at all.

## The circularity, stated plainly

Item 5 measures whether a repeat is collapsed into a reference. The reference path is gated on `host_reference_support`
and `host_retains_delivered`. Both are off, because neither has been verified. So the item, as configured, cannot
observe the behaviour it exists to observe.

Two ways to close it, and what each would establish:

1. **Run item 5 with the two flags set for the session only.** This shows the reference path works end to end when the
   contract is assumed. It does not show the host keeps the output, because the session's own success would rest on the
   assumption being true. It is a test of HookBrake's plumbing, not of the host.
2. **Restate item 5 to measure what the wrapper would emit.** With the flags off, record that the wrapper declines to
   reference and says why, then set the flags in a second, separate decision once the host's retention is evidenced
   some other way. This establishes nothing about the reference path's output, and it is the honest reading of the
   current configuration.

Neither closure produces evidence for `host_retains_delivered` or `host_truncation_tolerant`. Those two need their own
experiments, and nothing in items 4 or 5 substitutes for them.
