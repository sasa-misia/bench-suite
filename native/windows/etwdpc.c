/* etwdpc: how long each driver's DPCs and interrupt handlers (ISRs) run, from the Windows kernel
 * trace (ETW) - what LatencyMon shows, with what ships with Windows and nothing installed.
 *
 * Needs an administrator: it starts a kernel trace session of its own name (a "system logger"
 * session, Windows 8+, so it never touches the "NT Kernel Logger" another tool may use), with only
 * the DPC and interrupt flags, reads it in real time for --seconds, then stops it. The session is
 * stopped also on Ctrl+C; `--stop` stops a session of that name left by a killed run.
 *
 * Each DPC/ISR event carries the routine's address and its start time; its own timestamp is the
 * end, so the execution time is the difference (both in QPC ticks: raw timestamps, clock type 1).
 * The address is mapped to the kernel module (driver) that contains it, from the list of loaded
 * modules (SystemModuleInformation, which needs SeDebugPrivilege for real addresses since
 * Windows 11 24H2: enabled on this process's own token only).
 *
 * Events of the first --settle seconds are left out (the switch back from the administrator
 * prompt's secure desktop, and the session's own start); the next --seconds are cut into
 * --windows equal windows. Per window the worst DPC and ISR are kept, so the result has repeated
 * observations, not one maximum. Events outside the windows are counted, never added in.
 * "hypervisor" is the CPU's hypervisor-present bit (CPUID 1, ECX bit 31): with Hyper-V, VBS or
 * WSL on, Windows itself runs in a partition and times can include time it was not scheduled.
 * Output: one JSON document on stdout, or in the file --out names (a process started with
 * "run as administrator" has no stdout its caller can read); errors go to stderr, and to
 * <out>.err with --out, with a non-zero exit code.
 */
#define INITGUID
#include <windows.h>
#include <evntrace.h>
#include <evntcons.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#if defined(__x86_64__) || defined(__i386__)
#include <cpuid.h>
#endif

#define PROBE_VERSION 2
#define MAX_WINDOWS 64
#define MAX_OVER 8
#define MAX_MODULES 1024

static FILE *out;
static char err_path[MAX_PATH + 8];

static void die(const char *what, unsigned long code) {
    fprintf(stderr, "etwdpc: %s (error %lu)\n", what, code);
    if (err_path[0]) {
        FILE *f = fopen(err_path, "w");
        if (f) { fprintf(f, "etwdpc: %s (error %lu)\n", what, code); fclose(f); }
    }
    exit(2);
}

/* Kernel PerfInfo events (class GUID) and their opcodes: 66 threaded DPC, 68 DPC, 69 timer DPC,
 * 67 ISR, 50 message-signalled ISR (Windows SDK, "PerfInfo" MOF classes DPC and ISR). */
DEFINE_GUID(PERFINFO_GUID, 0xce1dbfb4, 0x137e, 0x4da6, 0x87, 0xb0, 0x3f, 0x59, 0xaa, 0x10, 0x2c, 0xbc);
DEFINE_GUID(SESSION_GUID, 0x6b1f3a52, 0x9d0e, 0x4c71, 0xa2, 0x5f, 0x1e, 0x83, 0x4b, 0x0c, 0x77, 0x2d);
enum { DPC = 0, ISR = 1, KINDS = 2 };

static int kind_of(int opcode) {
    if (opcode == 66 || opcode == 68 || opcode == 69) return DPC;
    if (opcode == 67 || opcode == 50) return ISR;
    return -1;
}

/* ------------------------------------------------------------------ loaded kernel modules */
typedef struct {
    uint64_t base, size;
    char name[64];
    uint64_t count[KINDS], over[KINDS][MAX_OVER];
    double max_us[KINDS], total_us[KINDS];
} Module;

static Module modules[MAX_MODULES + 1]; /* the last one: addresses in no known module */
static int n_modules;
static unsigned long modules_truncated; /* loaded modules beyond MAX_MODULES: their events count as unknown */

typedef struct {
    HANDLE section;
    PVOID mapped_base, image_base;
    ULONG image_size, flags;
    USHORT load_order, init_order, load_count, name_offset;
    UCHAR full_path[256];
} ModuleInfo;

typedef LONG(NTAPI *QueryFn)(ULONG, PVOID, ULONG, PULONG);

static int by_base(const void *a, const void *b) {
    const Module *x = a, *y = b;
    return x->base < y->base ? -1 : x->base > y->base;
}

static void enable_debug_privilege(void) {
    HANDLE token;
    TOKEN_PRIVILEGES tp;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, &token))
        die("OpenProcessToken", GetLastError());
    if (!LookupPrivilegeValueW(NULL, L"SeDebugPrivilege", &tp.Privileges[0].Luid))
        die("LookupPrivilegeValue SeDebugPrivilege", GetLastError());
    tp.PrivilegeCount = 1;
    tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED;
    AdjustTokenPrivileges(token, FALSE, &tp, sizeof tp, NULL, NULL);
    DWORD err = GetLastError(); /* ERROR_NOT_ALL_ASSIGNED: not an administrator */
    CloseHandle(token);
    if (err != ERROR_SUCCESS) die("SeDebugPrivilege not granted (run as administrator)", err);
}

static void load_modules(void) {
    QueryFn query = (QueryFn)(void *)GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "NtQuerySystemInformation");
    if (!query) die("NtQuerySystemInformation not found", 0);
    ULONG size = 1 << 16, need = 0;
    unsigned char *buf = NULL;
    LONG st;
    for (;;) {
        buf = realloc(buf, size);
        if (!buf) die("out of memory", 0);
        st = query(11 /* SystemModuleInformation */, buf, size, &need);
        if (st != (LONG)0xC0000004 /* STATUS_INFO_LENGTH_MISMATCH */) break;
        size = need > size ? need + 4096 : size * 2;
    }
    if (st < 0) die("NtQuerySystemInformation SystemModuleInformation", (unsigned long)st);
    ULONG count;
    memcpy(&count, buf, sizeof count);
    ModuleInfo *info = (ModuleInfo *)(buf + sizeof(void *)); /* ULONG count, padded to a pointer */
    if (count > MAX_MODULES) modules_truncated = count - MAX_MODULES;
    for (ULONG i = 0; i < count && n_modules < MAX_MODULES; i++) {
        Module *m = &modules[n_modules++];
        m->base = (uint64_t)(uintptr_t)info[i].image_base;
        m->size = info[i].image_size;
        snprintf(m->name, sizeof m->name, "%s", (const char *)info[i].full_path + info[i].name_offset);
    }
    free(buf);
    qsort(modules, (size_t)n_modules, sizeof *modules, by_base);
    int real = 0;
    for (int i = 0; i < n_modules; i++) real += modules[i].base != 0;
    if (real == 0) die("module addresses hidden (needs administrator and SeDebugPrivilege)", 0);
    snprintf(modules[n_modules].name, sizeof modules[n_modules].name, "%s", "");
}

static Module *module_of(uint64_t addr) {
    int lo = 0, hi = n_modules - 1, at = -1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (modules[mid].base <= addr) { at = mid; lo = mid + 1; } else hi = mid - 1;
    }
    if (at >= 0 && addr < modules[at].base + modules[at].size) return &modules[at];
    return &modules[n_modules];
}

/* ------------------------------------------------------------------ the trace */
static double qpc_us;
static int64_t t_start, t_window;
static int n_windows, n_over;
static double over_us[MAX_OVER];
static double window_max[KINDS][MAX_WINDOWS];
static uint64_t window_count[KINDS][MAX_WINDOWS], window_long[KINDS][MAX_WINDOWS];
static uint64_t invalid, out_of_time, other;

static void WINAPI on_event(PEVENT_RECORD r) {
    if (!IsEqualGUID(&r->EventHeader.ProviderId, &PERFINFO_GUID)) return;
    int kind = kind_of(r->EventHeader.EventDescriptor.Opcode);
    if (kind < 0) { other++; return; }
    int ptr = (r->EventHeader.Flags & EVENT_HEADER_FLAG_32_BIT_HEADER) ? 4 : 8;
    if (r->UserDataLength < 8 + ptr) { invalid++; return; }
    const unsigned char *d = r->UserData;
    uint64_t start = 0, routine = 0;
    memcpy(&start, d, 8);
    memcpy(&routine, d + 8, (size_t)ptr);
    int64_t end = r->EventHeader.TimeStamp.QuadPart;
    double us = (double)(end - (int64_t)start) * qpc_us;
    if (us < 0 || us > 1e6) { invalid++; return; } /* not a plausible execution time */
    if (end < t_start) { out_of_time++; return; } /* division truncates toward zero */
    int64_t w = (end - t_start) / t_window;
    if (w < 0 || w >= n_windows) { out_of_time++; return; }
    Module *m = module_of(routine);
    m->count[kind]++;
    m->total_us[kind] += us;
    if (us > m->max_us[kind]) m->max_us[kind] = us;
    for (int i = 0; i < n_over; i++) if (us > over_us[i]) m->over[kind][i]++;
    window_count[kind][w]++;
    if (n_over > 0 && us > over_us[0]) window_long[kind][w]++;
    if (us > window_max[kind][w]) window_max[kind][w] = us;
}

static wchar_t session_name[128];

static EVENT_TRACE_PROPERTIES *properties(void) {
    size_t name_bytes = (wcslen(session_name) + 1) * sizeof(wchar_t);
    size_t size = sizeof(EVENT_TRACE_PROPERTIES) + name_bytes;
    EVENT_TRACE_PROPERTIES *p = calloc(1, size);
    if (!p) die("out of memory", 0);
    p->Wnode.BufferSize = (ULONG)size;
    p->Wnode.Flags = WNODE_FLAG_TRACED_GUID;
    p->Wnode.ClientContext = 1; /* QueryPerformanceCounter timestamps */
    p->Wnode.Guid = SESSION_GUID;
    p->LogFileMode = EVENT_TRACE_REAL_TIME_MODE | EVENT_TRACE_SYSTEM_LOGGER_MODE;
    p->EnableFlags = EVENT_TRACE_FLAG_DPC | EVENT_TRACE_FLAG_INTERRUPT;
    p->BufferSize = 256; /* KB */
    p->MinimumBuffers = 32;
    p->MaximumBuffers = 256;
    p->FlushTimer = 1;
    p->LoggerNameOffset = sizeof(EVENT_TRACE_PROPERTIES);
    memcpy((char *)p + p->LoggerNameOffset, session_name, name_bytes);
    return p;
}

/* Stops the session of our name; returns 0 when stopped, 1 when there was none. */
static int stop_session(ULONG *lost, ULONG *rt_lost) {
    EVENT_TRACE_PROPERTIES *p = properties();
    ULONG rc = ControlTraceW(0, session_name, p, EVENT_TRACE_CONTROL_STOP);
    if (lost) *lost = p->EventsLost;
    if (rt_lost) *rt_lost = p->RealTimeBuffersLost;
    free(p);
    if (rc == ERROR_WMI_INSTANCE_NOT_FOUND) return 1;
    if (rc != ERROR_SUCCESS) die("ControlTrace stop", rc);
    return 0;
}

static BOOL WINAPI on_ctrl(DWORD type) {
    (void)type;
    stop_session(NULL, NULL);
    return FALSE;
}

static DWORD WINAPI consume(LPVOID arg) {
    TRACEHANDLE *h = arg;
    ULONG rc = ProcessTrace(h, 1, NULL, NULL);
    return rc;
}

static const char *hypervisor(void) {
#if defined(__x86_64__) || defined(__i386__)
    unsigned a, b, c, d;
    if (!__get_cpuid(1, &a, &b, &c, &d)) return "null";
    return (c >> 31) & 1 ? "true" : "false";
#else
    return "null"; /* not read on this architecture */
#endif
}

static void parse_over(const char *v) {
    const char *p = v;
    while (*p) {
        char *end;
        double x = strtod(p, &end);
        if (end == p || n_over == MAX_OVER || x <= 0) die("bad --over-us list", 0);
        over_us[n_over++] = x;
        if (*end && *end != ',') die("bad --over-us list", 0);
        p = *end ? end + 1 : end;
    }
}

int main(int argc, char **argv) {
    double seconds = -1, settle = 0;
    int stop_only = 0;
    const char *out_path = NULL;
    out = stdout;
    /* --out first, so that an error in any other option also reaches <out>.err */
    for (int i = 1; i + 1 < argc; i++) {
        if (strcmp(argv[i], "--out") != 0) continue;
        if (strlen(argv[i + 1]) > MAX_PATH) die("--out path too long", 0);
        snprintf(err_path, sizeof err_path, "%s.err", argv[i + 1]);
    }
    session_name[0] = 0;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--stop") == 0) { stop_only = 1; continue; }
        if (i + 1 >= argc) die("option without a value", 0);
        if (strcmp(argv[i], "--seconds") == 0) seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--settle") == 0) settle = atof(argv[++i]);
        else if (strcmp(argv[i], "--windows") == 0) n_windows = atoi(argv[++i]);
        else if (strcmp(argv[i], "--over-us") == 0) parse_over(argv[++i]);
        else if (strcmp(argv[i], "--out") == 0) {
            out_path = argv[++i];
            if (strlen(out_path) > MAX_PATH) die("--out path too long", 0);
            snprintf(err_path, sizeof err_path, "%s.err", out_path);
        }
        else if (strcmp(argv[i], "--session") == 0) {
            if (!MultiByteToWideChar(CP_UTF8, 0, argv[++i], -1, session_name, 128)) die("bad --session", GetLastError());
        } else die("unknown option", 0);
    }
    if (!session_name[0]) die("--session is required", 0);
    if (out_path && !(out = fopen(out_path, "w"))) die("cannot write --out", (unsigned long)errno);
    if (stop_only) {
        fprintf(out, "{\"stopped\": %s}\n", stop_session(NULL, NULL) == 0 ? "true" : "false");
        return fclose(out) == 0 ? 0 : 2;
    }
    if (seconds <= 0 || settle < 0 || n_windows < 1 || n_windows > MAX_WINDOWS || n_over < 1)
        die("--seconds, --windows (1-64) and --over-us are required", 0);

    LARGE_INTEGER f;
    QueryPerformanceFrequency(&f);
    qpc_us = 1e6 / (double)f.QuadPart;
    enable_debug_privilege();
    load_modules();

    stop_session(NULL, NULL); /* a session of ours left by a killed run */
    EVENT_TRACE_PROPERTIES *p = properties();
    TRACEHANDLE session = 0;
    ULONG rc = StartTraceW(&session, session_name, p);
    free(p);
    if (rc != ERROR_SUCCESS) die("StartTrace (kernel trace session)", rc);
    SetConsoleCtrlHandler(on_ctrl, TRUE);
    ULONG mask[8] = {EVENT_TRACE_FLAG_DPC | EVENT_TRACE_FLAG_INTERRUPT, 0, 0, 0, 0, 0, 0, 0};
    rc = TraceSetInformation(session, TraceSystemTraceEnableFlagsInfo, mask, sizeof mask);
    if (rc != ERROR_SUCCESS) { stop_session(NULL, NULL); die("TraceSetInformation (DPC and interrupt flags)", rc); }

    EVENT_TRACE_LOGFILEW log;
    memset(&log, 0, sizeof log);
    log.LoggerName = session_name;
    log.ProcessTraceMode = PROCESS_TRACE_MODE_REAL_TIME | PROCESS_TRACE_MODE_EVENT_RECORD | PROCESS_TRACE_MODE_RAW_TIMESTAMP;
    log.EventRecordCallback = on_event;
    TRACEHANDLE consumer = OpenTraceW(&log);
    if (consumer == INVALID_PROCESSTRACE_HANDLE) { DWORD e = GetLastError(); stop_session(NULL, NULL); die("OpenTrace", e); }

    LARGE_INTEGER t0;
    QueryPerformanceCounter(&t0);
    t_start = t0.QuadPart + (int64_t)(settle * (double)f.QuadPart);
    t_window = (int64_t)(seconds * (double)f.QuadPart / n_windows);
    if (t_window < 1) t_window = 1;
    HANDLE th = CreateThread(NULL, 0, consume, &consumer, 0, NULL);
    if (!th) { DWORD e = GetLastError(); stop_session(NULL, NULL); die("CreateThread", e); }
    Sleep((DWORD)((settle + seconds) * 1000.0));
    ULONG lost = 0, rt_lost = 0;
    stop_session(&lost, &rt_lost);
    DWORD wait = WaitForSingleObject(th, 10000);
    CloseTrace(consumer);
    if (wait != WAIT_OBJECT_0) die("the trace consumer did not finish", wait);
    DWORD prc = 0;
    GetExitCodeThread(th, &prc);
    CloseHandle(th);
    if (prc != ERROR_SUCCESS && prc != ERROR_CANCELLED) die("ProcessTrace", prc);

    fprintf(out, "{\"probe_version\": %d, \"probe\": \"etwdpc.c\", \"seconds\": %.3f, \"settle_s\": %.3f, \"windows\": %d,\n", PROBE_VERSION, seconds, settle, n_windows);
    fprintf(out, " \"hypervisor\": %s, \"modules_truncated\": %lu,\n", hypervisor(), modules_truncated);
    fprintf(out, " \"events_lost\": %lu, \"realtime_buffers_lost\": %lu, \"invalid_events\": %llu, \"outside_windows\": %llu,\n",
           lost, rt_lost, (unsigned long long)invalid, (unsigned long long)out_of_time);
    fprintf(out, " \"over_us\": [");
    for (int i = 0; i < n_over; i++) fprintf(out, "%s%.1f", i ? ", " : "", over_us[i]);
    fprintf(out, "],\n");
    const char *names[KINDS] = {"dpc", "isr"};
    for (int k = 0; k < KINDS; k++) {
        fprintf(out, " \"%s_window_max_us\": [", names[k]);
        for (int w = 0; w < n_windows; w++) fprintf(out, "%s%.3f", w ? ", " : "", window_max[k][w]);
        fprintf(out, "],\n \"%s_window_count\": [", names[k]);
        for (int w = 0; w < n_windows; w++) fprintf(out, "%s%llu", w ? ", " : "", (unsigned long long)window_count[k][w]);
        fprintf(out, "],\n \"%s_window_long\": [", names[k]);
        for (int w = 0; w < n_windows; w++) fprintf(out, "%s%llu", w ? ", " : "", (unsigned long long)window_long[k][w]);
        fprintf(out, "],\n");
    }
    fprintf(out, " \"drivers\": [");
    int first = 1;
    for (int i = 0; i <= n_modules; i++) {
        Module *m = &modules[i];
        if (!m->count[DPC] && !m->count[ISR]) continue;
        fprintf(out, "%s\n  {\"name\": \"%s\"", first ? "" : ",", m->name);
        first = 0;
        for (int k = 0; k < KINDS; k++) {
            fprintf(out, ", \"%s_count\": %llu, \"%s_max_us\": %.3f, \"%s_total_us\": %.1f, \"%s_over\": [", names[k],
                   (unsigned long long)m->count[k], names[k], m->max_us[k], names[k], m->total_us[k], names[k]);
            for (int j = 0; j < n_over; j++) fprintf(out, "%s%llu", j ? ", " : "", (unsigned long long)m->over[k][j]);
            fprintf(out, "]");
        }
        fprintf(out, "}");
    }
    fprintf(out, "\n ]}\n");
    if (fclose(out) != 0) die("cannot finish writing the output", (unsigned long)errno);
    return 0;
}
