# P12 threat model and security controls

Sixth directive P12, 15 Dec 2026. One row per control: the threat it answers, what it is expected to do, what the
tests actually show, and what remains limited. "Actual" names the test that holds it; a control with no such test is
listed as a limitation rather than assumed.

Scope: HookBrake's own surface — the hook adapters, `wrap`, the CLI, the artifact store, the MCP server and the
retrieval path. Out of scope: the host's own sandbox, the model's behaviour, and the provider's retention.

| Control | Threat | Expected | Actual (test) | Remaining limitation |
| --- | --- | --- | --- | --- |
| Command firewall | Destructive shell command reaches the machine | deny, with a rule id and an allow hint; the command is never run | `test_firewall.py`, `test_firewall_delete_primary.py`, `test_command_behaviour.py` | A command it cannot parse is denied only above the length cap; unknown shell dialects are not modelled |
| Extended firewall | Cloud/DB/PowerShell wipe | deny, or warn, per the documented table | `test_new_features.py`, `test_c16_quoted_data.py` | Quoted-text false positives are fixed; a new client with a different flag spelling is not covered |
| Protected paths | The agent deletes or overwrites a protected folder | deny before execution | `test_firewall.py`, `test_config_path_types_fail_closed.py` | Symlink and Windows reparse behaviour is tested on Linux only |
| Redactor | A credential reaches model context | redact in the payload the model sees, notice on the operator stream | `test_redaction_across_thresholds.py`, `test_redact_strict_surfaces.py` | Only recognised formats; an unrecognised secret shape passes through (that is what `secret-scan` warns about) |
| Redaction persistence | A redacted secret comes back through recovery | the artifact holds the redacted bytes, never the original | `test_p04_bounded_retrieval.py::test_a_redacted_artifact_returns_the_redacted_text` | If the original never contained the secret in a recognised format, nothing is redacted anywhere |
| Secret scan (advisory) | A secret with no known prefix | warn, with coverage reported | `test_new_features.py`, `test_scan_coverage.py` | Advisory by design; it does not enforce |
| Injection scan | Tool output that reads as instructions to the model | warn, and the content keeps its original authority | `test_new_features.py`, `test_scan_coverage.py` | Pattern-based; a novel phrasing is not caught |
| Loop breaker | The agent retries an identical failing call forever | stop after the configured repeats, with the same-failure evidence | `test_circuit_breaker.py`, `test_loop_fixes.py` | A legitimate retry after an external change is distinguished by state, not by intent |
| Session caps | Runaway session | deny or warn at the configured limit, deny wins over warn | `test_budgets.py`, `test_feature_acceptance.py` | Time-based caps read a local clock |
| Budget | Overspend against a project budget | warn at 80%, block at 100% when configured to block | `test_budgets.py`, `test_command_behaviour.py` | Needs usage records; with none it reports itself inactive rather than guessing |
| Artifact store | One session reads another's stored output; a path escapes the store | scoped handles, `0600` files, symlinks refused, cross-session refused unless explicitly allowed | `test_artifact_security_current.py` (9) | Secure deletion is not claimed on any filesystem |
| Retrieval bounds | The recovery route hands back the whole log | bounded window, exact continuation, `--full` explicit, 200k cap | `test_p04_bounded_retrieval.py` (13) | Cancellation is tested; a very slow disk is not |
| Package check | Installing a typosquatted package | decline the public lookup when a private index is configured; never send the package name anywhere | `test_c3_registry_resolution.py` | Off by default; unknown is reported as unknown |
| MCP server | A malicious server's tool text steers the model | advisory vetting, no automatic trust, no execution without explicit opt-in | `test_mcp_server.py`, `test_new_features.py` | Advisory; the host's own permission model still governs |
| Action log | Someone edits the audit trail | hash chain verified end to end; corruption reported | `test_actionlog_rotation.py`, `test_new_features.py` | Tamper-evident only; an attacker who controls all state can truncate |
| Edit/write guard | A test file is weakened to make tests pass | warn once per path, non-blocking, wording that does not accuse | `test_c18_editguard_wording.py`, `test_editguard.py` | Heuristic; a legitimate refactor can look like a weakening |
| Hook failure | A guard crash runs the command unchecked | fail closed on the pre-tool path; pass through on the post-tool path with a notice | `test_cli_surface.py`, `test_command_behaviour.py` | A crash in a host-specific adapter is only as covered as that adapter's fixtures |

## What this document does not claim

- No control here has been exercised against a live host. Every "actual" is a local test on Linux.
- The redactor's coverage is by format. A secret in a shape it does not know is not redacted, and `secret-scan` is
  advisory by contract.
- Nothing here is a claim about the provider's retention or the host's sandbox.
