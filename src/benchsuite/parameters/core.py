"""Parameters of the runner, the download manager and the result store."""

# Downloads up to this size (MB, all pending assets together) start without asking; larger ones
# are listed with their size and need a "yes" (or --yes). Maintainer decision 2026-12-13.
AUTO_DOWNLOAD_MAX_MB = 200.0

# Network timeout for one download request, seconds. Maintainer decision 2026-12-13.
DOWNLOAD_TIMEOUT_S = 60.0
DOWNLOAD_CHUNK_BYTES = 1 << 20

# Safety caps when extracting archives (zip bombs, path traversal): 20 GB and 200k entries,
# above the largest tool we ship (Blender ~1.2 GB unpacked). Maintainer decision 2026-12-13.
EXTRACT_MAX_BYTES = 20 * 1024**3
EXTRACT_MAX_ENTRIES = 200_000

# Before each benchmark the runner waits until the machine is quiet: system-wide CPU usage
# below QUIET_CPU_PCT, sampled every QUIET_SAMPLE_S, for at most QUIET_MAX_WAIT_S (by level).
# Then it records the measured background load in the result's conditions.
# Maintainer decision 2026-12-13: 10% is roughly one busy core on an 8-12 core machine.
QUIET_CPU_PCT = 10.0
QUIET_SAMPLE_S = 1.0
QUIET_MAX_WAIT_S = {"quick": 5.0, "standard": 20.0, "deep": 60.0}

# How long a probe started with "run as administrator" may wait for the user to answer the
# Windows prompt (UAC) before the benchmark is skipped. Maintainer decision 2026-12-20.
ELEVATION_ANSWER_S = 120.0
# Windows error (ERROR_CANCELLED) of a prompt answered No, or that Windows closed by itself
# because nobody answered (seen after about 2 minutes on two PCs, 2026-12-26).
ERROR_CANCELLED = 1223

# Default timeout of an external process started by a benchmark, seconds.
PROCESS_TIMEOUT_S = 1800.0

# Schema version of run.json; bump the major on a breaking change of its shape.
RESULT_SCHEMA = "2.0"  # 2.0: translatable texts, CI of the median, series metrics

# Pre-flight check before a run (core/preflight.py). Below WARN the run starts with advice on
# what to close; below CRITICAL it asks for confirmation (non-interactive: stops unless --force).
# Maintainer decision 2026-12-13: on a 16 GB laptop with an IDE, Docker and a browser open the
# machine became sluggish at ~3 GB available; benchmarks allocate up to several GB themselves.
PREFLIGHT_RAM_WARN_GB = 4.0
PREFLIGHT_RAM_CRITICAL_GB = 2.0
PREFLIGHT_CPU_SAMPLE_S = 2.0
PREFLIGHT_TOP_N = 5
# Processes reported only as "system" (their memory is the OS's, not an app to close).
PREFLIGHT_OS_PROCESSES = ("System Idle Process", "System", "Registry", "Memory Compression",
                          "Secure System", "smss.exe", "csrss.exe", "wininit.exe")  # fmt: skip
# Well-known heavy background processes and how to stop them cleanly (shown as advice).
PREFLIGHT_KNOWN_HOGS = {
    "vmmemWSL": "wsl",  # the WSL 2 / Docker Desktop virtual machine
    "vmmem": "wsl",
    "com.docker.backend.exe": "docker",
}

# Windows drive queries (core/drives.py). Source: winioctl.h / fileapi.h, Microsoft Learn.
WINDOWS_IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
WINDOWS_OPEN_EXISTING = 3  # CreateFile: OPEN_EXISTING
WINDOWS_ANSWER_BYTES = 1024  # STORAGE_DEVICE_DESCRIPTOR plus its strings, or 42 disk extents
WINDOWS_BUS_TYPE_OFFSET = 28  # of BusType in STORAGE_DEVICE_DESCRIPTOR
WINDOWS_PRODUCT_ID_OFFSET = 16  # of ProductIdOffset in STORAGE_DEVICE_DESCRIPTOR
WINDOWS_DRIVE_REMOTE = 4
WINDOWS_DRIVE_TYPES_EXTERNAL = (2, 4)  # DRIVE_REMOVABLE, DRIVE_REMOTE
WINDOWS_EXTERNAL_BUS_TYPES = (4, 7, 9, 12)  # 1394, USB, iSCSI, SD (eMMC, 13, is internal)
DRIVE_QUERY_TIMEOUT_S = 20.0

# What is behind a volume (core/volumes.py). Source: winioctl.h (VOLUME_DISK_EXTENTS, DISK_EXTENT:
# disk number, padding, starting offset, length) and winerror.h, Microsoft Learn. Answers recorded
# 2026-12-29 on Windows 11: Google Drive gives one extent of length 0, pCloud error 1.
WINDOWS_IOCTL_VOLUME_DISK_EXTENTS = 0x560000
WINDOWS_EXTENTS_OFFSET = 8  # of the first DISK_EXTENT
WINDOWS_EXTENT_FORMAT = "<I4xqq"
WINDOWS_LABEL_CHARS = 261  # MAX_PATH + 1: the most GetVolumeInformationW writes (Microsoft docs)
WINDOWS_PATH_CHARS = 32768  # the longest path of Windows (Microsoft docs, "Maximum Path Length")
# A local setting: it answers at once, or something is wrong.
APPLE_LANGUAGES_TIMEOUT_S = 5
WINDOWS_ERROR_INVALID_FUNCTION = 1
WINDOWS_ERROR_MORE_DATA = 234
# Names of file systems in /proc/mounts and `mount`. Sources: nfs(5), mount.cifs(8), sshfs(1),
# mount_smbfs(8), mount_webdav(8) of macOS; rclone.org, "rclone mount".
NETWORK_FILE_SYSTEMS = ("nfs", "nfs4", "cifs", "smb3", "fuse.sshfs", "smbfs", "webdav")
NO_DISK_FILE_SYSTEMS = ("fuse.rclone",)

# Free space that staging a tool on the internal disk must leave. Maintainer decision
# 2026-12-13: enough for Windows to keep working (updates, page file growth).
STAGE_FREE_MARGIN_BYTES = 5 * 1024**3

# Signature check of a few hundred files (about 20 ms each, measured 2026-12-13).
SIGNATURES_TIMEOUT_S = 300.0

# Folder of a PC's results: <host>-<id>, the id being the first characters of the SHA-256 of the
# installation id. 8 hex characters: a clash between two PCs of one user has a chance of about
# 1 in 4 billion. Maintainer decision 2026-12-15 (two installations named "studio" and "Studio"
# shared a folder, as Windows ignores case).
MACHINE_ID_CHARS = 8
# Where the systems keep the installation id. Sources: Microsoft Learn (MachineGuid, set by
# Windows setup), systemd "machine-id(5)", Apple "ioreg(8)".
WINDOWS_MACHINE_GUID_KEY = ("SOFTWARE\\Microsoft\\Cryptography", "MachineGuid")
LINUX_MACHINE_ID_FILES = ("/etc/machine-id", "/var/lib/dbus/machine-id")
MACHINE_ID_QUERY_TIMEOUT_S = 10.0

# Keeping the PC awake (core/awake.py). SetThreadExecutionState flags. Source: winbase.h,
# Microsoft Learn, "SetThreadExecutionState function".
WINDOWS_EXECUTION_CONTINUOUS = 0x80000000
WINDOWS_EXECUTION_SYSTEM_REQUIRED = 0x00000001
WINDOWS_EXECUTION_DISPLAY_REQUIRED = 0x00000002
# (enter, exit) Modern Standby: events of Kernel-Power in the System log. Source: texts of the
# events on Windows 11 and Microsoft Learn, "Modern standby". The clocks do not show it: after
# hours of Modern Standby their difference was 0 (measured 2026-12-13).
WINDOWS_MODERN_STANDBY_EVENTS = (506, 507)
WINDOWS_INTERRUPT_TICKS_PER_S = 10_000_000  # QueryInterruptTime counts units of 100 ns
# Latest events read after each test: enough for the standbys of one test. Reading them takes
# about 0.06 s (measured 2026-12-13).
STANDBY_EVENTS_READ = 50
STANDBY_QUERY_TIMEOUT_S = 20.0
# Shorter than this is reading noise between two clocks, not a standby. Maintainer decision
# 2026-12-13.
STANDBY_MIN_S = 0.5
# Linux and macOS: a helper that cannot hold the request exits at once. Maintainer decision
# 2026-12-13.
INHIBITOR_START_S = 0.5

# Control measure (core/control.py): SHA-256 of 1 MiB, 16 times per thread, about 10 ms on one
# core with SHA instructions and 50 ms without; 5 passes, median. Maintainer decision 2026-12-22.
CONTROL_BLOCK_BYTES = 1 << 20
CONTROL_BLOCKS = 16
CONTROL_REPEATS = 5

# Windows power modes (Settings > System > Power). Source: GUIDs documented by Microsoft Learn,
# "Customize the Windows performance power slider". The all-zero one is the default, "Balanced".
WINDOWS_POWER_MODES = {
    "ded574b5-45a0-4f42-8737-46345c09c238": "best_performance",
    "00000000-0000-0000-0000-000000000000": "balanced",
    "961cc777-2547-4f9d-8174-7d86181b8a7a": "best_efficiency",
}
# Power profile of the firmware. Source: Linux kernel ABI, sysfs-platform_profile.
LINUX_PLATFORM_PROFILE = "/sys/firmware/acpi/platform_profile"

# Modules named one by one in the name of a run folder; more are counted ("4-modules").
RUN_NAME_MODULES = 2
# Start of run.json read to know when a run started: `meta` comes first, `started_at` within the
# first few hundred characters.
RUN_HEAD_CHARS = 4096

# Windows power plans with a fixed GUID. The power mode above acts on the Balanced plan only;
# with a plan not listed here (a maker's or the user's own) nothing is said. Source: Microsoft
# Learn, "Power policy settings" (GUID_TYPICAL/MIN/MAX_POWER_SAVINGS in winnt.h).
WINDOWS_BALANCED_PLAN = "381b4222-f694-41f0-9685-ff5bb260df2e"
WINDOWS_POWER_PLANS = {
    "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "high_performance_plan",
    "a1841308-3541-4fab-bc81-f71556f20b4a": "power_saver_plan",
}

# After a stop from the app, time given to the programs of a test to end by themselves before they
# are closed. Maintainer decision 2026-12-22.
STOP_GRACE_S = 3.0

# Longest single wait for work in other processes, so that a stop is noticed in between.
INTERRUPT_POLL_S = 0.5

# Tests whose measurement needs high priority, with the reason. All the others run at normal
# priority (a test here passes `scheduling.needed(id)` to `proc.run`): throughput (7-Zip, Blender, ffmpeg, compilers, llama, storage, games) stands for
# programs that run like that, and Microsoft asks to use the high class "with care" and for short
# work only (Microsoft Learn, "Scheduling Priorities"). `audio.dsp_rt` asks the system for real-time
# audio threads by itself, as an audio program does. The network latencies are milliseconds, met
# at normal priority by calls and games. Never the Realtime class of Windows.
HIGH_PRIORITY_TESTS = {
    "memory.latency": "one thread timing single accesses of a few ns: another program on the core"
    " empties the caches being measured",
}
# Assumption: on Windows the read bandwidth of the same probe runs at high priority too, as in every
# run so far; elsewhere at normal.
# winbase.h, *_PRIORITY_CLASS. NORMAL is asked explicitly: a program started by one below normal
# would run below normal too (Microsoft Learn, CreateProcessW).
WINDOWS_PRIORITY_CLASSES = {
    "idle": 0x40,
    "below normal": 0x4000,
    "normal": 0x20,
    "above normal": 0x8000,
    "high": 0x80,
    "realtime": 0x100,
}
WINDOWS_PROCESS_SET_INFORMATION = 0x0200  # winnt.h
WINDOWS_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WINDOWS_STILL_ACTIVE = 259  # minwinbase.h, STATUS_PENDING: what a running process answers
# processthreadsapi.h: ProcessPowerThrottling, and PROCESS_POWER_THROTTLING_CURRENT_VERSION and
# _EXECUTION_SPEED of its state.
WINDOWS_POWER_THROTTLING_CLASS = 4
WINDOWS_POWER_THROTTLING_VERSION = 1
WINDOWS_POWER_THROTTLING_SPEED = 1
