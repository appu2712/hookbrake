# Item 2: per-payload before and after

Local characters of the payload the model sees. Not provider tokens.

| Payload | Original | Before (today) | After (render + pointer) | Extraction coverage | Verdict | Why |
| --- | --- | --- | --- | --- | --- | --- |
| noisy_pytest_1fail59pass.txt | 5869 | 1230 (test_output+log_dedup) | 528 (diagnostics-events+pointer) | kept | safe: smaller, same recovery | render is fact-verified and the pointer resolves to the stored original through the bounded window; what it drops is the raw line context, which the handle restores |
| noisy_pytest_40fail.txt | 20074 | 15326 (log_dedup+head_tail+failure_detail+decisive) | 2968 (diagnostics-events+pointer) | kept | safe: smaller, same recovery | render is fact-verified and the pointer resolves to the stored original through the bounded window; what it drops is the raw line context, which the handle restores |
| long_traceback.txt | 17481 | 3912 (log_dedup+head_tail) | 340 (diagnostics-events+pointer) | kept | safe: smaller, same recovery | render is fact-verified and the pointer resolves to the stored original through the bounded window; what it drops is the raw line context, which the handle restores |
| build_gcc_errors.txt | 31368 | 4297 (log_dedup+head_tail) | 23899 (diagnostics-events+pointer) | kept | digest wins | the render plus pointer is not smaller than the digest, so nothing changes |
| build_gcc_interleaved_canary.txt | 31420 | 4297 (log_dedup+head_tail) | 23899 (diagnostics-events+pointer) | kept | digest wins | the render plus pointer is not smaller than the digest, so nothing changes |
