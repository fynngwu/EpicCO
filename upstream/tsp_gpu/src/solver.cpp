// Host side of the TSP seed solver: TSPLIB reader, candidate lists, initial tours,
// the single-threaded CPU reference search, and the command-line front end.
#include "tsp.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <numeric>
#include <sstream>

namespace {

inline int dround(double dx, double dy) {
    return (int)(std::sqrt(dx * dx + dy * dy) + 0.5);
}

struct Timer {
    std::chrono::steady_clock::time_point t0 = std::chrono::steady_clock::now();
    double elapsed() const {
        return std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    }
};

// ── tour primitives (index = position in tour) ─────────────────────────────────
inline int succ_pos(int p, int n) { return p + 1 == n ? 0 : p + 1; }
inline int pred_pos(int p, int n) { return p == 0 ? n - 1 : p - 1; }

void reverse_range(std::vector<int> &t, std::vector<int> &pos, int l, int r) {
    if (l == r) return;
    int len = (r - l + t.size()) % t.size() + 1;
    for (int i = 0; i < len / 2; i++) {
        int a = (l + i) % t.size(), b = (r - i + t.size()) % t.size();
        std::swap(t[a], t[b]);
        pos[t[a]] = a;
        pos[t[b]] = b;
    }
}

void rotate_left(std::vector<int> &t, std::vector<int> &pos, int l, int r, int len) {
    int n = (int)t.size();
    if (len <= 0 || len >= (r - l + n) % n + 1) return;
    int a = (l + len - 1) % n;
    reverse_range(t, pos, l, a);
    reverse_range(t, pos, (a + 1) % n, r);
    reverse_range(t, pos, l, r);
}

long long cost_of(const Instance &I, const std::vector<int> &t) {
    long long c = 0;
    int n = I.n;
    for (int i = 0; i < n; i++) c += dround(I.x[t[i]] - I.x[t[(i + 1) % n]], I.y[t[i]] - I.y[t[(i + 1) % n]]);
    return c;
}

struct Search {
    const Instance &I;
    const std::vector<int> &cand;
    const std::vector<int> &candd;
    int n, k;
    std::vector<int> t, pos;
    uint64_t rng;
    Timer timer;
    double deadline;

    Search(const Instance &inst, const std::vector<int> &c, const std::vector<int> &cd, double secs, uint64_t seed)
        : I(inst), cand(c), candd(cd), n(inst.n), k((int)c.size() / std::max(1, inst.n)),
          t(inst.n), pos(inst.n), rng(seed), deadline(secs) {}

    inline int D(int a, int b) const {
        return dround(I.x[a] - I.x[b], I.y[a] - I.y[b]);
    }
    inline int S(int city) const { return t[succ_pos(pos[city], n)]; }
    inline int P(int city) const { return t[pred_pos(pos[city], n)]; }

    bool out_of_time() const { return timer.elapsed() >= deadline; }

    // best-improvement 2-opt with candidate lists; returns true when a move was applied
    bool two_opt_step() {
        int bg = 0, ba = -1, bc = -1;
        for (int a = 0; a < n && !out_of_time(); a++) {
            int b = S(a);
            const int *cs = &cand[(size_t)a * k];
            const int *ds = &candd[(size_t)a * k];
            for (int q = 0; q < k; q++) {
                int c = cs[q];
                if (c == a || c == b) continue;
                int d = S(c);
                if (d == a) continue; // c == P(a), no-op
                int gain = D(a, b) + D(c, d) - ds[q] - D(b, d);
                if (gain > bg) { bg = gain; ba = a; bc = c; }
            }
        }
        if (bg <= 0) return false;
        if (pos[ba] > pos[bc]) std::swap(ba, bc);
        int b = S(ba), c = bc, d = S(c);
        (void)d;
        int l = pos[b], r = pos[c];
        reverse_range(t, pos, l, r);
        return true;
    }

    // best-improvement Or-opt (segments of 1..3 cities)
    bool or_opt_step() {
        int bg = 0, bs = -1, bc = -1, bL = 0;
        for (int s = 0; s < n && !out_of_time(); s++) {
            int cs = t[s];
            int p = t[pred_pos(s, n)];
            const int *cands = &cand[(size_t)cs * k];
            for (int L = 1; L <= 3 && s + L <= n; L++) {
                int e = s + L - 1;
                int ce = t[e];
                int q = t[succ_pos(e, n)];
                for (int z = 0; z < k; z++) {
                    int c = cands[z];
                    int pc = pos[c];
                    if (pc >= s && pc <= e) continue;
                    if (c == p) continue;
                    int tt = t[succ_pos(pc, n)];
                    if (tt == cs) continue;
                    int gain = D(p, cs) + D(ce, q) + D(c, tt) - D(p, q) - D(c, cs) - D(ce, tt);
                    if (gain > bg) { bg = gain; bs = s; bc = c; bL = L; }
                }
            }
        }
        if (bg <= 0) return false;
        int e = bs + bL - 1;
        int pc = pos[bc];
        if (pc > e) rotate_left(t, pos, bs, pc, bL);
        else rotate_left(t, pos, pc + 1, e, bs - pc - 1);
        return true;
    }

    void local_search() {
        while (!out_of_time()) {
            if (two_opt_step()) continue;
            if (or_opt_step()) continue;
            break;
        }
    }

    void double_bridge() {
        if (n < 8) return;
        for (int tries = 0; tries < 8; tries++) {
            int c1 = 1 + (int)(rng_next(rng) % (uint64_t)(n - 3));
            int c2 = c1 + 1 + (int)(rng_next(rng) % (uint64_t)(n - c1 - 2));
            int c3 = c2 + 1 + (int)(rng_next(rng) % (uint64_t)(n - c2 - 1));
            if (c1 < c2 && c2 < c3 && c3 < n) {
                rotate_left(t, pos, c1, c3 - 1, c2 - c1);
                return;
            }
        }
    }
};

} // namespace

int dround_public(float dx, float dy) { return dround(dx, dy); }

bool load_tsp(const char *path, Instance &inst, std::string &err) {
    std::ifstream f(path);
    if (!f) { err = "cannot open instance"; return false; }
    std::string line;
    int dim = -1;
    std::string ewt = "EUC_2D";
    bool coords = false;
    std::vector<std::pair<float, float>> pts;
    bool explicit_w = false;
    std::vector<float> mat;
    while (std::getline(f, line)) {
        if (line.empty()) continue;
        std::string u = line;
        for (auto &ch : u) ch = (char)toupper((unsigned char)ch);
        if (u.rfind("EOF", 0) == 0) break;
        if (u.rfind("NODE_COORD_SECTION", 0) == 0) { coords = true; continue; }
        if (u.rfind("EDGE_WEIGHT_SECTION", 0) == 0) { explicit_w = true; continue; }
        if (!coords && !explicit_w) {
            auto p = line.find(':');
            if (p != std::string::npos) {
                std::string key = line.substr(0, p);
                for (auto &ch : key) ch = (char)toupper((unsigned char)ch);
                std::string val = line.substr(p + 1);
                val.erase(0, val.find_first_not_of(" \t"));
                if (key.find("DIMENSION") != std::string::npos) dim = std::atoi(val.c_str());
                else if (key.find("EDGE_WEIGHT_TYPE") != std::string::npos) ewt = val;
            }
            continue;
        }
        std::istringstream ss(line);
        if (coords) {
            int id; float x, y;
            if (ss >> id >> x >> y) pts.push_back({x, y});
        } else if (explicit_w) {
            float v;
            while (ss >> v) mat.push_back(v);
        }
    }
    if (dim <= 0) { err = "no DIMENSION"; return false; }
    if (explicit_w && (int)mat.size() >= dim * dim) {
        // full explicit matrix: keep coordinates empty and let the caller use it?
        // The seed search needs coordinates; explicit matrices are not part of the dev set.
        err = "explicit EDGE_WEIGHT_SECTION is not supported by the TSP seed solver";
        return false;
    }
    if ((int)pts.size() != dim) { err = "coordinate count != DIMENSION"; return false; }
    if (ewt.find("EUC_2D") == std::string::npos) {
        err = "unsupported EDGE_WEIGHT_TYPE " + ewt + " (this seed implements EUC_2D)";
        return false;
    }
    inst.n = dim;
    inst.x.resize(dim);
    inst.y.resize(dim);
    for (int i = 0; i < dim; i++) { inst.x[i] = pts[i].first; inst.y[i] = pts[i].second; }
    return true;
}

void write_tour(const char *path, const std::vector<int> &tour, long long cost) {
    FILE *f = std::fopen(path, "w");
    if (!f) return;
    std::fprintf(f, "NAME : solution\nTYPE : TOUR\nDIMENSION : %zu\nTOUR_SECTION\n", tour.size());
    for (size_t i = 0; i < tour.size(); i++) {
        std::fprintf(f, "%d\n", tour[i] + 1);
    }
    std::fprintf(f, "-1\nEOF\nCost %lld\n", cost);
    std::fclose(f);
}

void build_candidates(const Instance &inst, int k, std::vector<int> &cand, std::vector<int> &candd) {
    int n = inst.n;
    k = std::min(k, n - 1);
    cand.assign((size_t)n * k, 0);
    candd.assign((size_t)n * k, 0);
    if (n <= 4000) {
        std::vector<std::pair<float, int>> row(n);
        for (int i = 0; i < n; i++) {
            for (int j = 0; j < n; j++) {
                float dx = inst.x[i] - inst.x[j], dy = inst.y[i] - inst.y[j];
                row[j] = {dx * dx + dy * dy, j};
            }
            std::partial_sort(row.begin(), row.begin() + k + 1, row.end());
            int w = 0;
            for (int j = 0; j < n && w < k; j++) {
                if (row[j].second == i) continue;
                int jj = row[j].second;
                cand[(size_t)i * k + w] = jj;
                candd[(size_t)i * k + w] = dround(inst.x[i] - inst.x[jj], inst.y[i] - inst.y[jj]);
                w++;
            }
        }
        return;
    }
    // grid-based k-nearest-neighbour for large n
    float minx = inst.x[0], maxx = minx, miny = inst.y[0], maxy = miny;
    for (int i = 1; i < n; i++) {
        minx = std::min(minx, inst.x[i]); maxx = std::max(maxx, inst.x[i]);
        miny = std::min(miny, inst.y[i]); maxy = std::max(maxy, inst.y[i]);
    }
    int g = std::max(1, (int)std::ceil(std::sqrt((double)n)));
    float sx = (maxx - minx) / g + 1e-6f, sy = (maxy - miny) / g + 1e-6f;
    std::vector<std::vector<int>> bins((size_t)g * g);
    auto bin = [&](int i) {
        int cx = std::min(g - 1, (int)((inst.x[i] - minx) / sx));
        int cy = std::min(g - 1, (int)((inst.y[i] - miny) / sy));
        return cy * g + cx;
    };
    for (int i = 0; i < n; i++) bins[bin(i)].push_back(i);
    std::vector<std::pair<float, int>> got;
    for (int i = 0; i < n; i++) {
        got.clear();
        int cx = std::min(g - 1, (int)((inst.x[i] - minx) / sx));
        int cy = std::min(g - 1, (int)((inst.y[i] - miny) / sy));
        for (int r = 0; r <= g; r++) {
            for (int yy = cy - r; yy <= cy + r; yy++) {
                if (yy < 0 || yy >= g) continue;
                for (int xx = cx - r; xx <= cx + r; xx++) {
                    if (xx < 0 || xx >= g) continue;
                    if (r > 0 && yy != cy - r && yy != cy + r && xx != cx - r && xx != cx + r) continue;
                    for (int j : bins[(size_t)yy * g + xx]) {
                        if (j == i) continue;
                        float dx = inst.x[i] - inst.x[j], dy = inst.y[i] - inst.y[j];
                        got.push_back({dx * dx + dy * dy, j});
                    }
                }
            }
            if ((int)got.size() >= 2 * k && r >= 2) break;
        }
        if ((int)got.size() < k) { // fallback: scan everything
            got.clear();
            for (int j = 0; j < n; j++) if (j != i) {
                float dx = inst.x[i] - inst.x[j], dy = inst.y[i] - inst.y[j];
                got.push_back({dx * dx + dy * dy, j});
            }
        }
        int take = std::min((int)got.size(), k);
        std::partial_sort(got.begin(), got.begin() + take, got.end());
        for (int w = 0; w < take; w++) {
            int j = got[w].second;
            cand[(size_t)i * k + w] = j;
            candd[(size_t)i * k + w] = dround(inst.x[i] - inst.x[j], inst.y[i] - inst.y[j]);
        }
    }
}

void nearest_tour(const Instance &inst, const std::vector<int> &cand, int start, std::vector<int> &tour) {
    int n = inst.n;
    int k = cand.empty() ? 0 : (int)cand.size() / n;
    std::vector<char> used(n, 0);
    tour.resize(n);
    int cur = start % n;
    tour[0] = cur;
    used[cur] = 1;
    for (int i = 1; i < n; i++) {
        int best = -1;
        float bd = 1e30f;
        for (int q = 0; q < k; q++) {
            int c = cand[(size_t)cur * k + q];
            if (used[c]) continue;
            float dx = inst.x[cur] - inst.x[c], dy = inst.y[cur] - inst.y[c];
            float d = dx * dx + dy * dy;
            if (d < bd) { bd = d; best = c; }
        }
        if (best < 0) {
            for (int c = 0; c < n; c++) if (!used[c]) {
                float dx = inst.x[cur] - inst.x[c], dy = inst.y[cur] - inst.y[c];
                float d = dx * dx + dy * dy;
                if (d < bd) { bd = d; best = c; }
            }
        }
        if (best < 0) { // cannot happen for a valid instance; keep the tour a permutation
            for (int c = 0; c < n; c++) if (!used[c]) { best = c; break; }
        }
        tour[i] = best;
        used[best] = 1;
        cur = best;
    }
}

void perturb_tour(std::vector<int> const &in, std::vector<int> &out, uint64_t &rng) {
    int n = (int)in.size();
    out = in;
    if (n < 8) return;
    for (int tries = 0; tries < 8; tries++) {
        int c1 = 1 + (int)(rng_next(rng) % (uint64_t)(n - 3));
        int c2 = c1 + 1 + (int)(rng_next(rng) % (uint64_t)(n - c1 - 2));
        int c3 = c2 + 1 + (int)(rng_next(rng) % (uint64_t)(n - c2 - 1));
        if (c1 < c2 && c2 < c3 && c3 < n) {
            std::rotate(out.begin() + c1, out.begin() + c2, out.begin() + c3);
            return;
        }
    }
}

long long tour_cost(const Instance &inst, const std::vector<int> &tour) {
    long long c = 0;
    int n = inst.n;
    for (int i = 0; i < n; i++) {
        int a = tour[i], b = tour[(i + 1) % n];
        c += dround(inst.x[a] - inst.x[b], inst.y[a] - inst.y[b]);
    }
    return c;
}

int auto_starts(const Instance &inst) {
    int s = (int)(4194304 / std::max(1, inst.n));
    return std::max(16, std::min(256, s));
}

int auto_ils(const Instance &inst, int starts) {
    (void)starts;
    if (inst.n > 3000) return 1;
    if (inst.n > 1000) return 2;
    return 4;
}

long long solve_cpu(const Instance &inst, const std::vector<int> &cand, const std::vector<int> &candd,
                    const Params &prm, std::vector<int> &best) {
    int n = inst.n;
    int starts = prm.starts > 0 ? prm.starts : auto_starts(inst);
    uint64_t rng = (uint64_t)prm.seed * 0x2545F4914F6CDD1DULL + 12345;
    std::vector<int> base;
    nearest_tour(inst, cand, (int)(rng % (uint64_t)n), base);
    long long best_cost = (long long)4e18;
    best.clear();
    std::ofstream prog;
    if (!prm.progress.empty()) prog.open(prm.progress, std::ios::trunc);
    Timer global;
    for (int s = 0; s < starts; s++) {
        double left = prm.time_limit - global.elapsed();
        if (left <= 0) break;
        // The GPU runs all starts concurrently; the CPU reference gives each start an equal share.
        double budget = left / (starts - s);
        std::vector<int> t = base;
        for (int j = 0; j < 2 + (s % 5); j++) perturb_tour(t, t, rng);
        Search S(inst, cand, candd, budget, rng);
        S.t = t;
        S.pos.resize(n);
        for (int i = 0; i < n; i++) S.pos[S.t[i]] = i;
        S.local_search();
        long long c = cost_of(inst, S.t);
        if (c < best_cost) { best_cost = c; best = S.t; }
        rng = S.rng;
        if (prog && best_cost < (long long)4e18) {
            prog << (prm.elapsed_offset + global.elapsed()) << ";" << best_cost << ";" << best_cost << "\n";
            prog.flush();
        }
    }
    if (prog) prog.close();
    if (best.empty()) {
        best = base;
        best_cost = tour_cost(inst, best);
    }
    return best_cost;
}

static void parse_args(int argc, char **argv, Params &p, std::string &inst_path, std::string &sol_path) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: solver <instance> [solution] -t <seconds> -seed <int> [-cpu] [-starts N] [-k K] [-ils N] [-progress path]\n");
        std::exit(2);
    }
    inst_path = argv[1];
    int i = 2;
    if (i < argc && argv[i][0] != '-') sol_path = argv[i++];
    for (; i < argc; i++) {
        std::string a = argv[i];
        auto next = [&](const char *name) -> std::string {
            if (i + 1 >= argc) { std::fprintf(stderr, "missing value for %s\n", name); std::exit(2); }
            return argv[++i];
        };
        if (a == "-t") p.time_limit = std::atof(next("-t").c_str());
        else if (a == "-seed") p.seed = std::atoi(next("-seed").c_str());
        else if (a == "-starts") p.starts = std::atoi(next("-starts").c_str());
        else if (a == "-k") p.k = std::atoi(next("-k").c_str());
        else if (a == "-ils") p.ils = std::atoi(next("-ils").c_str());
        else if (a == "-progress") p.progress = next("-progress");
        else if (a == "-cpu") p.cpu = true;
        else { std::fprintf(stderr, "unknown option %s\n", a.c_str()); std::exit(2); }
    }
    if (sol_path.empty()) sol_path = inst_path + ".sol";
}

int main(int argc, char **argv) {
    Params prm;
    std::string inst_path, sol_path;
    parse_args(argc, argv, prm, inst_path, sol_path);
    if (prm.cpu && std::getenv("TSP_REQUIRE_GPU") && std::string(std::getenv("TSP_REQUIRE_GPU")) == "1") {
        std::fprintf(stderr, "the CPU reference is disabled in a GPU campaign (TSP_REQUIRE_GPU=1)\n");
        return 1;
    }
    Timer total;
    Instance inst;
    std::string err;
    if (!load_tsp(inst_path.c_str(), inst, err)) {
        std::fprintf(stderr, "instance: %s\n", err.c_str());
        return 1;
    }
    if (inst.n <= 3) {
        std::vector<int> t(inst.n);
        std::iota(t.begin(), t.end(), 0);
        write_tour(sol_path.c_str(), t, tour_cost(inst, t));
        return 0;
    }
    std::vector<int> cand, candd;
    build_candidates(inst, prm.k, cand, candd);
    // The budget is end-to-end: parsing and candidate construction are already spent.
    double left = prm.time_limit - total.elapsed();
    Params run_prm = prm;
    run_prm.time_limit = left;
    run_prm.elapsed_offset = total.elapsed();
    std::vector<int> best;
    long long cost = 0;
    if (left <= 0.02) {
        nearest_tour(inst, cand, 0, best);
        cost = tour_cost(inst, best);
    } else if (prm.cpu) {
        cost = solve_cpu(inst, cand, candd, run_prm, best);
    } else {
#ifndef CPU_ONLY
        cost = solve_gpu(inst, cand, candd, run_prm, best);
        if (cost < 0) {
            std::fprintf(stderr, "GPU backend failed; no solution written\n");
            return 1;
        }
#else
        std::fprintf(stderr, "this binary was built without CUDA; use -cpu for the reference search\n");
        return 1;
#endif
    }
    if (best.empty()) {
        nearest_tour(inst, cand, 0, best);
        cost = tour_cost(inst, best);
    }
    write_tour(sol_path.c_str(), best, cost);
    if (!prm.progress.empty()) {
        std::ofstream pf(prm.progress, std::ios::app);
        if (pf) pf << total.elapsed() << ";" << cost << ";" << cost << "\n";
    }
    std::fprintf(stderr, "n=%d cost=%lld time=%.2fs backend=%s\n", inst.n, cost, total.elapsed(),
                 prm.cpu ? "cpu" : "gpu");
    return 0;
}
