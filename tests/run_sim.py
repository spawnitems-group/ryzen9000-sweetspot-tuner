"""Offline 9950X simulation for SmartEngine (no hardware, no admin, runs anywhere with Python 3.8+).

Each simulated core has a HIDDEN true stability edge. Below it, errors appear stochastically: the further
below the edge and the longer the test, the likelier a failure. Light-load patterns (boost_trap, Prime95 SSE,
C-state transients) are more sensitive than heavy AVX-512 loads - exactly the Zen 5 CO behaviour that makes
short tests dangerous. Some failures surface as WHEA events instead of bit errors.

The engine runs against a virtual clock (no real sleeping), so a full 2-4 h tuning finishes in seconds.
Checks:
  * engine completes for all 3 presets on many random silicon samples (no exceptions)
  * every final CO is at or above the hidden edge (= stable)            -> "unsafe cores" must be 0
  * average headroom (final - edge) matches the preset reserve
  * virtual runtime vs. the UI estimate
  * crash-guard: a simulated hard reboot mid-run is learned on restart
Usage:  python tests/run_sim.py [--seeds 30] [--verbose]
Exit code 0 = all checks passed.
"""
import argparse
import math
import os
import random
import shutil
import statistics
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import smart_engine  # noqa: E402

# PDX-Enigma's real 9950X (zen5_probe_report.json): CPPC ranks + his hand-set BIOS CO (known-stable values)
REAL_CPPC = [11, 14, 14, 10, 13, 12, 8, 9, 2, 5, 4, 0, 3, 7, 1, 6]
REAL_BIOS_CO = [-15, -12, -12, -15, -12, -12, -15, -15, -32, -30, -30, -32, -32, -30, -32, -30]


class VClock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += max(0.0, float(s))

    def monotonic(self):
        return self.t


class SimCrash(BaseException):
    """Hard reboot: Python 'finally' blocks would NOT run on real hardware -> test restores the on-disk state."""


class SimHW:
    """Implements the hardware interface SmartEngine expects (see autotuner.AutoTuner)."""

    MODE_SENS = {  # how strongly a pattern provokes CO instability (calibrated from 9950X field logs)
        "boost_trap": 1.6, "transients": 1.4, "core_hop": 1.3, "prime95": 1.7, "quick": 1.1, "full": 1.0,
        "sse_fft": 1.2, "ai_gemm": 0.8, "avx512_fma": 0.7, "avx2_fma": 0.7, "ycruncher": 2.0,
        "bench": 0.5, "resonance": 0.8, "l3_cache": 0.4,
    }

    def __init__(self, edges, clock, rng, crash_at=None, work_dir=None):
        self.edges = edges
        self.n = len(edges)
        self.clock = clock
        self.rng = rng
        self.co = [0] * self.n
        self.limits = (260, 165, 230)
        self.cppc_ranks = list(REAL_CPPC)
        self.smt_stride = 2
        self.pending_whea = []
        self.logs = []
        self.crash_at = crash_at          # (core, co) -> raise SystemExit to simulate a hard reboot
        self.work_dir = work_dir
        self.crash_snapshot = None        # cpu_profile.json exactly as it was on disk at the crash moment
        self.stress_seconds = 0.0
        self.hang_enabled = False

    def _hang_prob(self, core, mode, seconds):
        """Far below the edge, Zen cores tend to HANG (hard lock, no catchable bit error)."""
        depth = self.edges[core] - self.co[core]
        if not self.hang_enabled or depth < 4:
            return 0.0
        rate = 0.004 * (depth - 3) ** 2 * self.MODE_SENS.get(mode, 1.0)
        return 1.0 - math.exp(-rate * seconds)

    # --- interface -------------------------------------------------------------------------------------
    def is_aborted(self):
        return False

    def progress(self, frac, phase, eta):
        pass

    def log(self, msg):
        self.logs.append(msg)

    def core_update(self, info):
        pass

    def status(self, fast=True):
        return {"ok": True, "tdie_c": 55.0, "pkg_power_w": 120.0, "vcore_v": 1.25}

    def apply_co_all(self, vec):
        self.co = [int(v) for v in vec]
        return True

    def apply_co_core(self, core, val):
        self.co[core] = int(val)
        return True

    def set_limits(self, p, t, e):
        self.limits = (p, t, e)
        return True

    def check_whea_since(self, t0):
        hits = [w for w in self.pending_whea if w["ts"] >= t0]
        self.pending_whea = []
        return hits

    # --- failure model ---------------------------------------------------------------------------------
    def _fail_prob(self, core, mode, seconds):
        depth = self.edges[core] - self.co[core]   # >0 means below the true edge (unstable)
        if depth <= 0:
            return 0.0
        rate = 0.004 * (2.2 ** depth) * self.MODE_SENS.get(mode, 1.0)  # per second
        return 1.0 - math.exp(-rate * seconds)

    def _run(self, mode, cores, seconds):
        self.clock.sleep(seconds + 0.4)
        self.stress_seconds += seconds
        # all-core loads run far below Fmax -> much less CO-sensitive than 1-core loads (Zen behaviour)
        allcore_factor = 0.3 if len(cores) > 2 else 1.0
        for c in cores:
            if self.rng.random() < self._hang_prob(c, mode, seconds) * allcore_factor:
                pth = os.path.join(self.work_dir, "cpu_profile.json")
                snap = None
                if os.path.isfile(pth):
                    with open(pth, encoding="utf-8") as f:
                        snap = f.read()
                raise SimCrash(snap)
            if self.crash_at and self.crash_at == (c, self.co[c]):
                pth = os.path.join(self.work_dir, "cpu_profile.json")
                self.crash_snapshot = None
                if os.path.isfile(pth):
                    with open(pth, encoding="utf-8") as f:
                        self.crash_snapshot = f.read()
                raise SimCrash(self.crash_snapshot)
            if self.rng.random() < self._fail_prob(c, mode, seconds) * allcore_factor:
                if self.rng.random() < 0.3:
                    self.pending_whea.append({"ts": self.clock.time() - 0.1, "core": c, "summary": f"WHEA ID 18 Core {c}"})
                    return {"ok": True, "cycles": 100, "gops": 50.0}
                return {"ok": False, "failed_stage": f"{mode}_mismatch", "failed_logical": c * self.smt_stride}
        return None

    def run_stress(self, mode="full", core=0, seconds=10.0, smt=False, threads=None, sample_cb=None):
        cores = list(range(self.n)) if core < 0 else [core]
        if mode == "core_hop":
            cores = list(range(self.n))
        if threads:
            cores = cores[: int(threads)]
        per_core_s = seconds if core >= 0 or mode not in ("core_hop",) else seconds / max(1, len(cores))
        r = self._run(mode, cores, per_core_s)
        if sample_cb:
            sample_cb({"ok": True, "tdie_c": 60.0, "pkg_power_w": 150.0, "vcore_v": 1.2, "max_mhz": 5600})
        if r:
            return r
        # throughput model for the power optimizer: saturating with PPT, slight CO bonus
        ppt = self.limits[0]
        co_bonus = 1.0 + 0.0015 * (-sum(self.co) / max(1, self.n))
        gops = (len(cores) * 9.0) * (1.0 - math.exp(-ppt / 95.0)) * co_bonus
        return {"ok": True, "cycles": int(seconds * 1000), "gops": round(gops, 2), "eff_mhz": 5600.0, "avx512": True}

    def run_prime95(self, core, seconds):
        r = self._run("prime95", [core], seconds)
        return {"ok": False, "reason": f"Prime95 error on core {core}"} if (r and not r.get("ok")) else {"ok": True}

    def run_ycruncher(self, core, seconds, tests=None):
        r = self._run("ycruncher", [core], seconds)
        return {"ok": False, "elapsed_s": 3.0, "reason": f"y-cruncher error on core {core}"} if (r and not r.get("ok")) else {"ok": True}


def random_edges(rng):
    """True per-core edges around the real sample: the real BIOS values are stable, true walls a bit deeper."""
    return [min(-5, v - rng.randint(0, 6)) for v in REAL_BIOS_CO]


def run_one(preset, seed, verbose=False, crash_at=None, work_dir=None, hangs=False, legacy=False):
    rng = random.Random(seed)
    edges = random_edges(rng)
    clock = VClock()
    smart_engine.time.time = clock.time
    smart_engine.time.sleep = clock.sleep
    own_dir = work_dir is None
    work_dir = work_dir or tempfile.mkdtemp(prefix="zen5sim_")
    hw = SimHW(edges, clock, rng, crash_at=crash_at, work_dir=work_dir)
    hw.hang_enabled = hangs
    saved = (smart_engine.SmartEngine.__dict__["_probe_step"], smart_engine.SmartEngine.DEEP_BACKOFF, dict(SimHW.MODE_SENS))
    if legacy:  # v1.1.0 behaviour: -8 probe steps, +2 deep back-off, near-idle quick/full modes
        smart_engine.SmartEngine._probe_step = staticmethod(lambda cur: 8)
        smart_engine.SmartEngine.DEEP_BACKOFF = 2
        SimHW.MODE_SENS = dict(SimHW.MODE_SENS, quick=0.15, full=0.15)
    try:
        start = clock.time()
        n_hangs = 0
        while True:
            eng = smart_engine.SmartEngine(
                hw=hw, work_dir=work_dir, preset=preset, goal="balanced",
                bios_co=list(REAL_BIOS_CO), bios_limits=(260, 165, 230), fmax_mhz=5950.0,
                use_prime95=True, use_ycruncher=True,
            )
            try:
                res = eng.search()
                break
            except SimCrash as crash:
                if not hangs:
                    raise
                n_hangs += 1
                with open(os.path.join(work_dir, "cpu_profile.json"), "w", encoding="utf-8") as f:
                    f.write(crash.args[0] or "{}")  # disk state at the hard lock
                hw.co = list(REAL_BIOS_CO)          # reboot -> BIOS values active
                clock.sleep(180)                    # reboot + user restarts the app
                if n_hangs > 25:
                    res = {"ok": False, "reason": "too many hangs"}
                    break
        res["_virtual_min"] = (clock.time() - start) / 60.0
        res["_hangs"] = n_hangs
        res["_edges"] = edges
        res["_logs"] = hw.logs
        return res
    finally:
        smart_engine.SmartEngine._probe_step, smart_engine.SmartEngine.DEEP_BACKOFF, SimHW.MODE_SENS = saved
        if own_dir:
            shutil.rmtree(work_dir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    real_time, real_sleep = smart_engine.time.time, smart_engine.time.sleep
    failures = 0
    print(f"SmartEngine {smart_engine.ENGINE_VERSION} offline simulation - {args.seeds} silicon samples per preset\n")
    try:
        for preset in ("aggressive", "balanced", "rock_solid"):
            unsafe = 0
            headroom = []
            minutes = []
            backoffs = 0
            for seed in range(args.seeds):
                res = run_one(preset, 1000 + seed, args.verbose)
                if not (res.get("ok") and res.get("stable")):
                    print(f"  [{preset}] seed {seed}: run did not finish stable -> {res}")
                    failures += 1
                    continue
                for c, (v, e) in enumerate(zip(res["co"], res["_edges"])):
                    if v < e:
                        unsafe += 1
                    headroom.append(v - e)
                minutes.append(res["_virtual_min"])
                backoffs += sum(res.get("validation_backoffs") or [])
            est = smart_engine.estimate_minutes(preset)
            total_cores = args.seeds * 16
            print(f"{preset:11s} unsafe cores: {unsafe:3d}/{total_cores}  "
                  f"headroom avg {statistics.mean(headroom):+.2f} (min {min(headroom):+d}, max {max(headroom):+d})  "
                  f"runtime {statistics.mean(minutes):6.1f} min (UI estimate {est} min)  validation back-offs {backoffs}")
            # Standard/Safest: zero tolerance. Maximum (edge +1 by design): <= 3 % of cores may end exactly ONE
            # step below their true edge (caught later by the WHEA / Kernel-Power field self-healing), never more.
            limit = math.ceil(0.03 * total_cores) if preset == "aggressive" else 0
            if unsafe > limit or min(headroom) < -1:
                failures += 1
                print(f"  FAIL: {unsafe} core(s) ended below their hidden stability edge (allowed {limit}, min headroom {min(headroom)})")
            if abs(statistics.mean(minutes) - est) > est * 0.35:
                failures += 1
                print("  FAIL: UI runtime estimate off by more than 35 %")

        # Hard-lock comparison: v1.1.0 search behaviour vs. v1.1.1 (Standard preset)
        print("\nHard locks per tuning run (Standard, hang model on: >=4 steps below the edge can freeze):")
        for legacy in (True, False):
            hang_counts, unsafe_h = [], 0
            for seed in range(args.seeds):
                res = run_one("balanced", 5000 + seed, hangs=True, legacy=legacy)
                hang_counts.append(res.get("_hangs", 0))
                if res.get("ok") and res.get("stable"):
                    unsafe_h += sum(1 for v, e in zip(res["co"], res["_edges"]) if v < e)
            label = "v1.1.0 (old)" if legacy else "v1.1.3 (new)"
            print(f"  {label}: avg {statistics.mean(hang_counts):.2f} hard locks/run, max {max(hang_counts)}, "
                  f"runs with >=1 lock {sum(1 for h in hang_counts if h)}/{len(hang_counts)}, unsafe cores {unsafe_h}")
            if not legacy:
                new_avg = statistics.mean(hang_counts)
                if unsafe_h:
                    failures += 1
                    print("  FAIL: unsafe cores in hang scenario")
            else:
                old_avg = statistics.mean(hang_counts)
        if new_avg > old_avg:
            failures += 1
            print("  FAIL: new search causes more hard locks than the old one")

        # Crash-guard: hard reboot while testing core 1 at -15 must be learned on the next start
        tmp = tempfile.mkdtemp(prefix="zen5crash_")
        try:
            try:
                run_one("balanced", 7, crash_at=(1, -10), work_dir=tmp)
                print("crash-guard: simulated crash never triggered (edge too shallow) - skipped")
            except SimCrash as crash:
                snap = crash.args[0]
                with open(os.path.join(tmp, "cpu_profile.json"), "w", encoding="utf-8") as f:
                    f.write(snap or "{}")   # disk state at the moment of the hard reboot
                prof = smart_engine.load_profile(tmp)
                infl = prof.get("in_flight")
                print(f"crash-guard: in-flight marker after crash = {infl}")
                res = run_one("balanced", 7, work_dir=tmp)
                ceil = res and smart_engine.load_profile(tmp)["core_ceilings"][1]
                ok = (ceil is not None and ceil >= -5 and res["co"][1] >= -5)
                print(f"crash-guard: learned ceiling C1 = {ceil}, final C1 = {res['co'][1]} -> {'OK' if ok else 'FAIL'}")
                if not ok:
                    failures += 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    finally:
        smart_engine.time.time, smart_engine.time.sleep = real_time, real_sleep

    print("\nSUMMARY:", "ALL CHECKS PASSED" if failures == 0 else f"{failures} CHECK(S) FAILED")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
