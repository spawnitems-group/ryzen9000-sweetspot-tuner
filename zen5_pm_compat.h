// zen5_pm_compat.h - v1.2.0 plausibility probe for Granite Ridge PM-table versions that are not verified yet.
// Shared by zen5_smu_bridge.cpp and tests/pm_compat_check.cpp (g++ -std=c++17 tests/pm_compat_check.cpp).
#pragma once
#include <cmath>
#include <vector>

static bool pm_in(float v, float lo, float hi) { return std::isfinite(v) && v >= lo && v <= hi; }

// v1.2.0 compatibility probe for PM-table versions that were not verified yet (BIOS/AGESA updates).
// Every value at the verified 0x620205 offsets must be physically plausible AND consistent with each other.
// A shifted layout puts unrelated floats there and fails at least one check with near certainty.
inline bool pm_layout_compatible(const std::vector<float>& f) {
    if (f.size() < 430) return false;
    const float ppt = f[2], pkg = f[3], tdc_l = f[8], tdc = f[9], thm = f[10], tdie = f[11];
    const float edc_l = f[63], edc = f[64], fmax = f[27];
    if (!pm_in(ppt, 40.f, 400.f) || !pm_in(pkg, 1.f, 400.f) || pkg > ppt * 1.15f + 5.f) return false;
    if (!pm_in(tdc_l, 30.f, 350.f) || !pm_in(tdc, 0.f, 350.f) || tdc > tdc_l * 1.15f + 5.f) return false;
    if (!pm_in(edc_l, 30.f, 450.f) || !pm_in(edc, 0.f, 450.f) || edc > edc_l * 1.15f + 5.f) return false;
    if (!pm_in(thm, 80.f, 100.f) || !pm_in(tdie, 15.f, 105.f)) return false;
    if (!pm_in(fmax, 4.0f, 6.5f)) return false;
    if (!pm_in(f[49], 0.5f, 1.6f) && !pm_in(f[19], 0.5f, 1.6f)) return false;   // Vcore
    if (!pm_in(f[53], 0.6f, 1.45f)) return false;                               // VSoC
    if (!pm_in(f[71], 800.f, 3000.f)) return false;                             // FCLK (MHz)
    // Per-core temperatures must cluster around Tdie (blocks at 333.. are 16 floats wide).
    int temps_ok = 0;
    for (int c = 0; c < 16; ++c) {
        const float tc = f[333 + c];
        if (pm_in(tc, 10.f, 110.f) && std::fabs(tc - tdie) < 35.f) ++temps_ok;
    }
    return temps_ok >= 4;
}
