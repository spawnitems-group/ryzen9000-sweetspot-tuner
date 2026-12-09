# Ryzen 9000 Sweet-Spot Tuner v1.1.5-alpha

**Download:** `<add download link>`

### BIOS-safe by Default, BIOS Update Guard, Future BIOS Versions & All 10 Languages Complete
- **"BIOS-safe" is the new default (`app_ui.py`):** no edge search – your own BIOS Curve Optimizer values are validated core by core, a core is only relaxed if it fails, power limits stay untouched. No freeze risk beyond your daily BIOS settings (~1–1.5 h).
  - The edge search (Safest / Standard / Maximum) is now an explicit **opt-in**: the app asks once with an honest freeze warning (typically 5–10 freezes on 16 cores, all harmless and auto-resumed).
  - If your BIOS Curve Optimizer is 0 on every core, the app tells you before starting that BIOS-safe can only confirm stock stability.
- **BIOS update guard (`apply_sweetspot.ps1`, `autotuner.py`):** tuned values remember the SMU firmware and PM-table version. After a BIOS/AGESA update – or a changed BIOS Curve Optimizer – the logon task applies **nothing**; the app explains why and offers BIOS-safe for a quick re-validation.
- **Ready for newer BIOS versions (`zen5_smu_bridge 1.2.0`, `zen5_pm_compat.h`):** an unverified PM-table version is read for telemetry (temperature, power, clocks) only if every value passes plausibility and consistency checks. Power limits are still written **only** on verified layouts. Tested against shifted layouts and 100,000 random tables (`tests/pm_compat_check.cpp`).
- **All 10 UI languages complete:** 228/228 strings in every language (was 106 in ES/FR/PT/UK/ZH/JA/HI/AR), enforced by the build (`tests/test_i18n.py`).
- **Back to factory** now also removes the auto-resume logon task.
- **Privacy & code signing:** no telemetry, network only on your click (`PRIVACY.md`). Free code signing via SignPath Foundation is being prepared (`CODE_SIGNING_POLICY.md`, `.gitlab-ci.yml`) – this release is still **unsigned**.
- **Verification (offline, no Zen 5 in CI):** `tests/test_engine.py` 59 checks, translation gate, PM-table compatibility test, UI smoke tests of all new dialogs; simulation unchanged (0 unsafe cores in all 4 presets). The BIOS update guard runs in PowerShell and is verified on the next real Windows run.
- **Scope:** AMD Ryzen 9 9950X (non-X3D) only, still **alpha**. Extract over your tuner folder. For an edge-search test run choose **Standard** and confirm "Enable edge search".

### Checksums & VirusTotal
- **VirusTotal:** `<add VirusTotal link>`
- **SHA-256:** `<paste release/SHA256SUMS_v1.1.5-alpha.txt>`
