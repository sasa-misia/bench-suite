/* audiort_util.h: errors, a growable string, a minimal JSON writer and the statistics of the
 * audio real-time probe. Included once by audiort.c (one translation unit, built by build_c). */
#pragma once
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void die(const char *what, const char *detail) {
    fprintf(stderr, "audiort: %s: %s\n", what, detail);
    exit(2);
}

/* ------------------------------------------------------------------ growable string + JSON */
typedef struct { char *s; size_t len, cap; } Str;

static void sb_printf(Str *b, const char *fmt, ...) {
    va_list ap;
    for (;;) {
        size_t room = b->cap - b->len;
        va_start(ap, fmt);
        int n = vsnprintf(b->s ? b->s + b->len : NULL, b->s ? room : 0, fmt, ap);
        va_end(ap);
        if (n < 0) die("vsnprintf", fmt);
        if (b->s && (size_t)n < room) { b->len += (size_t)n; return; }
        b->cap = (b->cap + (size_t)n + 1) * 2;
        b->s = realloc(b->s, b->cap);
        if (!b->s) die("out of memory", "json");
    }
}

/* A JSON object or array under construction: `first` tells whether a comma is needed. */
typedef struct { Str *b; int first; } Json;

static Json j_open(Str *b, char bracket) { sb_printf(b, "%c", bracket); return (Json){b, 1}; }
static void j_close(Json *j, char bracket) { sb_printf(j->b, "%c", bracket); }
static void j_key(Json *j, const char *k) {
    sb_printf(j->b, "%s\"%s\":", j->first ? "" : ",", k);
    j->first = 0;
}
static void j_num(Json *j, const char *k, double v) {
    j_key(j, k);
    if (isnan(v) || isinf(v)) sb_printf(j->b, "null");
    else sb_printf(j->b, "%.17g", v);
}
static void j_bool(Json *j, const char *k, int v) { j_key(j, k); sb_printf(j->b, v ? "true" : "false"); }
static void j_str(Json *j, const char *k, const char *v) {
    j_key(j, k);
    sb_printf(j->b, "\"");
    for (const unsigned char *p = (const unsigned char *)v; *p; p++) {
        if (*p == '"' || *p == '\\') sb_printf(j->b, "\\%c", *p);
        else if (*p < ' ') sb_printf(j->b, "\\u%04x", *p);
        else sb_printf(j->b, "%c", *p);
    }
    sb_printf(j->b, "\"");
}
static Json j_obj(Json *j, const char *k) { j_key(j, k); return j_open(j->b, '{'); }
static Json j_item(Json *arr) {
    sb_printf(arr->b, "%s", arr->first ? "" : ",");
    arr->first = 0;
    return j_open(arr->b, '{');
}

/* ------------------------------------------------------------------ statistics */
static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}
static double pct_sorted(const double *s, int n, double p) {
    double pos = p / 100.0 * (n - 1);
    int lo = (int)floor(pos), hi = (int)ceil(pos);
    return s[lo] + (s[hi] - s[lo]) * (pos - lo);
}
static double median_of(double *v, int n) { qsort(v, (size_t)n, sizeof *v, cmp_double); return pct_sorted(v, n, 50.0); }
static double mean_of(const double *v, int n) { double s = 0; for (int i = 0; i < n; i++) s += v[i]; return s / n; }
static void dist(Json *j, const char *prefix, const double *values, int n) {
    double *s = malloc(sizeof *s * (size_t)n);
    if (!s) die("out of memory", "dist");
    memcpy(s, values, sizeof *s * (size_t)n);
    qsort(s, (size_t)n, sizeof *s, cmp_double);
    char k[64];
    snprintf(k, sizeof k, "%savg", prefix); j_num(j, k, mean_of(s, n));
    snprintf(k, sizeof k, "%sp99", prefix); j_num(j, k, pct_sorted(s, n, 99.0));
    snprintf(k, sizeof k, "%sp999", prefix); j_num(j, k, pct_sorted(s, n, 99.9));
    snprintf(k, sizeof k, "%smax", prefix); j_num(j, k, s[n - 1]);
    free(s);
}
static double *alloc_doubles(int n) {
    double *v = calloc((size_t)(n > 0 ? n : 1), sizeof *v);
    if (!v) die("out of memory", "samples");
    return v;
}
static int max_int(int a, int b) { return a > b ? a : b; }
