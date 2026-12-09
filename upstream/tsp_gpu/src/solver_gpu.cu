// CUDA backend: one block owns one complete tour.  Each block runs 2-opt + Or-opt to a
// local optimum with candidate lists, keeps its best tour, and escapes with a double
// bridge.  Blocks are independent, so no move ever touches another block's tour.
#include "tsp.h"

#ifndef CPU_ONLY
#ifdef TSP_EMU
#include "emu_cuda.h"      // single-thread CPU emulation of the CUDA built-ins (tests/emu_test.cpp)
#else
#include <cuda_runtime.h>
#endif

#include <algorithm>
#include <chrono>
#include <climits>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <vector>

#define BLOCK 256

namespace {

__device__ inline int dr(float2 a, float2 b) {
    // Double precision matches the independent TSPLIB verifier (math.hypot + floor(d+0.5)).
    // Float sqrt could round a few distances differently near a .5 boundary.
    double dx = (double)a.x - (double)b.x, dy = (double)a.y - (double)b.y;
    return (int)(sqrt(dx * dx + dy * dy) + 0.5);
}

__device__ __forceinline__ unsigned long long gtimer() {
    unsigned long long t;
    asm volatile("mov.u64 %0, %%globaltimer;" : "=l"(t));
    return t;
}

__device__ bool check_pos(const int *t, const int *pos, int n, int *err, int code, int bid, int tid) {
    __shared__ int bad[1], bi[1], bc[1], bp[1];
    if (tid == 0) { bad[0] = 0; bi[0] = -1; }
    __syncthreads();
    for (int i = tid; i < n; i += blockDim.x) {
        int c = *((volatile int *) &t[i]);
        int pc = (c >= 0 && c < n) ? *((volatile int *) &pos[c]) : -1;
        if (c < 0 || c >= n || pc != i) {
            bad[0] = 1;
            if (bi[0] < 0) {
                bi[0] = i;
                bc[0] = c;
                bp[0] = pc;
            }
        }
    }
    __syncthreads();
    __threadfence_block();
    if (*((volatile int *) &bad[0])) {
        if (tid == 0) {
            *err = code * 100000 + bid;
            printf("check_pos code=%d bid=%d i=%d city=%d pos_of_city=%d\n", code, bid, bi[0], bc[0], bp[0]);
        }
        return true;
    }
    return false;
}

__device__ void rev(int *t, int *pos, int l, int r, int tid, int debug, int bid) {
    int len = r - l + 1;
    // Parallel reversal through a per-block staging buffer.  The earlier in-place parallel
    // version swapped overlapping pairs from different warps and produced nondeterministic
    // tour corruption at high start counts (the block-wide barrier inside rev did not make
    // the interleaved pos writes safe under optimisation).  Copying the segment to shared
    // memory, reversing there, and writing each output position exactly once removes the
    // overlap; the serial fallback keeps n > 1024 correct.
    __shared__ int revbuf[1024];
    if (len <= 1024) {
        for (int i = tid; i < len; i += blockDim.x) revbuf[i] = t[l + i];
        __syncthreads();
        for (int i = tid; i < len; i += blockDim.x) {
            int c = revbuf[len - 1 - i];
            t[l + i] = c;
            pos[c] = l + i;
        }
        __syncthreads();
    } else if (tid == 0) {
        for (int i = 0; i < len / 2; i++) {
            int a = l + i, b = r - i;
            int ta = t[a], tb = t[b];
            t[a] = tb;
            t[b] = ta;
            pos[tb] = a;
            pos[ta] = b;
        }
    }
    if (debug) {
        for (int i = tid; i < len; i += blockDim.x) {
            int c = *((volatile int *) &t[l + i]);
            if (*((volatile int *) &pos[c]) != l + i)
                printf("rev bad bid=%d l=%d r=%d len=%d i=%d city=%d pos=%d\n",
                       bid, l, r, len, i, c, pos[c]);
        }
    }
    __syncthreads();
}

__device__ void rot_left(int *t, int *pos, int l, int r, int len, int tid, int debug, int bid) {
    if (len <= 0 || len >= r - l + 1) return;
    int a = l + len - 1;
    rev(t, pos, l, a, tid, debug, bid);
    rev(t, pos, a + 1, r, tid, debug, bid);
    rev(t, pos, l, r, tid, debug, bid);
}

__device__ bool two_opt_step(const float2 *xy, const int *cand, const int *candd, int n, int k,
                             int *t, int *pos, float *sg, int *si, int *sc, int tid,
                             int *err, int bid, int debug) {
    float bg = 0.f;
    int ba = -1, bc = -1;
    for (int a = tid; a < n; a += blockDim.x) {
        int b = t[(pos[a] + 1) % n];
        int base = a * k;
        for (int q = 0; q < k; q++) {
            int c = cand[base + q];
            if (c == a || c == b) continue;
            int d = t[(pos[c] + 1) % n];
            if (d == a) continue;
            int gain = dr(xy[a], xy[b]) + dr(xy[c], xy[d]) - candd[base + q] - dr(xy[b], xy[d]);
            if ((float)gain > bg) {
                bg = (float)gain;
                ba = a;
                bc = c;
            }
        }
    }
    sg[tid] = bg;
    si[tid] = ba;
    sc[tid] = bc;
    __syncthreads();
    for (int off = blockDim.x / 2; off > 0; off >>= 1) {
        if (tid < off && sg[tid + off] > sg[tid]) {
            sg[tid] = sg[tid + off];
            si[tid] = si[tid + off];
            sc[tid] = sc[tid + off];
        }
        __syncthreads();
    }
    __threadfence_block();
    bool moved = *((volatile float *) &sg[0]) > 0.f;
    if (moved) {
        int a = *((volatile int *) &si[0]), c = *((volatile int *) &sc[0]);
        if (pos[a] > pos[c]) { int tmp = a; a = c; c = tmp; }
        int b = t[(pos[a] + 1) % n];
        if (b != c) rev(t, pos, (pos[a] + 1) % n, pos[c], tid, debug, bid);
        if (debug && check_pos(t, pos, n, err, 1, bid, tid)) return false;
    }
    __syncthreads();
    return moved;
}

__device__ bool or_opt_step(const float2 *xy, const int *cand, int n, int k,
                            int *t, int *pos, float *sg, int *si, int *sc, int *sl, int tid,
                            int *err, int bid, int debug) {
    float bg = 0.f;
    int bs = -1, bc = -1, bL = 0;
    for (int s = tid; s < n; s += blockDim.x) {
        int cs = t[s];
        int p = t[(s + n - 1) % n];
        int base = cs * k;
        for (int L = 1; L <= 3 && s + L <= n; L++) {
            int e = s + L - 1;
            int ce = t[e];
            int q = t[(e + 1) % n];
            for (int z = 0; z < k; z++) {
                int c = cand[base + z];
                int pc = pos[c];
                if (pc >= s && pc <= e) continue;
                if (c == p) continue;
                int tt = t[(pc + 1) % n];
                if (tt == cs) continue;
                int gi = dr(xy[p], xy[cs]) + dr(xy[ce], xy[q]) + dr(xy[c], xy[tt])
                         - dr(xy[p], xy[q]) - dr(xy[c], xy[cs]) - dr(xy[ce], xy[tt]);
                if ((float)gi > bg) {
                    bg = (float)gi;
                    bs = s;
                    bc = c;
                    bL = L;
                }
            }
        }
    }
    sg[tid] = bg;
    si[tid] = bs;
    sc[tid] = bc;
    sl[tid] = bL;
    __syncthreads();
    for (int off = blockDim.x / 2; off > 0; off >>= 1) {
        if (tid < off && sg[tid + off] > sg[tid]) {
            sg[tid] = sg[tid + off];
            si[tid] = si[tid + off];
            sc[tid] = sc[tid + off];
            sl[tid] = sl[tid + off];
        }
        __syncthreads();
    }
    __threadfence_block();
    bool moved = *((volatile float *) &sg[0]) > 0.f;
    if (moved) {
        int s = *((volatile int *) &si[0]), c = *((volatile int *) &sc[0]), L = *((volatile int *) &sl[0]);
        int e = s + L - 1;
        int pc = pos[c];
        if (debug && tid == 0) printf("oropt bid=%d n=%d s=%d c=%d L=%d e=%d pc=%d branch=%d\n",
                                      bid, n, s, c, L, e, pc, pc > e ? 1 : 2);
        if (pc > e) rot_left(t, pos, s, pc, L, tid, debug, bid);
        else rot_left(t, pos, pc + 1, e, s - pc - 1, tid, debug, bid);
        if (debug && check_pos(t, pos, n, err, 2, bid, tid)) return false;
    }
    __syncthreads();
    return moved;
}

__device__ unsigned long long tour_cost_dev(const float2 *xy, const int *t, int n,
                                            unsigned long long *sc, int tid) {
    unsigned long long c = 0;
    for (int i = tid; i < n; i += blockDim.x) c += (unsigned long long)dr(xy[t[i]], xy[t[(i + 1) % n]]);
    sc[tid] = c;
    __syncthreads();
    for (int off = blockDim.x / 2; off > 0; off >>= 1) {
        if (tid < off) sc[tid] += sc[tid + off];
        __syncthreads();
    }
    __threadfence_block();
    unsigned long long r = *((volatile unsigned long long *) &sc[0]);
    __syncthreads();
    return r;
}

__device__ void perturb(int *t, int *pos, int n, uint64_t &rng, int *cuts, int tid,
                        int *err, int bid, int debug) {
    if (tid == 0) {
        for (int tries = 0; tries < 8; tries++) {
            int c1 = 1 + (int)(rng_next(rng) % (uint64_t)(n - 3));
            int c2 = c1 + 1 + (int)(rng_next(rng) % (uint64_t)(n - c1 - 2));
            int c3 = c2 + 1 + (int)(rng_next(rng) % (uint64_t)(n - c2 - 1));
            if (c1 < c2 && c2 < c3 && c3 < n) {
                cuts[0] = c1;
                cuts[1] = c2;
                cuts[2] = c3;
                break;
            }
        }
    }
    __syncthreads();
    __threadfence_block();
    int c1 = *((volatile int *) &cuts[0]), c2 = *((volatile int *) &cuts[1]), c3 = *((volatile int *) &cuts[2]);
    if (debug && check_pos(t, pos, n, err, 30, bid, tid)) return;
    if (c1 >= 1 && c2 > c1 && c3 > c2 && c3 < n) {
        if (debug && tid == 0) printf("perturb bid=%d cuts=%d,%d,%d n=%d\n", bid, c1, c2, c3, n);
        rot_left(t, pos, c1, c3 - 1, c2 - c1, tid, debug, bid);
        if (debug) check_pos(t, pos, n, err, 3, bid, tid);
    }
    __syncthreads();
}

__device__ void update_best(const int *t, int *besttour, unsigned long long *bestcost,
                            unsigned long long cost, int n, int bid, int *flag, int tid) {
    if (tid == 0) {
        if (cost < bestcost[bid]) {
            bestcost[bid] = cost;
            flag[0] = 1;
        } else {
            flag[0] = 0;
        }
    }
    __syncthreads();
    __threadfence_block();
    if (*((volatile int *) &flag[0])) {
        int *dst = besttour + (size_t)bid * n;
        for (int i = tid; i < n; i += blockDim.x) dst[i] = t[i];
    }
    __syncthreads();
}

__global__ void read_timer(unsigned long long *out) {
    if (blockIdx.x == 0 && threadIdx.x == 0) *out = gtimer();
}

__global__ void ils_kernel(const float2 *xy, const int *cand, const int *candd, int n, int k,
                           int *tour, int *pos, int *besttour, unsigned long long *bestcost,
                           int rounds, int max_iters, uint64_t seed, unsigned long long deadline,
                           int *err, int debug) {
    int bid = blockIdx.x;
    int tid = threadIdx.x;
    int *t = tour + (size_t)bid * n;
    int *p = pos + (size_t)bid * n;
    __shared__ float sg[BLOCK];
    __shared__ int si[BLOCK], sc[BLOCK], sl[BLOCK];
    __shared__ unsigned long long ssum[BLOCK];
    __shared__ int cuts[3];
    __shared__ int flag[1];
    __shared__ int stop[1];
    cuts[0] = cuts[1] = cuts[2] = -1;
    uint64_t rng = seed ^ ((uint64_t)(bid + 1) * 0x9E3779B97F4A7C15ULL);

    for (int i = tid; i < n; i += blockDim.x) p[t[i]] = i;
    __syncthreads();

    for (int r = 0; r < rounds; r++) {
        if (debug && check_pos(t, p, n, err, 50, bid, tid)) break;
        if (tid == 0) stop[0] = gtimer() >= deadline;
        __syncthreads();
        __threadfence_block();
        if (*((volatile int *) &stop[0])) break;
        for (int it = 0; it < max_iters; it++) {
            if (tid == 0) stop[0] = gtimer() >= deadline;
            __syncthreads();
            __threadfence_block();
            if (*((volatile int *) &stop[0])) break;
            bool m1 = two_opt_step(xy, cand, candd, n, k, t, p, sg, si, sc, tid, err, bid, debug);
            if (debug && check_pos(t, p, n, err, 46, bid, tid)) break;
            if (m1) continue;
            bool m2 = or_opt_step(xy, cand, n, k, t, p, sg, si, sc, sl, tid, err, bid, debug);
            if (debug && check_pos(t, p, n, err, 47, bid, tid)) break;
            if (m2) continue;
            break;
        }
        if (debug && check_pos(t, p, n, err, 45, bid, tid)) break;
        unsigned long long cost = tour_cost_dev(xy, t, n, ssum, tid);
        if (debug && check_pos(t, p, n, err, 40, bid, tid)) break;
        update_best(t, besttour, bestcost, cost, n, bid, flag, tid);
        if (debug && check_pos(t, p, n, err, 41, bid, tid)) break;
        perturb(t, p, n, rng, cuts, tid, err, bid, debug);
    }
}


#ifndef TSP_EMU
static bool valid_permutation(const std::vector<int> &t, int n) {
    if ((int)t.size() != n) return false;
    std::vector<char> seen(n, 0);
    for (int c : t) {
        if (c < 0 || c >= n || seen[c]) return false;
        seen[c] = 1;
    }
    return true;
}

static bool check_device_state(const int *d_tour, const int *d_pos, int starts, int n) {
    std::vector<int> t((size_t)starts * n), p((size_t)starts * n);
    if (cudaMemcpy(t.data(), d_tour, sizeof(int) * t.size(), cudaMemcpyDeviceToHost) != cudaSuccess ||
        cudaMemcpy(p.data(), d_pos, sizeof(int) * p.size(), cudaMemcpyDeviceToHost) != cudaSuccess) {
        std::fprintf(stderr, "check_state: copy failed: %s\n", cudaGetErrorString(cudaGetLastError()));
        return false;
    }
    for (int b = 0; b < starts; b++) {
        std::vector<char> seen(n, 0);
        for (int i = 0; i < n; i++) {
            int c = t[(size_t)b * n + i];
            if (c < 0 || c >= n || seen[c] || p[(size_t)b * n + c] != i) {
                std::fprintf(stderr, "invalid tour state: block=%d pos=%d city=%d seen=%d pos_of_city=%d\n",
                             b, i, c, (c >= 0 && c < n) ? (int)seen[c] : -1,
                             (c >= 0 && c < n) ? p[(size_t)b * n + c] : -1);
                return false;
            }
            seen[c] = 1;
        }
    }
    return true;
}
#endif

#ifndef TSP_EMU
double now_s() {
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}
#endif

} // namespace

#ifndef TSP_EMU
long long solve_gpu(const Instance &inst, const std::vector<int> &cand, const std::vector<int> &candd,
                    const Params &prm, std::vector<int> &best) {
    double t0 = now_s();   // the budget includes host setup, transfers and output
    bool failed = false;
    int n = inst.n;
    cudaDeviceProp prop;
    if (cudaGetDeviceProperties(&prop, 0) == cudaSuccess) {
        std::fprintf(stderr, "gpu=%s cc=%d.%d mem=%.1fGB visible=%s\n", prop.name, prop.major, prop.minor,
                     prop.totalGlobalMem / 1073741824.0, std::getenv("CUDA_VISIBLE_DEVICES") ?: "-");
    }
    int starts = prm.starts > 0 ? prm.starts : auto_starts(inst);
    int k = (int)cand.size() / std::max(1, n);
    int rounds = prm.ils > 0 ? prm.ils : auto_ils(inst, starts);
    int max_iters = std::max(100, std::min(20000, 2000000 / std::max(1, n)));

    std::vector<float2> hxy(n);
    for (int i = 0; i < n; i++) hxy[i] = make_float2(inst.x[i], inst.y[i]);

    // initial tours: one nearest-neighbour tour, the others random double-bridge variants
    std::vector<int> base;
    uint64_t rng = (uint64_t)prm.seed * 0x2545F4914F6CDD1DULL + 987654321ULL;
    nearest_tour(inst, cand, (int)(rng % (uint64_t)n), base);
    std::vector<int> tours((size_t)starts * n);
    std::vector<int> tmp;
    for (int s = 0; s < starts; s++) {
        tmp = base;
        for (int j = 0; j < 2 + (s % 5); j++) perturb_tour(tmp, tmp, rng);
        std::copy(tmp.begin(), tmp.end(), tours.begin() + (size_t)s * n);
    }

    float2 *d_xy = nullptr;
    int *d_cand = nullptr, *d_candd = nullptr, *d_tour = nullptr, *d_pos = nullptr, *d_best = nullptr;
    unsigned long long *d_bestcost = nullptr, *d_now = nullptr;
    int *d_err = nullptr;
    cudaError_t e = cudaSuccess;
    e = cudaMalloc(&d_xy, sizeof(float2) * n);
    if (e != cudaSuccess) { std::fprintf(stderr, "cudaMalloc coords: %s\n", cudaGetErrorString(e)); return -1; }
    e = cudaMalloc(&d_cand, sizeof(int) * cand.size());
    if (e == cudaSuccess) e = cudaMalloc(&d_candd, sizeof(int) * candd.size());
    if (e == cudaSuccess) e = cudaMalloc(&d_tour, sizeof(int) * tours.size());
    if (e == cudaSuccess) e = cudaMalloc(&d_pos, sizeof(int) * tours.size());
    if (e == cudaSuccess) e = cudaMalloc(&d_best, sizeof(int) * tours.size());
    if (e == cudaSuccess) e = cudaMalloc(&d_bestcost, sizeof(unsigned long long) * starts);
    if (e == cudaSuccess) e = cudaMalloc(&d_now, sizeof(unsigned long long));
    if (e == cudaSuccess) e = cudaMalloc(&d_err, sizeof(int));
    if (e != cudaSuccess) {
        std::fprintf(stderr, "cudaMalloc: %s\n", cudaGetErrorString(e));
        cudaFree(d_xy); cudaFree(d_cand); cudaFree(d_candd); cudaFree(d_tour); cudaFree(d_pos);
        cudaFree(d_best); cudaFree(d_bestcost); cudaFree(d_now); cudaFree(d_err);
        return -1;
    }
    cudaMemcpy(d_xy, hxy.data(), sizeof(float2) * n, cudaMemcpyHostToDevice);
    cudaMemcpy(d_cand, cand.data(), sizeof(int) * cand.size(), cudaMemcpyHostToDevice);
    cudaMemcpy(d_candd, candd.data(), sizeof(int) * candd.size(), cudaMemcpyHostToDevice);
    cudaMemcpy(d_tour, tours.data(), sizeof(int) * tours.size(), cudaMemcpyHostToDevice);
    cudaMemset(d_bestcost, 0xFF, sizeof(unsigned long long) * starts);
    cudaError_t ce = cudaGetLastError();
    if (ce != cudaSuccess) {
        std::fprintf(stderr, "CUDA setup copy failed: %s\n", cudaGetErrorString(ce));
        cudaFree(d_xy); cudaFree(d_cand); cudaFree(d_candd); cudaFree(d_tour); cudaFree(d_pos);
        cudaFree(d_best); cudaFree(d_bestcost); cudaFree(d_now); cudaFree(d_err);
        return -1;
    }

    std::ofstream prog;
    if (!prm.progress.empty()) prog.open(prm.progress, std::ios::trunc);

    long long best_cost = LLONG_MAX;
    std::vector<unsigned long long> hcost(starts);
    std::vector<int> hbest(n);
    double next_prog = 0.0;
    int launch = 0;
    const bool check = std::getenv("TSP_GPU_CHECK") != nullptr;
    while (true) {
        double el = now_s() - t0;
        double remaining = prm.time_limit - el;
        if (remaining <= 0.0) break;
        // One round per launch: the host can then write a progress point at least every slice,
        // and the device-side deadline stops a long local search at the slice boundary.
        double slice = std::min(0.5, remaining);
        unsigned long long slice_ns = (unsigned long long)(slice * 1e9);
        uint64_t lseed = (uint64_t)prm.seed + (uint64_t)launch * 0x9E3779B97F4A7C15ULL;
        (void)rounds;
        read_timer<<<1, 1>>>(d_now);
        unsigned long long gpu_now = 0;
        e = cudaMemcpy(&gpu_now, d_now, sizeof(gpu_now), cudaMemcpyDeviceToHost);
        if (e != cudaSuccess) {
            std::fprintf(stderr, "GPU timer: %s\n", cudaGetErrorString(e));
            failed = true;
            break;
        }
        unsigned long long deadline = gpu_now + slice_ns;
        int debug = std::getenv("TSP_GPU_TRACE") != nullptr;
        ils_kernel<<<starts, BLOCK>>>(d_xy, d_cand, d_candd, n, k, d_tour, d_pos, d_best, d_bestcost,
                                      1, max_iters, lseed, deadline, d_err, debug);
        launch++;
        e = cudaDeviceSynchronize();
        if (e != cudaSuccess) {
            std::fprintf(stderr, "kernel: %s\n", cudaGetErrorString(e));
            failed = true;
            break;
        }
        int herr = 0;
        e = cudaMemcpy(&herr, d_err, sizeof(int), cudaMemcpyDeviceToHost);
        if (e == cudaSuccess && herr) {
            std::fprintf(stderr, "move corrupted the tour: code=%d block=%d\n", herr / 100000, herr % 100000);
            failed = true;
            break;
        }
        if (check && !check_device_state(d_tour, d_pos, starts, n)) {
            failed = true;
            break;
        }
        e = cudaMemcpy(hcost.data(), d_bestcost, sizeof(unsigned long long) * starts, cudaMemcpyDeviceToHost);
        if (e != cudaSuccess) {
            std::fprintf(stderr, "bestcost copy: %s\n", cudaGetErrorString(e));
            failed = true;
            break;
        }
        int bi = -1;
        unsigned long long bc = ULLONG_MAX;
        for (int s = 0; s < starts; s++) {
            if (hcost[s] < bc) { bc = hcost[s]; bi = s; }
        }
        if (bi >= 0 && (long long)bc < best_cost) {
            best_cost = (long long)bc;
            e = cudaMemcpy(hbest.data(), d_best + (size_t)bi * n, sizeof(int) * n, cudaMemcpyDeviceToHost);
            if (e != cudaSuccess) {
                std::fprintf(stderr, "best tour copy: %s\n", cudaGetErrorString(e));
                failed = true;
                break;
            }
        }
        el = now_s() - t0;
        if (prog && el >= next_prog && bi >= 0) {
            prog << (prm.elapsed_offset + el) << ";" << best_cost << ";" << best_cost << "\n";
            prog.flush();
            next_prog = el + 0.25;
        }
    }
    if (prog) {
        double el = now_s() - t0;
        if (best_cost != LLONG_MAX)
            prog << (prm.elapsed_offset + el) << ";" << best_cost << ";" << best_cost << "\n";
        prog.close();
    }
    cudaFree(d_xy); cudaFree(d_cand); cudaFree(d_candd); cudaFree(d_tour); cudaFree(d_pos);
    cudaFree(d_best); cudaFree(d_bestcost); cudaFree(d_now); cudaFree(d_err);
    if (failed) return -1;
    if (best_cost == LLONG_MAX || !valid_permutation(hbest, n)) {
        if (best_cost != LLONG_MAX)
            std::fprintf(stderr, "invalid best tour; falling back to the initial tour\n");
        best = base;
        best_cost = tour_cost(inst, best);
    } else {
        best = hbest;
    }
    return best_cost;
}
#endif // TSP_EMU

#endif // CPU_ONLY
