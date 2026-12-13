"""Tunables of the PC-state scan (domain `pcstate`): sampling windows, thresholds, scan caps,
folder exclusion lists and Windows format constants, each with its source."""

# --- processes ----------------------------------------------------------------------------

# Observation window of background processes and number of snapshots in it. Several snapshots
# give an average and a peak per app; the window is short at quick so the whole domain stays
# within ~2 minutes. Maintainer decision 2026-12-13.
PROC_WINDOW_S = {"quick": 10.0, "standard": 30.0, "deep": 60.0}
PROC_SNAPSHOTS = {"quick": 6, "standard": 11, "deep": 21}

# Apps listed in the report table (biggest consumers first). Maintainer decision 2026-12-13.
PROC_TOP_N = 15

# Per-app thresholds for a WARNING. CPU is the average share of the WHOLE machine (all logical
# CPUs = 100%, the Task Manager convention): 5% is ~1 core of a 16-thread laptop busy all the
# time in the background. 1.5 GB private memory is ~10% of a 16 GB machine. 5 MB/s sustained
# disk I/O at idle is a scanner/sync/indexer at work. Maintainer decision 2026-12-13.
APP_CPU_WARN_PCT = 5.0
APP_RAM_WARN_GB = 1.5
APP_IO_WARN_MBPS = 5.0

# Whole background (non-OS apps) load that disturbs benchmarks and real-time audio: the
# runner's own "quiet CPU" gate uses a similar order of magnitude. Maintainer decision
# 2026-12-13.
BACKGROUND_CPU_WARN_PCT = 10.0
BACKGROUND_RAM_WARN_PCT = 40.0  # share of the installed RAM taken by non-OS apps

# OS classification (assumption, stated in the report): executables under these folders are
# part of the operating system. %SystemRoot% is Windows itself; Defender lives outside it but
# is an OS component (Microsoft docs: "Microsoft Defender Antivirus in Windows").
WINDOWS_OS_DIRS = (
    "%SystemRoot%",
    "%ProgramData%\\Microsoft\\Windows Defender",
    "%ProgramFiles%\\Windows Defender",
    "%ProgramFiles%\\Windows Defender Advanced Threat Protection",
)
# Kernel pseudo-processes without an executable file (Task Manager shows them as "System").
WINDOWS_PSEUDO_PROCESSES = frozenset(
    {
        "system",
        "system idle process",
        "idle",
        "registry",
        "memory compression",
        "memcompression",
        "secure system",
    }
)
# Idle time accounted to a pseudo-process (Windows "System Idle Process", pid 0): free CPU.
IDLE_PROCESSES = frozenset({"system idle process", "idle"})
# Linux: kernel threads have no executable; systemd and its helpers are the OS.
LINUX_OS_DIRS = ("/usr/lib/systemd", "/lib/systemd", "/usr/sbin", "/sbin")
# macOS: Apple's own binaries (sealed system volume).
DARWIN_OS_DIRS = ("/System", "/usr/libexec", "/usr/sbin", "/sbin")

# GPU per-process utilisation: raw counter class (locale independent, unlike Get-Counter
# paths) sampled at the start and the end of the process window.
GPU_TIMEOUT_EXTRA_S = 30.0

# --- startup ------------------------------------------------------------------------------

# More enabled third-party startup items than this is "many": each adds seconds of disk and
# CPU work right after logon (Microsoft: "Manage startup apps", Task Manager startup impact).
# Maintainer decision 2026-12-13.
STARTUP_MANY_ITEMS = 10
# Boot performance events (Diagnostics-Performance 100-110) read back, newest first.
BOOT_EVENTS_MAX = 200
BOOT_RECENT_COUNT = 10
# A boot slower than this (event 100 BootTime) is worth a look on an SSD machine; Windows
# itself flags boots as degraded per its own baseline. Maintainer decision 2026-12-13.
BOOT_SLOW_S = 60.0
# A single app/driver/service that adds more than this delay to boot (events 101-110
# DegradationTime) is listed. Maintainer decision 2026-12-13.
BOOT_ITEM_DELAY_WARN_MS = 2000.0
STARTUP_TIMEOUT_S = 120.0

# StartupApproved value (Task Manager "Startup apps" state): the first byte is even when the
# item is enabled (0x02, 0x06) and odd when the user disabled it (0x03, 0x07). Reverse
# engineered and widely documented (e.g. Sysinternals Autoruns behaviour); stated as an
# assumption.
STARTUP_APPROVED_DISABLED_BIT = 1

# --- disk usage ---------------------------------------------------------------------------

# Scan caps per category and for heuristics: entries visited and seconds. A capped scan is a
# lower bound and is labelled as such. Maintainer decision 2026-12-13.
SCAN_MAX_ENTRIES = {"quick": 150_000, "standard": 600_000, "deep": 3_000_000}
SCAN_MAX_SECONDS = {"quick": 8.0, "standard": 30.0, "deep": 120.0}
# Whole disk_usage budget for the leftover heuristic and the user-profile overview.
LEFTOVER_BUDGET_S = {"quick": 15.0, "standard": 60.0, "deep": 240.0}
PROFILE_BUDGET_S = {"quick": 15.0, "standard": 60.0, "deep": 300.0}
PROFILE_MAX_ENTRIES = {"quick": 400_000, "standard": 1_500_000, "deep": 8_000_000}
# The walker reads the clock every this many entries (a clock call per entry costs ~5%).
SCAN_CLOCK_CHECK_EVERY = 256
PROFILE_DEPTH = 2  # folders reported: <profile>\A and <profile>\A\B
TOP_FOLDERS_N = 15
TOP_LEFTOVERS_N = 20
# Possible leftovers smaller than this are not listed (noise of empty config folders).
LEFTOVER_MIN_MB = 50.0
# A junk category below this is not worth a finding. Maintainer decision 2026-12-13.
JUNK_FINDING_MIN_GB = 0.5
# Total reclaimable space above this is a WARNING, and system-drive free space below this
# share is a WARNING (same rule as system.low_free_space in parameters/system.py).
RECLAIMABLE_WARN_GB = 10.0
# Leftover matching: tokens shorter than this are too generic to match a folder by substring.
LEFTOVER_MIN_TOKEN_LEN = 4

# Top-level folders of AppData, LocalAppData, ProgramData and Program Files that belong to
# Windows, to common runtimes or to shared vendor trees: never "possible leftovers".
# Rationale: they are created by Windows itself or shared by many programs, so the absence of
# a same-named uninstall entry says nothing. Maintainer decision 2026-12-13.
LEFTOVER_EXCLUDED = frozenset(
    {
        "microsoft",
        "windows",
        "packages",
        "temp",
        "tmp",
        "programs",
        "common files",
        "microsoft shared",
        "windowsapps",
        "windows defender",
        "windows nt",
        "windows mail",
        "windows media player",
        "windows photo viewer",
        "windows portable devices",
        "windows security",
        "windows sidebar",
        "windowspowershell",
        "internet explorer",
        "modifiablewindowsapps",
        "reference assemblies",
        "msbuild",
        "dotnet",
        "microsoft.net",
        "uninstall information",
        "installshield installation information",
        "package cache",
        "regid.1991-06.com.microsoft",
        "ssh",
        "usoshared",
        "usoprivate",
        "soft",
        "comms",
        "connecteddevicesplatform",
        "d3dscache",
        "crashdumps",
        "peernetworking",
        "history",
        "placeholdertilelogofolder",
        "publishers",
        "virtualstore",
        "desktop.ini",
        "intel",
        "nvidia",
        "nvidia corporation",
        "amd",
        "realtek",
        "application data",
        "start menu",
        "templates",
        "device stage",
        "chocolatey",
        "docker",
        "github",
        "npm",
        "npm-cache",
        "pip",
        "uv",
        "yarn",
        "pnpm",
        "nuget",
        "mozilla",
        "google",
        "jetbrains",
        "programdata",
        "mozilla firefox",
        "common",
        "identities",
        "adobe",
        "wsl",
        "apple",
        "oracle",
        "java",
        "python",
        "node",
        "nodejs",
    }
)

# --- events -------------------------------------------------------------------------------

# Days of event log read back, and the cap of events per category.
EVENT_DAYS = {"quick": 30, "standard": 60, "deep": 90}
EVENT_MAX_PER_QUERY = 500
EVENTS_TIMEOUT_S = 120.0
# Uptime beyond this means updates and driver fixes are waiting for a restart; Fast Startup
# makes "shut down" not reset uptime. Maintainer decision 2026-12-13.
UPTIME_WARN_DAYS = 14.0
# No Windows (quality/cumulative) update installed for longer than this: Microsoft ships one
# every month (Patch Tuesday); 45 days = one missed cycle. Maintainer decision 2026-12-13.
UPDATE_STALE_DAYS = 45
# Unexpected shutdowns (Kernel-Power 41) in the window before it becomes a WARNING: a single
# one is usually a forced power-off. Maintainer decision 2026-12-13.
KERNEL_POWER_WARN_COUNT = 2
# Crashes of the same app in the window before it is listed. Maintainer decision 2026-12-13.
APP_CRASH_WARN_COUNT = 3
# Application Error 1000 properties: 0 app name, 1 version, 2 timestamp, 3 faulting module
# (event template of the "Application Error" provider).
APP_CRASH_MODULE_PROP = 3
TOP_CRASHING_APPS_N = 10

# Storage error events by provider (System log). Sources: Microsoft Learn "Event ID 7, 11, 51,
# 153 disk errors" (disk.sys: 7 bad block, 11 controller error, 51 paging error, 153 I/O
# retried), stornvme/storahci 129 "reset to device" (Microsoft storage team blog "Understanding
# Event 129"), Ntfs 55 "file system structure is corrupt", 98 only at error level.
DISK_ERROR_EVENTS = {
    "disk": (7, 11, 15, 51, 52, 153, 154),
    "stornvme": (7, 11, 129),
    "storahci": (129,),
    "iaStorAC": (129,),
    "iaStorAVC": (129,),
    "Ntfs": (55,),
    "Microsoft-Windows-Ntfs": (55,),
}
# Of those, the ones meaning data is at risk now (CRITICAL): disk.sys 7 bad block, Ntfs 55
# corrupt file system structure. The others (11 controller error, 129 reset, 153 I/O retried)
# are a WARNING: often cables, USB readers or power management.
DISK_DATA_AT_RISK = frozenset({("disk", 7), ("Ntfs", 55), ("Microsoft-Windows-Ntfs", 55)})
# Service Control Manager: 7000/7009 start failed or timed out, 7023/7024 terminated with
# error, 7031/7034 terminated unexpectedly (Microsoft Learn: Service Control Manager events).
SCM_FAILURE_IDS = (7000, 7001, 7009, 7011, 7023, 7024, 7031, 7034)
# Position of the service name in the event properties when it is not the first: 7009 and 7011
# start with the timeout in milliseconds ("A timeout (30000 milliseconds) was reached while
# waiting for ... the X service").
SCM_SERVICE_PROP = {7009: 1, 7011: 1}

# --- installed programs -------------------------------------------------------------------

# A program with no evidence of use for longer than this is a removal candidate. 180 days
# covers seasonal tools (tax software, yearly projects) better than 90. Maintainer decision
# 2026-12-13.
UNUSED_DAYS = {"quick": 180, "standard": 180, "deep": 180}
# Exe search inside an install folder: depth and entries (programs ship exes in bin/ folders).
PROGRAM_EXE_DEPTH = 3
PROGRAM_SCAN_MAX_ENTRIES = {"quick": 20_000, "standard": 60_000, "deep": 300_000}
PROGRAMS_BUDGET_S = {"quick": 25.0, "standard": 90.0, "deep": 300.0}
TOP_UNUSED_N = 15
# Unused programs taking more than this are a WARNING (same order as RECLAIMABLE_WARN_GB / 2:
# uninstalling is a bigger decision than clearing a cache). Maintainer decision 2026-12-13.
UNUSED_WARN_GB = 5.0
PROGRAMS_TIMEOUT_S = 120.0

# Runtimes, drivers and shared components: never removal candidates, whatever their use
# evidence (other programs or hardware depend on them). Case-insensitive regular expressions
# on DisplayName / Publisher. Maintainer decision 2026-12-13.
DEPENDENCY_NAME_PATTERNS = (
    r"visual c\+\+",
    r"\.net\b",
    r"desktop runtime",
    r"asp\.net",
    r"webview2",
    r"directx",
    r"vulkan",
    r"physx",
    r"openal",
    r"\bruntime\b",
    r"redistributable",
    r"\bdriver\b",
    r"\bchipset\b",
    r"\bfirmware\b",
    r"\bsdk\b",
    r"update health tools",
    r"gameinput",
    r"\baudio\b",
    r"thunderbolt",
    r"bluetooth",
    r"management engine",
    r"serial io",
    r"rapid storage",
    r"windows (app|software) development kit",
    r"java\b",
)
DEPENDENCY_PUBLISHER_PATTERNS = (
    r"^intel",
    r"realtek",
    r"advanced micro devices",
    r"^amd\b",
    r"nvidia",
    r"synaptics",
    r"elan microelectronics",
    r"focusrite",
    r"steinberg",
    r"rme\b",
    r"universal audio",
    r"motu",
    r"qualcomm",
    r"mediatek",
    r"dolby",
    r"waves audio",
    r"conexant",
    r"cirrus logic",
)

# --- Windows format constants (definitions, not tunables) ---------------------------------

# Cloud placeholder attributes (Microsoft Learn: "File Attribute Constants"): the data is not
# on the local disk, so the file takes no local space (OneDrive "solo online").
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000

# FILETIME: 100-ns intervals since 1601-01-01; offset to the Unix epoch in those intervals
# (Microsoft Learn: "Converting a time_t value to a FILETIME").
FILETIME_UNIX_EPOCH = 116_444_736_000_000_000
FILETIME_TICKS_PER_S = 10_000_000
# UserAssist Count value layout on Windows 7+ (72 bytes): uint32 session id at 0, run count
# at 4, focus count at 8, focus time (ms) at 12, FILETIME last run at 60 (Didier Stevens,
# "UserAssist" documentation; forensic references such as RegRipper userassist plugin).
USERASSIST_ENTRY_SIZE = 72
USERASSIST_RUN_COUNT_OFFSET = 4
USERASSIST_FOCUS_COUNT_OFFSET = 8
USERASSIST_LAST_RUN_OFFSET = 60
# KNOWNFOLDERID GUIDs that prefix UserAssist paths (Microsoft Learn: KNOWNFOLDERID) mapped to
# the environment variable that holds the same folder.
KNOWN_FOLDER_ENV = {
    "{6D809377-6AF0-444B-8957-A3773F02200E}": "%ProgramW6432%",
    "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}": "%ProgramFiles(x86)%",
    "{905E63B6-C1BF-494E-B29C-65B732D3D21A}": "%ProgramFiles%",
    "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}": "%SystemRoot%\\System32",
    "{D65231B0-B2F1-4857-A4CE-A8E7C6EA7D27}": "%SystemRoot%\\SysWOW64",
    "{F38BF404-1D43-42F2-9305-67DE0B28FC23}": "%SystemRoot%",
    "{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}": "%LOCALAPPDATA%",
    "{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}": "%APPDATA%",
    "{62AB5D82-FDC1-4DC3-A9DD-070D1D495D97}": "%ProgramData%",
    "{374DE290-123F-4565-9164-39C4925E467B}": "%USERPROFILE%\\Downloads",
    "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}": "%USERPROFILE%\\Desktop",
}
