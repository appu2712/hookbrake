# P10: the controlled runtime, proven against a mock, and exactly what is BLOCKED

The directive calls this the mechanism with the greatest potential scope and the greatest correctness risk, because it
changes what the model sees. So the order here is inverted from the other phases: the invariants and the fallback came
first, and the optimization is the smaller half.

## What is built (`src/hookbrake/runtime.py`)

A minimal request owner over a provider-shaped request, with a mock provider as the only provider it has ever talked
to. `MockProvider.emit()` returns the request it was given, so inert equality is exact by construction rather than by
assertion.

| piece | what it does |
| --- | --- |
| `Message` | typed message: role, content, content type, tool call id and name, tool args, volatile flag, snapshot route, attachments |
| `Request` | provider-shaped request: messages, tools, model, settings, and a canonical serialisation |
| `classify` | PROTECTED / WORKING / RECOVERABLE / UNKNOWN by rule, never by age |
| `check_invariants` | protected coverage, tool pair integrity, order, role validity, no invented messages |
| `build_plan` | deterministic: keep everything except a recoverable duplicate that has a proven route back |
| `stable_prefix_length` | the run of messages before the first volatile one, which a plan may not touch |
| `RequestOwner` | holds the log, emits exactly one request, records why |

The fallback is the whole design. Any invariant failure, or a plan over the context limit, returns the native baseline
exactly and records the reason. The runtime cannot emit a cleverer request than the one it verified.

## What is proven, and by which test

- **Inert equality**: the documented request passes through byte for byte (`test_inert_mode_emits_the_documented_request_byte_for_byte`).
- **Protected context cannot be removed**: a plan missing a system, developer, user, pending tool call or unresolved
  failure is refused (`test_a_protected_message_cannot_be_removed_by_a_plan`).
- **Tool pairs travel together**, in both directions, including a result whose call is absent entirely.
- **No reordering, no invented messages**, and an unknown role is refused.
- **A tool result cannot promote itself into an instruction**: a payload claiming to be a SYSTEM message stays a tool
  message in the tool position, because the runtime never rewrites a role.
- **Hidden or unsupported content is kept**, not evicted (`test_hidden_or_unsupported_content_is_kept`).
- **A recoverable duplicate is dropped only with a proven route**; the same duplicate without a snapshot stays.
- **Unresolved failures are never deduplicated**, even when identical.
- **The stable prefix is untouched**, which is the cache rule that matters: a shorter request that breaks a cached
  prefix can cost more than it saves.
- **Over the context limit the native request stands**, and the reason says "context limit".
- **Missing usage is reported as missing**, never as zero.
- **The same log produces the same plan**, reasons included.

## What is not claimed

- No provider was contacted. No usage figure exists, so none is reported. Every number in this document is a local
  count or a test outcome.
- No cache-hit probability is estimated anywhere. The directive says a host whose cache identity is unknown defaults
  conservative, and this runtime has no host at all, so it estimates nothing.
- P10's gate is **not met**: verified request ownership needs a host that supports it, and there is none here.

## What the live canary reports first

The fallback is this runtime's best property, so the canary measures it before it measures any saving: on a real host it
reports inert equality (native versus inert, same documented request, byte for byte) first, and a failure there stops
the run. A saving measured on a runtime that had already changed the request would be meaningless, and reporting it
before the equality check would be worse than reporting nothing.

## What would settle the live half

A host that supports documented request ownership - a user-owned agent runner or a documented provider API - and then
the directive's own ablation: identical runner, native versus inert versus context selection versus cache-aware versus
combined, cold and naturally warm trials, capturing provider-reported usage and cache fields per request. Until then
the honest label on every P10 number is UNMEASURED, and the runtime stays optional and separately scoped, which is what
the gate asks for in any case.
