"""Pre-flight check for Ryzen 9000 Sweet-Spot Tuner: finds competing CPU tuning tools and heavy
background processes that distort single-core boost measurements or fight over SMU registers.
Closes them only after explicit user confirmation. Standard library only."""
import os
import subprocess
import sys
import time

CREATE_NO_WINDOW = 0x08000000

KNOWN = {
    "hydra": "1usmus HYDRA – another CPU tuning tool fights over the same SMU registers",
    "hydraservice": "1usmus HYDRA service – fights over the same SMU registers",
    "amd ryzen master": "AMD Ryzen Master – competing CPU telemetry/tuning tool",
    "ryzenmaster": "AMD Ryzen Master – competing CPU telemetry/tuning tool",
    "pbo2 tuner": "PBO2 Tuner – another SMU Curve Optimizer tool is running",
    "pbo2tuner": "PBO2 Tuner – another SMU Curve Optimizer tool is running",
    "smudebugtool": "SMUDebugTool – direct SMU access can collide with tuning",
    "pbostudio": "PboStudio – competing Curve Optimizer tool",
    "curvesmith": "CurveSmith – competing Curve Optimizer tool",
    "corecycler": "CoreCycler – another per-core Curve Optimizer tester is running",
    "ryzen-smu-cli": "ryzen-smu-cli – competing SMU Curve Optimizer tool",
    "gcc": "Gigabyte Control Center – may overwrite PBO limits or fan/power profiles",
    "armourycrate": "ASUS Armoury Crate – may overwrite CPU power profiles",
    "msi center": "MSI Center – may overwrite PBO power limits",
    "msicenter": "MSI Center – may overwrite PBO power limits",
    "fancontrol": "FanControl – polls PawnIO/SMU registers in the background",
    "hwinfo64": "HWiNFO64 – continuous SMU/PCI polling can cause brief boost jitter",
    "prime95": "Prime95 – an external stress test is already running",
    "y-cruncher": "y-cruncher – an external stress test is already running",
    "24-zn5 ~ komari": "y-cruncher (Zen 5 Komari binary) – an external stress test is already running",
    "25-zn5": "y-cruncher (Zen 5 binary) – an external stress test is already running",
    "22-zn4-kizuna": "y-cruncher (Zen 4/5 binary) – an external stress test is already running",
    "occt": "OCCT – an external stress test is already running",
    "aida64": "AIDA64 – external benchmark/sensor polling competes with boost tests",
    "linpack": "Linpack – external stress test is already running",
    "icue": "Corsair iCUE – frequent polling prevents deep C6 sleep on Ryzen",
    "lghub": "Logitech G HUB – background polling can disturb single-core boost isolation",
    "nzxt_cam": "NZXT CAM – continuous sensor polling disturbs single-core boost tests",
    "cinebench": "Cinebench – heavy CPU benchmark distorts single-core boost measurements",
    "obs64": "OBS – video encoding uses CPU cores and prevents clean idle-to-boost tests",
    "obs": "OBS – video encoding uses CPU cores",
    "ollama": "Ollama – local LLM inference uses heavy CPU/RAM bandwidth",
    "lm studio": "LM Studio – local AI inference uses heavy CPU/RAM bandwidth",
    "blender": "Blender – CPU rendering distorts stability and power measurements",
    "chrome": "Chrome – background tabs wake cores and disturb single-core boost isolation",
    "msedge": "Edge – background tabs wake cores and disturb single-core boost isolation",
    "firefox": "Firefox – background tabs wake cores and disturb single-core boost isolation",
    "brave": "Brave – background tabs wake cores and disturb single-core boost isolation",
    "opera": "Opera – background tabs wake cores and disturb single-core boost isolation",
    "discord": "Discord – background activity can disturb single-core boost tests",
    "wallpaper64": "Wallpaper Engine – continuous background CPU/GPU load",
    "wallpaper32": "Wallpaper Engine – continuous background CPU/GPU load",
}

NEVER = {
    "system", "idle", "dwm", "explorer", "csrss", "winlogon", "services", "lsass", "svchost", "smss", "wininit",
    "fontdrvhost", "sihost", "taskhostw", "ctfmon", "searchhost", "startmenuexperiencehost", "textinputhost",
    "shellexperiencehost", "applicationframehost", "runtimebroker", "ryzen9000_sweetspot_tuner", "python", "pythonw",
    "zen5_stress", "zen5_smu_bridge", "conhost", "cmd", "powershell",
}


def _norm(name):
    n = name.lower().strip()
    return n[:-4] if n.endswith(".exe") else n


def _windows_processes():
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="replace", timeout=10,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        ).stdout
    except Exception:
        return []
    procs = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[1].strip('"').isdigit():
            procs.append((int(parts[1].strip('"')), parts[0].strip('"')))
    return procs


def scan():
    if os.name != "nt":
        return []
    me = os.getpid()
    found = {}
    for pid, name in _windows_processes():
        if pid == me:
            continue
        n = _norm(name)
        if n in NEVER:
            continue
        reason = KNOWN.get(n)
        if not reason:
            if any(tok in n for tok in ("zn5", "zn4", "komari", "kizuna")) and ("~" in n or "-" in n):
                reason = "y-cruncher (Zen 4/5 binary) – an external stress test is already running"
            else:
                continue
        prio = 0 if any(k in n for k in ("hydra", "ryzen", "pbo", "smu", "curve", "corecycler", "gcc", "msi", "prime95", "cruncher", "komari", "kizuna", "zn5", "occt", "aida64", "linpack")) else 1
        e = found.setdefault(n, {"name": name, "reason": reason, "pids": [], "priority": prio})
        e["pids"].append(pid)
    return sorted(found.values(), key=lambda e: (e["priority"], e["name"].lower()))


def close(entries, force=False, wait_s=3.0):
    if os.name != "nt" or not entries:
        return []
    targets = {_norm(e["name"]): e["name"] for e in entries}

    if not force:
        for e in entries:
            for pid in e["pids"]:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T"],
                        capture_output=True, timeout=6, creationflags=CREATE_NO_WINDOW,
                    )
                except Exception:
                    pass
        t0 = time.time()
        while time.time() - t0 < wait_s:
            time.sleep(0.35)
            alive = {_norm(n) for _p, n in _windows_processes()}
            if not (set(targets) & alive):
                return []

    alive_now = {_norm(n) for _p, n in _windows_processes()}
    for norm_name, raw_name in targets.items():
        if norm_name in alive_now:
            img = raw_name if raw_name.lower().endswith(".exe") else (raw_name + ".exe")
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/IM", img],
                    capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW,
                )
            except Exception:
                pass

    t1 = time.time()
    while time.time() - t1 < 3.0:
        time.sleep(0.35)
        alive = {_norm(n) for _p, n in _windows_processes()}
        still = [raw for norm, raw in targets.items() if norm in alive]
        if not still:
            return []
    alive = {_norm(n) for _p, n in _windows_processes()}
    return [raw for norm, raw in targets.items() if norm in alive]


if __name__ == "__main__":
    for item in scan():
        print(item)
    sys.exit(0)
