# Tester Guide – Ryzen 9000 Sweet-Spot Tuner v1.1.7-alpha (Ryzen 9 9950X)

Thanks for testing! It happens in **two steps**, plus a 3-minute check of the auto-resume:

| Step | Duration | Changes anything? | Purpose |
|---|---|---|---|
| **0 – Auto-resume check** | ~3 min + 1 restart | **No** | The tuner reopens by itself after a reboot |
| **A – Quick check** | ~15 min | **No** | New engines work on your 9950X; your current BIOS CO under the new, stricter stress engine |
| **B – Full tuning** | ~2 h 30 min (Standard) | Only at runtime (SMU, volatile) | Measure + validate every core, pick power limits |

Supported CPU in v1.1: **Ryzen 9 9950X** (non-X3D). Other Ryzen 9000 models, including the 9950X3D, are refused until verified.

---

## Before you start

1. **BIOS Curve Shaper = Auto** (no manual offsets). Its offsets add on top of the CO values the tuner measures and can cause hard locks during the search. The result is only valid with the BIOS settings active during tuning, so keep Curve Shaper on Auto afterwards too.
2. **Keep the rest of your BIOS as it is** (PBO limits, boost override, your current CO values, EXPO). The tuner backs up what it reads at the start and restores it automatically if the run is stopped or fails. Nothing is ever written to the BIOS.
3. **No other tuning/monitoring tools running** (Ryzen Master, HWiNFO with SMU polling, ZenTimings, CoreCycler, OCCT, AIDA64 …). The app offers to close known ones.
4. Normal cooling is fine. Single-core tests dominate; the all-core soaks are short.
5. Windows sleep is blocked automatically while the tuner runs (the display may still turn off).

## Setup (once)

1. Extract `Ryzen9000-SweetSpot-Tuner-v1.1.7-alpha-windows.zip` to e.g. `C:\Tools\Ryzen9000Tuner` (no special characters in the path).
2. Double-click **`Start_Tuner.bat`** and confirm the Administrator prompt.
3. Click **Stress Pack & PawnIO → Set up …** and install **PawnIO + RyzenSMU.bin** (required), **Prime95** and **y-cruncher** (strongly recommended). All come from the official sources.

## Step 0 – Auto-resume check (~3 min, changes nothing)

1. Open a Command Prompt **as Administrator** in the tuner folder and run `Ryzen9000_SweetSpot_Tuner.exe --test-resume`. The app says "Test armed".
2. Restart Windows and log in. Within about 30 s the tuner opens by itself, counts down 30 s and says **"Test passed"**.
3. If nothing opens: note it in your report. The full run still works – after a freeze you would just start the tuner by hand.

## Step A – Quick check (~15 min, changes nothing)

1. Double-click **`Quick_Check.bat`** (Administrator). It runs: engine version, self-test, AVX-512 on core 0 (CCD0) and core 8 (CCD1), AVX-512 SHA-3 Keccak on core 0, and bridge/PawnIO info. Everything is written to **`quick_check_report.txt`**.
   * The last line says `RESULT: all checks ok`, warns if PawnIO / `RyzenSMU.bin` is not set up yet, or says `RESULT: at least one check FAILED`.
2. In the app: **Stability check → Current BIOS/Active → 10 min → Start**. This puts your own hand-tuned CO values through the new engine without changing them. If it finds an error, that is useful data, not a problem.

**Gate:** if `quick_check_report.txt` says FAILED, or the bridge shows an error, **stop here** and post the file. Otherwise go straight on to step B (the result of the stability check does not block step B, because tuning starts from CO 0 anyway).

## Step B – Full tuning (~2 h 30 min)

1. In the app choose **1 = Balanced** and **2 = Standard**, then click **Start**. Standard is an edge search: the app asks you once to enable it (BIOS-safe is the default for normal users).
2. Leave the PC idle. Phase 5 ("Validating every core") is the longest part, and that's on purpose.

## What to send back (GitLab thread)

| File | From |
|---|---|
| `quick_check_report.txt` | Step A |
| Result of the 10-min stability check (screenshot or the last lines of `tuner_debug.log`) | Step A |
| **`zen5_tuning_report.json`** | Step B – CO per core, measured edges, validation minutes, back-offs, limits, before/after |
| **Report ZIP** (button **Export report** next to *Open log file*) | Step B – all logs incl. runs interrupted by a freeze, result, crash-guard data |
| `BIOS_Manuelle_Werte.txt` (optional) | Step B |
| A few lines: anything odd? temperatures? any hang or reboot? | – |
| **`apply_log.txt`** after a few days of normal use | Daily use (only if you keep the values) |

## If something goes wrong

* **The PC freezes or reboots mid-run:** this can happen during the edge search (a core probed past its limit freezes before any bit error is visible) and is harmless. Press reset if needed and log in to Windows: the tuner **opens by itself**, shows the last test and **continues after a 30 s countdown with the same settings** (you can cancel). The crash guard keeps that core at least 5 steps away from the value that froze. Logs of interrupted runs are kept in `logs\`; at the end, just send the **Export report** ZIP.
* **You want your old state back:** **More options → Restore starting BIOS CO & limits**, or simply reboot (SMU values are not permanent; after a reboot your BIOS values are active).
* **Remove the auto-apply task:** **Back to factory** removes the startup task and sets CO 0 / stock limits until the next reboot.

## Daily use afterwards (if you keep the values)

The startup task re-applies the result at logon and after sleep:

* If Windows logs a WHEA 18/19/46 error, the affected core is backed off by +2 automatically.
* After an unexpected shutdown, all cores go +1.
* After 3 such corrections the task disables itself and asks you to re-run validation (Stability check → Saved Sweet-Spot, 60 min).
* After a **BIOS update** (or a changed BIOS Curve Optimizer) nothing is applied; the app explains why and offers BIOS-safe.

Everything is logged in `apply_log.txt`.
