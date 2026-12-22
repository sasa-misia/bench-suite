"""Parameters of the `dev` domain (source trees, git, C compilation).

Timings quoted below were measured 2026-12-13 on an i7-1260P laptop with Microsoft Defender
real-time protection on: extracting the CPython tree took 70-105 s there (it takes a few seconds
with the work folder excluded or on a Dev Drive), which is why the long passes run once at quick.
"""

# --- dev.filesystem_tree ---------------------------------------------------------------------
# Full passes (extract, walk, search, compile, delete). One-shot at quick (allowed by the
# contract for long runs), >= 3 at standard. Maintainer decision 2026-12-13.
TREE_RUNS = {"quick": 1, "standard": 3, "deep": 5}

# Text search across every file of the tree, like an IDE "find in files": markers and class
# definitions (bytes regex, case-sensitive). The stage opens and reads each file and runs
# CPython's `re` on it, single-threaded: it measures file open/read cost (including antivirus
# scan-on-open, where active) plus Python regex speed. It is not ripgrep (no SIMD literal
# search, no parallel directory walk) and must not be compared with ripgrep timings.
SEARCH_PATTERN = rb"\b(?:TODO|FIXME|XXX)\b|\bclass\s+\w+Error\b"

# Files compileall must skip: CPython's test suite ships deliberately invalid sources
# (badsyntax_*, bad_coding*, tokenizedata/, lib2to3 test data). Written without backslashes
# because the Windows venv launcher re-quotes arguments. Verified 2026-12-13 on 3.11.18/Lib.
COMPILEALL_EXCLUDE = r"bad_coding|badsyntax|lib2to3.tests.data|tokenizedata"

# --- dev.git ---------------------------------------------------------------------------------
GIT_RUNS = {"quick": 1, "standard": 3, "deep": 3}
# Files edited before the branch switch (a typical feature branch touches tens to hundreds of
# files). Maintainer decision 2026-12-13.
GIT_MODIFIED_FILES = {"quick": 200, "standard": 500, "deep": 1000}
# `git gc` (repack of the whole history) only from standard: it adds ~10-60 s.
GIT_GC = {"quick": False, "standard": True, "deep": True}
# Timeout of one git command, seconds (`git add -A` of 4800 files took 46 s under Defender).
GIT_TIMEOUT_S = 900.0

# --- dev.compile_c ---------------------------------------------------------------------------
# Optimisation level of every compile (the usual release flag of C projects).
C_OPT_FLAG = "-O2"
# Code for the generic CPU of the architecture: zig's default is the CPU it runs on, so two PCs
# would compile to different instructions, a different amount of work. Maintainer decision
# 2026-12-22.
C_CPU_FLAG = "-mcpu=baseline"
# Single-job compiles of the SQLite amalgamation (~250k lines in one translation unit).
SQLITE_RUNS = {"quick": 1, "standard": 3, "deep": 5}
# Builds of the Lua sources (one job and all logical cores).
LUA_RUNS = {"quick": 3, "standard": 3, "deep": 5}
# Timeout of one compiler process, seconds.
COMPILE_TIMEOUT_S = 600.0
# Extra flags of the Lua build, as in Lua's own src/Makefile (5.4.8: -std=gnu99 -DLUA_COMPAT_5_3).
LUA_CFLAGS = ("-std=gnu99", "-DLUA_COMPAT_5_3")
