"""Hardware controller, persistent BridgeDaemon, native Win32 WHEA parser (exact x2APIC->Core->CCD),
BIOS snapshot backup/restore, AM5 BIOS manual exporter, and Windows logon/resume auto-apply manager
(with 15 s Crash Canary + per-core WHEA self-healing) for Ryzen 9000 Sweet-Spot Tuner."""
import atexit
import ctypes
import datetime
import glob
import json
import os
import subprocess
import sys
import threading
import time
import zipfile

import smart_engine
import stress_pack

CREATE_NO_WINDOW = 0x08000000
WORK_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
BRIDGE_EXE = os.path.join(WORK_DIR, "zen5_smu_bridge.exe")
STRESS_EXE = os.path.join(WORK_DIR, "zen5_stress.exe")
LOG_FILE = os.path.join(WORK_DIR, "tuner_debug.log")
STATE_FILE = os.path.join(WORK_DIR, "tuner_state.json")
VALUES_FILE = os.path.join(WORK_DIR, "sweetspot_values.json")
BIOS_EXPORT_FILE = os.path.join(WORK_DIR, "BIOS_Manuelle_Werte.txt")
APPLY_PS1 = os.path.join(WORK_DIR, "apply_sweetspot.ps1")
APPLY_BAT = os.path.join(WORK_DIR, "apply_sweetspot.bat")
TASK_NAME = "SpawnItems_Ryzen9000_SweetSpot_Apply"
REPORT_FILE = os.path.join(WORK_DIR, "zen5_tuning_report.json")
APP_VERSION = "1.1.7-alpha"


class KeepAwake:
    """Prevents Windows sleep while a multi-hour tuning/check runs (display may still turn off).
    SetThreadExecutionState is per-thread: use it in the worker thread that runs the job."""
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001

    def __enter__(self):
        if os.name == "nt":
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(self.ES_CONTINUOUS | self.ES_SYSTEM_REQUIRED)
            except Exception:
                pass
        return self

    def __exit__(self, *exc):
        if os.name == "nt":
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(self.ES_CONTINUOUS)
            except Exception:
                pass
        return False


def is_admin():
    if os.name != "nt":
        return os.geteuid() == 0
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_bridge(args, timeout=10):
    if not os.path.isfile(BRIDGE_EXE):
        return {"ok": False, "error": "zen5_smu_bridge.exe missing next to the program"}
    cmd = [BRIDGE_EXE] + [str(a) for a in args]
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        lines = [l.strip() for l in (p.stdout or "").splitlines() if l.strip().startswith("{")]
        if lines:
            return json.loads(lines[-1])
        return {"ok": False, "error": (p.stderr or f"no JSON response (exit {p.returncode})").strip()[:240]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def detect_cpu_info():
    return run_bridge(["--info"], timeout=8)


def firmware_id(info):
    """The BIOS/AGESA fingerprint a tuning result belongs to (SMU firmware + PM-table version)."""
    info = info or {}
    return {"smu_version": info.get("smu_version"), "pm_version": info.get("pm_version"),
            "bridge_version": info.get("bridge_version")}


def autostart_state():
    """Status of the saved daily values for the UI: None, or {'disabled': bool, 'reason': str, 'detail': str}."""
    try:
        v = smart_engine.read_json(VALUES_FILE)
    except Exception:
        return None
    if not isinstance(v, dict):
        return None
    return {"disabled": bool(v.get("disabled")), "reason": v.get("disabled_reason") or ("field" if v.get("disabled") else ""),
            "detail": v.get("firmware_change") or ""}


_SHARED_DAEMON = None


def get_shared_daemon():
    global _SHARED_DAEMON
    if _SHARED_DAEMON is None:
        _SHARED_DAEMON = BridgeDaemon()
        atexit.register(_SHARED_DAEMON.close)
    return _SHARED_DAEMON


class BridgeDaemon:
    """Persistent zen5_smu_bridge.exe --daemon client: loads PawnIO + RyzenSMU.bin ONCE for <2 ms polls."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._ready = False

    def _start_unlocked(self):
        self._close_unlocked()
        if not os.path.isfile(BRIDGE_EXE):
            return False
        try:
            self._proc = subprocess.Popen(
                [BRIDGE_EXE, "--daemon"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            line = self._proc.stdout.readline() if self._proc.stdout else ""
            if line and line.strip().startswith("{"):
                resp = json.loads(line.strip())
                if resp.get("ok") and resp.get("daemon"):
                    self._ready = True
                    return True
        except Exception:
            pass
        self._close_unlocked()
        return False

    def _close_unlocked(self):
        p = self._proc
        self._proc = None
        self._ready = False
        if p is not None:
            try:
                if p.poll() is None and p.stdin:
                    p.stdin.write("quit\n")
                    p.stdin.flush()
                    p.wait(timeout=1.5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass

    def close(self):
        with self._lock:
            self._close_unlocked()

    def request(self, cmd_line, fallback_args=None):
        with self._lock:
            for _ in range(2):
                if not self._ready or not self._proc or self._proc.poll() is not None:
                    if not self._start_unlocked():
                        break
                try:
                    self._proc.stdin.write(cmd_line + "\n")
                    self._proc.stdin.flush()
                    line = self._proc.stdout.readline()
                    if line and line.strip().startswith("{"):
                        return json.loads(line.strip())
                except Exception:
                    pass
                self._close_unlocked()
        if fallback_args:
            return run_bridge(fallback_args)
        return {"ok": False, "error": "BridgeDaemon unavailable"}


# ---------------------------------------------------------------------------
# Manual AM5 BIOS Exporter & Logon / Sleep-Resume Task Scheduler
# ---------------------------------------------------------------------------
def write_bios_manual_file(res, out_path=BIOS_EXPORT_FILE):
    co = res.get("co") or []
    tiers = res.get("tiers") or ["Silver"] * len(co)
    cppc = res.get("cppc_ranks") or [0] * len(co)
    ccds = res.get("ccds") or [list(range(len(co)))]
    lim = res.get("limits") or {"ppt_w": 230, "tdc_a": 160, "edc_a": 225}
    cpu_name = res.get("cpu") or "AMD Ryzen 9 9950X"
    fmax = float(res.get("fmax_mhz") or 5750)

    lines = [
        "====================================================================",
        f"  {cpu_name} – Verified Sweet-Spot BIOS Values (SpawnItems)",
        f"  Generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"  Preset: {res.get('preset', 'balanced')} | Goal: {res.get('goal', 'balanced')}",
        "====================================================================",
        "",
        "1) PBO Power Limits (Manual):",
        f"   PPT Limit : {lim['ppt_w']} W  ({int(lim['ppt_w']) * 1000} mW)",
        f"   TDC Limit : {lim['tdc_a']} A  ({int(lim['tdc_a']) * 1000} mA)",
        f"   EDC Limit : {lim['edc_a']} A  ({int(lim['edc_a']) * 1000} mA)",
        "",
        "2) Per-Core Curve Optimizer (All Negative):",
    ]
    for ccd_i, clist in enumerate(ccds):
        lines.append(f"   --- CCD{ccd_i} ---")
        for c in clist:
            if c < len(co):
                sign = "Negative" if co[c] <= 0 else "Positive"
                mag = abs(int(co[c]))
                lines.append(f"   Core {c:2d} : {sign:8s} {mag:2d}   (CPPC #{cppc[c]:2d} · {tiers[c]})")
    lines += [
        "",
        "3) Important Note on PBO Boost Override & Curve Shaper:",
        f"   Measured Fmax during tuning: {fmax:.0f} MHz.",
        "   Keep your current BIOS Max Boost Clock Override & Curve Shaper settings unchanged",
        "   so these verified per-core Curve Optimizer margins remain 100% valid.",
        "",
        "4) Where to enter in AM5 BIOS:",
        "   - Gigabyte AORUS : Tweaker -> Advanced CPU Settings / PBO -> Advanced -> Curve Optimizer (Per Core)",
        "   - ASUS ROG/TUF   : Extreme Tweaker -> Precision Boost Overdrive -> Curve Optimizer -> Per Core",
        "   - MSI MAG/MPG    : OC -> Advanced CPU Configuration -> AMD Overclocking -> PBO -> Curve Optimizer",
        "   - ASRock         : Advanced -> AMD Overclocking -> Precision Boost Overdrive -> Curve Optimizer",
        "",
        "Tip: If you enter these values directly in BIOS, you do NOT need the Windows logon task!",
        "",
    ]
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return out_path


def write_result_report(res, out_path=None):
    """Compact JSON the tester can post back (no personal data: CPU, BIOS-independent results only)."""
    out_path = out_path or REPORT_FILE
    keys = ("cpu", "model_key", "preset", "goal", "co", "edges", "edge_kinds", "cppc_ranks", "tiers",
            "bios_co_snapshot", "bios_limits_snapshot", "limits", "fmax_mhz", "gain_pct", "watt_delta",
            "temp_delta", "elapsed_min", "whea_count", "validated_min", "validation_backoffs",
            "engine_version", "limits_writable", "stable")
    rep = {k: res.get(k) for k in keys}
    rep["app_version"] = APP_VERSION
    rep["generated"] = datetime.datetime.now().isoformat(timespec="seconds")
    rep["baseline"] = res.get("baseline")
    rep["final"] = res.get("final")
    try:
        smart_engine.atomic_write_json(out_path, rep)
    except OSError:
        pass
    return out_path


def install_autostart(res, work_dir=WORK_DIR):
    """Installs a silent Windows logon + sleep-resume task with 15 s Crash Canary & per-core WHEA self-healing."""
    co = res.get("co") or []
    lim = res.get("limits") or {"ppt_w": 230, "tdc_a": 160, "edc_a": 225}
    if not res.get("fw"):
        res = dict(res, fw=firmware_id(detect_cpu_info()))
    smart_engine.atomic_write_json(VALUES_FILE, {
        "cpu": res.get("cpu") or "AMD Ryzen 9 9950X",
        "model_key": res.get("model_key") or "9950X",
        "co": co,
        "limits": lim,
        "bios_co_snapshot": res.get("bios_co_snapshot"),
        "bios_limits_snapshot": res.get("bios_limits_snapshot"),
        "preset": res.get("preset", "balanced"),
        "goal": res.get("goal", "balanced"),
        "limits_writable": bool(res.get("limits_writable", True)),
        "field_backoffs": 0,
        "crash_count": 0,
        "last_apply": datetime.datetime.now().isoformat(),
        "fw": res.get("fw"),
    })

    ps1 = r"""# SpawnItems Ryzen 9000 Sweet-Spot - silent logon / sleep-resume applier (v1.1.7)
# Safety model (SMU values are volatile: after ANY reboot the BIOS values are active again):
#  0) Firmware guard: SMU/PM-table version or BIOS CO changed -> apply NOTHING and pause auto-apply.
#     Retries --info up to 3x (5 s) if PawnIO is still starting after cold boot; never disables on driver-not-ready.
#  1) Crash canary: if the previous apply did not finish (crash within 20 s of applying), this boot applies
#     NOTHING and all cores are backed off by +1 for the next boot. 3 canary hits -> auto-apply disabled.
#  2) WHEA 18/19/46 since last apply -> the attributed core is backed off by +2.
#  3) Unexpected shutdown (Kernel-Power 41) without WHEA attribution -> all cores +1 (max 3 field back-offs,
#     then auto-apply disables itself and the user is asked to re-validate in the app).
$ErrorActionPreference = 'SilentlyContinue'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$bridge = Join-Path $dir 'zen5_smu_bridge.exe'
$valsPath = Join-Path $dir 'sweetspot_values.json'
$canary = Join-Path $dir '.apply_canary'
$logPath = Join-Path $dir 'apply_log.txt'
function Log($m) { Add-Content -Path $logPath -Value ("[" + (Get-Date).ToString("s") + "] " + $m) }
function Save($d) { [IO.File]::WriteAllText($valsPath, ($d | ConvertTo-Json -Depth 6), (New-Object System.Text.UTF8Encoding $false)) }
function ParseIso($s) { [DateTime]::Parse($s, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::RoundtripKind) }
if (-not (Test-Path $bridge) -or -not (Test-Path $valsPath)) { exit 0 }
$data = [IO.File]::ReadAllText($valsPath) | ConvertFrom-Json
if ($data.disabled) { Log "auto-apply disabled (re-validate in the app)"; exit 0 }
if ($null -eq $data.field_backoffs) { $data | Add-Member -NotePropertyName field_backoffs -NotePropertyValue 0 -Force }
if ($null -eq $data.crash_count) { $data | Add-Member -NotePropertyName crash_count -NotePropertyValue 0 -Force }

# 0) Firmware guard (v1.1.4+, cold-boot hardened v1.1.7): tuned CO values belong to one BIOS/AGESA.
#    Wait up to 3x (5 s) for PawnIO to become ready on cold boot so a transient 0x00000000 SMU version
#    can NEVER falsely trigger a BIOS-update lockout.
if ($data.fw) {
    $fw = $null
    for ($try = 1; $try -le 3; $try++) {
        $fw = $null
        try { $fw = ((& $bridge --info) | Out-String) | ConvertFrom-Json } catch {}
        if ($fw -and $fw.ok -and $fw.pawnio_ready -eq $true) { break }
        if ($try -lt 3) { Start-Sleep -Seconds 5 }
    }
    if (-not ($fw -and $fw.ok -and $fw.pawnio_ready -eq $true)) {
        Log "WARN: PawnIO not ready after 3 attempts during firmware check - skipping apply for this boot"
        exit 0
    }
    $why = @()
    if ($data.fw.smu_version -and $fw.smu_version -and $fw.smu_version -ne '0x00000000' -and $fw.smu_version -ne $data.fw.smu_version) { $why += ("SMU " + $data.fw.smu_version + " -> " + $fw.smu_version) }
    if ($data.fw.pm_version -and $fw.pm_version -and $fw.pm_version -ne '0x000000' -and $fw.pm_version -ne $data.fw.pm_version) { $why += ("PM table " + $data.fw.pm_version + " -> " + $fw.pm_version) }
    if ($fw.co_readback_ok -and $data.bios_co_snapshot -and $fw.bios_co) {
        $live = ($fw.bios_co -join ','); $snap = ($data.bios_co_snapshot -join ','); $applied = ($data.co -join ',')
        if ($live -ne $snap -and $live -ne $applied) { $why += ("BIOS Curve Optimizer changed (" + $live + ")") }
    }
    if ($why.Count -gt 0) {
        $data | Add-Member -NotePropertyName disabled -NotePropertyValue $true -Force
        $data | Add-Member -NotePropertyName disabled_reason -NotePropertyValue 'firmware_changed' -Force
        $data | Add-Member -NotePropertyName firmware_change -NotePropertyValue ($why -join '; ') -Force
        Save $data
        Log ("BIOS change detected -> nothing applied, auto-apply paused until re-validated: " + ($why -join '; '))
        exit 0
    }
}

function BackoffAll($why) {
    for ($i = 0; $i -lt $data.co.Count; $i++) { $data.co[$i] = [Math]::Min(0, [int]$data.co[$i] + 1) }
    $data.field_backoffs = [int]$data.field_backoffs + 1
    Log ("all cores +1 (" + $why + "), field back-offs = " + $data.field_backoffs)
    if ([int]$data.field_backoffs -ge 3) {
        $data | Add-Member -NotePropertyName disabled -NotePropertyValue $true -Force
        Log "3 field back-offs reached -> auto-apply disabled until re-validated"
    }
}

# 1) Crash canary
if (Test-Path $canary) {
    Remove-Item $canary -Force
    $data.crash_count = [int]$data.crash_count + 1
    BackoffAll "previous apply did not complete"
    if ([int]$data.crash_count -ge 3) { $data | Add-Member -NotePropertyName disabled -NotePropertyValue $true -Force }
    $data.last_apply = (Get-Date).ToString("o")
    Save $data
    exit 0
}

# 2) WHEA 18/19/46 since last apply (exact core attribution)
$wheaHit = $false
if ($data.last_apply) {
    $sinceDt = ParseIso $data.last_apply
    $sinceUtc = $sinceDt.ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ")
    $wraw = ((& $bridge --whea-since $sinceUtc) | Out-String)
    try {
        $wj = $wraw | ConvertFrom-Json
        if ($wj.ok -and $wj.whea.Count -gt 0) {
            foreach ($h in $wj.whea) {
                $cid = [int]$h.core
                if ($cid -ge 0 -and $cid -lt $data.co.Count) {
                    $data.co[$cid] = [Math]::Min(0, ([int]$data.co[$cid]) + 2)
                    $wheaHit = $true
                    Log ("WHEA on core " + $cid + " -> +2 = " + $data.co[$cid])
                }
            }
        }
    } catch {}
    # 3) Unexpected shutdown without WHEA attribution
    if (-not $wheaHit) {
        $kp = Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'; Id=41; StartTime=$sinceDt} -MaxEvents 5
        if ($kp) { BackoffAll "unexpected shutdown (Kernel-Power 41)" }
    }
    if ($data.disabled) { $data.last_apply = (Get-Date).ToString("o"); Save $data; exit 0 }
}

# 4) Apply under crash canary (retry up to 3x in case PawnIO service is still starting after cold boot)
Set-Content -Path $canary -Value (Get-Date).ToString("o") -Encoding ascii
$coCsv = ($data.co -join ',')
$r1 = ''
$coOk = $false
for ($try = 1; $try -le 3; $try++) {
    $r1 = ((& $bridge --set-co-all $coCsv) | Out-String).Trim()
    try {
        $j1 = $r1 | ConvertFrom-Json
        if ($j1 -and $j1.ok) { $coOk = $true; break }
    } catch {}
    if ($try -lt 3) { Start-Sleep -Seconds 5 }
}
$r2 = ''
if ($coOk -and $data.limits_writable -ne $false -and $data.limits) {
    $r2 = ((& $bridge --set-limits ([int]$data.limits.ppt_w) ([int]$data.limits.tdc_a) ([int]$data.limits.edc_a)) | Out-String).Trim()
}
if ($coOk) {
    Start-Sleep -Seconds 20
    Remove-Item $canary -Force
    $data.crash_count = 0
    $data.last_apply = (Get-Date).ToString("o")
    Save $data
    Log ("applied CO " + $coCsv + " | " + $r1 + ($(if ($r2) { " | " + $r2 } else { "" })))
} else {
    Remove-Item $canary -Force
    Log ("WARN: could not apply CO after 3 attempts (PawnIO not ready?): " + $r1)
}
"""
    with open(APPLY_PS1, "w", encoding="utf-8") as f:
        f.write(ps1)
    with open(APPLY_BAT, "w", encoding="ascii") as f:
        f.write(f'@echo off\npowershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{APPLY_PS1}"\n')

    if os.name != "nt":
        return False
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><Delay>PT5S</Delay></LogonTrigger>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>&lt;QueryList&gt;&lt;Query Id="0" Path="System"&gt;&lt;Select Path="System"&gt;*[System[Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1]]&lt;/Select&gt;&lt;/Query&gt;&lt;/QueryList&gt;</Subscription>
      <Delay>PT3S</Delay>
    </EventTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT3M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{APPLY_PS1}"</Arguments>
    </Exec>
  </Actions>
</Task>"""
    xml_path = os.path.join(work_dir, "_task_register.xml")
    try:
        with open(xml_path, "w", encoding="utf-16") as f:
            f.write(xml)
        r = subprocess.run(
            ["schtasks", "/Create", "/TN", TASK_NAME, "/XML", xml_path, "/F"],
            capture_output=True, text=True, errors="replace", timeout=15, creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0
    except Exception:
        return False
    finally:
        try:
            if os.path.exists(xml_path):
                os.remove(xml_path)
        except OSError:
            pass


def remove_autostart():
    if os.name != "nt":
        return True
    try:
        r = subprocess.run(
            ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
            capture_output=True, text=True, errors="replace", timeout=10, creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0
    except Exception:
        return False


def has_autostart():
    if os.name != "nt":
        return False
    try:
        r = subprocess.run(
            ["schtasks", "/Query", "/TN", TASK_NAME],
            capture_output=True, text=True, errors="replace", timeout=8, creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Auto-resume after a hard lock (v1.1.4): one logon task re-opens the app with --resume while a tuning
# run is active. The app then shows a 30 s countdown with a Cancel button before it continues.
# ---------------------------------------------------------------------------
RESUME_TASK_NAME = "SpawnItems_Ryzen9000_SweetSpot_Resume"
RESUME_REQUEST = os.path.join(WORK_DIR, "resume_request.json")
RESUME_REQUEST_MAX_AGE_H = 48


def save_resume_request(settings):
    data = {"ts": datetime.datetime.now().isoformat(), "app_version": APP_VERSION, "settings": dict(settings)}
    try:
        smart_engine.atomic_write_json(RESUME_REQUEST, data)
        return True
    except OSError:
        return False


def load_resume_request():
    """The settings of an interrupted run, or None (missing, other app version or older than 48 h)."""
    try:
        d = smart_engine.read_json(RESUME_REQUEST)
        age_h = (datetime.datetime.now() - datetime.datetime.fromisoformat(d["ts"])).total_seconds() / 3600.0
        if d.get("app_version") == APP_VERSION and 0 <= age_h <= RESUME_REQUEST_MAX_AGE_H and isinstance(d.get("settings"), dict):
            return d
    except Exception:
        pass
    return None


def _self_launch():
    """(command, arguments) that re-open this app in resume mode."""
    if getattr(sys, "frozen", False):
        return sys.executable, "--resume"
    return sys.executable, f'"{os.path.join(WORK_DIR, "app_ui.py")}" --resume'


def resume_task_xml():
    from xml.sax.saxutils import escape
    cmd, args = _self_launch()
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><Delay>PT20S</Delay></LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(cmd)}</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(WORK_DIR)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""


# ---------------------------------------------------------------------------
# Log archive, run-end marker, crash consistency and report export (v1.1.4)
# Every start used to overwrite tuner_debug.log, so after a freeze the log of the interrupted part was lost
# unless the user copied it by hand (PDX-Enigma had to send tuner_debug (28..35).log).
# ---------------------------------------------------------------------------
LOG_DIR = os.path.join(WORK_DIR, "logs")
RUN_END_TAG = "=== RUN END:"


def rotate_log():
    """Moves the previous tuner_debug.log into logs/ (never deletes anything)."""
    try:
        if os.path.isfile(LOG_FILE) and os.path.getsize(LOG_FILE) > 0:
            os.makedirs(LOG_DIR, exist_ok=True)
            ts = datetime.datetime.fromtimestamp(os.path.getmtime(LOG_FILE)).strftime("%Y%m%d_%H%M%S")
            dst = os.path.join(LOG_DIR, f"tuner_debug_{ts}.log")
            n = 2
            while os.path.exists(dst):
                dst = os.path.join(LOG_DIR, f"tuner_debug_{ts}_{n}.log")
                n += 1
            os.replace(LOG_FILE, dst)
            return dst
    except OSError:
        pass
    return None


def log_run_end(status):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{RUN_END_TAG} {status} ({datetime.datetime.now().isoformat(timespec='seconds')}) ===\n")
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass


def _tuning_logs():
    """Tuning logs written by this app version, oldest first (archive + current)."""
    files = sorted(glob.glob(os.path.join(LOG_DIR, "tuner_debug_*.log")), key=os.path.getmtime)
    if os.path.isfile(LOG_FILE):
        files.append(LOG_FILE)
    out = []
    for f in files:
        try:
            with open(f, encoding="utf-8", errors="ignore") as fh:
                head = fh.readline()
        except OSError:
            continue
        if f"v{APP_VERSION}" in head and "Sweet-Spot Tuner" in head:
            out.append(f)
    return out


def crash_consistency(since_iso=None):
    """Compares logs that ended without a RUN END line (= interrupted) with the Crash Guard's memory.
    Returns a dict; 'ok' is False when the guard knows fewer locks than there are interrupted logs."""
    interrupted = 0
    logs = []
    for f in _tuning_logs():
        if since_iso:
            try:
                if datetime.datetime.fromtimestamp(os.path.getmtime(f)) < datetime.datetime.fromisoformat(since_iso):
                    continue
            except (OSError, ValueError):
                pass
        try:
            with open(f, encoding="utf-8", errors="ignore") as fh:
                txt = fh.read()
        except OSError:
            continue
        logs.append(f)
        if f != LOG_FILE and RUN_END_TAG not in txt:
            interrupted += 1
    prof = smart_engine.load_profile(WORK_DIR)
    crashes = [c for c in (prof.get("crashes") or []) if isinstance(c, dict)]
    if since_iso:
        crashes = [c for c in crashes if str(c.get("ts", "")) >= since_iso]
    other = int(prof.get("interruptions", 0) or 0)
    return {"logs": len(logs), "interrupted_logs": interrupted, "guard_locks": len(crashes),
            "other_interruptions": other, "ok": len(crashes) + other >= interrupted}


def export_report(dest_zip):
    """Bundles everything a developer needs into one ZIP (logs, report, profile, apply log, summary)."""
    names = ["zen5_tuning_report.json", "cpu_profile.json", "cpu_inflight.json", "sweetspot_values.json",
             "apply_log.txt", "quick_check_report.txt", "BIOS_Manuelle_Werte.txt", "tuner_state.json"]
    cons = crash_consistency()
    summary = [
        f"Ryzen 9000 Sweet-Spot Tuner v{APP_VERSION} - run report",
        f"Created: {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"Tuning logs (this version): {cons['logs']} | interrupted: {cons['interrupted_logs']} | "
        f"Crash Guard locks: {cons['guard_locks']} | other interruptions: {cons['other_interruptions']} | "
        f"consistent: {'yes' if cons['ok'] else 'NO'}",
    ]
    with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("summary.txt", "\n".join(summary) + "\n")
        for n in names:
            pth = os.path.join(WORK_DIR, n)
            if os.path.isfile(pth):
                z.write(pth, n)
        for f in sorted(glob.glob(os.path.join(LOG_DIR, "tuner_debug_*.log")), key=os.path.getmtime)[-60:]:
            z.write(f, "logs/" + os.path.basename(f))
        if os.path.isfile(LOG_FILE):
            z.write(LOG_FILE, "tuner_debug.log")
    return cons


def register_resume_task():
    if os.name != "nt":
        return False
    xml = resume_task_xml()
    xml_path = os.path.join(WORK_DIR, "_resume_task.xml")
    try:
        with open(xml_path, "w", encoding="utf-16") as f:
            f.write(xml)
        r = subprocess.run(
            ["schtasks", "/Create", "/TN", RESUME_TASK_NAME, "/XML", xml_path, "/F"],
            capture_output=True, text=True, errors="replace", timeout=15, creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0
    except Exception:
        return False
    finally:
        try:
            if os.path.exists(xml_path):
                os.remove(xml_path)
        except OSError:
            pass


def clear_resume_request():
    """Called when a run ends in any way (stable, stopped, failed) or the user cancels the auto-resume."""
    try:
        if os.path.exists(RESUME_REQUEST):
            os.remove(RESUME_REQUEST)
    except OSError:
        pass
    if os.name != "nt":
        return True
    try:
        r = subprocess.run(
            ["schtasks", "/Delete", "/TN", RESUME_TASK_NAME, "/F"],
            capture_output=True, text=True, errors="replace", timeout=10, creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Hardware Controller (BridgeDaemon + Stress Runners + BIOS Restore)
# ---------------------------------------------------------------------------
class AutoTuner:
    def __init__(
        self,
        preset="safe",
        goal="balanced",
        co_floor=-50,
        thermal_cap_c=90,
        power_mode="auto",
        manual_limits=None,
        use_prime95=True,
        use_ycruncher=True,
        weak_first=True,
        autostart=True,
        log_cb=None,
        progress_cb=None,
        tele_cb=None,
        core_cb=None,
    ):
        self.preset = preset
        self.goal = goal
        self.co_floor = co_floor
        self.thermal_cap_c = thermal_cap_c
        self.power_mode = power_mode
        self.manual_limits = manual_limits
        self.use_prime95 = use_prime95
        self.use_ycruncher = use_ycruncher
        self.weak_first = weak_first
        self.autostart = autostart

        self._log_cb = log_cb
        self._progress_cb = progress_cb
        self._tele_cb = tele_cb
        self._core_cb = core_cb
        self.stop_event = threading.Event()
        self._daemon = BridgeDaemon()
        atexit.register(self._daemon.close)

        self.smt_stride = 2
        self.limits_writable = True
        self.cppc_ranks = []
        self.bios_co_snapshot = []
        self.bios_limits_snapshot = None
        self.result_plain = None

    def close(self):
        self._daemon.close()

    def stop(self):
        self.stop_event.set()

    def is_aborted(self):
        return self.stop_event.is_set()

    def log(self, msg):
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}\n")
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
        except OSError:
            pass
        if self._log_cb:
            self._log_cb(msg)

    def progress(self, frac, phase, eta_s):
        if self._progress_cb:
            self._progress_cb(frac, phase, eta_s)

    def core_update(self, info):
        if self._core_cb:
            self._core_cb(info)

    def status(self, fast=True):
        cmd = "status_fast" if fast else "status"
        fb = ["--status-fast"] if fast else ["--status"]
        st = self._daemon.request(cmd, fallback_args=fb)
        if st.get("ok") and self._tele_cb:
            self._tele_cb(st)
        return st

    def apply_co_core(self, core_id, val):
        r = self._daemon.request(f"set_co {int(core_id)} {int(val)}", fallback_args=["--set-co", str(core_id), str(val)])
        return bool(r.get("ok"))

    def apply_co_all(self, vec):
        csv = ",".join(str(int(v)) for v in vec)
        r = self._daemon.request(f"set_co_all {csv}", fallback_args=["--set-co-all", csv])
        return bool(r.get("ok"))

    def set_limits(self, ppt_w, tdc_a, edc_a):
        r = self._daemon.request(
            f"set_limits {int(ppt_w)} {int(tdc_a)} {int(edc_a)}",
            fallback_args=["--set-limits", str(int(ppt_w)), str(int(tdc_a)), str(int(edc_a))],
        )
        return bool(r.get("ok"))

    def reset_defaults(self, limits=None):
        lim = limits or smart_engine.STOCK_LIMITS
        r = self._daemon.request(
            f"reset {int(lim[0])} {int(lim[1])} {int(lim[2])}",
            fallback_args=["--reset", str(int(lim[0])), str(int(lim[1])), str(int(lim[2]))],
        )
        return bool(r.get("ok"))

    def restore_bios_snapshot(self):
        """Restores exact starting BIOS CO & PPT/TDC/EDC limits captured before tuning."""
        co = self.bios_co_snapshot
        lim = self.bios_limits_snapshot
        if not co:
            try:
                p = smart_engine.read_json(os.path.join(WORK_DIR, "cpu_profile.json"))
                co = p.get("bios_co_snapshot") or []
                bl = p.get("bios_limits_snapshot")
                if isinstance(bl, list) and len(bl) == 3:
                    lim = tuple(int(x) for x in bl)
            except Exception:
                pass
        ok1 = self.apply_co_all(co) if co else self.reset_defaults()
        ok2 = self.set_limits(*lim) if (lim and self.limits_writable and min(lim) > 0) else True
        return ok1 and ok2

    def check_whea_since(self, epoch_ts):
        iso = datetime.datetime.fromtimestamp(float(epoch_ts), tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        r = self._daemon.request(f"whea_since {iso}", fallback_args=["--whea-since", iso])
        if r.get("ok") and isinstance(r.get("whea"), list):
            return r["whea"]
        return []

    def run_stress(self, mode="full", core=0, seconds=10.0, smt=False, threads=None, sample_cb=None):
        if not os.path.isfile(STRESS_EXE):
            return {"ok": False, "reason": "zen5_stress.exe missing"}
        cmd = [STRESS_EXE, "--mode", str(mode), "--core", str(int(core)), "--seconds", f"{float(seconds):.1f}"]
        if threads is not None and int(threads) > 0:
            cmd += ["--threads", str(int(threads))]
        if smt:
            cmd.append("--smt")

        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        t0 = time.monotonic()
        while proc.poll() is None:
            if self.stop_event.is_set():
                proc.terminate()
                return {"ok": False, "aborted": True, "reason": "Stopped by user"}
            if time.monotonic() - t0 > float(seconds) + 45.0:
                proc.kill()
                return {"ok": False, "reason": "zen5_stress timeout/hang"}
            st = self.status(fast=True)
            if sample_cb and st.get("ok"):
                sample_cb(st)
            time.sleep(0.75)

        out = proc.stdout.read() if proc.stdout else ""
        lines = [l.strip() for l in out.splitlines() if l.strip().startswith("{")]
        if lines:
            try:
                res = json.loads(lines[-1])
                if res.get("eff_mhz", 0) > 1000 and self._tele_cb:
                    self._tele_cb({"max_mhz": res["eff_mhz"]})
                return res
            except Exception:
                pass
        return {"ok": False, "reason": f"zen5_stress exit {proc.returncode}"}

    def run_prime95(self, core_id, seconds):
        return stress_pack.run_prime95_core(
            WORK_DIR, core_id, seconds, stop_event=self.stop_event,
            log_cb=self.log, smt_stride=self.smt_stride,
        )

    def run_ycruncher(self, core_id, seconds, tests=None):
        kw = {"tests": tuple(tests)} if tests else {}
        return stress_pack.run_ycruncher_core(
            WORK_DIR, core_id, seconds, stop_event=self.stop_event,
            log_cb=self.log, smt_stride=self.smt_stride, **kw,
        )

    # ------------------------------------------------------------------ Public Workflows
    def run_tuning(self):
        rotate_log()
        try:
            with open(LOG_FILE, "w", encoding="utf-8") as f:
                f.write(f"=== Ryzen 9000 Sweet-Spot Tuner v{APP_VERSION} ({datetime.datetime.now().isoformat()}) ===\n")
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
        except OSError:
            pass

        info = detect_cpu_info()
        if not info.get("is_supported"):
            raise RuntimeError(
                f"v1.1 currently supports AMD Ryzen 9 9950X (detected: {info.get('brand', 'unknown')}). "
                "More Ryzen 9000 CPUs follow one by one after silicon verification."
            )
        if not info.get("pawnio_ready"):
            raise RuntimeError(info.get("pawnio_error") or "PawnIO driver / RyzenSMU.bin not ready.")

        model_key = info.get("model_key") or "9950X"
        self.smt_stride = int(info.get("smt_stride") or 2)
        self.limits_writable = bool(info.get("pm_layout_known", False)) and bool(info.get("pm_ok", False))
        if not self.limits_writable:
            if info.get("pm_layout_compatible"):
                self.log(
                    f"[i] PM table {info.get('pm_version')} is new (BIOS/AGESA update) but passes every plausibility "
                    "check -> temperatures/power are read in compatibility mode; PPT/TDC/EDC stay as set in BIOS. "
                    "Please send an exported report so this version can be verified."
                )
            else:
                self.log(
                    f"[WARN] PM table {info.get('pm_version')} is not a verified layout -> CO-only mode "
                    "(PPT/TDC/EDC stay as set in BIOS). Please report your BIOS version + zen5_probe report."
                )
        self.cppc_ranks = [int(x) for x in (info.get("cppc_ranks") or [])]
        self.bios_co_snapshot = [int(x) for x in (info.get("bios_co") or [])]
        self.bios_limits_snapshot = (
            int(round(float(info.get("ppt_limit_w") or 0))),
            int(round(float(info.get("tdc_limit_a") or 0))),
            int(round(float(info.get("edc_limit_a") or 0))),
        )
        if min(self.bios_limits_snapshot) <= 0:
            self.bios_limits_snapshot = tuple(smart_engine.STOCK_LIMITS)  # display only; limits stay untouched
        ccds = [c["cores"] for c in (info.get("ccds") or []) if c.get("cores")]
        fmax_mhz = float(info.get("fmax_mhz") or 5750.0)

        self.log(
            f"[i] CPU: {info.get('brand')} | SMU: {info.get('smu_version')} | "
            f"PM Table: {info.get('pm_version')} | AVX-512: {'YES' if info.get('has_avx512') else 'NO'} | "
            f"Fmax: {fmax_mhz:.0f} MHz | BIOS Limits: {self.bios_limits_snapshot}"
        )

        eng = smart_engine.SmartEngine(
            hw=self,
            work_dir=WORK_DIR,
            model_key=model_key,
            preset=self.preset,
            goal=self.goal,
            co_floor=self.co_floor,
            thermal_cap_c=self.thermal_cap_c,
            power_mode=self.power_mode,
            manual_limits=self.manual_limits,
            use_prime95=self.use_prime95,
            use_ycruncher=self.use_ycruncher,
            weak_first=self.weak_first,
            ccds=ccds or None,
            bios_co=self.bios_co_snapshot or None,
            bios_limits=self.bios_limits_snapshot,
            fmax_mhz=fmax_mhz,
            limits_writable=self.limits_writable,
            smt_stride=self.smt_stride,
        )
        res = None
        try:
            with KeepAwake():
                res = eng.search()
        finally:
            # Never leave a half-tested (possibly too aggressive) CO active: unless the run finished
            # stable, restore the exact pre-tuning BIOS CO + limits captured at the start.
            if not (res and res.get("ok") and res.get("stable")):
                ok_r = self.restore_bios_snapshot()
                self.log("[SAFE] Restored pre-tuning BIOS CO/limits." if ok_r else "[WARN] Could not restore BIOS snapshot - reboot to return to BIOS values.")
        if isinstance(res, dict):
            res["fw"] = firmware_id(info)
        self.result_plain = res

        if res.get("ok") and res.get("stable"):
            bios_path = write_bios_manual_file(res)
            self.log(f"[OK] Saved manual AM5 BIOS table -> {os.path.basename(bios_path)}")
            if self.autostart:
                ok_task = install_autostart(res, WORK_DIR)
                self.log("[OK] Registered silent Windows logon & sleep-resume task (Crash Canary + WHEA Self-Healing)." if ok_task
                         else "[WARN] Could not register Windows Task Scheduler entry (run as Administrator).")
            else:
                smart_engine.atomic_write_json(VALUES_FILE, {
                    "cpu": res["cpu"], "model_key": res["model_key"],
                    "co": res["co"], "limits": res["limits"],
                    "bios_co_snapshot": res["bios_co_snapshot"],
                    "bios_limits_snapshot": res["bios_limits_snapshot"],
                    "preset": self.preset, "goal": self.goal,
                    "limits_writable": bool(res.get("limits_writable", True)),
                    "field_backoffs": 0, "crash_count": 0,
                    "last_apply": datetime.datetime.now().isoformat(),
                    "fw": res.get("fw"),
                })
            smart_engine.atomic_write_json(STATE_FILE, {
                "phase": "completed", "result_plain": res, "saved_at": datetime.datetime.now().isoformat(),
            })
            write_result_report(res)
        return res

    def run_check(self, mode="stock", custom_co=None, custom_limits=None, minutes=5):
        """Standalone stability check (stock / tuned / current / custom) with automatic restore."""
        info = detect_cpu_info()
        if not info.get("is_supported"):
            raise RuntimeError(f"Unsupported CPU: {info.get('brand', 'unknown')}.")
        n_cores = int(info.get("physical_cores") or 16)
        self.smt_stride = int(info.get("smt_stride") or 2)
        self.log(f"=== Zen 5 Stability Check ({mode}, {minutes} min) ===")

        self.limits_writable = bool(info.get("pm_layout_known", False))
        pawnio_ok = bool(info.get("pawnio_ready", False))
        if not pawnio_ok and mode != "current":
            raise RuntimeError(
                info.get("pawnio_error")
                or "PawnIO / RyzenSMU.bin is not set up yet (open Stress Pack & PawnIO -> Set up)."
            )

        st_now = self.status(fast=False) or {} if pawnio_ok else {}
        prev_limits = (
            int(round(float(st_now.get("ppt_limit_w") or 230))),
            int(round(float(st_now.get("tdc_limit_a") or 160))),
            int(round(float(st_now.get("edc_limit_a") or 225))),
        )
        rb = self._daemon.request("get_co", fallback_args=["--get-co"]) if pawnio_ok else {}
        co_known = bool(rb.get("ok") and isinstance(rb.get("co"), list))
        prev_co = [int(x) for x in rb["co"]] if co_known else [0] * n_cores

        target_co = [0] * n_cores
        target_lim = smart_engine.STOCK_LIMITS
        if mode == "current":
            target_co = list(prev_co)
            target_lim = prev_limits
        elif mode == "tuned":
            try:
                v = smart_engine.read_json(VALUES_FILE)
                target_co = [int(x) for x in v["co"]]
                lim = v["limits"]
                target_lim = (int(lim["ppt_w"]), int(lim["tdc_a"]), int(lim["edc_a"]))
            except Exception:
                self.result_plain = {"ok": None, "check": True, "mode": mode, "why": "No saved tuned values found."}
                return self.result_plain
        elif mode == "custom":
            target_co = list(custom_co or [0] * n_cores)
            target_lim = tuple(custom_limits or prev_limits)

        if pawnio_ok and mode != "current":
            self.apply_co_all(target_co)
            if self.limits_writable:
                self.set_limits(*target_lim)
        if not pawnio_ok:
            self.log("[CHECK] PawnIO not ready -> testing active BIOS/hardware state as-is (CO & limits unreadable).")
        elif not co_known and mode == "current":
            self.log(f"[CHECK] Testing active BIOS/hardware state as-is (CO readback unavailable) | {target_lim[0]}W / {target_lim[1]}A / {target_lim[2]}A ...")
        else:
            self.log(f"[CHECK] Testing CO {target_co} | {target_lim[0]}W / {target_lim[1]}A / {target_lim[2]}A ...")

        total_s = max(60, int(minutes) * 60)
        # Per-core work dominates (CO instability is a per-core, light-load problem): 70 % per core,
        # split into boost_trap (light 1T at Fmax) + full mix; 12 % core hopping; 18 % all-core.
        per_core_s = max(10, int((total_s * 0.70) / n_cores))
        hop_s = max(20, int(total_s * 0.12))
        all_core_s = max(20, int(total_s * 0.18))
        t0 = time.time()
        max_temp = 0.0
        why = ""
        ok = True

        awake = KeepAwake().__enter__()
        try:
            for c in range(n_cores):
                if self.stop_event.is_set():
                    ok, why = None, "Stopped by user"
                    break
                self.progress(c / (n_cores + 3.0), "hardening", max(0, total_s - int(time.time() - t0)))
                self.core_update({"id": c, "ccd": 0 if c < 8 else 1, "co": target_co[c], "status": "testing"})
                samples = []
                r = self.run_stress(mode="boost_trap", core=c, seconds=max(4, per_core_s * 0.30), sample_cb=lambda s: samples.append(s))
                if r.get("ok"):
                    r = self.run_stress(mode="sha3_keccak", core=c, seconds=max(4, per_core_s * 0.25), sample_cb=lambda s: samples.append(s))
                if r.get("ok"):
                    r = self.run_stress(mode="full", core=c, seconds=max(5, per_core_s * 0.45), sample_cb=lambda s: samples.append(s))
                for s in samples:
                    max_temp = max(max_temp, float(s.get("tdie_c") or 0.0))
                if not r.get("ok"):
                    ok, why = False, f"Core {c} failed {r.get('failed_stage') or r.get('reason')}"
                    self.core_update({"id": c, "ccd": 0 if c < 8 else 1, "co": target_co[c], "status": "adjusted"})
                    break
                whea = self.check_whea_since(t0)
                if whea:
                    ok, why = False, whea[0]["summary"]
                    break
                self.core_update({"id": c, "ccd": 0 if c < 8 else 1, "co": target_co[c], "status": "done"})

            if ok:
                self.log(f"[CHECK] Per-core boost_trap + sha3_keccak + full passed on all {n_cores} cores.")
                self.progress(0.76, "hardening", max(0, total_s - int(time.time() - t0)))
                r_hop = self.run_stress(mode="core_hop", core=-1, seconds=hop_s)
                if not r_hop.get("ok"):
                    ok, why = False, f"Cross-CCD Core-Hopping failed: {r_hop.get('failed_stage') or r_hop.get('reason')}"
                elif self.check_whea_since(t0):
                    ok, why = False, self.check_whea_since(t0)[0]["summary"]
                else:
                    self.log(f"[CHECK] Cross-CCD Core-Hopping passed ({r_hop.get('cycles', 0)} cycles, 0 errors).")

            if ok:
                self.progress(0.88, "hardening", max(0, total_s - int(time.time() - t0)))
                samples = []
                r_all = self.run_stress(mode="full", core=-1, seconds=all_core_s, smt=True, sample_cb=lambda s: samples.append(s))
                for s in samples:
                    max_temp = max(max_temp, float(s.get("tdie_c") or 0.0))
                if not r_all.get("ok"):
                    ok, why = False, f"All-core AVX-512 check failed: {r_all.get('failed_stage') or r_all.get('reason')}"
                elif self.check_whea_since(t0):
                    ok, why = False, self.check_whea_since(t0)[0]["summary"]
                else:
                    self.log(f"[CHECK] All-core AVX-512 soak passed ({r_all.get('cycles', 0)} cycles, 0 errors).")
        finally:
            awake.__exit__(None, None, None)
            if pawnio_ok and mode != "current":
                if mode == "tuned" and ok:
                    self.apply_co_all(target_co)
                    if self.limits_writable:
                        self.set_limits(*target_lim)
                else:
                    self.apply_co_all(prev_co)
                    if self.limits_writable:
                        self.set_limits(*prev_limits)

        elapsed_min = round((time.time() - t0) / 60.0, 1)
        if ok is True:
            self.log(f"=== CHECK PASS ({elapsed_min:.1f} min, max {max_temp:.1f} °C, 0 errors, 0 WHEA) ===")
        elif ok is None:
            self.log(f"=== CHECK STOPPED ({why}, {elapsed_min:.1f} min) ===")
        else:
            self.log(f"=== CHECK FAIL ({why}, max {max_temp:.1f} °C, {elapsed_min:.1f} min) ===")
        self.progress(1.0 if ok else 0.0, "completed" if ok else "baseline", 0)
        self.result_plain = {
            "ok": ok, "check": True, "mode": mode, "minutes": minutes,
            "co": target_co if (pawnio_ok and co_known) else None,
            "limits": {"ppt_w": target_lim[0], "tdc_a": target_lim[1], "edc_a": target_lim[2]} if pawnio_ok else None,
            "max_temp": round(max_temp, 1), "why": why,
        }
        return self.result_plain

    def keep_checked_values(self):
        r = self.result_plain
        if not r or not r.get("ok") or not r.get("co") or not r.get("limits"):
            return False
        self.apply_co_all(r["co"])
        lim = r["limits"]
        if self.limits_writable:
            self.set_limits(lim["ppt_w"], lim["tdc_a"], lim["edc_a"])
        if self.autostart:
            install_autostart(r, WORK_DIR)
        write_bios_manual_file(r)
        return True
