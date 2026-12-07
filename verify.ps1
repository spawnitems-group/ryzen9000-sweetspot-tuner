# Full local verification: Python syntax, offline 9950X simulation, C++ kernel fault-injection (if g++ exists).
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = "python"
$skip = @("release", ".git", "__pycache__", "_internal", "build", "dist", "prime95", "ycruncher", "pawnio")

Write-Host "[VERIFY 1/3] Python syntax (py_compile, warnings=error) ..."
$pyFiles = @(Get-ChildItem -Path $root -Recurse -Filter "*.py" -File | Where-Object {
    $rel = $_.FullName.Substring($root.Length + 1)
    -not ($skip | Where-Object { $rel -like "$_*" -or $rel -like "*\$_\*" })
})
foreach ($f in $pyFiles) {
    & $py -W error -m py_compile $f.FullName
    if ($LASTEXITCODE -ne 0) { Write-Error "py_compile failed: $($f.Name)"; exit 1 }
}

Write-Host "[VERIFY 2/3] Offline 9950X simulation (3 presets, hidden per-core edges, crash guard) ..."
& $py -W error "$root\tests\run_sim.py" --seeds 20
if ($LASTEXITCODE -ne 0) { Write-Error "Simulation failed!"; exit 1 }

if (Get-Command g++ -ErrorAction SilentlyContinue) {
    Write-Host "[VERIFY 3/3] Stress-kernel determinism + fault injection ..."
    & g++ -O2 -std=c++17 -DZEN5_STRESS_NO_MAIN -DZEN5_FAULT_TEST "$root\tests\kernel_check.cpp" -o "$env:TEMP\kernel_check.exe"
    if ($LASTEXITCODE -ne 0) { Write-Error "kernel_check build failed"; exit 1 }
    & "$env:TEMP\kernel_check.exe"
    if ($LASTEXITCODE -ne 0) { Write-Error "kernel_check failed"; exit 1 }
} else {
    Write-Host "[VERIFY 3/3] g++ not found - kernel fault-injection skipped."
}
Write-Host "[VERIFY OK] Ryzen 9000 Sweet-Spot Tuner green ($($pyFiles.Count) Python files)."
exit 0
