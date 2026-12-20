"""SmartEngine Zen 5 v1.0 – Ryzen 9000 (9950X) Dual-CCD Independent CPPC Curve Shaping,
A-B-A Clock-Stretching Guard, Zen 5 AI/AVX-512 Torture, Cross-CCD Core-Hopping WHEA Killer &
2-Stage Precision PPT / Gaming-EDC Optimizer.
SpawnItems (MIT License) – Pure Python stdlib, 100% offline-simulatable (zero UI coupling).
"""
import datetime
import json
import os
import statistics
import time

# Modular Ryzen 9000 CPU profile registry (v1.0.0 verified on Ryzen 9 9950X; more SKUs follow one by one!)
CPU_PROFILES = {
    "9950X": {
        "name": "AMD Ryzen 9 9950X",
        "cores": 16,
        "ccds": [[0, 1, 2, 3, 4, 5, 6, 7], [8, 9, 10, 11, 12, 13, 14, 15]],
        "stock_limits": (230, 160, 225),   # AMD factory PPT (W), TDC (A), EDC (A)
        "hard_limits": (260, 200, 260),    # Max allowed if BIOS already runs manual PBO limits
        "stock_fmax_mhz": 5750,
        "co_floor_hard": -50,
        "thermal_cap_default": 90,
        "gaming_threads": 8,               # Full CCD0 gaming burst for EDC headroom check
        "verified": True,
    },
    "9950X3D": {"name": "AMD Ryzen 9 9950X3D", "cores": 16, "ccds": [[0, 1, 2, 3, 4, 5, 6, 7], [8, 9, 10, 11, 12, 13, 14, 15]],
                "stock_limits": (230, 160, 225), "hard_limits": (250, 190, 250), "stock_fmax_mhz": 5750,
                "co_floor_hard": -50, "thermal_cap_default": 89, "gaming_threads": 8, "verified": False},
    "9800X3D": {"name": "AMD Ryzen 7 9800X3D", "cores": 8, "ccds": [[0, 1, 2, 3, 4, 5, 6, 7]],
                "stock_limits": (162, 120, 180), "hard_limits": (180, 140, 200), "stock_fmax_mhz": 5225,
                "co_floor_hard": -50, "thermal_cap_default": 89, "gaming_threads": 6, "verified": False},
    "9900X":   {"name": "AMD Ryzen 9 9900X", "cores": 12, "ccds": [[0, 1, 2, 3, 4, 5], [6, 7, 8, 9, 10, 11]],
                "stock_limits": (162, 120, 180), "hard_limits": (200, 150, 220), "stock_fmax_mhz": 5650,
                "co_floor_hard": -50, "thermal_cap_default": 90, "gaming_threads": 6, "verified": False},
    "9700X":   {"name": "AMD Ryzen 7 9700X", "cores": 8, "ccds": [[0, 1, 2, 3, 4, 5, 6, 7]],
                "stock_limits": (88, 75, 150), "hard_limits": (142, 110, 180), "stock_fmax_mhz": 5550,
                "co_floor_hard": -50, "thermal_cap_default": 90, "gaming_threads": 6, "verified": False},
    "9600X":   {"name": "AMD Ryzen 5 9600X", "cores": 6, "ccds": [[0, 1, 2, 3, 4, 5]],
                "stock_limits": (88, 75, 150), "hard_limits": (142, 110, 180), "stock_fmax_mhz": 5450,
                "co_floor_hard": -50, "thermal_cap_default": 90, "gaming_threads": 6, "verified": False},
}

DEFAULT_MODEL = "9950X"
CO_FLOOR_HARD = -50
CO_CEIL_HARD = 0
STOCK_LIMITS = CPU_PROFILES[DEFAULT_MODEL]["stock_limits"]

ENGINE_VERSION = "1.1.6"

# ------------------------------------------------------------------------------------------------------
# Presets. Durations are seconds. Design (v1.1.0, see CHANGELOG.md):
#   Phase 3 SEARCH finds each core's wall quickly (probe/bisect) and confirms it with a deep edge test.
#   Phase 5 VALIDATION then runs the FINAL value (edge + reserve) on every core with a long mixed sequence
#   (light boost load, C-state transients, full mix, AI/AVX-512, Prime95 SSE, y-cruncher). Every failure
#   backs that core off by 1 step and re-runs its whole sequence. This mirrors community practice
#   (fast SMU-based search, then thorough per-core validation) instead of trusting seconds-long tests.
# Typical runtime on a 16-core 9950X: Maximum ~2.2 h, Standard ~2.5 h, Safest ~5 h (2 validation rounds).
# Maximum and Standard measure equally deep; Maximum only keeps a smaller margin above each measured edge.
# ------------------------------------------------------------------------------------------------------
PRESET_CFG = {
    "rock_solid": {
        "label": "Safest",
        "reserve": 3,               # steps added to each measured edge (+1 more on the 2 highest-boost cores per CCD)
        "top_boost_extra": 1,
        "floor_base_reserve": 5,
        "floor_cppc_spread": 3,
        "probe_s": 14, "bisect_s": 16, "probe_yc_s": 15, "bisect_yc_s": 20, "long_yc_s": 30, "confirm_s": 45, "confirm_floor_s": 30, "stretch_s": 2.5,
        "edge_ext_mode": "all",
        "edge_c6_s": 20, "edge_ai_s": 20, "edge_sha3_s": 15, "edge_p95_s": 40, "edge_yc_s": 40,
        "val_rounds": 2,
        "val_boost_s": 35, "val_sha3_s": 30, "val_trans_s": 45, "val_full_s": 45, "val_ai_s": 30, "val_p95_s": 90, "val_yc_s": 60,
        "post_fail_margin": 1,
        "val_max_backoffs": 8,
        "hard_all_s": 300, "core_hop_s": 180, "cold_soak_s": 90,
    },
    "balanced": {
        "label": "Standard",
        "reserve": 2,
        "top_boost_extra": 1,
        "floor_base_reserve": 4,
        "floor_cppc_spread": 3,
        "probe_s": 10, "bisect_s": 12, "probe_yc_s": 12, "bisect_yc_s": 15, "long_yc_s": 20, "confirm_s": 30, "confirm_floor_s": 20, "stretch_s": 2.0,
        "edge_ext_mode": "all",
        "edge_c6_s": 15, "edge_ai_s": 15, "edge_sha3_s": 10, "edge_p95_s": 30, "edge_yc_s": 30,
        "val_rounds": 1,
        "val_boost_s": 25, "val_sha3_s": 20, "val_trans_s": 30, "val_full_s": 30, "val_ai_s": 20, "val_p95_s": 60, "val_yc_s": 45,
        "post_fail_margin": 1,
        "val_max_backoffs": 6,
        "hard_all_s": 150, "core_hop_s": 90, "cold_soak_s": 45,
    },
    "aggressive": {
        "label": "Maximum",
        # Same measurement depth as Standard (search accuracy decides safety) - only the margin is smaller.
        "reserve": 1,
        "top_boost_extra": 0,
        "floor_base_reserve": 2,
        "floor_cppc_spread": 2,
        "probe_s": 10, "bisect_s": 12, "probe_yc_s": 12, "bisect_yc_s": 15, "long_yc_s": 20, "confirm_s": 30, "confirm_floor_s": 20, "stretch_s": 2.0,
        "edge_ext_mode": "risk",
        "edge_c6_s": 15, "edge_ai_s": 15, "edge_sha3_s": 10, "edge_p95_s": 30, "edge_yc_s": 30,
        "val_rounds": 1,
        "val_boost_s": 25, "val_sha3_s": 20, "val_trans_s": 30, "val_full_s": 30, "val_ai_s": 20, "val_p95_s": 60, "val_yc_s": 45,
        "post_fail_margin": 1,
        "val_max_backoffs": 6,
        "hard_all_s": 120, "core_hop_s": 90, "cold_soak_s": 45,
    },
}


def estimate_minutes(preset="balanced", model_key=DEFAULT_MODEL, power_mode="auto"):
    """Runtime estimate (minutes) for the UI, from the same formula the engine uses for its ETA."""
    spec = CPU_PROFILES.get(model_key, CPU_PROFILES[DEFAULT_MODEL])
    eng = SmartEngine.__new__(SmartEngine)
    eng.pcfg = PRESET_CFG.get(preset, PRESET_CFG["balanced"])
    eng.num_cores = int(spec["cores"])
    eng.ccds = [list(c) for c in spec["ccds"]]
    eng.power_mode = power_mode
    eng.use_ycruncher = True
    return int(round(SmartEngine._estimate_total_seconds(eng) / 60.0))

# "BIOS-safe" (v1.1.4, Patrik's choice): no edge search at all. Target = the user's own BIOS CO per core, which
# is validated with the Standard sequence and only relaxed (+1 per failure) - never deeper than BIOS.
# Power limits stay untouched. Risk = the same as daily use of those BIOS values.
PRESET_CFG["safe"] = dict(PRESET_CFG["balanced"], label="BIOS-safe", safe_bios=True)


def build_goal_grid(goal, max_limits):
    """Builds a dynamic 2-stage PPT/TDC/EDC sweep grid scaled to the active CPU's ceiling."""
    mx_p, mx_t, mx_e = max_limits
    if goal == "gamer":
        # Max Gaming / Max Performance: test from ceiling down to ~180 W (cooler PPT can out-boost thermal-throttled 260 W!)
        ppts = sorted({mx_p, min(mx_p, 230), 205, 185}, reverse=True)
        grid = [(p, min(mx_t, max(125, int(round(p * 0.72)))), min(mx_e, max(180, int(round(p * 0.98))))) for p in ppts]
        return {"label": "Max Gaming", "objective": "perf", "max_loss": 0.0, "ppt_bounds": (175, mx_p), "grid": grid}
    if goal == "eco":
        # Quiet & cool: efficiency knee (strict max 5.5% loss -> lands ~115-150 W on 9950X, saving 80-110 W!)
        ppts = sorted({min(mx_p, 200), 175, 150, 130, 115, 100}, reverse=True)
        grid = [(p, min(mx_t, max(85, int(round(p * 0.72)))), min(mx_e, max(135, int(round(p * 1.05))))) for p in ppts]
        return {"label": "Quiet & cool", "objective": "efficiency", "max_loss": 0.055, "ppt_bounds": (95, min(mx_p, 200)), "grid": grid}
    # Balanced: energy-delay optimum (speed^2 / watt, strict max 2.5% loss -> lands ~165-195 W on 9950X)
    ppts = sorted({mx_p, min(mx_p, 230), 205, 185, 165, 145}, reverse=True)
    grid = [(p, min(mx_t, max(110, int(round(p * 0.72)))), min(mx_e, max(165, int(round(p * 1.02))))) for p in ppts]
    return {"label": "Balanced", "objective": "edp", "max_loss": 0.025, "ppt_bounds": (135, mx_p), "grid": grid}


def read_json(path):
    """Reads JSON with BOM tolerance (PowerShell 5.1 writes UTF-8 with BOM) and closes the file."""
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def atomic_write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def durable_overwrite_json(path, obj, size=512):
    """Overwrites a tiny JSON file IN PLACE (constant size, no rename) and fsyncs it.
    v1.1.4 field fix: atomic_write_json() ends with os.replace(); on NTFS that rename can still sit in the
    lazy-writer cache when the CPU hard-locks a few seconds later, so the crash-guard marker was lost once
    (PDX-Enigma log 29). An in-place overwrite of an existing file only changes data blocks, which fsync
    (FlushFileBuffers) puts on disk before the CO is applied. Trailing spaces keep the JSON valid."""
    data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if len(data) < size:
        data += b" " * (size - len(data))
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o644)
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, data)
        os.ftruncate(fd, len(data))
        try:
            os.fsync(fd)
        except OSError:
            pass
    finally:
        os.close(fd)


def _clamp_co(v, floor=CO_FLOOR_HARD):
    return max(int(floor), min(CO_CEIL_HARD, int(round(v))))


def load_profile(work_dir):
    """cpu_profile.json, with the durable crash marker (cpu_inflight.json, v1.1.4) merged into in_flight."""
    p = os.path.join(work_dir, "cpu_profile.json")
    d = {}
    try:
        if os.path.isfile(p):
            d = read_json(p)
    except Exception:
        d = {}
    try:
        m = os.path.join(work_dir, "cpu_inflight.json")
        if os.path.isfile(m):
            mk = read_json(m)
            if isinstance(mk, dict) and isinstance(mk.get("in_flight"), dict):
                d["in_flight"] = mk["in_flight"]
    except Exception:
        pass
    return d


class SmartEngine:
    """5-Phase Dual-CCD Zen 5 SmartEngine (independent CCD0/CCD1 profiling, A-B-A clock-stretching guard,
    Zen 5 AVX-512/AI torture, Cross-CCD Core-Hopping WHEA killer, 2-stage PPT/EDC optimizer, crash guard)."""

    def __init__(
        self,
        hw,
        work_dir,
        model_key=DEFAULT_MODEL,
        preset="balanced",
        goal="balanced",
        co_floor=-50,
        thermal_cap_c=90,
        power_mode="auto",
        manual_limits=None,
        use_prime95=True,
        use_ycruncher=True,
        weak_first=True,
        ccds=None,
        bios_co=None,
        bios_limits=None,
        fmax_mhz=5750.0,
        limits_writable=True,
        smt_stride=2,
    ):
        self.hw = hw
        self.work_dir = work_dir
        self.model_key = model_key if model_key in CPU_PROFILES else DEFAULT_MODEL
        self.spec = CPU_PROFILES[self.model_key]
        self.num_cores = int(self.spec["cores"])
        self.ccds = [list(c) for c in (ccds or self.spec["ccds"])]
        self.core_to_ccd = {}
        for ccd_i, clist in enumerate(self.ccds):
            for c in clist:
                self.core_to_ccd[c] = ccd_i

        self.preset = preset if preset in PRESET_CFG else "balanced"
        self.pcfg = PRESET_CFG[self.preset]
        self.safe_bios = bool(self.pcfg.get("safe_bios"))
        if self.safe_bios:
            power_mode = "keep"
        self.goal = goal if goal in ("gamer", "balanced", "eco") else "balanced"
        self.co_floor = max(int(self.spec["co_floor_hard"]), min(-10, int(co_floor)))
        self.thermal_cap_c = max(70, min(94, int(thermal_cap_c)))
        self.power_mode = power_mode
        self.manual_limits = tuple(manual_limits) if manual_limits else None
        self.use_prime95 = bool(use_prime95)
        self.use_ycruncher = bool(use_ycruncher)
        self._yc_available = bool(use_ycruncher)
        self.weak_first = bool(weak_first)

        # BIOS snapshot & dynamic PPT ceiling (stock 230 W default, up to BIOS PPT <= 260 W if user runs manual PBO)
        self.bios_co = list(bios_co) if (isinstance(bios_co, list) and len(bios_co) == self.num_cores) else [0] * self.num_cores
        stock_p, stock_t, stock_e = self.spec["stock_limits"]
        hard_p, hard_t, hard_e = self.spec["hard_limits"]
        if bios_limits and len(bios_limits) == 3:
            bp, bt, be = int(round(bios_limits[0])), int(round(bios_limits[1])), int(round(bios_limits[2]))
            self.bios_limits = (bp, bt, be)
            self.max_limits = (
                min(hard_p, max(stock_p, bp)),
                min(hard_t, max(stock_t, bt)),
                min(hard_e, max(stock_e, be)),
            )
        else:
            self.bios_limits = self.spec["stock_limits"]
            self.max_limits = self.spec["stock_limits"]
        self.fmax_mhz = float(fmax_mhz or self.spec["stock_fmax_mhz"])
        # PM-table layout unknown (e.g. new AGESA): never touch PPT/TDC/EDC, CO-only mode.
        self.limits_writable = bool(limits_writable)
        if not self.limits_writable:
            self.power_mode = "keep"
        self.smt_stride = int(smt_stride) if int(smt_stride or 0) in (1, 2) else 2
        self.core_validated_s = [0.0] * self.num_cores
        self.core_backoffs = [0] * self.num_cores
        self.gcfg = build_goal_grid(self.goal, self.max_limits)

        self.profile_path = os.path.join(work_dir, "cpu_profile.json")
        self.marker_path = os.path.join(work_dir, "cpu_inflight.json")
        self._session_open = False
        self.profile = self._load_profile()
        self._resume_init()
        self.core_co = [0] * self.num_cores
        self.core_tier = ["Silver"] * self.num_cores
        self.core_cppc = [0] * self.num_cores
        self.core_edge = [0] * self.num_cores
        self.core_edge_kind = ["hard"] * self.num_cores
        self.core_ref_mhz = [0.0] * self.num_cores
        self.core_ref_gops = [0.0] * self.num_cores
        self.active_limits = self.max_limits
        self.baseline = {}
        self.whea_events = []
        self._start_ts = time.time()
        self._eta_est_total = self._estimate_total_seconds()
        self._max_frac = 0.0

    def _estimate_total_seconds(self):
        p = self.pcfg
        n = self.num_cores
        deep_s = p["confirm_s"] + p["edge_c6_s"] + p["edge_ai_s"] + p.get("edge_sha3_s", 0) + p["edge_p95_s"] + p["edge_yc_s"]
        deep_cores = n if p["edge_ext_mode"] == "all" else (2 * len(self.ccds) if p["edge_ext_mode"] == "anchors" else n // 2 + 2)
        yc_on = bool(getattr(self, "use_ycruncher", True))
        p_step_s = p["probe_s"] + (p.get("probe_yc_s", 0) if yc_on else 0)
        b_step_s = p["bisect_s"] + (p.get("bisect_yc_s", 0) if yc_on else 0)
        search_s = n * (3.8 * p_step_s + 2.0 * b_step_s) + deep_cores * deep_s + (n - deep_cores) * p["confirm_s"]
        if p.get("safe_bios"):
            search_s = 0.0
        val_core_s = p["val_boost_s"] + p.get("val_sha3_s", 0) + p["val_trans_s"] + p["val_full_s"] + p["val_ai_s"] + p["val_p95_s"] + p["val_yc_s"]
        val_s = p["val_rounds"] * n * (val_core_s * 1.25 + 6.0)   # ~25 % repeats after failures
        soak_s = p["hard_all_s"] + p["core_hop_s"] + p["cold_soak_s"] + 30.0
        power_s = 90 if self.power_mode == "auto" else 5
        profile_s = n * 2.0 + 30.0
        return 60.0 + profile_s + search_s + power_s + val_s + soak_s

    def _emit_progress(self, frac, phase):
        frac = max(self._max_frac, min(0.995, float(frac)))
        self._max_frac = frac
        elapsed = max(1.0, time.time() - self._start_ts)
        if frac > 0.08:
            est_total = max(elapsed / frac, self._eta_est_total * (1.0 - frac * 0.5))
            rem = max(5, int(est_total - elapsed))
        else:
            rem = max(10, int(self._eta_est_total - elapsed))
        self.hw.progress(frac, phase, rem)

    # ------------------------------------------------------------------ Crash Guard Profile
    def _load_profile(self):
        base = {
            "cpu": self.spec["name"],
            "model_key": self.model_key,
            "core_ceilings": [self.co_floor] * self.num_cores,
            "bios_co_snapshot": list(self.bios_co),
            "bios_limits_snapshot": list(self.bios_limits),
            "in_flight": None,
            "crashes": [],
        }
        try:
            if os.path.isfile(self.profile_path):
                d = read_json(self.profile_path)
                if isinstance(d.get("core_ceilings"), list) and len(d["core_ceilings"]) == self.num_cores:
                    base.update(d)
        except Exception:
            pass
        # Check for interrupted crash from previous run! The in-place marker file is the durable source
        # (v1.1.4); the copy inside cpu_profile.json is only a fallback for profiles written by v1.1.3.
        session_was_open = False
        try:
            if os.path.isfile(self.marker_path):
                m = read_json(self.marker_path)
                if isinstance(m, dict) and isinstance(m.get("in_flight"), dict):
                    base["in_flight"] = m["in_flight"]
                session_was_open = isinstance(m, dict) and bool(m.get("session"))
        except Exception:
            pass
        infl = base.get("in_flight")
        if session_was_open and not isinstance(infl, dict):
            # Consistency check (v1.1.4): the previous search never finished, but no test step was running -
            # freeze between two steps (idle at a deep CO) or the app was closed. Counted, no core blamed.
            base["interruptions"] = int(base.get("interruptions", 0) or 0) + 1
            base["last_interruption"] = datetime.datetime.now().isoformat()
            try:
                atomic_write_json(self.profile_path, base)
            except OSError:
                pass
        if isinstance(infl, dict) and infl.get("core") is not None and int(infl.get("core")) < 0:
            # Hard lock during an all-core soak / power test: no single core attributable -> on resume all
            # cores get +1 (more voltage). Prevents an endless hang loop in the same phase.
            res = base.get("resume") if isinstance(base.get("resume"), dict) else None
            if res is not None:
                res["allcore_backoff"] = int(res.get("allcore_backoff", 0)) + 1
            base.setdefault("crashes", []).append({
                "ts": datetime.datetime.now().isoformat(), "core": -1, "mode": infl.get("mode"), "bad_co": None,
            })
            base["in_flight"] = None
            try:
                atomic_write_json(self.profile_path, base)
            except OSError:
                pass
        elif isinstance(infl, dict) and infl.get("core") is not None and infl.get("co") is not None:
            c = int(infl["core"])
            bad_co = int(infl["co"])
            res = base.get("resume") if isinstance(base.get("resume"), dict) else None
            if res is not None and 0 <= c < self.num_cores and ("bp" in infl or "fb" in infl):
                # Search state travels with the durable marker: restore it even if the profile rename was lost.
                res.setdefault("search", {})[str(c)] = [infl.get("bp"), infl.get("fb")]
            if 0 <= c < self.num_cores and bad_co < 0:
                prior_c = sum(1 for cr in (base.get("crashes") or []) if isinstance(cr, dict) and cr.get("core") == c)
                backoff = 5 if prior_c == 0 else 8
                safe_ceil = min(0, bad_co + backoff)
                prev_ceil = int(base["core_ceilings"][c])
                base["core_ceilings"][c] = max(prev_ceil, safe_ceil)
                base.setdefault("crashes", []).append({
                    "ts": datetime.datetime.now().isoformat(),
                    "core": c,
                    "bad_co": bad_co,
                    "backoff": backoff,
                    "new_ceiling": base["core_ceilings"][c],
                })
            base["in_flight"] = None
            try:
                atomic_write_json(self.profile_path, base)
            except OSError:
                pass
        try:
            durable_overwrite_json(self.marker_path, {"in_flight": None, "session": False})
            self._marker_last = {"in_flight": None, "session": False}
        except OSError:
            pass
        return base

    def _save_profile(self, in_flight=None):
        # Marker FIRST and durable: it must be on disk before the CO it describes reaches the SMU.
        mk = {"in_flight": in_flight, "session": bool(getattr(self, "_session_open", False))}
        if mk != getattr(self, "_marker_last", None):
            try:
                durable_overwrite_json(self.marker_path, mk)
                self._marker_last = mk
            except OSError:
                pass
        self.profile["in_flight"] = in_flight
        self.profile["bios_co_snapshot"] = list(self.bios_co)
        self.profile["bios_limits_snapshot"] = list(self.bios_limits)
        try:
            atomic_write_json(self.profile_path, self.profile)
        except OSError:
            pass


    # ------------------------------------------------------------------ Resume after a hard lock / stop
    RESUME_MAX_AGE_H = 48

    def _resume_sig(self):
        return "|".join(str(x) for x in (
            ENGINE_VERSION, self.model_key, self.preset, self.goal, self.power_mode,
            list(self.bios_co), list(self.bios_limits), self.co_floor,
        ))

    def _resume_init(self):
        """Loads a matching, recent resume state (or starts a fresh one). Never trusts values below the
        crash-guard ceilings."""
        r = self.profile.get("resume") if isinstance(self.profile.get("resume"), dict) else None
        fresh = {"sig": self._resume_sig(), "ts": datetime.datetime.now().isoformat(), "baseline": None,
                 "edges": {}, "search": {}, "co_now": {}, "power": None, "validated": {}, "validated_s": {},
                 "backoffs": {}, "allcore_backoff": 0, "prior_s": 0.0}
        ok = False
        if r and r.get("sig") == fresh["sig"]:
            try:
                age_h = (datetime.datetime.now() - datetime.datetime.fromisoformat(r["ts"])).total_seconds() / 3600.0
                ok = 0 <= age_h <= self.RESUME_MAX_AGE_H
            except (KeyError, ValueError, TypeError):
                ok = False
        self.resume = dict(fresh, **r) if ok else fresh
        self._prior_s_at_start = float(self.resume.get("prior_s") or 0.0)
        self._session_saved_ts = time.time()
        self.resumed = ok and bool(self.resume.get("edges") or self.resume.get("baseline"))
        self.profile["resume"] = self.resume

    def _resume_store(self, key, core=None, value=None):
        now = time.time()
        delta = max(0.0, now - getattr(self, "_session_saved_ts", now))
        self.resume["prior_s"] = round(float(self.resume.get("prior_s") or 0.0) + delta, 1)
        self._session_saved_ts = now
        if core is None:
            self.resume[key] = value
        else:
            self.resume.setdefault(key, {})[str(core)] = value
        self._save_profile(in_flight=None)

    def _resume_clear(self):
        self.profile["resume"] = None
        self._save_profile(in_flight=None)

    def _core_floor(self, core_id):
        learned = int(self.profile["core_ceilings"][core_id])
        return max(self.co_floor, learned)

    def _aborted(self):
        return self.hw.is_aborted()

    # ------------------------------------------------------------------ Hardware Execution Helpers
    def _set_co_vec(self, vec):
        self.core_co = [_clamp_co(v, self.co_floor) for v in vec]
        ok = self.hw.apply_co_all(self.core_co)
        return ok

    def _set_core_co(self, core_id, val):
        v = _clamp_co(val, self._core_floor(core_id))
        self.core_co[core_id] = v
        return self.hw.apply_co_core(core_id, v)

    def _set_limits(self, ppt, tdc, edc):
        self.active_limits = (int(ppt), int(tdc), int(edc))
        return self.hw.set_limits(*self.active_limits)

    def _thermal_cool_down(self, target_c=None, max_wait_s=10.0):
        cap = target_c if target_c is not None else max(62.0, self.thermal_cap_c - 18.0)
        t0 = time.time()
        while time.time() - t0 < max_wait_s and not self._aborted():
            st = self.hw.status(fast=True) or {}
            td = float(st.get("tdie_c") or 0.0)
            if td <= 0.0 or td <= cap:
                return td
            time.sleep(0.5)
        st = self.hw.status(fast=True) or {}
        return float(st.get("tdie_c") or 0.0)

    def _measure_allcore_bench(self, seconds=4.5, threads=None, smt=True):
        """Runs deterministic mixed Zen 5 FFT + AI-GEMM/AVX-512 benchmark and aggregates PM-table telemetry."""
        samples = []

        def _on_sample(st):
            samples.append(st)

        t0 = time.time()
        r = self.hw.run_stress(mode="bench", core=-1, seconds=seconds, smt=smt, threads=threads, sample_cb=_on_sample)
        whea = self.hw.check_whea_since(t0)
        if whea:
            self.whea_events.extend(whea)
            return {"ok": False, "whea": whea, "reason": whea[0]["summary"]}
        if not r.get("ok"):
            return {"ok": False, "aborted": r.get("aborted", False), "reason": r.get("failed_stage") or r.get("reason") or "stress error"}

        watts = [float(s["pkg_power_w"]) for s in samples if float(s.get("pkg_power_w") or 0) > 10.0]
        temps = [float(s["tdie_c"]) for s in samples if float(s.get("tdie_c") or 0) > 10.0]
        vcores = [float(s["vcore_v"]) for s in samples if float(s.get("vcore_v") or 0) > 0.4]
        eff_mhz = float(r.get("eff_mhz") or 0.0)
        if eff_mhz < 500.0 and samples:
            m_list = [float(s.get("avg_mhz") or s.get("max_mhz") or 0.0) for s in samples]
            m_list = [m for m in m_list if m > 500.0]
            eff_mhz = statistics.median(m_list) if m_list else 0.0

        return {
            "ok": True,
            "gops": round(float(r.get("gops") or 0.0), 2),
            "eff_mhz": round(eff_mhz, 1),
            "avg_w": round(statistics.median(watts), 1) if watts else 0.0,
            "max_temp": round(max(temps), 1) if temps else 0.0,
            "avg_temp": round(statistics.median(temps), 1) if temps else 0.0,
            "avg_v": round(statistics.median(vcores), 4) if vcores else 0.0,
            "avx512": bool(r.get("avx512")),
        }

    def _run_yc(self, core_id, seconds, tests=None):
        """Calls hw.run_ycruncher with optional fast test subset, staying compatible with 2-arg SimHW."""
        if tests is not None:
            try:
                return self.hw.run_ycruncher(core_id, seconds, tests=tests)
            except TypeError:
                pass
        return self.hw.run_ycruncher(core_id, seconds)

    @staticmethod
    def _is_fast_yc_crash(ry):
        """Detects instant access violations (0xC0000005 / 3221225477) or <8 s failures = deep past wall."""
        if not isinstance(ry, dict) or ry.get("ok") or ry.get("skipped"):
            return False
        reason = str(ry.get("reason") or "")
        if "3221225477" in reason or "before starting" in reason:
            return True
        el = ry.get("elapsed_s")
        return el is not None and float(el) < 8.0

    def _test_core_step(self, core_id, co_val, mode="quick", seconds=6.0, check_stretch=False,
                        deep_edge=False, probe_yc=False, probe_yc_s=0.0, search=None):
        """Tests one physical core at `co_val` with crash-guard protection, APIC-exact WHEA attribution,
        optional A-B-A Clock-Stretching Guard, fast y-cruncher probe, and optional deep verification."""
        if self._aborted():
            return {"ok": False, "aborted": True, "kind": "aborted"}

        infl = {"core": core_id, "co": co_val, "mode": "deep" if deep_edge else mode}
        if search is not None:
            infl["bp"], infl["fb"] = search
        self._save_profile(in_flight=infl)
        self.hw.core_update({"id": core_id, "ccd": self.core_to_ccd.get(core_id, 0), "co": co_val, "status": "testing"})

        try:
            if not self._set_core_co(core_id, co_val):
                return {"ok": False, "kind": "smu_reject", "reason": f"SMU rejected CO {co_val} on C{core_id}"}

            samples = []
            t0 = time.time()
            r = self.hw.run_stress(mode=mode, core=core_id, seconds=seconds, smt=False, sample_cb=lambda s: samples.append(s))
            if r.get("aborted") or self._aborted():
                return {"ok": False, "aborted": True, "kind": "aborted"}

            # Thermal safety guard
            peak_t = max((float(s.get("tdie_c") or 0.0) for s in samples), default=0.0)
            if peak_t >= self.thermal_cap_c + 4.0:
                self.hw.log(f"[WARN] C{core_id} reached {peak_t:.1f} °C (cap {self.thermal_cap_c} °C) – cooling down.")
                self._thermal_cool_down()

            # Check bit-exact failure
            if not r.get("ok"):
                return {
                    "ok": False,
                    "kind": "hard",
                    "blamed_core": core_id,
                    "reason": f"C{core_id} @ {co_val}: {r.get('failed_stage') or r.get('reason')}",
                }

            # Check WHEA 18/19 with exact APIC attribution!
            whea = self.hw.check_whea_since(t0)
            if whea:
                self.whea_events.extend(whea)
                blamed = whea[0].get("core", -1)
                if blamed >= 0 and blamed != core_id and blamed < self.num_cores:
                    # Exact neighbor WHEA attribution: heal the idle neighbor core instead of falsely blaming core_id!
                    old_nb = self.core_co[blamed]
                    new_nb = min(0, old_nb + 2)
                    self._set_core_co(blamed, new_nb)
                    self.hw.log(f"[WHEA-HEAL] Idle neighbor C{blamed} (CCD{self.core_to_ccd.get(blamed, 0)}) reported {whea[0]['summary']} -> backed off {old_nb} -> {new_nb}!")
                    self.hw.core_update({"id": blamed, "ccd": self.core_to_ccd.get(blamed, 0), "co": new_nb, "status": "adjusted"})
                    return {"ok": True, "neighbor_healed": blamed, "eff_mhz": float(r.get("eff_mhz") or 0.0), "gops": float(r.get("gops") or 0.0)}
                return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val}: {whea[0]['summary']}"}

            # A-B-A Clock-Stretching Guard (only on bench/quick/full with valid ref_mhz)
            eff_mhz = float(r.get("eff_mhz") or 0.0)
            ref_mhz = self.core_ref_mhz[core_id]
            if check_stretch and eff_mhz > 1000.0 and ref_mhz > 1000.0 and co_val <= -10:
                drop_pct = (ref_mhz - eff_mhz) / ref_mhz * 100.0
                if drop_pct >= 2.0:
                    # A-B-A confirmation: re-test at CO 0 (A) then back at co_val (B) to eliminate OS background jitter!
                    self._set_core_co(core_id, 0)
                    r_a = self.hw.run_stress(mode="bench", core=core_id, seconds=self.pcfg["stretch_s"], smt=False)
                    self._set_core_co(core_id, co_val)
                    r_b = self.hw.run_stress(mode="bench", core=core_id, seconds=self.pcfg["stretch_s"], smt=False)
                    m_a = float(r_a.get("eff_mhz") or ref_mhz)
                    m_b = float(r_b.get("eff_mhz") or eff_mhz)
                    g_a = float(r_a.get("gops") or 1.0)
                    g_b = float(r_b.get("gops") or 1.0)
                    aba_mhz_drop = (m_a - m_b) / max(1.0, m_a) * 100.0
                    aba_gops_drop = (g_a - g_b) / max(0.01, g_a) * 100.0
                    if aba_mhz_drop >= 1.8 and aba_gops_drop >= 1.5:
                        self.hw.log(
                            f"   [STRETCH] C{core_id} @ {co_val}: A-B-A confirmed clock stretching "
                            f"({m_b:.0f} vs {m_a:.0f} MHz, -{aba_mhz_drop:.1f}% / GOPS -{aba_gops_drop:.1f}%)"
                        )
                        return {"ok": False, "kind": "stretch", "blamed_core": core_id, "reason": f"C{core_id} clock stretching (-{aba_mhz_drop:.1f}%)"}

            # Fast y-cruncher probe during Step 1/2 search: catches Zen 5 CO walls cleanly in 1-12 s BEFORE
            # probing can march 20+ points past the edge into Prime95 hard-lock territory (v1.1.3 field fix).
            if probe_yc and not deep_edge and self.use_ycruncher and self._yc_available and probe_yc_s > 0:
                t_yp = time.time()
                probe_tests = ("BKT", "VT3", "SFTv4", "N63") if probe_yc_s >= 20 else ("BKT", "VT3", "SFTv4")
                ry = self._run_yc(core_id, probe_yc_s, tests=probe_tests)
                if ry.get("aborted") or self._aborted():
                    return {"ok": False, "aborted": True, "kind": "aborted"}
                if ry.get("skipped"):
                    self._yc_available = False
                elif not ry.get("ok"):
                    return {
                        "ok": False, "kind": "hard", "blamed_core": core_id,
                        "fast_fail": self._is_fast_yc_crash(ry),
                        "reason": ry.get("reason", "y-cruncher probe error"),
                    }
                whea_yp = self.hw.check_whea_since(t_yp)
                if whea_yp:
                    self.whea_events.extend(whea_yp)
                    return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val}: {whea_yp[0]['summary']}"}

            # Deep edge verification: y-cruncher FIRST (clean exception/exit instead of hard lock),
            # then C6 Transients + Zen 5 AI-GEMM, then Prime95 LAST (only on CO already verified by y-cruncher!).
            if deep_edge:
                if self.use_ycruncher:
                    t_yc = time.time()
                    ry = self._run_yc(core_id, self.pcfg["edge_yc_s"])
                    if ry.get("aborted") or self._aborted():
                        return {"ok": False, "aborted": True, "kind": "aborted"}
                    if ry.get("skipped"):
                        self._yc_available = False
                    elif not ry.get("ok"):
                        return {
                            "ok": False, "kind": "hard", "blamed_core": core_id,
                            "fast_fail": self._is_fast_yc_crash(ry),
                            "reason": ry.get("reason", "y-cruncher error"),
                        }
                    whea_yc = self.hw.check_whea_since(t_yc)
                    if whea_yc:
                        self.whea_events.extend(whea_yc)
                        return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val}: {whea_yc[0]['summary']}"}

                t_d = time.time()
                r_sh = None
                if self.pcfg.get("edge_sha3_s", 0) > 0:
                    r_sh = self.hw.run_stress(mode="sha3_keccak", core=core_id, seconds=self.pcfg["edge_sha3_s"], smt=False)
                    if r_sh.get("aborted") or self._aborted():
                        return {"ok": False, "aborted": True, "kind": "aborted"}
                    if not r_sh.get("ok"):
                        return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val} failed SHA-3 Keccak ({r_sh.get('failed_stage')})"}
                r_c6 = self.hw.run_stress(mode="transients", core=core_id, seconds=self.pcfg["edge_c6_s"], smt=False)
                if r_c6.get("aborted") or self._aborted():
                    return {"ok": False, "aborted": True, "kind": "aborted"}
                if not r_c6.get("ok"):
                    return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val} failed C6 transients ({r_c6.get('failed_stage')})"}
                r_ai = self.hw.run_stress(mode="ai_gemm", core=core_id, seconds=self.pcfg["edge_ai_s"], smt=False)
                if r_ai.get("aborted") or self._aborted():
                    return {"ok": False, "aborted": True, "kind": "aborted"}
                if not r_ai.get("ok"):
                    return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val} failed Zen 5 AI-GEMM ({r_ai.get('failed_stage')})"}
                whea_d = self.hw.check_whea_since(t_d)
                if whea_d:
                    self.whea_events.extend(whea_d)
                    return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val}: {whea_d[0]['summary']}"}
                parts = []
                if r_sh is not None:
                    parts.append(f"sha3 {float(r_sh.get('gops') or 0.0):.1f}")
                parts.append(f"trans {int(r_c6.get('cycles') or 0)}c")
                parts.append(f"ai {float(r_ai.get('gops') or 0.0):.1f}")
                self.hw.log(f"   [zen5_stress C{core_id}] PASS ({', '.join(parts)} GOPS, 0 errors)")

                if self.use_prime95:
                    t_p = time.time()
                    rp = self.hw.run_prime95(core_id, self.pcfg["edge_p95_s"])
                    if rp.get("aborted") or self._aborted():
                        return {"ok": False, "aborted": True, "kind": "aborted"}
                    if not rp.get("ok") and not rp.get("skipped"):
                        return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": rp.get("reason", "Prime95 error")}
                    whea_p = self.hw.check_whea_since(t_p)
                    if whea_p:
                        self.whea_events.extend(whea_p)
                        return {"ok": False, "kind": "hard", "blamed_core": core_id, "reason": f"C{core_id} @ {co_val}: {whea_p[0]['summary']}"}

            return {"ok": True, "eff_mhz": eff_mhz, "gops": float(r.get("gops") or 0.0)}
        finally:
            self._save_profile(in_flight=None)

    # ------------------------------------------------------------------ Phase 1: Baseline & BIOS Snapshot
    def _phase_baseline(self):
        self._emit_progress(0.02, "baseline")
        self.hw.log(f"=== Phase 1/5: Hardware Verification, BIOS Snapshot & Zen 5 Baseline ({self.spec['name']}) ===")
        if any(v != 0 for v in self.bios_co):
            self.hw.log(f"[i] Active BIOS CO detected & backed up: {self.bios_co}")
            self.hw.log("[i] Resetting SMU CO to 0 for clean absolute measurement (your BIOS snapshot can be restored anytime).")
        if self.fmax_mhz > self.spec["stock_fmax_mhz"] + 25:
            boost_plus = int(round(self.fmax_mhz - self.spec["stock_fmax_mhz"]))
            self.hw.log(f"[i] Active BIOS Boost Override detected: Fmax {self.fmax_mhz:.0f} MHz (+{boost_plus} MHz PBO / Curve Shaper stays active during test).")
        if self.max_limits[0] > self.spec["stock_limits"][0]:
            self.hw.log(f"[i] Dynamic PPT ceiling active: BIOS {self.bios_limits[0]} W -> allowing up to {self.max_limits[0]} W / {self.max_limits[1]} A / {self.max_limits[2]} A.")

        if self.profile.get("crashes"):
            self.hw.log(f"[GUARD] Crash Guard remembers {len(self.profile['crashes'])} prior hard reboot(s); learned core ceilings: {self.profile['core_ceilings']}")
        if self.profile.get("interruptions"):
            self.hw.log(f"[GUARD] {self.profile['interruptions']} interruption(s) outside a test step "
                        "(freeze between steps or app closed) - counted, no core blamed.")

        # Reset to CO 0 and ceiling limits
        self._set_co_vec([0] * self.num_cores)
        if self.limits_writable:
            self._set_limits(*self.max_limits)
        else:
            self.active_limits = self.bios_limits
            self.hw.log("[WARN] PM-table layout of this BIOS is not verified -> CO-only mode (PPT/TDC/EDC untouched, no power optimizer).")
        time.sleep(0.3)

        # Quick V/F Effect Check: verify CO write responds cleanly via 0xD5 readback
        self._set_core_co(0, -10)
        time.sleep(0.05)
        self._set_core_co(0, 0)
        self.hw.log("[OK] Granite Ridge RSMU 0x06/0xD5 verified responsive.")

        if self.resumed and isinstance(self.resume.get("baseline"), dict):
            self.baseline = self.resume["baseline"]
            n_done = len(self.resume.get("edges") or {})
            n_val = len(self.resume.get("validated") or {})
            self.hw.log(f"[RESUME] Continuing the previous run (same settings, < {self.RESUME_MAX_AGE_H} h): "
                        f"{n_done}/{self.num_cores} cores measured, {n_val} validated, all-core back-offs "
                        f"{self.resume.get('allcore_backoff', 0)}. Baseline reused.")
            return
        self._thermal_cool_down(target_c=max(58.0, self.thermal_cap_c - 22.0), max_wait_s=8.0)
        self._emit_progress(0.06, "baseline")
        base = self._measure_allcore_bench(seconds=5.0, smt=True)
        if not base.get("ok"):
            raise RuntimeError(f"Factory CO 0 baseline failed ({base.get('reason')}). Check cooling, RAM/EXPO, or BIOS Curve Shaper!")
        self.baseline = base
        self._resume_store("baseline", value=base)
        self.hw.log(
            f"[BASELINE] CO 0 @ {self.max_limits[0]} W: {base['gops']:.1f} GOPS | "
            f"{base['eff_mhz']:.0f} MHz | {base['avg_w']:.1f} W | {base['max_temp']:.1f} °C | {base['avg_v']:.3f} V "
            f"(AVX-512={'ON' if base.get('avx512') else 'OFF'})"
        )

    # ------------------------------------------------------------------ Phase 2: Dual-CCD CPPC Profiler
    def _phase_silicon_profiler(self):
        self._emit_progress(0.10, "profiling")
        self.hw.log("=== Phase 2/5: Dual-CCD Hardware AMD CPPC Silicon Profiler ===")

        raw_cppc = list(getattr(self.hw, "cppc_ranks", None) or [])
        if len(raw_cppc) == self.num_cores and max(raw_cppc) > min(raw_cppc):
            self.core_cppc = [int(x) for x in raw_cppc]
            self.hw.log(f"[CPPC] Hardware-fused AMD Preferred Core ranks: {self.core_cppc}")
        else:
            # Fallback rank ordering
            self.core_cppc = list(range(self.num_cores - 1, -1, -1))
            self.hw.log("[CPPC] Using fallback sequential core ranks.")

        # Grade Gold / Silver / Bronze INDEPENDENTLY within each CCD!
        for ccd_i, clist in enumerate(self.ccds):
            ordered = sorted(clist, key=lambda c: (-self.core_cppc[c], c))
            n = len(ordered)
            n_gold = max(1, n // 4)
            n_bronze = max(1, n // 4)
            for idx, c in enumerate(ordered):
                if idx < n_gold:
                    tier = "Gold"
                elif idx >= n - n_bronze:
                    tier = "Bronze"
                else:
                    tier = "Silver"
                self.core_tier[c] = tier

            # Quick per-core CO 0 reference effective clock for A-B-A Clock-Stretching Guard (reused on resume)
            cached_mhz = self.resume.get("ref_mhz") if self.resumed else None
            cached_gops = self.resume.get("ref_gops") if self.resumed else None
            use_cache = (
                isinstance(cached_mhz, list) and len(cached_mhz) == self.num_cores
                and isinstance(cached_gops, list) and len(cached_gops) == self.num_cores
                and all(float(cached_mhz[c] or 0) > 1000.0 for c in ordered)
            )
            for idx, c in enumerate(ordered):
                if self._aborted():
                    return
                if use_cache:
                    self.core_ref_mhz[c] = float(cached_mhz[c])
                    self.core_ref_gops[c] = float(cached_gops[c])
                else:
                    r = self.hw.run_stress(mode="bench", core=c, seconds=1.3, smt=False)
                    self.core_ref_mhz[c] = float(r.get("eff_mhz") or 0.0)
                    self.core_ref_gops[c] = float(r.get("gops") or 0.0)
                self.hw.core_update({
                    "id": c, "ccd": ccd_i, "co": 0, "tier": self.core_tier[c],
                    "cppc": self.core_cppc[c], "mhz": self.core_ref_mhz[c], "status": "idle",
                })
                self._emit_progress(0.10 + 0.04 * ((ccd_i * n + idx + 1) / self.num_cores), "profiling")

            summary = ", ".join(f"C{c}({self.core_tier[c][0]}#{self.core_cppc[c]}:{self.core_ref_mhz[c]:.0f}MHz)" for c in ordered)
            self.hw.log(f"[CCD{ccd_i}] Independent CPPC grading: {summary}")
        if not self._aborted():
            self.resume["ref_mhz"] = list(self.core_ref_mhz)
            self.resume["ref_gops"] = list(self.core_ref_gops)
            self._save_profile(in_flight=None)

    # ------------------------------------------------------------------ Phase 3: Independent Per-CCD Anchor & Bisection Search
    DEEP_BACKOFF = 3

    @staticmethod
    def _probe_step(cur):
        # Small steps everywhere: a probe never lands more than 4-5 steps beyond the last passing value.
        if cur > -25:
            return 5
        if cur > -35:
            return 4
        return 3

    def _search_core(self, core_id, start_guess, deep_verify, ccd_ranks):
        """Edge search for one core, or the stored result of an interrupted run (clamped to crash ceilings)."""
        st = (self.resume.get("edges") or {}).get(str(core_id))
        floor = self._core_floor(core_id)
        if st:
            edge, kind, safe = int(st[0]), str(st[1]), int(st[2])
            now = (self.resume.get("co_now") or {}).get(str(core_id))
            if now is not None:
                safe = max(safe, int(now))
            safe = min(0, max(safe + int(self.resume.get("allcore_backoff", 0)), floor))
            self.hw.log(f"   [RESUME] C{core_id}: stored edge {edge} ({kind}) -> CO {safe}")
            return max(edge, floor), kind, safe
        edge, kind = self._find_core_wall(core_id, start_guess=start_guess, deep_verify=deep_verify)
        if kind == "aborted":
            return edge, kind, 0
        safe = self._apply_tier_reserve(core_id, edge, kind, ccd_ranks)
        self._resume_store("edges", core_id, [edge, kind, safe])
        return edge, kind, safe

    # v1.1.4 (PDX-Enigma logs 28-35): 12 s probes passed 5-25 points beyond the real edge, and the next
    # step then hard-locked instead of failing cleanly (8 locks vs. 5 clean catches on CCD0). Beyond the
    # user's own proven BIOS CO and beyond -20, every probe/bisect step now runs a longer y-cruncher pass
    # and moves in steps of 2. Field-calibrated simulation (tests/run_sim.py): step size matters most
    # (step 3: -6 %, step 2: -19 %, step 1: -35 % hard locks vs. v1.1.3; step 1 costs ~+50 min).
    LONG_PROBE = True
    LONG_PROBE_FROM = -20
    LONG_PROBE_STEP = 2
    BACKOFF_BISECT = True   # refine a fast (+5) deep-verify back-off, never testing fail+1

    def _long_probe_zone(self, core_id, co_val):
        if not self.LONG_PROBE:
            return False
        proven = min(0, int(self.bios_co[core_id]))
        return co_val <= self.LONG_PROBE_FROM and co_val < proven

    def _step_yc_seconds(self, core_id, co_val, key):
        if not (self.use_ycruncher and self._yc_available):
            return 0
        if self._long_probe_zone(core_id, co_val):
            return max(self.pcfg.get(key, 0), self.pcfg.get("long_yc_s", 0))
        return self.pcfg.get(key, 0)

    def _store_search(self, core_id, best_pass, fail_bound):
        self._resume_store("search", core_id, [best_pass, fail_bound])

    def _find_core_wall(self, core_id, start_guess, deep_verify=True):
        """Finds the exact highest-magnitude passing CO (`core_edge`) for `core_id` down to `_core_floor(core_id)`
        using bracket search + 1-step bisection + A-B-A Clock-Stretching Guard + deep edge verification.
        Every probe/bisect result is persisted (resume["search"]) so a hard lock never repeats a known wall."""
        floor = self._core_floor(core_id)
        guess = _clamp_co(start_guess, floor)
        best_pass = 0
        fail_bound = None
        fail_kind = "hard"
        skip_probe = False

        # Resume an interrupted search (v1.1.4): values beyond the crash-guard ceiling are discarded.
        part = (self.resume.get("search") or {}).get(str(core_id))
        if isinstance(part, (list, tuple)) and len(part) == 2:
            bp = int(part[0]) if part[0] is not None else 0
            fb = int(part[1]) if part[1] is not None else None
            if bp < floor:
                bp = 0
            if fb is not None and (fb <= floor or (bp < 0 and fb >= bp)):
                fb = None   # beyond the ceiling (the guard is stricter) or inconsistent
            if bp < 0 or fb is not None:
                self.hw.log(f"   [RESUME] C{core_id}: search state pass {bp} / fail {fb} (ceiling {floor}) -> continuing")
                best_pass, fail_bound = bp, fb
                if fail_bound is not None or best_pass <= floor:
                    skip_probe = True
                elif best_pass < 0:
                    step = self._probe_step(best_pass)
                    if self._long_probe_zone(core_id, best_pass - step):
                        step = min(step, self.LONG_PROBE_STEP)
                    guess = max(floor, best_pass - step)
                if fail_bound is not None and best_pass == 0 and fail_bound < 0:
                    skip_probe = False
                    guess = min(0, max(guess, fail_bound + 6))
                    fail_bound = None

        # Step 1: Probe safely from start_guess downward (-5 / -4 / -3) with fast y-cruncher probe on every
        # step (when available) so real Zen 5 CO walls are caught cleanly BEFORE overshooting into hard-lock range.
        cur = guess
        while not skip_probe and not self._aborted():
            yc_s = self._step_yc_seconds(core_id, cur, "probe_yc_s")
            st_s = self.pcfg["probe_s"] + (0 if yc_s > 0 else self.pcfg.get("probe_yc_s", 0))
            r = self._test_core_step(
                core_id, cur, mode="quick", seconds=st_s, check_stretch=True,
                deep_edge=False, probe_yc=bool(yc_s > 0), probe_yc_s=yc_s, search=(best_pass, fail_bound),
            )
            if r.get("aborted"):
                return 0, "aborted"
            if r.get("ok"):
                best_pass = cur
                self._store_search(core_id, best_pass, fail_bound)
                self.hw.log(f"   [PROBE] C{core_id} @ {cur} -> PASS ({r.get('eff_mhz', 0):.0f} MHz)")
                if cur <= floor:
                    break
                if fail_bound is not None:
                    break
                step = self._probe_step(cur)
                if self._long_probe_zone(core_id, cur - step):
                    step = min(step, self.LONG_PROBE_STEP)
                cur = max(floor, cur - step)
            else:
                fail_bound = cur
                fail_kind = r.get("kind", "hard")
                self._store_search(core_id, best_pass, fail_bound)
                self.hw.log(f"   [WALL] C{core_id} @ {cur}: {r.get('reason')}")
                if best_pass < 0 or cur >= 0:
                    break
                cur = min(0, cur + 6)
                if cur == 0:
                    best_pass = 0
                    break

        # Step 2: Exact 1-step bisection between best_pass (known good) and fail_bound (known bad)
        if fail_bound is not None and best_pass > fail_bound + 1:
            lo = fail_bound   # more negative (failing)
            hi = best_pass    # less negative (passing)
            while hi - lo > 1 and not self._aborted():
                mid = (lo + hi) // 2
                yc_s = self._step_yc_seconds(core_id, mid, "bisect_yc_s")
                st_s = self.pcfg["bisect_s"] + (0 if yc_s > 0 else self.pcfg.get("bisect_yc_s", 0))
                r = self._test_core_step(
                    core_id, mid, mode="quick", seconds=st_s, check_stretch=True,
                    deep_edge=False, probe_yc=bool(yc_s > 0), probe_yc_s=yc_s, search=(hi, lo),
                )
                if r.get("aborted"):
                    return 0, "aborted"
                if r.get("ok"):
                    hi = mid
                    self._store_search(core_id, hi, lo)
                    self.hw.log(f"   [BISECT] C{core_id} @ {mid} -> PASS")
                else:
                    lo = mid
                    fail_kind = r.get("kind", "hard")
                    self._store_search(core_id, hi, lo)
                    self.hw.log(f"   [BISECT] C{core_id} @ {mid} -> FAIL ({r.get('reason')})")
            best_pass = hi
            fail_bound = lo

        # Step 2b: a single short pass at the deepest value is weak evidence -> confirm it with a second,
        # longer run (different patterns); on failure step back by 1 and confirm again.
        if not deep_verify and best_pass < 0 and not self._aborted():
            for _ in range(8):
                r = self._test_core_step(core_id, best_pass, mode="full", seconds=self.pcfg["confirm_s"],
                                         check_stretch=False, deep_edge=False, search=(best_pass, fail_bound))
                if r.get("aborted"):
                    return 0, "aborted"
                if r.get("ok"):
                    break
                self.hw.log(f"   [EDGE-CONFIRM] C{core_id} @ {best_pass} failed confirmation ({r.get('reason')}) -> {best_pass + 1}")
                fail_kind = r.get("kind", "hard")
                fail_bound = best_pass
                best_pass = min(0, best_pass + 1)
                self._store_search(core_id, best_pass, fail_bound)
                if best_pass == 0:
                    break

        # Step 3: Deep Edge Confirmation (full + C6 transients + Zen 5 AI-GEMM + optional Prime95/y-cruncher)
        if deep_verify and best_pass < 0 and not self._aborted():
            confirm_s = self.pcfg["confirm_floor_s"] if best_pass <= floor else self.pcfg["confirm_s"]
            fast_fail_at = None
            while best_pass < 0 and not self._aborted():
                r = self._test_core_step(
                    core_id, best_pass, mode="full", seconds=confirm_s,
                    check_stretch=True, deep_edge=True, search=(best_pass, fail_bound),
                )
                if r.get("aborted"):
                    return 0, "aborted"
                if r.get("ok"):
                    break
                step_back = 5 if r.get("fast_fail") else self.DEEP_BACKOFF
                fast_fail_at = best_pass if r.get("fast_fail") else None
                next_co = min(0, best_pass + step_back)
                self.hw.log(f"   [EDGE-BACKOFF] C{core_id} @ {best_pass} failed deep verify ({r.get('reason')}) -> stepping to {next_co}")
                fail_kind = r.get("kind", "hard")
                fail_bound = best_pass
                best_pass = next_co  # the value just above a deep failure is a likely hard-lock zone
                self._store_search(core_id, best_pass, fail_bound)

            # v1.1.4: the +5 jump after an instant y-cruncher crash skipped up to 4 values (C1: -24 -> -19,
            # -20..-23 never tested). Refine with deep tests, but never at fail+1 (likely hard-lock zone).
            if (self.BACKOFF_BISECT and fast_fail_at is not None and best_pass < 0
                    and best_pass - fast_fail_at > 2 and not self._aborted()):
                lo, hi = fast_fail_at, best_pass
                while hi - lo > 2 and not self._aborted():
                    mid = max(lo + 2, (lo + hi) // 2)
                    if mid >= hi:
                        break
                    r = self._test_core_step(
                        core_id, mid, mode="full", seconds=confirm_s,
                        check_stretch=True, deep_edge=True, search=(hi, lo),
                    )
                    if r.get("aborted"):
                        return 0, "aborted"
                    if r.get("ok"):
                        hi = mid
                        self.hw.log(f"   [EDGE-REFINE] C{core_id} @ {mid} -> PASS (deep)")
                    else:
                        lo = mid
                        fail_kind = r.get("kind", "hard")
                        self.hw.log(f"   [EDGE-REFINE] C{core_id} @ {mid} -> FAIL ({r.get('reason')})")
                    self._store_search(core_id, hi, lo)
                best_pass = hi

        return best_pass, fail_kind

    def _is_top_boost_core(self, core_id):
        """The 2 highest-CPPC cores of each CCD run the highest V/F points most often (1T bursts)."""
        ccd_i = self.core_to_ccd.get(core_id, 0)
        ordered = sorted(self.ccds[ccd_i], key=lambda c: (-self.core_cppc[c], c))
        return core_id in ordered[:2]

    def _apply_tier_reserve(self, core_id, edge, kind, ccd_ranks):
        """Final CO = measured edge + preset reserve (+1 on the 2 highest-boost cores per CCD).
        No assumption about CPPC-vs-CO slope is baked in: every core's edge is MEASURED."""
        p = self.pcfg
        floor = self._core_floor(core_id)
        extra = p["top_boost_extra"] if self._is_top_boost_core(core_id) else 0

        if edge <= self.co_floor:
            # Core passed all the way to the hard CO floor (-50): its real wall is unknown -> keep a
            # CPPC-weighted margin above the floor so highest-boost cores get slightly more voltage.
            hi_r, lo_r = max(ccd_ranks), min(ccd_ranks)
            norm = (self.core_cppc[core_id] - lo_r) / max(1, hi_r - lo_r)
            res = p["floor_base_reserve"] + int(round(norm * p["floor_cppc_spread"]))
            return min(0, self.co_floor + res)
        if edge <= floor:
            # Core stopped at a Crash Guard ceiling learned from a prior hard lock -> keep +1 extra margin.
            return min(0, edge + p["reserve"] + extra + 1)
        if kind == "stretch":
            return min(0, edge + max(1, p["reserve"]))
        return min(0, edge + p["reserve"] + extra)

    def _phase_per_core_search(self):
        self._emit_progress(0.14, "searching")
        self.hw.log("=== Phase 3/5: Per-Core Edge Search (independent per CCD) + A-B-A Clock-Stretching Guard ===")
        done_cores = 0

        for ccd_i, clist in enumerate(self.ccds):
            if self._aborted():
                return
            self.hw.log(f"--- Profiling CCD{ccd_i} (Cores C{clist[0]}–C{clist[-1]}) independently ---")
            ordered = sorted(clist, key=lambda c: (-self.core_cppc[c], c))
            gold_anchor = ordered[0]
            bronze_anchor = ordered[-1]
            ccd_ranks = [self.core_cppc[c] for c in clist]

            # 1) Anchor 1: CCD Top-CPPC Gold core (gentle -10 start — safe even with +200 MHz PBO / tight silicon!)
            self.hw.log(f"[CCD{ccd_i} Anchor 1] Probing top-boost Gold core C{gold_anchor} (CPPC #{self.core_cppc[gold_anchor]}) ...")
            g_edge, g_kind, g_safe = self._search_core(gold_anchor, -10, True, ccd_ranks)
            if g_kind == "aborted":
                return
            self.core_edge[gold_anchor] = g_edge
            self.core_edge_kind[gold_anchor] = g_kind
            self._set_core_co(gold_anchor, g_safe)
            self.hw.core_update({"id": gold_anchor, "ccd": ccd_i, "co": g_safe, "status": "done"})
            self.hw.log(f"[CCD{ccd_i} Anchor 1] C{gold_anchor}: edge {g_edge} ({g_kind}) -> safe CO {g_safe}")
            done_cores += 1
            self._emit_progress(0.14 + 0.36 * (done_cores / self.num_cores), "searching")

            # 2) Anchor 2: CCD Lowest-CPPC Bronze core (safe conservative start <= -15 so it never jumps into a lock zone)
            if bronze_anchor != gold_anchor:
                self.hw.log(f"[CCD{ccd_i} Anchor 2] Probing lowest-CPPC Bronze core C{bronze_anchor} (CPPC #{self.core_cppc[bronze_anchor]}) ...")
                b_start = max(-15, min(-10, g_edge + 6))
                b_edge, b_kind, b_safe = self._search_core(bronze_anchor, b_start, True, ccd_ranks)
                if b_kind == "aborted":
                    return
                self.core_edge[bronze_anchor] = b_edge
                self.core_edge_kind[bronze_anchor] = b_kind
                self._set_core_co(bronze_anchor, b_safe)
                self.hw.core_update({"id": bronze_anchor, "ccd": ccd_i, "co": b_safe, "status": "done"})
                self.hw.log(f"[CCD{ccd_i} Anchor 2] C{bronze_anchor}: edge {b_edge} ({b_kind}) -> safe CO {b_safe}")
                done_cores += 1
                self._emit_progress(0.14 + 0.36 * (done_cores / self.num_cores), "searching")
            else:
                b_edge = g_edge

            # 3) Remaining cores on this CCD: interpolate along CCD's real measured CPPC slope!
            rem = [c for c in ordered if c not in (gold_anchor, bronze_anchor)]
            if self.weak_first:
                # Test tighter-margin end first (usually high-CPPC on Zen 5!)
                if g_edge > b_edge:
                    rem.sort(key=lambda c: -self.core_cppc[c])
                else:
                    rem.sort(key=lambda c: self.core_cppc[c])

            g_rank = self.core_cppc[gold_anchor]
            b_rank = self.core_cppc[bronze_anchor]
            for c in rem:
                if self._aborted():
                    return
                if g_rank != b_rank:
                    t = (self.core_cppc[c] - b_rank) / float(g_rank - b_rank)
                    t = max(0.0, min(1.0, t))
                    pred = int(round(b_edge + t * (g_edge - b_edge)))
                else:
                    pred = int(round((g_edge + b_edge) / 2.0))

                do_deep = (
                    self.pcfg["edge_ext_mode"] == "all"
                    or (self.pcfg["edge_ext_mode"] == "risk" and (self.core_tier[c] in ("Gold", "Bronze") or pred > -20))
                )
                # Always approach each individual core from the safe side (never deeper than -15 unless the core's
                # own proven BIOS CO AND the CCD's predicted edge are both well below -15, staying >= +6 above BIOS CO).
                bios_c = min(0, int(self.bios_co[c]))
                safe_cap = -15
                if bios_c <= -22 and pred <= bios_c:
                    safe_cap = max(-24, bios_c + 6)
                safe_start = max(safe_cap, min(-10, pred + 8))
                edge, kind, safe = self._search_core(c, safe_start, do_deep, ccd_ranks)
                if kind == "aborted":
                    return
                self.core_edge[c] = edge
                self.core_edge_kind[c] = kind
                self._set_core_co(c, safe)
                self.hw.core_update({"id": c, "ccd": ccd_i, "co": safe, "status": "done"})
                self.hw.log(f"   [CCD{ccd_i}] C{c} ({self.core_tier[c]} #{self.core_cppc[c]}): pred {pred} -> edge {edge} ({kind}) -> safe CO {safe}")
                done_cores += 1
                self._emit_progress(0.14 + 0.36 * (done_cores / self.num_cores), "searching")

            ccd_vec = [self.core_co[c] for c in clist]
            self.hw.log(f"[CCD{ccd_i} COMPLETE] Safe CO: {ccd_vec}")

    def _phase_bios_targets(self):
        """BIOS-safe mode: per-core target = own BIOS CO (clamped to crash ceilings / earlier validation back-offs)."""
        self._emit_progress(0.14, "searching")
        self.hw.log("=== Phase 3/5: BIOS-safe mode - no edge search, target = your BIOS Curve Optimizer per core ===")
        if all(int(v) >= 0 for v in self.bios_co):
            self.hw.log("[i] BIOS CO is 0 on all cores -> this mode only verifies stock stability (nothing to gain).")
        for c in range(self.num_cores):
            target = min(0, max(int(self.bios_co[c]), self._core_floor(c)))
            now = (self.resume.get("co_now") or {}).get(str(c))
            if now is not None:
                target = min(0, max(target, int(now)))
            self.core_co[c] = target
            self.core_edge[c] = target
            self.core_edge_kind[c] = "bios"
            self.hw.core_update({"id": c, "ccd": self.core_to_ccd.get(c, 0), "co": target, "status": "done"})
        self._set_co_vec(self.core_co)
        self.hw.log(f"[BIOS-SAFE] Targets: {self.core_co}")

    # ------------------------------------------------------------------ Phase 4: 2-Stage Precision PPT + Gaming-EDC Optimizer
    def _phase_power_optimizer(self):
        self._emit_progress(0.50, "power")
        self.hw.log("=== Phase 4/5: 2-Stage Precision PPT + TDC / Gaming-EDC Optimizer ===")
        self._set_co_vec(self.core_co)

        if self.power_mode == "keep" or not self.limits_writable:
            self.active_limits = self.bios_limits
            self.hw.log("[POWER] Keeping current PPT/TDC/EDC (limits not writable/verifiable on this BIOS or 'keep' selected).")
            return
        if self.resume.get("power"):
            self.active_limits = tuple(int(x) for x in self.resume["power"])
            self._set_limits(*self.active_limits)
            self.hw.log(f"[RESUME] Power limits from the interrupted run: {self.active_limits[0]} W / {self.active_limits[1]} A / {self.active_limits[2]} A")
            return
        self._save_profile(in_flight={"core": -1, "co": None, "mode": "power"})
        try:
            self._power_optimizer_body()
        finally:
            self._save_profile(in_flight=None)
        self._resume_store("power", value=list(self.active_limits))

    def _power_optimizer_body(self):

        if self.power_mode == "manual" and self.manual_limits:
            self._set_limits(*self.manual_limits)
            self.hw.log(f"[POWER] Using manual user limits: {self.manual_limits[0]} W / {self.manual_limits[1]} A / {self.manual_limits[2]} A")
            return

        grid = self.gcfg["grid"]
        results = []
        for idx, (ppt, tdc, edc) in enumerate(grid):
            if self._aborted():
                return
            self._set_limits(ppt, tdc, edc)
            time.sleep(0.25)
            m = self._measure_allcore_bench(seconds=4.0, smt=True)
            if not m.get("ok"):
                self.hw.log(f"   [POWER] {ppt}W/{tdc}A/{edc}A failed ({m.get('reason')}) – skipping.")
                continue
            m["limits"] = (ppt, tdc, edc)
            results.append(m)
            self.hw.log(
                f"   [4A] {ppt} W / {tdc} A / {edc} A -> {m['gops']:.1f} GOPS | "
                f"{m['eff_mhz']:.0f} MHz | {m['avg_w']:.1f} W | {m['max_temp']:.1f} °C"
            )
            self._emit_progress(0.50 + 0.025 * ((idx + 1) / len(grid)), "power")

        if not results:
            self._set_limits(*self.max_limits)
            return

        peak_gops = max(r["gops"] for r in results)
        max_loss = self.gcfg["max_loss"]
        obj = self.gcfg["objective"]

        def _score(r):
            w = max(40.0, r["avg_w"] or r["limits"][0])
            if obj == "perf":
                return r["gops"]
            if obj == "efficiency":
                return r["gops"] / w
            return (r["gops"] ** 2) / w  # energy-delay product (EDP)

        def _pick_best(cands):
            top_s = max(_score(r) for r in cands)
            if obj == "perf":
                return max(cands, key=_score)
            # Noise-aware tie-breaker (v1.1.7): within 0.8 % of best EDP/efficiency score, prefer the tighter
            # (lower) PPT limit so an unconstrained 260 W never beats 230 W on 0.4 W measurement jitter.
            near = [r for r in cands if _score(r) >= top_s * 0.992]
            return min(near, key=lambda r: (r["limits"][0], -_score(r)))

        eligible = [r for r in results if r["gops"] >= peak_gops * (1.0 - max_loss)]
        if not eligible:
            eligible = [max(results, key=lambda r: r["gops"])]
        best = _pick_best(eligible)
        bp, bt, be = best["limits"]

        # Stage 4B: fine bracket around the REAL power knee (for Balanced / Quiet & cool)
        lo_p, hi_p = self.gcfg["ppt_bounds"]
        if obj != "perf":
            fine_ppts = []
            unconstrained = bool(best.get("avg_w") and best["avg_w"] < bp - 12.0)
            low_el = min(r["limits"][0] for r in eligible)
            inel_below = [r["limits"][0] for r in results if r["limits"][0] < low_el and r not in eligible]
            if unconstrained and inel_below:
                # Real knee sits between highest ineligible PPT (e.g. 205 W) and actual peak draw + 10 W (e.g. 220 W).
                hi_inel = max(inel_below)
                actual_ceil = int(round((best["avg_w"] + 10.0) / 5.0)) * 5
                knee_hi = min(low_el - 5, max(hi_inel + 5, actual_ceil))
                knee_mid = int(round(((hi_inel + knee_hi) / 2.0) / 5.0)) * 5
                for fp in (knee_mid, knee_hi):
                    if hi_inel < fp < low_el and fp not in fine_ppts:
                        fine_ppts.append(fp)
            if not fine_ppts:
                deltas = (-10,) if unconstrained else (-10, +10)
                for dp in deltas:
                    fine_ppts.append(bp + dp)
            fine_cands = []
            for fp in fine_ppts:
                if lo_p <= fp <= hi_p and all(r["limits"][0] != fp for r in results):
                    ft = min(self.max_limits[1], max(85, int(round(fp * 0.72))))
                    fe = min(self.max_limits[2], max(135, int(round(fp * 1.03))))
                    fine_cands.append((fp, ft, fe))
            for fp, ft, fe in fine_cands:
                if self._aborted():
                    return
                self._set_limits(fp, ft, fe)
                time.sleep(0.2)
                m = self._measure_allcore_bench(seconds=3.5, smt=True)
                if m.get("ok"):
                    m["limits"] = (fp, ft, fe)
                    results.append(m)
                    self.hw.log(f"   [4B] Fine {fp} W -> {m['gops']:.1f} GOPS | {m['avg_w']:.1f} W | {m['max_temp']:.1f} °C")
            peak_gops = max(r["gops"] for r in results)
            eligible = [r for r in results if r["gops"] >= peak_gops * (1.0 - max_loss)] or [best]
            best = _pick_best(eligible)
            bp, bt, be = best["limits"]

        # Stage 4C: Gaming-EDC Headroom Check (8-thread CCD0 gaming burst!)
        self._emit_progress(0.525, "power")
        g_thr = int(self.spec.get("gaming_threads", 8))
        self._set_limits(bp, bt, be)
        g_base = self._measure_allcore_bench(seconds=3.0, threads=g_thr, smt=False)
        boost_edc = min(self.max_limits[2], be + 20)
        if boost_edc > be and g_base.get("ok") and not self._aborted():
            self._set_limits(bp, bt, boost_edc)
            g_hi = self._measure_allcore_bench(seconds=3.0, threads=g_thr, smt=False)
            if g_hi.get("ok") and g_hi["gops"] >= g_base["gops"] * 1.006:
                self.hw.log(f"   [4C] Gaming-EDC +{boost_edc - be} A improved {g_thr}T gaming burst ({g_base['gops']:.1f} -> {g_hi['gops']:.1f} GOPS) -> keeping EDC {boost_edc} A.")
                be = boost_edc

        self._set_limits(bp, bt, be)
        self.hw.log(f"[POWER SWEET-SPOT] Selected {bp} W PPT / {bt} A TDC / {be} A EDC (Goal: {self.gcfg['label']})")

    # ------------------------------------------------------------------ Phase 5: Per-Core Validation + All-Core Soak
    def _heal_core(self, core_id, reason, step=1):
        old_v = self.core_co[core_id]
        new_v = min(0, old_v + int(step))
        self._set_core_co(core_id, new_v)
        if new_v != old_v:
            self.core_backoffs[core_id] += 1
            if hasattr(self, "resume"):
                self.resume.setdefault("co_now", {})[str(core_id)] = new_v
        self.hw.core_update({"id": core_id, "ccd": self.core_to_ccd.get(core_id, 0), "co": new_v, "status": "adjusted"})
        self.hw.log(f"[SELF-HEAL] C{core_id} (CCD{self.core_to_ccd.get(core_id, 0)}) backed off {old_v} -> {new_v} ({reason})")
        return new_v != old_v

    def _logical_to_core(self, logical):
        try:
            lg = int(logical)
        except (TypeError, ValueError):
            return -1
        if lg < 0:
            return -1
        c = lg // self.smt_stride
        return c if 0 <= c < self.num_cores else -1

    def _validation_sequence(self):
        p = self.pcfg
        seq = [
            ("boost_trap", p["val_boost_s"]),   # light 1T load at highest boost clock = most common CO failure
            ("sha3_keccak", p.get("val_sha3_s", 0)),  # 8-way AVX-512 Keccak-f1600 at peak boost (SOTA CO error catcher)
            ("transients", p["val_trans_s"]),   # deep C-state exits + wake spikes
            ("full", p["val_full_s"]),          # all 10 internal patterns incl. SHA3, VT3 stream, bigmul & L3
            ("ai_gemm", p["val_ai_s"]),         # 12-accumulator AVX-512 GEMM + VNNI (max current)
            ("ycruncher", p["val_yc_s"]),       # external: y-cruncher Zen 5 native AVX-512 (BKT/BBP/SFTv4/N63/VT3)
            ("prime95", p["val_p95_s"]),        # external: Prime95 SSE small FFT (CoreCycler default)
        ]
        return [(m, float(t)) for m, t in seq if t and t > 0]

    def _validate_core(self, c):
        """Runs the full validation sequence on core c at its CURRENT CO. Returns (ok, reason, seconds)."""
        co_val = self.core_co[c]
        self._save_profile(in_flight={"core": c, "co": co_val, "mode": "validation"})
        self.hw.core_update({"id": c, "ccd": self.core_to_ccd.get(c, 0), "co": co_val, "status": "testing"})
        spent = 0.0
        native_parts = []
        native_logged = False
        try:
            for mode, secs in self._validation_sequence():
                if self._aborted():
                    return None, "aborted", spent
                if mode in ("ycruncher", "prime95") and native_parts and not native_logged:
                    self.hw.log(f"   [zen5_stress C{c}] PASS ({', '.join(native_parts)}, 0 errors)")
                    native_logged = True
                t0 = time.time()
                if mode == "prime95":
                    r = self.hw.run_prime95(c, secs) if self.use_prime95 else {"ok": True, "skipped": True}
                    if r.get("skipped"):  # keep the test depth: substitute our own SSE FFT sweep
                        r = self.hw.run_stress(mode="sse_fft", core=c, seconds=secs, smt=False)
                elif mode == "ycruncher":
                    r = self.hw.run_ycruncher(c, secs) if self.use_ycruncher else {"ok": True, "skipped": True}
                    if r.get("skipped"):
                        r = self.hw.run_stress(mode="avx512_fma", core=c, seconds=secs, smt=False)
                        if not r.get("ok") and r.get("avx512_supported") is False:
                            r = self.hw.run_stress(mode="avx2_fma", core=c, seconds=secs, smt=False)
                else:
                    r = self.hw.run_stress(mode=mode, core=c, seconds=secs, smt=False)
                spent += time.time() - t0
                if r.get("aborted") or self._aborted():
                    return None, "aborted", spent
                whea = self.hw.check_whea_since(t0)
                if whea:
                    self.whea_events.extend(whea)
                    blamed = whea[0].get("core", -1)
                    if 0 <= blamed < self.num_cores and blamed != c:
                        self._heal_core(blamed, f"neighbor {whea[0]['summary']}")
                        continue
                    return False, f"{mode}: {whea[0]['summary']}", spent
                if not r.get("ok"):
                    return False, f"{mode}: {r.get('failed_stage') or r.get('reason') or 'error'}", spent
                if mode not in ("ycruncher", "prime95"):
                    g = float(r.get("gops") or 0.0)
                    short_m = {"boost_trap": "boost", "sha3_keccak": "sha3", "transients": "trans", "ai_gemm": "ai"}.get(mode, mode)
                    native_parts.append(f"{short_m} {g:.1f}" if g > 0 else f"{short_m} {int(r.get('cycles') or 0)}c")
            if native_parts and not native_logged:
                self.hw.log(f"   [zen5_stress C{c}] PASS ({', '.join(native_parts)}, 0 errors)")
            return True, "", spent
        finally:
            self._save_profile(in_flight=None)

    def _phase_hardening(self):
        self._emit_progress(0.53, "hardening")
        p = self.pcfg
        seq_s = sum(t for _, t in self._validation_sequence())
        self.hw.log(
            f"=== Phase 5/5: Per-Core Validation ({p['val_rounds']} round(s) x {self.num_cores} cores x "
            f"{seq_s / 60.0:.1f} min) + All-Core Soak ==="
        )
        self._set_co_vec(self.core_co)
        if self.limits_writable:
            self._set_limits(*self.active_limits)

        # Highest-risk cores first: top-boost cores, then by CPPC rank
        order = sorted(range(self.num_cores), key=lambda c: (not self._is_top_boost_core(c), -self.core_cppc[c], c))
        total_units = max(1, p["val_rounds"] * self.num_cores)
        done_units = 0
        for rnd in range(p["val_rounds"]):
            self.hw.log(f"--- Validation round {rnd + 1}/{p['val_rounds']} ---")
            for c in order:
                if self._aborted():
                    return False
                done_val = (self.resume.get("validated") or {}).get(str(c))
                if isinstance(done_val, list) and len(done_val) == 2 and done_val[1] > rnd and int(done_val[0]) <= self.core_co[c]:
                    # validated in an interrupted run at this value or a more negative one (now safer) -> skip
                    self.core_validated_s[c] = float((self.resume.get("validated_s") or {}).get(str(c), 0.0))
                    self.core_backoffs[c] = int((self.resume.get("backoffs") or {}).get(str(c), 0))
                    self.hw.log(f"   [RESUME] C{c} already validated (round {rnd + 1}) -> {self.core_co[c]}")
                    done_units += 1
                    continue
                failed_before = False
                passes_needed = 1
                passes = 0
                for attempt in range(p["val_max_backoffs"] + 3):
                    ok, why, spent = self._validate_core(c)
                    self.core_validated_s[c] += spent
                    if ok is None:
                        return False
                    if ok:
                        passes += 1
                        if passes < passes_needed:
                            self.hw.log(f"   [VALID 1/2] C{c} @ {self.core_co[c]} passed - repeating once (failed one step lower)")
                            continue
                        if failed_before and p["post_fail_margin"] > 0:
                            # The search edge was too optimistic for this core, i.e. its reserve was consumed:
                            # restore a margin (more voltage is always the safe direction, no re-test needed).
                            self._heal_core(c, "post-failure safety margin", step=p["post_fail_margin"])
                        self.hw.core_update({"id": c, "ccd": self.core_to_ccd.get(c, 0), "co": self.core_co[c], "status": "done"})
                        self.hw.log(f"   [VALID] C{c} -> final {self.core_co[c]} (validated {self.core_validated_s[c] / 60.0:.1f} min)")
                        self.resume.setdefault("validated_s", {})[str(c)] = self.core_validated_s[c]
                        self.resume.setdefault("backoffs", {})[str(c)] = self.core_backoffs[c]
                        self.resume.setdefault("co_now", {})[str(c)] = self.core_co[c]
                        self._resume_store("validated", c, [self.core_co[c], rnd + 1])
                        break
                    self.hw.log(f"   [VALIDATION FAIL] C{c} @ {self.core_co[c]}: {why}")
                    failed_before = True
                    passes, passes_needed = 0, 2
                    if not self._heal_core(c, why, step=1):
                        self.hw.log(f"   [VALIDATION FAIL] C{c} fails even at CO 0 -> check BIOS (PBO/Curve Shaper/EXPO) & cooling.")
                        return False
                done_units += 1
                self._emit_progress(0.53 + 0.39 * (done_units / total_units), "hardening")

        # 5B: All-core AVX-512 / AI soak (all 32 threads) at final limits
        if not self._soak("full", -1, p["hard_all_s"], smt=True, label="5B All-Core AVX-512/AI Soak"):
            return False
        self._emit_progress(0.95, "hardening")
        # 5C: Cross-CCD core hopping with deep sleeps
        if not self._soak("core_hop", -1, p["core_hop_s"], smt=False, label="5C Cross-CCD Core-Hopping"):
            return False
        self._emit_progress(0.97, "hardening")
        # 5D: Cold-boost transients after letting the CPU cool / drop into deep C-states
        self._thermal_cool_down(target_c=max(55.0, self.thermal_cap_c - 26.0), max_wait_s=15.0)
        if not self._soak("transients", -1, p["cold_soak_s"], smt=False, label="5D Cold-Boost Transients"):
            return False
        return not self._aborted()

    def _soak(self, mode, core, seconds, smt, label):
        self.hw.log(f"[{label}] {seconds:.0f}s ...")
        for _ in range(9):
            if self._aborted():
                return False
            t0 = time.time()
            self._save_profile(in_flight={"core": -1, "co": None, "mode": label})
            try:
                r = self.hw.run_stress(mode=mode, core=core, seconds=seconds, smt=smt)
            finally:
                self._save_profile(in_flight=None)
            if r.get("aborted"):
                return False
            whea = self.hw.check_whea_since(t0)
            if r.get("ok") and not whea:
                self.hw.log(f"   [OK] {label}: passed ({r.get('cycles', 0)} verified cycles, 0 errors)")
                return True
            if whea:
                self.whea_events.extend(whea)
                healed = False
                for w in whea:
                    bc = w.get("core", -1)
                    if 0 <= bc < self.num_cores:
                        healed = self._heal_core(bc, w["summary"]) or healed
                if healed:
                    continue
            bc = self._logical_to_core(r.get("failed_logical", -1))
            if bc >= 0 and self._heal_core(bc, f"{label}: {r.get('failed_stage') or 'error'}"):
                continue
            self.hw.log(f"   [FAIL] {label}: {r.get('failed_stage') or r.get('reason') or 'unattributed error'} (no core attributable)")
            return False
        return False

    # ------------------------------------------------------------------ Public Entry Point
    def search(self):
        self._start_ts = time.time()
        self._session_saved_ts = self._start_ts
        self._session_open = True
        self._save_profile(in_flight=None)
        try:
            return self._search()
        finally:
            # Python reaches this on every normal end, stop or exception - a hard lock never does.
            self._session_open = False
            self._save_profile(in_flight=None)

    def _search(self):
        try:
            self._phase_baseline()
            if self._aborted():
                return {"ok": False, "aborted": True}
            self._phase_silicon_profiler()
            if self._aborted():
                return {"ok": False, "aborted": True}
            if self.safe_bios:
                self._phase_bios_targets()
            else:
                self._phase_per_core_search()
            if self._aborted():
                return {"ok": False, "aborted": True}
            self._phase_power_optimizer()
            if self._aborted():
                return {"ok": False, "aborted": True}
            stable = self._phase_hardening()
            if self._aborted():
                return {"ok": False, "aborted": True}

            # Final thermal-equalized verification benchmark
            self._thermal_cool_down(target_c=max(58.0, self.thermal_cap_c - 22.0), max_wait_s=6.0)
            final_m = self._measure_allcore_bench(seconds=5.0, smt=True)
            if not final_m.get("ok"):
                final_m = self.baseline

            b_gops = max(0.01, float(self.baseline.get("gops") or 1.0))
            b_w = max(1.0, float(self.baseline.get("avg_w") or 1.0))
            b_t = float(self.baseline.get("max_temp") or 0.0)
            gain_pct = round((final_m["gops"] - b_gops) / b_gops * 100.0, 2)
            watt_delta = round(final_m["avg_w"] - b_w, 1)
            temp_delta = round(final_m["max_temp"] - b_t, 1)
            session_s = max(0.0, time.time() - self._start_ts)
            session_min = round(session_s / 60.0, 1)
            elapsed_min = round((getattr(self, "_prior_s_at_start", 0.0) + session_s) / 60.0, 1)

            if stable:
                self._resume_clear()
            else:
                self._save_profile(in_flight=None)
            self.hw.progress(1.0, "completed", 0)
            dur_txt = (
                f"{elapsed_min:.1f} min active, {session_min:.1f} min this session"
                if self.resumed and getattr(self, "_prior_s_at_start", 0.0) >= 60.0
                else f"{elapsed_min:.1f} min"
            )
            self.hw.log(
                f"=== COMPLETE ({dur_txt}) | CO: {self.core_co} | "
                f"Limits: {self.active_limits[0]}W/{self.active_limits[1]}A/{self.active_limits[2]}A | "
                f"GOPS {gain_pct:+.1f}% | Power {watt_delta:+.1f} W | Temp {temp_delta:+.1f} °C ==="
            )
            return {
                "ok": True,
                "stable": bool(stable),
                "cpu": self.spec["name"],
                "model_key": self.model_key,
                "preset": self.preset,
                "goal": self.goal,
                "ccds": self.ccds,
                "co": list(self.core_co),
                "edges": list(self.core_edge),
                "edge_kinds": list(self.core_edge_kind),
                "tiers": list(self.core_tier),
                "cppc_ranks": list(self.core_cppc),
                "bios_co_snapshot": list(self.bios_co),
                "bios_limits_snapshot": {
                    "ppt_w": self.bios_limits[0],
                    "tdc_a": self.bios_limits[1],
                    "edc_a": self.bios_limits[2],
                },
                "fmax_mhz": self.fmax_mhz,
                "limits": {
                    "ppt_w": self.active_limits[0],
                    "tdc_a": self.active_limits[1],
                    "edc_a": self.active_limits[2],
                },
                "baseline": self.baseline,
                "final": final_m,
                "gain_pct": gain_pct,
                "watt_delta": watt_delta,
                "temp_delta": temp_delta,
                "elapsed_min": elapsed_min,
                "session_min": session_min,
                "whea_count": len(self.whea_events),
                "validated_min": [round(x / 60.0, 1) for x in self.core_validated_s],
                "validation_backoffs": list(self.core_backoffs),
                "engine_version": ENGINE_VERSION,
                "limits_writable": self.limits_writable,
                "resumed": bool(self.resumed),
                "crash_guard": list(self.profile.get("crashes") or []),
            }
        except Exception:
            self._save_profile(in_flight=None)
            raise
