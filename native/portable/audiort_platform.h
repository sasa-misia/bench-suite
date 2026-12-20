/* audiort_platform.h: what differs between Windows, Linux and macOS for the audio real-time
 * probe - clock, absolute-time sleep, real-time scheduling, CPU choice and pinning, threads.
 * Included once by audiort.c (one translation unit, built by build_c). */
#pragma once
#if !defined(_WIN32) && !defined(__APPLE__) && !defined(__linux__)
#error "audiort: Windows, macOS and Linux only (the probe reports any other system as none of them)"
#endif
#include <stdatomic.h>
#include <stdint.h>

#if defined(_WIN32)
#undef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00 /* Windows 10: high-resolution waitable timers */
#include <windows.h>
#else
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <unistd.h>
#if defined(__linux__)
#include <sys/prctl.h>
#endif
#if defined(__APPLE__)
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <mach/thread_policy.h>
#endif
#endif

/* A pause inside spin loops: leaves the core's other hardware thread its share. */
#if defined(__x86_64__) || defined(__i386__)
#define cpu_relax() __builtin_ia32_pause()
#elif defined(__aarch64__)
#define cpu_relax() __asm__ __volatile__("yield")
#else
#define cpu_relax() ((void)0)
#endif

/* ------------------------------------------------------------------ clock and pacing */
#if defined(_WIN32)
static double qpc_us;
static int64_t now_ticks(void) { LARGE_INTEGER t; QueryPerformanceCounter(&t); return t.QuadPart; }
static double ticks_to_us(int64_t t) { return (double)t * qpc_us; }
static int64_t us_to_ticks(double us) { return (int64_t)llround(us / qpc_us); }
static void clock_init(void) { LARGE_INTEGER f; QueryPerformanceFrequency(&f); qpc_us = 1e6 / (double)f.QuadPart; }
#elif defined(__APPLE__)
static double mach_us;
static int64_t now_ticks(void) { return (int64_t)mach_absolute_time(); }
static double ticks_to_us(int64_t t) { return (double)t * mach_us; }
static int64_t us_to_ticks(double us) { return (int64_t)llround(us / mach_us); }
static void clock_init(void) {
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    mach_us = (double)tb.numer / (double)tb.denom / 1000.0;
}
#else
static int64_t now_ticks(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}
static double ticks_to_us(int64_t t) { return (double)t / 1000.0; }
static int64_t us_to_ticks(double us) { return (int64_t)llround(us * 1000.0); }
static void clock_init(void) {}
#endif

typedef struct {
#if defined(_WIN32)
    HANDLE timer;
#endif
    int high_resolution;
} Pacer;

#if defined(_WIN32)
#ifndef CREATE_WAITABLE_TIMER_HIGH_RESOLUTION
#define CREATE_WAITABLE_TIMER_HIGH_RESOLUTION 0x2
#endif
static Pacer pacer_open(void) {
    Pacer p;
    p.timer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
    p.high_resolution = p.timer != NULL;
    if (!p.timer) p.timer = CreateWaitableTimerExW(NULL, NULL, 0, TIMER_ALL_ACCESS);
    if (!p.timer) die("CreateWaitableTimerExW", "failed");
    return p;
}
static void pacer_close(Pacer *p) { CloseHandle(p->timer); }
/* Sleeps until the clock reads `target`; returns the wake-up lateness in microseconds. */
static double wait_until(Pacer *p, int64_t target) {
    int64_t remaining = target - now_ticks();
    if (remaining > 0) {
        LARGE_INTEGER due;
        due.QuadPart = -(LONGLONG)(ticks_to_us(remaining) * 10.0); /* relative, 100 ns units */
        if (due.QuadPart < 0) {
            if (!SetWaitableTimer(p->timer, &due, 0, NULL, NULL, FALSE)) die("SetWaitableTimer", "failed");
            WaitForSingleObject(p->timer, INFINITE);
        }
    }
    return ticks_to_us(now_ticks() - target);
}
#else
static Pacer pacer_open(void) { Pacer p = {1}; return p; }
static void pacer_close(Pacer *p) { (void)p; }
static double wait_until(Pacer *p, int64_t target) {
    (void)p;
#if defined(__APPLE__)
    if (target > now_ticks()) mach_wait_until((uint64_t)target);
#else
    struct timespec ts = {(time_t)(target / 1000000000LL), (long)(target % 1000000000LL)};
    int rc;
    while ((rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, NULL)) == EINTR) {}
    if (rc != 0) die("clock_nanosleep", strerror(rc));
#endif
    return ticks_to_us(now_ticks() - target);
}
#endif

/* ------------------------------------------------------------------ real-time scheduling */
static const char *RT_API =
#if defined(_WIN32)
    "mmcss_pro_audio";
#elif defined(__APPLE__)
    "time_constraint";
#else
    "sched_fifo";
#endif

static int rt_priority_arg;

#if defined(_WIN32)
typedef HANDLE(WINAPI *AvSetFn)(LPCWSTR, LPDWORD);
typedef BOOL(WINAPI *AvRevertFn)(HANDLE);
static AvSetFn av_set;
static AvRevertFn av_revert;
static void rt_init(void) {
    HMODULE avrt = LoadLibraryW(L"avrt.dll");
    if (avrt) {
        av_set = (AvSetFn)(void *)GetProcAddress(avrt, "AvSetMmThreadCharacteristicsW");
        av_revert = (AvRevertFn)(void *)GetProcAddress(avrt, "AvRevertMmThreadCharacteristics");
    }
}
#elif defined(__linux__)
/* Timer slack: the kernel may delay a normal thread's wake-up by up to 50 us to merge timers
 * (none for real-time threads). 1 ns, set for this process's threads only, so that a refused
 * real-time request does not add the slack to every measured wake-up. */
#define TIMER_SLACK_NS 1
static void rt_init(void) {
    if (prctl(PR_SET_TIMERSLACK, TIMER_SLACK_NS, 0, 0, 0) != 0) die("prctl PR_SET_TIMERSLACK", strerror(errno));
}
#else
static void rt_init(void) {}
#endif

/* Asks real-time scheduling for the calling thread, for callbacks of `period_us` that compute
 * about `compute_us`. Returns a token for rt_leave, writes 1/0 to *granted and the reason of a
 * refusal to `err`. */
static void *rt_join(double period_us, double compute_us, int *granted, char *err, size_t errlen) {
    err[0] = 0;
#if defined(_WIN32)
    (void)period_us; (void)compute_us;
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
    if (!av_set) { snprintf(err, errlen, "avrt.dll not available"); *granted = 0; return NULL; }
    DWORD idx = 0;
    HANDLE h = av_set(L"Pro Audio", &idx);
    *granted = h != NULL;
    if (!h) snprintf(err, errlen, "AvSetMmThreadCharacteristicsW error %lu", GetLastError());
    return h;
#elif defined(__APPLE__)
    struct thread_time_constraint_policy pol;
    double ticks_per_us = 1.0 / mach_us;
    pol.period = (uint32_t)(period_us * ticks_per_us);
    pol.computation = (uint32_t)(compute_us * ticks_per_us);
    pol.constraint = (uint32_t)(period_us * ticks_per_us);
    pol.preemptible = 1;
    kern_return_t kr = thread_policy_set(pthread_mach_thread_np(pthread_self()),
        THREAD_TIME_CONSTRAINT_POLICY, (thread_policy_t)&pol, THREAD_TIME_CONSTRAINT_POLICY_COUNT);
    *granted = kr == KERN_SUCCESS;
    if (!*granted) snprintf(err, errlen, "thread_policy_set error %d", kr);
    return NULL;
#else
    (void)period_us; (void)compute_us;
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = rt_priority_arg;
    int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    *granted = rc == 0;
    if (rc != 0) snprintf(err, errlen, "SCHED_FIFO %d: %s", rt_priority_arg, strerror(rc));
    return NULL;
#endif
}

/* Back to normal scheduling (Windows: the token of rt_join; elsewhere the thread itself). */
static void rt_leave(void *token) {
#if defined(_WIN32)
    if (token && av_revert) av_revert((HANDLE)token);
#elif defined(__APPLE__)
    (void)token;
    thread_standard_policy_data_t std = {0};
    thread_policy_set(pthread_mach_thread_np(pthread_self()), THREAD_STANDARD_POLICY,
                      (thread_policy_t)&std, THREAD_STANDARD_POLICY_COUNT);
#else
    (void)token;
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    pthread_setschedparam(pthread_self(), SCHED_OTHER, &sp);
#endif
}

/* ------------------------------------------------------------------ CPUs and pinning */
static int logical_cpus(void) {
#if defined(_WIN32)
    return (int)GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
#else
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    return n > 0 ? (int)n : 1;
#endif
}

/* The ladder runs on one fixed fastest core so that calibration and measured callbacks see the
 * same core (on hybrid CPUs an efficiency core is about 2x slower), not CPU 0, which takes most
 * interrupts: the second fastest core when there is one. Returns -1 where the system offers no
 * way to pin a thread (macOS) or to tell the cores apart; `rank_src` says what ranked them. */
#if defined(_WIN32)
static int choose_cpu(int *efficiency, const char **rank_src) {
    *rank_src = "efficiency_class";
    DWORD len = 0;
    GetLogicalProcessorInformationEx(RelationProcessorCore, NULL, &len);
    if (len == 0) die("GetLogicalProcessorInformationEx", "no size");
    unsigned char *buf = malloc(len);
    if (!buf) die("out of memory", "cores");
    if (!GetLogicalProcessorInformationEx(RelationProcessorCore, (PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX)buf, &len))
        die("GetLogicalProcessorInformationEx", "failed");
    int best = -1, count = 0;
    uint64_t masks[2] = {0, 0};
    for (int pass = 0; pass < 2; pass++) {
        for (DWORD off = 0; off < len;) {
            unsigned char *rec = buf + off;
            int32_t relation, size;
            memcpy(&relation, rec, 4);
            memcpy(&size, rec + 4, 4);
            if (relation == RelationProcessorCore) {
                /* PROCESSOR_RELATIONSHIP: EfficiencyClass@9, GroupMask[0]: Mask@32, Group@40 */
                int eff = rec[9];
                uint64_t mask;
                uint16_t group;
                memcpy(&mask, rec + 32, 8);
                memcpy(&group, rec + 40, 2);
                if (group == 0 && mask != 0) {
                    if (pass == 0 && eff > best) best = eff;
                    if (pass == 1 && eff == best && count < 2) masks[count++] = mask;
                }
            }
            if (size <= 0) break;
            off += (DWORD)size;
        }
    }
    free(buf);
    *efficiency = best;
    if (count == 0) return -1;
    uint64_t chosen = count > 1 ? masks[1] : masks[0];
    int bit = 0;
    while (!(chosen & 1)) { chosen >>= 1; bit++; }
    return bit > 63 ? -1 : bit;
}
#elif defined(__APPLE__)
static int choose_cpu(int *efficiency, const char **rank_src) {
    *efficiency = -1;
    *rank_src = "none";
    return -1;
}
#else
static long read_long(const char *fmt, int cpu) {
    char path[160];
    snprintf(path, sizeof path, fmt, cpu);
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    long v = -1;
    if (fscanf(f, "%ld", &v) != 1) v = -1;
    fclose(f);
    return v;
}
/* Rank: cpu_capacity (ARM and hybrid x86 kernels) else cpuinfo_max_freq; one CPU per core
 * (the first of its thread siblings). Assumed: online CPUs are numbered 0..n-1. With
 * cpuinfo_max_freq only the "preferred" cores of the highest turbo tie for best, so the choice
 * can differ from Windows, which ranks whole core classes; the JSON names the source. */
static int choose_cpu(int *efficiency, const char **rank_src) {
    int n = logical_cpus(), count = 0, picked[2] = {-1, -1};
    const char *cap = "/sys/devices/system/cpu/cpu%d/cpu_capacity";
    const char *freq = "/sys/devices/system/cpu/cpu%d/cpufreq/cpuinfo_max_freq";
    const char *src = read_long(cap, 0) >= 0 ? cap : read_long(freq, 0) >= 0 ? freq : NULL;
    *rank_src = src == cap ? "cpu_capacity" : src == freq ? "cpuinfo_max_freq" : "none";
    long best = -1;
    for (int i = 0; i < n; i++) { long r = src ? read_long(src, i) : 0; if (r > best) best = r; }
    for (int i = 0; i < n && count < 2; i++) {
        long r = src ? read_long(src, i) : 0;
        long sib = read_long("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list", i);
        if (r == best && (sib < 0 || sib == i)) picked[count++] = i;
    }
    *efficiency = src ? (int)best : -1;
    if (count == 0) return -1;
    return count > 1 ? picked[1] : picked[0];
}
#endif

/* Pins the calling thread to `cpu` (or releases it with -1). Returns 1 when it took effect. */
static int pin(int cpu) {
#if defined(_WIN32)
    static DWORD_PTR previous = 0;
    if (cpu < 0) { if (previous) SetThreadAffinityMask(GetCurrentThread(), previous); return 1; }
    DWORD_PTR old = SetThreadAffinityMask(GetCurrentThread(), (DWORD_PTR)1 << cpu);
    if (!old) return 0;
    if (!previous) previous = old;
    return 1;
#elif defined(__APPLE__)
    (void)cpu;
    return 0;
#else
    static cpu_set_t previous;
    static int saved = 0;
    if (cpu < 0) return saved ? pthread_setaffinity_np(pthread_self(), sizeof previous, &previous) == 0 : 1;
    if (cpu >= CPU_SETSIZE) return 0;
    if (!saved) {
        if (pthread_getaffinity_np(pthread_self(), sizeof previous, &previous) != 0) return 0;
        saved = 1;
    }
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    return pthread_setaffinity_np(pthread_self(), sizeof set, &set) == 0;
#endif
}

/* ------------------------------------------------------------------ threads and events */
#if defined(_WIN32)
typedef HANDLE Thread;
typedef HANDLE Event;
static Event event_new(void) { HANDLE h = CreateEventW(NULL, FALSE, FALSE, NULL); if (!h) die("CreateEvent", "failed"); return h; }
static void event_set(Event *e) { SetEvent(*e); }
static void event_wait(Event *e) { WaitForSingleObject(*e, INFINITE); }
static void event_free(Event *e) { CloseHandle(*e); }
#define THREAD_RET DWORD WINAPI
static Thread thread_start(LPTHREAD_START_ROUTINE fn, void *arg) {
    HANDLE h = CreateThread(NULL, 0, fn, arg, 0, NULL);
    if (!h) die("CreateThread", "failed");
    return h;
}
static void thread_join(Thread t) { WaitForSingleObject(t, INFINITE); CloseHandle(t); }
static void sleep_ms(int ms) { Sleep((DWORD)ms); }
#else
typedef pthread_t Thread;
typedef struct { pthread_mutex_t m; pthread_cond_t c; int set; } Event;
static Event event_new(void) {
    Event e;
    pthread_mutex_init(&e.m, NULL);
    pthread_cond_init(&e.c, NULL);
    e.set = 0;
    return e;
}
static void event_set(Event *e) { pthread_mutex_lock(&e->m); e->set = 1; pthread_cond_signal(&e->c); pthread_mutex_unlock(&e->m); }
static void event_wait(Event *e) {
    pthread_mutex_lock(&e->m);
    while (!e->set) pthread_cond_wait(&e->c, &e->m);
    e->set = 0;
    pthread_mutex_unlock(&e->m);
}
static void event_free(Event *e) { pthread_mutex_destroy(&e->m); pthread_cond_destroy(&e->c); }
#define THREAD_RET void *
static Thread thread_start(void *(*fn)(void *), void *arg) {
    pthread_t t;
    if (pthread_create(&t, NULL, fn, arg) != 0) die("pthread_create", "failed");
    return t;
}
static void thread_join(Thread t) { pthread_join(t, NULL); }
static void sleep_ms(int ms) { struct timespec ts = {ms / 1000, (long)(ms % 1000) * 1000000L}; nanosleep(&ts, NULL); }
#endif

