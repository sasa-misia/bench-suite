/* Portable memory probe for bench-suite (Linux, macOS): load-to-use latency ladder by pointer
 * chase over a random single-cycle chain (Sattolo) of 64-byte nodes, plus sequential read
 * bandwidth on 1 and N threads. Same JSON document and the same workload as
 * native/windows/MemProbe.cs, so one parser serves both and read_1t/read_nt mean the same on
 * every OS:
 * - latency: one chain per ladder size, warmed with min(nodes, 2^20) steps, then each run chases
 *   in chunks of 2^16 steps until at least min_ms have passed;
 * - bandwidth: buffer of bw_mb x 10^6 bytes, scalar 64-bit loads with 8 independent
 *   accumulators (no SIMD: the .NET Framework JIT does not vectorise the C# loop), one warm-up
 *   pass, then each run's time = latest thread end - earliest thread start, every thread
 *   timing its own loop after all threads exist. Threads are not pinned (no portable API), so
 *   "pinned" is false.
 * Built on demand with `zig cc -O2` (core/native.py). Prints ONE JSON document. */
#define _GNU_SOURCE
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <pthread/qos.h>
#include <sys/sysctl.h>
#else
#include <sys/resource.h>
#endif

#define PROBE_VERSION 3
#define NODE_BYTES 64
#define CHUNK_STEPS (1L << 16) /* accesses between two clock reads */
#define WARM_STEPS (1L << 20)  /* accesses before timing a ladder point */
#define BYTES_PER_MB 1000000L  /* MB = 10^6 bytes, as MemProbe.cs */
typedef struct node { struct node *next; char pad[NODE_BYTES - sizeof(struct node *)]; } node;

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint64_t rng_state = 0x9E3779B97F4A7C15ull; /* fixed seed: reproducible chains */
static uint64_t rng(void) { /* xorshift64* */
    rng_state ^= rng_state >> 12; rng_state ^= rng_state << 25; rng_state ^= rng_state >> 27;
    return rng_state * 0x2545F4914F6CDD1Dull;
}

static long arg_long(int argc, char **argv, const char *name, long fallback) {
    for (int i = 1; i + 1 < argc; i++) if (strcmp(argv[i], name) == 0) return atol(argv[i + 1]);
    return fallback;
}

static void die(const char *what) {
    fprintf(stderr, "memprobe: %s\n", what);
    exit(3);
}

static volatile uintptr_t sink; /* defeats dead-code elimination of the chase and the reads */

/* Link `count` nodes into one random cycle (Sattolo's algorithm). */
static void build_chain(node *nodes, size_t count) {
    size_t *order = malloc(count * sizeof(size_t));
    if (!order) die("out of memory building the chain");
    for (size_t i = 0; i < count; i++) order[i] = i;
    for (size_t i = count - 1; i > 0; i--) { /* j in [0, i): one cycle through every node */
        size_t j = (size_t)(rng() % i);
        size_t t = order[i]; order[i] = order[j]; order[j] = t;
    }
    for (size_t i = 0; i < count; i++) nodes[order[i]].next = &nodes[order[(i + 1) % count]];
    free(order);
}

static node *chase(node *p, long steps) {
    for (long i = 0; i < steps; i++) p = p->next;
    return p;
}

/* Average ns per dependent load, chasing in chunks until at least min_ms have passed. */
static double chase_ns(node *start, double min_ms) {
    node *p = start;
    long steps = 0;
    double t0 = now_s(), dt = 0.0;
    while (dt * 1e3 < min_ms) {
        p = chase(p, CHUNK_STEPS);
        steps += CHUNK_STEPS;
        dt = now_s() - t0;
    }
    sink += (uintptr_t)p;
    return dt * 1e9 / (double)steps;
}

/* A one-shot start gate for the read threads (macOS has no pthread_barrier_t). */
typedef struct { pthread_mutex_t lock; pthread_cond_t open; int waiting, total; } gate;

static void gate_wait(gate *g) {
    pthread_mutex_lock(&g->lock);
    if (++g->waiting == g->total) pthread_cond_broadcast(&g->open);
    else while (g->waiting < g->total) pthread_cond_wait(&g->open, &g->lock);
    pthread_mutex_unlock(&g->lock);
}

/* Scalar 64-bit loads with 8 independent accumulators, as SumRange in MemProbe.cs. The
 * volatile pointer keeps every load a separate 64-bit load (no SLP vectorisation or merging);
 * the pragma keeps the loop vectoriser and interleaver off. */
static uint64_t sum_words(const volatile uint64_t *data, size_t count) {
    uint64_t s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, s5 = 0, s6 = 0, s7 = 0;
    size_t i = 0;
#pragma clang loop vectorize(disable) interleave(disable)
    for (; i + 8 <= count; i += 8) {
        s0 += data[i]; s1 += data[i + 1]; s2 += data[i + 2]; s3 += data[i + 3];
        s4 += data[i + 4]; s5 += data[i + 5]; s6 += data[i + 6]; s7 += data[i + 7];
    }
    for (; i < count; i++) s0 += data[i];
    return s0 + s1 + s2 + s3 + s4 + s5 + s6 + s7;
}

typedef struct { const uint64_t *data; size_t words; gate *start; double t0, t1; } read_job;

static void *read_worker(void *arg) {
    read_job *job = arg;
    if (job->start) gate_wait(job->start);
    job->t0 = now_s();
    uint64_t sum = sum_words(job->data, job->words);
    job->t1 = now_s();
    sink += (uintptr_t)sum;
    return NULL;
}

/* GB/s (10^9 bytes) of one pass over `words` words split in contiguous slices like
 * MemProbe.cs: thread t reads [words * t / threads, words * (t + 1) / threads). */
static double read_gbs(const uint64_t *buf, size_t words, int threads) {
    read_job *jobs = calloc((size_t)threads, sizeof(read_job));
    pthread_t *tid = calloc((size_t)threads, sizeof(pthread_t));
    if (!jobs || !tid) die("out of memory for the read threads");
    gate start = {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, 0, threads};
    for (int t = 0; t < threads; t++) {
        size_t lo = words * (size_t)t / (size_t)threads, hi = words * (size_t)(t + 1) / (size_t)threads;
        jobs[t] = (read_job){buf + lo, hi - lo, threads > 1 ? &start : NULL, 0.0, 0.0};
    }
    if (threads == 1) {
        read_worker(&jobs[0]); /* as MemProbe.cs: the 1-thread pass runs on the main thread */
    } else {
        for (int t = 0; t < threads; t++)
            if (pthread_create(&tid[t], NULL, read_worker, &jobs[t]) != 0)
                die("cannot start a read thread"); /* a missing thread would corrupt the total */
        for (int t = 0; t < threads; t++) pthread_join(tid[t], NULL);
    }
    double first = jobs[0].t0, last = jobs[0].t1;
    for (int t = 1; t < threads; t++) {
        if (jobs[t].t0 < first) first = jobs[t].t0;
        if (jobs[t].t1 > last) last = jobs[t].t1;
    }
    free(jobs);
    free(tid);
    return (double)(words * sizeof(uint64_t)) / (last - first) / 1e9;
}

static void read_series(const uint64_t *buf, size_t words, int threads, long runs) {
    read_gbs(buf, words, threads); /* warm-up, as MemProbe.cs */
    for (long r = 0; r < runs; r++) printf("%s%.3f", r ? "," : "", read_gbs(buf, words, threads));
}

static void print_caches(void) {
    printf("\"caches\":[");
    int first = 1;
#ifdef __APPLE__
    const char *names[][2] = {{"hw.perflevel0.l1dcachesize", "hw.l1dcachesize"},
                              {"hw.perflevel0.l2cachesize", "hw.l2cachesize"},
                              {"hw.perflevel0.l3cachesize", "hw.l3cachesize"}};
    for (int lvl = 0; lvl < 3; lvl++) {
        int64_t size = 0; size_t len = sizeof(size);
        if (sysctlbyname(names[lvl][0], &size, &len, NULL, 0) != 0 || size <= 0) {
            len = sizeof(size);
            if (sysctlbyname(names[lvl][1], &size, &len, NULL, 0) != 0 || size <= 0) continue;
        }
        printf("%s{\"level\":%d,\"type\":\"%s\",\"size_kb\":%lld}", first ? "" : ",", lvl + 1,
               lvl == 0 ? "data" : "unified", (long long)(size / 1024));
        first = 0;
    }
#else
    for (int idx = 0; idx < 16; idx++) {
        char path[128], type[32] = "", size[32] = "";
        int level = 0;
        FILE *f;
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu0/cache/index%d/level", idx);
        if (!(f = fopen(path, "r"))) break;
        if (fscanf(f, "%d", &level) != 1) level = 0;
        fclose(f);
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu0/cache/index%d/type", idx);
        if ((f = fopen(path, "r"))) { if (fscanf(f, "%31s", type) != 1) type[0] = 0; fclose(f); }
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu0/cache/index%d/size", idx);
        if ((f = fopen(path, "r"))) { if (fscanf(f, "%31s", size) != 1) size[0] = 0; fclose(f); }
        long kb = atol(size);
        if (strchr(size, 'M')) kb *= 1024;
        if (level <= 0 || kb <= 0 || strcmp(type, "Instruction") == 0) continue;
        printf("%s{\"level\":%d,\"type\":\"%s\",\"size_kb\":%ld}", first ? "" : ",", level,
               strcmp(type, "Data") == 0 ? "data" : "unified", kb);
        first = 0;
    }
#endif
    printf("],");
}

/* Priority of the calling thread (the one that times the latency). macOS: the classes open to every
 * program. Linux: nice, which most systems refuse to raise without administrator rights; with the
 * kernel's autogroup on it counts only among programs of the same session (sched(7)).
 * Setters return 0 or an error number; what was given is read back. */
#ifdef __APPLE__
typedef qos_class_t level;
static level level_now(void) { return qos_class_self(); }
static int level_set(level to) {
    if (to == QOS_CLASS_UNSPECIFIED) to = QOS_CLASS_DEFAULT; /* it cannot be asked for */
    return pthread_set_qos_class_self_np(to, 0);
}
static level level_high(long nice) { (void)nice; return QOS_CLASS_USER_INTERACTIVE; }
static int is_high(level now, long nice) { (void)nice; return now == QOS_CLASS_USER_INTERACTIVE; }
static void level_name(level now, long nice, char *out, size_t size) {
    int plain = now == QOS_CLASS_DEFAULT || now == QOS_CLASS_USER_INITIATED || now == QOS_CLASS_UNSPECIFIED;
    if (is_high(now, nice) || plain) snprintf(out, size, "%s", plain ? "normal" : "high");
    else snprintf(out, size, "qos 0x%x", (unsigned)now);
}
#else
typedef int level;
static level level_now(void) { return getpriority(PRIO_PROCESS, 0); } /* 0: this thread */
static int level_set(level to) { return setpriority(PRIO_PROCESS, 0, to) == 0 ? 0 : errno; }
static level level_high(long nice) { return (level)nice; }
static int is_high(level now, long nice) { return now <= nice; }
static void level_name(level now, long nice, char *out, size_t size) {
    if (is_high(now, nice) || now == 0) snprintf(out, size, "%s", now ? "high" : "normal");
    else snprintf(out, size, "nice %d", now);
}
#endif

int main(int argc, char **argv) {
    long min_kb = arg_long(argc, argv, "--min-kb", 16), max_kb = arg_long(argc, argv, "--max-kb", 262144);
    long steps = arg_long(argc, argv, "--steps", 2), runs = arg_long(argc, argv, "--runs", 3);
    double min_ms = (double)arg_long(argc, argv, "--min-ms", 100);
    long bw_mb = arg_long(argc, argv, "--bw-mb", 256), bw_runs = arg_long(argc, argv, "--bw-runs", 3);
    long logical = sysconf(_SC_NPROCESSORS_ONLN);
    if (logical < 1) die("cannot read the CPU count");
    if (min_kb < 1 || max_kb < min_kb || bw_mb < 1 || runs < 1 || bw_runs < 1 || steps < 1)
        die("bad arguments");
    size_t max_nodes = (size_t)max_kb * 1024 / NODE_BYTES;
    node *nodes = NULL;
    if (posix_memalign((void **)&nodes, 4096, max_nodes * NODE_BYTES) != 0) return 2;
    printf("{\"probe\":\"MemProbe\",\"version\":%d,\"node_bytes\":%d,", PROBE_VERSION, NODE_BYTES);
    printf("\"cpu\":{\"logical\":%ld,\"pinned\":false,\"builder\":\"portable C\"},", logical);
    print_caches();
    long nice = arg_long(argc, argv, "--nice", 0); /* 0: not asked */
    level start = level_now();
    int raised = 0;
    if (nice < 0) {
        char given[32];
        int rc = is_high(start, nice) ? 0 : level_set(level_high(nice));
        raised = is_high(level_now(), nice) && !is_high(start, nice);
        level_name(level_now(), nice, given, sizeof given);
        printf("\"priority\":{\"given\":\"%s\",\"error\":\"%s\"},", given, rc ? strerror(rc) : "");
    }
    printf("\"ladder\":[");
    int first = 1;
    for (long k = 0;; k++) {
        /* `steps` sizes per doubling, rounded down to whole nodes */
        size_t bytes = (size_t)((double)min_kb * 1024.0 * pow(2.0, (double)k / (double)steps));
        bytes = bytes / NODE_BYTES * NODE_BYTES;
        if (bytes > (size_t)max_kb * 1024) break;
        size_t count = bytes / NODE_BYTES;
        build_chain(nodes, count);
        node *warm = chase(&nodes[0], (long)count < WARM_STEPS ? (long)count : WARM_STEPS);
        sink += (uintptr_t)warm;
        printf("%s{\"bytes\":%zu,\"ns\":[", first ? "" : ",", bytes);
        for (long r = 0; r < runs; r++) printf("%s%.3f", r ? "," : "", chase_ns(&nodes[0], min_ms));
        printf("]}");
        first = 0;
    }
    free(nodes);
    /* The bandwidth runs as the probe was started: as in older runs, before it asked for more. */
    if (raised && (level_set(start) != 0 || is_high(level_now(), nice))) die("cannot go back to the starting priority");
    size_t words = (size_t)bw_mb * BYTES_PER_MB / sizeof(uint64_t);
    uint64_t *buf = NULL;
    if (posix_memalign((void **)&buf, 4096, words * sizeof(uint64_t)) != 0) return 2;
    for (size_t i = 0; i < words; i++) buf[i] = i; /* touch every page before timing */
    printf("],\"read_bw\":{\"buffer_mb\":%ld,\"gbs_1t\":[", bw_mb);
    read_series(buf, words, 1, bw_runs);
    printf("],\"threads_nt\":%ld,\"gbs_nt\":[", logical);
    read_series(buf, words, (int)logical, bw_runs);
    printf("]},\"checksum\":%lu}\n", (unsigned long)(sink & 0xFFFF));
    free(buf);
    return 0;
}
