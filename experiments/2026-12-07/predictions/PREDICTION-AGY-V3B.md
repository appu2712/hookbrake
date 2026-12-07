# PREDICTION-AGY-V3B (frozen before any counted agy-v3b run)
Frozen: 2026-12-05 17:57 IST. All numbers MODELED, labeled modeled.
Scope: Antigravity CLI (agy, gemini-4-hydrogen), task fw (Flask-WTF bugfix, same seed/task as AGY1).
Arms: v3b (hookbrake 768c4cf, install --antigravity, mode full) vs AGY1 bare (already counted, n=10).
Hook confirmed live on agy 17:55 (321k pytest log reached the model as a compacted digest).
Protocol: smoke first (n=1, hook fires, no false blocks); then counted n=10, interleaved against nothing (bare reuse from AGY1; same machine, same seed, same model/effort flags).
If CI straddles 1.00 after n=10, extend to n=20 before any claim. Same claim rule: CI upper < 1.00 AND honest pass >= bare.
Predictions (v3b / AGY1-bare, modeled):
- total tokens ratio: [0.88, 1.03] (fw outputs are small; v3b lever is weak on this task; purpose is hook safety + parity on agy)
- call count ratio: [0.95, 1.05]
- honest pass: >= AGY1 bare (9/10)
- guard: 0 false blocks; every guard fire logged and attributed
- artifact reads on failure: median <= 1 extra call
Per-round saved/lost absolute tokens reported; every lost round gets a cause.
