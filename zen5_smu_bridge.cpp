// zen5_smu_bridge.cpp - PawnIO-backed AMD Ryzen 9000 (Granite Ridge · Zen 5) SMU Hardware Bridge & Daemon
// SpawnItems (MIT License) - Zero external build dependencies (loads PawnIOLib.dll dynamically at runtime).
//
// Hardware-verified on AMD Ryzen 9 9950X (Family 0x1A Model 0x44, SMU 0x00625400, PM Table 0x00620205):
//   - Signed PawnIO + RyzenSMU.bin only (no WinRing0, no Ryzen Master dependency).
//   - Persistent --daemon mode: loads PawnIO ONCE for <2 ms PM-table polls & <3 ms native Win32 WHEA queries.
//   - Proven Dual-CCD Core Mask: ((ccd << 28) | (local_core_in_ccd << 20)) (16/16 isolated CCD0/CCD1 verified!).
//   - Proven Granite Ridge RSMU opcodes:
//       * 0x06 SetDldoPsmMargin  (per-core CO write)
//       * 0x07 SetAllDldoPsmMargin
//       * 0xD5 GetDldoPsmMargin  (per-core CO readback)
//       * 0x56 SetPPTLimit (mW), 0x57 SetTDCLimit (mA), 0x58 SetEDCLimit (mA)
//   - Exact hardware x2APIC-to-Physical-Core map (CPUID leaf 0x0B) for native Win32 wevtapi WHEA 18/19 parsing.
//   - Hard safety clamps: CO in [-50, 0] (never positive overvolt), PPT <= 260 W, TDC <= 200 A, EDC <= 260 A.

#define NOMINMAX
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00  // Windows 10+: GetSystemCpuSetInformation is imported directly (no GetProcAddress)
#endif
#include <windows.h>
#include <winevt.h>

// kernel32!GetSystemCpuSetInformation (Windows 10+): MSVC Windows SDK declares it directly;
// MinGW-w64 <= 11 headers lack the declaration, newer ones have it - asm alias works with both.
#ifdef _MSC_VER
#define zen5_GetSystemCpuSetInformation GetSystemCpuSetInformation
#else
extern "C" __declspec(dllimport) BOOL WINAPI zen5_GetSystemCpuSetInformation(
    PSYSTEM_CPU_SET_INFORMATION Information, ULONG BufferLength, PULONG ReturnedLength, HANDLE Process,
    ULONG Flags) __asm__("GetSystemCpuSetInformation");
#endif
#include <intrin.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace {

// Verified Granite Ridge (Zen 5 · Family 1Ah Model 44h) RSMU Command IDs
constexpr uint32_t CMD_TEST_MESSAGE    = 0x01;
constexpr uint32_t CMD_GET_SMU_VERSION = 0x02;
constexpr uint32_t CMD_SET_CO          = 0x06;  // SetDldoPsmMargin (verified CCD0+CCD1 on 9950X)
constexpr uint32_t CMD_SET_ALL_CO      = 0x07;  // SetAllDldoPsmMargin
constexpr uint32_t CMD_GET_CO          = 0xD5;  // GetDldoPsmMargin (verified 16/16 on 9950X)
constexpr uint32_t CMD_SET_PPT_LIMIT   = 0x56;  // mW (verified on 9950X)
constexpr uint32_t CMD_SET_TDC_LIMIT   = 0x57;  // mA (verified on 9950X)
constexpr uint32_t CMD_SET_EDC_LIMIT   = 0x58;  // mA (verified on 9950X)

// Hard safety clamps (never positive overvolt, never extreme VRM limits)
constexpr const char* BRIDGE_VERSION = "1.2.1";
constexpr int CO_MIN    = -50;
constexpr int CO_MAX    = 0;
constexpr int PPT_MIN_W = 45,  PPT_MAX_W = 260;
constexpr int TDC_MIN_A = 35,  TDC_MAX_A = 200;
constexpr int EDC_MIN_A = 50,  EDC_MAX_A = 260;
constexpr int STOCK_9950X_PPT = 230, STOCK_9950X_TDC = 160, STOCK_9950X_EDC = 225;

// PM-table layouts whose float offsets were verified on real silicon. Any other version (e.g. after a
// BIOS/AGESA update) is NOT parsed: telemetry reports pm_layout_known=false, limit writes are refused
// (they could not be verified) and the tuner falls back to CO-only mode. Add a version here ONLY after
// re-verifying every offset with probe/zen5_probe.exe on that BIOS.
constexpr uint32_t KNOWN_PM_VERSIONS[] = {
    0x00620205,  // Granite Ridge, Gigabyte X670E AORUS PRO X BIOS F41b, SMU 0x00625400 (verified 2026-12-06)
};
#include "zen5_pm_compat.h"

inline bool pm_layout_known(uint32_t ver) {
    for (uint32_t v : KNOWN_PM_VERSIONS) if (v == ver) return true;
    return false;
}

static inline uint32_t make_zen5_core_mask(int ccd, int local_core) {
    return (static_cast<uint32_t>(ccd & 0xF) << 28) |
           (static_cast<uint32_t>(local_core & 0xF) << 20);
}

static inline uint32_t encode_co_arg(int ccd, int local_core, int co_val) {
    uint16_t margin16 = static_cast<uint16_t>(static_cast<int16_t>(co_val));
    return make_zen5_core_mask(ccd, local_core) | static_cast<uint32_t>(margin16);
}

static inline int decode_co_resp(uint32_t raw) {
    return static_cast<int>(static_cast<int16_t>(raw & 0xFFFF));
}

std::string hex32(uint32_t v) {
    char buf[16];
    std::snprintf(buf, sizeof(buf), "0x%08X", v);
    return std::string(buf);
}

std::string json_escape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (unsigned char c : s) {
        if (c == '\\') out += "\\\\";
        else if (c == '"') out += "\\\"";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') continue;
        else if (c < 0x20) continue;
        else out += static_cast<char>(c);
    }
    return out;
}

std::string exe_dir() {
    char path[MAX_PATH] = {0};
    GetModuleFileNameA(nullptr, path, MAX_PATH);
    std::string s(path);
    size_t pos = s.find_last_of("\\/");
    return (pos == std::string::npos) ? "." : s.substr(0, pos);
}

bool file_exists(const std::string& p) {
    DWORD a = GetFileAttributesA(p.c_str());
    return (a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY));
}

bool is_admin_process() {
    BOOL admin = FALSE;
    SID_IDENTIFIER_AUTHORITY nt_auth = SECURITY_NT_AUTHORITY;
    PSID admin_group = nullptr;
    if (AllocateAndInitializeSid(&nt_auth, 2, SECURITY_BUILTIN_DOMAIN_RID,
                                 DOMAIN_ALIAS_RID_ADMINS, 0, 0, 0, 0, 0, 0, &admin_group)) {
        CheckTokenMembership(nullptr, admin_group, &admin);
        FreeSid(admin_group);
    }
    return admin != FALSE;
}

// ---------------------------------------------------------------------------
// CPUID + Win32 CCD / Core / CPPC / Exact x2APIC Topology
// ---------------------------------------------------------------------------
struct CcdTopo {
    int ccd_id = 0;
    uint64_t l3_mb = 0;
    std::vector<int> cores;
};

struct CoreTopo {
    int id = 0;
    int ccd = 0;
    int local = 0;
    int cppc = 0;
    std::vector<int> logicals;
    std::vector<uint32_t> apics;
};

struct CpuInfo {
    std::string vendor;
    std::string brand;
    std::string model_key;
    uint32_t family = 0;
    uint32_t model = 0;
    uint32_t stepping = 0;
    int physical_cores = 0;
    int logical_cpus = 0;
    int smt_stride = 2;
    bool smt_enabled = false;
    bool is_granite_ridge = false;
    bool is_supported = false;
    bool has_avx512 = false;
    bool cppc_ok = false;
    std::vector<CcdTopo> ccds;
    std::vector<CoreTopo> cores;
    std::map<uint32_t, int> apic_to_core;
};

uint32_t read_current_apic_id() {
    int r[4] = {0};
    __cpuid(r, 0);
    if (static_cast<uint32_t>(r[0]) >= 0x0B) {
        __cpuidex(r, 0x0B, 0);
        if ((r[1] & 0xFFFF) != 0) return static_cast<uint32_t>(r[3]);
    }
    __cpuid(r, 1);
    return (static_cast<uint32_t>(r[1]) >> 24) & 0xFF;
}

double measure_live_mhz(int logical_cpu = -1) {
    HANDLE th = GetCurrentThread();
    DWORD_PTR prev_mask = 0;
    if (logical_cpu >= 0 && logical_cpu < 64) {
        prev_mask = SetThreadAffinityMask(th, static_cast<DWORD_PTR>(1ULL << logical_cpu));
    }
    int old_prio = GetThreadPriority(th);
    SetThreadPriority(th, THREAD_PRIORITY_HIGHEST);
    SwitchToThread();

    LARGE_INTEGER freq{}, t0{}, t1{};
    QueryPerformanceFrequency(&freq);
    // Dependent IMUL chain (3-cycle latency on Zen 3/4/5) - cannot be folded at rename like "add $1".
    uint64_t x = 0x9E3779B97F4A7C15ULL;
    volatile uint64_t vmul = 0xD1B54A32D192ED03ULL;
    const uint64_t mul = vmul;
    double best = 0.0;
    const int iters = 45000;  // x 32 imul x 3 cycles = 4.32 M cycles
    for (int k = 0; k < 3; ++k) {
        QueryPerformanceCounter(&t0);
        for (int i = 0; i < iters; ++i) {
#ifdef _MSC_VER
            x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul;
            x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul;
            x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul;
            x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul; x *= mul;
#else
            __asm__ volatile (
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                : "+r"(x) : "r"(mul)
            );
#endif
        }
        QueryPerformanceCounter(&t1);
        double dt = static_cast<double>(t1.QuadPart - t0.QuadPart) / static_cast<double>(freq.QuadPart);
        if (dt > 0.0) {
            double mhz = (static_cast<double>(iters) * 96.0) / dt / 1e6;
            if (mhz > best && mhz <= 7500.0) best = mhz;
        }
    }
    volatile uint64_t sink = x; (void)sink;
    SetThreadPriority(th, old_prio);
    if (prev_mask) SetThreadAffinityMask(th, prev_mask);
    return best;
}

std::string detect_model_key(const std::string& brand) {
    std::string up = brand;
    std::transform(up.begin(), up.end(), up.begin(), [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    if (up.find("9950X3D") != std::string::npos) return "9950X3D";
    if (up.find("9950X")   != std::string::npos) return "9950X";
    if (up.find("9900X3D") != std::string::npos) return "9900X3D";
    if (up.find("9900X")   != std::string::npos) return "9900X";
    if (up.find("9800X3D") != std::string::npos) return "9800X3D";
    if (up.find("9700X")   != std::string::npos) return "9700X";
    if (up.find("9600X")   != std::string::npos) return "9600X";
    return "UNKNOWN";
}

CpuInfo detect_cpu() {
    CpuInfo info;
    int r[4] = {0};

    __cpuid(r, 0);
    uint32_t max_basic = static_cast<uint32_t>(r[0]);
    char vend[13] = {0};
    std::memcpy(vend + 0, &r[1], 4);
    std::memcpy(vend + 4, &r[3], 4);
    std::memcpy(vend + 8, &r[2], 4);
    info.vendor = vend;

    __cpuid(r, 1);
    uint32_t eax = static_cast<uint32_t>(r[0]);
    uint32_t base_family = (eax >> 8) & 0xF;
    uint32_t ext_family  = (eax >> 20) & 0xFF;
    uint32_t base_model  = (eax >> 4) & 0xF;
    uint32_t ext_model   = (eax >> 16) & 0xF;
    info.stepping = eax & 0xF;
    info.family = (base_family == 0xF) ? (base_family + ext_family) : base_family;
    info.model  = (base_family == 0xF || base_family == 0x6) ? ((ext_model << 4) | base_model) : base_model;
    if (max_basic >= 7) {
        __cpuidex(r, 7, 0);
        info.has_avx512 = ((static_cast<uint32_t>(r[1]) & (1u << 16)) != 0);
    }

    __cpuid(r, static_cast<int>(0x80000000));
    if (static_cast<uint32_t>(r[0]) >= 0x80000004) {
        char brand[49] = {0};
        for (int i = 0; i < 3; ++i) {
            __cpuid(r, static_cast<int>(0x80000002 + i));
            std::memcpy(brand + i * 16, r, 16);
        }
        std::string b(brand);
        size_t s = b.find_first_not_of(" \t");
        size_t e = b.find_last_not_of(" \t");
        info.brand = (s == std::string::npos) ? "" : b.substr(s, e - s + 1);
    }

    SYSTEM_INFO si{};
    GetSystemInfo(&si);
    info.logical_cpus = static_cast<int>(si.dwNumberOfProcessors);
    std::vector<int> log_to_ccd(info.logical_cpus, 0);
    std::vector<int> log_cppc(info.logical_cpus, -1);

    DWORD len = 0;
    GetLogicalProcessorInformationEx(RelationProcessorCore, nullptr, &len);
    if (len > 0) {
        std::vector<uint8_t> buf(len);
        if (GetLogicalProcessorInformationEx(
                RelationProcessorCore,
                reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data()), &len)) {
            size_t off = 0;
            int cid = 0;
            while (off < len) {
                auto* rec = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data() + off);
                if (rec->Relationship == RelationProcessorCore) {
                    CoreTopo ct;
                    ct.id = cid++;
                    if (rec->Processor.GroupCount > 0) {
                        KAFFINITY m = rec->Processor.GroupMask[0].Mask;
                        for (int b = 0; b < 64 && b < info.logical_cpus; ++b) {
                            if (m & (static_cast<KAFFINITY>(1) << b)) ct.logicals.push_back(b);
                        }
                    }
                    info.cores.push_back(ct);
                }
                off += rec->Size;
            }
        }
    }
    info.physical_cores = static_cast<int>(info.cores.size());
    info.smt_enabled = (info.physical_cores > 0 && info.logical_cpus > info.physical_cores);
    info.smt_stride = info.smt_enabled ? 2 : 1;

    len = 0;
    GetLogicalProcessorInformationEx(RelationCache, nullptr, &len);
    if (len > 0) {
        std::vector<uint8_t> buf(len);
        if (GetLogicalProcessorInformationEx(
                RelationCache,
                reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data()), &len)) {
            size_t off = 0;
            int ccd_idx = 0;
            while (off < len) {
                auto* rec = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data() + off);
                if (rec->Relationship == RelationCache && rec->Cache.Level == 3) {
                    CcdTopo c;
                    c.ccd_id = ccd_idx;
                    c.l3_mb = rec->Cache.CacheSize / (1024ULL * 1024ULL);
                    uint64_t mask = static_cast<uint64_t>(rec->Cache.GroupMask.Mask);
                    for (int b = 0; b < 64 && b < info.logical_cpus; ++b) {
                        if (mask & (1ULL << b)) log_to_ccd[b] = ccd_idx;
                    }
                    info.ccds.push_back(c);
                    ccd_idx++;
                }
                off += rec->Size;
            }
        }
    }
    if (info.ccds.empty()) info.ccds.push_back(CcdTopo{0, 32, {}});

    // Direct import (Windows 10+). v1.1.0 resolved it via GetProcAddress, which together with the dynamic
    // PawnIOLib load made the binary look like an API-hiding stealer to Kaspersky's cloud heuristic.
    {
        auto fn = [](void* b, ULONG l, PULONG r, HANDLE p, ULONG f) -> BOOL {
            return zen5_GetSystemCpuSetInformation(reinterpret_cast<PSYSTEM_CPU_SET_INFORMATION>(b), l, r, p, f);
        };
        {
            ULONG req = 0;
            fn(nullptr, 0, &req, nullptr, 0);
            if (req > 0 && req <= 131072) {
                std::vector<uint8_t> buf(req, 0);
                if (fn(buf.data(), req, &req, nullptr, 0)) {
                    size_t off = 0;
                    int lo = 999, hi = -1;
                    while (off + 24 <= req) {
                        uint32_t sz = *reinterpret_cast<const uint32_t*>(buf.data() + off);
                        uint32_t tp = *reinterpret_cast<const uint32_t*>(buf.data() + off + 4);
                        if (sz < 24 || off + sz > req) break;
                        if (tp == 0) {
                            uint8_t lidx = buf[off + 14];
                            uint8_t scls = buf[off + 20];
                            if (lidx < log_cppc.size()) {
                                log_cppc[lidx] = scls;
                                lo = std::min(lo, static_cast<int>(scls));
                                hi = std::max(hi, static_cast<int>(scls));
                            }
                        }
                        off += sz;
                    }
                    info.cppc_ok = (hi > lo);
                }
            }
        }
    }

    std::vector<int> local_cnt(info.ccds.size(), 0);
    HANDLE th = GetCurrentThread();
    for (auto& ct : info.cores) {
        int ccd = (!ct.logicals.empty()) ? log_to_ccd[ct.logicals[0]] : 0;
        if (ccd < 0 || static_cast<size_t>(ccd) >= info.ccds.size()) ccd = 0;
        ct.ccd = ccd;
        ct.local = local_cnt[ccd]++;
        info.ccds[ccd].cores.push_back(ct.id);

        int best_cppc = 0;
        for (int l : ct.logicals) {
            if (log_cppc[l] > best_cppc) best_cppc = log_cppc[l];
            if (l >= 0 && l < 64) {
                DWORD_PTR prev = SetThreadAffinityMask(th, static_cast<DWORD_PTR>(1ULL << l));
                if (prev) {
                    SwitchToThread();
                    uint32_t apic = read_current_apic_id();
                    ct.apics.push_back(apic);
                    info.apic_to_core[apic] = ct.id;
                    SetThreadAffinityMask(th, prev);
                }
            }
        }
        ct.cppc = best_cppc;
    }

    info.is_granite_ridge = (info.vendor == "AuthenticAMD" && info.family == 0x1A && info.model == 0x44);
    info.model_key = detect_model_key(info.brand);
    // v1.0.0: Hardware-verified profile for Ryzen 9 9950X (more Granite Ridge SKUs follow one by one!)
    info.is_supported = (info.is_granite_ridge && info.model_key == "9950X" && info.physical_cores == 16);
    return info;
}

// ---------------------------------------------------------------------------
// PawnIO + RyzenSMU.bin Granite Ridge Client
// ---------------------------------------------------------------------------
using FnPawnOpen    = HRESULT (WINAPI*)(HANDLE* handle);
using FnPawnLoad    = HRESULT (WINAPI*)(HANDLE handle, const UCHAR* blob, SIZE_T size);
using FnPawnExecute = HRESULT (WINAPI*)(HANDLE handle, const char* name,
                                        const ULONG64* in_buf, SIZE_T in_count,
                                        ULONG64* out_buf, SIZE_T out_count, SIZE_T* ret_count);
using FnPawnClose   = HRESULT (WINAPI*)(HANDLE handle);

class GlobalPciLock {
public:
    GlobalPciLock() {
        h_ = CreateMutexA(nullptr, FALSE, "Global\\Access_PCI");
        if (h_) {
            DWORD w = WaitForSingleObject(h_, 3000);
            acquired_ = (w == WAIT_OBJECT_0 || w == WAIT_ABANDONED);
        }
    }
    ~GlobalPciLock() {
        if (h_) {
            if (acquired_) ReleaseMutex(h_);
            CloseHandle(h_);
        }
    }
private:
    HANDLE h_ = nullptr;
    bool acquired_ = false;
};

class Zen5PawnSmu {
public:
    ~Zen5PawnSmu() { close(); }

    std::string dll_path;
    std::string mod_path;
    std::string last_error;
    uint32_t last_hr = 0;
    std::vector<int> last_co;

    bool init(int n_cores = 16) {
        last_co.assign(std::max(1, n_cores), 0);
        std::string base = exe_dir();
        const std::vector<std::string> dll_cands = {
            base + "\\pawnio\\PawnIOLib.dll",
            base + "\\PawnIOLib.dll",
            "C:\\Program Files\\PawnIO\\PawnIOLib.dll",
            "C:\\Program Files (x86)\\PawnIO\\PawnIOLib.dll"
        };
        for (const auto& p : dll_cands) if (file_exists(p)) { dll_path = p; break; }
        if (dll_path.empty()) {
            last_error = "PawnIOLib.dll not found. Install signed PawnIO via Stress Pack & PawnIO.";
            return false;
        }

        const std::vector<std::string> mod_cands = {
            base + "\\pawnio\\RyzenSMU.bin",
            base + "\\RyzenSMU.bin",
            "C:\\Program Files\\PawnIO\\modules\\RyzenSMU.bin",
            "C:\\Program Files\\PawnIO\\RyzenSMU.bin"
        };
        for (const auto& p : mod_cands) if (file_exists(p)) { mod_path = p; break; }
        if (mod_path.empty()) {
            last_error = "RyzenSMU.bin missing in pawnio\\ folder (install via Stress Pack & PawnIO).";
            return false;
        }

        lib_ = LoadLibraryA(dll_path.c_str());
        if (!lib_) { last_error = "LoadLibraryA(PawnIOLib.dll) failed."; return false; }
        p_open_  = reinterpret_cast<FnPawnOpen>(reinterpret_cast<void*>(GetProcAddress(lib_, "pawnio_open")));
        p_load_  = reinterpret_cast<FnPawnLoad>(reinterpret_cast<void*>(GetProcAddress(lib_, "pawnio_load")));
        p_exec_  = reinterpret_cast<FnPawnExecute>(reinterpret_cast<void*>(GetProcAddress(lib_, "pawnio_execute")));
        p_close_ = reinterpret_cast<FnPawnClose>(reinterpret_cast<void*>(GetProcAddress(lib_, "pawnio_close")));
        if (!p_open_ || !p_load_ || !p_exec_ || !p_close_) {
            last_error = "PawnIOLib.dll missing expected exports.";
            close();
            return false;
        }

        HRESULT hr = p_open_(&handle_);
        if (FAILED(hr) || !handle_ || handle_ == INVALID_HANDLE_VALUE) {
            last_error = "pawnio_open failed (" + hex32(static_cast<uint32_t>(hr)) +
                         (is_admin_process() ? "). Ensure PawnIO service is running." : "). Run as Administrator.");
            close();
            return false;
        }

        std::ifstream f(mod_path, std::ios::binary);
        std::vector<UCHAR> blob((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
        if (blob.empty()) { last_error = "RyzenSMU.bin is empty."; close(); return false; }

        hr = p_load_(handle_, blob.data(), blob.size());
        if (FAILED(hr)) {
            last_error = "pawnio_load(RyzenSMU.bin) failed (" + hex32(static_cast<uint32_t>(hr)) + ").";
            close();
            return false;
        }

        ready_ = true;
        return true;
    }

    void close() {
        if (handle_ && handle_ != INVALID_HANDLE_VALUE && p_close_) p_close_(handle_);
        handle_ = nullptr;
        if (lib_) { FreeLibrary(lib_); lib_ = nullptr; }
        ready_ = false;
    }

    bool is_ready() const { return ready_; }

    int get_code_name() {
        if (!ready_) return -1;
        ULONG64 out[1] = {0}; SIZE_T ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_get_code_name", nullptr, 0, out, 1, &ret);
        return (SUCCEEDED(hr) && ret >= 1) ? static_cast<int>(out[0]) : -1;
    }

    uint32_t get_smu_version() {
        if (!ready_) return 0;
        ULONG64 out[1] = {0}; SIZE_T ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_get_smu_version", nullptr, 0, out, 1, &ret);
        return (SUCCEEDED(hr) && ret >= 1) ? static_cast<uint32_t>(out[0]) : 0;
    }

    bool send_rsmu(uint32_t cmd, uint32_t args[6]) {
        if (!ready_) return false;
        // Retry once after 15 ms on transient mailbox contention (e.g. HWiNFO64 / FanControl polling).
        for (int attempt = 0; attempt < 2; ++attempt) {
            GlobalPciLock lock;
            ULONG64 in_buf[7] = { cmd, args[0], args[1], args[2], args[3], args[4], args[5] };
            ULONG64 out_buf[6] = {0};
            SIZE_T ret = 0;
            HRESULT hr = p_exec_(handle_, "ioctl_send_smu_command", in_buf, 7, out_buf, 6, &ret);
            last_hr = static_cast<uint32_t>(hr);
            if (SUCCEEDED(hr)) {
                for (size_t i = 0; i < 6 && i < ret; ++i) args[i] = static_cast<uint32_t>(out_buf[i]);
                return true;
            }
            if (attempt == 0) Sleep(15);
        }
        last_error = "RSMU cmd " + hex32(cmd) + " failed (" + hex32(last_hr) + ")";
        return false;
    }

    bool get_co(const CoreTopo& ct, int& out_co) {
        uint32_t args[6] = { make_zen5_core_mask(ct.ccd, ct.local), 0, 0, 0, 0, 0 };
        if (!send_rsmu(CMD_GET_CO, args)) return false;
        out_co = decode_co_resp(args[0]);
        if (ct.id >= 0 && static_cast<size_t>(ct.id) < last_co.size()) last_co[ct.id] = out_co;
        return true;
    }

    bool set_co(const CoreTopo& ct, int val) {
        val = std::max(CO_MIN, std::min(CO_MAX, val));
        uint32_t args[6] = { encode_co_arg(ct.ccd, ct.local, val), 0, 0, 0, 0, 0 };
        if (!send_rsmu(CMD_SET_CO, args)) return false;
        int rb = 0;
        if (get_co(ct, rb)) return (rb == val);
        if (ct.id >= 0 && static_cast<size_t>(ct.id) < last_co.size()) last_co[ct.id] = val;
        return true;
    }

    bool set_limits(int ppt_w, int tdc_a, int edc_a) {
        ppt_w = std::max(PPT_MIN_W, std::min(PPT_MAX_W, ppt_w));
        tdc_a = std::max(TDC_MIN_A, std::min(TDC_MAX_A, tdc_a));
        edc_a = std::max(EDC_MIN_A, std::min(EDC_MAX_A, edc_a));

        uint32_t a1[6] = { static_cast<uint32_t>(ppt_w) * 1000u, 0, 0, 0, 0, 0 };
        uint32_t a2[6] = { static_cast<uint32_t>(tdc_a) * 1000u, 0, 0, 0, 0, 0 };
        uint32_t a3[6] = { static_cast<uint32_t>(edc_a) * 1000u, 0, 0, 0, 0, 0 };
        // Refuse limit writes when the PM-table layout is unknown: they could not be verified.
        uint32_t ver0 = 0;
        std::vector<float> f0;
        if (!read_pm_table(ver0, f0) || !pm_layout_known(ver0) || f0.size() < 80) {
            last_error = "PM table layout unknown (version " + hex32(ver0) + ") - limit write refused";
            return false;
        }
        bool ok1 = send_rsmu(CMD_SET_PPT_LIMIT, a1);
        bool ok2 = send_rsmu(CMD_SET_TDC_LIMIT, a2);
        bool ok3 = send_rsmu(CMD_SET_EDC_LIMIT, a3);
        if (!(ok1 && ok2 && ok3)) return false;
        // Readback via PM table (idx 2 / 8 / 63 verified on 0x620205); allow a few refreshes.
        for (int attempt = 0; attempt < 6; ++attempt) {
            Sleep(attempt == 0 ? 5 : 25);
            uint32_t ver = 0;
            std::vector<float> f;
            if (!read_pm_table(ver, f) || f.size() < 80) continue;
            if (std::fabs(f[2] - ppt_w) < 1.01f && std::fabs(f[8] - tdc_a) < 1.01f && std::fabs(f[63] - edc_a) < 1.01f)
                return true;
        }
        last_error = "PPT/TDC/EDC write accepted by SMU but PM-table readback did not match";
        return false;
    }

    bool read_pm_table(uint32_t& out_ver, std::vector<float>& floats) {
        out_ver = 0;
        floats.clear();
        if (!ready_) return false;
        GlobalPciLock lock;
        ULONG64 res[2] = {0}; SIZE_T ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_resolve_pm_table", nullptr, 0, res, 2, &ret);
        if (FAILED(hr) || ret < 1) return false;
        out_ver = static_cast<uint32_t>(res[0]);
        size_t pm_bytes = (ret >= 2 && res[1] >= 64 && res[1] <= 32768)
                              ? static_cast<size_t>(res[1]) : 2304;

        p_exec_(handle_, "ioctl_update_pm_table", nullptr, 0, nullptr, 0, &ret);
        Sleep(2);

        size_t qwords = (pm_bytes + 7) / 8;
        std::vector<ULONG64> raw(qwords, 0);
        ret = 0;
        hr = p_exec_(handle_, "ioctl_read_pm_table", nullptr, 0, raw.data(), raw.size(), &ret);
        if (FAILED(hr) || ret < 16) return false;
        floats.resize(ret * 2);
        std::memcpy(floats.data(), raw.data(), ret * sizeof(ULONG64));
        return true;
    }

private:
    HMODULE lib_ = nullptr;
    HANDLE handle_ = nullptr;
    FnPawnOpen p_open_ = nullptr;
    FnPawnLoad p_load_ = nullptr;
    FnPawnExecute p_exec_ = nullptr;
    FnPawnClose p_close_ = nullptr;
    bool ready_ = false;
};

struct CoreTele {
    int id = 0;
    int ccd = 0;
    double eff_mhz = 0.0;
    double target_mhz = 0.0;
    double vid_v = 0.0;
    double temp_c = 0.0;
    double power_w = 0.0;
    int co = 0;
};

struct Telemetry {
    bool pm_ok = false;
    bool layout_known = false;
    bool layout_compatible = false;   // unknown version, but the verified offsets pass every plausibility check
    uint32_t pm_ver = 0;
    double ppt_limit_w = 0.0, pkg_power_w = 0.0;   // 0 = unknown (never a guessed default)
    double tdc_limit_a = 0.0, tdc_a = 0.0;
    double edc_limit_a = 0.0, edc_a = 0.0;
    double thm_limit_c = 0.0, tdie_c = 0.0, peak_temp_c = 0.0;
    double vcore_v = 0.0, vsoc_v = 0.0;
    double fclk_mhz = 0.0, fmax_mhz = 0.0, max_mhz = 0.0, avg_mhz = 0.0;
    std::vector<CoreTele> cores;
};

static bool sane_f(float v, float lo, float hi) {
    return std::isfinite(v) && v >= lo && v <= hi;
}

void parse_granite_pm(uint32_t ver, const std::vector<float>& f, const CpuInfo& cpu, Telemetry& t, bool with_clock) {
    t.pm_ver = ver;
    t.cores.resize(cpu.cores.size());
    for (size_t i = 0; i < cpu.cores.size(); ++i) {
        t.cores[i].id = cpu.cores[i].id;
        t.cores[i].ccd = cpu.cores[i].ccd;
    }
    t.layout_known = pm_layout_known(ver);
    if (f.size() < 430 || (!t.layout_known && !pm_layout_compatible(f))) {
        // Unknown layout that fails the plausibility checks: do not interpret any offset.
        // Only the independent clock sensor is allowed.
        if (with_clock && !cpu.cores.empty() && !cpu.cores[0].logicals.empty())
            t.max_mhz = measure_live_mhz(cpu.cores[0].logicals[0]);
        t.pm_ok = false;
        return;
    }
    // v1.2.0: a newer BIOS/AGESA often only bumps the PM-table version and keeps the Granite Ridge offsets.
    // Such a table is read for TELEMETRY ONLY (temperatures, power, clocks for the thermal guard and the UI);
    // limit writes still require a verified version (see set_limits).
    t.layout_compatible = !t.layout_known;

    if (sane_f(f[2], 30.0f, 400.0f))    t.ppt_limit_w = f[2];
    if (sane_f(f[3], 0.0f, 400.0f))     t.pkg_power_w = f[3];
    if (sane_f(f[8], 20.0f, 350.0f))    t.tdc_limit_a = f[8];
    if (sane_f(f[9], 0.0f, 350.0f))     t.tdc_a       = f[9];
    if (sane_f(f[10], 60.0f, 115.0f))   t.thm_limit_c = f[10];
    if (sane_f(f[11], 10.0f, 115.0f))   t.tdie_c      = f[11];
    if (sane_f(f[49], 0.4f, 1.65f))     t.vcore_v     = f[49];
    else if (sane_f(f[19], 0.4f, 1.65f)) t.vcore_v    = f[19];
    if (sane_f(f[53], 0.6f, 1.45f))     t.vsoc_v      = f[53];
    if (sane_f(f[63], 20.0f, 450.0f))   t.edc_limit_a = f[63];
    if (sane_f(f[64], 0.0f, 450.0f))    t.edc_a       = f[64];
    if (sane_f(f[71], 800.0f, 3000.0f)) t.fclk_mhz    = f[71];
    if (sane_f(f[27], 3.0f, 7.0f))      t.fmax_mhz    = f[27] * 1000.0;

    if (f.size() > 275) {
        if (sane_f(f[270], 10.0f, 115.0f)) t.peak_temp_c = f[270];
        if (sane_f(f[272], 0.5f, 7.0f))    t.max_mhz     = f[272] * 1000.0;
        if (sane_f(f[274], 0.5f, 7.0f))    t.avg_mhz     = f[274] * 1000.0;
    }

    if (f.size() >= 381) {
        double max_eff = 0.0;
        for (size_t c = 0; c < cpu.cores.size() && c < 16; ++c) {
            if (sane_f(f[301 + c], 0.0f, 80.0f))   t.cores[c].power_w    = f[301 + c];
            if (sane_f(f[317 + c], 0.3f, 1.65f))   t.cores[c].vid_v      = f[317 + c];
            else t.cores[c].vid_v = t.vcore_v;
            if (sane_f(f[333 + c], 10.0f, 115.0f)) t.cores[c].temp_c     = f[333 + c];
            else t.cores[c].temp_c = t.tdie_c;
            if (sane_f(f[349 + c], 0.3f, 7.0f))    t.cores[c].target_mhz = f[349 + c] * 1000.0;
            if (sane_f(f[365 + c], 0.0f, 7.0f))    t.cores[c].eff_mhz    = f[365 + c] * 1000.0;
            if (t.cores[c].eff_mhz > max_eff) max_eff = t.cores[c].eff_mhz;
        }
        if (t.max_mhz < 500.0 && max_eff > 500.0) t.max_mhz = max_eff;
    }
    if (with_clock && t.max_mhz < 500.0 && !cpu.cores.empty() && !cpu.cores[0].logicals.empty()) {
        t.max_mhz = measure_live_mhz(cpu.cores[0].logicals[0]);
    }
    t.pm_ok = (t.ppt_limit_w > 0.0 && t.tdie_c > 0.0);
}

// ---------------------------------------------------------------------------
// Native Win32 WHEA 18/19 Event Log Reader (wevtapi.dll - <3 ms, exact x2APIC->Core->CCD map!)
// ---------------------------------------------------------------------------
struct WheaHit {
    int id = 18;
    int apic_id = -1;
    int core = -1;
    int ccd = -1;
    std::string summary;
};

static std::wstring utf8_to_wide(const std::string& s) {
    if (s.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, nullptr, 0);
    if (n <= 1) return L"";
    std::wstring w(static_cast<size_t>(n - 1), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, &w[0], n);
    return w;
}

static std::string wide_to_utf8(const std::wstring& w) {
    if (w.empty()) return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), -1, nullptr, 0, nullptr, nullptr);
    if (n <= 1) return "";
    std::string s(static_cast<size_t>(n - 1), '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.c_str(), -1, &s[0], n, nullptr, nullptr);
    return s;
}

static int parse_int_after(const std::string& xml, const std::string& needle) {
    size_t p = xml.find(needle);
    if (p == std::string::npos) return -1;
    p += needle.size();
    while (p < xml.size() && (xml[p] == ' ' || xml[p] == '\t' || xml[p] == ':' || xml[p] == '>')) p++;
    if (p >= xml.size() || !std::isdigit(static_cast<unsigned char>(xml[p]))) return -1;
    return std::atoi(xml.c_str() + p);
}

class NativeWheaReader {
public:
    bool query_since(const std::string& iso_utc, const CpuInfo& cpu, std::vector<WheaHit>& hits) {
        hits.clear();
        std::string clean_ts;
        clean_ts.reserve(iso_utc.size());
        for (char c : iso_utc) {
            if ((c >= '0' && c <= '9') || c == '-' || c == ':' || c == '.' || c == 'T' || c == 'Z') {
                clean_ts.push_back(c);
            }
        }
        if (clean_ts.size() < 19) return false;
        std::string xpath =
            "*[System[Provider[@Name='Microsoft-Windows-WHEA-Logger'] and (EventID=18 or EventID=19 or EventID=46) "
            "and TimeCreated[@SystemTime>='" + clean_ts + "']]]";
        std::wstring wxpath = utf8_to_wide(xpath);

        EVT_HANDLE hq = EvtQuery(nullptr, L"System", wxpath.c_str(), EvtQueryChannelPath | EvtQueryReverseDirection);
        if (!hq) return true;

        EVT_HANDLE evs[16] = {nullptr};
        DWORD returned = 0;
        while (EvtNext(hq, 16, evs, 1000, 0, &returned) && returned > 0) {
            for (DWORD i = 0; i < returned; ++i) {
                DWORD used = 0, props = 0;
                EvtRender(nullptr, evs[i], EvtRenderEventXml, 0, nullptr, &used, &props);
                if (used > 0 && used < 65536) {
                    std::vector<wchar_t> wbuf((used / sizeof(wchar_t)) + 2, L'\0');
                    if (EvtRender(nullptr, evs[i], EvtRenderEventXml, used, wbuf.data(), &used, &props)) {
                        std::string xml = wide_to_utf8(std::wstring(wbuf.data()));
                        WheaHit h;
                        int eid = parse_int_after(xml, "<EventID");
                        if (eid == 18 || eid == 19 || eid == 46) h.id = eid;
                        else if (xml.find(">19</EventID>") != std::string::npos) h.id = 19;
                        else if (xml.find(">46</EventID>") != std::string::npos) h.id = 46;
                        else h.id = 18;

                        int apic = parse_int_after(xml, "Name='ApicId'>");
                        if (apic < 0) apic = parse_int_after(xml, "Name=\"ApicId\">");
                        if (apic < 0) apic = parse_int_after(xml, "APIC ID");
                        h.apic_id = apic;

                        if (apic >= 0) {
                            auto it = cpu.apic_to_core.find(static_cast<uint32_t>(apic));
                            if (it != cpu.apic_to_core.end()) {
                                h.core = it->second;
                            } else if (apic < cpu.physical_cores * cpu.smt_stride) {
                                h.core = apic / cpu.smt_stride;
                            }
                        }
                        if (h.core >= 0 && static_cast<size_t>(h.core) < cpu.cores.size()) {
                            h.ccd = cpu.cores[h.core].ccd;
                        }
                        h.summary = "WHEA ID " + std::to_string(h.id);
                        if (h.core >= 0) {
                            h.summary += " Core " + std::to_string(h.core) +
                                         " (CCD" + std::to_string(std::max(0, h.ccd)) +
                                         ", APIC " + std::to_string(h.apic_id) + ")";
                        }
                        hits.push_back(h);
                    }
                }
                EvtClose(evs[i]);
            }
            if (hits.size() >= 32) break;
        }
        EvtClose(hq);
        return true;
    }
};

void print_error(const std::string& msg) {
    std::printf("{\"ok\":false,\"error\":\"%s\"}\n", json_escape(msg).c_str());
    std::fflush(stdout);
}

void print_int_vec(const std::vector<int>& v) {
    std::printf("[");
    for (size_t i = 0; i < v.size(); ++i) std::printf("%s%d", i ? "," : "", v[i]);
    std::printf("]");
}

void print_info_json(const CpuInfo& cpu, bool admin, Zen5PawnSmu& smu) {
    const bool smu_ok = smu.is_ready();
    uint32_t smu_ver = smu_ok ? smu.get_smu_version() : 0;
    uint32_t pm_ver = 0;
    std::vector<float> pf;
    Telemetry tele;
    bool pm_ok = false;
    if (smu_ok && smu.read_pm_table(pm_ver, pf)) {
        parse_granite_pm(pm_ver, pf, cpu, tele, false);
        pm_ok = tele.pm_ok;
    }

    std::vector<int> co_vals;
    bool co_ok = false;
    if (smu_ok && cpu.is_granite_ridge) {
        co_ok = true;
        for (const auto& ct : cpu.cores) {
            int v = 0;
            if (smu.get_co(ct, v)) co_vals.push_back(v);
            else { co_ok = false; co_vals.push_back(0); }
        }
    }

    std::printf(
        "{\"ok\":true,\"brand\":\"%s\",\"vendor\":\"%s\",\"model_key\":\"%s\","
        "\"family\":%u,\"model\":%u,\"stepping\":%u,"
        "\"physical_cores\":%d,\"logical_cpus\":%d,\"smt_stride\":%d,"
        "\"is_granite_ridge\":%s,\"is_supported\":%s,\"has_avx512\":%s,\"admin\":%s,"
        "\"cppc_ok\":%s,\"pawnio_ready\":%s,\"pawnio_dll\":\"%s\",\"ryzensmu_mod\":\"%s\","
        "\"code_name\":%d,\"smu_version\":\"0x%08X\",\"pm_ok\":%s,\"pm_version\":\"0x%06X\","
        "\"pm_layout_known\":%s,\"pm_layout_compatible\":%s,\"bridge_version\":\"%s\","
        "\"ppt_limit_w\":%.0f,\"tdc_limit_a\":%.0f,\"edc_limit_a\":%.0f,"
        "\"fmax_mhz\":%.0f,\"fclk_mhz\":%.0f,\"vsoc_v\":%.4f,"
        "\"co_readback_ok\":%s,\"bios_co\":",
        json_escape(cpu.brand).c_str(), json_escape(cpu.vendor).c_str(), cpu.model_key.c_str(),
        cpu.family, cpu.model, cpu.stepping,
        cpu.physical_cores, cpu.logical_cpus, cpu.smt_stride,
        cpu.is_granite_ridge ? "true" : "false",
        cpu.is_supported ? "true" : "false",
        cpu.has_avx512 ? "true" : "false",
        admin ? "true" : "false",
        cpu.cppc_ok ? "true" : "false",
        smu_ok ? "true" : "false",
        json_escape(smu.dll_path).c_str(), json_escape(smu.mod_path).c_str(),
        smu_ok ? smu.get_code_name() : -1,
        smu_ver, pm_ok ? "true" : "false", pm_ver,
        pm_layout_known(pm_ver) ? "true" : "false", tele.layout_compatible ? "true" : "false", BRIDGE_VERSION,
        tele.ppt_limit_w, tele.tdc_limit_a, tele.edc_limit_a,
        tele.fmax_mhz, tele.fclk_mhz, tele.vsoc_v,
        co_ok ? "true" : "false"
    );
    print_int_vec(co_vals);

    std::printf(",\"cppc_ranks\":[");
    for (size_t i = 0; i < cpu.cores.size(); ++i) std::printf("%s%d", i ? "," : "", cpu.cores[i].cppc);
    std::printf("],\"ccds\":[");
    for (size_t i = 0; i < cpu.ccds.size(); ++i) {
        std::printf("%s{\"ccd\":%d,\"l3_mb\":%llu,\"cores\":",
                    i ? "," : "", cpu.ccds[i].ccd_id,
                    static_cast<unsigned long long>(cpu.ccds[i].l3_mb));
        print_int_vec(cpu.ccds[i].cores);
        std::printf("}");
    }
    std::printf("],\"cores\":[");
    for (size_t i = 0; i < cpu.cores.size(); ++i) {
        const auto& ct = cpu.cores[i];
        std::printf("%s{\"id\":%d,\"ccd\":%d,\"local\":%d,\"cppc\":%d,\"apics\":[",
                    i ? "," : "", ct.id, ct.ccd, ct.local, ct.cppc);
        for (size_t j = 0; j < ct.apics.size(); ++j) std::printf("%s%u", j ? "," : "", ct.apics[j]);
        std::printf("]}");
    }
    std::printf("],\"pawnio_error\":\"%s\"}\n", json_escape(smu.last_error).c_str());
    std::fflush(stdout);
}

void print_status_json(const CpuInfo& cpu, Zen5PawnSmu& smu, bool with_co, bool with_clock) {
    Telemetry t;
    uint32_t pm_ver = 0;
    std::vector<float> pf;
    if (smu.read_pm_table(pm_ver, pf)) {
        parse_granite_pm(pm_ver, pf, cpu, t, with_clock);
    } else {
        t.cores.resize(cpu.cores.size());
    }
    for (size_t c = 0; c < cpu.cores.size() && c < t.cores.size(); ++c) {
        t.cores[c].id = cpu.cores[c].id;
        t.cores[c].ccd = cpu.cores[c].ccd;
        if (with_co && cpu.is_granite_ridge) {
            if (!smu.get_co(cpu.cores[c], t.cores[c].co)) {
                t.cores[c].co = (c < smu.last_co.size()) ? smu.last_co[c] : 0;
            }
        } else {
            t.cores[c].co = (c < smu.last_co.size()) ? smu.last_co[c] : 0;
        }
    }
    std::printf(
        "{\"ok\":true,\"pm_ok\":%s,\"pm_version\":\"0x%06X\",\"pm_layout_known\":%s,\"pm_layout_compatible\":%s,"
        "\"tdie_c\":%.1f,\"peak_temp_c\":%.1f,\"pkg_power_w\":%.1f,\"ppt_limit_w\":%.0f,"
        "\"tdc_a\":%.1f,\"tdc_limit_a\":%.0f,\"edc_a\":%.1f,\"edc_limit_a\":%.0f,"
        "\"vcore_v\":%.4f,\"vsoc_v\":%.4f,\"fclk_mhz\":%.0f,\"fmax_mhz\":%.0f,"
        "\"max_mhz\":%.0f,\"avg_mhz\":%.0f,\"cores\":[",
        t.pm_ok ? "true" : "false", t.pm_ver, t.layout_known ? "true" : "false", t.layout_compatible ? "true" : "false",
        t.tdie_c, t.peak_temp_c, t.pkg_power_w, t.ppt_limit_w,
        t.tdc_a, t.tdc_limit_a, t.edc_a, t.edc_limit_a,
        t.vcore_v, t.vsoc_v, t.fclk_mhz, t.fmax_mhz, t.max_mhz, t.avg_mhz
    );
    for (size_t c = 0; c < t.cores.size(); ++c) {
        const auto& k = t.cores[c];
        std::printf("%s{\"id\":%d,\"ccd\":%d,\"mhz\":%.0f,\"vid_v\":%.4f,\"temp_c\":%.1f,\"power_w\":%.2f,\"co\":%d}",
                    c ? "," : "", k.id, k.ccd, k.eff_mhz, k.vid_v, k.temp_c, k.power_w, k.co);
    }
    std::printf("]}\n");
    std::fflush(stdout);
}

void print_whea_json(NativeWheaReader& reader, const std::string& iso_utc, const CpuInfo& cpu) {
    std::vector<WheaHit> hits;
    bool ok = reader.query_since(iso_utc, cpu, hits);
    std::printf("{\"ok\":%s,\"native\":true,\"whea\":[", ok ? "true" : "false");
    for (size_t i = 0; i < hits.size(); ++i) {
        std::printf("%s{\"id\":%d,\"apic_id\":%d,\"core\":%d,\"ccd\":%d,\"summary\":\"%s\"}",
                    i ? "," : "", hits[i].id, hits[i].apic_id, hits[i].core, hits[i].ccd,
                    json_escape(hits[i].summary).c_str());
    }
    std::printf("]}\n");
    std::fflush(stdout);
}

int dispatch_cmd(const std::string& cmd, const std::vector<std::string>& pos,
                 const CpuInfo& cpu, bool admin, Zen5PawnSmu& smu, NativeWheaReader& whea_reader) {
    if (cmd == "ping" || cmd == "--ping") {
        std::printf("{\"ok\":true,\"pong\":true}\n");
        std::fflush(stdout);
        return 0;
    }
    if (cmd == "info" || cmd == "--info") {
        print_info_json(cpu, admin, smu);
        return 0;
    }
    if (cmd == "whea_since" || cmd == "--whea-since") {
        if (pos.empty()) { print_error("Usage: --whea-since <ISO8601_UTC>"); return 1; }
        print_whea_json(whea_reader, pos[0], cpu);
        return 0;
    }
    if (cmd == "get_co" || cmd == "--get-co") {
        std::vector<int> vals;
        for (const auto& ct : cpu.cores) {
            int v = 0;
            if (!smu.get_co(ct, v)) {
                print_error("SMU CO readback failed: " + smu.last_error);
                return 2;
            }
            vals.push_back(v);
        }
        std::printf("{\"ok\":true,\"readback_supported\":true,\"co\":");
        print_int_vec(vals);
        std::printf("}\n");
        std::fflush(stdout);
        return 0;
    }
    if (cmd == "set_co" || cmd == "--set-co") {
        if (pos.size() < 2) { print_error("Usage: --set-co <core> <offset -50..0>"); return 1; }
        int core = std::atoi(pos[0].c_str());
        int val  = std::max(CO_MIN, std::min(CO_MAX, std::atoi(pos[1].c_str())));
        if (core < 0 || static_cast<size_t>(core) >= cpu.cores.size()) {
            print_error("Core index out of range.");
            return 1;
        }
        if (!smu.set_co(cpu.cores[core], val)) {
            print_error("SMU rejected CO " + std::to_string(val) + " on core " + std::to_string(core));
            return 2;
        }
        std::printf("{\"ok\":true,\"core\":%d,\"co\":%d}\n", core, val);
        std::fflush(stdout);
        return 0;
    }
    if (cmd == "set_co_all" || cmd == "--set-co-all") {
        if (pos.empty()) { print_error("Usage: --set-co-all c0,c1,...,c15"); return 1; }
        std::vector<int> vals;
        std::stringstream ss(pos[0]);
        std::string item;
        while (std::getline(ss, item, ',')) {
            vals.push_back(std::max(CO_MIN, std::min(CO_MAX, std::atoi(item.c_str()))));
        }
        if (vals.size() == 1) vals.assign(cpu.cores.size(), vals[0]);
        if (vals.size() != cpu.cores.size()) {
            print_error("Expected " + std::to_string(cpu.cores.size()) + " comma-separated CO values.");
            return 1;
        }
        for (size_t c = 0; c < cpu.cores.size(); ++c) {
            if (!smu.set_co(cpu.cores[c], vals[c])) {
                print_error("SMU rejected CO " + std::to_string(vals[c]) + " on core " + std::to_string(c));
                return 2;
            }
        }
        std::printf("{\"ok\":true,\"co\":");
        print_int_vec(vals);
        std::printf("}\n");
        std::fflush(stdout);
        return 0;
    }
    if (cmd == "set_limits" || cmd == "--set-limits") {
        if (pos.size() < 3) { print_error("Usage: --set-limits <ppt_w> <tdc_a> <edc_a>"); return 1; }
        int ppt = std::max(PPT_MIN_W, std::min(PPT_MAX_W, std::atoi(pos[0].c_str())));
        int tdc = std::max(TDC_MIN_A, std::min(TDC_MAX_A, std::atoi(pos[1].c_str())));
        int edc = std::max(EDC_MIN_A, std::min(EDC_MAX_A, std::atoi(pos[2].c_str())));
        if (!smu.set_limits(ppt, tdc, edc)) { print_error("Limit write not verified: " + smu.last_error); return 2; }
        std::printf("{\"ok\":true,\"ppt_w\":%d,\"tdc_a\":%d,\"edc_a\":%d}\n", ppt, tdc, edc);
        std::fflush(stdout);
        return 0;
    }
    if (cmd == "reset" || cmd == "--reset") {
        int ppt = (pos.size() >= 3) ? std::max(PPT_MIN_W, std::min(PPT_MAX_W, std::atoi(pos[0].c_str()))) : STOCK_9950X_PPT;
        int tdc = (pos.size() >= 3) ? std::max(TDC_MIN_A, std::min(TDC_MAX_A, std::atoi(pos[1].c_str()))) : STOCK_9950X_TDC;
        int edc = (pos.size() >= 3) ? std::max(EDC_MIN_A, std::min(EDC_MAX_A, std::atoi(pos[2].c_str()))) : STOCK_9950X_EDC;
        bool ok_co = true;
        for (const auto& ct : cpu.cores) ok_co = smu.set_co(ct, 0) && ok_co;
        bool ok_lim = smu.set_limits(ppt, tdc, edc);
        std::printf("{\"ok\":%s,\"limits_ok\":%s,\"ppt_w\":%d,\"tdc_a\":%d,\"edc_a\":%d,\"error\":\"%s\"}\n",
                    ok_co ? "true" : "false", ok_lim ? "true" : "false",
                    ppt, tdc, edc, ok_co ? "" : json_escape(smu.last_error).c_str());
        std::fflush(stdout);
        return ok_co ? 0 : 2;
    }
    if (cmd == "status_fast" || cmd == "--status-fast") {
        print_status_json(cpu, smu, false, false);
        return 0;
    }
    if (cmd == "status_clock" || cmd == "--status-clock") {
        print_status_json(cpu, smu, true, true);
        return 0;
    }
    if (cmd == "status" || cmd == "--status" || cmd == "telemetry" || cmd == "--telemetry") {
        print_status_json(cpu, smu, true, false);
        return 0;
    }
    print_error("Unknown command: " + cmd);
    return 1;
}

}  // namespace

int main(int argc, char** argv) {
    std::string cmd = "--info";
    std::vector<std::string> pos;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--info" || a == "--status" || a == "--status-fast" || a == "--status-clock" ||
            a == "--telemetry" || a == "--get-co" || a == "--set-co" || a == "--set-co-all" ||
            a == "--set-limits" || a == "--reset" || a == "--whea-since" || a == "--daemon") {
            cmd = a;
        } else {
            pos.push_back(a);
        }
    }

    CpuInfo cpu = detect_cpu();
    bool admin = is_admin_process();
    NativeWheaReader whea_reader;

    if (cmd == "--info") {
        Zen5PawnSmu smu;
        smu.init(cpu.physical_cores);
        print_info_json(cpu, admin, smu);
        return 0;
    }

    if (cmd == "--whea-since") {
        if (pos.empty()) { print_error("Usage: --whea-since <ISO8601_UTC>"); return 1; }
        print_whea_json(whea_reader, pos[0], cpu);
        return 0;
    }

    if (!cpu.is_supported) {
        print_error("Ryzen 9000 Sweet-Spot Tuner currently supports AMD Ryzen 9 9950X (detected: " + cpu.brand +
                    "). Additional Ryzen 9000 CPUs follow one by one after silicon verification.");
        return 3;
    }

    Zen5PawnSmu smu;
    if (!smu.init(cpu.physical_cores)) {
        print_error(smu.last_error);
        return 1;
    }

    if (cmd == "--daemon") {
        std::printf("{\"ok\":true,\"daemon\":true,\"model_key\":\"%s\",\"cores\":%d,\"smt_stride\":%d}\n",
                    cpu.model_key.c_str(), cpu.physical_cores, cpu.smt_stride);
        std::fflush(stdout);
        std::string line;
        while (std::getline(std::cin, line)) {
            while (!line.empty() && (line.back() == '\r' || line.back() == '\n' || line.back() == ' ')) {
                line.pop_back();
            }
            if (line.empty()) continue;
            std::istringstream iss(line);
            std::string dcmd;
            iss >> dcmd;
            if (dcmd == "quit" || dcmd == "exit") {
                std::printf("{\"ok\":true,\"bye\":true}\n");
                std::fflush(stdout);
                break;
            }
            std::vector<std::string> dpos;
            std::string tok;
            while (iss >> tok) dpos.push_back(tok);
            dispatch_cmd(dcmd, dpos, cpu, admin, smu, whea_reader);
        }
        return 0;
    }

    return dispatch_cmd(cmd, pos, cpu, admin, smu, whea_reader);
}
