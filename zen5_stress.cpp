// zen5_stress.cpp - Deterministic, error-preserving CPU torture engine for AMD Ryzen 9000 (Zen 5)
// SpawnItems (MIT License) - zero external dependencies, static C++17. Windows (MinGW-w64) production
// build; the same source also compiles on Linux for the offline kernel test-suite (tests/kernel_check).
//
// Engine v2.0 (2026-12-06) - what changed vs. v0.2 and WHY (see CHANGELOG.md):
//   * ERROR-PRESERVING kernels. v0.2 multiplied every FP accumulator by ~0.5 per step (a contraction), so a
//     silent calculation error disappeared again after ~50 steps: >95 % of the AVX/AVX-512 work was
//     effectively unchecked. v2.0 kernels are near-identity maps (+x then -x) and additionally fold every
//     step's accumulator bits into a 64-bit integer checksum. A single wrong result anywhere in a run
//     changes the final hash. Verified by fault injection (tests/kernel_check.cpp).
//   * FMA-SATURATING kernels. v0.2 had only 2 independent FMA dependency chains (latency-bound, ~25-50 %
//     FMA utilisation). Zen 5 needs >= 8 chains (2 FMA pipes x 4-cycle latency). v2.0 runs 12 chains
//     (AVX-512, AI-GEMM) / 10 chains (AVX2) -> throughput-bound = maximum current draw per core.
//   * CROSS-CORE REFERENCE. v0.2 computed the expected hash on the very core under test. v2.0 computes all
//     reference hashes 3x (TMR) on a DIFFERENT core ("reference core", default: the opposite CCD) before
//     the load starts; workers compare against those. A core that is consistently wrong can no longer
//     "agree with itself".
//
// Modes (all verify EVERY iteration against the cross-core reference):
//   boost_trap  light scalar int + FP chain -> highest single-core boost (Fmax) = classic CO failure point
//   sse_fft     variable 256..4096-pt complex FP64 FFT sweep (L1D 48 KB / L2 1 MB working sets)
//   avx2_fma    10-chain 256-bit FMA, error-preserving
//   avx512_fma  12-chain 512-bit FMA + 4 stream loads per step, error-preserving (max per-core current)
//   ai_gemm     6x16 FP64 register-blocked GEMM (12 ZMM accumulators) + AVX-512 VNNI INT8 dot products
//   transients  boost bursts + AVX-512 wake spikes separated by 1-165 ms sleeps (deep C-state exits)
//   core_hop    one thread hopping CCD0 <-> CCD1 with sleeps (cross-CCD wake + boost transients)
//   l3_cache    strided read-modify-write pass over up to 16 MB (per worker) with exact restore
//   bigmul_int  64x64->128-bit limb multiplication + carry chains at Fmax boost (BKT-inspired)
//   vt3_stream  16 MB L2/L3-thrashing AVX-512 (or AVX2) streaming FMA + cross-lane permute + writeback verify
//   sha3_keccak NIST Keccak-f[1600] (8-way AVX-512 vprolq/vpternlogq on Zen 5, 64-bit scalar fallback) - SOTA CO catcher
//   resonance   AVX-512 on/off bursts at 5..250 Hz (VRM load-step resonance)
//   bench       deterministic FFT + AI-GEMM throughput index ("gops") + effective clock under load
//   quick/full  rotating mixes of the above in 100 ms time slices (~92 % load; full = all patterns incl. L3)
//
// "gops" = relative throughput index (work units / s) for A-B comparisons on the SAME machine. It is NOT a
// FLOPS figure and must not be compared across CPUs.

#define NOMINMAX
#ifdef _WIN32
#include <windows.h>
#else
#include <pthread.h>
#include <sched.h>
#include <unistd.h>
#endif
#ifdef _MSC_VER
#include <intrin.h>
#define ZEN5_TARGET(x)
#define ZEN5_TARGET_INLINE(x)
#else
#include <cpuid.h>
#define ZEN5_TARGET(x) __attribute__((target(x)))
#define ZEN5_TARGET_INLINE(x) __attribute__((target(x), always_inline))
#endif
#include <immintrin.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

#ifndef ZEN5_STRESS_NO_MAIN
#define ZEN5_STRESS_HAS_MAIN 1
#endif

namespace zen5 {

using Clock = std::chrono::steady_clock;
constexpr const char* ENGINE_VERSION = "2.3.0";
constexpr int NUM_VARIANTS = 4;  // data/seed variants per kernel (rotated through, all cross-core verified)

#ifdef ZEN5_FAULT_TEST
// Test-only fault injection: flips one bit of an accumulator at a given step of the next kernel call.
inline long long g_fault_step = -1;
inline int g_fault_bit = 0;
#define ZEN5_FAULT(step, var)                                                                  \
    do {                                                                                       \
        if ((long long)(step) == g_fault_step) {                                               \
            var = _mm512_castsi512_pd(_mm512_xor_si512(_mm512_castpd_si512(var),               \
                                                       _mm512_set1_epi64(1LL << g_fault_bit))); \
        }                                                                                      \
    } while (0)
#define ZEN5_FAULT256(step, var)                                                               \
    do {                                                                                       \
        if ((long long)(step) == g_fault_step) {                                               \
            var = _mm256_castsi256_pd(_mm256_xor_si256(_mm256_castpd_si256(var),               \
                                                       _mm256_set1_epi64x(1LL << g_fault_bit))); \
        }                                                                                      \
    } while (0)
#define ZEN5_FAULT_U64(step, var) \
    do { if ((long long)(step) == g_fault_step) var ^= (1ULL << g_fault_bit); } while (0)
#define ZEN5_FAULT_DBL(step, var)                                              \
    do {                                                                       \
        if ((long long)(step) == g_fault_step) {                               \
            uint64_t _u; std::memcpy(&_u, &var, 8); _u ^= (1ULL << g_fault_bit); \
            std::memcpy(&var, &_u, 8);                                         \
        }                                                                      \
    } while (0)
#define ZEN5_FAULT_I512(step, var)                                                             \
    do {                                                                                       \
        if ((long long)(step) == g_fault_step) {                                               \
            var = _mm512_xor_si512(var, _mm512_set1_epi64(1LL << g_fault_bit));                \
        }                                                                                      \
    } while (0)
#else
#define ZEN5_FAULT(step, var) ((void)(step))
#define ZEN5_FAULT256(step, var) ((void)(step))
#define ZEN5_FAULT_U64(step, var) ((void)(step))
#define ZEN5_FAULT_DBL(step, var) ((void)(step))
#define ZEN5_FAULT_I512(step, var) ((void)(step))
#endif

// ----------------------------------------------------------------------------------------------------
// Platform helpers
// ----------------------------------------------------------------------------------------------------
inline void sleep_ms(unsigned ms) {
#ifdef _WIN32
    Sleep(static_cast<DWORD>(ms));
#else
    usleep(static_cast<useconds_t>(ms) * 1000u);
#endif
}

inline bool pin_thread(int logical_idx) {
    if (logical_idx < 0 || logical_idx >= 64) return false;
#ifdef _WIN32
    return SetThreadAffinityMask(GetCurrentThread(), static_cast<DWORD_PTR>(1ULL << logical_idx)) != 0;
#else
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(logical_idx, &set);
    return pthread_setaffinity_np(pthread_self(), sizeof(set), &set) == 0;
#endif
}

struct CpuFeatures {
    bool avx2 = false, fma3 = false;
    bool avx512f = false, avx512dq = false, avx512bw = false, avx512vl = false, avx512vnni = false;
    int physical_cores = 1;
    int logical_cpus = 1;
    uint64_t max_l3_bytes = 32ULL * 1024ULL * 1024ULL;
    std::vector<std::vector<int>> core_logicals;  // physical core -> logical CPU ids (SMT siblings)
    bool has_avx512() const { return avx512f && avx512dq && avx512vl && fma3; }
    bool has_vnni() const { return has_avx512() && avx512bw && avx512vnni; }
    bool has_avx2() const { return avx2 && fma3; }
};

inline uint64_t read_xcr0() {
#ifdef _MSC_VER
    return _xgetbv(0);
#else
    uint32_t eax = 0, edx = 0;
    __asm__ volatile("xgetbv" : "=a"(eax), "=d"(edx) : "c"(0));
    return (static_cast<uint64_t>(edx) << 32) | eax;
#endif
}

inline CpuFeatures detect_features() {
    CpuFeatures f;
    unsigned a = 0, b = 0, c = 0, d = 0;
#ifdef _MSC_VER
    int r[4] = {0};
    __cpuid(r, 0);
    unsigned max_leaf = static_cast<unsigned>(r[0]);
#else
    unsigned max_leaf = __get_cpuid_max(0, nullptr);
#endif
    bool osxsave = false;
    if (max_leaf >= 1) {
#ifdef _MSC_VER
        __cpuidex(r, 1, 0);
        a = static_cast<unsigned>(r[0]); b = static_cast<unsigned>(r[1]);
        c = static_cast<unsigned>(r[2]); d = static_cast<unsigned>(r[3]);
#else
        __cpuid_count(1, 0, a, b, c, d);
#endif
        f.fma3 = (c & (1u << 12)) != 0;
        osxsave = (c & (1u << 27)) != 0;
    }
    uint64_t xcr0 = osxsave ? read_xcr0() : 0;
    bool os_avx = ((xcr0 & 0x06ULL) == 0x06ULL);
    bool os_avx512 = ((xcr0 & 0xE6ULL) == 0xE6ULL);
    if (max_leaf >= 7) {
#ifdef _MSC_VER
        __cpuidex(r, 7, 0);
        a = static_cast<unsigned>(r[0]); b = static_cast<unsigned>(r[1]);
        c = static_cast<unsigned>(r[2]); d = static_cast<unsigned>(r[3]);
#else
        __cpuid_count(7, 0, a, b, c, d);
#endif
        f.avx2 = os_avx && (b & (1u << 5));
        f.avx512f = os_avx512 && (b & (1u << 16));
        f.avx512dq = os_avx512 && (b & (1u << 17));
        f.avx512bw = os_avx512 && (b & (1u << 30));
        f.avx512vl = os_avx512 && (b & (1u << 31));
        f.avx512vnni = os_avx512 && (c & (1u << 11));
    }
    f.fma3 = f.fma3 && os_avx;

#ifdef _WIN32
    SYSTEM_INFO si{};
    GetSystemInfo(&si);
    f.logical_cpus = static_cast<int>(si.dwNumberOfProcessors);
    DWORD len = 0;
    GetLogicalProcessorInformationEx(RelationProcessorCore, nullptr, &len);
    if (len > 0) {
        std::vector<uint8_t> buf(len);
        if (GetLogicalProcessorInformationEx(RelationProcessorCore,
                                             reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data()), &len)) {
            size_t off = 0;
            while (off < len) {
                auto* rec = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data() + off);
                if (rec->Relationship == RelationProcessorCore && rec->Processor.GroupCount > 0) {
                    std::vector<int> ls;
                    KAFFINITY m = rec->Processor.GroupMask[0].Mask;
                    for (int bit = 0; bit < 64 && bit < f.logical_cpus; ++bit)
                        if (m & (static_cast<KAFFINITY>(1) << bit)) ls.push_back(bit);
                    if (!ls.empty()) f.core_logicals.push_back(ls);
                }
                off += rec->Size;
            }
        }
    }
    len = 0;
    GetLogicalProcessorInformationEx(RelationCache, nullptr, &len);
    if (len > 0) {
        std::vector<uint8_t> buf(len);
        if (GetLogicalProcessorInformationEx(RelationCache,
                                             reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data()), &len)) {
            size_t off = 0;
            while (off < len) {
                auto* rec = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buf.data() + off);
                if (rec->Relationship == RelationCache && rec->Cache.Level == 3 && rec->Cache.CacheSize > 0)
                    f.max_l3_bytes = rec->Cache.CacheSize;  // per-CCD L3 (32 MB on 9950X)
                off += rec->Size;
            }
        }
    }
#else
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    f.logical_cpus = n > 0 ? static_cast<int>(n) : 1;
    long l3 = sysconf(_SC_LEVEL3_CACHE_SIZE);
    if (l3 > 0) f.max_l3_bytes = static_cast<uint64_t>(l3);
#endif
    if (f.core_logicals.empty())
        for (int i = 0; i < f.logical_cpus; ++i) f.core_logicals.push_back({i});
    f.physical_cores = static_cast<int>(f.core_logicals.size());
    return f;
}

inline uint64_t mix64(uint64_t x) {
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebULL;
    x ^= x >> 31;
    return x;
}

inline uint64_t double_bits(double v) {
    uint64_t u = 0;
    std::memcpy(&u, &v, sizeof(u));
    return u;
}

// Effective clock of the CURRENT (already pinned) core.
// Dependent 64-bit IMUL chain: 3-cycle latency on Zen 3/4/5 and on Intel Core; unlike "add $1" chains it
// cannot be folded/eliminated at rename (Intel Golden Cove folds immediate adds, which inflated the old
// measurement). 32 dependent IMULs per inner iteration = 96 core cycles.
inline double measure_pinned_eff_mhz(int rounds = 3) {
    uint64_t x = 0x9E3779B97F4A7C15ULL;
    volatile uint64_t vm = 0xD1B54A32D192ED03ULL;  // odd -> x never collapses to 0; volatile prevents constant folding
    const uint64_t m = vm;
    double best = 0.0;
    const int iters = 45000;  // 4.32 M cycles (~0.75 ms @ 5.8 GHz)
    for (int k = 0; k < rounds; ++k) {
        auto t0 = Clock::now();
        for (int i = 0; i < iters; ++i) {
#ifdef _MSC_VER
            x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m;
            x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m;
            x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m;
            x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m; x *= m;
#else
            __asm__ volatile(
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                "imulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\timulq %1, %0\n\t"
                : "+r"(x) : "r"(m));
#endif
        }
        double dt = std::chrono::duration<double>(Clock::now() - t0).count();
        if (dt > 0.0) {
            double mhz = (static_cast<double>(iters) * 96.0) / dt / 1e6;
            if (mhz > best && mhz <= 7500.0) best = mhz;
        }
    }
    volatile uint64_t sink = x; (void)sink;
    return best;
}

// ----------------------------------------------------------------------------------------------------
// Kernels. Every kernel is a pure function of (inputs, seed) -> 64-bit hash and is ERROR-PRESERVING:
// a wrong intermediate result at ANY step changes the returned hash (no contraction / damping).
// ----------------------------------------------------------------------------------------------------

// 1. Boost trap: integer xorshift/LCG + FP sqrt chain; the FP state is folded into the integer state
//    every iteration, so FP errors are preserved even though the FP map itself is contractive.
inline uint64_t kernel_boost_trap(uint64_t seed, int iters) {
    uint64_t a = seed ^ 0x9E3779B97F4A7C15ULL;
    uint64_t b = mix64(seed + 0xA0761D6478BD642FULL);
    double x = 1.0000001192092896 + static_cast<double>(seed & 0xFF) * 1e-6;
    double y = 0.7071067811865476;
    double z = 1.4142135623730951;
    for (int i = 0; i < iters; ++i) {
        a ^= a << 13; a ^= a >> 7; a ^= a << 17;
        b = (b * 6364136223846793005ULL + 1442695040888963407ULL) ^ (a >> 3);
        double t = x * 0.9999993 + y * 0.0000007 + 1e-9;
        y = std::sqrt(t * t + 0.5) - 0.25;
        z = (z + y * 0.125) * 0.875 + 0.125;
        x = 1.0 + (z - std::floor(z));
        ZEN5_FAULT_DBL(i, y);
        b += double_bits(y) ^ (double_bits(z) >> 1);  // fold FP state -> integer (error-preserving)
    }
    return mix64(a ^ b ^ double_bits(x) ^ mix64(double_bits(y)) ^ double_bits(z));
}

// 2. Complex FP64 radix-2 FFT (no damping; any butterfly error propagates into the output hash).
inline uint64_t kernel_sse_fft(double* re, double* im, size_t n, uint64_t seed) {
    uint64_t s = seed ^ 0xD1B54A32D192ED03ULL;
    for (size_t i = 0; i < n; ++i) {
        s = mix64(s + i);
        re[i] = static_cast<double>(static_cast<int64_t>(s & 0xFFFF) - 32768) / 32768.0;
        im[i] = static_cast<double>(static_cast<int64_t>((s >> 16) & 0xFFFF) - 32768) / 32768.0;
    }
    for (size_t i = 1, j = 0; i < n; ++i) {
        size_t bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) { std::swap(re[i], re[j]); std::swap(im[i], im[j]); }
    }
    constexpr double TWO_PI = 6.28318530717958647692;
    long long step = 0;
    uint64_t chk = seed;
    for (size_t len = 2; len <= n; len <<= 1) {
        double ang = -TWO_PI / static_cast<double>(len);
        double wlen_re = std::cos(ang), wlen_im = std::sin(ang);
        size_t half = len >> 1;
        for (size_t i = 0; i < n; i += len) {
            double w_re = 1.0, w_im = 0.0;
            for (size_t j = 0; j < half; ++j) {
                double u_re = re[i + j], u_im = im[i + j];
                double v_re = re[i + j + half] * w_re - im[i + j + half] * w_im;
                double v_im = re[i + j + half] * w_im + im[i + j + half] * w_re;
                ZEN5_FAULT_DBL(step, v_re);
                ++step;
                chk += double_bits(v_re) ^ (double_bits(v_im) << 1);  // fold: no rounding absorption
                re[i + j] = u_re + v_re;
                im[i + j] = u_im + v_im;
                re[i + j + half] = u_re - v_re;
                im[i + j + half] = u_im - v_im;
                double nw_re = w_re * wlen_re - w_im * wlen_im;
                double nw_im = w_re * wlen_im + w_im * wlen_re;
                w_re = nw_re; w_im = nw_im;
            }
        }
    }
    uint64_t h = 0x517CC1B727220A95ULL ^ mix64(chk);
    for (size_t i = 0; i < n; ++i) {
        h = mix64(h ^ double_bits(re[i]));
        h = mix64(h ^ double_bits(im[i]));
    }
    return h;
}

// 3. L3 thrasher: strided (odd stride -> every line exactly once) read-modify-write pass, then an exact
//    restore pass. A corrupted line either breaks the hash now or persists into the next call.
inline uint64_t kernel_l3_cache(uint64_t* buf, size_t n, uint64_t seed) {
    const size_t mask = n - 1;
    const size_t stride = 1031;
    uint64_t acc = seed ^ 0x243F6A8885A308D3ULL;
    const uint64_t key = mix64(seed) | 1ULL;
    size_t idx = static_cast<size_t>(seed) & mask;
    const size_t steps = std::min<size_t>(n, 1u << 20);
    for (size_t i = 0; i < steps; ++i) {
        uint64_t v = buf[idx];
        ZEN5_FAULT_U64(i, v);
        acc = mix64(acc ^ v ^ static_cast<uint64_t>(idx));
        buf[idx] = v ^ key;
        idx = (idx + stride) & mask;
    }
    idx = static_cast<size_t>(seed) & mask;
    for (size_t i = 0; i < steps; ++i) {
        uint64_t v = buf[idx] ^ key;
        acc += mix64(v + i);
        buf[idx] = v;
        idx = (idx + stride) & mask;
    }
    return acc;
}

// 4. AVX2 + FMA3: 10 independent ymm chains, forward (+a*b) then backward (-a*b) per step = near-identity,
//    plus per-step integer fold of the accumulator bits.
ZEN5_TARGET("avx2,fma")
inline uint64_t kernel_avx2_fma(const double* A, const double* B, size_t n, int repeats, uint64_t seed) {
    const double s0 = 1.0 + static_cast<double>(seed & 0xFF) * (1.0 / 1024.0);
    __m256d c0 = _mm256_set1_pd(s0 + 0.00), c1 = _mm256_set1_pd(s0 + 0.05), c2 = _mm256_set1_pd(s0 + 0.10);
    __m256d c3 = _mm256_set1_pd(s0 + 0.15), c4 = _mm256_set1_pd(s0 + 0.20), c5 = _mm256_set1_pd(s0 + 0.25);
    __m256d c6 = _mm256_set1_pd(s0 + 0.30), c7 = _mm256_set1_pd(s0 + 0.35), c8 = _mm256_set1_pd(s0 + 0.40);
    __m256d c9 = _mm256_set1_pd(s0 + 0.45);
    __m256i chk = _mm256_set1_epi64x(static_cast<long long>(seed));
    long long step = 0;
    for (int r = 0; r < repeats; ++r) {
        for (size_t i = 0; i + 8 <= n; i += 8) {
            const __m256d a0 = _mm256_loadu_pd(A + i), a1 = _mm256_loadu_pd(A + i + 4);
            const __m256d b0 = _mm256_loadu_pd(B + i), b1 = _mm256_loadu_pd(B + i + 4);
            c0 = _mm256_fmadd_pd(a0, b0, c0); c1 = _mm256_fmadd_pd(a0, b1, c1);
            c2 = _mm256_fmadd_pd(a1, b0, c2); c3 = _mm256_fmadd_pd(a1, b1, c3);
            c4 = _mm256_fmadd_pd(a0, a1, c4); c5 = _mm256_fmadd_pd(b0, b1, c5);
            c6 = _mm256_fmadd_pd(a0, a0, c6); c7 = _mm256_fmadd_pd(b1, b1, c7);
            c8 = _mm256_fmadd_pd(a1, a1, c8); c9 = _mm256_fmadd_pd(b0, b0, c9);
            ZEN5_FAULT256(step, c3);
            chk = _mm256_add_epi64(chk, _mm256_xor_si256(_mm256_castpd_si256(c0), _mm256_castpd_si256(c5)));
            c0 = _mm256_fnmadd_pd(a0, b0, c0); c1 = _mm256_fnmadd_pd(a0, b1, c1);
            c2 = _mm256_fnmadd_pd(a1, b0, c2); c3 = _mm256_fnmadd_pd(a1, b1, c3);
            c4 = _mm256_fnmadd_pd(a0, a1, c4); c5 = _mm256_fnmadd_pd(b0, b1, c5);
            c6 = _mm256_fnmadd_pd(a0, a0, c6); c7 = _mm256_fnmadd_pd(b1, b1, c7);
            c8 = _mm256_fnmadd_pd(a1, a1, c8); c9 = _mm256_fnmadd_pd(b0, b0, c9);
            chk = _mm256_xor_si256(chk, _mm256_castpd_si256(c9));
            ++step;
        }
    }
    alignas(32) uint64_t o[44];
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 0), _mm256_castpd_si256(c0));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 4), _mm256_castpd_si256(c1));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 8), _mm256_castpd_si256(c2));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 12), _mm256_castpd_si256(c3));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 16), _mm256_castpd_si256(c4));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 20), _mm256_castpd_si256(c5));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 24), _mm256_castpd_si256(c6));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 28), _mm256_castpd_si256(c7));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 32), _mm256_castpd_si256(c8));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 36), _mm256_castpd_si256(c9));
    _mm256_store_si256(reinterpret_cast<__m256i*>(o + 40), chk);
    uint64_t h = seed ^ 0xF1357AEA2E62A9C5ULL;
    for (int i = 0; i < 44; ++i) h = mix64(h ^ o[i]);
    return h;
}

// XOR-fold of 12 ZMM accumulators with 5 three-input vpternlogq (0x96 = a^b^c) + 1 xor.
ZEN5_TARGET_INLINE("avx512f")
inline __m512i fold12(__m512d a, __m512d b, __m512d c, __m512d d, __m512d e, __m512d f,
                      __m512d g, __m512d h, __m512d i, __m512d j, __m512d k, __m512d l) {
    const __m512i t1 = _mm512_ternarylogic_epi64(_mm512_castpd_si512(a), _mm512_castpd_si512(b), _mm512_castpd_si512(c), 0x96);
    const __m512i t2 = _mm512_ternarylogic_epi64(_mm512_castpd_si512(d), _mm512_castpd_si512(e), _mm512_castpd_si512(f), 0x96);
    const __m512i t3 = _mm512_ternarylogic_epi64(_mm512_castpd_si512(g), _mm512_castpd_si512(h), _mm512_castpd_si512(i), 0x96);
    const __m512i t4 = _mm512_ternarylogic_epi64(_mm512_castpd_si512(j), _mm512_castpd_si512(k), _mm512_castpd_si512(l), 0x96);
    return _mm512_xor_si512(_mm512_ternarylogic_epi64(t1, t2, t3, 0x96), t4);
}

// 5. AVX-512F: 12 independent zmm chains (24 FMAs per step, throughput-bound on both Zen 5 FMA pipes),
//    4 stream loads per step from an L2-resident working set, per-step integer fold.
ZEN5_TARGET("avx512f,avx512dq,avx512vl,fma")
inline uint64_t kernel_avx512_fma(const double* A, const double* B, size_t n, int repeats, uint64_t seed) {
    const double s0 = 1.0 + static_cast<double>(seed & 0xFF) * (1.0 / 1024.0);
    __m512d c0 = _mm512_set1_pd(s0 + 0.00), c1 = _mm512_set1_pd(s0 + 0.05), c2 = _mm512_set1_pd(s0 + 0.10);
    __m512d c3 = _mm512_set1_pd(s0 + 0.15), c4 = _mm512_set1_pd(s0 + 0.20), c5 = _mm512_set1_pd(s0 + 0.25);
    __m512d c6 = _mm512_set1_pd(s0 + 0.30), c7 = _mm512_set1_pd(s0 + 0.35), c8 = _mm512_set1_pd(s0 + 0.40);
    __m512d c9 = _mm512_set1_pd(s0 + 0.45), c10 = _mm512_set1_pd(s0 + 0.50), c11 = _mm512_set1_pd(s0 + 0.55);
    __m512i chk = _mm512_set1_epi64(static_cast<long long>(seed));
    long long step = 0;
    for (int r = 0; r < repeats; ++r) {
        for (size_t i = 0; i + 16 <= n; i += 16) {
            const __m512d a0 = _mm512_loadu_pd(A + i), a1 = _mm512_loadu_pd(A + i + 8);
            const __m512d b0 = _mm512_loadu_pd(B + i), b1 = _mm512_loadu_pd(B + i + 8);
            c0 = _mm512_fmadd_pd(a0, b0, c0);   c1 = _mm512_fmadd_pd(a0, b1, c1);
            c2 = _mm512_fmadd_pd(a1, b0, c2);   c3 = _mm512_fmadd_pd(a1, b1, c3);
            c4 = _mm512_fmadd_pd(a0, a1, c4);   c5 = _mm512_fmadd_pd(b0, b1, c5);
            c6 = _mm512_fmadd_pd(a0, a0, c6);   c7 = _mm512_fmadd_pd(b1, b1, c7);
            c8 = _mm512_fmadd_pd(a1, a1, c8);   c9 = _mm512_fmadd_pd(b0, b0, c9);
            c10 = _mm512_fmadd_pd(a1, b1, c10); c11 = _mm512_fmadd_pd(a0, b0, c11);
            ZEN5_FAULT(step, c7);
            chk = _mm512_add_epi64(chk, fold12(c0, c1, c2, c3, c4, c5, c6, c7, c8, c9, c10, c11));
            c0 = _mm512_fnmadd_pd(a0, b0, c0);   c1 = _mm512_fnmadd_pd(a0, b1, c1);
            c2 = _mm512_fnmadd_pd(a1, b0, c2);   c3 = _mm512_fnmadd_pd(a1, b1, c3);
            c4 = _mm512_fnmadd_pd(a0, a1, c4);   c5 = _mm512_fnmadd_pd(b0, b1, c5);
            c6 = _mm512_fnmadd_pd(a0, a0, c6);   c7 = _mm512_fnmadd_pd(b1, b1, c7);
            c8 = _mm512_fnmadd_pd(a1, a1, c8);   c9 = _mm512_fnmadd_pd(b0, b0, c9);
            c10 = _mm512_fnmadd_pd(a1, b1, c10); c11 = _mm512_fnmadd_pd(a0, b0, c11);
            chk = _mm512_xor_si512(chk, _mm512_castpd_si512(c11));
            ++step;
        }
    }
    alignas(64) uint64_t o[13 * 8];
    _mm512_store_si512(o + 0, _mm512_castpd_si512(c0));
    _mm512_store_si512(o + 8, _mm512_castpd_si512(c1));
    _mm512_store_si512(o + 16, _mm512_castpd_si512(c2));
    _mm512_store_si512(o + 24, _mm512_castpd_si512(c3));
    _mm512_store_si512(o + 32, _mm512_castpd_si512(c4));
    _mm512_store_si512(o + 40, _mm512_castpd_si512(c5));
    _mm512_store_si512(o + 48, _mm512_castpd_si512(c6));
    _mm512_store_si512(o + 56, _mm512_castpd_si512(c7));
    _mm512_store_si512(o + 64, _mm512_castpd_si512(c8));
    _mm512_store_si512(o + 72, _mm512_castpd_si512(c9));
    _mm512_store_si512(o + 80, _mm512_castpd_si512(c10));
    _mm512_store_si512(o + 88, _mm512_castpd_si512(c11));
    _mm512_store_si512(o + 96, chk);
    uint64_t h = seed ^ 0x9E3779B97F4A7C15ULL;
    for (int i = 0; i < 13 * 8; ++i) h = mix64(h ^ o[i]);
    return h;
}

// 6. "AI" kernel: 6x16 register-blocked FP64 GEMM micro-kernel (12 ZMM accumulators, 2 B loads +
//    6 broadcasts per 12 FMAs) interleaved with 4 AVX-512 VNNI INT8 dot products (vpdpbusd) per k-step.
//    Even rounds add A*B, odd rounds subtract it -> bounded and error-preserving; INT32 VNNI sums wrap
//    (exact modular arithmetic) and never lose an error.
constexpr int GEMM_K = 64, GEMM_M = 6, GEMM_N = 16;
ZEN5_TARGET("avx512f,avx512dq,avx512bw,avx512vl,avx512vnni,fma")
inline uint64_t kernel_ai_gemm(const double* mat_a, const double* mat_b, const uint8_t* q_a, const int8_t* q_b,
                               int rounds, uint64_t seed) {
    const double s0 = 16.0 + static_cast<double>(seed & 0x3F) * (1.0 / 64.0);
    __m512d c00 = _mm512_set1_pd(s0 + 0), c01 = _mm512_set1_pd(s0 + 1), c10 = _mm512_set1_pd(s0 + 2);
    __m512d c11 = _mm512_set1_pd(s0 + 3), c20 = _mm512_set1_pd(s0 + 4), c21 = _mm512_set1_pd(s0 + 5);
    __m512d c30 = _mm512_set1_pd(s0 + 6), c31 = _mm512_set1_pd(s0 + 7), c40 = _mm512_set1_pd(s0 + 8);
    __m512d c41 = _mm512_set1_pd(s0 + 9), c50 = _mm512_set1_pd(s0 + 10), c51 = _mm512_set1_pd(s0 + 11);
    __m512i vi0 = _mm512_set1_epi32(static_cast<int>(seed & 0x7FFFFFFF));
    __m512i vi1 = _mm512_set1_epi32(0x13572468), vi2 = _mm512_set1_epi32(0x24681357), vi3 = _mm512_set1_epi32(0x5A5A3C3C);
    __m512i chk = _mm512_set1_epi64(static_cast<long long>(seed ^ 0xA5A5F0F012345678ULL));
    long long step = 0;
    for (int r = 0; r < rounds; ++r) {
        const bool add = (r & 1) == 0;
        for (int k = 0; k < GEMM_K; ++k) {
            const __m512d b0 = _mm512_loadu_pd(mat_b + k * GEMM_N);
            const __m512d b1 = _mm512_loadu_pd(mat_b + k * GEMM_N + 8);
            const double* a = mat_a + k * GEMM_M;
            const __m512d a0 = _mm512_set1_pd(a[0]), a1 = _mm512_set1_pd(a[1]), a2 = _mm512_set1_pd(a[2]);
            const __m512d a3 = _mm512_set1_pd(a[3]), a4 = _mm512_set1_pd(a[4]), a5 = _mm512_set1_pd(a[5]);
            if (add) {
                c00 = _mm512_fmadd_pd(a0, b0, c00); c01 = _mm512_fmadd_pd(a0, b1, c01);
                c10 = _mm512_fmadd_pd(a1, b0, c10); c11 = _mm512_fmadd_pd(a1, b1, c11);
                c20 = _mm512_fmadd_pd(a2, b0, c20); c21 = _mm512_fmadd_pd(a2, b1, c21);
                c30 = _mm512_fmadd_pd(a3, b0, c30); c31 = _mm512_fmadd_pd(a3, b1, c31);
                c40 = _mm512_fmadd_pd(a4, b0, c40); c41 = _mm512_fmadd_pd(a4, b1, c41);
                c50 = _mm512_fmadd_pd(a5, b0, c50); c51 = _mm512_fmadd_pd(a5, b1, c51);
            } else {
                c00 = _mm512_fnmadd_pd(a0, b0, c00); c01 = _mm512_fnmadd_pd(a0, b1, c01);
                c10 = _mm512_fnmadd_pd(a1, b0, c10); c11 = _mm512_fnmadd_pd(a1, b1, c11);
                c20 = _mm512_fnmadd_pd(a2, b0, c20); c21 = _mm512_fnmadd_pd(a2, b1, c21);
                c30 = _mm512_fnmadd_pd(a3, b0, c30); c31 = _mm512_fnmadd_pd(a3, b1, c31);
                c40 = _mm512_fnmadd_pd(a4, b0, c40); c41 = _mm512_fnmadd_pd(a4, b1, c41);
                c50 = _mm512_fnmadd_pd(a5, b0, c50); c51 = _mm512_fnmadd_pd(a5, b1, c51);
            }
            ZEN5_FAULT(step, c31);
            const int qoff = (k & 31) * 64;
            const __m512i qa0 = _mm512_loadu_si512(q_a + qoff), qb0 = _mm512_loadu_si512(q_b + qoff);
            const __m512i qa1 = _mm512_loadu_si512(q_a + qoff + 64), qb1 = _mm512_loadu_si512(q_b + qoff + 64);
            vi0 = _mm512_dpbusd_epi32(vi0, qa0, qb0);
            vi1 = _mm512_dpbusd_epi32(vi1, qa1, qb1);
            vi2 = _mm512_dpbusd_epi32(vi2, qa0, qb1);
            vi3 = _mm512_dpbusd_epi32(vi3, qa1, qb0);
            chk = _mm512_add_epi64(chk, fold12(c00, c01, c10, c11, c20, c21, c30, c31, c40, c41, c50, c51));
            ++step;
        }
    }
    const __m512i fsum = _mm512_xor_si512(
        _mm512_xor_si512(_mm512_xor_si512(_mm512_castpd_si512(c00), _mm512_castpd_si512(c01)),
                         _mm512_xor_si512(_mm512_castpd_si512(c10), _mm512_castpd_si512(c11))),
        _mm512_xor_si512(_mm512_xor_si512(_mm512_castpd_si512(c20), _mm512_castpd_si512(c21)),
                         _mm512_xor_si512(_mm512_castpd_si512(c30), _mm512_castpd_si512(c31))));
    const __m512i fsum2 = _mm512_add_epi64(
        _mm512_add_epi64(_mm512_castpd_si512(c40), _mm512_castpd_si512(c41)),
        _mm512_add_epi64(_mm512_castpd_si512(c50), _mm512_castpd_si512(c51)));
    alignas(64) uint64_t o[5 * 8];
    _mm512_store_si512(o + 0, fsum);
    _mm512_store_si512(o + 8, fsum2);
    _mm512_store_si512(o + 16, _mm512_add_epi32(vi0, vi1));
    _mm512_store_si512(o + 24, _mm512_xor_si512(vi2, vi3));
    _mm512_store_si512(o + 32, chk);
    uint64_t h = seed ^ 0xC2B2AE3D27D4EB4FULL;
    for (int i = 0; i < 40; ++i) h = mix64(h ^ o[i]);
    // fsum is a xor of 8 accumulators; fold the rest individually too (no two-error cancellation)
    alignas(64) uint64_t e[8];
    _mm512_store_si512(e, _mm512_add_epi64(_mm512_castpd_si512(c10), _mm512_castpd_si512(c21)));
    for (int i = 0; i < 8; ++i) h = mix64(h + e[i]);
    return h;
}

// 7. Big-integer 64x64->128-bit limb multiplication + carry chains (BKT-inspired, runs at peak single-core
//    boost clock to hit Zen 5's ALU/AGU/carry-chain critical path). Error-preserving via full carry propagation
//    plus per-step fold into chk.
constexpr size_t BIG_LIMBS = 64;
constexpr int BIG_ROUNDS = 4;
inline uint64_t kernel_bigmul_int(const uint64_t* a_in, const uint64_t* b_in, uint64_t* a_work,
                                  uint64_t* prod, int rounds, uint64_t seed) {
    uint64_t chk = seed ^ 0x6A09E667F3BCC908ULL;
    for (size_t i = 0; i < BIG_LIMBS; ++i) a_work[i] = a_in[i] ^ mix64(seed + i);
    long long step = 0;
    for (int r = 0; r < rounds; ++r) {
        std::memset(prod, 0, sizeof(uint64_t) * (BIG_LIMBS * 2));
        for (size_t i = 0; i < BIG_LIMBS; ++i) {
            const uint64_t ai = a_work[i];
            uint64_t carry = 0;
            for (size_t j = 0; j < BIG_LIMBS; ++j) {
#ifdef _MSC_VER
                uint64_t hi = 0;
                uint64_t lo = _umul128(ai, b_in[j], &hi);
                hi += _addcarry_u64(0, lo, prod[i + j], &lo);
                hi += _addcarry_u64(0, lo, carry, &lo);
                ZEN5_FAULT_U64(step, lo);
                ++step;
                prod[i + j] = lo;
                carry = hi;
#else
                const unsigned __int128 p = static_cast<unsigned __int128>(ai) * b_in[j]
                                          + prod[i + j] + carry;
                uint64_t lo = static_cast<uint64_t>(p);
                ZEN5_FAULT_U64(step, lo);
                ++step;
                prod[i + j] = lo;
                carry = static_cast<uint64_t>(p >> 64);
#endif
            }
            prod[i + BIG_LIMBS] += carry;
        }
        // Fold upper half back into a_work (guaranteed odd/non-zero so state never collapses)
        for (size_t i = 0; i < BIG_LIMBS; ++i) {
            const uint64_t v = prod[i] ^ prod[i + BIG_LIMBS] ^ mix64(chk + i);
            chk = mix64(chk + v);
            a_work[i] = v | 1ULL;
        }
    }
    uint64_t h = chk ^ 0xBB67AE8584CAA73BULL;
    for (size_t i = 0; i < BIG_LIMBS * 2; ++i) h = mix64(h ^ prod[i]);
    return h;
}

// 8. VT3-inspired L2/L3/DRAM streaming vector butterfly + FMA + cross-lane permute + writeback verify.
//    Pass 1 streams across the full multi-MB buffer (exceeding Zen 5's 1 MB L2) with 512-bit (or 256-bit)
//    loads, cross-lane permutes, FMAs and stores; Pass 2 reads written lines back from L3/DRAM to verify.
ZEN5_TARGET("avx512f,avx512dq,avx512vl,fma")
inline uint64_t kernel_vt3_stream_avx512(const double* src, double* dst, size_t n, uint64_t seed) {
    const size_t nblocks = n / 8;  // 8 doubles = 64 B = 1 cache line = 1 ZMM
    const size_t mask = nblocks - 1;
    const size_t half = nblocks >> 1;
    const size_t stride = 1031;  // odd -> visits every cache line in the half-space exactly once
    const size_t steps = std::min<size_t>(half, 32768u);
    const double s0 = 0.5 + static_cast<double>(seed & 0xFF) / 1024.0;
    const __m512d w0 = _mm512_set_pd(s0 + 0.07, s0 + 0.06, s0 + 0.05, s0 + 0.04,
                                     s0 + 0.03, s0 + 0.02, s0 + 0.01, s0);
    const __m512d w1 = _mm512_set_pd(0.87, 0.79, 0.71, 0.63, 0.55, 0.47, 0.39, 0.31);
    const __m512i perm = _mm512_set_epi64(1, 4, 7, 2, 5, 0, 3, 6);
    __m512i chk = _mm512_set1_epi64(static_cast<long long>(seed ^ 0x3C6EF372FE94F82BULL));
    size_t blk = static_cast<size_t>(seed) & (half - 1);
    for (size_t i = 0; i < steps; ++i) {
        const size_t idx0 = blk * 8;
        const size_t idx1 = (blk + half) * 8;
        const __m512d a0 = _mm512_loadu_pd(src + idx0);
        const __m512d b0 = _mm512_loadu_pd(src + idx1);
        const __m512d bp = _mm512_permutexvar_pd(perm, b0);
        __m512d y0 = _mm512_fmadd_pd(a0, w0, bp);
        __m512d y1 = _mm512_fnmadd_pd(a0, w1, bp);
        ZEN5_FAULT(i, y0);
        _mm512_storeu_pd(dst + idx0, y0);
        _mm512_storeu_pd(dst + idx1, y1);
        chk = _mm512_add_epi64(chk, _mm512_xor_si512(_mm512_castpd_si512(y0), _mm512_castpd_si512(y1)));
        blk = (blk + stride) & (half - 1);
    }
    // Pass 2: read back written lines from L3/DRAM in strided order and fold with permute + FMA
    blk = static_cast<size_t>(seed) & (half - 1);
    for (size_t i = 0; i < steps; ++i) {
        const size_t idx0 = blk * 8;
        const size_t idx1 = (blk + half) * 8;
        const __m512d r0 = _mm512_loadu_pd(dst + idx0);
        const __m512d r1 = _mm512_loadu_pd(dst + idx1);
        const __m512d rp = _mm512_permutexvar_pd(perm, r1);
        const __m512d v = _mm512_fmadd_pd(r0, w1, rp);
        chk = _mm512_xor_si512(chk, _mm512_add_epi64(_mm512_castpd_si512(v), _mm512_castpd_si512(r0)));
        blk = (blk + stride) & (half - 1);
    }
    (void)mask;
    alignas(64) uint64_t o[8];
    _mm512_store_si512(o, chk);
    uint64_t h = seed ^ 0xA54FF53A5F1D36F1ULL;
    for (int i = 0; i < 8; ++i) h = mix64(h ^ o[i]);
    return h;
}

ZEN5_TARGET("avx2,fma")
inline uint64_t kernel_vt3_stream_avx2(const double* src, double* dst, size_t n, uint64_t seed) {
    const size_t nblocks = n / 8;  // 8 doubles = 64 B = 1 cache line = 2 YMMs
    const size_t half = nblocks >> 1;
    const size_t stride = 1031;
    const size_t steps = std::min<size_t>(half, 32768u);
    const double s0 = 0.5 + static_cast<double>(seed & 0xFF) / 1024.0;
    const __m256d w0 = _mm256_set_pd(s0 + 0.03, s0 + 0.02, s0 + 0.01, s0);
    const __m256d w1 = _mm256_set_pd(0.79, 0.63, 0.47, 0.31);
    __m256i chk = _mm256_set1_epi64x(static_cast<long long>(seed ^ 0x3C6EF372FE94F82BULL));
    size_t blk = static_cast<size_t>(seed) & (half - 1);
    for (size_t i = 0; i < steps; ++i) {
        const size_t idx0 = blk * 8;
        const size_t idx1 = (blk + half) * 8;
        const __m256d a0 = _mm256_loadu_pd(src + idx0), a1 = _mm256_loadu_pd(src + idx0 + 4);
        const __m256d b0 = _mm256_loadu_pd(src + idx1), b1 = _mm256_loadu_pd(src + idx1 + 4);
        const __m256d bp0 = _mm256_permute4x64_pd(b1, 0x4E);
        const __m256d bp1 = _mm256_permute4x64_pd(b0, 0xB1);
        __m256d y0 = _mm256_fmadd_pd(a0, w0, bp0);
        __m256d y1 = _mm256_fnmadd_pd(a1, w1, bp1);
        ZEN5_FAULT256(i, y0);
        _mm256_storeu_pd(dst + idx0, y0);
        _mm256_storeu_pd(dst + idx0 + 4, y1);
        _mm256_storeu_pd(dst + idx1, _mm256_fnmadd_pd(a0, w1, bp1));
        _mm256_storeu_pd(dst + idx1 + 4, _mm256_fmadd_pd(a1, w0, bp0));
        chk = _mm256_add_epi64(chk, _mm256_xor_si256(_mm256_castpd_si256(y0), _mm256_castpd_si256(y1)));
        blk = (blk + stride) & (half - 1);
    }
    blk = static_cast<size_t>(seed) & (half - 1);
    for (size_t i = 0; i < steps; ++i) {
        const size_t idx0 = blk * 8;
        const size_t idx1 = (blk + half) * 8;
        const __m256d r0 = _mm256_loadu_pd(dst + idx0);
        const __m256d r1 = _mm256_loadu_pd(dst + idx1 + 4);
        const __m256d rp = _mm256_permute4x64_pd(r1, 0x39);
        const __m256d v = _mm256_fmadd_pd(r0, w1, rp);
        chk = _mm256_xor_si256(chk, _mm256_add_epi64(_mm256_castpd_si256(v), _mm256_castpd_si256(r0)));
        blk = (blk + stride) & (half - 1);
    }
    alignas(32) uint64_t o[4];
    _mm256_store_si256(reinterpret_cast<__m256i*>(o), chk);
    uint64_t h = seed ^ 0xA54FF53A5F1D36F1ULL;
    for (int i = 0; i < 4; ++i) h = mix64(h ^ o[i]);
    return h;
}

// 9. NIST FIPS 202 Keccak-f[1600] (SHA-3 core permutation). Cryptographic bit-avalanche makes every single-bit
//    ALU/rotate/register/L1 error propagate across all 1600 state bits. On Zen 5, the AVX-512 path executes 8
//    independent 1600-bit sponges simultaneously in 25 ZMM registers using vprolq + vpternlogq (0x96 / 0xD2) at
//    near-peak single-core boost frequency - the premier community Curve Optimizer error catcher.
constexpr uint64_t KECCAK_RC[24] = {
    0x0000000000000001ULL, 0x0000000000008082ULL, 0x800000000000808AULL, 0x8000000080008000ULL,
    0x000000000000808BULL, 0x0000000080000001ULL, 0x8000000080008081ULL, 0x8000000000008009ULL,
    0x000000000000008AULL, 0x0000000000000088ULL, 0x0000000080008009ULL, 0x000000008000000AULL,
    0x000000008000808BULL, 0x800000000000008BULL, 0x8000000000008089ULL, 0x8000000000008003ULL,
    0x8000000000008002ULL, 0x8000000000000080ULL, 0x000000000000800AULL, 0x800000008000000AULL,
    0x8000000080008081ULL, 0x8000000000008080ULL, 0x0000000080000001ULL, 0x8000000080008008ULL,
};
constexpr int KECCAK_ROT[24] = {
    1, 3, 6, 10, 15, 21, 28, 36, 45, 55, 2, 14, 27, 41, 56, 8, 25, 43, 62, 18, 39, 61, 20, 44
};
constexpr int KECCAK_PILN[24] = {
    10, 7, 11, 17, 18, 3, 5, 16, 8, 21, 24, 4, 15, 23, 19, 13, 12, 2, 20, 14, 22, 9, 6, 1
};
constexpr int SHA3_ITERS = 64;

inline uint64_t rotl64(uint64_t x, int s) { return (x << s) | (x >> (64 - s)); }

inline uint64_t kernel_sha3_keccak_scalar(int iters, uint64_t seed) {
    uint64_t st[25];
    uint64_t s = seed ^ 0x510E527FADE682D1ULL;
    for (int i = 0; i < 25; ++i) { s = mix64(s + static_cast<uint64_t>(i)); st[i] = s; }
    uint64_t chk = seed;
    long long step = 0;
    for (int it = 0; it < iters; ++it) {
        for (int r = 0; r < 24; ++r) {
            uint64_t bc[5];
            for (int x = 0; x < 5; ++x)
                bc[x] = st[x] ^ st[x + 5] ^ st[x + 10] ^ st[x + 15] ^ st[x + 20];
            for (int x = 0; x < 5; ++x) {
                uint64_t t = bc[(x + 4) % 5] ^ rotl64(bc[(x + 1) % 5], 1);
                for (int y = 0; y < 25; y += 5) st[y + x] ^= t;
            }
            uint64_t t = st[1];
            for (int i = 0; i < 24; ++i) {
                int j = KECCAK_PILN[i];
                uint64_t tmp = st[j];
                st[j] = rotl64(t, KECCAK_ROT[i]);
                t = tmp;
            }
            for (int y = 0; y < 25; y += 5) {
                for (int x = 0; x < 5; ++x) bc[x] = st[y + x];
                for (int x = 0; x < 5; ++x) st[y + x] ^= (~bc[(x + 1) % 5]) & bc[(x + 2) % 5];
            }
            st[0] ^= KECCAK_RC[r];
            ZEN5_FAULT_U64(step, st[7]);
            ++step;
        }
        chk = mix64(chk ^ st[0] ^ st[12] ^ st[24]);
    }
    uint64_t h = chk ^ 0x9B05688C2B3E6C1FULL;
    for (int i = 0; i < 25; ++i) h = mix64(h ^ st[i]);
    return h;
}

ZEN5_TARGET("avx512f,avx512dq,avx512vl")
inline uint64_t kernel_sha3_keccak_avx512(int iters, uint64_t seed) {
    __m512i st[25];
    for (int i = 0; i < 25; ++i) {
        alignas(64) uint64_t lanes[8];
        for (int l = 0; l < 8; ++l)
            lanes[l] = mix64(seed ^ 0x510E527FADE682D1ULL ^ (static_cast<uint64_t>(i) * 31ULL + static_cast<uint64_t>(l)));
        st[i] = _mm512_loadu_si512(lanes);
    }
    __m512i chk = _mm512_set1_epi64(static_cast<long long>(seed));
    long long step = 0;
    for (int it = 0; it < iters; ++it) {
        for (int r = 0; r < 24; ++r) {
            __m512i bc[5];
            for (int x = 0; x < 5; ++x) {
                __m512i t1 = _mm512_ternarylogic_epi64(st[x], st[x + 5], st[x + 10], 0x96);
                bc[x] = _mm512_ternarylogic_epi64(t1, st[x + 15], st[x + 20], 0x96);
            }
            for (int x = 0; x < 5; ++x) {
                __m512i t = _mm512_xor_si512(bc[(x + 4) % 5], _mm512_rol_epi64(bc[(x + 1) % 5], 1));
                for (int y = 0; y < 25; y += 5) st[y + x] = _mm512_xor_si512(st[y + x], t);
            }
            __m512i t = st[1];
            for (int i = 0; i < 24; ++i) {
                int j = KECCAK_PILN[i];
                __m512i tmp = st[j];
                st[j] = _mm512_rolv_epi64(t, _mm512_set1_epi64(KECCAK_ROT[i]));
                t = tmp;
            }
            for (int y = 0; y < 25; y += 5) {
                for (int x = 0; x < 5; ++x) bc[x] = st[y + x];
                for (int x = 0; x < 5; ++x)
                    st[y + x] = _mm512_ternarylogic_epi64(bc[x], bc[(x + 1) % 5], bc[(x + 2) % 5], 0xD2);
            }
            st[0] = _mm512_xor_si512(st[0], _mm512_set1_epi64(static_cast<long long>(KECCAK_RC[r])));
            ZEN5_FAULT_I512(step, st[7]);
            ++step;
        }
        chk = _mm512_add_epi64(chk, _mm512_ternarylogic_epi64(st[0], st[12], st[24], 0x96));
    }
    alignas(64) uint64_t o[8];
    __m512i acc = chk;
    for (int i = 0; i < 25; ++i) acc = _mm512_xor_si512(_mm512_rol_epi64(acc, 7), st[i]);
    _mm512_store_si512(o, acc);
    uint64_t h = seed ^ 0x9B05688C2B3E6C1FULL;
    for (int i = 0; i < 8; ++i) h = mix64(h ^ o[i]);
    return h;
}

// ----------------------------------------------------------------------------------------------------
// Workspace: identical inputs for reference core and every worker (same data -> same hash).
// ----------------------------------------------------------------------------------------------------
enum KernelId { K_BT = 0, K_FFT0, K_FFT1, K_FFT2, K_FFT3, K_FFT4, K_L3, K_AVX2, K_AVX512, K_AI, K_BIGMUL, K_VT3, K_SHA3, K_COUNT };
static const char* const KERNEL_NAMES[K_COUNT] = {"boost_trap", "sse_fft_256", "sse_fft_512", "sse_fft_1024",
                                                  "sse_fft_2048", "sse_fft_4096", "l3_cache", "avx2_fma",
                                                  "avx512_fma", "ai_gemm", "bigmul_int", "vt3_stream", "sha3_keccak"};
constexpr size_t FFT_SIZES[5] = {256, 512, 1024, 2048, 4096};
constexpr size_t VEC_N = 4096;          // 2 x 32 KB doubles -> 64 KB working set (L1D 48 KB + L2)
constexpr int BT_ITERS = 35000;
constexpr int AVX2_REPS = 12;
constexpr int AVX512_REPS = 12;
constexpr int AI_ROUNDS = 48;           // even -> accumulators return to their start region
constexpr uint64_t BASE_SEED = 0x9950BEEF00000001ULL;

inline uint64_t variant_seed(int kid, int v) { return mix64(BASE_SEED + static_cast<uint64_t>(kid) * 0x1000193ULL + static_cast<uint64_t>(v) * 0x9E3779B9ULL); }

// Work units per call (for the relative throughput index)
inline uint64_t kernel_work(int kid) {
    switch (kid) {
        case K_BT: return static_cast<uint64_t>(BT_ITERS) * 12ULL;
        case K_L3: return 2ULL * (1ULL << 20);
        case K_AVX2: return static_cast<uint64_t>(AVX2_REPS) * (VEC_N / 8) * 20ULL * 4ULL * 2ULL;
        case K_AVX512: return static_cast<uint64_t>(AVX512_REPS) * (VEC_N / 16) * 24ULL * 8ULL * 2ULL;
        case K_AI: return static_cast<uint64_t>(AI_ROUNDS) * GEMM_K * (12ULL * 8ULL * 2ULL + 4ULL * 64ULL * 2ULL);
        case K_BIGMUL: return static_cast<uint64_t>(BIG_ROUNDS) * BIG_LIMBS * BIG_LIMBS * 4ULL;
        case K_VT3: return 32768ULL * 3ULL * 8ULL * 2ULL;
        case K_SHA3: return static_cast<uint64_t>(SHA3_ITERS) * 24ULL * 25ULL * 8ULL;
        default: {
            size_t n = FFT_SIZES[kid - K_FFT0];
            size_t lg = 0; while ((static_cast<size_t>(1) << lg) < n) ++lg;
            return static_cast<uint64_t>(n / 2) * lg * 10ULL;
        }
    }
}

struct Workspace {
    std::vector<double> fft_re[5], fft_im[5];
    std::vector<double> vec_a, vec_b;
    std::vector<double> mat_a, mat_b;
    std::vector<uint8_t> q_a;
    std::vector<int8_t> q_b;
    std::vector<uint64_t> l3;
    std::vector<uint64_t> big_a, big_b, big_work, big_prod;
    std::vector<double> vt3_src, vt3_dst;
    bool avx2 = false, avx512 = false, vnni = false;

    void init(const CpuFeatures& f, size_t l3_elems) {
        avx2 = f.has_avx2();
        avx512 = f.has_avx512();
        vnni = f.has_vnni();
        for (int k = 0; k < 5; ++k) { fft_re[k].assign(FFT_SIZES[k], 0.0); fft_im[k].assign(FFT_SIZES[k], 0.0); }
        vec_a.resize(VEC_N); vec_b.resize(VEC_N);
        for (size_t i = 0; i < VEC_N; ++i) {
            uint64_t s = mix64(0x1337CAFE0000ULL + i);
            vec_a[i] = 0.5 + static_cast<double>(s & 0xFFF) / 8192.0;           // [0.5, 1.0)
            vec_b[i] = 0.5 + static_cast<double>((s >> 12) & 0xFFF) / 8192.0;
        }
        mat_a.resize(GEMM_K * GEMM_M); mat_b.resize(GEMM_K * GEMM_N);
        for (size_t i = 0; i < mat_a.size(); ++i) mat_a[i] = 0.25 + static_cast<double>(mix64(0xABCD0000ULL + i) & 0x3FF) / 2048.0;
        for (size_t i = 0; i < mat_b.size(); ++i) mat_b[i] = 0.25 + static_cast<double>(mix64(0xDCBA0000ULL + i) & 0x3FF) / 2048.0;
        q_a.resize(33 * 64); q_b.resize(33 * 64);
        for (size_t i = 0; i < q_a.size(); ++i) {
            uint64_t s = mix64(0x55AA0000ULL + i);
            q_a[i] = static_cast<uint8_t>(s & 0x7F);
            q_b[i] = static_cast<int8_t>(static_cast<int>((s >> 8) & 0x7F) - 64);
        }
        l3.assign(l3_elems, 0);
        uint64_t s = BASE_SEED;
        for (size_t i = 0; i < l3_elems; ++i) { s = mix64(s + i); l3[i] = s; }
        big_a.resize(BIG_LIMBS); big_b.resize(BIG_LIMBS); big_work.resize(BIG_LIMBS); big_prod.resize(BIG_LIMBS * 2);
        for (size_t i = 0; i < BIG_LIMBS; ++i) {
            big_a[i] = mix64(0xBEEF10000ULL + i) | 1ULL;
            big_b[i] = mix64(0xCAFE20000ULL + i) | 1ULL;
        }
        // VT3 streaming buffer: 1/2 of l3_elems for src + 1/2 for dst (16 MB total on single-core, 8 MB all-core)
        size_t vt3_n = std::max<size_t>(1u << 14, l3_elems >> 1);
        vt3_src.resize(vt3_n); vt3_dst.assign(vt3_n, 0.0);
        for (size_t i = 0; i < vt3_n; ++i) {
            vt3_src[i] = 0.5 + static_cast<double>(mix64(0x77770000ULL + i) & 0xFFF) / 8192.0;
        }
    }

    bool supports(int kid) const {
        if (kid == K_AVX2) return avx2;
        if (kid == K_AVX512) return avx512;
        if (kid == K_AI) return vnni;
        if (kid == K_L3) return !l3.empty();
        if (kid == K_VT3) return (avx512 || avx2) && vt3_src.size() >= 1024;
        return true;
    }

    uint64_t run(int kid, int v) {
        const uint64_t seed = variant_seed(kid, v);
        switch (kid) {
            case K_BT: return kernel_boost_trap(seed, BT_ITERS);
            case K_L3: return kernel_l3_cache(l3.data(), l3.size(), seed);
            case K_AVX2: return kernel_avx2_fma(vec_a.data(), vec_b.data(), VEC_N, AVX2_REPS, seed);
            case K_AVX512: return kernel_avx512_fma(vec_a.data(), vec_b.data(), VEC_N, AVX512_REPS, seed);
            case K_AI: return kernel_ai_gemm(mat_a.data(), mat_b.data(), q_a.data(), q_b.data(), AI_ROUNDS, seed);
            case K_BIGMUL: return kernel_bigmul_int(big_a.data(), big_b.data(), big_work.data(), big_prod.data(), BIG_ROUNDS, seed);
            case K_VT3:
                return avx512 ? kernel_vt3_stream_avx512(vt3_src.data(), vt3_dst.data(), vt3_src.size(), seed)
                              : kernel_vt3_stream_avx2(vt3_src.data(), vt3_dst.data(), vt3_src.size(), seed);
            case K_SHA3:
                return avx512 ? kernel_sha3_keccak_avx512(SHA3_ITERS, seed)
                              : kernel_sha3_keccak_scalar(SHA3_ITERS, seed);
            default: {
                int k = kid - K_FFT0;
                return kernel_sse_fft(fft_re[k].data(), fft_im[k].data(), FFT_SIZES[k], seed);
            }
        }
    }
};

struct Reference {
    uint64_t h[K_COUNT][NUM_VARIANTS] = {};
    bool valid[K_COUNT] = {};
};

}  // namespace zen5

#ifdef ZEN5_STRESS_HAS_MAIN
namespace {
using namespace zen5;

struct Config {
    std::string mode = "full";
    int core = 0;          // physical core 0..N-1, or -1 for all cores
    bool smt = false;      // also run on sibling logical thread(s)
    int max_threads = 0;   // optional cap (e.g. 8 = CCD0 gaming burst)
    int ref_core = -2;     // -2 = auto (opposite CCD), else physical core used for reference hashes
    double seconds = 10.0;
};

struct WorkerResult {
    uint64_t iters = 0;
    uint64_t ops = 0;
    int errors = 0;
    double eff_mhz = 0.0;
    std::string failed_stage;
    int logical_cpu = 0;
};

// Which kernels a mode needs (references are computed only for those)
std::vector<int> kernels_for_mode(const std::string& m, const Workspace& ws) {
    std::vector<int> k;
    auto add = [&](int id) { if (ws.supports(id) && std::find(k.begin(), k.end(), id) == k.end()) k.push_back(id); };
    auto add_fft = [&]() { for (int i = K_FFT0; i <= K_FFT4; ++i) add(i); };
    const int best_vec = ws.avx512 ? K_AVX512 : K_AVX2;
    const int ai_or_vec = ws.vnni ? K_AI : best_vec;
    if (m == "boost_trap") add(K_BT);
    else if (m == "sse_fft") add_fft();
    else if (m == "l3_cache") add(K_L3);
    else if (m == "avx2_fma") add(K_AVX2);
    else if (m == "avx512_fma") add(K_AVX512);
    else if (m == "ai_gemm") add(ai_or_vec);
    else if (m == "bigmul_int") add(K_BIGMUL);
    else if (m == "vt3_stream") add(K_VT3);
    else if (m == "sha3_keccak") add(K_SHA3);
    else if (m == "transients" || m == "core_hop") { add(K_BT); add(K_SHA3); add_fft(); add(best_vec); }
    else if (m == "resonance") { add(best_vec); add(K_BT); }
    else if (m == "bench") { add(K_FFT2); add(ai_or_vec); }
    else if (m == "quick") { add(K_BT); add(K_SHA3); add_fft(); add(K_BIGMUL); add(K_VT3); add(ai_or_vec); add(best_vec); }
    else { add(K_BT); add(K_SHA3); add_fft(); add(K_BIGMUL); add(K_VT3); add(ai_or_vec); add(best_vec); add(K_AVX2); add(K_L3); }  // full / selftest
    return k;
}

void run_worker(const Config& cfg, const CpuFeatures& feat, size_t l3_elems, const Reference* ref, int worker_idx,
                int logical_cpu, const std::vector<int>& hop_targets, double duration_s,
                std::atomic<bool>* abort_flag, WorkerResult* out) {
    out->logical_cpu = logical_cpu;
    pin_thread(logical_cpu);
    Workspace ws;
    ws.init(feat, l3_elems);
    const int best_vec = ws.avx512 ? K_AVX512 : K_AVX2;
    const int ai_or_vec = ws.vnni ? K_AI : best_vec;

    auto fail = [&](const char* stage) {
        out->errors++;
        if (out->failed_stage.empty()) out->failed_stage = stage;
        abort_flag->store(true, std::memory_order_relaxed);
    };
    uint64_t step = 0;
    uint64_t calls = 0;
    // run + verify one kernel; returns false on mismatch
    auto check = [&](int kid, const char* stage) -> bool {
        if (!ws.supports(kid) || !ref->valid[kid]) return true;
        const int v = static_cast<int>((calls++ + static_cast<uint64_t>(worker_idx)) % NUM_VARIANTS);
        const uint64_t got = ws.run(kid, v);
        out->ops += kernel_work(kid);
        if (got != ref->h[kid][v]) { fail(stage); return false; }
        return true;
    };

    // v2.1: mixed modes run each pattern for a fixed TIME SLICE (repeated, verified calls) instead of a single
    // call. In v2.0/v0.2 one call took only microseconds while the transient sleeps took milliseconds, so
    // "quick"/"full" were ~98 % idle and let far too deep CO values pass (found on the tester's 9950X).
    constexpr int SLICE_MS = 100;
    auto slice = [&](int kid, const char* stage, int ms) -> bool {
        const auto end = Clock::now() + std::chrono::milliseconds(ms);
        do {
            if (!check(kid, stage)) return false;
        } while (Clock::now() < end && !abort_flag->load(std::memory_order_relaxed));
        return true;
    };
    auto fft_slice = [&](const char* stage, int ms) -> bool {
        const auto end = Clock::now() + std::chrono::milliseconds(ms);
        int k = 0;
        do {
            if (!check(K_FFT0 + (k++ % 5), stage)) return false;
        } while (Clock::now() < end && !abort_flag->load(std::memory_order_relaxed));
        return true;
    };

    const auto t0 = Clock::now();
    auto elapsed_s = [&]() { return std::chrono::duration<double>(Clock::now() - t0).count(); };
    std::vector<double> mhz_samples;
    double next_mhz_sample = 0.35;
    const std::string& m = cfg.mode;

    while (!abort_flag->load(std::memory_order_relaxed)) {
        const double el = elapsed_s();
        if (el >= duration_s && out->iters > 0) break;
        bool ok = true;

        if (m == "boost_trap") {
            ok = check(K_BT, "boost_trap");
        } else if (m == "sse_fft") {
            ok = check(K_FFT0 + static_cast<int>(step % 5), "sse_fft_sweep");
        } else if (m == "l3_cache") {
            ok = check(K_L3, "l3_cache");
        } else if (m == "avx2_fma") {
            if (!ws.avx2) break;
            ok = check(K_AVX2, "avx2_fma");
        } else if (m == "avx512_fma") {
            if (!ws.avx512) break;
            ok = check(K_AVX512, "avx512_fma");
        } else if (m == "ai_gemm") {
            ok = check(ai_or_vec, "ai_gemm");
        } else if (m == "bigmul_int") {
            ok = check(K_BIGMUL, "bigmul_int");
        } else if (m == "vt3_stream") {
            if (!ws.supports(K_VT3)) break;
            ok = check(K_VT3, "vt3_stream");
        } else if (m == "sha3_keccak") {
            ok = check(K_SHA3, "sha3_keccak");
        } else if (m == "core_hop") {
            if (!hop_targets.empty()) {
                const size_t n_hop = hop_targets.size();
                const size_t half = std::max<size_t>(1, n_hop / 2);
                size_t idx = ((step & 1) ? half : 0) + ((step / 2) * 3) % half;
                idx %= n_hop;
                out->logical_cpu = hop_targets[idx];
                pin_thread(out->logical_cpu);
            }
            sleep_ms((step % 4 == 0) ? 125u : (step % 2 == 0 ? 75u : 18u));
            ok = check(K_BT, "core_hop_boost") && check(K_FFT0 + static_cast<int>(step % 5), "core_hop_fft");
            if (ok && step % 3 == 0) ok = check(best_vec, "core_hop_vector");
        } else if (m == "transients") {
            ok = check(K_BT, "transients_boost");
            if (ok) {
                if (step % 3 == 0) ok = check(best_vec, "transients_vector_spike");
                else ok = check(K_FFT0 + static_cast<int>((step / 2) % 5), "transients_fft");
            }
            unsigned ms = static_cast<unsigned>(1 + ((step * 7) % 22));
            if (step % 5 == 0) ms = 90;
            else if (step % 9 == 0) ms = 165;
            sleep_ms(ms);
        } else if (m == "resonance") {
            static const int periods_us[] = {4000, 8000, 16000, 33000, 66000, 100000, 200000};
            const int p_us = periods_us[step % 7];
            const auto burst_end = Clock::now() + std::chrono::microseconds(p_us / 2);
            while (ok && Clock::now() < burst_end && !abort_flag->load(std::memory_order_relaxed))
                ok = check(best_vec, "resonance_vector");
            if (ok && !abort_flag->load(std::memory_order_relaxed)) sleep_ms(static_cast<unsigned>(std::max(1, (p_us / 2) / 1000)));
        } else if (m == "bench") {
            ok = check(K_FFT2, "bench_fft") && check(ai_or_vec, "bench_ai");
            if (ok && el >= next_mhz_sample && mhz_samples.size() < 12) {
                double mhz = measure_pinned_eff_mhz(1);
                if (mhz > 1000.0) mhz_samples.push_back(mhz);
                next_mhz_sample = el + 0.35;
            }
        } else if (m == "quick") {
            // ~93 % load: 7 x 100 ms heavy slices (incl. SHA3 Keccak, VT3 L3-stream & BKT bigmul) + 1 transient burst
            switch (step % 8) {
                case 0: ok = slice(K_SHA3, "quick_sha3_keccak", SLICE_MS); break;
                case 1: ok = slice(K_VT3, "quick_vt3_stream", SLICE_MS); break;
                case 2: ok = slice(K_BIGMUL, "quick_bigmul", SLICE_MS); break;
                case 3: ok = slice(K_BT, "quick_boost", SLICE_MS); break;
                case 4: ok = fft_slice("quick_fft_sweep", SLICE_MS); break;
                case 5: ok = slice(ai_or_vec, "quick_ai_gemm", SLICE_MS); break;
                case 6:
                    sleep_ms(static_cast<unsigned>((step % 24 == 6) ? 95 : (2 + (step % 16))));
                    ok = slice(K_BT, "quick_transient", 15);
                    break;
                default: ok = slice(best_vec, "quick_vector", SLICE_MS); break;
            }
        } else {  // full / selftest: all 10 patterns, ~92 % load
            switch (step % 10) {
                case 0: ok = slice(K_SHA3, "sha3_keccak", SLICE_MS); break;
                case 1: ok = slice(K_VT3, "vt3_stream", SLICE_MS); break;
                case 2: ok = slice(K_BIGMUL, "bigmul_int", SLICE_MS); break;
                case 3: ok = slice(K_BT, "boost_trap", SLICE_MS); break;
                case 4: ok = fft_slice("sse_fft_sweep", SLICE_MS); break;
                case 5: ok = slice(ai_or_vec, "ai_gemm", SLICE_MS); break;
                case 6:
                    sleep_ms(static_cast<unsigned>((step % 30 == 6) ? 90 : (3 + ((step * 5) % 22))));
                    ok = slice(K_BT, "transients", 15);
                    break;
                case 7: ok = slice(best_vec, "vector_fma", SLICE_MS); break;
                case 8: ok = slice(K_L3, "l3_cache", SLICE_MS); break;
                default:
                    ok = slice(K_AVX2, "avx2_fma", SLICE_MS / 2);
                    sleep_ms(static_cast<unsigned>(1 + (step % 8)));
                    break;
            }
        }
        if (!ok) break;
        out->iters++;
        step++;
    }
    out->iters = std::max<uint64_t>(out->iters, calls);  // report verified kernel executions ("cycles")

    if (out->errors == 0 && (m == "bench" || m == "quick" || m == "full")) {
        if (!mhz_samples.empty()) {
            std::sort(mhz_samples.begin(), mhz_samples.end());
            out->eff_mhz = mhz_samples[mhz_samples.size() / 2];
        } else {
            out->eff_mhz = measure_pinned_eff_mhz(3);
        }
    }
}

// Computes every needed reference hash 3x (TMR) on the reference core. Returns failing kernel name or "".
std::string compute_reference(const CpuFeatures& feat, size_t l3_elems, const std::vector<int>& kernels,
                              int ref_logical, Reference* ref) {
    std::string bad;
    std::thread t([&]() {
        pin_thread(ref_logical);
        Workspace ws;
        ws.init(feat, l3_elems);
        for (int kid : kernels) {
            for (int v = 0; v < NUM_VARIANTS; ++v) {
                uint64_t r1 = ws.run(kid, v), r2 = ws.run(kid, v), r3 = ws.run(kid, v);
                if (r1 != r2 || r2 != r3) { bad = KERNEL_NAMES[kid]; return; }
                ref->h[kid][v] = r1;
            }
            ref->valid[kid] = true;
        }
    });
    t.join();
    return bad;
}

int run_main(int argc, char** argv) {
    Config cfg;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--selftest") { cfg.mode = "selftest"; cfg.core = 0; cfg.seconds = 2.0; }
        else if (a == "--mode" && i + 1 < argc) cfg.mode = argv[++i];
        else if (a == "--core" && i + 1 < argc) cfg.core = std::atoi(argv[++i]);
        else if (a == "--seconds" && i + 1 < argc) cfg.seconds = std::atof(argv[++i]);
        else if (a == "--threads" && i + 1 < argc) cfg.max_threads = std::atoi(argv[++i]);
        else if (a == "--ref-core" && i + 1 < argc) cfg.ref_core = std::atoi(argv[++i]);
        else if (a == "--smt") cfg.smt = true;
        else if (a == "--version") {
            std::printf("{\"ok\":true,\"engine\":\"zen5_stress\",\"version\":\"%s\"}\n", ENGINE_VERSION);
            return 0;
        }
    }
    static const char* const MODES[] = {"boost_trap", "sse_fft", "l3_cache", "avx2_fma", "avx512_fma", "ai_gemm",
                                        "bigmul_int", "vt3_stream", "sha3_keccak", "transients", "core_hop", "resonance", "bench", "quick", "full", "selftest"};
    if (std::find_if(std::begin(MODES), std::end(MODES), [&](const char* s) { return cfg.mode == s; }) == std::end(MODES)) {
        std::printf("{\"ok\":false,\"error\":\"unknown mode\"}\n");
        return 1;
    }
    cfg.seconds = std::max(0.2, std::min(cfg.seconds, 86400.0));

    CpuFeatures feat = detect_features();
    if (cfg.mode == "avx512_fma" && !feat.has_avx512()) {
        std::printf("{\"ok\":false,\"mode\":\"avx512_fma\",\"avx512_supported\":false,\"error\":\"CPU/OS lacks AVX-512F/DQ/VL+FMA\"}\n");
        return 2;
    }
    if (cfg.mode == "avx2_fma" && !feat.has_avx2()) {
        std::printf("{\"ok\":false,\"mode\":\"avx2_fma\",\"error\":\"CPU/OS lacks AVX2+FMA\"}\n");
        return 2;
    }

    std::vector<int> targets, hop_targets;
    if (cfg.mode == "core_hop") {
        for (const auto& ls : feat.core_logicals) if (!ls.empty()) hop_targets.push_back(ls[0]);
        if (!hop_targets.empty()) targets.push_back(hop_targets[0]);
    } else if (cfg.core < 0) {
        for (const auto& ls : feat.core_logicals) {
            if (!ls.empty()) targets.push_back(ls[0]);
            if (cfg.smt && ls.size() > 1) targets.push_back(ls[1]);
        }
        if (cfg.max_threads > 0 && static_cast<size_t>(cfg.max_threads) < targets.size())
            targets.resize(static_cast<size_t>(cfg.max_threads));
    } else if (cfg.core < feat.physical_cores) {
        const auto& ls = feat.core_logicals[cfg.core];
        if (!ls.empty()) targets.push_back(ls[0]);
        if (cfg.smt && ls.size() > 1) targets.push_back(ls[1]);
    } else {
        std::printf("{\"ok\":false,\"error\":\"Requested core out of range\"}\n");
        return 1;
    }

    // L3 working set: 1/2 of one CCD's L3 per single-core worker (16 MB on 9950X), 8 MB per all-core worker
    const bool many = targets.size() > 2;
    const uint64_t l3_bytes = many ? (8ULL << 20) : std::min<uint64_t>(feat.max_l3_bytes / 2, 16ULL << 20);
    size_t l3_elems = 1;
    while ((l3_elems * 2) * sizeof(uint64_t) <= l3_bytes) l3_elems <<= 1;

    // Reference core: a physical core NOT under test (default: the opposite CCD half)
    const int ncores = feat.physical_cores;
    int ref_phys = cfg.ref_core;
    if (ref_phys < 0 || ref_phys >= ncores) {
        ref_phys = (cfg.core >= 0) ? (cfg.core + ncores / 2) % ncores : ncores - 1;
        if (ref_phys == cfg.core && ncores > 1) ref_phys = (cfg.core + 1) % ncores;
    }
    const int ref_logical = feat.core_logicals[ref_phys].empty() ? 0 : feat.core_logicals[ref_phys][0];

    Workspace probe;
    probe.avx2 = feat.has_avx2(); probe.avx512 = feat.has_avx512(); probe.vnni = feat.has_vnni();
    probe.l3.resize(1);
    probe.vt3_src.resize(1024);
    const std::vector<int> kernels = kernels_for_mode(cfg.mode, probe);

    Reference ref;
    const std::string ref_bad = compute_reference(feat, l3_elems, kernels, ref_logical, &ref);
    if (!ref_bad.empty()) {
        std::printf("{\"ok\":false,\"mode\":\"%s\",\"core\":%d,\"errors\":1,\"failed_stage\":\"reference_tmr_%s\","
                    "\"failed_logical\":%d,\"ref_logical\":%d,\"engine\":\"%s\"}\n",
                    cfg.mode.c_str(), cfg.core, ref_bad.c_str(), ref_logical, ref_logical, ENGINE_VERSION);
        return 1;
    }

    std::atomic<bool> abort_flag{false};
    std::vector<WorkerResult> results(targets.size());
    std::vector<std::thread> threads;
    const auto t0 = Clock::now();
    for (size_t i = 0; i < targets.size(); ++i) {
        threads.emplace_back(run_worker, std::cref(cfg), std::cref(feat), l3_elems, &ref, static_cast<int>(i),
                             targets[i], std::cref(hop_targets), cfg.seconds, &abort_flag, &results[i]);
    }
    for (auto& t : threads) t.join();
    const double elapsed = std::max(0.001, std::chrono::duration<double>(Clock::now() - t0).count());

    uint64_t total_iters = 0, total_ops = 0;
    int total_errs = 0, cnt_mhz = 0, failed_cpu = -1;
    double sum_mhz = 0.0;
    std::string failed_stage;
    for (const auto& r : results) {
        total_iters += r.iters;
        total_ops += r.ops;
        total_errs += r.errors;
        if (r.eff_mhz > 500.0) { sum_mhz += r.eff_mhz; cnt_mhz++; }
        if (failed_stage.empty() && !r.failed_stage.empty()) { failed_stage = r.failed_stage; failed_cpu = r.logical_cpu; }
    }
    const double gops = (static_cast<double>(total_ops) / elapsed) / 1e9;
    const double avg_eff_mhz = cnt_mhz > 0 ? (sum_mhz / cnt_mhz) : 0.0;
    const bool ok = (total_errs == 0 && total_iters > 0);

    std::printf("{\"ok\":%s,\"mode\":\"%s\",\"core\":%d,\"threads\":%zu,\"seconds\":%.2f,"
                "\"cycles\":%llu,\"gops\":%.2f,\"eff_mhz\":%.1f,\"errors\":%d,"
                "\"failed_stage\":\"%s\",\"failed_logical\":%d,\"ref_logical\":%d,"
                "\"avx2\":%s,\"avx512\":%s,\"avx512_vnni\":%s,\"l3_mb\":%llu,\"engine\":\"%s\"}\n",
                ok ? "true" : "false", cfg.mode.c_str(), cfg.core, targets.size(), elapsed,
                static_cast<unsigned long long>(total_iters), gops, avg_eff_mhz, total_errs,
                failed_stage.c_str(), failed_cpu, ref_logical,
                feat.has_avx2() ? "true" : "false", feat.has_avx512() ? "true" : "false",
                feat.has_vnni() ? "true" : "false",
                static_cast<unsigned long long>(feat.max_l3_bytes / (1024ULL * 1024ULL)), ENGINE_VERSION);
    std::fflush(stdout);
    return ok ? 0 : 1;
}
}  // namespace

int main(int argc, char** argv) { return run_main(argc, argv); }
#endif
