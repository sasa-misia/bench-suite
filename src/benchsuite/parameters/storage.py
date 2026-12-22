"""Tunables of the storage domain, per level, each with its source."""

MIB = 1 << 20
GB = 10**9  # decimal, as storage vendors and the `GB` unit

# --- Targets and free space -------------------------------------------------------------------


# Never fill a drive: after the test files are written at least this much must stay free.
# 10 GB covers Windows updates, page file growth and the SSD's own garbage collection headroom.
# Maintainer decision 2026-12-13 (legacy suite used 4 GB, too tight for sustained writes).
FREE_MARGIN_BYTES = 10 * GB

# Also keep this share of the volume free (SSDs slow down when nearly full: Samsung/WD white
# papers recommend >= 10% over-provisioning on consumer drives). Maintainer decision 2026-12-13.
FREE_MARGIN_PCT = 10.0

# --- storage.diskspd (CrystalDiskMark 8 default profiles reproduced with DiskSpd) ------------

# Test file size. CrystalDiskMark default is 1 GiB; larger files at deep reduce the share of
# the drive's DRAM/SLC cache that a random test can hit.
DISKSPD_FILE_MIB = {"quick": 1024, "standard": 1024, "deep": 4096}

# Measured seconds per profile run (-d). CrystalDiskMark default: 5 s per run, 5 runs.
DISKSPD_DURATION_S = {"quick": 2, "standard": 5, "deep": 5}

# Warm-up seconds per run (-W): absorbs ramp-up and power-state exit (APST/L1.2) latency.
DISKSPD_WARMUP_S = {"quick": 1, "standard": 2, "deep": 2}

# Repetitions of each profile (each one is a sample of the metric).
DISKSPD_RUNS = {"quick": 2, "standard": 3, "deep": 5}

# Size of the random write source buffer (-Z<size>): random, incompressible content like
# CrystalDiskMark's default, larger than one block so consecutive writes differ.
DISKSPD_RANDOM_BUFFER_MIB = 16

# Block written per call when the test file is prepared with random data before the reads
# (reading never-written LBAs returns zeros from the controller without touching NAND).
PREPARE_BLOCK_BYTES = 4 * MIB

# Timeout of one DiskSpd run = duration + warm-up + this slack (file open, result output).
DISKSPD_TIMEOUT_SLACK_S = 60.0

# Profiles: (key, block bytes, queue depth, threads, random access); each runs read and write.
# CrystalDiskMark 8 "Default" profile set (https://crystalmark.info/en/software/crystaldiskmark/).
DISKSPD_PROFILES = (
    ("seq1m_q8t1", MIB, 8, 1, False),
    ("seq1m_q1t1", MIB, 1, 1, False),
    ("rnd4k_q32t1", 4096, 32, 1, True),
    ("rnd4k_q1t1", 4096, 1, 1, True),
)

# DiskSpd latency percentiles reported for 4K Q1T1 (the "feel" of the drive: app launch,
# small reads). p99.9 is a common tail-latency SLO percentile (Google SRE book, ch. 4).
LATENCY_PERCENTILES = (99.0, 99.9)

# An NVMe SSD reading SEQ1M Q8T1 below this is degraded: even PCIe 3.0 x2 DRAM-less drives
# exceed ~1500 MB/s, and 1000 MB/s is ~2x the SATA III practical ceiling (~550 MB/s).
# Typical causes: PCIe link trained at x1/Gen1, shared M.2 lanes, thermal throttling.
# Maintainer decision 2026-12-13.
NVME_SEQ_READ_WARN_MB_S = 1000.0

# --- storage.sustained_write (SLC cache cliff) -----------------------------------------------

# Total bytes written, upper bound; the real size is also bounded by free space minus margin.
# Dynamic SLC caches of 512 GB-2 TB consumer TLC/QLC drives hold ~6-100+ GB when the drive is
# mostly empty (Tom's Hardware/AnandTech reviews). 24 GB finds small caches at standard;
# deep writes 96 GB to exhaust larger ones. Maintainer decision 2026-12-13.
SUSTAINED_TOTAL_GB = {"quick": 8, "standard": 24, "deep": 96}

# Below this size (after the free-space bound) the curve says nothing: skip.
SUSTAINED_MIN_GB = 4

# One point of the curve every chunk; the probe writes blocks of SUSTAINED_BLOCK_BYTES.
SUSTAINED_CHUNK_MIB = 256
SUSTAINED_BLOCK_BYTES = 4 * MIB

# Random source buffer the probe cycles through (defeats compression/dedup in controllers).
SUSTAINED_BUFFER_MIB = 64

# Stop writing after this long (a very slow drive must not run for an hour).
SUSTAINED_MAX_S = {"quick": 180.0, "standard": 420.0, "deep": 1500.0}

# The cache baseline is the median of the first chunks; a drop is a window of chunks whose
# median falls below DROP_RATIO x baseline. 0.6 ignores normal +-20% chunk noise while catching
# TLC/QLC direct-write speeds (typically 20-50% of the SLC speed). Maintainer decision 2026-12-13.
CLIFF_BASELINE_CHUNKS = 4
CLIFF_WINDOW_CHUNKS = 4
CLIFF_DROP_RATIO = 0.6

# Post-cache speed below this is slower than a 7200 rpm HDD's sequential write (~150-250
# MB/s, e.g. Seagate BarraCuda 2 TB datasheet 220 MB/s): copying large files will crawl.
# Maintainer decision 2026-12-13.
SUSTAINED_WARN_MB_S = 150.0

# --- storage.small_files ---------------------------------------------------------------------

# Quick stays small: with an aggressive real-time antivirus creation can drop below 100 files/s
# (measured 65 files/s with Bitdefender on the reference laptop, 2026-12-13).
SMALL_FILES_COUNT = {"quick": 600, "standard": 3000, "deep": 10000}
SMALL_FILES_RUNS = {"quick": 3, "standard": 5, "deep": 5}
# File sizes are drawn (seeded) from multiples of 4 KiB between these bounds: the bulk of a
# source tree / node_modules / sample library by count (Agrawal et al., "A five-year study of
# file-system metadata", FAST 2007: median file size ~4-64 KB).
SMALL_FILE_MIN_KIB = 4
SMALL_FILE_MAX_KIB = 64
SMALL_FILE_STEP_KIB = 4
SMALL_FILES_SEED = 20261213
# Creating files slower than this points at a file-system filter (real-time antivirus, sync
# client, encryption) rather than the drive: NTFS on any SSD creates thousands of small files per
# second from Python without filters (measured ~2000-6000 files/s with Defender excluded on
# NVMe laptops). Maintainer decision 2026-12-13.
SMALL_FILES_CREATE_WARN_PER_S = 500.0
# Folder tree: FANOUT sub-folders per level, DEPTH levels (8^2 = 64 leaf folders).
SMALL_FILES_FANOUT = 8
SMALL_FILES_DEPTH = 2

# --- storage.sequential (portable fallback) --------------------------------------------------

SEQUENTIAL_FILE_MIB = {"quick": 1024, "standard": 2048, "deep": 8192}
SEQUENTIAL_BLOCK_BYTES = 4 * MIB  # multiple of every common logical sector (512 B / 4 KiB)
SEQUENTIAL_RUNS = {"quick": 2, "standard": 3, "deep": 5}

# Timeout of the native probe: total MB / this speed + slack (generous: a USB 2 stick).
PROBE_MIN_MB_S = 20.0
PROBE_TIMEOUT_SLACK_S = 120.0

# Volume/physical-disk lookup on Windows (Get-Partition | Get-Disk), seconds.
VOLUME_INFO_TIMEOUT_S = 60.0

# --- Registry metadata -----------------------------------------------------------------------

MB = 10**6  # decimal megabyte: MB/s as CrystalDiskMark/DiskSpd and drive vendors report it
DOMAIN_ORDER = 30  # position of the domain in plans and reports
# DiskSpd v2.3 DiskSpd.ZIP: 3 606 329 bytes (GitHub release asset `size`).
DISKSPD_ASSET_MB = 3.6
# Estimated minutes per level, for the run plan (measured on an i7-1260P laptop, NVMe SSD).
EST_MINUTES_DISKSPD = {"quick": 1.0, "standard": 3.0, "deep": 4.0}
EST_MINUTES_SMALL_FILES = {"quick": 0.5, "standard": 1.0, "deep": 2.0}
EST_MINUTES_SEQUENTIAL = {"quick": 0.5, "standard": 1.0, "deep": 3.0}
EST_MINUTES_SUSTAINED = {"standard": 2.0, "deep": 8.0}

# File systems that live in RAM: a "disk" test there measures the memory. Source: Linux kernel
# documentation, filesystems/tmpfs and ramfs-rootfs-initramfs.
MEMORY_FILE_SYSTEMS = ("tmpfs", "ramfs")
