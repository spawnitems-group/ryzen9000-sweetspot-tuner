# Ryzen 9000 Alpha Test (v0.2) — Safe Write-Verify & Zen 5 AVX-512 Engine

This ~10-second verification runs the **real C++17 production engines** for the upcoming Ryzen 9000 Sweet-Spot Tuner on real silicon before we enable full auto-tuning.

## Why It Is 100% Crash-Safe
1. **Reversible CO Write Test (`0x06` + `0xD5` readback):**
   - Moves Core 0 (CCD0) and Core 8 (CCD1) **+1 toward 0** (e.g., `-15 -> -14` and `-32 -> -31` — **higher voltage / less undervolt**), verifies that ONLY that single core changed, and **immediately restores** your exact original BIOS values (`-15` / `-32`).
2. **Reversible PBO Limit Test (`0x56 / 0x57 / 0x58` + PM-table `0x00620205` readback):**
   - Lowers PPT / TDC / EDC by **5 W / 5 A** (e.g., `260/165/230 -> 255/160/225`), verifies all 3 in the live PM table, and **immediately restores** your exact original values.
3. **Bit-Exact Zen 5 AVX-512 Stress Verification (`zen5_stress.exe`):**
   - Tests runtime-dispatched native 512-bit AVX-512F + FMA bit-exact checksum verification on CCD0 (Core 0), CCD1 (Core 8), and a 2-second all-core benchmark.

## How to Run
1. Keep your current BIOS settings as-is (no changes needed).
2. Extract the ZIP and double-click **`Run_Alpha_Test.bat`** (confirm Administrator prompt).
3. Wait ~10 seconds until `DONE!` appears.
4. Drop the generated **`zen5_alpha_test_report.json`** into the GitLab thread!

Full source code (`zen5_smu_bridge.cpp`, `zen5_stress.cpp`) is included for complete transparency.
