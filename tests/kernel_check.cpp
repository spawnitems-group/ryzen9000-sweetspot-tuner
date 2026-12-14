// tests/kernel_check.cpp - Offline proof for zen5_stress engine v2.0 kernels (runs on any x86-64 Linux/Windows
// box with AVX-512; AVX-512 parts are skipped otherwise).
//
//   1. Determinism: every kernel x variant returns the identical hash on repeated runs.
//   2. Fault injection: a single flipped bit (low / mid / high mantissa bit) injected at an early, middle or
//      late step of a kernel MUST change the final hash. Reports detection rate per kernel.
//   3. Regression proof vs. v0.2: the old contractive AVX-512 kernel (copied verbatim below) is put through
//      the same fault injection to document why it had to be replaced.
//   4. Throughput: FMA work rate of new vs. old AVX-512 kernel on the current core.
//
// Build:  g++ -O2 -std=c++17 -DZEN5_STRESS_NO_MAIN -DZEN5_FAULT_TEST tests/kernel_check.cpp -o kernel_check -lpthread
// Exit code 0 = all checks passed.
#include "../zen5_stress.cpp"

#include <cstdio>

using namespace zen5;

// ---- v0.2 AVX-512 kernel (verbatim logic, only fault hook added) --------------------------------------
__attribute__((target("avx512f,avx512dq,avx512vl,fma")))
static uint64_t old_kernel_avx512_fma(const double* a_arr, const double* b_arr, size_t n, int repeats, uint64_t seed) {
    __m512d v0 = _mm512_set1_pd(1.0 + static_cast<double>(seed & 0xFF) * 1e-6);
    __m512d v1 = _mm512_set1_pd(0.70710678);
    __m512d v2 = _mm512_set1_pd(0.57735027);
    __m512d v3 = _mm512_set1_pd(0.86602540);
    __m512d k_mul = _mm512_set1_pd(0.49999975);
    __m512d k_add = _mm512_set1_pd(0.250000125);
    long long step = 0;
    for (int r = 0; r < repeats; ++r) {
        for (size_t i = 0; i + 32 <= n; i += 32) {
            __m512d a0 = _mm512_loadu_pd(a_arr + i), b0 = _mm512_loadu_pd(b_arr + i);
            __m512d a1 = _mm512_loadu_pd(a_arr + i + 8), b1 = _mm512_loadu_pd(b_arr + i + 8);
            __m512d a2 = _mm512_loadu_pd(a_arr + i + 16), b2 = _mm512_loadu_pd(b_arr + i + 16);
            __m512d a3 = _mm512_loadu_pd(a_arr + i + 24), b3 = _mm512_loadu_pd(b_arr + i + 24);
            v0 = _mm512_fmadd_pd(a0, b0, _mm512_fmadd_pd(v0, k_mul, k_add));
            ZEN5_FAULT(step, v0);
            ++step;
            v1 = _mm512_fnmadd_pd(a1, b1, _mm512_fmadd_pd(v1, k_mul, v0));
            v2 = _mm512_fmadd_pd(a2, b2, _mm512_fmadd_pd(v2, k_mul, k_add));
            v3 = _mm512_fnmadd_pd(a3, b3, _mm512_fmadd_pd(v3, k_mul, v2));
        }
    }
    alignas(64) double o[32];
    _mm512_store_pd(o + 0, v0); _mm512_store_pd(o + 8, v1); _mm512_store_pd(o + 16, v2); _mm512_store_pd(o + 24, v3);
    uint64_t h = seed ^ 0x9E3779B97F4A7C15ULL;
    for (int i = 0; i < 32; ++i) h = mix64(h ^ double_bits(o[i]));
    return h;
}

static int g_fail = 0;
#define EXPECT(cond, ...) do { if (!(cond)) { std::printf("  FAIL: " __VA_ARGS__); std::printf("\n"); g_fail++; } } while (0)

template <class F>
static double detection_rate(const char* name, F run, long long total_steps, const int* bits, int nbits, bool verbose = true) {
    g_fault_step = -1;
    const uint64_t clean = run();
    int tried = 0, caught = 0;
    const long long positions[] = {0, 1, total_steps / 10, total_steps / 3, total_steps / 2, (2 * total_steps) / 3,
                                   total_steps - 60, total_steps - 2, total_steps - 1};
    for (long long pos : positions) {
        if (pos < 0 || pos >= total_steps) continue;
        for (int bi = 0; bi < nbits; ++bi) {
            g_fault_step = pos;
            g_fault_bit = bits[bi];
            const uint64_t got = run();
            g_fault_step = -1;
            tried++;
            if (got != clean) caught++;
        }
    }
    const double rate = tried ? (100.0 * caught / tried) : 0.0;
    if (verbose) std::printf("  %-26s fault detection: %3d / %3d  (%5.1f %%)\n", name, caught, tried, rate);
    return rate;
}

int main() {
    CpuFeatures f = detect_features();
    std::printf("zen5_stress kernel check (engine %s) | AVX2=%d AVX-512=%d VNNI=%d\n", ENGINE_VERSION,
                f.has_avx2(), f.has_avx512(), f.has_vnni());
    Workspace ws;
    ws.init(f, 1u << 18);

    // 1) Determinism
    std::printf("[1] Determinism (each kernel x %d variants, 3 runs)\n", NUM_VARIANTS);
    for (int kid = 0; kid < K_COUNT; ++kid) {
        if (!ws.supports(kid)) { std::printf("  %-14s skipped (not supported here)\n", KERNEL_NAMES[kid]); continue; }
        bool det = true;
        uint64_t first[NUM_VARIANTS];
        for (int v = 0; v < NUM_VARIANTS; ++v) {
            first[v] = ws.run(kid, v);
            det = det && ws.run(kid, v) == first[v] && ws.run(kid, v) == first[v];
        }
        bool distinct = first[0] != first[1] && first[1] != first[2] && first[2] != first[3];
        std::printf("  %-14s deterministic=%s variants_distinct=%s\n", KERNEL_NAMES[kid], det ? "yes" : "NO", distinct ? "yes" : "NO");
        EXPECT(det, "%s not deterministic", KERNEL_NAMES[kid]);
        EXPECT(distinct, "%s variants collide", KERNEL_NAMES[kid]);
    }

    // 2) Fault injection on v2.0 kernels
    std::printf("[2] Fault injection, v2.0 kernels (bits 0 / 1 / 26 / 51 / 62 at 9 positions)\n");
    const int bits[] = {0, 1, 26, 51, 62};
    const int nb = 5;
    {
        double r = detection_rate("boost_trap", [&] { return kernel_boost_trap(variant_seed(K_BT, 0), BT_ITERS); }, BT_ITERS, bits, nb);
        EXPECT(r >= 99.9, "boost_trap detection %.1f%%", r);
        auto& re = ws.fft_re[4]; auto& im = ws.fft_im[4];
        long long fft_steps = (4096 / 2) * 12;
        r = detection_rate("sse_fft_4096", [&] { return kernel_sse_fft(re.data(), im.data(), 4096, variant_seed(K_FFT4, 1)); }, fft_steps, bits, nb);
        EXPECT(r >= 99.9, "fft detection %.1f%%", r);
        std::vector<uint64_t> l3(1u << 18);
        for (size_t i = 0; i < l3.size(); ++i) l3[i] = mix64(i + 7);
        long long l3_steps = static_cast<long long>(l3.size());
        r = detection_rate("l3_cache", [&] {
            std::vector<uint64_t> copy = l3;  // fault may persist in buffer: start each run from pristine data
            return kernel_l3_cache(copy.data(), copy.size(), variant_seed(K_L3, 2));
        }, l3_steps, bits, nb);
        EXPECT(r >= 99.9, "l3 detection %.1f%%", r);
        long long big_steps = static_cast<long long>(BIG_ROUNDS) * BIG_LIMBS * BIG_LIMBS;
        r = detection_rate("bigmul_int (128-bit)", [&] {
            return kernel_bigmul_int(ws.big_a.data(), ws.big_b.data(), ws.big_work.data(), ws.big_prod.data(), BIG_ROUNDS, variant_seed(K_BIGMUL, 0));
        }, big_steps, bits, nb);
        EXPECT(r >= 99.9, "bigmul_int detection %.1f%%", r);
        long long sha_steps = static_cast<long long>(SHA3_ITERS) * 24LL;
        r = detection_rate("sha3_keccak (scalar)", [&] {
            return kernel_sha3_keccak_scalar(SHA3_ITERS, variant_seed(K_SHA3, 0));
        }, sha_steps, bits, nb);
        EXPECT(r >= 99.9, "sha3_keccak scalar detection %.1f%%", r);
    }
    if (f.has_avx2()) {
        long long steps = static_cast<long long>(AVX2_REPS) * (VEC_N / 8);
        double r = detection_rate("avx2_fma (10 chains)", [&] { return kernel_avx2_fma(ws.vec_a.data(), ws.vec_b.data(), VEC_N, AVX2_REPS, variant_seed(K_AVX2, 0)); }, steps, bits, nb);
        EXPECT(r >= 99.9, "avx2 detection %.1f%%", r);
        long long vt3_steps = std::min<long long>((ws.vt3_src.size() / 8) >> 1, 32768LL);
        r = detection_rate("vt3_stream (AVX2)", [&] { return kernel_vt3_stream_avx2(ws.vt3_src.data(), ws.vt3_dst.data(), ws.vt3_src.size(), variant_seed(K_VT3, 1)); }, vt3_steps, bits, nb);
        EXPECT(r >= 99.9, "vt3_stream AVX2 detection %.1f%%", r);
    }
    double new_rate = 0, old_rate = 0;
    if (f.has_avx512()) {
        long long steps = static_cast<long long>(AVX512_REPS) * (VEC_N / 16);
        new_rate = detection_rate("avx512_fma (12 chains)", [&] { return kernel_avx512_fma(ws.vec_a.data(), ws.vec_b.data(), VEC_N, AVX512_REPS, variant_seed(K_AVX512, 0)); }, steps, bits, nb);
        EXPECT(new_rate >= 99.9, "avx512 detection %.1f%%", new_rate);
        long long vt3_steps = std::min<long long>((ws.vt3_src.size() / 8) >> 1, 32768LL);
        double rv = detection_rate("vt3_stream (AVX-512)", [&] { return kernel_vt3_stream_avx512(ws.vt3_src.data(), ws.vt3_dst.data(), ws.vt3_src.size(), variant_seed(K_VT3, 1)); }, vt3_steps, bits, nb);
        EXPECT(rv >= 99.9, "vt3_stream AVX-512 detection %.1f%%", rv);
        long long sha_steps = static_cast<long long>(SHA3_ITERS) * 24LL;
        double rs = detection_rate("sha3_keccak (8x AVX-512)", [&] { return kernel_sha3_keccak_avx512(SHA3_ITERS, variant_seed(K_SHA3, 2)); }, sha_steps, bits, nb);
        EXPECT(rs >= 99.9, "sha3_keccak AVX-512 detection %.1f%%", rs);
    }
    if (f.has_vnni()) {
        long long steps = static_cast<long long>(AI_ROUNDS) * GEMM_K;
        double r = detection_rate("ai_gemm (6x16 + VNNI)", [&] { return kernel_ai_gemm(ws.mat_a.data(), ws.mat_b.data(), ws.q_a.data(), ws.q_b.data(), AI_ROUNDS, variant_seed(K_AI, 3)); }, steps, bits, nb);
        EXPECT(r >= 99.9, "ai_gemm detection %.1f%%", r);
    }

    // 3) Regression proof: v0.2 kernel
    if (f.has_avx512()) {
        std::printf("[3] Same fault injection on the OLD v0.2 AVX-512 kernel (for the changelog)\n");
        std::vector<double> va(4096), vb(4096);
        for (size_t i = 0; i < 4096; ++i) {
            uint64_t s = mix64(0x1337CAFE0000ULL + i);
            va[i] = 0.5 + static_cast<double>(s & 0xFFF) / 4096.0;
            vb[i] = 0.5 + static_cast<double>((s >> 12) & 0xFFF) / 4096.0;
        }
        long long steps = 24LL * (4096 / 32);
        old_rate = detection_rate("OLD avx512 v0.2", [&] { return old_kernel_avx512_fma(va.data(), vb.data(), 4096, 24, 42); }, steps, bits, nb);
    }

    // 4) Throughput (FMA lane-ops per ns on this core)
    if (f.has_avx512()) {
        std::printf("[4] AVX-512 FMA throughput on this core (higher = more current drawn per core)\n");
        auto bench = [&](auto fn, double fma_lanes_per_call) {
            volatile uint64_t sink = fn();
            auto t0 = Clock::now();
            int calls = 0;
            while (std::chrono::duration<double>(Clock::now() - t0).count() < 0.6) { sink = sink + fn(); ++calls; }
            double dt = std::chrono::duration<double>(Clock::now() - t0).count();
            return fma_lanes_per_call * calls / dt / 1e9;
        };
        std::vector<double> va(4096), vb(4096);
        for (size_t i = 0; i < 4096; ++i) { va[i] = 0.5 + (i % 97) / 300.0; vb[i] = 0.5 + (i % 89) / 300.0; }
        // old: 8 FMAs per 32-double step; new: 24 FMAs per 16-double step (8 lanes each)
        double old_g = bench([&] { return old_kernel_avx512_fma(va.data(), vb.data(), 4096, 24, 1); }, 24.0 * 128 * 8 * 8);
        double new_g = bench([&] { return kernel_avx512_fma(ws.vec_a.data(), ws.vec_b.data(), VEC_N, AVX512_REPS, 1); }, AVX512_REPS * 256.0 * 24 * 8);
        std::printf("  old v0.2 : %7.2f G FMA-lanes/s\n  new v2.0 : %7.2f G FMA-lanes/s  (x%.2f)\n", old_g, new_g, new_g / std::max(0.001, old_g));
        EXPECT(new_g > old_g * 1.5, "new kernel not substantially faster (%.2f vs %.2f)", new_g, old_g);
        std::printf("  note: absolute values depend on this test machine; Zen 5 executes 2 x 512-bit FMA/cycle.\n");
    }

    if (f.has_avx512())
        std::printf("\nSUMMARY: %s (current AVX-512 kernel detection %.1f %% vs v0.2 %.1f %%)\n", g_fail ? "FAILED" : "ALL CHECKS PASSED", new_rate, old_rate);
    else
        std::printf("\nSUMMARY: %s (AVX-512 not available on this CPU - AVX-512/AI kernels not tested here)\n", g_fail ? "FAILED" : "ALL CHECKS PASSED");
    return g_fail ? 1 : 0;
}
