// Shared interface of the GPU TSP seed solver.
#pragma once
#include <cstdint>
#include <string>
#include <vector>

struct Instance {
    int n = 0;
    std::vector<float> x, y;
};

struct Params {
    int starts = 0;          // number of independent tours (0 = auto)
    int k = 12;              // candidate-list size
    int ils = 0;             // ILS rounds per kernel launch (0 = auto)
    int seed = 1;
    double time_limit = 1.0; // wall-clock search budget, seconds
    double elapsed_offset = 0.0; // seconds spent before the search (parsing, candidates)
    bool cpu = false;
    std::string progress;    // anytime CSV path ("" = none)
};

bool load_tsp(const char *path, Instance &inst, std::string &err);
void write_tour(const char *path, const std::vector<int> &tour, long long cost);

void build_candidates(const Instance &inst, int k, std::vector<int> &cand, std::vector<int> &candd);
void nearest_tour(const Instance &inst, const std::vector<int> &cand, int start, std::vector<int> &tour);
void perturb_tour(std::vector<int> const &in, std::vector<int> &out, uint64_t &rng);
long long tour_cost(const Instance &inst, const std::vector<int> &tour);
int auto_starts(const Instance &inst);
int auto_ils(const Instance &inst, int starts);

long long solve_cpu(const Instance &inst, const std::vector<int> &cand, const std::vector<int> &candd,
                    const Params &prm, std::vector<int> &best);

#ifndef CPU_ONLY
long long solve_gpu(const Instance &inst, const std::vector<int> &cand, const std::vector<int> &candd,
                    const Params &prm, std::vector<int> &best);
#endif

#ifdef __CUDACC__
#define TSP_HD __host__ __device__
#else
#define TSP_HD
#endif

inline TSP_HD uint64_t rng_next(uint64_t &s) {
    s ^= s << 13;
    s ^= s >> 7;
    s ^= s << 17;
    return s;
}
