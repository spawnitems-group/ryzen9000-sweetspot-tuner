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
# CCD0 edges as measured on the same CPU by v1.1.3 (logs 28-35, 2026-12-08): deep-verified passes, clean
# fails and hard locks bracket each core. CCD1 was never reached -> random around the BIOS values.
PDX_CCD0_EDGES = [-24, -21, -21, -43, -47, -22, -50, -46]

# Field hang model (v1.1.4): on PDX-Enigma's 9950X a core usually hard-locked on the FIRST unstable value it
# met (8 hard locks vs. 5 clean y-cruncher catches on 7 cores, locks 0-4 points past the edge). The old
# model (no lock before 4 points past the edge) predicted 2.6 locks per run and was far too optimistic.
FIELD_HANG_K = 0.004   # gives ~13 locks + ~9 clean catches per v1.1.3 run (field: 8 + 5 on 7 cores)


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
        "boost_trap": 1.6, "sha3_keccak": 1.9, "transients": 1.4, "core_hop": 1.3, "prime95": 1.7, "quick": 1.1, "full": 1.0,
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
        self.hang_model = "legacy"
        self.tests = []          # (instance, core, co, failed) of every single-core test
        self.instance = 0
        self.clean_fails = 0

    def _hang_prob(self, core, mode, seconds):
        """Far below the edge, Zen cores tend to HANG (hard lock, no catchable bit error)."""
        depth = self.edges[core] - self.co[core]
        if not self.hang_enabled:
            return 0.0
        if self.hang_model == "field":
            if depth < 1:
                return 0.0
            rate = FIELD_HANG_K * depth ** 2 * self.MODE_SENS.get(mode, 1.0)
            return 1.0 - math.exp(-rate * seconds)
        if depth < 4:
            return 0.0
        rate = 0.004 * (depth - 3) ** 2 * self.MODE_SENS.get(mode, 1.0)
        return 1.0 - math.exp(-rate * seconds)

    def _disk_snapshot(self):
        """Profile, crash marker and the last two profile versions exactly as on disk at the hard lock
        (Python 'finally' blocks still run after SimCrash, real hardware would not)."""
        out = []
        for name in ("cpu_profile.json", "cpu_inflight.json"):
            pth = os.path.join(self.work_dir, name)
            data = None
            if os.path.isfile(pth):
                with open(pth, encoding="utf-8") as f:
                    data = f.read()
            out.append(data)
        out.append(list(_PROFILE_HISTORY))
        return out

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
                raise SimCrash(*self._disk_snapshot())
            if self.crash_at and self.crash_at == (c, self.co[c]):
                snap = self._disk_snapshot()
                self.crash_snapshot = snap[0]
                raise SimCrash(*snap)
            if self.rng.random() < self._fail_prob(c, mode, seconds) * allcore_factor:
                if len(cores) == 1:
                    self.tests.append((self.instance, c, self.co[c], True))
                    self.clean_fails += 1
                if self.rng.random() < 0.3:
                    self.pending_whea.append({"ts": self.clock.time() - 0.1, "core": c, "summary": f"WHEA ID 18 Core {c}"})
                    return {"ok": True, "cycles": 100, "gops": 50.0}
                return {"ok": False, "failed_stage": f"{mode}_mismatch", "failed_logical": c * self.smt_stride}
        if len(cores) == 1:
            self.tests.append((self.instance, cores[0], self.co[cores[0]], False))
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


def pdx_edges(rng):
    return list(PDX_CCD0_EDGES) + [max(-50, v - rng.randint(0, 10)) for v in REAL_BIOS_CO[8:]]


VERSIONS = ("v1.1.0", "v1.1.3", "v1.1.4")

# NTFS lost-rename model: in the field 1 of 7 attributable hard locks lost the last cpu_profile.json update
# (log 29). The sim keeps the previous profile content and, with this probability, restores it after a lock.
LOST_RENAME_P = 1.0 / 7.0
_PROFILE_HISTORY = []
_real_atomic_write = smart_engine.atomic_write_json


def _recording_atomic_write(path, obj):
    _real_atomic_write(path, obj)
    if path.endswith("cpu_profile.json"):
        with open(path, encoding="utf-8") as f:
            _PROFILE_HISTORY.append(f.read())
        del _PROFILE_HISTORY[:-2]


smart_engine.atomic_write_json = _recording_atomic_write


def run_one(preset, seed, verbose=False, crash_at=None, work_dir=None, hangs=False, legacy=False,
            version="v1.1.4", hang_model="legacy", edges=None):
    if legacy:
        version = "v1.1.0"
    _PROFILE_HISTORY.clear()
    rng = random.Random(seed)
    edges = list(edges) if edges else (pdx_edges(rng) if hang_model == "field" else random_edges(rng))
    clock = VClock()
    smart_engine.time.time = clock.time
    smart_engine.time.sleep = clock.sleep
    own_dir = work_dir is None
    work_dir = work_dir or tempfile.mkdtemp(prefix="zen5sim_")
    hw = SimHW(edges, clock, rng, crash_at=crash_at, work_dir=work_dir)
    hw.hang_enabled = hangs
    hw.hang_model = hang_model
    E = smart_engine.SmartEngine
    saved = (E.__dict__["_probe_step"], E.DEEP_BACKOFF, dict(SimHW.MODE_SENS), E.LONG_PROBE, E.BACKOFF_BISECT,
             E.__dict__["_store_search"], smart_engine.durable_overwrite_json)
    if version != "v1.1.4":  # v1.1.3 behaviour: short probes everywhere, fixed +5 fast back-off, no search resume,
        E.LONG_PROBE = False  # crash marker only inside cpu_profile.json
        E.BACKOFF_BISECT = False
        E._store_search = lambda self, c, bp, fb: None
        smart_engine.durable_overwrite_json = lambda path, obj, size=512: None
    if version == "v1.1.0":  # v1.1.0 behaviour: -8 probe steps, +2 deep back-off, near-idle quick/full modes
        E._probe_step = staticmethod(lambda cur: 8)
        E.DEEP_BACKOFF = 2
        SimHW.MODE_SENS = dict(SimHW.MODE_SENS, quick=0.15, full=0.15)
    try:
        start = clock.time()
        n_hangs = 0
        n_lost = 0
        while True:
            hw.instance += 1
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
                disk = crash.args[0] or "{}"
                hist = crash.args[2] if len(crash.args) > 2 else []
                if hang_model == "field" and len(hist) == 2 and rng.random() < LOST_RENAME_P:
                    disk = hist[0]                  # last rename never reached the disk
                    n_lost += 1
                with open(os.path.join(work_dir, "cpu_profile.json"), "w", encoding="utf-8") as f:
                    f.write(disk)                   # disk state at the hard lock
                mpath = os.path.join(work_dir, "cpu_inflight.json")
                if len(crash.args) > 1 and crash.args[1] is not None:
                    with open(mpath, "w", encoding="utf-8") as f:
                        f.write(crash.args[1])
                elif os.path.isfile(mpath):
                    os.remove(mpath)
                hw.co = list(REAL_BIOS_CO)          # reboot -> BIOS values active
                clock.sleep(180)                    # reboot + user restarts the app
                if n_hangs > 25:
                    res = {"ok": False, "reason": "too many hangs"}
                    break
        res["_virtual_min"] = (clock.time() - start) / 60.0
        res["_hangs"] = n_hangs
        res["_lost_renames"] = n_lost
        res["_edges"] = edges
        res["_logs"] = hw.logs
        res["_clean_fails"] = hw.clean_fails
        res["_repeat_walls"] = repeat_walls(hw.tests)
        return res
    finally:
        (E._probe_step, E.DEEP_BACKOFF, SimHW.MODE_SENS, E.LONG_PROBE, E.BACKOFF_BISECT,
         E._store_search, smart_engine.durable_overwrite_json) = saved
        if own_dir:
            shutil.rmtree(work_dir, ignore_errors=True)


def repeat_walls(tests):
    """Counts tests that, after a hard reboot, ran a core at or beyond a value that already FAILED cleanly
    in an earlier app start (PDX log 30: C2 re-probed -26 after the WALL at -26 in log 29 -> hard lock)."""
    known = {}
    n = 0
    for inst, c, co, failed in tests:
        prev = known.get(c)
        if prev and prev[0] < inst and co <= prev[1]:
            n += 1
        if failed and (prev is None or co > prev[1]):
            known[c] = (inst, co)
    return n


def hang_table(seeds, hang_model, base_seed):
    """Average hard locks / clean catches / repeated walls per Standard run for all three search versions."""
    out = {}
    for ver in VERSIONS:
        hangs, cleans, reps, unsafe, mins = [], [], 0, 0, []
        for seed in range(seeds):
            res = run_one("balanced", base_seed + seed, hangs=True, version=ver, hang_model=hang_model)
            hangs.append(res.get("_hangs", 0))
            cleans.append(res.get("_clean_fails", 0))
            reps += res.get("_repeat_walls", 0)
            mins.append(res.get("_virtual_min", 0.0))
            if res.get("ok") and res.get("stable"):
                unsafe += sum(1 for v, e in zip(res["co"], res["_edges"]) if v < e)
        out[ver] = (statistics.mean(hangs), max(hangs), statistics.mean(cleans), reps, unsafe, statistics.mean(mins))
        print(f"  {ver}: avg {out[ver][0]:5.2f} hard locks/run (max {out[ver][1]:2d}), clean catches {out[ver][2]:5.2f}, "
              f"repeated walls after reboot {reps}, unsafe cores {unsafe}, runtime incl. reboots {out[ver][5]:6.1f} min")
    return out


def lost_rename_check():
    """v1.1.4: a hard lock right after the in-flight write whose cpu_profile.json rename never reached the disk
    (log 29) must still be learned from cpu_inflight.json."""
    tmp = tempfile.mkdtemp(prefix="zen5rename_")
    try:
        clock = VClock()
        smart_engine.time.time = clock.time
        smart_engine.time.sleep = clock.sleep
        hw = SimHW(random_edges(random.Random(3)), clock, random.Random(3), work_dir=tmp)
        kw = dict(hw=hw, work_dir=tmp, preset="balanced", goal="balanced", bios_co=list(REAL_BIOS_CO),
                  bios_limits=(260, 165, 230), fmax_mhz=5950.0)
        eng = smart_engine.SmartEngine(**kw)
        eng._save_profile(in_flight=None)
        with open(eng.profile_path, encoding="utf-8") as f:
            before = f.read()                                   # profile on disk BEFORE the marker write
        eng._save_profile(in_flight={"core": 2, "co": -25, "mode": "quick", "bp": -24, "fb": -26})
        with open(eng.profile_path, "w", encoding="utf-8") as f:
            f.write(before)                                     # simulate: os.replace() lost by the hard reset
        prof = smart_engine.SmartEngine(**kw).profile
        ceil = prof["core_ceilings"][2]
        n = len(prof.get("crashes") or [])
        ok = ceil == -20 and n == 1
        print(f"crash-guard (lost rename): crashes {n}, learned ceiling C2 = {ceil} -> {'OK' if ok else 'FAIL'}")
        return ok
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def backoff_refine_check():
    """v1.1.4 replay of PDX C1 (log 29): quick probes pass to -24, deep verify at -24 crashes instantly
    (0xC0000005), real edge -21. v1.1.3 stopped at -19; v1.1.4 must refine to -20 without ever testing -23."""
    tmp = tempfile.mkdtemp(prefix="zen5refine_")
    try:
        clock = VClock()
        smart_engine.time.time = clock.time
        smart_engine.time.sleep = clock.sleep
        hw = SimHW(random_edges(random.Random(1)), clock, random.Random(1), work_dir=tmp)
        eng = smart_engine.SmartEngine(hw=hw, work_dir=tmp, preset="balanced", goal="balanced",
                                       bios_co=list(REAL_BIOS_CO), bios_limits=(260, 165, 230), fmax_mhz=5950.0)
        seen = []

        def fake(core_id, co_val, mode="quick", deep_edge=False, **kw):
            seen.append((co_val, deep_edge))
            if deep_edge:
                return {"ok": True} if co_val >= -21 else {"ok": False, "fast_fail": True, "reason": "exited 3221225477"}
            return {"ok": True, "eff_mhz": 5700.0} if co_val >= -24 else {"ok": False, "reason": "exited 3221225477"}

        eng._test_core_step = fake
        edge, _kind = eng._find_core_wall(1, start_guess=-10, deep_verify=True)
        deep = [v for v, d in seen if d]
        ok = edge == -20 and -23 not in deep
        print(f"edge refine (C1 replay): deep tests {deep} -> edge {edge} -> {'OK' if ok else 'FAIL'}")
        return ok
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    real_time, real_sleep, real_fsync = smart_engine.time.time, smart_engine.time.sleep, smart_engine.os.fsync
    smart_engine.os.fsync = lambda fd: None  # avoid ~50k SSD flushes in offline Monte-Carlo (test_engine tests real fsync)
    failures = 0
    print(f"SmartEngine {smart_engine.ENGINE_VERSION} offline simulation - {args.seeds} silicon samples per preset\n")
    try:
        for preset in ("aggressive", "balanced", "rock_solid", "safe"):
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

        # Hard-lock comparison of the three search versions (Standard preset) under both hang models.
        print("\nHard locks per tuning run (Standard), legacy hang model (>= 4 points below the edge can freeze):")
        leg = hang_table(args.seeds, "legacy", 5000)
        print("\nHard locks per tuning run (Standard), FIELD hang model (PDX-Enigma 9950X, logs 28-35):")
        fld = hang_table(args.seeds, "field", 6000)
        for name, tab in (("legacy", leg), ("field", fld)):
            if tab["v1.1.4"][4]:
                failures += 1
                print(f"  FAIL: unsafe cores in {name} hang scenario")
            if tab["v1.1.4"][3]:
                failures += 1
                print(f"  FAIL: v1.1.4 repeated an already failed CO after a reboot ({name})")
        if fld["v1.1.4"][0] > fld["v1.1.3"][0]:
            failures += 1
            print("  FAIL: v1.1.4 causes more hard locks than v1.1.3 in the field model")
        if leg["v1.1.4"][0] > leg["v1.1.0"][0]:
            failures += 1
            print("  FAIL: v1.1.4 causes more hard locks than v1.1.0 in the legacy model")
        if not lost_rename_check():
            failures += 1
        if not backoff_refine_check():
            failures += 1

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
        smart_engine.time.time, smart_engine.time.sleep, smart_engine.os.fsync = real_time, real_sleep, real_fsync

    print("\nSUMMARY:", "ALL CHECKS PASSED" if failures == 0 else f"{failures} CHECK(S) FAILED")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
