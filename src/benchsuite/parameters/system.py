"""Thresholds of the system health checks (domain `system`)."""

# NVMe "Percentage Used" (Get-StorageReliabilityCounter.Wear): 100 = rated endurance consumed
# (NVMe 1.4 spec, SMART / Health Information log, byte 5). Warn early at 80: maintainer
# decision 2026-12-13.
DISK_WEAR_WARN_PCT = 80

# Drive temperature at rest. Consumer NVMe drives start throttling around 70-80 °C (vendor
# datasheets: Samsung 980 PRO WCTEMP 82 °C, WD SN850 ~80 °C). Warn at 70 °C while idle:
# maintainer decision 2026-12-13.
DISK_TEMP_WARN_C = 70

# Free space on the system volume below this share hurts updates, page file and SSD
# garbage collection. Maintainer decision 2026-12-13.
SYSTEM_FREE_WARN_PCT = 10.0

# Battery full-charge capacity vs design capacity: 80% is the usual end-of-life mark
# (Apple: "designed to retain up to 80% of its original capacity" at rated cycles).
BATTERY_HEALTH_WARN_PCT = 80.0

# Windows VBS status value meaning "running" (Win32_DeviceGuard.VirtualizationBasedSecurityStatus).
VBS_RUNNING = 2

# Inventory script timeout, seconds (CIM queries on slow machines take 10-30 s).
INVENTORY_TIMEOUT_S = 180.0

# macOS sysctl query timeout for the CPU brand string (it answers in milliseconds; guards a hang).
CPU_NAME_TIMEOUT_S = 5.0

# Detailed hardware script timeout, seconds (PnP and WMI enumerations).
HARDWARE_TIMEOUT_S = 180.0

# SMBIOS memory device types (Win32_PhysicalMemory.SMBIOSMemoryType).
# Source: DMTF SMBIOS Reference Specification 3.7, Table 77 "Memory Device — Type".
SMBIOS_MEMORY_TYPES = {
    18: "DDR", 19: "DDR2", 20: "DDR2 FB-DIMM", 24: "DDR3", 26: "DDR4", 27: "LPDDR",
    28: "LPDDR2", 29: "LPDDR3", 30: "LPDDR4", 34: "DDR5", 35: "LPDDR5",
}  # fmt: skip

# Windows IsProcessorFeaturePresent ids (winnt.h PF_* constants).
WINDOWS_CPU_FEATURES = {"SSE4.2": 38, "AVX": 39, "AVX2": 40, "AVX-512F": 41}
# Linux /proc/cpuinfo flag names of the same features (kernel arch/x86 cpufeatures.h).
LINUX_CPU_FLAGS = {"SSE4.2": "sse4_2", "AVX": "avx", "AVX2": "avx2", "AVX-512F": "avx512f",
                   "NEON/ASIMD": "asimd"}  # fmt: skip

# Wi-Fi fields dropped from the report: they identify the user's network or device and say
# nothing about hardware quality (matched case-insensitively, English and Italian netsh labels).
WIFI_PRIVATE_KEYS = ("ssid", "bssid", "guid", "profil", "address", "indirizzo", "physical",
                     "fisico", "akm")  # fmt: skip

# --- system.settings ------------------------------------------------------------------------
SETTINGS_TIMEOUT_S = 120.0

# MMCSS SystemResponsiveness: default 20; "values below 10 and above 100 are clamped to 20. A
# value of 100 disables MMCSS". Source: Microsoft Learn, "Multimedia Class Scheduler Service".
MMCSS_MIN_RESPONSIVENESS = 10
MMCSS_OFF = 100
# NetworkThrottlingIndex: default 10 packets per ms while multimedia plays; 0xFFFFFFFF (read
# as -1) turns the protection off. Source: M. Russinovich, "Vista Multimedia Playback and
# Network Throughput" (Microsoft, 2007).
NETWORK_THROTTLING_OFF = (-1, 0xFFFFFFFF)
# Win32PrioritySeparation on client Windows: 0x02 (default) leaves length and variability to
# the client defaults (short, variable); 0x26 states the same explicitly.
# Source: Microsoft embedded blog, "Master Your Quantum"; Windows Internals 7th ed., ch. 4.
PRIORITY_SAME_AS_DEFAULT = (0x26,)
WINDOWS_CLIENT = 1  # Win32_OperatingSystem.ProductType: 1 = workstation
# Start type of the power drivers that ship with Windows (file company: Microsoft), read on a
# clean Windows 11 26300 with an Intel CPU; on AMD the same files are reported as boot drivers.
BOOT_START = 0

# Values of an untouched Windows 11 that do not depend on the power plan.
WINDOWS_DEFAULTS = {"system_responsiveness": 20, "network_throttling": 10,
                    "priority_separation": 2, "intelpep": BOOT_START,
                    "IntelPMT": BOOT_START, "cpu_idle_disabled": 0}  # fmt: skip

# Platform services useful only with that maker's CPU or GPU. Network and Bluetooth services
# are left out: an Intel Wi-Fi card in an AMD PC needs them. Service names as registered.
VENDOR_SERVICES = {
    "Intel": ("dptftcs", "ipfsvc", "jhi_service", "WMIRegistrationService", "DSAService",
              "DSAUpdateService", "SystemUsageReportSvc_QUEENCREEK", "Intel(R) SUR QC SAM"),
}  # fmt: skip
