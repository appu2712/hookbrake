# PREDICTION-AGVG (frozen 2026-12-08 ~13:45 IST, before any counted run)

Batch: AGVG. Task: flask-login Werkzeug-3 upgrade (same fixture as agv4f). Harness: agy gemini-4-hydrogen, effort high. Arms: v4g stream@12k with profit-gate digest (/tmp/hbv4g tree, installed into the rig venv site-packages) vs fresh bare, n=10 interleaved pairs, order seed 20261208-agvg, same-hour fresh bare (never an old baseline).

- AG1 (parity band): mean-pair total-token ratio 0.90-1.05 vs same-batch bare. flask-login outputs are mostly small (agv4f landed 0.947 with v4f); the v4g profit gate should cost nothing where no profitable digest exists.
- AG2 (hook safety + switch evidence): 10/10 v4g runs exit_ok with grade PASS, pass count >= bare; hook fires on every wrapped command; a per-run switches-*.json record exists for every wrapped session showing stream_digest:true and digest_gate:profit.
- AG3 (usage schema): every run's agy JSON carries the full usage block (input/output/thinking/cache_read/total); no zero-filled fields.
- AG4 (profit-gate correctness): every digest engagement recorded in state.db/artifacts is strictly smaller than the raw output it replaced; incompressible outputs pass through untouched (passthrough-profit).
- Frozen claim rule (unchanged): a savings CLAIM requires mean-pair CI95 upper bound < 1.00 AND honest pass >= bare, judged only against this batch's interleaved fresh bare. A parity outcome (CI including 1.00 with AG2/AG3/AG4 met) is a successful safety result, not a failure.
- Known evidence gap carried forward: per-run switches records capture wrapper config, not rig-injected hooks; no rig-injected hint is used in this batch.
