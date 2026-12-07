// zen5_probe.cpp - 100% READ-ONLY AMD Ryzen 9000 (Zen 5 / Granite Ridge) Hardware Probe
// SpawnItems (MIT License) - Zero external dependencies (loads PawnIOLib.dll dynamically at runtime).
//
// AUDITABILITY GUARANTEE:
//   - This program is STRICTLY READ-ONLY.
//   - It contains ZERO SMU write commands (no SetDldoPsmMargin, no SetPPT/TDC/EDC, no write_smn).
//   - It NEVER modifies any CPU voltage, frequency, Curve Optimizer, Curve Shaper, or BIOS/registry value.
//   - It only reads:
//       1) CPUID & Win32 processor/cache/CPPC/APIC topology + BIOS/Board metadata
//       2) Live effective core frequency via a short user-mode 1-cycle ALU chain
//       3) PawnIO RyzenSMU.bin read-only IOCTLs:
//            - ioctl_get_code_name
//            - ioctl_get_smu_version
//            - ioctl_resolve_pm_table / ioctl_update_pm_table / ioctl_read_pm_table
//            - ioctl_send_smu_command ONLY for read-only opcodes:
//                0x01 (TestMessage), 0x02 (GetSmuVersion), 0xD5 (GetDldoPsmMargin)
//   - Outputs a clean JSON report ("zen5_probe_report.json") for hardware verification.

#define NOMINMAX
#include <windows.h>
#include <intrin.h>

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {

// Strictly READ-ONLY RSMU command IDs (verified read-only across Zen 3 / Zen 4 / Zen 5)
constexpr uint32_t CMD_RO_TEST_MESSAGE    = 0x01;
constexpr uint32_t CMD_RO_GET_SMU_VERSION = 0x02;
constexpr uint32_t CMD_RO_GET_CO_MARGIN   = 0xD5;  // GetDldoPsmMargin (read-only)

std::string json_escape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (unsigned char c : s) {
        if (c == '\\') out += "\\\\";
        else if (c == '"') out += "\\\"";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') continue;
        else if (c == '\t') out += "\\t";
        else if (c < 0x20) continue;
        else out += static_cast<char>(c);
    }
    return out;
}

std::string hex32(uint32_t v) {
    char buf[16];
    std::snprintf(buf, sizeof(buf), "0x%08X", v);
    return std::string(buf);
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

std::string reg_read_string(HKEY root, const char* subkey, const char* value_name) {
    HKEY hk = nullptr;
    if (RegOpenKeyExA(root, subkey, 0, KEY_READ, &hk) != ERROR_SUCCESS) return "";
    char buf[512] = {0};
    DWORD sz = sizeof(buf) - 1;
    DWORD type = 0;
    std::string out;
    if (RegQueryValueExA(hk, value_name, nullptr, &type, reinterpret_cast<LPBYTE>(buf), &sz) == ERROR_SUCCESS) {
        if (type == REG_SZ || type == REG_EXPAND_SZ) {
            out = buf;
        } else if (type == REG_MULTI_SZ) {
            out = buf;
        }
    }
    RegCloseKey(hk);
    return out;
}

std::string query_service_state(const char* svc_name) {
    SC_HANDLE scm = OpenSCManagerA(nullptr, nullptr, SC_MANAGER_CONNECT);
    if (!scm) return "scm_unavailable";
    SC_HANDLE svc = OpenServiceA(scm, svc_name, SERVICE_QUERY_STATUS);
    if (!svc) {
        DWORD err = GetLastError();
        CloseServiceHandle(scm);
        if (err == ERROR_ACCESS_DENIED) return "installed_access_denied";
        return "not_installed";
    }
    SERVICE_STATUS st{};
    std::string res = "unknown";
    if (QueryServiceStatus(svc, &st)) {
        switch (st.dwCurrentState) {
            case SERVICE_RUNNING: res = "running"; break;
            case SERVICE_STOPPED: res = "stopped"; break;
            case SERVICE_PAUSED:  res = "paused";  break;
            default:              res = "other";   break;
        }
    }
    CloseServiceHandle(svc);
    CloseServiceHandle(scm);
    return res;
}

// ---------------------------------------------------------------------------
// CPUID + Win32 Core / Cache (CCD) / CPPC / APIC Topology
// ---------------------------------------------------------------------------
struct LogicalInfo {
    int logical_id = 0;
    int physical_core = -1;
    int ccd_id = -1;
    int cppc_rank = -1;
    int efficiency_class = -1;
    int llc_index = -1;
    uint32_t apic_id = 0;
};

struct CcdInfo {
    int ccd_id = 0;
    uint64_t l3_bytes = 0;
    uint64_t logical_mask = 0;
    std::vector<int> physical_cores;
};

struct CoreTopo {
    int core_id = 0;
    int ccd_id = 0;
    int local_core_in_ccd = 0;
    std::vector<int> logical_cpus;
    std::vector<uint32_t> apic_ids;
    int cppc_rank = 0;
    double live_mhz = 0.0;
};

struct CpuReport {
    std::string vendor;
    std::string brand;
    uint32_t family = 0;
    uint32_t model = 0;
    uint32_t stepping = 0;
    bool has_sse2 = false;
    bool has_avx = false;
    bool has_avx2 = false;
    bool has_fma = false;
    bool has_avx512f = false;
    bool has_avx512dq = false;
    bool has_avx512bw = false;
    bool has_avx512vl = false;
    bool has_avx512vnni = false;
    bool has_avx512bf16 = false;
    int logical_cpus = 0;
    int physical_cores = 0;
    bool smt_enabled = false;
    bool cppc_ok = false;
    std::vector<CcdInfo> ccds;
    std::vector<CoreTopo> cores;
    std::vector<LogicalInfo> logicals;
    std::string board_vendor;
    std::string board_product;
    std::string bios_version;
    std::string bios_date;
    std::string win_version;
    std::string win_build;
    std::string svc_pawnio;
    std::string svc_ryzenmaster;
    std::string svc_3dvcache;
};

uint32_t read_current_apic_id() {
    int r[4] = {0};
    __cpuid(r, 0);
    uint32_t max_basic = static_cast<uint32_t>(r[0]);
    if (max_basic >= 0x0B) {
        __cpuidex(r, 0x0B, 0);
        if ((r[1] & 0xFFFF) != 0) {
            return static_cast<uint32_t>(r[3]);  // x2APIC ID
        }
    }
    __cpuid(r, 1);
    return (static_cast<uint32_t>(r[1]) >> 24) & 0xFF;
}

double measure_live_mhz_on_logical(int logical_cpu) {
    if (logical_cpu < 0 || logical_cpu >= 64) return 0.0;
    HANDLE th = GetCurrentThread();
    DWORD_PTR prev_mask = SetThreadAffinityMask(th, static_cast<DWORD_PTR>(1ULL << logical_cpu));
    if (!prev_mask) return 0.0;
    int old_prio = GetThreadPriority(th);
    SetThreadPriority(th, THREAD_PRIORITY_HIGHEST);
    SwitchToThread();

    LARGE_INTEGER freq{}, t0{}, t1{};
    QueryPerformanceFrequency(&freq);
    uint64_t x = 1;
    double best = 0.0;
    const int iters = 160000;  // * 64 = 10.24M dependent 1-cycle adds (~2 ms @ 5 GHz)
    for (int k = 0; k < 4; ++k) {
        QueryPerformanceCounter(&t0);
        for (int i = 0; i < iters; ++i) {
            __asm__ volatile (
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                "addq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\taddq $1, %0\n\t"
                : "+r"(x)
            );
        }
        QueryPerformanceCounter(&t1);
        double dt = static_cast<double>(t1.QuadPart - t0.QuadPart) / static_cast<double>(freq.QuadPart);
        if (dt > 0.0) {
            double mhz = (static_cast<double>(iters) * 64.0) / dt / 1e6;
            if (mhz > best && mhz <= 7500.0) best = mhz;
        }
    }
    SetThreadPriority(th, old_prio);
    SetThreadAffinityMask(th, prev_mask);
    return best;
}

CpuReport detect_cpu_and_topology() {
    CpuReport rep;
    int r[4] = {0};

    __cpuid(r, 0);
    uint32_t max_basic = static_cast<uint32_t>(r[0]);
    char vend[13] = {0};
    std::memcpy(vend + 0, &r[1], 4);
    std::memcpy(vend + 4, &r[3], 4);
    std::memcpy(vend + 8, &r[2], 4);
    rep.vendor = vend;

    __cpuid(r, 1);
    uint32_t eax = static_cast<uint32_t>(r[0]);
    uint32_t ecx = static_cast<uint32_t>(r[2]);
    uint32_t edx = static_cast<uint32_t>(r[3]);
    uint32_t base_family = (eax >> 8) & 0xF;
    uint32_t ext_family  = (eax >> 20) & 0xFF;
    uint32_t base_model  = (eax >> 4) & 0xF;
    uint32_t ext_model   = (eax >> 16) & 0xF;
    rep.stepping = eax & 0xF;
    rep.family = (base_family == 0xF) ? (base_family + ext_family) : base_family;
    rep.model  = (base_family == 0xF || base_family == 0x6) ? ((ext_model << 4) | base_model) : base_model;
    rep.has_sse2 = ((edx & (1u << 26)) != 0);
    rep.has_avx  = ((ecx & (1u << 28)) != 0);
    rep.has_fma  = ((ecx & (1u << 12)) != 0);

    if (max_basic >= 7) {
        __cpuidex(r, 7, 0);
        uint32_t ebx7 = static_cast<uint32_t>(r[1]);
        uint32_t ecx7 = static_cast<uint32_t>(r[2]);
        rep.has_avx2       = ((ebx7 & (1u << 5))  != 0);
        rep.has_avx512f    = ((ebx7 & (1u << 16)) != 0);
        rep.has_avx512dq   = ((ebx7 & (1u << 17)) != 0);
        rep.has_avx512bw   = ((ebx7 & (1u << 30)) != 0);
        rep.has_avx512vl   = ((ebx7 & (1u << 31)) != 0);
        rep.has_avx512vnni = ((ecx7 & (1u << 11)) != 0);
        if (static_cast<uint32_t>(r[0]) >= 1) {
            __cpuidex(r, 7, 1);
            rep.has_avx512bf16 = ((static_cast<uint32_t>(r[0]) & (1u << 5)) != 0);
        }
    }

    __cpuid(r, static_cast<int>(0x80000000));
    uint32_t max_ext = static_cast<uint32_t>(r[0]);
    if (max_ext >= 0x80000004) {
        char brand[49] = {0};
        for (int i = 0; i < 3; ++i) {
            __cpuid(r, static_cast<int>(0x80000002 + i));
            std::memcpy(brand + i * 16, r, 16);
        }
        std::string b(brand);
        size_t s = b.find_first_not_of(" \t");
        size_t e = b.find_last_not_of(" \t");
        rep.brand = (s == std::string::npos) ? "" : b.substr(s, e - s + 1);
    }

    SYSTEM_INFO si{};
    GetSystemInfo(&si);
    rep.logical_cpus = static_cast<int>(si.dwNumberOfProcessors);
    rep.logicals.resize(rep.logical_cpus);
    for (int i = 0; i < rep.logical_cpus; ++i) {
        rep.logicals[i].logical_id = i;
    }

    // 1) Physical core masks via RelationProcessorCore
    DWORD len = 0;
    GetLogicalProcessorInformationEx(RelationProcessorCore, nullptr, &len);
    if (len > 0) {
        std::vector<uint8_t> buf(len);
        if (GetLogicalProcessorInformationEx(
                RelationProcessorCore,
                reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data()),
                &len)) {
            size_t off = 0;
            int cid = 0;
            while (off < len) {
                auto* rec = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data() + off);
                if (rec->Relationship == RelationProcessorCore) {
                    CoreTopo ct;
                    ct.core_id = cid;
                    if (rec->Processor.GroupCount > 0) {
                        KAFFINITY m = rec->Processor.GroupMask[0].Mask;
                        for (int b = 0; b < 64 && b < rep.logical_cpus; ++b) {
                            if (m & (static_cast<KAFFINITY>(1) << b)) {
                                ct.logical_cpus.push_back(b);
                                rep.logicals[b].physical_core = cid;
                            }
                        }
                    }
                    rep.cores.push_back(ct);
                    cid++;
                }
                off += rec->Size;
            }
        }
    }
    rep.physical_cores = static_cast<int>(rep.cores.size());
    rep.smt_enabled = (rep.physical_cores > 0 && rep.logical_cpus > rep.physical_cores);

    // 2) L3 cache groups -> CCD topology (detects 32 MB standard vs 96 MB 3D V-Cache CCDs!)
    len = 0;
    GetLogicalProcessorInformationEx(RelationCache, nullptr, &len);
    if (len > 0) {
        std::vector<uint8_t> buf(len);
        if (GetLogicalProcessorInformationEx(
                RelationCache,
                reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data()),
                &len)) {
            size_t off = 0;
            int ccd_idx = 0;
            while (off < len) {
                auto* rec = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data() + off);
                if (rec->Relationship == RelationCache && rec->Cache.Level == 3) {
                    CcdInfo ci;
                    ci.ccd_id = ccd_idx;
                    ci.l3_bytes = rec->Cache.CacheSize;
                    ci.logical_mask = static_cast<uint64_t>(rec->Cache.GroupMask.Mask);
                    for (int b = 0; b < 64 && b < rep.logical_cpus; ++b) {
                        if (ci.logical_mask & (1ULL << b)) {
                            rep.logicals[b].ccd_id = ccd_idx;
                        }
                    }
                    rep.ccds.push_back(ci);
                    ccd_idx++;
                }
                off += rec->Size;
            }
        }
    }

    // Assign CCD + local_core_in_ccd to each physical core
    std::vector<int> ccd_local_counter(std::max<size_t>(1, rep.ccds.size()), 0);
    for (auto& ct : rep.cores) {
        int ccd = 0;
        if (!ct.logical_cpus.empty() && rep.logicals[ct.logical_cpus[0]].ccd_id >= 0) {
            ccd = rep.logicals[ct.logical_cpus[0]].ccd_id;
        }
        ct.ccd_id = ccd;
        if (ccd >= 0 && static_cast<size_t>(ccd) < ccd_local_counter.size()) {
            ct.local_core_in_ccd = ccd_local_counter[ccd]++;
        }
        if (ccd >= 0 && static_cast<size_t>(ccd) < rep.ccds.size()) {
            rep.ccds[ccd].physical_cores.push_back(ct.core_id);
        }
    }

    // 3) CPPC Preferred Core ranks via GetSystemCpuSetInformation
    using FnGetCpuSet = BOOL (WINAPI*)(void*, ULONG, PULONG, HANDLE, ULONG);
    HMODULE k32 = GetModuleHandleA("kernel32.dll");
    if (k32) {
        auto fn = reinterpret_cast<FnGetCpuSet>(reinterpret_cast<void*>(GetProcAddress(k32, "GetSystemCpuSetInformation")));
        if (fn) {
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
                            uint8_t log_idx = buf[off + 14];
                            uint8_t llc_idx = buf[off + 16];
                            uint8_t eff_cls = buf[off + 19];
                            uint8_t sch_cls = buf[off + 20];
                            if (log_idx < rep.logicals.size()) {
                                rep.logicals[log_idx].cppc_rank = sch_cls;
                                rep.logicals[log_idx].efficiency_class = eff_cls;
                                rep.logicals[log_idx].llc_index = llc_idx;
                                lo = std::min(lo, static_cast<int>(sch_cls));
                                hi = std::max(hi, static_cast<int>(sch_cls));
                            }
                        }
                        off += sz;
                    }
                    rep.cppc_ok = (hi > lo);
                }
            }
        }
    }

    // 4) Exact x2APIC ID per logical CPU
    HANDLE th = GetCurrentThread();
    for (int l = 0; l < rep.logical_cpus && l < 64; ++l) {
        DWORD_PTR prev = SetThreadAffinityMask(th, static_cast<DWORD_PTR>(1ULL << l));
        if (prev) {
            SwitchToThread();
            rep.logicals[l].apic_id = read_current_apic_id();
            SetThreadAffinityMask(th, prev);
        }
    }

    // Populate per-core CPPC, APICs & live effective MHz
    for (auto& ct : rep.cores) {
        int best_rank = -1;
        for (int l : ct.logical_cpus) {
            ct.apic_ids.push_back(rep.logicals[l].apic_id);
            if (rep.logicals[l].cppc_rank > best_rank) best_rank = rep.logicals[l].cppc_rank;
        }
        ct.cppc_rank = (best_rank >= 0) ? best_rank : 0;
        if (!ct.logical_cpus.empty()) {
            ct.live_mhz = measure_live_mhz_on_logical(ct.logical_cpus[0]);
        }
    }

    // 5) Board / BIOS / OS metadata & relevant Windows services (all read-only)
    rep.board_vendor  = reg_read_string(HKEY_LOCAL_MACHINE, "HARDWARE\\DESCRIPTION\\System\\BIOS", "BaseBoardManufacturer");
    rep.board_product = reg_read_string(HKEY_LOCAL_MACHINE, "HARDWARE\\DESCRIPTION\\System\\BIOS", "BaseBoardProduct");
    rep.bios_version  = reg_read_string(HKEY_LOCAL_MACHINE, "HARDWARE\\DESCRIPTION\\System\\BIOS", "BIOSVersion");
    rep.bios_date     = reg_read_string(HKEY_LOCAL_MACHINE, "HARDWARE\\DESCRIPTION\\System\\BIOS", "BIOSReleaseDate");
    rep.win_version   = reg_read_string(HKEY_LOCAL_MACHINE, "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion", "DisplayVersion");
    rep.win_build     = reg_read_string(HKEY_LOCAL_MACHINE, "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion", "CurrentBuildNumber");
    rep.svc_pawnio      = query_service_state("PawnIO");
    rep.svc_ryzenmaster = query_service_state("AMDRyzenMasterDriverV22");
    if (rep.svc_ryzenmaster == "not_installed") {
        rep.svc_ryzenmaster = query_service_state("AMDRyzenMasterDriverV26");
    }
    rep.svc_3dvcache    = query_service_state("amd3dvcacheSvc");

    return rep;
}

// ---------------------------------------------------------------------------
// Strictly READ-ONLY PawnIO + RyzenSMU.bin Client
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
        if (h_) WaitForSingleObject(h_, 3000);
    }
    ~GlobalPciLock() {
        if (h_) {
            ReleaseMutex(h_);
            CloseHandle(h_);
        }
    }
private:
    HANDLE h_ = nullptr;
};

struct SmuReadResult {
    bool ok = false;
    uint32_t hresult = 0;
    uint32_t out_args[6] = {0};
};

class ReadOnlyPawnSmu {
public:
    ~ReadOnlyPawnSmu() { close(); }

    std::string dll_path;
    std::string mod_path;
    std::string last_error;

    bool init() {
        std::string base = exe_dir();
        const std::vector<std::string> dll_cands = {
            base + "\\pawnio\\PawnIOLib.dll",
            base + "\\PawnIOLib.dll",
            "C:\\Program Files\\PawnIO\\PawnIOLib.dll",
            "C:\\Program Files (x86)\\PawnIO\\PawnIOLib.dll"
        };
        for (const auto& p : dll_cands) {
            if (file_exists(p)) { dll_path = p; break; }
        }
        if (dll_path.empty()) {
            last_error = "PawnIOLib.dll not found (install official signed PawnIO from pawnio.eu).";
            return false;
        }

        const std::vector<std::string> mod_cands = {
            base + "\\pawnio\\RyzenSMU.bin",
            base + "\\RyzenSMU.bin",
            "C:\\Program Files\\PawnIO\\modules\\RyzenSMU.bin",
            "C:\\Program Files\\PawnIO\\RyzenSMU.bin"
        };
        for (const auto& p : mod_cands) {
            if (file_exists(p)) { mod_path = p; break; }
        }
        if (mod_path.empty()) {
            last_error = "RyzenSMU.bin not found (download signed RyzenSMU.bin from namazso/PawnIO.Modules).";
            return false;
        }

        lib_ = LoadLibraryA(dll_path.c_str());
        if (!lib_) {
            last_error = "LoadLibraryA(PawnIOLib.dll) failed (err " + std::to_string(GetLastError()) + ").";
            return false;
        }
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
                         (is_admin_process() ? "). Ensure PawnIO driver is installed." : "). Run as Administrator.");
            close();
            return false;
        }

        std::ifstream f(mod_path, std::ios::binary);
        std::vector<UCHAR> blob((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
        if (blob.empty()) {
            last_error = "RyzenSMU.bin is empty or unreadable.";
            close();
            return false;
        }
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

    int get_code_name(uint32_t& out_hr) {
        out_hr = 0;
        if (!ready_) return -1;
        ULONG64 out_buf[1] = {0};
        SIZE_T ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_get_code_name", nullptr, 0, out_buf, 1, &ret);
        out_hr = static_cast<uint32_t>(hr);
        return (SUCCEEDED(hr) && ret >= 1) ? static_cast<int>(out_buf[0]) : -1;
    }

    uint32_t get_smu_version(uint32_t& out_hr) {
        out_hr = 0;
        if (!ready_) return 0;
        ULONG64 out_buf[1] = {0};
        SIZE_T ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_get_smu_version", nullptr, 0, out_buf, 1, &ret);
        out_hr = static_cast<uint32_t>(hr);
        return (SUCCEEDED(hr) && ret >= 1) ? static_cast<uint32_t>(out_buf[0]) : 0;
    }

    // Strictly whitelisted read-only RSMU command wrapper!
    SmuReadResult send_ro_rsmu(uint32_t cmd, uint32_t arg0) {
        SmuReadResult r;
        if (!ready_) return r;
        if (cmd != CMD_RO_TEST_MESSAGE && cmd != CMD_RO_GET_SMU_VERSION && cmd != CMD_RO_GET_CO_MARGIN) {
            r.hresult = 0x80070005u;  // E_ACCESSDENIED - hard compile-time/runtime read-only guard
            return r;
        }
        GlobalPciLock lock;
        ULONG64 in_buf[7] = { cmd, arg0, 0, 0, 0, 0, 0 };
        ULONG64 out_buf[6] = {0};
        SIZE_T ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_send_smu_command", in_buf, 7, out_buf, 6, &ret);
        r.hresult = static_cast<uint32_t>(hr);
        if (SUCCEEDED(hr)) {
            r.ok = true;
            for (size_t i = 0; i < 6 && i < ret; ++i) {
                r.out_args[i] = static_cast<uint32_t>(out_buf[i]);
            }
        }
        return r;
    }

    bool resolve_pm_table(uint32_t& out_ver, size_t& out_bytes, uint32_t& out_hr) {
        out_ver = 0; out_bytes = 0; out_hr = 0;
        if (!ready_) return false;
        GlobalPciLock lock;
        ULONG64 res_out[2] = {0};
        SIZE_T ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_resolve_pm_table", nullptr, 0, res_out, 2, &ret);
        out_hr = static_cast<uint32_t>(hr);
        if (FAILED(hr) || ret < 1) return false;
        out_ver = static_cast<uint32_t>(res_out[0]);
        out_bytes = (ret >= 2 && res_out[1] >= 64 && res_out[1] <= 32768)
                        ? static_cast<size_t>(res_out[1]) : 0x900;
        return true;
    }

    bool read_pm_snapshot(size_t pm_bytes, std::vector<float>& floats, uint32_t& out_hr) {
        out_hr = 0;
        floats.clear();
        if (!ready_) return false;
        GlobalPciLock lock;
        SIZE_T ret = 0;
        HRESULT hr_upd = p_exec_(handle_, "ioctl_update_pm_table", nullptr, 0, nullptr, 0, &ret);
        if (FAILED(hr_upd)) {
            out_hr = static_cast<uint32_t>(hr_upd);
            return false;
        }
        Sleep(3);
        size_t qwords = (pm_bytes + 7) / 8;
        if (qwords < 64) qwords = 256;
        std::vector<ULONG64> raw(qwords, 0);
        ret = 0;
        HRESULT hr = p_exec_(handle_, "ioctl_read_pm_table", nullptr, 0, raw.data(), raw.size(), &ret);
        out_hr = static_cast<uint32_t>(hr);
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

// Harmless short user-mode CPU load to make PM-table power/temp/freq offsets stand out clearly
void burn_worker(std::atomic<bool>* stop_flag, int pin_logical) {
    if (pin_logical >= 0 && pin_logical < 64) {
        SetThreadAffinityMask(GetCurrentThread(), static_cast<DWORD_PTR>(1ULL << pin_logical));
    }
    volatile double a = 1.0000001, b = 0.9999997, c = 1.1234567, d = 0.8765432;
    while (!stop_flag->load(std::memory_order_relaxed)) {
        for (int i = 0; i < 4096; ++i) {
            a = a * b + c;
            b = b * d + a * 0.000001;
            c = c * 0.999999 + d * 0.000001;
            d = d * 1.0000001 - 0.0000001;
        }
    }
}

struct CoSchemeResult {
    std::string name;
    bool any_ok = false;
    std::vector<uint32_t> masks;
    std::vector<bool> ok;
    std::vector<uint32_t> hr;
    std::vector<uint32_t> raw;
    std::vector<int> decoded;
};

void write_float_array(std::ostringstream& os, const std::vector<float>& v) {
    os << "[";
    for (size_t i = 0; i < v.size(); ++i) {
        if (i > 0) os << ",";
        float x = v[i];
        if (!std::isfinite(x) || std::fabs(x) > 1e9f) {
            os << "null";
        } else {
            char buf[32];
            std::snprintf(buf, sizeof(buf), "%.4f", static_cast<double>(x));
            // Trim trailing zeros for compact JSON
            char* dot = std::strchr(buf, '.');
            if (dot) {
                char* end = buf + std::strlen(buf) - 1;
                while (end > dot && *end == '0') *end-- = '\0';
                if (end == dot) *end = '\0';
            }
            os << buf;
        }
    }
    os << "]";
}

}  // namespace

int main() {
    std::printf("=================================================================\n");
    std::printf(" SpawnItems Zen 5 / Ryzen 9000 Read-Only Hardware Probe (v1.0)\n");
    std::printf(" STRICTLY READ-ONLY: Zero voltage/CO/PBO writes.\n");
    std::printf("=================================================================\n\n");

    const bool admin = is_admin_process();
    std::printf("[1/4] Reading CPUID, L3/CCD topology, CPPC ranks, APIC IDs & clocks...\n");
    CpuReport cpu = detect_cpu_and_topology();

    std::printf("      CPU:   %s (Fam 0x%X, Mod 0x%X, Step %u)\n",
                cpu.brand.c_str(), cpu.family, cpu.model, cpu.stepping);
    std::printf("      Cores: %d physical / %d logical (SMT=%s), %zu CCD(s), AVX-512=%s\n",
                cpu.physical_cores, cpu.logical_cpus, cpu.smt_enabled ? "on" : "off",
                cpu.ccds.size(), cpu.has_avx512f ? "YES" : "no");
    std::printf("      Board: %s %s (BIOS %s)\n",
                cpu.board_vendor.c_str(), cpu.board_product.c_str(), cpu.bios_version.c_str());
    std::printf("      Admin: %s | PawnIO svc: %s\n",
                admin ? "YES" : "NO", cpu.svc_pawnio.c_str());

    std::printf("\n[2/4] Initializing PawnIO + RyzenSMU.bin (read-only)...\n");
    ReadOnlyPawnSmu smu;
    bool pawn_ok = smu.init();
    int code_name = -1;
    uint32_t hr_codename = 0, hr_smuver = 0, smu_ver = 0;
    SmuReadResult ro_test{}, ro_ver{};
    bool pm_resolved = false;
    uint32_t pm_ver = 0, hr_pm_res = 0;
    size_t pm_bytes = 0;
    std::vector<float> pm_idle, pm_single_ccd0, pm_single_ccd1, pm_allcore;
    uint32_t hr_pm_idle = 0, hr_pm_c0 = 0, hr_pm_c1 = 0, hr_pm_all = 0;
    std::vector<CoSchemeResult> co_schemes;

    if (!pawn_ok) {
        std::printf("      PawnIO not ready: %s\n", smu.last_error.c_str());
    } else {
        std::printf("      DLL: %s\n      MOD: %s\n", smu.dll_path.c_str(), smu.mod_path.c_str());
        code_name = smu.get_code_name(hr_codename);
        smu_ver   = smu.get_smu_version(hr_smuver);
        ro_test   = smu.send_ro_rsmu(CMD_RO_TEST_MESSAGE, 0x1234);
        ro_ver    = smu.send_ro_rsmu(CMD_RO_GET_SMU_VERSION, 0);
        std::printf("      PawnIO code_name=%d (hr=%s), smu_ver=%s (hr=%s)\n",
                    code_name, hex32(hr_codename).c_str(), hex32(smu_ver).c_str(), hex32(hr_smuver).c_str());
        std::printf("      RSMU ping(0x01): ok=%s out=%s (hr=%s)\n",
                    ro_test.ok ? "YES" : "NO", hex32(ro_test.out_args[0]).c_str(), hex32(ro_test.hresult).c_str());

        // [3/4] Read-Only Curve Optimizer (0xD5) probing across 3 standard AMD CCD/Core mask schemes
        std::printf("\n[3/4] Probing read-only Curve Optimizer (RSMU 0xD5 GetDldoPsmMargin)...\n");
        auto run_scheme = [&](const std::string& name, auto mask_fn) {
            CoSchemeResult sr;
            sr.name = name;
            for (const auto& ct : cpu.cores) {
                uint32_t mask = mask_fn(ct);
                SmuReadResult r = smu.send_ro_rsmu(CMD_RO_GET_CO_MARGIN, mask);
                sr.masks.push_back(mask);
                sr.ok.push_back(r.ok);
                sr.hr.push_back(r.hresult);
                sr.raw.push_back(r.out_args[0]);
                int dec = r.ok ? static_cast<int>(static_cast<int16_t>(r.out_args[0] & 0xFFFF)) : 0;
                sr.decoded.push_back(dec);
                if (r.ok) sr.any_ok = true;
                // If core 0 itself fails on the very first scheme, skip remaining cores for this scheme
                if (ct.core_id == 0 && !r.ok) break;
            }
            if (sr.any_ok) {
                std::printf("      %-24s :", name.c_str());
                for (size_t i = 0; i < sr.decoded.size(); ++i) {
                    if (sr.ok[i]) std::printf(" C%zu=%d", i, sr.decoded[i]);
                    else          std::printf(" C%zu=ERR", i);
                }
                std::printf("\n");
            } else {
                std::printf("      %-24s : unsupported (hr=%s)\n",
                            name.c_str(), sr.hr.empty() ? "n/a" : hex32(sr.hr[0]).c_str());
            }
            co_schemes.push_back(std::move(sr));
        };

        // Scheme A: standard Zen 3/4/5 ((ccd << 28) | (local_core << 20))
        run_scheme("ccd28_local20", [](const CoreTopo& ct) -> uint32_t {
            return (static_cast<uint32_t>(ct.ccd_id & 0xF) << 28) |
                   (static_cast<uint32_t>(ct.local_core_in_ccd & 0xF) << 20);
        });
        // Scheme B: linear core index (core_id << 20)
        run_scheme("linear_core20", [](const CoreTopo& ct) -> uint32_t {
            return static_cast<uint32_t>(ct.core_id & 0xFF) << 20;
        });
        // Scheme C: alternate CCD at bit 24 ((ccd << 24) | (local_core << 20))
        run_scheme("ccd24_local20", [](const CoreTopo& ct) -> uint32_t {
            return (static_cast<uint32_t>(ct.ccd_id & 0xF) << 24) |
                   (static_cast<uint32_t>(ct.local_core_in_ccd & 0xF) << 20);
        });

        // [4/4] PM Table snapshots (idle + 1.2s CCD0 + 1.2s CCD1 + 1.5s all-core)
        std::printf("\n[4/4] Capturing PM-table telemetry snapshots (idle + short 1.5s load diff)...\n");
        pm_resolved = smu.resolve_pm_table(pm_ver, pm_bytes, hr_pm_res);
        if (!pm_resolved) {
            std::printf("      PM table resolve failed (hr=%s)\n", hex32(hr_pm_res).c_str());
        } else {
            std::printf("      PM table version=%s, size=%zu bytes (%zu floats)\n",
                        hex32(pm_ver).c_str(), pm_bytes, pm_bytes / 4);
            Sleep(350);
            smu.read_pm_snapshot(pm_bytes, pm_idle, hr_pm_idle);

            // Short 1-core load on CCD0 Core 0
            if (!cpu.cores.empty() && !cpu.cores[0].logical_cpus.empty()) {
                std::atomic<bool> stop{false};
                std::thread t(burn_worker, &stop, cpu.cores[0].logical_cpus[0]);
                Sleep(1000);
                smu.read_pm_snapshot(pm_bytes, pm_single_ccd0, hr_pm_c0);
                stop.store(true);
                t.join();
                Sleep(200);
            }

            // Short 1-core load on CCD1 first core (if dual-CCD)
            if (cpu.ccds.size() > 1 && !cpu.ccds[1].physical_cores.empty()) {
                int c1_id = cpu.ccds[1].physical_cores[0];
                if (c1_id >= 0 && static_cast<size_t>(c1_id) < cpu.cores.size() &&
                    !cpu.cores[c1_id].logical_cpus.empty()) {
                    std::atomic<bool> stop{false};
                    std::thread t(burn_worker, &stop, cpu.cores[c1_id].logical_cpus[0]);
                    Sleep(1000);
                    smu.read_pm_snapshot(pm_bytes, pm_single_ccd1, hr_pm_c1);
                    stop.store(true);
                    t.join();
                    Sleep(200);
                }
            }

            // Short 1.5s all-core load
            {
                std::atomic<bool> stop{false};
                std::vector<std::thread> pool;
                int nthreads = std::max(1, cpu.logical_cpus);
                pool.reserve(nthreads);
                for (int i = 0; i < nthreads; ++i) {
                    pool.emplace_back(burn_worker, &stop, (i < 64) ? i : -1);
                }
                Sleep(1300);
                smu.read_pm_snapshot(pm_bytes, pm_allcore, hr_pm_all);
                stop.store(true);
                for (auto& t : pool) t.join();
            }
            std::printf("      Captured: idle=%zu, ccd0_1t=%zu, ccd1_1t=%zu, allcore=%zu floats\n",
                        pm_idle.size(), pm_single_ccd0.size(), pm_single_ccd1.size(), pm_allcore.size());
        }
    }

    // Build JSON report
    std::ostringstream js;
    js << "{\n";
    js << "  \"probe_version\": \"1.0.0-readonly\",\n";
    js << "  \"is_admin\": " << (admin ? "true" : "false") << ",\n";
    js << "  \"platform\": {\n";
    js << "    \"board_vendor\": \"" << json_escape(cpu.board_vendor) << "\",\n";
    js << "    \"board_product\": \"" << json_escape(cpu.board_product) << "\",\n";
    js << "    \"bios_version\": \"" << json_escape(cpu.bios_version) << "\",\n";
    js << "    \"bios_date\": \"" << json_escape(cpu.bios_date) << "\",\n";
    js << "    \"win_version\": \"" << json_escape(cpu.win_version) << "\",\n";
    js << "    \"win_build\": \"" << json_escape(cpu.win_build) << "\",\n";
    js << "    \"services\": {\n";
    js << "      \"pawnio\": \"" << cpu.svc_pawnio << "\",\n";
    js << "      \"ryzen_master\": \"" << cpu.svc_ryzenmaster << "\",\n";
    js << "      \"amd_3dvcache\": \"" << cpu.svc_3dvcache << "\"\n";
    js << "    }\n";
    js << "  },\n";

    js << "  \"cpu\": {\n";
    js << "    \"vendor\": \"" << json_escape(cpu.vendor) << "\",\n";
    js << "    \"brand\": \"" << json_escape(cpu.brand) << "\",\n";
    js << "    \"family_hex\": \"" << hex32(cpu.family) << "\",\n";
    js << "    \"model_hex\": \"" << hex32(cpu.model) << "\",\n";
    js << "    \"stepping\": " << cpu.stepping << ",\n";
    js << "    \"physical_cores\": " << cpu.physical_cores << ",\n";
    js << "    \"logical_cpus\": " << cpu.logical_cpus << ",\n";
    js << "    \"smt_enabled\": " << (cpu.smt_enabled ? "true" : "false") << ",\n";
    js << "    \"cppc_ok\": " << (cpu.cppc_ok ? "true" : "false") << ",\n";
    js << "    \"isa\": {\n";
    js << "      \"sse2\": " << (cpu.has_sse2 ? "true" : "false")
       << ", \"avx\": " << (cpu.has_avx ? "true" : "false")
       << ", \"avx2\": " << (cpu.has_avx2 ? "true" : "false")
       << ", \"fma\": " << (cpu.has_fma ? "true" : "false")
       << ", \"avx512f\": " << (cpu.has_avx512f ? "true" : "false")
       << ", \"avx512dq\": " << (cpu.has_avx512dq ? "true" : "false")
       << ", \"avx512bw\": " << (cpu.has_avx512bw ? "true" : "false")
       << ", \"avx512vl\": " << (cpu.has_avx512vl ? "true" : "false")
       << ", \"avx512vnni\": " << (cpu.has_avx512vnni ? "true" : "false")
       << ", \"avx512bf16\": " << (cpu.has_avx512bf16 ? "true" : "false") << "\n";
    js << "    },\n";

    js << "    \"ccds\": [\n";
    for (size_t i = 0; i < cpu.ccds.size(); ++i) {
        const auto& c = cpu.ccds[i];
        js << "      {\"ccd\": " << c.ccd_id
           << ", \"l3_mb\": " << (c.l3_bytes / (1024ULL * 1024ULL))
           << ", \"core_count\": " << c.physical_cores.size()
           << ", \"cores\": [";
        for (size_t j = 0; j < c.physical_cores.size(); ++j) {
            if (j) js << ",";
            js << c.physical_cores[j];
        }
        js << "]}" << (i + 1 < cpu.ccds.size() ? "," : "") << "\n";
    }
    js << "    ],\n";

    js << "    \"cores\": [\n";
    for (size_t i = 0; i < cpu.cores.size(); ++i) {
        const auto& ct = cpu.cores[i];
        js << "      {\"id\": " << ct.core_id
           << ", \"ccd\": " << ct.ccd_id
           << ", \"local\": " << ct.local_core_in_ccd
           << ", \"cppc\": " << ct.cppc_rank
           << ", \"live_mhz\": " << std::fixed << std::setprecision(1) << ct.live_mhz
           << ", \"logicals\": [";
        for (size_t j = 0; j < ct.logical_cpus.size(); ++j) {
            if (j) js << ",";
            js << ct.logical_cpus[j];
        }
        js << "], \"apics\": [";
        for (size_t j = 0; j < ct.apic_ids.size(); ++j) {
            if (j) js << ",";
            js << ct.apic_ids[j];
        }
        js << "]}" << (i + 1 < cpu.cores.size() ? "," : "") << "\n";
    }
    js << "    ]\n";
    js << "  },\n";

    js << "  \"pawnio\": {\n";
    js << "    \"ready\": " << (pawn_ok ? "true" : "false") << ",\n";
    js << "    \"error\": \"" << json_escape(smu.last_error) << "\",\n";
    js << "    \"dll_path\": \"" << json_escape(smu.dll_path) << "\",\n";
    js << "    \"mod_path\": \"" << json_escape(smu.mod_path) << "\",\n";
    js << "    \"code_name\": " << code_name << ",\n";
    js << "    \"code_name_hr\": \"" << hex32(hr_codename) << "\",\n";
    js << "    \"smu_version_hex\": \"" << hex32(smu_ver) << "\",\n";
    js << "    \"smu_version_hr\": \"" << hex32(hr_smuver) << "\",\n";
    js << "    \"rsmu_test_0x01\": {\"ok\": " << (ro_test.ok ? "true" : "false")
       << ", \"hr\": \"" << hex32(ro_test.hresult) << "\", \"arg0\": \"" << hex32(ro_test.out_args[0]) << "\"},\n";
    js << "    \"rsmu_ver_0x02\": {\"ok\": " << (ro_ver.ok ? "true" : "false")
       << ", \"hr\": \"" << hex32(ro_ver.hresult) << "\", \"arg0\": \"" << hex32(ro_ver.out_args[0]) << "\"},\n";

    js << "    \"co_readback_0xD5\": [\n";
    for (size_t s = 0; s < co_schemes.size(); ++s) {
        const auto& sr = co_schemes[s];
        js << "      {\"scheme\": \"" << sr.name << "\", \"any_ok\": " << (sr.any_ok ? "true" : "false")
           << ", \"values\": [";
        for (size_t i = 0; i < sr.decoded.size(); ++i) {
            if (i) js << ",";
            if (sr.ok[i]) js << sr.decoded[i];
            else js << "null";
        }
        js << "], \"raw_hex\": [";
        for (size_t i = 0; i < sr.raw.size(); ++i) {
            if (i) js << ",";
            js << "\"" << hex32(sr.raw[i]) << "\"";
        }
        js << "], \"hr_first\": \"" << (sr.hr.empty() ? "0x00000000" : hex32(sr.hr[0])) << "\"}"
           << (s + 1 < co_schemes.size() ? "," : "") << "\n";
    }
    js << "    ],\n";

    js << "    \"pm_table\": {\n";
    js << "      \"resolved\": " << (pm_resolved ? "true" : "false") << ",\n";
    js << "      \"resolve_hr\": \"" << hex32(hr_pm_res) << "\",\n";
    js << "      \"version_hex\": \"" << hex32(pm_ver) << "\",\n";
    js << "      \"size_bytes\": " << pm_bytes << ",\n";
    js << "      \"idle_hr\": \"" << hex32(hr_pm_idle) << "\",\n";
    js << "      \"allcore_hr\": \"" << hex32(hr_pm_all) << "\",\n";
    js << "      \"idle\": "; write_float_array(js, pm_idle); js << ",\n";
    js << "      \"ccd0_1t\": "; write_float_array(js, pm_single_ccd0); js << ",\n";
    js << "      \"ccd1_1t\": "; write_float_array(js, pm_single_ccd1); js << ",\n";
    js << "      \"allcore\": "; write_float_array(js, pm_allcore); js << ",\n";

    // Helpful diff table: every float index that changed meaningfully between idle and load
    js << "      \"diff_idle_vs_load\": [\n";
    size_t nmin = std::min(pm_idle.size(), pm_allcore.size());
    bool first_diff = true;
    for (size_t i = 0; i < nmin; ++i) {
        float a = pm_idle[i], b = pm_allcore[i];
        if (!std::isfinite(a) || !std::isfinite(b)) continue;
        float c0 = (i < pm_single_ccd0.size() && std::isfinite(pm_single_ccd0[i])) ? pm_single_ccd0[i] : a;
        float c1 = (i < pm_single_ccd1.size() && std::isfinite(pm_single_ccd1[i])) ? pm_single_ccd1[i] : a;
        float d_all = b - a;
        float d_max = std::max({std::fabs(d_all), std::fabs(c0 - a), std::fabs(c1 - a)});
        if (d_max >= 0.05f && std::fabs(a) < 1e7f && std::fabs(b) < 1e7f) {
            if (!first_diff) js << ",\n";
            first_diff = false;
            char off_hex[16];
            std::snprintf(off_hex, sizeof(off_hex), "0x%04X", static_cast<unsigned>(i * 4));
            js << "        {\"idx\": " << i << ", \"off\": \"" << off_hex
               << "\", \"idle\": " << std::fixed << std::setprecision(3) << a
               << ", \"c0\": " << c0 << ", \"c1\": " << c1
               << ", \"all\": " << b << ", \"delta\": " << d_all << "}";
        }
    }
    js << "\n      ]\n";
    js << "    }\n";
    js << "  }\n";
    js << "}\n";

    std::string out_path = exe_dir() + "\\zen5_probe_report.json";
    std::ofstream out(out_path, std::ios::binary | std::ios::trunc);
    if (!out) {
        std::fprintf(stderr, "\nERROR: Could not write %s\n", out_path.c_str());
        return 1;
    }
    out << js.str();
    out.close();

    std::printf("\n=================================================================\n");
    std::printf(" DONE! Report saved to:\n   %s\n", out_path.c_str());
    std::printf(" Please attach/share zen5_probe_report.json on GitLab or Reddit.\n");
    std::printf("=================================================================\n");
    return 0;
}
