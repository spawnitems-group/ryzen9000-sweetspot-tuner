# Ryzen 9000 Sweet-Spot Tuner v1.1.2-alpha

**Download:** `<add download link>`

### Hotfix: Downloads of Prime95 / y-cruncher / PawnIO No Longer Fail with CERTIFICATE_VERIFY_FAILED (Ryzen 9 9950X)
- **Certificate Fix for All Downloads (`stress_pack.py`, `Build_Windows.bat`):** Python on Windows only trusts root certificates that are already cached in the Windows store; Windows fetches missing roots only for its own connections. Hosts with newer chains (`download.mersenne.ca`: Let's Encrypt YR1 → ISRG Root YR → ISRG Root X1; `www.mersenne.org`: Sectigo R46) therefore failed with `CERTIFICATE_VERIFY_FAILED … unable to get local issuer certificate` on PCs that never opened such a site in Edge.
  - Downloads now verify against the Windows store **plus** the bundled Mozilla root list (`certifi`).
  - If Python still reports a certificate error, the file is fetched through Windows itself (`curl.exe`, then PowerShell), which verifies the certificate and installs missing roots.
  - Certificate verification is never disabled. If both paths fail, the message names the usual causes (clock, antivirus HTTPS scanning, proxy).
- **Tests (`tests/test_stress_pack.py`):** 8 new checks for the fallback path (certificate error → Windows download, no leftovers, clear error text, other errors unchanged, verification always on).
- **Includes all v1.1.1 changes:** time-sliced mixed stress modes (~95 % real load in the edge search), smaller probe steps, resume after a freeze, hidden Prime95 / y-cruncher with live technical log, antivirus false-positive fix.
- **Scope:** AMD Ryzen 9 9950X (non-X3D) only; other Ryzen 9000 models are refused until verified. Before tuning, set BIOS Curve Shaper = Auto and read `TESTER_GUIDE.md` inside the ZIP.

### Checksums & VirusTotal
- **VirusTotal:** `<add VirusTotal link>`
- **SHA-256:** `<paste release/SHA256SUMS_v1.1.2-alpha.txt>`
