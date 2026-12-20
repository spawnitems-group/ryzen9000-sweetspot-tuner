# Ryzen 9000 Sweet-Spot Tuner v1.1.7-alpha

**Download:** `<add download link>`

### Field Refinement & Polish (Based on the First Clean v1.1.6-alpha 9950X Complete Run)
The first complete `v1.1.6-alpha` field run on a real **Ryzen 9 9950X** finished **`COMPLETE` & `stable`** with **`+6.43 % GOPS` (`+263 MHz` effective all-core), `-5.3 W`, `-4.4 °C`, `0` WHEA, `0 / 16` Phase 5 validation back-offs**, and **0 hard locks on CCD1**. `v1.1.7-alpha` fixes every edge case and optimization opportunity revealed by those real-hardware logs:

- **Critical Cold-Boot Fix in `apply_sweetspot.ps1` (`autotuner.py`):** If PawnIO is still initializing right after Windows login, `zen5_smu_bridge.exe --info` returns `pawnio_ready: false` with `smu_version: "0x00000000"` and `pm_version: "0x000000"`. The firmware guard now retries `--info` up to 3× (5 s) until `pawnio_ready == true`, ignores placeholder zeros, and never permanently locks out auto-apply on a slow driver start. Verified by 2 new real Windows PowerShell 5.1 end-to-end tests (**6/6 PS1 tests passing**).
- **`Quick_Check.bat` & Standalone Stability Check (`run_check()`) Fixed:** `Quick_Check.bat` now explicitly checks `"pawnio_ready":false` / `"is_supported":false` (no more false-positive `RESULT: all checks ok` when `RyzenSMU.bin` is missing) and adds step `[5/6] sha3_keccak` (5 s AVX-512). `run_check()` now logs per-stage progress and a clear final `=== CHECK PASS / FAIL / STOPPED ===` verdict to `tuner_debug.log`, refuses `stock`/`tuned`/`custom` without PawnIO, and honestly reports active hardware state on `current` instead of printing fallback `CO [0, 0, ...] | 230W/160A/225A`.
- **Phase 4 Power-Knee Precision (`smart_engine.py 1.1.6`):** Adds a 0.8 % noise-aware tie-breaker (prefers tighter PPT when EDP is tied within measurement noise) and brackets the real power knee in Stage 4B (e.g. `210–220 W` when actual draw is `~210 W`, instead of wasting a probe at unconstrained `250 W`).
- **Native `zen5_stress` Pass Logging:** Logs concise 1-line GOPS summaries (`sha3`, `ai_gemm`, `boost`, `full`) in `deep_edge` and Phase 5 validation for full transparency in field logs.
- **Faster Safe Start on Deep-BIOS Cores & Cumulative Runtime:** Cores with proven BIOS CO `<= -22` and deep CCD prediction safely start at `max(-24, bios_co + 6)` (always `>= +6` safer than BIOS CO, saving ~10–15 min on CCD1); `elapsed_min` now tracks cumulative active tuning minutes across hard-lock resumes alongside `session_min`.
- **Clean MSVC Builds & SpawnItems Icon (`Build_Engines.bat`, `Build_Windows.bat`, `assets/`):** Both C++ engines (`zen5_smu_bridge.exe`, `zen5_stress.exe`) are now built with **MSVC `/O2 /MT`** + clean `/MANIFEST:EMBED` (instead of static MinGW-w64 GCC, shrinking `zen5_smu_bridge.exe` from 3.0 MB to ~383 KB and eliminating MinGW `.rsrc` merge warnings), and all three executables carry the **SpawnItems icon** (`assets/spawnitems.ico`) + full PE metadata to minimize antivirus false positives.
- **Verification:** `test_engine.py` **72/72** (incl. 6 real Windows PowerShell 5.1 E2E tests, Phase 4 field replay & `run_check()`), `test_i18n.py` **9/9 (228/228)**, `test_stress_pack.py` **12/12**, `test_release_oneclick.py` **20/20**, `run_sim.py` **0/128 unsafe cores** (Standard / Safest / BIOS-safe).
- **Scope:** AMD Ryzen 9 9950X (non-X3D) only, still **alpha** (unsigned). Extract over your existing tuner folder. BIOS-safe is the default; for a full edge-search test run choose **Balanced + Standard** and confirm "Enable edge search".

### Checksums & VirusTotal
- **VirusTotal:** `<add VirusTotal link>`
- **SHA-256:** `<paste release/SHA256SUMS_v1.1.7-alpha.txt>`
