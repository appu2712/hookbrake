# P09 explicit MCP mediation and host adapters

Sixth directive P09, 15 Dec 2026. Status line first: **the gate is met against mock fixtures only, and no adapter is
labelled supported.** Nothing in this document was measured on a live host; every number is local characters or
mcpcost's characters/4 estimate.

## What exists now

- `src/hookbrake/mcp_mediation.py` — the mediation pipeline, opt-in, `mode="off"` by default.
- `tests/mcp_mock.py` — an in-process mock upstream that records every call, so "exactly once" is asserted, not assumed.
- `tests/test_p09_mediation.py` — 27 tests, one or more per gate clause, all against fixtures.
- The existing advisory MCP server is unchanged: same three tools, same two revisions, same handler behaviour.

## 09.1 Inventory (as the code stands)

| Item | Value | Source |
| --- | --- | --- |
| Tools exposed | 3: `hookbrake_check_command`, `hookbrake_redact_text`, `hookbrake_retrieve` | `mcp_server.TOOLS` |
| Protocol revisions supported | `2026-07-28` (modern, stateless, `server/discover`, `resultType`) and `2025-11-25` (legacy `initialize` handshake) | `mcp_server.SUPPORTED` |
| Unknown revision | JSON-RPC error `-32022` with the supported list; documented, not silently downgraded | `mcp_server._dispatch` |
| Not implemented | resources, prompts, subscriptions, pagination, authorization, progress | module docstring |

The three existing tools keep their behaviour: `test_mcp_server.py` and `test_c19_mcp_payload.py` pin the shapes, and
no mediation code is reachable from `hookbrake mcp` unless a caller constructs a `Mediator` explicitly.

## 09.2 Schema and tool overhead, accounted

Measured with `mcpcost.measure_tool` over the live `TOOLS` list (`mcp_mediation.schema_overhead`):

| Tool | est. tokens (chars/4) | description | input schema |
| --- | --- | --- | --- |
| `hookbrake_check_command` | 96 | 38 | 42 |
| `hookbrake_redact_text` | 96 | 41 | 39 |
| `hookbrake_retrieve` | 178 | 68 | 95 |
| **total** | **370** | 147 | 176 |

That is 370 estimated tokens of always-on schema for the whole server, per session. It is an estimate from
characters, not a provider count: no provider has been asked. Mediation exposes upstream tools under their own names
and adds no tool of its own; `schema_overhead` reports a duplicated name rather than letting it be paid twice.

The directive's comparison of one dispatcher against several typed tools was not run on real requests, because real
requests need a live host. Nothing here claims the dispatcher is cheaper.

## 09.3 The pipeline

Canonical tool call -> preflight (policy) -> upstream invocation exactly once -> capture typed result -> security
(redaction, injection scan) -> verification (envelope validity) -> eligible candidate -> protocol-correct result.

| Stage | Behaviour |
| --- | --- |
| Preflight | tool must be in `UpstreamPolicy.allowed_tools`; arguments must be an object under `max_arguments_chars`. A refusal never reaches the upstream and is never dressed as an upstream answer. |
| Invocation | one call, one `invocation_id`, no retry anywhere below. A retry is a new canonical call, not a hidden second attempt. |
| Typed capture | `text`, `image`, `audio`, `resource`, `resource_link` and `structuredContent` are carried as the same objects. `structuredContent` is never stringified. |
| Security | recognised secrets in text parts are redacted (error results too); the injection scan is advisory and never changes a result. |
| Verification | a result that is not a typed envelope, or carries an unknown part type, or exceeds `max_response_chars`, is **preserved unchanged** with the reason recorded. Truncating it would be silent data loss. |
| Candidate | only for a host marked `replacement_verified`, only for text, only when compaction actually shortens it; the original stays reachable by handle. |
| Result | `isError` is passed through; `resultType` is added only for the modern revision; `_meta["hookbrake/mediation"]` records action, reason, invocation id, before/after characters, handle, redactions. |

## The gate, clause by clause

| Gate clause | Expected | Actual (test) |
| --- | --- | --- |
| A supported path truly alters the model-visible result where claimed | the model sees shorter text, different from the upstream text, with the decisive failure line kept, and the original retrievable | `test_gate_supported_path_alters_the_model_visible_text` (40,099 -> 1,333 chars with a handle, `MARKER-9f3a` present), `test_gate_the_replaced_text_keeps_the_original_reachable_by_handle`, `test_gate_a_replacement_preserves_typed_parts_and_structured_content` |
| Native unsupported paths no-op | the upstream envelope passes through unchanged, no added field, one call | `test_gate_unverified_host_gets_the_envelope_byte_for_byte`, `test_gate_mediation_off_is_a_pure_passthrough`, `test_gate_an_unknown_content_type_is_preserved_not_rewritten`, `test_gate_an_oversized_response_is_preserved_not_truncated` |
| All policy enforced | unauthorized tool never reaches upstream; oversized arguments refused; every call in a batch checked on its own | `test_gate_an_unauthorized_upstream_tool_is_refused_before_any_call` (0 upstream calls), `test_gate_oversized_arguments_are_refused_before_any_call`, `test_gate_each_call_in_a_batch_passes_policy_independently` |
| No duplicate exposure unmeasured by default | default mediation adds no second representation; the C19 duplicate switch keeps its default | `test_gate_default_mediation_adds_no_second_representation`, `test_gate_a_replacement_does_not_duplicate_the_payload_in_meta`, `test_gate_duplicate_payload_switch_default_is_unchanged` |
| No error/status change | an upstream error stays `isError: true` and is not compacted; a success stays a success; the revision's fields follow the revision | `test_gate_an_upstream_error_stays_an_error`, `test_gate_a_success_stays_a_success`, `test_gate_the_result_type_field_follows_the_protocol_revision`, `test_gate_a_secret_in_a_text_part_is_redacted_without_changing_status` |
| Schema/tool overhead accounted | per-tool and total cost reported, duplicates reported | `test_gate_schema_overhead_is_measured_per_tool_and_in_total`, `test_gate_a_duplicated_tool_name_is_reported_not_hidden`, `test_gate_the_mediation_module_never_claims_a_provider_token_count` |

Plus `test_gate_exactly_one_upstream_call_on_every_path` (four combinations of mode and host verification),
`test_gate_the_invocation_id_is_unique_per_call`, and `test_gate_a_broken_upstream_is_reported_not_invented`.

## What is not done, and is not claimed

- **No live canary (09.7).** Every host route in that list needs an account this environment does not have: Codex
  cannot replace a result at all, Cursor's pool is exhausted, Gemini's sign-in is broken at Google's end. Those stay
  BLOCKED. Consequently no host is marked `replacement_verified`, and the mediation path that rewrites model-visible
  text is exercised only by fixtures.
- **No host-specific fixtures from installed schemas (09.6).** The Grok Build adapter (`.grok/hooks`,
  `hookSpecificOutput.updatedToolOutput`) is installed only on explicit opt-in and is labelled experimental; it was
  built from one live observation and has not been re-verified. It is not part of the mediation path.
- **No dispatcher-vs-typed-tools comparison on real requests (09.2).** Recorded as not run, not as a win.
- **No provider token count anywhere.** mcpcost is characters/4, and `_meta` says so in the result itself.
- **Untested against a real upstream's error taxonomy.** `error_code` is carried, but no real server's codes have been
  observed, so nothing asserts that a particular code keeps its meaning.
