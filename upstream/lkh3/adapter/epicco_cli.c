/*
 * EpicCO command-line adapter for LKH-3.
 *
 * The framework needs one executable with this contract:
 *
 *   solver <instance> <solution> -t <seconds> -seed <int> [-progress <file>]
 *          [-k <candidates>] [-starts N] [-ils N] [-cpu] [extra LKH parameters]
 *
 * LKH is linked into this process (its main is renamed to LKH_main), so the
 * solver remains one thread in one process, as the judge requires.  A
 * parameter file is written to a private temporary directory, LKH runs under
 * its own TIME_LIMIT, and the tour it writes is returned unchanged.
 *
 * Extra arguments of the form `-max_trials 500` become `MAX_TRIALS = 500`;
 * `-param "K1=V1,K2=V2"` adds several parameters at once.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

extern int LKH_main(int argc, char *argv[]);

static double wall(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double) ts.tv_sec + 1e-9 * (double) ts.tv_nsec;
}

static void absolute_path(const char *in, char *out, size_t cap)
{
    if (in[0] == '/') {
        snprintf(out, cap, "%s", in);
    } else {
        char cwd[4096];
        if (!getcwd(cwd, sizeof cwd))
            cwd[0] = '\0';
        snprintf(out, cap, "%s/%s", cwd, in);
    }
}


/* Streaming progress for LKH.
 *
 * LKH rewrites TOUR_FILE at the end of every run that improves the global best.
 * The judge's one-core rule forbids threads and child processes, so progress is
 * written by a hook that setup.sh inserts after each WriteTour(TourFileName,...):
 * EpiccoProgress() re-reads the tour, validates the permutation, recomputes the
 * EUC_2D cost itself (never trusting LKH's Length line) and appends
 * "elapsed;cost;best".  Every LKH tree gets the same hook, so time-to-target is
 * comparable and no tree gains from merely adding streaming output. */
typedef struct {
    int n;
    double *x;
    double *y;
} Instance;

static int read_instance(const char *path, Instance *I);
static int read_tour(const char *path, int *tour, int n);
static long long tour_cost(const Instance *I, const int *tour, int n);

static Instance g_inst;
static char g_solbuf[4096];
static char g_progbuf[4096];
static char g_snapbuf[4200];
static double g_t0 = 0.0;
static double g_limit = 0.0;
static long long g_last = -1;
static long long g_snap_cost = -1;
static char g_line[128];
static size_t g_line_len = 0;
static volatile sig_atomic_t g_have_snap = 0;

static int copy_file(const char *src, const char *dst)
{
    int in = open(src, O_RDONLY), out, rc = 0;
    char buf[65536];
    ssize_t k;
    if (in < 0)
        return -1;
    out = open(dst, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (out < 0) {
        close(in);
        return -1;
    }
    while ((k = read(in, buf, sizeof buf)) > 0)
        if (write(out, buf, (size_t) k) != k) {
            rc = -1;
            break;
        }
    if (k < 0)
        rc = -1;
    close(in);
    close(out);
    return rc;
}

/* Hard budget: LKH checks its own TIME_LIMIT only between trials, and one trial
 * at n=1000 can run for seconds past it.  A repeating timer starts shortly after
 * T; when a tour has been snapshotted it copies that tour over the solution and
 * exits.  If no tour exists yet (an instance whose candidate construction and
 * ascent consume the whole budget), it keeps waiting and gives the run at most
 * T+2 s before failing, so a tour that appears just after T is still returned
 * while a solver that produces nothing cannot run forever.  The snapshot is
 * written by the progress hook after each complete WriteTour, so the signal
 * never reads a partial file. */
#define DEADLINE_GRACE 0.35
static void on_deadline(int sig)
{
    (void) sig;
    if (!g_have_snap) {
        if (wall() - g_t0 > g_limit + 2.0)
            _exit(3);
        return;                                   /* the interval timer fires again */
    }
    copy_file(g_snapbuf, g_solbuf);
    if (g_progbuf[0]) {
        int pf = open(g_progbuf, O_WRONLY | O_APPEND | O_CREAT, 0644);
        if (pf >= 0) {
            ssize_t w = write(pf, g_line, g_line_len);
            (void) w;
            close(pf);
        }
    }
    _exit(0);
}

void EpiccoProgress(void)
{
    int *tour;
    unsigned char *seen;
    long long cost;
    int i, ok = 1, n = g_inst.n;
    double t;
    FILE *pf;
    if (!g_solbuf[0] || n <= 0)
        return;
    tour = calloc((size_t) n, sizeof(int));
    seen = calloc((size_t) n + 1, 1);
    if (!tour || !seen) {
        free(tour);
        free(seen);
        return;
    }
    if (read_tour(g_solbuf, tour, n) != n)
        ok = 0;
    for (i = 0; ok && i < n; i++) {
        int c = tour[i];
        if (c < 1 || c > n || seen[c])
            ok = 0;
        else
            seen[c] = 1;
    }
    if (ok) {
        cost = tour_cost(&g_inst, tour, n);
        t = wall() - g_t0;
        if (g_progbuf[0] && cost != g_last) {
            pf = fopen(g_progbuf, "a");
            if (pf) {
                fprintf(pf, "%.3f;%lld;%lld\n", t, cost, cost);
                fclose(pf);
            }
            g_last = cost;
        }
        if (t <= g_limit + 2.0 && cost != g_snap_cost) {
            char tmp[4300];
            snprintf(tmp, sizeof tmp, "%s.tmp", g_snapbuf);
            if (copy_file(g_solbuf, tmp) == 0 && rename(tmp, g_snapbuf) == 0) {
                snprintf(g_line, sizeof g_line, "%.3f;%lld;%lld\n", t, cost, cost);
                g_line_len = strlen(g_line);
                g_snap_cost = cost;
                g_have_snap = 1;
            }
        }
    }
    free(tour);
    free(seen);
}

static int read_instance(const char *path, Instance *I)
{
    FILE *f = fopen(path, "r");
    char line[8192];
    int section = 0;

    if (!f)
        return -1;
    I->n = 0;
    I->x = I->y = NULL;
    while (fgets(line, sizeof line, f)) {
        char *s = line;
        while (*s == ' ' || *s == '\t')
            s++;
        if (!*s || *s == '\n' || *s == '\r')
            continue;
        if (!strncasecmp(s, "DIMENSION", 9)) {
            char *c = strchr(s, ':');
            if (c)
                I->n = atoi(c + 1);
        } else if (!strncasecmp(s, "NODE_COORD_SECTION", 18)) {
            section = 1;
        } else if (!strncasecmp(s, "EOF", 3)) {
            break;
        } else if (section && I->n > 0) {
            int id;
            double px, py;
            if (sscanf(s, "%d %lf %lf", &id, &px, &py) == 3 && id >= 1 && id <= I->n) {
                if (!I->x) {
                    I->x = calloc((size_t) I->n + 1, sizeof(double));
                    I->y = calloc((size_t) I->n + 1, sizeof(double));
                    if (!I->x || !I->y) {
                        fclose(f);
                        return -1;
                    }
                }
                I->x[id] = px;
                I->y[id] = py;
            }
        }
    }
    fclose(f);
    if (I->n <= 0 || !I->x)
        return -1;
    return 0;
}

/* Read a TSPLIB TOUR_SECTION.  Returns the number of nodes read, -1 on error. */
static int read_tour(const char *path, int *tour, int n)
{
    FILE *f = fopen(path, "r");
    char line[8192];
    int section = 0, k = 0;

    if (!f)
        return -1;
    while (fgets(line, sizeof line, f)) {
        char *s = line;
        while (*s == ' ' || *s == '\t')
            s++;
        if (!strncasecmp(s, "TOUR_SECTION", 12)) {
            section = 1;
            continue;
        }
        if (!section)
            continue;
        while (*s) {
            char *end;
            long v = strtol(s, &end, 10);
            if (end == s)
                break;
            if (v == -1) {
                fclose(f);
                return k;
            }
            if (v >= 1 && v <= n && k < n)
                tour[k++] = (int) v;
            s = end;
        }
    }
    fclose(f);
    return k;
}

static long long tour_cost(const Instance *I, const int *tour, int n)
{
    long long total = 0;
    int i;
    for (i = 0; i < n; i++) {
        int a = tour[i], b = tour[(i + 1) % n];
        double dx = I->x[a] - I->x[b];
        double dy = I->y[a] - I->y[b];
        total += (long long) floor(sqrt(dx * dx + dy * dy) + 0.5);
    }
    return total;
}

static void append_param(FILE *f, const char *key, const char *value)
{
    fprintf(f, "%s = %s\n", key, value);
}

static void add_param_string(FILE *f, const char *spec)
{
    /* spec: KEY=VALUE[,KEY=VALUE...] */
    char *copy = strdup(spec);
    char *p = copy;
    if (!copy)
        return;
    while (p && *p) {
        char *comma = strchr(p, ',');
        char *eq;
        if (comma)
            *comma = '\0';
        eq = strchr(p, '=');
        if (eq) {
            *eq = '\0';
            append_param(f, p, eq + 1);
        }
        p = comma ? comma + 1 : NULL;
    }
    free(copy);
}

int main(int argc, char *argv[])
{
    const char *inst = NULL, *sol = NULL, *progress = NULL;
    double limit = -1.0;
    int seed = 1, k = 12, i, nread;
    int rc, n;
    char inst_abs[4096], sol_abs[4096], prog_abs[4096];
    char dir[] = "/tmp/epicco_lkh_XXXXXX";
    char par[4096];
    char *params[64];
    char extra[64][256];
    int nparams = 0;
    FILE *f;
    double t0 = wall();
    Instance I;
    int *tour;
    long long cost = -1;

    if (argc < 2) {
        fprintf(stderr, "usage: solver <instance> [solution] -t <seconds> -seed <int> "
                        "[-progress <file>] [-k <candidates>] [-param KEY=VALUE,...]\n");
        return 2;
    }
    inst = argv[1];
    i = 2;
    if (i < argc && argv[i][0] != '-')
        sol = argv[i++];
    while (i < argc) {
        const char *a = argv[i];
        if (!strcmp(a, "-t") && i + 1 < argc)
            limit = atof(argv[++i]);
        else if (!strcmp(a, "-seed") && i + 1 < argc)
            seed = atoi(argv[++i]);
        else if (!strcmp(a, "-progress") && i + 1 < argc)
            progress = argv[++i];
        else if (!strcmp(a, "-k") && i + 1 < argc)
            k = atoi(argv[++i]);
        else if (!strcmp(a, "-starts") || !strcmp(a, "-ils")) {
            if (i + 1 < argc)
                i++;                              /* accepted for compatibility, not used by LKH */
        } else if (!strcmp(a, "-cpu")) {
            /* no value */
        } else if (!strcmp(a, "-param") && i + 1 < argc) {
            if (nparams < 64)
                params[nparams++] = argv[++i];
        } else if (a[0] == '-' && i + 1 < argc && argv[i + 1][0] != '-') {
            /* unknown -key value: pass it through as an LKH parameter */
            char key[128];
            size_t j;
            snprintf(key, sizeof key, "%s", a + 1);
            for (j = 0; key[j]; j++) {
                if (key[j] == '-')
                    key[j] = '_';
                else
                    key[j] = (char) toupper((unsigned char) key[j]);
            }
            if (nparams < 64) {
                snprintf(extra[nparams], sizeof extra[0], "%s=%s", key, argv[i + 1]);
                params[nparams] = extra[nparams];
                nparams++;
            }
            i++;
        } else {
            i++;
        }
    }
    if (limit <= 0.0)
        limit = 1.0;
    if (!sol) {
        fprintf(stderr, "no solution file given\n");
        return 2;
    }
    absolute_path(inst, inst_abs, sizeof inst_abs);
    absolute_path(sol, sol_abs, sizeof sol_abs);
    if (progress)
        absolute_path(progress, prog_abs, sizeof prog_abs);

    unlink(sol_abs);                              /* a stale tour must never pass as this run's output */
    if (read_instance(inst_abs, &I) != 0) {
        fprintf(stderr, "cannot parse instance %s\n", inst_abs);
        return 3;
    }
    n = I.n;
    g_inst = I;
    snprintf(g_solbuf, sizeof g_solbuf, "%s", sol_abs);
    snprintf(g_snapbuf, sizeof g_snapbuf, "%s.snap", sol_abs);
    g_t0 = t0;
    g_limit = limit;
    g_last = -1;
    g_snap_cost = -1;
    g_have_snap = 0;
    g_progbuf[0] = '\0';
    if (progress) {
        FILE *pf = fopen(prog_abs, "w");          /* truncate before the run */
        if (pf)
            fclose(pf);
        snprintf(g_progbuf, sizeof g_progbuf, "%s", prog_abs);
    }

    if (!mkdtemp(dir)) {
        fprintf(stderr, "mkdtemp: %s\n", strerror(errno));
        return 3;
    }
    snprintf(par, sizeof par, "%s/run.par", dir);
    f = fopen(par, "w");
    if (!f) {
        fprintf(stderr, "cannot write %s: %s\n", par, strerror(errno));
        return 3;
    }
    append_param(f, "PROBLEM_FILE", inst_abs);
    append_param(f, "TOUR_FILE", sol_abs);
    {
        char buf[64];
        snprintf(buf, sizeof buf, "%d", 100000000);
        append_param(f, "RUNS", buf);
        snprintf(buf, sizeof buf, "%d", seed);
        append_param(f, "SEED", buf);
        snprintf(buf, sizeof buf, "%.3f", limit > 0.20 ? limit - 0.15 : limit * 0.5);
        append_param(f, "TIME_LIMIT", buf);
        snprintf(buf, sizeof buf, "%d", k);
        append_param(f, "MAX_CANDIDATES", buf);
    }
    append_param(f, "TRACE_LEVEL", "0");
    for (i = 0; i < nparams; i++)
        add_param_string(f, params[i]);
    fclose(f);

    {
        char *largv[2];
        struct itimerval it;
        struct sigaction sa;
        largv[0] = (char *) "LKH";
        largv[1] = par;
        memset(&sa, 0, sizeof sa);
        sa.sa_handler = on_deadline;
        sigemptyset(&sa.sa_mask);
        sigaction(SIGALRM, &sa, NULL);
        memset(&it, 0, sizeof it);
        {
            double deadline = limit + DEADLINE_GRACE - (wall() - t0);
            if (deadline < 0.01)
                deadline = 0.01;
            it.it_value.tv_sec = (time_t) deadline;
            it.it_value.tv_usec = (suseconds_t) ((deadline - (double) (time_t) deadline) * 1e6);
            it.it_interval.tv_sec = 0;
            it.it_interval.tv_usec = 100000;      /* re-check every 0.1 s until a tour exists */
        }
        if (it.it_value.tv_sec == 0 && it.it_value.tv_usec == 0)
            it.it_value.tv_usec = 1000;
        setitimer(ITIMER_REAL, &it, NULL);
        rc = LKH_main(2, largv);
        memset(&it, 0, sizeof it);
        setitimer(ITIMER_REAL, &it, NULL);
    }

    tour = calloc((size_t) n, sizeof(int));
    nread = tour ? read_tour(sol_abs, tour, n) : -1;
    if (nread == n)
        cost = tour_cost(&I, tour, n);
    if (progress && cost >= 0) {
        FILE *pf = fopen(prog_abs, "a");
        if (pf) {
            fprintf(pf, "%.3f;%lld;%lld\n", wall() - t0, cost, cost);
            fclose(pf);
        }
    }
    free(tour);
    free(I.x);
    free(I.y);
    unlink(par);
    rmdir(dir);
    {
        char tmp[4300];
        unlink(g_snapbuf);
        snprintf(tmp, sizeof tmp, "%s.tmp", g_snapbuf);
        unlink(tmp);
    }
    if (nread != n) {
        fprintf(stderr, "LKH did not write a complete tour (%d of %d nodes), rc=%d\n", nread, n, rc);
        return 4;
    }
    return 0;
}
