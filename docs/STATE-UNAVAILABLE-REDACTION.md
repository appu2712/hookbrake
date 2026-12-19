# When the state store cannot be opened

`hookbrake wrap` used to fail closed on its own bookkeeping: if it could not open the SQLite store, it printed an error
and ran nothing. That is the worst shape of failure for an agent, because the command silently never ran. It now runs
the command, but only after the stateless firewall has allowed it, and it says plainly what it is doing.

    [hookbrake] state store unavailable; running without state or optimization; stateless redaction remains active.

What is lost and what is kept:

| Capability | Without a store |
| --- | --- |
| Pre-tool firewall (stateless rules) | runs first, exactly as before; a refusal still exits 2 |
| Secret redaction of tool output | **kept**, on both streams |
| Compaction, deduplication, retrieval handles, budgets, loop breaker | unavailable: they need durable state |
| The command's own exit code | preserved |

Redaction without state works on the whole stream in memory, because a secret can straddle a read boundary and a
truncated prefix is not a safe thing to emit. Both streams are drained concurrently so a child cannot block on a full
pipe. Each stream is capped at 1 MiB; a stream that exceeds the cap, is not valid UTF-8, or cannot be redacted is
withheld with a one-line note on stderr, and the rest of the output and the exit code are unaffected. Nothing is
spooled to a temporary file or to the store, so no unredacted copy is left on disk, and no `hb-` handle is offered for
content that was withheld.

`redact_secrets = false` in the configuration still bypasses redaction, as before; the fallback says so in its message
so the two cases cannot be confused.
