/* audiort: a model of a DAW's real-time audio engine, the same code on Windows, Linux, macOS.
 *
 * Built with `zig cc` for the baseline CPU of each architecture and without fused multiply-add
 * (core/native.py c_flags), so the DSP kernel, the pacing and the statistics are the same code on
 * every PC, and no C library call is timed; only the way to ask the
 * system for real-time scheduling differs, and the JSON says which one was used and granted.
 *
 * What it does, in order (all tunables come from the command line, set by parameters/audio.py):
 *   1. Driver time baseline: per-CPU time spent in interrupts and deferred interrupt work while
 *      idle (Windows: PDH "% Interrupt Time" / "% DPC Time"; Linux: /proc/stat irq / softirq;
 *      macOS: not readable without root, reported as unavailable). A thread keeps sampling
 *      during the whole run.
 *   2. Timer jitter: wakes every --jitter-period-us at an absolute time (Windows: high-resolution
 *      waitable timer; Linux: clock_nanosleep TIMER_ABSTIME; macOS: mach_wait_until) and records
 *      how late each wake-up is: the cadence an audio callback depends on.
 *   3. Buffer ladder: one real-time thread (Windows: MMCSS "Pro Audio"; Linux: SCHED_FIFO at
 *      --rt-priority; macOS: THREAD_TIME_CONSTRAINT_POLICY, as Core Audio's I/O threads), pinned
 *      where the system allows to one fastest core that is not CPU 0, wakes once per buffer
 *      period, processes a DSP load calibrated to --load-pct of the period on that same thread
 *      with paced callbacks, held there by a slow feedback on the windowed median, and records
 *      wake lateness, processing time and completion vs the deadline (one period).
 *   4. Parallel chains: like a DAW's track thread pool (one real-time worker per logical CPU),
 *      the largest number of fixed-cost tracks whose callback completes within --budget-pct of
 *      the period at the 99th percentile, at each --chain-buffers size.
 * Output: one JSON document on stdout; errors go to stderr with a non-zero exit code.
 */
#if !defined(_WIN32)
#define _GNU_SOURCE /* pthread_setaffinity_np, CPU_SET */
#endif
#include "audiort_util.h"
#include "audiort_platform.h"
#include "audiort_sampler.h"

#define PROBE_VERSION 5
/* The input tone: a phasor turned by 0.0575 rad per sample (cos, sin of that angle). Computed by
 * a rotation, not libm sin(), whose cost differs between the C libraries of each system. */
#define ROT_COS 0.998347330420184
#define ROT_SIN 0.0574683203416637
#define STATE 6 /* x1, x2, y1, y2, phasor re, phasor im */
#define MAX_BUFFER 2048 /* frames; also keeps macOS time constraints well under its limits */

/* ------------------------------------------------------------------ configuration */
typedef struct {
    int rate;
    int buffers[16], n_buffers;
    double ladder_seconds;
    int ladder_min_callbacks;
    double load_pct;
    int chain_buffers[16], n_chain_buffers;
    double chain_seconds;
    int chain_min_callbacks;
    double budget_pct;
    int track_iters, max_tracks;
    double search_resolution_pct;
    int jitter_period_us, jitter_count;
    double dpc_baseline_seconds;
    int dpc_interval_ms, runs, calib_reps;
    double ladder_calib_seconds;
    int ladder_calib_min_callbacks, ladder_calib_rounds, ladder_track_window;
    double ladder_track_max_step;
    int rt_priority;
} Config;

static int parse_ints(const char *v, int *out, int cap) {
    int n = 0;
    const char *p = v;
    while (*p) {
        char *end;
        long x = strtol(p, &end, 10);
        if (end == p || n == cap) die("bad integer list", v);
        out[n++] = (int)x;
        p = *end == ',' ? end + 1 : end;
        if (*end && *end != ',') die("bad integer list", v);
    }
    return n;
}

static double num(const char *v) {
    char *end;
    double x = strtod(v, &end);
    if (end == v || *end || !isfinite(x)) die("bad number", v);
    return x;
}

static int inum(const char *v) {
    double x = num(v);
    if (x != floor(x) || x < 0 || x > 1e9) die("bad integer", v);
    return (int)x;
}

/* Every option is required: the defaults live in parameters/audio.py, never here. */
static Config parse(int argc, char **argv) {
    Config c;
    memset(&c, 0, sizeof c);
    unsigned seen = 0;
    static const char *keys[] = {"rate", "buffers", "ladder-seconds", "ladder-min-callbacks",
        "load-pct", "chain-buffers", "chain-seconds", "chain-min-callbacks", "budget-pct",
        "track-iters", "max-tracks", "search-resolution-pct", "jitter-period-us", "jitter-count",
        "dpc-baseline-seconds", "dpc-interval-ms", "runs", "calib-reps", "ladder-calib-seconds",
        "ladder-calib-min-callbacks", "ladder-calib-rounds", "ladder-track-window",
        "ladder-track-max-step", "rt-priority"};
    const int n_keys = (int)(sizeof keys / sizeof keys[0]);
    if ((argc - 1) % 2) die("option without a value", argv[argc - 1]);
    for (int i = 1; i + 1 < argc; i += 2) {
        const char *k = argv[i], *v = argv[i + 1];
        if (k[0] != '-' || k[1] != '-') die("expected --option", k);
        k += 2;
        int idx = -1;
        for (int j = 0; j < n_keys; j++) if (strcmp(k, keys[j]) == 0) idx = j;
        if (idx < 0) die("unknown option", k);
        seen |= 1u << idx;
        switch (idx) {
        case 0: c.rate = inum(v); break;
        case 1: c.n_buffers = parse_ints(v, c.buffers, 16); break;
        case 2: c.ladder_seconds = num(v); break;
        case 3: c.ladder_min_callbacks = inum(v); break;
        case 4: c.load_pct = num(v); break;
        case 5: c.n_chain_buffers = parse_ints(v, c.chain_buffers, 16); break;
        case 6: c.chain_seconds = num(v); break;
        case 7: c.chain_min_callbacks = inum(v); break;
        case 8: c.budget_pct = num(v); break;
        case 9: c.track_iters = inum(v); break;
        case 10: c.max_tracks = inum(v); break;
        case 11: c.search_resolution_pct = num(v); break;
        case 12: c.jitter_period_us = inum(v); break;
        case 13: c.jitter_count = inum(v); break;
        case 14: c.dpc_baseline_seconds = num(v); break;
        case 15: c.dpc_interval_ms = inum(v); break;
        case 16: c.runs = inum(v); break;
        case 17: c.calib_reps = inum(v); break;
        case 18: c.ladder_calib_seconds = num(v); break;
        case 19: c.ladder_calib_min_callbacks = inum(v); break;
        case 20: c.ladder_calib_rounds = inum(v); break;
        case 21: c.ladder_track_window = inum(v); break;
        case 22: c.ladder_track_max_step = num(v); break;
        case 23: c.rt_priority = inum(v); break;
        }
    }
    for (int j = 0; j < n_keys; j++) if (!(seen & (1u << j))) die("missing option", keys[j]);
    if (c.rate <= 0 || c.jitter_count <= 0 || c.runs <= 0 || c.calib_reps <= 0 ||
        c.ladder_track_window <= 0 || c.max_tracks <= 0 || c.ladder_min_callbacks <= 0 ||
        c.chain_min_callbacks <= 0 || c.ladder_calib_min_callbacks <= 0 || c.dpc_interval_ms <= 0)
        die("invalid option", "rate, counts and windows must be positive");
    for (int i = 0; i < c.n_buffers; i++)
        if (c.buffers[i] < 1 || c.buffers[i] > MAX_BUFFER) die("invalid option", "buffers: 1..2048 frames");
    for (int i = 0; i < c.n_chain_buffers; i++)
        if (c.chain_buffers[i] < 1 || c.chain_buffers[i] > MAX_BUFFER) die("invalid option", "chain-buffers: 1..2048 frames");
    return c;
}

/* ------------------------------------------------------------------ DSP kernel */
/* A cascade of `iters` biquad low-pass + soft-clip stages per sample: the inner loop of
 * EQ/saturator/oversampled plug-ins. A serial dependency chain, so it cannot be vectorised away. */
static void state_init(double *st) {
    memset(st, 0, STATE * sizeof *st);
    st[4] = 1.0;
}

static double process(double *st, int frames, int iters) {
    double x1 = st[0], x2 = st[1], y1 = st[2], y2 = st[3], re = st[4], im = st[5], acc = 0.0;
    for (int s = 0; s < frames; s++) {
        double inp = im, r = re * ROT_COS - im * ROT_SIN;
        im = re * ROT_SIN + im * ROT_COS;
        re = r;
        for (int k = 0; k < iters; k++) {
            double y = 0.018 * inp + 0.036 * x1 + 0.018 * x2 + 1.65 * y1 - 0.72 * y2;
            x2 = x1; x1 = inp; y2 = y1; y1 = y;
            inp = y / (1.0 + fabs(y));
            acc += inp;
        }
    }
    /* Renormalise once per callback: rounding would slowly change the tone's amplitude. */
    double norm = sqrt(re * re + im * im);
    st[0] = x1; st[1] = x2; st[2] = y1; st[3] = y2; st[4] = re / norm; st[5] = im / norm;
    return acc;
}

static volatile double sink;

/* Nanoseconds per (sample x stage) on this thread: median of `reps` timed runs (the median,
 * not the minimum, so the calibrated load matches the typical clock, not the best boost). */
static double calibrate(int reps) {
    double st[STATE];
    state_init(st);
    const int frames = 1024, iters = 64;
    sink += process(st, frames, iters); /* caches, clock ramp */
    double *t = alloc_doubles(reps);
    for (int r = 0; r < reps; r++) {
        int64_t t0 = now_ticks();
        sink += process(st, frames, iters);
        t[r] = ticks_to_us(now_ticks() - t0);
    }
    double us = median_of(t, reps);
    free(t);
    return us * 1000.0 / ((double)frames * iters);
}

/* ------------------------------------------------------------------ 2. timer jitter */
static void timer_jitter(const Config *c, Json *root) {
    double *late = alloc_doubles(c->jitter_count);
    Pacer p = pacer_open();
    int64_t period = us_to_ticks(c->jitter_period_us), next = now_ticks() + period;
    for (int i = 0; i < c->jitter_count; i++) {
        late[i] = wait_until(&p, next);
        next += period;
        int64_t now = now_ticks();
        if (now > next) next = now + period; /* resynchronise after a long stall */
    }
    pacer_close(&p);
    Json j = j_obj(root, "timer");
    j_num(&j, "period_us", c->jitter_period_us);
    j_num(&j, "count", c->jitter_count);
    dist(&j, "late_us_", late, c->jitter_count);
    j_close(&j, '}');
    free(late);
}

/* ------------------------------------------------------------------ 3. buffer ladder */
static double paced_median_us(Pacer *p, double *st, int buffer, int iters, double period_us, int callbacks) {
    double *proc = alloc_doubles(callbacks);
    int64_t period = us_to_ticks(period_us), next = now_ticks() + period;
    for (int i = 0; i < callbacks; i++) {
        wait_until(p, next);
        int64_t t0 = now_ticks();
        sink += process(st, buffer, iters);
        int64_t t1 = now_ticks();
        proc[i] = ticks_to_us(t1 - t0);
        next += period;
        if (t1 > next + period) next = t1 + period;
    }
    double m = median_of(proc, callbacks);
    free(proc);
    return m;
}

/* Stages per sample giving --load-pct of the period at this buffer size, on this thread and
 * core, under the same paced wake-ups as the ladder. Starts from the hot estimate and corrects
 * proportionally (the cost is linear in the stage count). */
static int calibrate_ladder(const Config *c, int buffer, int initial) {
    double period_us = buffer * 1e6 / c->rate, target_us = c->load_pct / 100.0 * period_us;
    int callbacks = max_int(c->ladder_calib_min_callbacks, (int)(c->ladder_calib_seconds * 1e6 / period_us));
    int iters = initial;
    double st[STATE];
    state_init(st);
    Pacer p = pacer_open();
    for (int round = 0; round < c->ladder_calib_rounds; round++) {
        double m = paced_median_us(&p, st, buffer, iters, period_us, callbacks);
        if (m <= 0) break;
        iters = max_int(1, (int)lround(iters * target_us / m));
    }
    pacer_close(&p);
    return iters;
}

static void ladder(const Config *c, int buffer, int stages, Json *arr) {
    double period_us = buffer * 1e6 / c->rate;
    int callbacks = max_int(c->ladder_min_callbacks, (int)(c->ladder_seconds * 1e6 / period_us));
    double *proc = alloc_doubles(callbacks), *late = alloc_doubles(callbacks), *done = alloc_doubles(callbacks);
    double *window = alloc_doubles(c->ladder_track_window);
    int misses = 0, iters = stages, min_iters = stages, max_iters = stages, w = 0;
    double target_us = c->load_pct / 100.0 * period_us, st[STATE];
    state_init(st);
    Pacer p = pacer_open();
    int64_t period = us_to_ticks(period_us), next = now_ticks() + period;
    for (int i = 0; i < callbacks; i++) {
        double l = wait_until(&p, next);
        int64_t t0 = now_ticks();
        sink += process(st, buffer, iters);
        int64_t t1 = now_ticks();
        double pr = ticks_to_us(t1 - t0), d = ticks_to_us(t1 - next);
        proc[i] = pr; late[i] = l; done[i] = d * 100.0 / period_us;
        if (d > period_us) misses++;
        next += period;
        if (t1 > next + period) next = t1 + period; /* a glitch: the driver restarts the cadence */
        /* Load tracking: a laptop core's clock moves by +-25% within seconds (measured), so a fixed
         * stage count drifts off the target. The median of a window (preemption spikes are what is
         * measured, not cost) corrects it by at most --ladder-track-max-step per window. */
        window[w++] = pr;
        if (w == c->ladder_track_window) {
            double ratio = target_us / median_of(window, w);
            if (ratio > c->ladder_track_max_step) ratio = c->ladder_track_max_step;
            if (ratio < 1.0 / c->ladder_track_max_step) ratio = 1.0 / c->ladder_track_max_step;
            iters = max_int(1, (int)lround(iters * ratio));
            if (iters < min_iters) min_iters = iters;
            if (iters > max_iters) max_iters = iters;
            w = 0;
        }
    }
    pacer_close(&p);
    Json j = j_item(arr);
    j_num(&j, "buffer", buffer);
    j_num(&j, "period_us", period_us);
    j_num(&j, "callbacks", callbacks);
    j_num(&j, "stages_per_sample", stages);
    j_num(&j, "stages_per_sample_min", min_iters);
    j_num(&j, "stages_per_sample_max", max_iters);
    j_num(&j, "load_avg_pct", mean_of(proc, callbacks) * 100.0 / period_us);
    dist(&j, "proc_us_", proc, callbacks);
    dist(&j, "late_us_", late, callbacks);
    dist(&j, "done_pct_", done, callbacks);
    j_num(&j, "load_p50_pct", median_of(proc, callbacks) * 100.0 / period_us);
    j_num(&j, "misses", misses);
    j_close(&j, '}');
    free(proc); free(late); free(done); free(window);
}

/* ------------------------------------------------------------------ 4. parallel chains */
/* The track states live as long as the pool: a worker woken late may still be inside a track
 * when the next trial is prepared, so nothing it can read is freed or resized before the end. The
 * shared counters sit on their own cache lines so that workers do not slow each other down. */
typedef struct Pool Pool;
typedef struct { Pool *pool; Event go; } Worker;
struct Pool {
    _Alignas(64) atomic_int next;
    _Alignas(64) atomic_int completed;
    _Alignas(64) atomic_int tracks, frames, stop, generation, rejoined, rt_refused;
    int threads, track_iters, capacity;
    double period_us, compute_us;
    void *main_token;
    double (*states)[STATE];
    Worker *workers;
    Thread *handles;
};

/* Any index a late worker draws before the next callback resets the counter is out of range. */
#define NO_TRACK (1 << 30)

static void steal(Pool *p) {
    double local = 0;
    for (;;) {
        int n = atomic_load(&p->tracks), t = atomic_fetch_add(&p->next, 1);
        if (t >= n) break;
        local += process(p->states[t], atomic_load(&p->frames), p->track_iters);
        atomic_fetch_add(&p->completed, 1);
    }
    if (local == -1.0) sink = local; /* keeps the work observable without a shared write */
}

static THREAD_RET worker_loop(void *arg) {
    Worker *w = arg;
    Pool *p = w->pool;
    int seen = -1, granted = 0;
    void *token = NULL;
    char err[160];
    for (;;) {
        event_wait(&w->go);
        if (atomic_load(&p->stop)) break;
        int gen = atomic_load(&p->generation);
        if (gen != seen) { /* a new buffer size: the time constraint follows the period */
            rt_leave(token);
            token = rt_join(p->period_us, p->compute_us, &granted, err, sizeof err);
            if (!granted) atomic_store(&p->rt_refused, 1);
            seen = gen;
            atomic_fetch_add(&p->rejoined, 1);
            continue; /* woken by pool_prepare only to re-join, outside the timed callbacks */
        }
        steal(p);
    }
    rt_leave(token);
    return 0;
}

static Pool *pool_new(int threads, int track_iters, int capacity) {
    Pool *p = calloc(1, sizeof *p);
    if (!p) die("out of memory", "pool");
    p->threads = threads;
    p->track_iters = track_iters;
    p->capacity = max_int(capacity, threads);
    atomic_store(&p->next, NO_TRACK);
    p->states = calloc((size_t)p->capacity, sizeof *p->states);
    p->workers = calloc((size_t)max_int(1, threads - 1), sizeof *p->workers);
    p->handles = calloc((size_t)max_int(1, threads - 1), sizeof *p->handles);
    if (!p->states || !p->workers || !p->handles) die("out of memory", "pool");
    for (int i = 0; i < p->capacity; i++) state_init(p->states[i]);
    for (int i = 0; i < threads - 1; i++) {
        p->workers[i].pool = p;
        p->workers[i].go = event_new();
        p->handles[i] = thread_start(worker_loop, &p->workers[i]);
    }
    return p;
}

/* Sets the next trial up. A new buffer size moves every thread, this one too, to the time
 * constraint of the new period before any callback is timed. */
static void pool_prepare(Pool *p, int tracks, int frames, double period_us, double budget_pct) {
    if (tracks > p->capacity) die("too many tracks", "pool capacity");
    atomic_store(&p->next, NO_TRACK);
    atomic_store(&p->tracks, tracks);
    atomic_store(&p->frames, frames);
    if (p->period_us == period_us) return;
    p->period_us = period_us;
    p->compute_us = period_us * budget_pct / 100.0;
    int ok = 0;
    char err[160];
    rt_leave(p->main_token);
    p->main_token = rt_join(p->period_us, p->compute_us, &ok, err, sizeof err);
    if (!ok) atomic_store(&p->rt_refused, 1);
    atomic_store(&p->rejoined, 0);
    atomic_fetch_add(&p->generation, 1);
    for (int i = 0; i < p->threads - 1; i++) event_set(&p->workers[i].go);
    while (atomic_load(&p->rejoined) < p->threads - 1) sleep_ms(1);
}

/* Gives this thread back after the last trial of a repetition: the next ladder asks again for
 * itself, and MMCSS refuses a thread that is still registered. The next trial starts afresh. */
static void pool_release(Pool *p) {
    rt_leave(p->main_token);
    p->main_token = NULL;
    p->period_us = 0;
}

/* One audio callback: all tracks processed by the pool (the caller works too). Pure spin while
 * waiting: a sleep of one scheduler tick would itself be a glitch. */
static void pool_callback(Pool *p) {
    int tracks = atomic_load(&p->tracks);
    atomic_store(&p->completed, 0);
    atomic_store(&p->next, 0);
    for (int i = 0; i < p->threads - 1; i++) event_set(&p->workers[i].go);
    steal(p);
    while (atomic_load(&p->completed) < tracks) cpu_relax();
}

static void pool_free(Pool *p) {
    atomic_store(&p->stop, 1);
    for (int i = 0; i < p->threads - 1; i++) event_set(&p->workers[i].go);
    for (int i = 0; i < p->threads - 1; i++) { thread_join(p->handles[i]); event_free(&p->workers[i].go); }
    pool_release(p);
    free(p->states); free(p->workers); free(p->handles); free(p);
}

/* 99th percentile of the callback completion time, % of the buffer period. */
static double trial_p99(const Config *c, Pool *p, int buffer, int tracks) {
    double period_us = buffer * 1e6 / c->rate;
    int callbacks = max_int(c->chain_min_callbacks, (int)(c->chain_seconds * 1e6 / period_us));
    pool_prepare(p, tracks, buffer, period_us, c->budget_pct);
    double *done = alloc_doubles(callbacks);
    Pacer pc = pacer_open();
    int64_t period = us_to_ticks(period_us), next = now_ticks() + period;
    for (int i = 0; i < callbacks; i++) {
        wait_until(&pc, next);
        pool_callback(p);
        int64_t t1 = now_ticks();
        done[i] = ticks_to_us(t1 - next) * 100.0 / period_us;
        next += period;
        if (t1 > next + period) next = t1 + period;
    }
    pacer_close(&pc);
    qsort(done, (size_t)callbacks, sizeof *done, cmp_double);
    double r = pct_sorted(done, callbacks, 99.0);
    free(done);
    return r;
}

static void max_tracks(const Config *c, Pool *p, int buffer, Json *arr) {
    int trials = 0, lo = 0, hi = -1, n = p->threads;
    double lo_p99 = NAN;
    while (hi < 0) {
        trials++;
        double r = trial_p99(c, p, buffer, n);
        if (r <= c->budget_pct) {
            lo = n; lo_p99 = r;
            if (n >= c->max_tracks) break;
            n = n * 2 < c->max_tracks ? n * 2 : c->max_tracks;
        } else if (lo > 0 || n == 1) hi = n;
        else n = n / 2 > 1 ? n / 2 : 1;
    }
    while (hi > 0 && hi - lo > max_int(1, (int)(lo * c->search_resolution_pct / 100.0))) {
        int mid = (lo + hi) / 2;
        trials++;
        double r = trial_p99(c, p, buffer, mid);
        if (r <= c->budget_pct) { lo = mid; lo_p99 = r; } else hi = mid;
    }
    Json j = j_item(arr);
    j_num(&j, "buffer", buffer);
    j_num(&j, "tracks", lo);
    j_num(&j, "trials", trials);
    if (!isnan(lo_p99)) j_num(&j, "done_p99_pct", lo_p99);
    j_close(&j, '}');
}

/* ------------------------------------------------------------------ main */
static const char *os_name(void) {
#if defined(_WIN32)
    return "windows";
#elif defined(__APPLE__)
    return "darwin";
#else
    return "linux";
#endif
}

int main(int argc, char **argv) {
    Config c = parse(argc, argv);
    rt_priority_arg = c.rt_priority;
    clock_init();
    rt_init(); /* Linux: also the timer slack, inherited by every thread created later */
    Str out = {0};
    Json root = j_open(&out, '{');
    int cpus = logical_cpus();
    j_num(&root, "probe_version", PROBE_VERSION);
    j_str(&root, "probe", "audiort.c");
    j_str(&root, "os", os_name());
    j_num(&root, "rate", c.rate);
    j_num(&root, "logical_cpus", cpus);
    j_num(&root, "load_pct", c.load_pct);
    j_num(&root, "budget_pct", c.budget_pct);
    j_num(&root, "track_iters", c.track_iters);
#if defined(_WIN32)
    HMODULE winmm = LoadLibraryW(L"winmm.dll");
    typedef UINT(WINAPI *PeriodFn)(UINT);
    PeriodFn begin = winmm ? (PeriodFn)(void *)GetProcAddress(winmm, "timeBeginPeriod") : NULL;
    PeriodFn end = winmm ? (PeriodFn)(void *)GetProcAddress(winmm, "timeEndPeriod") : NULL;
    if (begin) begin(1);
#endif
    /* The sampler starts before any real-time request, so that it never inherits one. */
    Sampler sampler;
    sampler_start(&sampler, c.dpc_interval_ms);
    int granted = 0;
    char err[160];
    double first_period = c.n_buffers ? c.buffers[0] * 1e6 / c.rate : 1000.0;
    void *token = rt_join(first_period, first_period * c.load_pct / 100.0, &granted, err, sizeof err);
    Json rt = j_obj(&root, "rt_priority");
    j_str(&rt, "api", RT_API);
    j_bool(&rt, "granted", granted);
    if (!granted) j_str(&rt, "error", err);
#if !defined(_WIN32) && !defined(__APPLE__)
    j_num(&rt, "priority", c.rt_priority);
    j_num(&rt, "timer_slack_ns", TIMER_SLACK_NS);
#endif
    j_close(&rt, '}');
    sleep_ms((int)(c.dpc_baseline_seconds * 1000));
    atomic_store(&sampler.phase, 1);

    Pacer probe = pacer_open();
    j_bool(&root, "high_res_timer", probe.high_resolution);
    pacer_close(&probe);
    timer_jitter(&c, &root);

    int eff = -1;
    const char *rank_src = "none";
    int cpu = choose_cpu(&eff, &rank_src);
    j_num(&root, "ladder_cpu", cpu);
    j_num(&root, "ladder_cpu_rank", eff);
    j_str(&root, "ladder_cpu_rank_source", rank_src);
    int pinned = cpu >= 0 && pin(cpu);
    j_bool(&root, "ladder_pinned", pinned);
    /* The hot calibration runs for milliseconds without a pause: at normal priority, since a
     * time constraint of one short buffer (macOS) would be broken by it, and demoted. */
    rt_leave(token);
    token = NULL;
    double ns = calibrate(c.calib_reps);
    int hot = max_int(1, (int)lround(c.load_pct / 100.0 * 1e9 / c.rate / ns));
    Json cal = j_obj(&root, "calibration");
    j_num(&cal, "ns_per_stage_sample", ns);
    j_num(&cal, "hot_stages_per_sample", hot);
    j_num(&cal, "ladder_calib_rounds", c.ladder_calib_rounds);
    j_close(&cal, '}');
    if (pinned) pin(-1);

    Pool *pool = pool_new(cpus, c.track_iters, c.max_tracks);
    Json runs_arr;
    j_key(&root, "runs");
    runs_arr = j_open(&out, '[');
    int rt_all = granted;
    for (int r = 0; r < c.runs; r++) {
        Json run = j_item(&runs_arr);
        j_key(&run, "ladder");
        Json lad = j_open(&out, '[');
        if (pinned) pin(cpu);
        for (int i = 0; i < c.n_buffers; i++) {
            int b = c.buffers[i];
            double period_us = b * 1e6 / c.rate;
            int ok = 0;
            rt_leave(token); /* macOS: the time constraint follows the buffer period */
            token = rt_join(period_us, period_us * c.load_pct / 100.0, &ok, err, sizeof err);
            if (!ok) rt_all = 0;
            ladder(&c, b, calibrate_ladder(&c, b, hot), &lad);
        }
        j_close(&lad, ']');
        if (pinned) pin(-1); /* the chain search uses every core */
        rt_leave(token); /* the pool moves this thread to each chain period */
        token = NULL;
        j_key(&run, "chains");
        Json ch = j_open(&out, '[');
        for (int i = 0; i < c.n_chain_buffers; i++) max_tracks(&c, pool, c.chain_buffers[i], &ch);
        j_close(&ch, ']');
        pool_release(pool);
        j_close(&run, '}');
    }
    j_close(&runs_arr, ']');
    j_bool(&root, "rt_priority_every_thread", rt_all && !atomic_load(&pool->rt_refused));
    pool_free(pool);

    atomic_store(&sampler.stop, 1);
    thread_join(sampler.thread);
    j_str(&root, "dpc_source", sampler.source);
    if (sampler.error[0]) j_str(&root, "dpc_error", sampler.error);
    else {
        Json d = j_obj(&root, "dpc");
        phase_json(&d, "baseline", &sampler.phases[0]);
        phase_json(&d, "load", &sampler.phases[1]);
        j_close(&d, '}');
    }
    rt_leave(token);
#if defined(_WIN32)
    if (end) end(1);
#endif
    if (sink == -1.0) j_num(&root, "sink", sink); /* keeps the DSP results observable */
    j_close(&root, '}');
    fwrite(out.s, 1, out.len, stdout);
    free(out.s);
    return 0;
}

