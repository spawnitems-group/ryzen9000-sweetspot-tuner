# Ryzen 9000 Sweet-Spot Tuner

**Official repository** created and maintained by **Patrik Mozejko (SpawnItems)** · [spawnitems-group.gitlab.io](https://spawnitems-group.gitlab.io) · [GitLab](https://gitlab.com/spawnitems-group/ryzen9000-sweetspot-tuner) · [GitHub Mirror](https://github.com/spawnitems-group/ryzen9000-sweetspot-tuner) · MIT License

Automatic **per-core Curve Optimizer** and **PBO power limits (PPT / TDC / EDC)** for **AMD Ryzen 9000 (Granite Ridge · Zen 5)**, starting with the **Ryzen 9 9950X**. Same philosophy and design system as the RDNA 4 and Ryzen 7 5800X3D Sweet-Spot Tuners: pick a goal and a safety level, click **Start**. Signed **PawnIO** driver only (no WinRing0), Dark/Light UI, 10 UI languages.

> **Status: v1.1.7-alpha.** Hardware access (SMU mailbox, CO read/write, PBO limits, PM table) and the Zen 5 AVX-512 `sha3_keccak` stress stack are verified on a real Ryzen 9 9950X (non-X3D; Gigabyte X670E AORUS PRO X, BIOS F41b; first complete `v1.1.6-alpha` run passed with `+6.4 % GOPS`, `-5.3 W`, `-4.4 °C`, `0` WHEA, `0/16` validation back-offs). Other Ryzen 9000 models – including the 9950X3D – are refused until verified, one by one. The label "stable" follows only after 3 complete tester runs with a consistent crash guard plus one week of daily use without WHEA errors.

### New in v1.1.4 – v1.1.7
* **Field-refined Phase 4 power-knee bracketing & cold-boot applier hardening (v1.1.7):** Noise-aware PPT tie-breaker and real power-knee bracketing in Stage 4B (avoids picking unconstrained 260 W over a tighter 210–220 W sweet spot), cold-boot `--info` retry in `apply_sweetspot.ps1` (prevents transient `0x00000000` SMU reads from falsely triggering the BIOS-update lockout), live `sha3_keccak` GOPS logging, and `Quick_Check.bat` PawnIO + SHA-3 verification.
* **Built-in AVX-512 SHA-3 (`sha3_keccak`, engine 2.3) + y-cruncher `N63`:** Native 8-way Zen 5 AVX-512 NIST Keccak-f[1600] (`vprolq`/`vpternlogq`) at peak boost and y-cruncher `N63` (NTT v2 AVX-512 integer) catch subtle Curve Optimizer errors before Prime95 runs.
* **BIOS-safe is the default:** no edge search, no extra freeze risk – your own BIOS Curve Optimizer is validated core by core and only relaxed where it fails. The edge search (Safest / Standard / Maximum) is an explicit opt-in with an honest freeze warning, plus safer `-50` floor margins (`+4` Standard / `+5` Safest).
* **Auto-resume after a freeze:** reset, log in – the tuner reopens itself, shows the last test and continues after a 30 s countdown. A crash marker that survives a hard reset makes sure a value that froze is **never tested again**.
* **BIOS update guard & WHEA 18/19/46 self-healing (verified end-to-end on Windows PowerShell 5.1):** tuned values belong to one BIOS/AGESA. After a BIOS update (SMU or PM-table version changed) or a changed BIOS Curve Optimizer the logon task applies **nothing** and asks for a re-validation; cold-boot PawnIO retries up to 3× automatically.
* **Newer BIOS versions:** an unverified PM-table version is read in a plausibility-checked compatibility mode (temperatures, power, clocks). Power-limit writes still require a verified layout.
* **Export report:** one ZIP with every log (logs are archived, never overwritten), the result, crash-guard data and a consistency check.
* `--test-resume` dry run: tests the logon task + countdown on **any** PC (no Ryzen 9000 needed, nothing is tuned).

---

## Why this tool

[CoreCycler](https://github.com/sp00n/CoreCycler) is the reference for long manual per-core testing and has an automatic CO mode as well. This tool aims at a different user: **one click, no config file, and safe defaults.**

* **BIOS-safe by default** – validates what you already run every day; the edge search is opt-in.
* **Curve Optimizer and PBO limits together** – PPT/TDC/EDC optimized for gaming, efficiency or quiet operation (on verified PM-table layouts).
* **Freeze-proof bookkeeping** – a crash marker that survives a hard reset, every probe result saved immediately, auto-resume with a visible countdown, and a consistency check that compares frozen logs with what the crash guard learned.
* **Daily use with self-healing** – values applied at logon and after sleep with crash canary, WHEA attribution per core and the BIOS update guard.
* **Shareable evidence** – `Export report` creates one ZIP with everything needed to judge a run.

---

## How each CPU model is verified (Remote Silicon Verification)

Because this tool writes directly to AMD's SMU mailbox, **no Ryzen 9000 SKU is ever enabled "blind"**. Every model goes through a strict 4-stage remote verification process with a community hardware volunteer before unlock:

1. **Stage 0 – BIOS Ground-Truth Fingerprint:** Volunteer shares current BIOS PBO/CO settings (kept active as an exact oracle).
2. **Stage 1 – 100 % Read-Only Probe (`probe/zen5_probe.cpp`, ~6 s):** Contains zero write code; proves the exact CCD/core mask via read-only `0xD5` (`GetDldoPsmMargin`) against the BIOS fingerprint and decodes the BIOS PM-table layout via an idle-vs-load float diff. *(On 9950X this proved `(ccd << 28) | (local << 20)` 16/16 and caught that `(ccd << 24)` silently mirrors CCD0 onto CCD1.)*
3. **Stage 2 – Crash-Safe Reversible Write Test (`alpha_test/`, ~10 s):** Moves CO **+1 safer** (higher voltage) on CCD0 and CCD1, verifies single-core isolation via `0xD5`, lowers PPT/TDC/EDC by `5 W / 5 A`, verifies in the live PM table, restores exact original values, and runs the first native Zen 5 AVX-512 smoke test.
4. **Stage 3 – Staged Full Run (`Quick_Check.bat` → Step A 10-min check → Step B full run):** Validates real-world edge search, crash-guard resume, and daily logon/resume self-healing.

Want to help unlock **9950X3D, 9800X3D, 9900X, 9700X, or 9600X**? Open a GitLab Work Item – Stage 1 takes 6 seconds and is provably read-only.

---

## What it does

**Default – BIOS-safe:** takes your own BIOS Curve Optimizer values, validates every core with the full mixed sequence (boost, C-states, AVX-512/AI, Prime95, y-cruncher) and relaxes a core by +1 only if it fails. Never deeper than your BIOS, power limits untouched, about 1–1.5 h.

**Opt-in – edge search:**

1. **Measures every core's real Curve Optimizer edge** – CCD0 and CCD1 independently, no prediction from CPPC rank.
2. **Keeps a margin** above each measured edge (Standard: +2, +1 extra on the two highest-boost cores per CCD).
3. **Validates every core at its final value** with a long mixed sequence – the step most "auto-CO" tools skip.
4. **Optimizes PPT/TDC/EDC** for your goal (Max Gaming / Balanced / Quiet & cool).
5. **Applies the result** silently at logon and after sleep (SMU values are volatile) – or you enter them in BIOS from `BIOS_Manuelle_Werte.txt`.

| Preset | Margin above measured edge | Validation per core | Typical runtime (16 cores) |
|---|---|---|---|
| **BIOS-safe** (default) | no search – target = your BIOS CO | 1 full round (~4 min) + all-core soak | ~1–1.5 h |
| **Safest** | +3 (+1 on top-boost cores) | 2 full rounds (~6 min each) | ~5 h – ideal overnight |
| **Standard** | +2 (+1 on top-boost cores) | deep edge test on all cores + 1 full round (~4 min) + all-core soak | ~2 h 20 min |
| **Maximum** | +1 | 1 full round (~4 min) + all-core soak | ~2 h 10 min |

Maximum measures exactly as deep as Standard; it only keeps a smaller margin. Use Standard for 24/7 systems. Edge-search runtimes exclude reboots after freezes.

---

## How the tuning works (SmartEngine 1.1.5)

| Phase | What happens |
|---|---|
| 1 Baseline | Backs up BIOS CO + limits, sets CO 0, checks SMU write/readback, measures a 32-thread baseline. |
| 2 Profiling | Reads AMD CPPC ranks and each core's effective clock at CO 0 (reference for the clock-stretching guard). |
| 3 Edge search (opt-in) | Per core: start from a safe value (−10), probe with a fast y-cruncher + `zen5_stress` check in steps of −5 / −4 / −3; **past −20 and past the core's own BIOS value only in steps of 2 with 20 s y-cruncher** → 1-step bisection → **deep edge test at the found edge** (C-state transients, AI/AVX-512, y-cruncher, then Prime95). After a fast failure the back-off is refined by bisection, never at failed value +1. Every probe result is saved immediately. A-B-A guard detects silent clock stretching. BIOS-safe skips this phase. |
| 4 Power | Measures several PPT/TDC/EDC steps and picks the goal's optimum; EDC headroom check with an 8-thread CCD0 gaming load. Skipped automatically if the BIOS's PM-table layout is unverified. |
| 5 Validation | Every core runs at its **final** value: boost trap → SHA-3 Keccak → C-state transients → full mix → AI-GEMM → y-cruncher (`BKT/BBP/SFTv4/N63/VT3`) → Prime95 SSE. Any error/WHEA → back off 1 step, the core must then pass **twice in a row** and gets +1 extra margin. Then all-core AVX-512 soak, cross-CCD core hopping and cold-boost transients. |

If tuning is stopped, fails or crashes, the exact pre-tuning BIOS values are restored (or are active anyway after a reboot).

**Hard locks during the edge search are expected** – on Zen 5 a core often freezes on the first value past its limit, before any bit error is visible (field data: ~0.6 freezes per core). That is harmless: press reset and log in. The tuner reopens by itself and **continues where it stopped** (baseline, every probe/bisect result, power result, validated cores; max. 48 h). The crash guard keeps that core at least **5 steps** (8 after a repeated lock) away from the value that froze. If you want zero extra freeze risk, use BIOS-safe.

**BIOS Curve Shaper:** set it to **Auto** before tuning. Its offsets add on top of the measured CO values; the result is only valid with the BIOS settings that were active during tuning.

---

## Built-in stress engine `zen5_stress.exe` (engine 2.3)

| Pattern | Purpose |
|---|---|
| `boost_trap` | light integer + FP chain at maximum single-core boost – where CO fails first |
| `sse_fft` | 256–4096-point FP64 FFT sweep (L1D/L2 working sets) |
| `avx512_fma` | **12 independent ZMM FMA chains** – saturates both Zen 5 FMA pipes (max per-core current) |
| `ai_gemm` | 6×16 FP64 register-blocked GEMM (12 ZMM accumulators) + AVX-512 VNNI INT8 dot products |
| `avx2_fma` | 10-chain AVX2/FMA3 fallback |
| `transients` / `core_hop` | 1–165 ms sleeps (deep C-states) followed by boost/vector spikes, also hopping CCD0 ↔ CCD1 |
| `l3_cache` | strided read-modify-write over up to 16 MB with exact restore |
| `resonance` | AVX-512 on/off bursts at 5–250 Hz |
| `bigmul_int` | 128-bit carry-chain multiplication at Fmax (BKT-inspired) |
| `vt3_stream` | 16 MB L2/L3 streaming with AVX-512/AVX2 FMA, cross-lane permutes and readback verify (VT3-inspired) |
| `sha3_keccak` | **NIST Keccak-f[1600] (8-way AVX-512 `vprolq`/`vpternlogq`)** at peak single-core boost – premier CO error catcher |
| `quick` / `full` | rotating mixes in 100 ms time slices (~95 % load) – used for the edge search |

**How errors are detected:**

* **Error-preserving kernels:** every FP kernel is a near-identity map (+x then −x) and folds every step's accumulator bits into a 64-bit checksum. One wrong result anywhere changes the final hash.
* **Cross-core reference:** expected hashes are computed 3× (TMR) on a *different* core (default: the opposite CCD) before the load starts.
* **Proof (`tests/kernel_check.cpp`):** single-bit fault injection at random steps/bits – every kernel incl. `sha3_keccak`, `bigmul_int` and `vt3_stream` detects **100 %**; the v0.2 kernel detected 3.2 %. AVX-512 throughput is 2.5× v0.2 on the test machine.

`gops` in the output is a relative throughput index for A-B comparisons on the same PC, **not** FLOPS.

Optional, strongly recommended (1-click download in the app): **Prime95** (single-core 4–21K SSE small FFT, the classic CoreCycler test) and **y-cruncher** (native Zen 5 binary `24-ZN5 ~ Komari`, BKT/BBP/SFTv4/N63/VT3). Both run **completely hidden** (no window, no tray icon); their live progress appears only in the app's technical log. A tool/config problem is reported as skipped, never as a CPU error. Without them the engine substitutes its own SSE-FFT / AVX-512 patterns for the same time.

---

## Safety nets

* **Hard clamps in the bridge:** CO ∈ [−50, 0] (never positive/overvolt), PPT ≤ 260 W, TDC ≤ 200 A, EDC ≤ 260 A. Writes only on Family 1Ah Model 44h with model `9950X` and 16 cores.
* **Volatile by design:** every value lives in the SMU's RAM – a reboot always returns to your BIOS values.
* **Every CO write is read back** via SMU `0xD5`. **Every PPT/TDC/EDC write is read back** via the PM table.
* **PM-table version gate:** limits are only written on verified layouts (`0x00620205`). A newer, unverified version is read for telemetry only if every value at the known offsets passes a plausibility check (`zen5_pm_compat.h`, tested against shifted and random tables in `tests/pm_compat_check.cpp`); otherwise the tuner runs **CO-only**. Power limits are never touched on an unverified layout.
* **Crash guard + resume (`cpu_inflight.json` + `cpu_profile.json`):** a fixed-size marker is overwritten in place and fsynced **before** each CO value reaches the SMU (no rename that a hard reset could lose). After a freeze the next start learns that core's ceiling (crashed value +5, +8 on a repeat) and continues. An unattributable all-core hang backs off all cores by +1; a freeze between two test steps is counted but blames no core.
* **Logon/resume task (`apply_sweetspot.ps1`):**
  * crash canary – a crash within 20 s of applying → nothing applied this boot, all cores +1;
  * WHEA 18/19 since last apply → the exact core +2;
  * unexpected shutdown (Kernel-Power 41) without WHEA → all cores +1;
  * after 3 field back-offs the task disables itself and asks for re-validation;
  * **BIOS update guard:** SMU firmware, PM-table version or BIOS CO changed since tuning → nothing is applied, the app explains why and offers BIOS-safe. Log: `apply_log.txt`.
* **Restore:** "Restore starting BIOS CO & limits" (exact snapshot) or "Back to factory" (CO 0, 230/160/225, removes every task).

---

## Quick start

1. Extract the ZIP to a folder without special characters (e.g. `C:\Tools\Ryzen9000Tuner`).
2. Run `Start_Tuner.bat` (asks for Administrator).
3. First start: **Stress Pack & PawnIO → Set up** (PawnIO + RyzenSMU.bin, Prime95, y-cruncher – official sources).
4. Optional but recommended: `Quick_Check.bat` (~30-second engine + bridge check, changes nothing → `quick_check_report.txt`).
5. Pick goal + preset → **Start** (BIOS-safe is preselected). Don't use the PC while it runs.
6. Afterwards: `zen5_tuning_report.json` (shareable result), `BIOS_Manuelle_Werte.txt`, `tuner_debug.log` (older runs in `logs\`). For bug reports: **Export report**.

Tester instructions: see [TESTER_GUIDE.md](TESTER_GUIDE.md).

---

## Building & verifying

| Script | Purpose |
|---|---|
| `verify.ps1` | Python syntax, offline 9950X simulation, kernel fault injection (if g++ exists) |
| `Build_Engines.bat` | Rebuild `zen5_smu_bridge.exe` / `zen5_stress.exe` (MinGW-w64 g++ ≥ 12, `windres` for version info + manifest) + kernel self-test + PM-table compatibility test |
| `Build_Windows.bat` | Verify → engines → PyInstaller one-folder EXE → tester ZIP + SHA256 in `release\` (the only place that packages) |
| `Publish_GitLab.bat` | Rebuilds if anything is out of date, pushes the public source tree to GitLab, opens the release page plus `RELEASE_NOTES_<ver>.md` (RDNA-style template: download link first, `<add VirusTotal link>` / `<paste release/SHA256SUMS_<ver>.txt>` placeholders) and `release\SHA256SUMS_<ver>.txt` in Notepad |
| `Quick_Check.bat` | Tester step A: version, self-test, AVX-512 on core 0 + 8, bridge `--info` → `quick_check_report.txt` |
| `python tests/test_engine.py` | Engine unit checks (crash marker, guard +5/+8, resume, search state, BIOS-safe, auto-resume task, log archive, report, BIOS update guard) – part of the build gate |
| `python tests/run_sim.py` | Offline simulation (hidden per-core edges, stochastic failures, field-calibrated hang model, lost writes, crash guard, resume) |
| `.gitlab-ci.yml` | Same build on GitLab's Windows runner (manual start) – basis for code signing, see [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md) |
| `python tests/test_stress_pack.py` | Prime95 / y-cruncher runner judging + live log with fake tools (Linux/macOS) |

Simulation result (SmartEngine 1.1.4, 30 silicon samples × 16 cores per preset, field-calibrated hang model from real 9950X logs): **0/480 cores below their true edge in all 4 presets**; freezes per edge-search run 13.9 → 9.9 vs. v1.1.3, repeated walls after a reboot 14 → 0. BIOS-safe adds no freeze risk beyond your BIOS values.

---

## Antivirus note

The binaries are not code-signed yet (SignPath Foundation application in preparation, see [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md)). No telemetry – see [PRIVACY.md](PRIVACY.md). Generic heuristics can occasionally flag unsigned hardware tools that talk to a kernel driver (v1.1.1 build: 1/63 on VirusTotal, Kaspersky cloud heuristic only, on `zen5_smu_bridge.exe`; fixed by adding version info + manifest and removing dynamic API resolution). Every release lists SHA-256 checksums and a VirusTotal link; the full source is public, and every binary can be rebuilt with `Build_Windows.bat`.

## Project files

`app_ui.py` (UI) · `autotuner.py` (hardware controller, logon task, reports) · `smart_engine.py` (tuning logic) · `stress_pack.py` (PawnIO / Prime95 / y-cruncher) · `preflight.py` · `i18n*.py` · `zen5_smu_bridge.cpp` · `zen5_pm_compat.h` · `zen5_stress.cpp` · `probe/` (read-only hardware probe) · `alpha_test/` (write-verify test v0.2) · `tests/` · `TESTER_GUIDE.md` (for testers) · `docs/` (release notes, Reddit posts/replies, testers – local only) · `zen5_tuner_llm_kontextdatei.md` (full technical context).
