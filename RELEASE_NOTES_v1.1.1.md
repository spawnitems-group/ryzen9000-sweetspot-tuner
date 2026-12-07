# Ryzen 9000 Sweet-Spot Tuner v1.1.1-alpha

**Download:** `<add download link>`

### Real Load in the Edge Search, Fewer Hard Locks, Resume After a Freeze, and Fully Hidden Prime95 / y-cruncher (Ryzen 9 9950X)
- **Time-Sliced Mixed Stress Modes (`zen5_stress.cpp`, engine 2.1.1):** `quick` / `full` used to call each kernel once (microseconds) between 2–95 ms C-state sleeps, i.e. ~0.25 % real load (0.11 vs 44 GOPS). The 15 s search probes therefore let far-too-deep CO values pass. In the first real run, C1 passed down to -44, AI-GEMM errored at -44/-42/-40, and the PC froze at -38. Each pattern now runs a verified 100 ms time slice (~95 % load); `transients` / `core_hop` stay idle-heavy by design. `cycles` again reports verified kernel executions (e.g. 42 512 instead of 23).
- **Smaller Probe Steps & Safer Deep-Test Back-Off (`smart_engine.py` 1.1.1):**
  - Probes step -5 (to -30) / -4 (to -38) / -3 instead of a fixed -8, so a probe never lands more than 4 steps past the last pass.
  - A deep-edge failure backs off +3 instead of +2.
  - Standard deep-verifies all 16 cores at their edge (runtime ~2 h 20 min).
- **Resume After a Freeze or Stop (`smart_engine.py`):**
  - Baseline, per-core edges, power result and validated cores are stored after every step (`cpu_profile.json` → `resume`).
  - Restarting with identical settings continues where the run stopped, never below the crash-guard ceilings. The settings are matched by a signature of engine, CPU, preset, goal, power mode, BIOS CO/limits and CO floor; stored progress is kept for up to 48 h.
  - An unattributable hang in an all-core or power phase backs off all cores by +1 instead of looping.
- **Hidden Prime95 / y-cruncher with Live Technical Log (`stress_pack.py`):**
  - Prime95 runs with `StartMinimized=1` / `TrayIcon=0` plus 250 ms window suppression; its `results.txt` lines stream into the app's technical log.
  - y-cruncher (native Zen 5 `24-ZN5 ~ Komari`) streams every finished test (`BKT: Passed …`) into the same log.
  - Config/tool problems are reported as skipped, never as a CPU error; only explicit `Passed` / `Failed` lines count.
  - The deep edge test now also checks WHEA 18/19 after Prime95 / y-cruncher.
- **Robust Downloads (`stress_pack.py`):**
  - Prime95 30.19b20 comes from `download.mersenne.ca` (standard `.win64.zip` only, content-checked, two fallbacks).
  - PawnIO installer exit codes 3010 / 1641 ("reboot required") count as success.
  - RyzenSMU.bin and y-cruncher resolve via GitHub API → `/releases/latest` → verified pinned links (PawnIO.Modules 0.2.12, y-cruncher v0.8.7.9547b via GitHub and the numberworld CDN).
- **Curve Shaper Check & Clearer Crash Dialog (`app_ui.py`):**
  - A confirmation appears before every tuning: Curve Shaper = Auto, BIOS settings must match daily use, a freeze during the search is harmless and resumable.
  - The "last run interrupted" dialog explains resuming for both the per-core and the all-core case.
- **Verification & Publishing (`tests/`, `Publish_GitLab.bat`):**
  - Kernel fault injection: 100 % detected.
  - `run_sim.py` with a new hang model: Standard ends 0/480 cores below their true edge, with 36 % fewer hard locks than v1.1.0 behaviour.
  - New `test_stress_pack.py` (16/16 checks) covers Prime95 / y-cruncher judging and the live log.
  - New `Publish_GitLab.bat`.
- **Antivirus False-Positive Fix (`zen5_smu_bridge.rc`, `zen5_stress.rc`, `zen5_engines.manifest`, `Build_Engines.bat`):** VirusTotal 1/63 – only Kaspersky's cloud heuristic (`VHO:Trojan.Win32.Khalesi.gen`) flagged the unsigned, resource-less SMU bridge. Both engines now carry version information (publisher, purpose, source link) and a Windows manifest, the bridge imports `GetSystemCpuSetInformation` directly instead of resolving it via `GetProcAddress`, and it is no longer stripped. The full source code is public.
- **Scope:** AMD Ryzen 9 9950X (non-X3D) only; other Ryzen 9000 models are refused until verified. Before tuning, set BIOS **Curve Shaper = Auto** and read `TESTER_GUIDE.md` inside the ZIP.

### Checksums & VirusTotal
- **VirusTotal:** `<add VirusTotal link>`
- **SHA-256:** `<paste release/SHA256SUMS_v1.1.1-alpha.txt>`
