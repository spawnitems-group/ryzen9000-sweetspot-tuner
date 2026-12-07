"""Offline test of the Prime95 / y-cruncher runners in stress_pack.py with fake executables.

Checks the judging logic (pass / real CPU error / tool error / crash / early exit / \\r progress fragments)
and that live progress reaches the technical log (log_cb). Runs on Linux/macOS (fake tools are shell
scripts); on Windows the real tools are exercised by the tuner itself.
Usage: python tests/test_stress_pack.py     Exit code 0 = all checks passed.
"""
import os
import shutil
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import stress_pack as sp  # noqa: E402

YC_HEADER = "y-cruncher v0.8.7.9547b\nStop on Error: Enabled\n\nAllocating Memory...\nIteration: 0\n"


def make_tool(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def yc_case(work, script):
    d = os.path.join(work, "ycruncher", "Binaries")
    shutil.rmtree(os.path.join(work, "ycruncher"), ignore_errors=True)
    os.makedirs(d)
    make_tool(os.path.join(d, "24-ZN5 ~ Komari.exe"), script)
    logs = []
    r = sp.run_ycruncher_core(work, 1, 4, log_cb=logs.append, smt_stride=2)
    return r, logs


def p95_case(work, script):
    d = os.path.join(work, "prime95")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    make_tool(os.path.join(d, "prime95.exe"), script)
    logs = []
    r = sp.run_prime95_core(work, 1, 3, log_cb=logs.append, smt_stride=2)
    return r, logs, d


def main():
    if os.name == "nt":
        print("skipped on Windows (fake tools are shell scripts)")
        return 0
    work = tempfile.mkdtemp(prefix="zen5pack_")
    fails = 0

    def check(name, cond, detail=""):
        nonlocal fails
        print(f"  [{'OK' if cond else 'FAIL'}] {name}" + (f" -> {detail}" if not cond else ""))
        if not cond:
            fails += 1

    try:
        print("y-cruncher runner")
        hdr = YC_HEADER.replace("\n", "\\n")
        r, logs = yc_case(work, f'printf "{hdr}"; sleep 1; '
                                 r'printf "Running BKT:  12%%\rRunning BKT:  Passed  Test Speed: 51.9%%\n"; '
                                 r'printf "Running BBP:  Passed\nRunning SFTv4:  Passed\nRunning VT3:  Passed\n"; exit 0' + "\n")
        check("pass with \\r progress fragments", r.get("ok") and r.get("passed") == 4 and not r.get("skipped"), r)
        check("live lines in technical log", any("BKT: Passed" in ln for ln in logs) and any("PASS (4 tests" in ln for ln in logs), logs)
        check("progress fragments not logged", not any("12%" in ln for ln in logs), logs)
        check("config + output files cleaned up", not any(f.startswith("_yc_core") for f in os.listdir(work)), os.listdir(work))

        r, _ = yc_case(work, f'printf "{hdr}"; printf "Running BKT:  Passed\nRunning SFTv4:  Failed  (coefficient mismatch)\n"; exit 1\n')
        check("real computation error -> CPU failure", r.get("ok") is False and "SFTv4" in r.get("reason", ""), r)

        r, _ = yc_case(work, 'printf "ParseException: Invalid Configuration\\n"; exit 1\n')
        check("config error -> skipped, not a CPU error", r.get("ok") and r.get("skipped") and r.get("tool_error"), r)

        r, _ = yc_case(work, 'printf "starting...\\n"; exit 5\n')
        check("crash before test start -> failure", r.get("ok") is False, r)

        r, _ = yc_case(work, f'printf "{hdr}"; exit 0\n')
        check("no finished test -> skipped", r.get("ok") and r.get("skipped"), r)

        r, _ = yc_case(work, f'printf "{hdr}"; printf "Running BKT:  Passed\\n"; exit 3\n')
        check("non-zero exit after start -> failure", r.get("ok") is False, r)

        print("Prime95 runner")
        r, logs, d = p95_case(work, 'echo "[Worker #1] Self-test 4K passed!" > results.txt; sleep 1; '
                                    'echo "[Worker #1] Self-test 5K passed!" >> results.txt; sleep 30\n')
        check("pass", r.get("ok") and not r.get("skipped"), r)
        check("results.txt lines in technical log", any("Self-test 4K passed" in ln for ln in logs) and any("PASS" in ln for ln in logs), logs)
        cfg = sp._read_text(os.path.join(d, "prime.txt")) + sp._read_text(os.path.join(d, "local.txt"))
        check("hidden + SSE-only config", all(k in cfg for k in ("StartMinimized=1", "TrayIcon=0", "HideIcon=1", "CpuSupportsAVX=0", "CpuSupportsAVX512F=0", "TortureThreads=1")), cfg)

        r, _, _ = p95_case(work, 'echo "FATAL ERROR: Rounding was 0.5, expected less than 0.4" > results.txt; sleep 30\n')
        check("rounding error -> CPU failure", r.get("ok") is False and "FATAL ERROR" in r.get("reason", ""), r)

        r, _, _ = p95_case(work, 'exit 0\n')
        check("early exit -> failure", r.get("ok") is False and "exited early" in r.get("reason", ""), r)

        shutil.rmtree(os.path.join(work, "prime95"))
        shutil.rmtree(os.path.join(work, "ycruncher"))
        check("not installed -> skipped", sp.run_prime95_core(work, 0, 1).get("skipped") and sp.run_ycruncher_core(work, 0, 1).get("skipped"))
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print("\nSUMMARY:", "ALL CHECKS PASSED" if not fails else f"{fails} CHECK(S) FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
