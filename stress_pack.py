r"""Precision Stress Pack & PawnIO manager for Ryzen 9000 Sweet-Spot Tuner.
Mirrors stress_pack.py / ai_pack.py from SpawnItems portfolio:
  - Keeps third-party tools (Prime95, y-cruncher) and signed PawnIO / RyzenSMU.bin outside Git.
  - Auto-detects native Zen 5 / Zen 4 AVX-512 y-cruncher binaries (25-ZN5 / 22-ZN4 ~ Kizuna) for brutal VT3/BKT/BBP/SFTv4 bursts.
  - Runs Prime95 and y-cruncher completely hidden (no window, no tray icon) pinned to the exact core; their
    live progress is streamed only into the tuner's technical log (log_cb).
  - 1-click official downloader for PawnIO, RyzenSMU.bin, Prime95 & y-cruncher.
"""
import ctypes
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

CREATE_NO_WINDOW = 0x08000000
UA_HDR = {"User-Agent": "Ryzen9000-SweetSpot-Tuner/1.1.6"}

PAWNIO_API_URL = "https://api.github.com/repos/namazso/PawnIO.Setup/releases/latest"
PAWNIO_FALLBACK_URL = "https://github.com/namazso/PawnIO.Setup/releases/latest/download/PawnIO_setup.exe"
PAWNIO_MOD_API_URL = "https://api.github.com/repos/namazso/PawnIO.Modules/releases/latest"
PAWNIO_MOD_LATEST = "https://github.com/namazso/PawnIO.Modules/releases/latest"   # redirect -> /tag/<ver>
PRIME95_PAGE_URL = "https://www.mersenne.org/download/"
PRIME95_FALLBACK_URLS = (  # verified 2026-12-07: mersenne.org links to download.mersenne.ca
    "https://download.mersenne.ca/gimps/v30/30.19/p95v3019b20.win64.zip",
    "https://www.mersenne.org/download/software/v30/30.19/p95v3019b20.win64.zip",
)
YCRUNCHER_API_URL = "https://api.github.com/repos/Mysticial/y-cruncher/releases/latest"
YCRUNCHER_LATEST = "https://github.com/Mysticial/y-cruncher/releases/latest"        # redirect -> /tag/<ver>
PAWNIO_OK_EXIT = (0, 1641, 3010)
# Last-resort pinned downloads (verified reachable 2026-12-07) for when both the GitHub API and the
# /releases/latest page are unavailable (rate limit, proxy). Newer releases are still preferred.
PAWNIO_MOD_PINNED = "https://github.com/namazso/PawnIO.Modules/releases/download/0.2.12/release_0_2_12.zip"
YCRUNCHER_PINNED = (
    "https://github.com/Mysticial/y-cruncher/releases/download/v0.8.7.9547b/y-cruncher.v0.8.7.9547b.zip",
    "https://cdn.numberworld.org/y-cruncher-downloads/y-cruncher%20v0.8.7.9547b.zip",
)   # 3010 = ERROR_SUCCESS_REBOOT_REQUIRED (installer silent mode)
YCRUNCHER_PAGE_URL = "http://www.numberworld.org/y-cruncher/"

P95_ERR_RE = re.compile(
    r"(FATAL ERROR|Hardware failure|ROUND OFF|ILLEGAL SUMOUT|SUM\(INPUTS\)|Possible hardware|"
    r"TORTURE TEST FAILED|\b[1-9]\d*\s+errors?\b)",
    re.IGNORECASE,
)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
YC_RUN_RE = re.compile(r"Running\s+([A-Za-z0-9_.-]+)\s*:\s*(.+)")
YC_ERR_RE = re.compile(r"(error|fail|mismatch|exception|incorrect|corrupt|coefficient)", re.IGNORECASE)


def prime95_dir(work_dir):
    return os.path.join(work_dir, "prime95")


def ycruncher_dir(work_dir):
    return os.path.join(work_dir, "ycruncher")


def pawnio_dir(work_dir):
    return os.path.join(work_dir, "pawnio")


def _read_text(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


def find_prime95(work_dir):
    p = os.path.join(prime95_dir(work_dir), "prime95.exe")
    return p if os.path.isfile(p) else None


def find_ycruncher(work_dir):
    """Prefers native Zen 5 (25-ZN5) -> Zen 4 (22-ZN4 ~ Kizuna) AVX-512 binary, else y-cruncher.exe."""
    d = ycruncher_dir(work_dir)
    for tag in ("zn5", "zn4", "kizuna", "zn2"):
        for sub in (os.path.join(d, "Binaries"), d):
            if os.path.isdir(sub):
                for fname in sorted(os.listdir(sub), reverse=True):
                    low = fname.lower()
                    if low.endswith(".exe") and tag in low:
                        return os.path.join(sub, fname)
    for name in ("y-cruncher.exe",):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def find_local_import_candidates(work_dir):
    """Dev convenience only: offers to import Prime95 / y-cruncher that already exist in a sibling tool folder
    (e.g. another SpawnItems tuner). Nothing depends on these paths; on a tester PC they simply don't exist."""
    parent = os.path.dirname(os.path.abspath(work_dir))
    cands = {"prime95": None, "ycruncher": None}
    try:
        siblings = sorted(d for d in os.listdir(parent) if os.path.isdir(os.path.join(parent, d)))
    except OSError:
        siblings = []
    for d in siblings:
        if os.path.abspath(os.path.join(parent, d)) == os.path.abspath(work_dir):
            continue
        for sub in ("prime95", os.path.join("tools", "prime95")):
            p = os.path.join(parent, d, sub, "prime95.exe")
            if cands["prime95"] is None and os.path.isfile(p):
                cands["prime95"] = os.path.dirname(p)
        for sub in ("ycruncher", "y-cruncher"):
            p = os.path.join(parent, d, sub, "y-cruncher.exe")
            if cands["ycruncher"] is None and os.path.isfile(p):
                cands["ycruncher"] = os.path.dirname(p)
    return cands


def status(work_dir):
    stress = os.path.join(work_dir, "zen5_stress.exe")
    bridge = os.path.join(work_dir, "zen5_smu_bridge.exe")
    p95 = find_prime95(work_dir)
    yc = find_ycruncher(work_dir)

    dll = None
    for cand in (
        os.path.join(pawnio_dir(work_dir), "PawnIOLib.dll"),
        os.path.join(work_dir, "PawnIOLib.dll"),
        r"C:\Program Files\PawnIO\PawnIOLib.dll",
        r"C:\Program Files (x86)\PawnIO\PawnIOLib.dll",
    ):
        if os.path.isfile(cand):
            dll = cand
            break

    mod = None
    for cand in (
        os.path.join(pawnio_dir(work_dir), "RyzenSMU.bin"),
        os.path.join(work_dir, "RyzenSMU.bin"),
        r"C:\Program Files\PawnIO\modules\RyzenSMU.bin",
        r"C:\Program Files\PawnIO\RyzenSMU.bin",
    ):
        if os.path.isfile(cand):
            mod = cand
            break

    return {
        "stress_ok": os.path.isfile(stress),
        "bridge_ok": os.path.isfile(bridge),
        "prime95_ok": p95 is not None,
        "prime95_path": p95 or "",
        "ycruncher_ok": yc is not None,
        "ycruncher_path": yc or "",
        "pawnio_dll": dll or "",
        "ryzensmu_mod": mod or "",
        "pawnio_ok": bool(dll and mod),
        "local_candidates": find_local_import_candidates(work_dir),
    }


def import_folder(work_dir, kind, src_dir):
    dst = prime95_dir(work_dir) if kind == "prime95" else ycruncher_dir(work_dir)
    if not src_dir or not os.path.isdir(src_dir):
        return False, "Source folder not found."
    if os.path.abspath(src_dir) == os.path.abspath(dst):
        return True, "Already in place."
    os.makedirs(dst, exist_ok=True)
    for item in os.listdir(src_dir):
        s = os.path.join(src_dir, item)
        d = os.path.join(dst, item)
        if os.path.isdir(s):
            if os.path.exists(d):
                shutil.rmtree(d)
            shutil.copytree(s, d)
        else:
            shutil.copy2(s, d)
    ok = (find_prime95(work_dir) is not None) if kind == "prime95" else (find_ycruncher(work_dir) is not None)
    return (True, f"{kind} imported into {dst}.") if ok else (False, f"{kind} executable not found in selected folder.")


# ---------------------------------------------------------------------------------------------------------
# Network layer. Python on Windows trusts only the root certificates that are ALREADY in the Windows store;
# Windows itself downloads missing roots on demand (automatic root update), Python never does. Sites with
# newer chains (download.mersenne.ca: Let's Encrypt YR1 -> ISRG Root YR -> ISRG Root X1; www.mersenne.org:
# Sectigo R46) therefore fail with CERTIFICATE_VERIFY_FAILED on PCs that never visited such a site in Edge.
# Fix: 1) Windows store + certifi bundle (if bundled), 2) on a certificate error fall back to the Windows TLS
# stack (curl.exe, then PowerShell) which verifies the certificate itself and fetches missing roots.
# Certificate checking is never switched off.
# ---------------------------------------------------------------------------------------------------------
_SSL_CTX = None


def _ssl_context():
    global _SSL_CTX
    if _SSL_CTX is None:
        ctx = ssl.create_default_context()          # Windows: ROOT + CA system stores
        try:
            import certifi                           # Mozilla bundle, frozen into the EXE by PyInstaller's hook
            ctx.load_verify_locations(certifi.where())
        except Exception:
            pass
        _SSL_CTX = ctx
    return _SSL_CTX


def _urlopen(req, timeout):
    return urllib.request.urlopen(req, timeout=timeout, context=_ssl_context())


def _is_cert_error(e):
    if isinstance(e, ssl.SSLCertVerificationError):
        return True
    if isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), ssl.SSLError):
        return True
    return "CERTIFICATE_VERIFY_FAILED" in str(e)


def _win_exe(name):
    p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", name)
    return p if os.path.isfile(p) else None


def _win_download(url, dst_path, timeout):
    """Download via the Windows TLS stack (Schannel). Returns None on success, else an error text."""
    errors = []
    curl = _win_exe("curl.exe")
    if curl:
        base = [curl, "-sS", "-L", "--fail", "--retry", "2", "--connect-timeout", "20", "--max-time", str(int(timeout) + 120),
                "-A", UA_HDR["User-Agent"], "-o", dst_path, url]
        for extra in (["--ssl-revoke-best-effort"], []):       # option unknown on very old curl.exe -> retry without
            try:
                r = subprocess.run(base[:1] + extra + base[1:], capture_output=True, text=True, errors="replace",
                                   timeout=int(timeout) + 150, creationflags=CREATE_NO_WINDOW)
                if r.returncode == 0 and os.path.isfile(dst_path) and os.path.getsize(dst_path) > 0:
                    return None
                errors.append(f"curl.exe {r.returncode}: {(r.stderr or '').strip()[:160]}")
            except Exception as e:
                errors.append(f"curl.exe: {e}")
    ps = _win_exe(os.path.join("WindowsPowerShell", "v1.0", "powershell.exe"))
    if ps:
        env = dict(os.environ, SST_URL=url, SST_OUT=dst_path, SST_UA=UA_HDR["User-Agent"])
        cmd = ("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
               "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; "
               "Invoke-WebRequest -UseBasicParsing -Uri $env:SST_URL -OutFile $env:SST_OUT -UserAgent $env:SST_UA")
        try:
            r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                               capture_output=True, text=True, errors="replace", env=env, timeout=int(timeout) + 150,
                               creationflags=CREATE_NO_WINDOW)
            if r.returncode == 0 and os.path.isfile(dst_path) and os.path.getsize(dst_path) > 0:
                return None
            errors.append(f"PowerShell {r.returncode}: {(r.stderr or '').strip()[:160]}")
        except Exception as e:
            errors.append(f"PowerShell: {e}")
    return "; ".join(errors) or "no Windows download tool available"


def _cert_fallback_error(e, win_err):
    return RuntimeError(f"certificate check failed in Python ({e}); Windows download also failed ({win_err}). "
                        "Check the PC's date/time, antivirus HTTPS scanning or proxy, then retry.")


def _http_get_text(url, timeout=20):
    req = urllib.request.Request(url, headers=UA_HDR)
    try:
        with _urlopen(req, timeout) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except Exception as e:
        if not (_is_cert_error(e) and os.name == "nt"):
            raise
        fd, tmp = tempfile.mkstemp(suffix=".txt")
        os.close(fd)
        try:
            err = _win_download(url, tmp, timeout)
            if err:
                raise _cert_fallback_error(e, err)
            with open(tmp, "rb") as f:
                return f.read().decode("utf-8", errors="ignore")
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _download_file(url, dst_path, progress=None, label="", timeout=60):
    tmp = dst_path + ".part"
    req = urllib.request.Request(url, headers=UA_HDR)
    try:
        with _urlopen(req, timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(tmp, "wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress and total > 0:
                        progress(min(0.99, done / total), f"{label} ({done / 1048576:.1f} / {total / 1048576:.1f} MB)")
        os.replace(tmp, dst_path)
        return done
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        if not (_is_cert_error(e) and os.name == "nt"):
            raise
        if progress:
            progress(0.5, f"{label} (Windows download …)")
        err = _win_download(url, tmp, timeout)
        if err:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            raise _cert_fallback_error(e, err)
        os.replace(tmp, dst_path)
        return os.path.getsize(dst_path)


def _github_asset_url(api_url, predicate, fallback_url):
    try:
        data = json.loads(_http_get_text(api_url, timeout=15))
        for a in data.get("assets", []):
            name = (a.get("name") or "").lower()
            dl = a.get("browser_download_url") or ""
            if dl and predicate(name):
                return dl
    except Exception:
        pass
    return fallback_url


def _latest_tag_via_redirect(latest_url, timeout=15):
    """github.com/<repo>/releases/latest redirects to /releases/tag/<tag> - works without the rate-limited API."""
    try:
        req = urllib.request.Request(latest_url, headers=UA_HDR, method="HEAD")
        with _urlopen(req, timeout) as resp:
            final = resp.geturl()
        if "/releases/tag/" in final:
            return final.rsplit("/releases/tag/", 1)[1].strip("/")
    except Exception:
        pass
    return None


def _extract_zip_clean(zip_path, target_dir):
    if os.path.isdir(target_dir):
        shutil.rmtree(target_dir, ignore_errors=True)
    os.makedirs(target_dir, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                dest = os.path.abspath(os.path.join(tmpdir, member.filename))
                if not dest.startswith(os.path.abspath(tmpdir) + os.sep) and dest != os.path.abspath(tmpdir):
                    raise RuntimeError(f"Unsafe zip entry: {member.filename}")
            zf.extractall(tmpdir)
        entries = os.listdir(tmpdir)
        src_root = os.path.join(tmpdir, entries[0]) if (len(entries) == 1 and os.path.isdir(os.path.join(tmpdir, entries[0]))) else tmpdir
        for item in os.listdir(src_root):
            s = os.path.join(src_root, item)
            d = os.path.join(target_dir, item)
            if os.path.isdir(s):
                shutil.copytree(s, d)
            else:
                shutil.copy2(s, d)


def download_ryzensmu_module(work_dir, progress=None, log=None):
    dst_dir = pawnio_dir(work_dir)
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, "RyzenSMU.bin")
    try:
        bin_url = _github_asset_url(PAWNIO_MOD_API_URL, lambda n: n == "ryzensmu.bin", None)
        if bin_url:
            if log:
                log(f"[PawnIO] Downloading signed RyzenSMU.bin ({bin_url}) ...")
            size = _download_file(bin_url, dst, progress=progress, label="RyzenSMU.bin", timeout=30)
            return True, f"RyzenSMU.bin ready ({size} bytes)."

        zip_url = _github_asset_url(PAWNIO_MOD_API_URL, lambda n: n.endswith(".zip"), None)
        if zip_url:
            if log:
                log(f"[PawnIO] Downloading PawnIO.Modules bundle ({os.path.basename(zip_url)}) ...")
            with tempfile.TemporaryDirectory() as tmpdir:
                zpath = os.path.join(tmpdir, "modules.zip")
                _download_file(zip_url, zpath, progress=progress, label="PawnIO.Modules", timeout=45)
                with zipfile.ZipFile(zpath, "r") as zf:
                    match = next((m for m in zf.namelist() if os.path.basename(m).lower() == "ryzensmu.bin"), None)
                    if not match:
                        return False, "RyzenSMU.bin not found inside PawnIO.Modules release zip."
                    data = zf.read(match)
            with open(dst, "wb") as out:
                out.write(data)
            return True, f"RyzenSMU.bin extracted ({len(data)} bytes)."

        tag = _latest_tag_via_redirect(PAWNIO_MOD_LATEST)
        if tag:
            zip_url = f"https://github.com/namazso/PawnIO.Modules/releases/download/{tag}/release_{tag.replace('.', '_')}.zip"
        else:
            zip_url = PAWNIO_MOD_PINNED
        if log:
            log(f"[PawnIO] GitHub API unavailable - using {os.path.basename(zip_url)} ...")
        with tempfile.TemporaryDirectory() as tmpdir:
            zpath = os.path.join(tmpdir, "modules.zip")
            _download_file(zip_url, zpath, progress=progress, label="PawnIO.Modules", timeout=45)
            with zipfile.ZipFile(zpath, "r") as zf:
                match = next((m for m in zf.namelist() if os.path.basename(m).lower() == "ryzensmu.bin"), None)
                if not match:
                    return False, "RyzenSMU.bin not found inside PawnIO.Modules release zip."
                data = zf.read(match)
        with open(dst, "wb") as out:
            out.write(data)
        return True, f"RyzenSMU.bin extracted ({len(data)} bytes)."
    except Exception as e:
        return False, f"RyzenSMU.bin download failed: {e}"


def install_pawnio(work_dir, progress=None, log=None):
    st = status(work_dir)
    try:
        if not st.get("pawnio_dll"):
            url = _github_asset_url(PAWNIO_API_URL, lambda n: n.endswith(".exe") and "pawnio" in n, PAWNIO_FALLBACK_URL)
            if log:
                log(f"[PawnIO] Downloading official PawnIO installer ({url}) ...")
            if progress:
                progress(0.05, "Downloading PawnIO_setup.exe …")
            installed_ok = False
            try:
                with tempfile.TemporaryDirectory() as tmpdir:
                    setup_exe = os.path.join(tmpdir, "PawnIO_setup.exe")
                    _download_file(url, setup_exe, progress=lambda f, t: progress(0.05 + f * 0.55, t) if progress else None,
                                   label="PawnIO_setup.exe", timeout=60)
                    if progress:
                        progress(0.68, "Installing signed PawnIO driver …")
                    r = subprocess.run(
                        [setup_exe, "-install", "-silent"],
                        capture_output=True, text=True, errors="replace", timeout=90,
                        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                    )
                    installed_ok = (r.returncode in PAWNIO_OK_EXIT)
                    if r.returncode in (1641, 3010) and log:
                        log("[PawnIO] Installed - Windows reports a restart is required before the driver can load.")
            except Exception as dl_err:
                if log:
                    log(f"[WARN] Direct PawnIO download failed ({dl_err}); trying winget fallback ...")

            if not installed_ok:
                r = subprocess.run(
                    ["winget", "install", "-e", "--id", "namazso.PawnIO", "--silent",
                     "--accept-package-agreements", "--accept-source-agreements"],
                    capture_output=True, text=True, errors="replace", timeout=120,
                    creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                if r.returncode not in PAWNIO_OK_EXIT and not status(work_dir).get("pawnio_dll"):
                    return False, f"PawnIO install failed (exit {r.returncode})."

        if not status(work_dir).get("ryzensmu_mod"):
            if progress:
                progress(0.80, "Downloading signed RyzenSMU.bin …")
            ok_mod, msg_mod = download_ryzensmu_module(
                work_dir,
                progress=lambda f, t: progress(0.80 + f * 0.18, t) if progress else None,
                log=log,
            )
            if not ok_mod:
                return False, msg_mod

        if progress:
            progress(1.0, "PawnIO ready.")
        st2 = status(work_dir)
        if st2.get("pawnio_ok"):
            return True, "PawnIO driver + RyzenSMU.bin installed and ready."
        return False, "PawnIO installed, but PawnIOLib.dll was not detected yet (restart as Administrator)."
    except Exception as e:
        return False, f"PawnIO setup failed: {e}"


def install_prime95(work_dir, progress=None, log=None):
    try:
        urls = []
        try:
            html = _http_get_text(PRIME95_PAGE_URL, timeout=15)
            # standard program only (".win64.zip"), never the ".win64.service.zip" variant
            for m in re.finditer(r'https?://[^\s"\'<>]+p95v\d+b\d+\.win64\.zip', html, re.IGNORECASE):
                if m.group(0) not in urls:
                    urls.append(m.group(0))
            for m in re.finditer(r'/download/software/[^\s"\'<>]+p95v\d+b\d+\.win64\.zip', html, re.IGNORECASE):
                u = "https://www.mersenne.org" + m.group(0)
                if u not in urls:
                    urls.append(u)
        except Exception:
            pass
        urls += [u for u in PRIME95_FALLBACK_URLS if u not in urls]
        with tempfile.TemporaryDirectory() as tmpdir:
            zpath = os.path.join(tmpdir, "prime95.zip")
            last_err = None
            for url in urls:
                try:
                    if log:
                        log(f"[Prime95] Downloading official archive ({url}) ...")
                    _download_file(url, zpath, progress=lambda f, t: progress(f * 0.85, t) if progress else None,
                                   label="Prime95", timeout=90)
                    with zipfile.ZipFile(zpath) as zt:
                        if not any(os.path.basename(n).lower() == "prime95.exe" for n in zt.namelist()):
                            raise RuntimeError("archive does not contain prime95.exe")
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    if log:
                        log(f"[Prime95] {url} failed: {e}")
            if last_err is not None:
                raise last_err
            if progress:
                progress(0.90, "Extracting Prime95 …")
            _extract_zip_clean(zpath, prime95_dir(work_dir))
        if find_prime95(work_dir):
            if progress:
                progress(1.0, "Prime95 ready.")
            return True, "Prime95 downloaded and ready."
        return False, "Archive extracted, but prime95.exe was not found."
    except Exception as e:
        return False, f"Prime95 download failed: {e}"


def install_ycruncher(work_dir, progress=None, log=None):
    try:
        url = _github_asset_url(
            YCRUNCHER_API_URL,
            lambda n: n.endswith(".zip") and "y-cruncher" in n and "linux" not in n and "static" not in n,
            None,
        )
        if not url:
            try:
                html = _http_get_text(YCRUNCHER_PAGE_URL, timeout=15)
                m = re.search(r'https?://[^\s"\']+y-cruncher[^\s"\']+\.zip', html, re.IGNORECASE)
                if m:
                    url = m.group(0)
            except Exception:
                pass
        if not url:
            tag = _latest_tag_via_redirect(YCRUNCHER_LATEST)
            if tag:
                url = f"https://github.com/Mysticial/y-cruncher/releases/download/{tag}/y-cruncher.{tag}.zip"
        urls = ([url] if url else []) + [u for u in YCRUNCHER_PINNED if u != url]
        with tempfile.TemporaryDirectory() as tmpdir:
            zpath = os.path.join(tmpdir, "ycruncher.zip")
            last_err = None
            for u in urls:
                try:
                    if log:
                        log(f"[y-cruncher] Downloading official archive ({u}) ...")
                    _download_file(u, zpath, progress=lambda f, t: progress(f * 0.85, t) if progress else None,
                                   label="y-cruncher", timeout=180)
                    with zipfile.ZipFile(zpath) as zt:
                        if not any(n.lower().endswith(".exe") for n in zt.namelist()):
                            raise RuntimeError("archive contains no executable")
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    if log:
                        log(f"[y-cruncher] {u} failed: {e}")
            if last_err is not None:
                raise last_err
            if progress:
                progress(0.90, "Extracting y-cruncher …")
            _extract_zip_clean(zpath, ycruncher_dir(work_dir))
        if find_ycruncher(work_dir):
            if progress:
                progress(1.0, "y-cruncher ready.")
            return True, "y-cruncher downloaded and ready."
        return False, "Archive extracted, but y-cruncher executable was not found."
    except Exception as e:
        return False, f"y-cruncher download failed: {e}"


def install_all(work_dir, progress=None, log=None):
    msgs = []
    ok1, m1 = install_pawnio(work_dir, progress=lambda f, t: progress(f * 0.35, t) if progress else None, log=log)
    msgs.append(m1)
    ok2, m2 = install_prime95(work_dir, progress=lambda f, t: progress(0.35 + f * 0.30, t) if progress else None, log=log)
    msgs.append(m2)
    ok3, m3 = install_ycruncher(work_dir, progress=lambda f, t: progress(0.65 + f * 0.35, t) if progress else None, log=log)
    msgs.append(m3)
    return (ok1 and ok2 and ok3), " | ".join(msgs)


install_all_packs = install_all


def remove_pack(work_dir, kind):
    d = prime95_dir(work_dir) if kind == "prime95" else ycruncher_dir(work_dir)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    return True


# ---------------------------------------------------------------------------
# Win32 Affinity, CPU-Time & Silent Window Suppression Helpers
# ---------------------------------------------------------------------------
def _set_proc_affinity(pid, logical_cpus):
    if os.name != "nt":
        return
    mask = 0
    for c in logical_cpus:
        if 0 <= c < 64:
            mask |= (1 << c)
    if not mask:
        return
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x0200 | 0x0400, False, int(pid))
    if h:
        try:
            k32.SetProcessAffinityMask(h, ctypes.c_size_t(mask))
        finally:
            k32.CloseHandle(h)


def _proc_cpu_seconds(pid):
    if os.name != "nt":
        return None
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x0400 | 0x1000, False, int(pid))
    if not h:
        return None
    try:
        ct = ctypes.c_uint64()
        et = ctypes.c_uint64()
        kt = ctypes.c_uint64()
        ut = ctypes.c_uint64()
        if k32.GetProcessTimes(h, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
            return (kt.value + ut.value) / 1e7
        return None
    finally:
        k32.CloseHandle(h)


def _hidden_startupinfo():
    if os.name != "nt":
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


def _hide_process_windows(pid):
    if os.name != "nt":
        return
    try:
        u32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        target = int(pid)

        def _cb(hwnd, _lp):
            p = ctypes.c_uint32()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value == target and u32.IsWindowVisible(hwnd):
                u32.ShowWindow(hwnd, 0)
            return True

        u32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Prime95 Runner (hidden 4-21K SSE Small FFT at peak single-core boost; window suppressed every 250 ms)
# ---------------------------------------------------------------------------
def run_prime95_core(work_dir, core_id, seconds, stop_event=None, fft_min=4, fft_max=21, log_cb=None, smt_stride=2):
    exe = find_prime95(work_dir)
    if not exe:
        return {"ok": True, "skipped": True, "reason": "Prime95 not installed"}

    stride = smt_stride if smt_stride in (1, 2) else 2
    logical_cpu = core_id * stride
    pdir = os.path.dirname(exe)
    prime_txt = os.path.join(pdir, "prime.txt")
    local_txt = os.path.join(pdir, "local.txt")
    res_file = os.path.join(pdir, "results.txt")
    try:
        if os.path.exists(res_file):
            os.remove(res_file)
    except OSError:
        pass

    with open(prime_txt, "w", encoding="ascii") as f:
        f.write(
            "V24OptionsConverted=1\nWGUID_version=2\nStressTester=1\nUsePrimenet=0\n"
            "StartMinimized=1\nTrayIcon=0\nNoIcon=1\nHideIcon=1\nMergeWindows=1\n"
            f"MinTortureFFT={fft_min}\nMaxTortureFFT={fft_max}\n"
            "TortureMem=0\nTortureTime=1\nTortureThreads=1\nTortureWeak=0\nBlendMemory=0\n"
        )
    with open(local_txt, "w", encoding="ascii") as f:
        f.write(
            "CpuSupportsAVX=0\nCpuSupportsAVX2=0\nCpuSupportsFMA3=0\nCpuSupportsAVX512F=0\n"
            "HideIcon=1\nTrayIcon=0\n"
        )

    proc = None
    try:
        if log_cb:
            log_cb(f"   [Prime95 C{core_id}] Starting silent {fft_min}-{fft_max}K SSE Small FFT ({seconds:.0f}s) ...")
        proc = subprocess.Popen(
            [exe, "-t"], cwd=pdir,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            startupinfo=_hidden_startupinfo(),
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        _set_proc_affinity(proc.pid, [logical_cpu])
        for _ in range(10):
            if proc.poll() is not None:
                break
            _hide_process_windows(proc.pid)
            time.sleep(0.05)

        t0 = time.monotonic()
        last_cpu = 0.0
        last_t = t0
        stall_strikes = 0
        seen_lines = 0
        while True:
            now = time.monotonic()
            elapsed = now - t0
            if elapsed >= seconds:
                break
            if stop_event and stop_event.is_set():
                return {"ok": False, "aborted": True, "reason": "Stopped by user"}
            _hide_process_windows(proc.pid)
            if proc.poll() is not None:
                return {"ok": False, "reason": f"Prime95 exited early (code {proc.returncode}) on core {core_id}"}
            if os.path.exists(res_file):
                try:
                    txt = _read_text(res_file)
                    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
                    if log_cb and len(lines) > seen_lines:
                        for ln in lines[seen_lines:]:
                            log_cb(f"   [Prime95 C{core_id}] {ln[:110]}")
                        seen_lines = len(lines)
                    m = P95_ERR_RE.search(txt)
                    if m:
                        return {"ok": False, "reason": f"Prime95 error on core {core_id}: {m.group(0)}"}
                except OSError:
                    pass
            if now - last_t >= 2.0:
                cpu_s = _proc_cpu_seconds(proc.pid)
                if cpu_s is not None and elapsed >= 3.0:
                    rate = (cpu_s - last_cpu) / max(0.1, now - last_t)
                    if rate < 0.25:
                        stall_strikes += 1
                        if stall_strikes >= 3:
                            return {"ok": False, "reason": f"Prime95 worker stalled on core {core_id}"}
                    else:
                        stall_strikes = 0
                if cpu_s is not None:
                    last_cpu = cpu_s
                last_t = now
            time.sleep(0.25)

        total_cpu = _proc_cpu_seconds(proc.pid) or seconds
        if os.path.exists(res_file):
            txt = _read_text(res_file)
            m = P95_ERR_RE.search(txt)
            if m:
                return {"ok": False, "reason": f"Prime95 error on core {core_id}: {m.group(0)}"}
        if seconds >= 10 and total_cpu < seconds * 0.50:
            return {"ok": False, "reason": f"Prime95 CPU time too low on core {core_id}"}
        el = round(time.monotonic() - t0, 1)
        if log_cb:
            log_cb(f"   [Prime95 C{core_id}] PASS ({fft_min}-{fft_max}K SSE, CPU {total_cpu:.1f}s / {el:.1f}s, 0 errors)")
        return {"ok": True, "engine": "prime95", "core": core_id, "elapsed_s": el}
    finally:
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=4)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# y-cruncher Zen 5 Native AVX-512 Runner (BKT / BBP / SFTv4 / VT3)
# ---------------------------------------------------------------------------
def _yc_status(text):
    t = text.lower()
    if YC_ERR_RE.search(t) and "0 errors" not in t:
        return "failed"
    if "passed" in t:
        return "passed"
    return "progress"


def run_ycruncher_core(work_dir, core_id, seconds, stop_event=None, tests=("BKT", "BBP", "SFTv4", "N63", "VT3"), log_cb=None, smt_stride=2):
    """Runs y-cruncher hidden (console app, CREATE_NO_WINDOW, output redirected) pinned to physical core_id.
    Streams every finished test ("BKT: Passed ...") live into log_cb. Judges output strictly after
    'Allocating Memory'. Config/tool problems are reported as skipped (tool_error) - never as a CPU error."""
    exe = find_ycruncher(work_dir)
    if not exe:
        return {"ok": True, "skipped": True, "reason": "y-cruncher not installed"}

    stride = smt_stride if smt_stride in (1, 2) else 2
    logical_cpu = core_id * stride
    cfg_path = os.path.join(work_dir, f"_yc_core{core_id}.cfg")
    test_items = "\n".join(f'            "{t}"' for t in tests)
    per_test = max(3, int(seconds // max(1, len(tests))))
    cfg_text = (
        '{\n'
        '    Action : "StressTest"\n'
        '    StressTest : {\n'
        '        AllocateLocally : "true"\n'
        f'        LogicalCores : [{logical_cpu}]\n'
        '        TotalMemory : 536870912\n'
        f'        SecondsPerTest : {per_test}\n'
        f'        SecondsTotal : {int(seconds)}\n'
        '        StopOnError : "true"\n'
        '        Tests : [\n'
        f'{test_items}\n'
        '        ]\n'
        '    }\n'
        '}\n'
    )
    with open(cfg_path, "w", encoding="ascii") as f:
        f.write(cfg_text)

    proc = None
    out_path = os.path.join(work_dir, f"_yc_core{core_id}.out")
    out_fh = None
    seen = set()

    def _stream(text):
        if not log_cb:
            return
        mk = text.find("Allocating Memory")
        if mk < 0:
            return
        for ln in text[mk:].splitlines():
            m = YC_RUN_RE.search(ln.strip())
            if m and _yc_status(m.group(2)) != "progress":
                entry = f"{m.group(1)}: {' '.join(m.group(2).split())}"
                if entry not in seen:
                    seen.add(entry)
                    log_cb(f"   [y-cruncher C{core_id}] {entry[:110]}")

    try:
        t0 = time.monotonic()
        if log_cb:
            log_cb(f"   [y-cruncher C{core_id}] Starting silent {'/'.join(tests)} ({os.path.basename(exe)}, {seconds:.0f}s) ...")
        out_fh = open(out_path, "w", encoding="utf-8", errors="ignore")
        proc = subprocess.Popen(
            [exe, "skip-warnings", "config", cfg_path],
            cwd=os.path.dirname(exe),
            stdin=subprocess.DEVNULL,
            stdout=out_fh, stderr=subprocess.STDOUT,
            startupinfo=_hidden_startupinfo(),
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        _set_proc_affinity(proc.pid, [logical_cpu])
        while proc.poll() is None:
            if stop_event and stop_event.is_set():
                proc.terminate()
                return {"ok": False, "aborted": True, "reason": "Stopped by user"}
            if time.monotonic() - t0 > seconds + 45:
                proc.kill()
                return {"ok": False, "reason": f"y-cruncher hung/timeout on core {core_id}"}
            try:
                _stream(ANSI_RE.sub("", _read_text(out_path)))
            except OSError:
                pass
            time.sleep(0.35)
        out_fh.close()
        out_fh = None
        elapsed = time.monotonic() - t0
        clean = ANSI_RE.sub("", _read_text(out_path))
        _stream(clean)

        # Tool / config problems must never be judged as CPU instability
        if "ParseException" in clean or "Invalid Configuration" in clean or "Unable to open" in clean:
            return {"ok": True, "skipped": True, "tool_error": True,
                    "reason": "y-cruncher config/tool error (skipped, not a CPU error)"}
        marker = clean.find("Allocating Memory")
        if marker < 0:
            if proc.returncode not in (0, None):
                # crashed before the test started (e.g. access violation) -> real failure
                return {"ok": False, "returncode": proc.returncode, "elapsed_s": round(elapsed, 1),
                        "reason": f"y-cruncher exited {proc.returncode} before starting on core {core_id}"}
            return {"ok": True, "skipped": True, "tool_error": True,
                    "reason": "y-cruncher did not start the stress test (skipped, not a CPU error)"}
        body = clean[marker:]
        passed = 0
        for ln in body.splitlines():
            s = ln.strip()
            if not s:
                continue
            m = YC_RUN_RE.search(s)
            if m:
                st = _yc_status(m.group(2))
                if st == "passed":
                    passed += 1
                elif st == "failed":
                    return {"ok": False, "returncode": proc.returncode, "elapsed_s": round(elapsed, 1),
                            "reason": f"y-cruncher failed {m.group(1)} on core {core_id}: {m.group(2).strip()[:90]}"}
                # "progress": a \r-separated in-place progress fragment - neither pass nor fail
            elif YC_ERR_RE.search(s) and "stop on error" not in s.lower() and "0 errors" not in s.lower():
                return {"ok": False, "returncode": proc.returncode, "elapsed_s": round(elapsed, 1),
                        "reason": f"y-cruncher error on core {core_id}: {s[:100]}"}
        if proc.returncode not in (0, None):
            return {"ok": False, "returncode": proc.returncode, "elapsed_s": round(elapsed, 1),
                    "reason": f"y-cruncher exited {proc.returncode} on core {core_id}"}
        if passed == 0:
            return {"ok": True, "skipped": True, "tool_error": True,
                    "reason": f"y-cruncher reported no finished test on core {core_id} (skipped)"}
        if log_cb:
            # y-cruncher cycles through the list until the time is up -> more runs than test names (v1.1.4)
            log_cb(f"   [y-cruncher C{core_id}] PASS ({passed} test runs of {'/'.join(tests)} in {elapsed:.1f}s, 0 errors)")
        return {"ok": True, "engine": "ycruncher", "core": core_id, "passed": passed, "elapsed_s": round(elapsed, 1)}
    finally:
        if out_fh:
            try:
                out_fh.close()
            except Exception:
                pass
        if proc and proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:
                pass
        for tmpf in (cfg_path, out_path):
            try:
                if os.path.exists(tmpf):
                    os.remove(tmpf)
            except OSError:
                pass
