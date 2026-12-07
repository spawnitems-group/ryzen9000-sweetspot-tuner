# Zen 5 / Ryzen 9000 Read-Only Hardware Probe

This tiny open-source tool (`zen5_probe.cpp` -> `zen5_probe.exe`) is **100% read-only**.
It contains **zero** SMU write commands and never touches your voltages, Curve Optimizer, Curve Shaper, or BIOS settings.

## Before You Run
- **Keep your current BIOS settings as-is!** Existing per-core Curve Optimizer and PBO limits act as a known ground-truth fingerprint so we can verify 100% accurate dual-CCD readback without changing a single setting.
- Close heavy workloads/games so the idle vs. 1.5-second load telemetry diff is clean.

## How to Run (~6 seconds)
1. Double-click **`Run_Probe.bat`** and accept the Administrator prompt.
   - If the official WHQL-signed **PawnIO** driver or **`RyzenSMU.bin`** module is not installed yet, `Run_Probe.bat` downloads them directly from `github.com/namazso/PawnIO.*` (you can inspect `Run_Probe.bat` in Notepad first).
2. Wait ~6 seconds until `DONE!` appears.
3. Send back the generated **`zen5_probe_report.json`** (attach it to a GitLab Work Item or send it via DM).

## What Is Inside `zen5_probe_report.json`?
- CPUID (Family/Model/Stepping, AVX-512 flags), L3 cache / CCD layout, exact APIC IDs, Windows CPPC preferred-core ranks (`SchedulingClass`), and motherboard/BIOS version.
- Live effective core clocks (`MHz`).
- PawnIO `RyzenSMU.bin` read-only telemetry: SMU version, PM-table snapshots (idle + 1.5 s load diff), and read-only `GetDldoPsmMargin` (`0xD5`) probe across candidate dual-CCD core masks.
- **No personal data, no usernames, no IP addresses, no serial numbers.**
