# Ryzen 9000 Sweet-Spot Tuner v1.1.3-alpha

**Download:** `<add download link>`

### Field-Driven Hard-Lock Fix (28 Real 9950X Logs): y-cruncher Probe in Edge Search, Reordered Prime95 & `zen5_stress 2.2.0`
- **Root Cause Found in Real 9950X Field Runs (`v1.1.0` / `v1.1.2-alpha`):**
  - The internal `quick` probe (`zen5_stress 2.1.1`) only touched 32–64 KB (L1D/L2-resident), so cores with a real wall around `-26` or `-32` marched all the way down to `-50` before `deep_edge` ran.
  - `deep_edge` then launched **Prime95 SSE before y-cruncher** at 15–24 points past the wall, causing hard locks, while `y-cruncher` caught the same instability cleanly in 1–5 s (`0xC0000005` / `ConvolutionFailedException`).
  - Linear CPPC interpolation also started some Silver cores below their true wall (Zen 5 per-core margins vary independently: e.g. `C4 = -50` right next to `C5 = -26`), and `+3` Crash Guard steps created multi-reboot staircases.
- **Fast `y-cruncher` Probe Directly in Step 1 & 2 (`smart_engine.py 1.1.3`, `stress_pack.py`):**
  - When `y-cruncher` is installed, every probe and bisection step runs a fast 12–15 s `BKT/VT3/SFTv4` burst right after `zen5_stress`. Real CO walls are caught cleanly in seconds **before** the search ever approaches hard-lock depths.
  - **Order reversed (`y-cruncher` BEFORE `Prime95`):** Both `deep_edge` and Phase 5 validation now run `y-cruncher` first so `Prime95` only touches CO values that already passed `y-cruncher`.
  - **Safe top-down start (`-10` / max `-15`) & escalating Crash Guard (`+5` first lock, `+8` repeat lock, `+5` on instant `< 8 s` y-cruncher AV):** No core jumps blind into a freeze zone.
  - **Simulation (field-calibrated 9950X model):** Hard locks drop by **−78 %** (`11.8 → 2.6` avg, down to `0` locks); **0/128** unsafe cores across all presets (`Standard` & `Safest`: **0** Phase-5 validation back-offs).
- **Stronger Built-In Stress Engine (`zen5_stress.exe 2.2.0`):**
  - Added two error-preserving kernels modeled after what broke real Zen 5 silicon: **`bigmul_int`** (64×64→128-bit limb multiplication + carry chains at Fmax boost, BKT-inspired) and **`vt3_stream`** (16 MB L2/L3-thrashing AVX-512/AVX2 streaming FMA + cross-lane permute + readback verify, VT3-inspired), both active in `quick` and `full`. Verified 100.0 % (45/45) fault detection.
- **Crash-Safe Logging & Faster Resume (`autotuner.py`, `smart_engine.py`):**
  - Every log line is flushed + `os.fsync()`'d (no more NUL-byte truncated `tuner_debug.log` files after a hard lock), every `[PROBE]`/`[BISECT]` CO step is logged live, and Phase-2 reference clocks are cached on resume.
- **Scope:** AMD Ryzen 9 9950X (non-X3D) only. Before running `v1.1.3-alpha`, extract over your tuner folder, **delete `cpu_profile.json`** (clears old crash ceilings), keep BIOS Curve Shaper = Auto, and run **Balanced + Standard**.

### Checksums & VirusTotal
- **VirusTotal:** `<add VirusTotal link>`
- **SHA-256:** `<paste release/SHA256SUMS_v1.1.3-alpha.txt>`
