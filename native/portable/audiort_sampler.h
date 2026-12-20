/* audiort_sampler.h: per-CPU time in interrupts and deferred interrupt work for the audio
 * real-time probe (Windows PDH, Linux /proc/stat; macOS reports it as unavailable).
 * Included once by audiort.c (one translation unit, built by build_c). */
#pragma once
/* ------------------------------------------------------------------ 1. driver time sampler */
/* Per-CPU share of time spent in interrupt handlers ("isr") and in deferred interrupt work
 * ("dpc": Windows DPCs, Linux softirqs), sampled every --dpc-interval-ms by a thread. */
typedef struct {
    int samples, invalid;
    double dpc_total_sum, dpc_total_max, isr_total_sum, isr_total_max, queued_sum;
    double dpc_cpu_max, isr_cpu_max;
    char dpc_cpu[64], isr_cpu[64];
} Phase;

typedef struct {
    Phase phases[2];
    atomic_int phase, stop;
    int interval_ms;
    char error[256];
    const char *source;
    Thread thread;
    int started;
} Sampler;

#if !defined(__APPLE__)
static void phase_add(Phase *ps, double dt, double it, double q, int n, const double *dv,
                      const double *iv, char (*names)[64]) {
    ps->samples++;
    ps->dpc_total_sum += dt; if (dt > ps->dpc_total_max) ps->dpc_total_max = dt;
    ps->isr_total_sum += it; if (it > ps->isr_total_max) ps->isr_total_max = it;
    ps->queued_sum += q;
    for (int i = 0; i < n; i++) {
        if (dv[i] > ps->dpc_cpu_max) { ps->dpc_cpu_max = dv[i]; snprintf(ps->dpc_cpu, 64, "%s", names[i]); }
        if (iv[i] > ps->isr_cpu_max) { ps->isr_cpu_max = iv[i]; snprintf(ps->isr_cpu, 64, "%s", names[i]); }
    }
}
#endif

#define MAX_CPUS 1024
#if defined(_WIN32)
#include <pdh.h>
#include <pdhmsg.h>
typedef LONG(WINAPI *PdhOpenFn)(LPCWSTR, DWORD_PTR, PDH_HQUERY *);
typedef LONG(WINAPI *PdhAddFn)(PDH_HQUERY, LPCWSTR, DWORD_PTR, PDH_HCOUNTER *);
typedef LONG(WINAPI *PdhCollectFn)(PDH_HQUERY);
typedef LONG(WINAPI *PdhArrayFn)(PDH_HCOUNTER, DWORD, LPDWORD, LPDWORD, PPDH_FMT_COUNTERVALUE_ITEM_W);
typedef LONG(WINAPI *PdhValueFn)(PDH_HCOUNTER, DWORD, LPDWORD, PPDH_FMT_COUNTERVALUE);
typedef LONG(WINAPI *PdhCloseFn)(PDH_HQUERY);

static THREAD_RET sampler_loop(void *arg) {
    Sampler *s = arg;
    HMODULE pdh = LoadLibraryW(L"pdh.dll");
    if (!pdh) { snprintf(s->error, sizeof s->error, "pdh.dll not available"); return 0; }
    PdhOpenFn open_q = (PdhOpenFn)(void *)GetProcAddress(pdh, "PdhOpenQueryW");
    PdhAddFn add = (PdhAddFn)(void *)GetProcAddress(pdh, "PdhAddEnglishCounterW");
    PdhCollectFn collect = (PdhCollectFn)(void *)GetProcAddress(pdh, "PdhCollectQueryData");
    PdhArrayFn array = (PdhArrayFn)(void *)GetProcAddress(pdh, "PdhGetFormattedCounterArrayW");
    PdhValueFn value = (PdhValueFn)(void *)GetProcAddress(pdh, "PdhGetFormattedCounterValue");
    PdhCloseFn close_q = (PdhCloseFn)(void *)GetProcAddress(pdh, "PdhCloseQuery");
    if (!open_q || !add || !collect || !array || !value || !close_q) {
        snprintf(s->error, sizeof s->error, "pdh.dll lacks a needed function");
        return 0;
    }
    PDH_HQUERY q;
    PDH_HCOUNTER c_dpc, c_isr, c_dpc_t, c_isr_t, c_queued;
    LONG rc = open_q(NULL, 0, &q);
    int opened = rc == 0;
    if (rc == 0) rc = add(q, L"\\Processor Information(*)\\% DPC Time", 0, &c_dpc);
    if (rc == 0) rc = add(q, L"\\Processor Information(*)\\% Interrupt Time", 0, &c_isr);
    if (rc == 0) rc = add(q, L"\\Processor Information(_Total)\\% DPC Time", 0, &c_dpc_t);
    if (rc == 0) rc = add(q, L"\\Processor Information(_Total)\\% Interrupt Time", 0, &c_isr_t);
    if (rc == 0) rc = add(q, L"\\Processor Information(_Total)\\DPCs Queued/sec", 0, &c_queued);
    if (rc == 0) rc = collect(q); /* the first read of a rate counter has no value */
    if (rc != 0) {
        snprintf(s->error, sizeof s->error, "PDH error 0x%08lx", (unsigned long)rc);
        if (opened) close_q(q);
        return 0;
    }
    static char names[MAX_CPUS][64];
    static double dv[MAX_CPUS], iv[MAX_CPUS];
    unsigned char *buf = NULL;
    DWORD cap = 0;
    while (!atomic_load(&s->stop)) {
        sleep_ms(s->interval_ms);
        if ((rc = collect(q)) != 0) break;
        /* A value PDH could not give makes the whole sample invalid: counted, never a 0. */
        PDH_FMT_COUNTERVALUE v;
        double dt = 0, it = 0, qd = 0;
        int valid = value(c_dpc_t, PDH_FMT_DOUBLE, NULL, &v) == 0 && v.CStatus <= PDH_CSTATUS_NEW_DATA;
        dt = v.doubleValue;
        valid = valid && value(c_isr_t, PDH_FMT_DOUBLE, NULL, &v) == 0 && v.CStatus <= PDH_CSTATUS_NEW_DATA;
        it = v.doubleValue;
        valid = valid && value(c_queued, PDH_FMT_DOUBLE, NULL, &v) == 0 && v.CStatus <= PDH_CSTATUS_NEW_DATA;
        qd = v.doubleValue;
        int n = 0;
        for (int kind = 0; kind < 2; kind++) {
            DWORD size = 0, count = 0;
            PDH_HCOUNTER h = kind == 0 ? c_dpc : c_isr;
            rc = array(h, PDH_FMT_DOUBLE, &size, &count, NULL);
            if ((DWORD)rc != PDH_MORE_DATA) break;
            if (size > cap) { free(buf); buf = malloc(size); cap = size; if (!buf) die("out of memory", "pdh"); }
            if ((rc = array(h, PDH_FMT_DOUBLE, &size, &count, (PPDH_FMT_COUNTERVALUE_ITEM_W)buf)) != 0) break;
            PPDH_FMT_COUNTERVALUE_ITEM_W items = (PPDH_FMT_COUNTERVALUE_ITEM_W)buf;
            int k = 0;
            for (DWORD i = 0; i < count && k < MAX_CPUS; i++) {
                if (wcsstr(items[i].szName, L"_Total")) continue;
                if (items[i].FmtValue.CStatus > PDH_CSTATUS_NEW_DATA) valid = 0;
                char name[64];
                WideCharToMultiByte(CP_UTF8, 0, items[i].szName, -1, name, 64, NULL, NULL);
                if (kind == 0) { snprintf(names[k], 64, "%s", name); dv[k] = items[i].FmtValue.doubleValue; k++; continue; }
                /* interrupt time by the instance name, not by position in the DPC array */
                int at = -1;
                for (int j = 0; j < n && at < 0; j++) if (strcmp(names[j], name) == 0) at = j;
                if (at < 0) valid = 0; else iv[at] = items[i].FmtValue.doubleValue;
                k++;
            }
            if (kind == 1 && k != n) valid = 0;
            n = kind == 0 ? k : n;
            rc = 0;
        }
        if (rc != 0) break;
        if (!valid) { s->phases[atomic_load(&s->phase)].invalid++; continue; }
        phase_add(&s->phases[atomic_load(&s->phase)], dt, it, qd, n, dv, iv, names);
    }
    if (rc != 0) snprintf(s->error, sizeof s->error, "PDH error 0x%08lx", (unsigned long)rc);
    free(buf);
    close_q(q);
    return 0;
}
#elif defined(__APPLE__)
static THREAD_RET sampler_loop(void *arg) {
    Sampler *s = arg;
    snprintf(s->error, sizeof s->error, "per-CPU interrupt time is not readable on macOS without root");
    return 0;
}
#else
typedef struct { unsigned long long irq, softirq, total; } Cpu;

/* Reads /proc/stat: line 0 is the total, then cpuN; returns the CPU count and the softirq count.
 * The counters are in USER_HZ ticks (10 ms): over a 250 ms sample one CPU's share moves in steps
 * of 4 points, and irq stays 0 on kernels built without CONFIG_IRQ_TIME_ACCOUNTING. Softirq time
 * includes network, timer, RCU and block work, not only what a driver defers. */
static int read_stat(Cpu *cpus, int *ids, unsigned long long *softirqs) {
    FILE *f = fopen("/proc/stat", "r");
    if (!f) return -1;
    char line[1024];
    int n = 0;
    *softirqs = 0;
    while (fgets(line, sizeof line, f)) {
        if (strncmp(line, "cpu", 3) == 0) {
            unsigned long long v[10] = {0};
            int id = -1;
            char *p = line + 3;
            if (*p != ' ') id = (int)strtol(p, &p, 10);
            for (int i = 0; i < 10; i++) v[i] = strtoull(p, &p, 10);
            if (n >= MAX_CPUS + 1) break;
            unsigned long long total = 0;
            for (int i = 0; i < 8; i++) total += v[i]; /* user..steal; guest is inside user */
            cpus[n] = (Cpu){v[5], v[6], total};
            ids[n++] = id;
        } else if (strncmp(line, "softirq ", 8) == 0) {
            *softirqs = strtoull(line + 8, NULL, 10);
        }
    }
    fclose(f);
    return n;
}

static double share(unsigned long long a1, unsigned long long a0, unsigned long long t1, unsigned long long t0) {
    return t1 > t0 ? 100.0 * (double)(a1 - a0) / (double)(t1 - t0) : 0.0;
}

static THREAD_RET sampler_loop(void *arg) {
    Sampler *s = arg;
    static Cpu prev[MAX_CPUS + 1], cur[MAX_CPUS + 1];
    static int ids[MAX_CPUS + 1];
    static char names[MAX_CPUS][64];
    static double dv[MAX_CPUS], iv[MAX_CPUS];
    unsigned long long sq0, sq1;
    int n = read_stat(prev, ids, &sq0);
    if (n < 2) { snprintf(s->error, sizeof s->error, "/proc/stat not readable"); return 0; }
    int64_t t0 = now_ticks();
    while (!atomic_load(&s->stop)) {
        sleep_ms(s->interval_ms);
        int m = read_stat(cur, ids, &sq1);
        int64_t t1 = now_ticks();
        if (m != n) { snprintf(s->error, sizeof s->error, "/proc/stat changed its CPU count"); return 0; }
        for (int i = 1; i < n; i++) {
            snprintf(names[i - 1], 64, "cpu%d", ids[i]);
            dv[i - 1] = share(cur[i].softirq, prev[i].softirq, cur[i].total, prev[i].total);
            iv[i - 1] = share(cur[i].irq, prev[i].irq, cur[i].total, prev[i].total);
        }
        double dt = share(cur[0].softirq, prev[0].softirq, cur[0].total, prev[0].total);
        double it = share(cur[0].irq, prev[0].irq, cur[0].total, prev[0].total);
        double seconds = ticks_to_us(t1 - t0) / 1e6;
        phase_add(&s->phases[atomic_load(&s->phase)], dt, it, seconds > 0 ? (double)(sq1 - sq0) / seconds : 0, n - 1, dv, iv, names);
        memcpy(prev, cur, sizeof(Cpu) * (size_t)n);
        sq0 = sq1;
        t0 = t1;
    }
    return 0;
}
#endif

static const char *SAMPLER_SOURCE =
#if defined(_WIN32)
    "pdh_processor_information";
#elif defined(__APPLE__)
    "none";
#else
    "proc_stat_irq_softirq";
#endif

static void sampler_start(Sampler *s, int interval_ms) {
    memset(s, 0, sizeof *s);
    s->interval_ms = interval_ms;
    s->source = SAMPLER_SOURCE;
    for (int i = 0; i < 2; i++) { s->phases[i].dpc_cpu_max = -1; s->phases[i].isr_cpu_max = -1; }
    s->thread = thread_start(sampler_loop, s);
    s->started = 1;
}

static void phase_json(Json *parent, const char *key, const Phase *ps) {
    Json j = j_obj(parent, key);
    j_num(&j, "samples", ps->samples);
    j_num(&j, "invalid_samples", ps->invalid);
    if (ps->samples > 0) {
        j_num(&j, "dpc_total_avg_pct", ps->dpc_total_sum / ps->samples);
        j_num(&j, "dpc_total_max_pct", ps->dpc_total_max);
        j_num(&j, "dpc_cpu_max_pct", ps->dpc_cpu_max);
        j_str(&j, "dpc_cpu_max_instance", ps->dpc_cpu);
        j_num(&j, "isr_total_avg_pct", ps->isr_total_sum / ps->samples);
        j_num(&j, "isr_total_max_pct", ps->isr_total_max);
        j_num(&j, "isr_cpu_max_pct", ps->isr_cpu_max);
        j_str(&j, "isr_cpu_max_instance", ps->isr_cpu);
        j_num(&j, "dpcs_queued_per_s_avg", ps->queued_sum / ps->samples);
    }
    j_close(&j, '}');
}

