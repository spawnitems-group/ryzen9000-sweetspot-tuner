# Ryzen 9000 Sweet-Spot Tuner v1.1.6-alpha

**Download:** `<add download link>`

### State-of-the-Art Hardening: Built-In AVX-512 SHA-3 (Keccak-f1600), y-cruncher N63, WHEA 46, Real Windows PS1 Verification & Floor Guard
- **New `sha3_keccak` Kernel (`zen5_stress.exe 2.3.0`, `smart_engine.py 1.1.5`):** Adds NIST FIPS 202 **Keccak-f[1600]** — the premier Zen 4/5 Curve Optimizer error catcher. Executes 8 parallel 1600-bit sponges across 25 ZMM registers via native Zen 5 `vprolq` + `vpternlogq` (`0x96` / `0xD2`) at near-Fmax single-core boost (64-bit scalar fallback). Active in `quick`, `full`, `deep_edge`, Phase 5 validation, and standalone stability checks (`run_check`). 100.0 % (45/45) fault-injection verified; **0 C++ compiler warnings**.
- **y-cruncher `N63` Added (`stress_pack.py`, `smart_engine.py`):** Includes y-cruncher 0.8.7's AVX-512 integer Number Theoretic Transform (`N63`) alongside `BKT/BBP/SFTv4/VT3` in full validation and the long-probe zone.
- **Safer `-50` Floor Margin (`smart_engine.py 1.1.5`):** Raised `floor_base_reserve` (`Standard 2 → 4`, `Safest 4 → 5`, `Maximum 1 → 2`) to eliminate the C6 `-50 → -48` validation freeze seen in the complete v1.1.3 field run.
- **Bridge `1.2.1` Hardening (`zen5_smu_bridge.cpp`, `zen5_pm_compat.h`):** Added **WHEA Event ID 46** detection alongside 18/19, fixed mutex ownership check in `GlobalPciLock`, added single transient retry on SMU mailbox contention (15 ms), and added VSoC + FCLK sanity checks to `pm_layout_compatible` (`0 / 100 000` random tables accepted).
- **Windows Applier Hardening & Real PowerShell 5.1 End-to-End Proof (`autotuner.py`, `tests/test_engine.py`):** `apply_sweetspot.ps1` now retries up to 3× (5 s delay) if PawnIO is still starting on cold Windows boot, parses ISO timestamps locale-safely (`InvariantCulture`), and is verified end-to-end under real Windows PowerShell 5.1 (BIOS-update guard, crash canary, per-core WHEA heal, cold-boot retry).
- **Non-English Windows & Preflight Fixes (`autotuner.py`, `preflight.py`, `stress_pack.py`, `app_ui.py`):** Eliminated `UnicodeDecodeError` in subprocess readers on localized Windows (OEM CP850/etc.); guarded `set_limits` by `limits_writable` in `run_check()`; updated `preflight.py` to detect `24-ZN5 ~ Komari`, `CoreCycler`, `FanControl`, `HWiNFO64`, `AIDA64`, `iCUE`, `LGHUB`, `NZXT CAM`.
- **Verification:** `test_engine.py` **66/66** (incl. 4 real Windows PowerShell 5.1 tests), `test_i18n.py` **9/9 languages (228/228)**, `test_stress_pack.py` **12/12 on Windows**, `kernel_check` **100 %**, `pm_compat_check` **0/100k**, `run_sim.py` **0 unsafe cores**.

### Checksums & VirusTotal
- **VirusTotal:** `<add VirusTotal link>`
- **SHA-256:** `<paste release/SHA256SUMS_v1.1.6-alpha.txt>`
