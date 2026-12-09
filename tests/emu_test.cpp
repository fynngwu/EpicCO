// Run the real device functions of solver_gpu.cu on the CPU, one logical thread per
// block (blockDim.x = 1, so barriers are safe no-ops).  This is a correctness test of
// the CUDA code path, not a performance measurement.
#include <climits>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "solver_gpu.cu"

static bool read_tsp(const char *path, int &n, std::vector<float2> &xy) {
    std::ifstream f(path);
    if (!f) return false;
    std::string line;
    bool coords = false;
    std::vector<std::pair<float, float>> pts;
    while (std::getline(f, line)) {
        if (line.empty()) continue;
        std::string u = line;
        for (auto &c : u) c = (char)toupper((unsigned char)c);
        if (u.rfind("EOF", 0) == 0) break;
        if (u.rfind("NODE_COORD_SECTION", 0) == 0) { coords = true; continue; }
        if (!coords) {
            auto p = line.find(':');
            if (p != std::string::npos) {
                std::string key = line.substr(0, p);
                for (auto &c : key) c = (char)toupper((unsigned char)c);
                if (key.find("DIMENSION") != std::string::npos) n = std::atoi(line.c_str() + p + 1);
            }
            continue;
        }
        std::istringstream ss(line);
        int id; float x, y;
        if (ss >> id >> x >> y) pts.push_back({x, y});
    }
    if (n <= 0 || (int)pts.size() != n) return false;
    xy.resize(n);
    for (int i = 0; i < n; i++) xy[i] = make_float2(pts[i].first, pts[i].second);
    return true;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        std::fprintf(stderr, "usage: emu_test instance.tsp out.tour [rounds] [starts]\n");
        return 2;
    }
    int n = 0;
    std::vector<float2> xy;
    if (!read_tsp(argv[1], n, xy)) { std::fprintf(stderr, "bad instance\n"); return 2; }
    int rounds = argc > 3 ? std::atoi(argv[3]) : 20;
    int starts = argc > 4 ? std::atoi(argv[4]) : 8;
    int k = std::min(10, n - 1);

    std::vector<int> cand((size_t)n * k), candd((size_t)n * k);
    for (int i = 0; i < n; i++) {
        std::vector<std::pair<float, int>> row;
        for (int j = 0; j < n; j++) if (j != i) {
            float dx = xy[i].x - xy[j].x, dy = xy[i].y - xy[j].y;
            row.push_back({dx * dx + dy * dy, j});
        }
        std::partial_sort(row.begin(), row.begin() + k, row.end());
        for (int q = 0; q < k; q++) {
            cand[(size_t)i * k + q] = row[q].second;
            candd[(size_t)i * k + q] = (int)(std::sqrt(row[q].first) + 0.5f);
        }
    }

    blockDim.x = 1;
    threadIdx.x = 0;
    std::vector<int> global_best;
    long long global_cost = LLONG_MAX;
    for (int s = 0; s < starts; s++) {
        std::vector<int> tour(n), pos(n), best(n);
        for (int i = 0; i < n; i++) tour[i] = i;
        // a deterministic non-trivial start: reverse a suffix
        if (n > 4) std::reverse(tour.begin() + 1, tour.begin() + n / 2 + 1);
        for (int i = 0; i < n; i++) pos[tour[i]] = i;
        std::vector<unsigned long long> bestcost(1, ULLONG_MAX);
        blockIdx.x = 0;
        ils_kernel(xy.data(), cand.data(), candd.data(), n, k, tour.data(), pos.data(), best.data(),
                   bestcost.data(), rounds, 20000, (uint64_t)(12345 + s));
        long long c = 0;
        for (int i = 0; i < n; i++) {
            int a = best[i], b = best[(i + 1) % n];
            c += (int)(std::sqrt((xy[a].x - xy[b].x) * (xy[a].x - xy[b].x) +
                                 (xy[a].y - xy[b].y) * (xy[a].y - xy[b].y)) + 0.5f);
        }
        if (c < global_cost) { global_cost = c; global_best = best; }
    }
    FILE *f = std::fopen(argv[2], "w");
    if (!f) return 2;
    std::fprintf(f, "TYPE : TOUR\nDIMENSION : %d\nTOUR_SECTION\n", n);
    for (int c : global_best) std::fprintf(f, "%d\n", c + 1);
    std::fprintf(f, "-1\nEOF\nCost %lld\n", global_cost);
    std::fclose(f);
    std::printf("emu n=%d cost=%lld (backend: CPU emulation of the CUDA kernels)\n", n, global_cost);
    return 0;
}
