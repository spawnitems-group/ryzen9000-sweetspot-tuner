# Ryzen 9000 Sweet-Spot Tuner v1.1.4-alpha

**Download:** `<add download link>`

### Field-Driven Crash Handling (v1.1.3 Logs 28–35): Durable Crash Guard, Auto-Resume After Reboot, Finer Edge Probe & New "BIOS-safe" Mode
- **What the v1.1.3 field run showed (9950X, PBO +200 MHz):**
  - 8 hard locks in 83 min with only CCD0 finished. The 12 s `y-cruncher` probe caught the wall cleanly 5 times, but 8 times the core froze on the **first** unstable value (0–4 points past its edge).
  - One freeze was never counted by the Crash Guard (lost file rename on hard reset), so a known-bad value was probed again after the reboot.
  - Honest takeaway: an edge search cannot be freeze-free on Zen 5 – every core has to touch its limit once. v1.1.4 makes every freeze cheaper, tracked and resumable, and adds a mode with no search at all.
- **Durable Crash Guard & Search Resume (`smart_engine.py 1.1.4`):**
  - New crash marker `cpu_inflight.json` is overwritten **in place + fsync** before every CO write (no rename that can get lost on a hard reset).
  - Every probe/bisect/deep result is saved immediately; after a reboot the search continues exactly where it stopped and **never re-tests a value that already failed**.
  - Freezes *between* two test steps are now counted too (`[GUARD] … interruption(s) outside a test step`).
  - After an instant `y-cruncher` crash the +5 back-off is refined with deep tests (never at fail+1), e.g. `-24 fail → -19 → -20` instead of stopping at `-19`.
- **Finer probe beyond proven values:** below `-20` and deeper than a core's own BIOS CO, probe/bisect steps are 2 instead of 3–5 and run `y-cruncher` for 20 s (Safest 30 s).
- **Auto-Resume After Reboot (`autotuner.py`, `app_ui.py`):** while a run is active, a logon task reopens the tuner after a freeze + reset. A countdown in the app's own style shows the last test and continues after 30 s with the same settings (**Continue now** / **Cancel**). The task is removed when the run ends.
- **New preset "BIOS-safe" (`safe`):** no edge search – validates your own BIOS Curve Optimizer values core by core, only relaxes a core that fails, never goes deeper, keeps power limits untouched. ~65 min.
- **Log archive & "Export report":** `tuner_debug.log` is no longer overwritten on start (old logs move to `logs\`). **Export report** saves one ZIP with all logs, the result, Crash Guard data and a consistency summary (interrupted logs vs. counted freezes).
- **Verification (offline, no Zen 5 in CI):** new `tests/test_engine.py` (55 checks, run by `Build_Windows.bat`), simulation recalibrated to the real field data: hard locks **13.9 → 9.9 per run (−29 %)**, repeated known-bad values after reboot **14 → 0**, **0** unsafe cores in all 4 presets. Windows-specific parts (task scheduler, NTFS durability) are verified on the next real run.
- **Scope:** AMD Ryzen 9 9950X (non-X3D) only, still **alpha**. Before running: extract over your tuner folder, delete `cpu_profile.json` **and** `cpu_inflight.json`, keep BIOS Curve Shaper = Auto.

### Checksums & VirusTotal
- **VirusTotal:** `<add VirusTotal link>`
- **SHA-256:** `<paste release/SHA256SUMS_v1.1.4-alpha.txt>`
