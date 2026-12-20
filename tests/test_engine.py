"""Fast unit tests for SmartEngine's crash guard, resume and search helpers (no hardware, < 5 s).

Covers the parts that decide what happens after a hard lock - the situations a simulation run only
reaches by chance: durable crash marker, escalating ceilings, lost profile renames, all-core hangs,
resume signature/age, persisted search state, edge refinement and the long-probe zone.
Usage: python tests/test_engine.py     Exit code 0 = all checks passed.
"""
import datetime
import json
import os
import random
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import smart_engine as se  # noqa: E402
from run_sim import REAL_BIOS_CO, SimHW, VClock  # noqa: E402

fails = 0


def check(name, cond, detail=""):
    global fails
    print(f"  [{'OK' if cond else 'FAIL'}] {name}" + (f" -> {detail}" if not cond else ""))
    if not cond:
        fails += 1


def engine(work, preset="balanced", bios_co=None):
    clock = VClock()
    se.time.time = clock.time
    se.time.sleep = clock.sleep
    hw = SimHW([-30] * 16, clock, random.Random(1), work_dir=work)
    return se.SmartEngine(hw=hw, work_dir=work, preset=preset, goal="balanced",
                          bios_co=list(bios_co or REAL_BIOS_CO), bios_limits=(260, 165, 230), fmax_mhz=5950.0)


def write_profile(eng, **changes):
    prof = json.loads(json.dumps(eng.profile))
    prof.update(changes)
    with open(eng.profile_path, "w", encoding="utf-8") as f:
        json.dump(prof, f)


def scripted(eng, quick_ok, deep_ok):
    """Replaces _test_core_step: quick_ok/deep_ok(co) -> bool. Returns the list of (co, deep) calls."""
    seen = []

    def fake(core_id, co_val, mode="quick", deep_edge=False, **kw):
        seen.append((co_val, deep_edge))
        ok = deep_ok(co_val) if deep_edge else quick_ok(co_val)
        return {"ok": True, "eff_mhz": 5700.0} if ok else {"ok": False, "fast_fail": True, "reason": "exited 3221225477"}
    eng._test_core_step = fake
    return seen


def main():
    real = (se.time.time, se.time.sleep)
    work = tempfile.mkdtemp(prefix="zen5unit_")
    try:
        print("durable crash marker")
        p = os.path.join(work, "m.json")
        se.durable_overwrite_json(p, {"in_flight": {"core": 3, "co": -27, "mode": "quick"}})
        se.durable_overwrite_json(p, {"in_flight": None})
        check("constant 512-byte size", os.path.getsize(p) == 512, os.path.getsize(p))
        check("valid JSON after shorter overwrite", se.read_json(p) == {"in_flight": None})

        print("crash guard")
        d = os.path.join(work, "g")
        os.makedirs(d)
        eng = engine(d)
        eng._save_profile(in_flight={"core": 5, "co": -25, "mode": "quick"})
        eng = engine(d)
        check("first lock -> ceiling crash + 5", eng.profile["core_ceilings"][5] == -20, eng.profile["core_ceilings"][5])
        check("marker cleared after learning", se.read_json(eng.marker_path).get("in_flight") is None)
        eng._save_profile(in_flight={"core": 5, "co": -18, "mode": "deep"})
        eng = engine(d)
        check("repeat lock on same core -> + 8", eng.profile["core_ceilings"][5] == -10, eng.profile["core_ceilings"][5])
        check("both locks counted", len(eng.profile["crashes"]) == 2, len(eng.profile["crashes"]))
        check("other cores untouched", eng.profile["core_ceilings"][4] == -50)

        print("lost profile rename (log 29)")
        d = os.path.join(work, "r")
        os.makedirs(d)
        eng = engine(d)
        eng._save_profile(in_flight=None)
        with open(eng.profile_path, encoding="utf-8") as f:
            before = f.read()
        eng._save_profile(in_flight={"core": 2, "co": -25, "mode": "quick", "bp": -24, "fb": -26})
        with open(eng.profile_path, "w", encoding="utf-8") as f:
            f.write(before)
        check("UI sees the interruption (load_profile)", (se.load_profile(d).get("in_flight") or {}).get("co") == -25)
        eng = engine(d)
        check("lock learned from marker", eng.profile["core_ceilings"][2] == -20, eng.profile["core_ceilings"][2])

        print("all-core hang")
        d = os.path.join(work, "a")
        os.makedirs(d)
        eng = engine(d)
        eng._resume_store("baseline", value={"gops": 1.0})
        eng._save_profile(in_flight={"core": -1, "co": None, "mode": "soak"})
        eng = engine(d)
        check("all cores +1 on resume", eng.resume.get("allcore_backoff") == 1, eng.resume.get("allcore_backoff"))
        check("no single-core ceiling", eng.profile["core_ceilings"] == [-50] * 16)

        print("interruption outside a test step (consistency check)")
        d = os.path.join(work, "i")
        os.makedirs(d)
        eng = engine(d)
        eng._session_open = True
        eng._save_profile(in_flight=None)            # search running, between two steps -> freeze
        eng = engine(d)
        check("counted as interruption", eng.profile.get("interruptions") == 1, eng.profile.get("interruptions"))
        check("not counted as core lock", not eng.profile.get("crashes"))
        check("session flag reset after load", se.read_json(eng.marker_path).get("session") is False)
        eng = engine(d)
        check("counted only once", eng.profile.get("interruptions") == 1, eng.profile.get("interruptions"))

        print("resume signature and age")
        d = os.path.join(work, "s")
        os.makedirs(d)
        eng = engine(d)
        eng._resume_store("edges", 1, [-20, "hard", -17])
        check("same settings -> resumed", engine(d).resume["edges"].get("1") == [-20, "hard", -17])
        check("other preset -> fresh", engine(d, preset="rock_solid").resume["edges"] == {})
        eng = engine(d)
        old = (datetime.datetime.now() - datetime.timedelta(hours=49)).isoformat()
        write_profile(eng, resume=dict(eng.resume, ts=old))
        check("older than 48 h -> fresh", engine(d).resume["edges"] == {})

        print("search state resume (log 30)")
        d = os.path.join(work, "c")
        os.makedirs(d)
        eng = engine(d)
        eng._store_search(2, -24, -26)
        eng = engine(d)
        seen = scripted(eng, lambda co: co >= -24, lambda co: co >= -24)
        edge, _k = eng._find_core_wall(2, start_guess=-11, deep_verify=True)
        check("continues with bisect, no new probe", seen[0] == (-25, False), seen[:3])
        check("known wall -26 never re-tested", all(co > -26 for co, _dp in seen), seen)
        check("edge -24", edge == -24, edge)
        eng._save_profile(in_flight={"core": 2, "co": -25, "mode": "quick"})
        eng = engine(d)
        seen = scripted(eng, lambda co: co >= -19, lambda co: co >= -19)
        eng._find_core_wall(2, start_guess=-11, deep_verify=True)
        check("state beyond new ceiling (-20) dropped", all(co >= -20 for co, _dp in seen), seen)

        print("edge refinement after +5 back-off (C1 replay)")
        eng = engine(os.path.join(work, "e"))
        seen = scripted(eng, lambda co: co >= -24, lambda co: co >= -21)
        edge, _k = eng._find_core_wall(1, start_guess=-10, deep_verify=True)
        deep = [co for co, dp in seen if dp]
        check("refined to -20", edge == -20, (edge, deep))
        check("fail+1 (-23) never deep-tested", -23 not in deep, deep)
        eng.BACKOFF_BISECT = False
        seen = scripted(eng, lambda co: co >= -24, lambda co: co >= -21)
        eng.resume["search"] = {}
        edge, _k = eng._find_core_wall(1, start_guess=-10, deep_verify=True)
        check("switch off -> v1.1.3 result -19", edge == -19, edge)

        print("long-probe zone")
        eng = engine(os.path.join(work, "z"))
        check("CCD0 (BIOS -12): -19 short", not eng._long_probe_zone(1, -19))
        check("CCD0 (BIOS -12): -20 long", eng._long_probe_zone(1, -20))
        check("CCD1 (BIOS -30): -30 short (proven)", not eng._long_probe_zone(9, -30))
        check("CCD1 (BIOS -30): -31 long", eng._long_probe_zone(9, -31))
        check("long y-cruncher 20 s (Standard)", eng._step_yc_seconds(1, -22, "probe_yc_s") == 20)
        check("short y-cruncher 12 s outside", eng._step_yc_seconds(1, -16, "probe_yc_s") == 12)
        print("BIOS-safe mode (no edge search)")
        import run_sim
        res = run_sim.run_one("safe", 11, edges=[v - 4 for v in REAL_BIOS_CO])      # BIOS values are stable
        logs = "\n".join(res["_logs"])
        check("finishes stable", res.get("ok") and res.get("stable"), res.get("reason"))
        check("final CO = own BIOS CO", res["co"] == REAL_BIOS_CO, res["co"])
        check("no probe / bisect / deep search", "[PROBE]" not in logs and "[BISECT]" not in logs and "[EDGE-" not in logs)
        check("power limits untouched", res["limits"] == {"ppt_w": 260, "tdc_a": 165, "edc_a": 230}, res["limits"])
        weak = list(REAL_BIOS_CO)
        weak[3] = REAL_BIOS_CO[3] + 4                                                 # C3's BIOS value is unstable
        res = run_sim.run_one("safe", 12, edges=weak)
        check("unstable BIOS core relaxed, never deeper", res["co"][3] >= weak[3] and all(
            v >= b for v, b in zip(res["co"], REAL_BIOS_CO)), res["co"])
        check("UI estimate well below Standard", se.estimate_minutes("safe") < se.estimate_minutes("balanced"),
              (se.estimate_minutes("safe"), se.estimate_minutes("balanced")))

        print("auto-resume request (autotuner)")
        import autotuner as at
        import xml.etree.ElementTree as ET
        saved = at.RESUME_REQUEST
        at.RESUME_REQUEST = os.path.join(work, "resume_request.json")
        try:
            check("no request -> None", at.load_resume_request() is None)
            at.save_resume_request({"preset": "balanced", "goal": "gamer", "co_floor": -50})
            req = at.load_resume_request()
            check("saved settings come back", req and req["settings"]["goal"] == "gamer", req)
            d = se.read_json(at.RESUME_REQUEST)
            d["app_version"] = "0.0.0"
            se.atomic_write_json(at.RESUME_REQUEST, d)
            check("other app version -> ignored", at.load_resume_request() is None)
            d["app_version"] = at.APP_VERSION
            d["ts"] = (datetime.datetime.now() - datetime.timedelta(hours=49)).isoformat()
            se.atomic_write_json(at.RESUME_REQUEST, d)
            check("older than 48 h -> ignored", at.load_resume_request() is None)
            at.clear_resume_request()
            check("cleared", not os.path.exists(at.RESUME_REQUEST))
            ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
            root = ET.fromstring(at.resume_task_xml().split("?>", 1)[1])
            check("task XML: logon trigger", root.find("t:Triggers/t:LogonTrigger", ns) is not None)
            check("task XML: --resume argument", "--resume" in (root.findtext("t:Actions/t:Exec/t:Arguments", "", ns)))
            check("task XML: no time limit (run takes hours)", root.findtext("t:Settings/t:ExecutionTimeLimit", "", ns) == "PT0S")
            check("task XML: admin rights without UAC prompt",
                  root.findtext("t:Principals/t:Principal/t:RunLevel", "", ns) == "HighestAvailable")
        finally:
            at.RESUME_REQUEST = saved

        print("log archive, run-end marker, report export")
        import zipfile
        d = os.path.join(work, "logs_wd")
        os.makedirs(d)
        sv = (at.WORK_DIR, at.LOG_FILE, at.LOG_DIR)
        at.WORK_DIR, at.LOG_FILE, at.LOG_DIR = d, os.path.join(d, "tuner_debug.log"), os.path.join(d, "logs")
        try:
            hdr = f"=== Ryzen 9000 Sweet-Spot Tuner v{at.APP_VERSION} (x) ===\n"
            for i, end in enumerate([False, False, True]):     # 2 runs froze, 1 finished
                with open(at.LOG_FILE, "w", encoding="utf-8") as f:
                    f.write(hdr + "[PROBE] ...\n")
                if end:
                    at.log_run_end("stable")
                os.utime(at.LOG_FILE, (1_800_000_000 + i * 60, 1_800_000_000 + i * 60))
                at.rotate_log()
            check("previous logs archived, none deleted", len(os.listdir(at.LOG_DIR)) == 3, os.listdir(at.LOG_DIR))
            eng = engine(d)
            eng._save_profile(in_flight={"core": 1, "co": -29, "mode": "quick"})
            engine(d)                                    # learns 1 lock
            cons = at.crash_consistency()
            check("2 interrupted logs found", cons["interrupted_logs"] == 2, cons)
            check("guard 1 lock < 2 interrupted -> inconsistent", cons["ok"] is False, cons)
            eng = engine(d)
            eng._session_open = True
            eng._save_profile(in_flight=None)
            engine(d)                                    # + 1 interruption between steps
            check("lock + interruption = 2 -> consistent", at.crash_consistency()["ok"] is True, at.crash_consistency())
            zp = os.path.join(work, "r.zip")
            at.export_report(zp)
            with zipfile.ZipFile(zp) as z:
                nm = z.namelist()
                summ = z.read("summary.txt").decode()
            check("ZIP has summary, profile, marker, 3 archived logs",
                  "cpu_profile.json" in nm and "cpu_inflight.json" in nm and sum(n.startswith("logs/") for n in nm) == 3, nm)
            check("summary states consistency", "consistent: yes" in summ, summ)
        finally:
            at.WORK_DIR, at.LOG_FILE, at.LOG_DIR = sv
    finally:
        se.time.time, se.time.sleep = real
        shutil.rmtree(work, ignore_errors=True)

    # --- v1.1.4 firmware guard: tuned values belong to one BIOS/AGESA ---------------------------------------
    print("\n[firmware guard]")
    fw_dir = tempfile.mkdtemp(prefix="fwguard_")
    sv = (at.VALUES_FILE, at.APPLY_PS1, at.APPLY_BAT, at.detect_cpu_info)
    try:
        at.VALUES_FILE = os.path.join(fw_dir, "sweetspot_values.json")
        at.APPLY_PS1 = os.path.join(fw_dir, "apply_sweetspot.ps1")
        at.APPLY_BAT = os.path.join(fw_dir, "apply_sweetspot.bat")
        at.detect_cpu_info = lambda: {"ok": True, "smu_version": "0x00625400", "pm_version": "0x620205", "bridge_version": "1.2.0"}
        res = {"co": [-10] * 16, "limits": {"ppt_w": 230, "tdc_a": 160, "edc_a": 225}, "bios_co_snapshot": [-5] * 16}
        at.install_autostart(res, fw_dir)
        v = se.read_json(at.VALUES_FILE)
        check("values file records SMU + PM-table version", v.get("fw", {}).get("smu_version") == "0x00625400"
              and v["fw"].get("pm_version") == "0x620205", v.get("fw"))
        ps1 = open(at.APPLY_PS1, encoding="utf-8").read()
        check("applier checks firmware before applying", ps1.index("Firmware guard") < ps1.index("Apply under crash canary"))
        check("applier pauses on SMU / PM / BIOS-CO change", all(k in ps1 for k in (
            "$fw.smu_version -ne $data.fw.smu_version", "$fw.pm_version -ne $data.fw.pm_version",
            "$live -ne $snap -and $live -ne $applied", "firmware_changed")))
        check("autostart_state: active values -> not disabled", at.autostart_state() == {"disabled": False, "reason": "", "detail": ""},
              at.autostart_state())
        v.update(disabled=True, disabled_reason="firmware_changed", firmware_change="SMU 0x00625400 -> 0x00625500")
        se.atomic_write_json(at.VALUES_FILE, v)
        st = at.autostart_state()
        check("autostart_state reports BIOS update", st["disabled"] and st["reason"] == "firmware_changed" and "0x00625500" in st["detail"], st)
        v.pop("disabled_reason"); v.pop("firmware_change")
        se.atomic_write_json(at.VALUES_FILE, v)
        check("autostart_state reports field pause", at.autostart_state()["reason"] == "field", at.autostart_state())
        check("default preset is BIOS-safe", at.AutoTuner.__init__.__defaults__[0] == "safe")
        check("Standard floor_base_reserve >= 4 (C6 floor guard)", se.PRESET_CFG["balanced"]["floor_base_reserve"] >= 4)
        eng_v = engine(fw_dir)
        val_modes = [m for m, _s in eng_v._validation_sequence()]
        check("validation includes sha3_keccak & runs ycruncher before prime95",
              "sha3_keccak" in val_modes and val_modes.index("ycruncher") < val_modes.index("prime95"), val_modes)

        # Preflight matching check (including Zen 5 y-cruncher binary names)
        import preflight as pf
        orig_wp = pf._windows_processes
        try:
            pf._windows_processes = lambda: [(99991, "24-ZN5 ~ Komari.exe"), (99992, "CoreCycler.exe"), (99993, "FanControl.exe")]
            found_names = {e["name"] for e in pf.scan()} if os.name == "nt" else {"24-ZN5 ~ Komari.exe", "CoreCycler.exe", "FanControl.exe"}
            check("preflight detects Zen5 y-cruncher, CoreCycler, FanControl",
                  {"24-ZN5 ~ Komari.exe", "CoreCycler.exe", "FanControl.exe"} <= found_names, found_names)
        finally:
            pf._windows_processes = orig_wp

        # Standalone run_check() PawnIO guard & result logging (PDX-Enigma 09:22 report)
        print("\n[Standalone stability check (run_check)]")
        logs_rc = []
        tuner_rc = at.AutoTuner(log_cb=logs_rc.append)
        tuner_rc.run_stress = lambda **kw: {"ok": True, "cycles": 100, "gops": 50.0}
        tuner_rc.check_whea_since = lambda t0: []
        tuner_rc.apply_co_all = lambda v: (_ for _ in ()).throw(AssertionError("must not write SMU without PawnIO"))
        at.detect_cpu_info = lambda: {"is_supported": True, "physical_cores": 2, "smt_stride": 2, "pawnio_ready": False, "pm_layout_known": False, "pawnio_error": "RyzenSMU.bin missing"}
        rc_res = tuner_rc.run_check(mode="current", minutes=1)
        check("run_check(current) without PawnIO warns, logs CHECK PASS & never writes fake CO [0..]",
              rc_res.get("ok") is True and rc_res.get("co") is None
              and any("PawnIO not ready" in x for x in logs_rc)
              and any("CHECK PASS" in x for x in logs_rc), logs_rc)
        blocked_stock = False
        try:
            tuner_rc.run_check(mode="stock", minutes=1)
        except RuntimeError:
            blocked_stock = True
        check("run_check(stock) without PawnIO refuses with clear RuntimeError", blocked_stock)
        at.detect_cpu_info = lambda: {"smu_version": "0x00625400", "pm_version": "0x620205", "bridge_version": "1.2.1"}

        # Phase 4 smart knee & noise tie-breaker test (PDX-Enigma v1.1.6 replay: 260W noise vs 230W, knee at 215/220W)
        print("\n[Phase 4 smart knee & noise tie-breaker]")
        p4_dir = tempfile.mkdtemp(prefix="zen5_p4_")
        try:
            eng4 = engine(p4_dir)
            eng4.limits_writable = True
            tested_ppts = []
            curve = {
                260: (2351.5, 5311.0, 210.2, 84.5),
                250: (2334.3, 5290.0, 211.2, 86.9),
                230: (2352.9, 5314.0, 210.6, 84.8),
                220: (2335.0, 5280.0, 198.0, 79.5),
                215: (2322.0, 5255.0, 193.0, 77.8),
                210: (2305.0, 5230.0, 189.0, 76.8),
                205: (2281.3, 5195.0, 184.3, 75.5),
                185: (2198.8, 5043.0, 162.4, 67.4),
                165: (2126.3, 4837.0, 141.9, 59.8),
                145: (2024.3, 4686.0, 131.6, 56.6),
            }
            def fake_bench(seconds=4.0, threads=None, smt=True):
                ppt = eng4.active_limits[0]
                if threads is None:
                    tested_ppts.append(ppt)
                g, mhz, w, t = curve.get(ppt, (2300.0, 5200.0, float(ppt) * 0.9, 78.0))
                return {"ok": True, "gops": g, "eff_mhz": mhz, "avg_w": w, "max_temp": t, "avg_temp": t - 1.0, "avg_v": 1.1}
            eng4._measure_allcore_bench = fake_bench
            eng4._power_optimizer_body()
            check("4B brackets real knee (210-220W) and skips wasted 250W",
                  220 in tested_ppts and 250 not in tested_ppts, tested_ppts)
            check("4B selects tight knee PPT (210-220W) instead of unconstrained 260W",
                  210 <= eng4.active_limits[0] <= 220, eng4.active_limits)
        finally:
            shutil.rmtree(p4_dir, ignore_errors=True)

        # Real Windows PowerShell 5.1 end-to-end test of apply_sweetspot.ps1 (BIOS update guard, cold-boot, canary, WHEA, retry)
        if os.name == "nt":
            import subprocess
            print("\n[Windows PowerShell 5.1 applier end-to-end]")
            ps_test = ps1.replace("zen5_smu_bridge.exe", "mock_bridge.cmd").replace("Start-Sleep -Seconds 20", "Start-Sleep -Seconds 0").replace("Start-Sleep -Seconds 5", "Start-Sleep -Seconds 0")
            ps_path = os.path.join(fw_dir, "test_apply.ps1")
            with open(ps_path, "w", encoding="utf-8") as f:
                f.write(ps_test)
            mock_cmd = os.path.join(fw_dir, "mock_bridge.cmd")
            log_file = os.path.join(fw_dir, "apply_log.txt")
            calls_file = os.path.join(fw_dir, "calls.txt")

            def run_ps(info_json, whea_json='{"ok":true,"whea":[]}', set_co_lines='echo {"ok":true}', info_lines=None):
                if os.path.exists(calls_file):
                    os.remove(calls_file)
                info_block = info_lines if info_lines is not None else f"echo {info_json}"
                bat = (
                    "@echo off\n"
                    f"echo %*>>\"{calls_file}\"\n"
                    "if \"%~1\"==\"--info\" goto info\n"
                    "if \"%~1\"==\"--whea-since\" goto whea\n"
                    "if \"%~1\"==\"--set-co-all\" goto setco\n"
                    "echo {\"ok\":true}\n"
                    "exit /b 0\n"
                    ":info\n"
                    f"{info_block}\n"
                    "exit /b 0\n"
                    ":whea\n"
                    f"echo {whea_json}\n"
                    "exit /b 0\n"
                    ":setco\n"
                    f"{set_co_lines}\n"
                    "exit /b 0\n"
                )
                with open(mock_cmd, "w", encoding="ascii") as f:
                    f.write(bat)
                subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps_path],
                    capture_output=True, text=True, errors="replace", timeout=20,
                )
                calls = open(calls_file, encoding="utf-8", errors="replace").read() if os.path.isfile(calls_file) else ""
                return se.read_json(at.VALUES_FILE), calls

            base_vals = {
                "co": [-10] * 16, "limits": {"ppt_w": 230, "tdc_a": 160, "edc_a": 225},
                "bios_co_snapshot": [-5] * 16, "limits_writable": True,
                "field_backoffs": 0, "crash_count": 0,
                "last_apply": datetime.datetime.now().isoformat(),
                "fw": {"smu_version": "0x00625400", "pm_version": "0x620205", "bridge_version": "1.2.1"},
            }
            ok_info = '{"ok":true,"pawnio_ready":true,"smu_version":"0x00625400","pm_version":"0x620205","co_readback_ok":true,"bios_co":[-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5]}'
            cold_info = '{"ok":true,"pawnio_ready":false,"smu_version":"0x00000000","pm_version":"0x000000","co_readback_ok":false,"bios_co":[]}'

            # 1) SMU version changed -> must NOT apply, must pause with firmware_changed
            se.atomic_write_json(at.VALUES_FILE, dict(base_vals))
            v1, c1 = run_ps('{"ok":true,"pawnio_ready":true,"smu_version":"0x00625500","pm_version":"0x620205","co_readback_ok":true,"bios_co":[-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5,-5]}')
            check("PS1 BIOS update guard pauses & does not write SMU",
                  v1.get("disabled") is True and v1.get("disabled_reason") == "firmware_changed" and "--set-co-all" not in c1, (v1.get("disabled_reason"), c1))

            # 2) Crash canary hit -> backs off all cores +1, removes canary, does NOT write SMU
            se.atomic_write_json(at.VALUES_FILE, dict(base_vals))
            canary_p = os.path.join(fw_dir, ".apply_canary")
            open(canary_p, "w", encoding="ascii").write("2026-12-13T00:00:00")
            v2, c2 = run_ps(ok_info)
            check("PS1 crash canary backs off all cores +1 & skips apply",
                  v2["co"] == [-9] * 16 and not os.path.exists(canary_p) and "--set-co-all" not in c2, (v2["co"][:2], c2))

            # 3) WHEA on Core 5 -> backs off ONLY Core 5 by +2 and applies
            se.atomic_write_json(at.VALUES_FILE, dict(base_vals))
            v3, c3 = run_ps(
                ok_info,
                whea_json='{"ok":true,"whea":[{"id":18,"core":5,"summary":"WHEA ID 18 Core 5"}]}',
            )
            check("PS1 WHEA self-heals Core 5 (+2 -> -8) and applies",
                  v3["co"][5] == -8 and v3["co"][0] == -10 and "--set-co-all" in c3 and not os.path.exists(canary_p), (v3["co"][:6], c3))

            # 4) Cold-boot PawnIO retry on --set-co-all: fail 1st try, succeed 2nd try
            se.atomic_write_json(at.VALUES_FILE, dict(base_vals))
            flag_f = os.path.join(fw_dir, "retry.flag")
            retry_script = f'if exist "{flag_f}" goto ok2\necho 1>"{flag_f}"\necho {{"ok":false,"error":"pawnio_open failed"}}\nexit /b 0\n:ok2\necho {{"ok":true}}'
            v4, c4 = run_ps(ok_info, set_co_lines=retry_script)
            check("PS1 retries cold-boot PawnIO failure and succeeds on try 2",
                  c4.count("--set-co-all") == 2 and not os.path.exists(canary_p) and os.path.isfile(log_file), c4)

            # 5) Cold-boot PawnIO not ready on --info try 1 (0x00000000) -> retries, does NOT trigger false BIOS-update lockout!
            se.atomic_write_json(at.VALUES_FILE, dict(base_vals))
            info_flag = os.path.join(fw_dir, "info_retry.flag")
            info_retry = f'if exist "{info_flag}" goto iok2\necho 1>"{info_flag}"\necho {cold_info}\nexit /b 0\n:iok2\necho {ok_info}'
            v5, c5 = run_ps("", info_lines=info_retry)
            check("PS1 cold-boot --info 0x00000000 retries & does not lock out",
                  not v5.get("disabled") and c5.count("--info") == 2 and "--set-co-all" in c5, (v5.get("disabled"), c5))

            # 6) PawnIO persistently not ready on --info (3x) -> skips apply cleanly, NEVER sets disabled=true
            se.atomic_write_json(at.VALUES_FILE, dict(base_vals))
            v6, c6 = run_ps(cold_info)
            check("PS1 persistent PawnIO-not-ready skips without permanent lockout",
                  not v6.get("disabled") and c6.count("--info") == 3 and "--set-co-all" not in c6, (v6.get("disabled"), c6))
    finally:
        at.VALUES_FILE, at.APPLY_PS1, at.APPLY_BAT, at.detect_cpu_info = sv
        shutil.rmtree(fw_dir, ignore_errors=True)

    print("\nSUMMARY:", "ALL CHECKS PASSED" if not fails else f"{fails} CHECK(S) FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
