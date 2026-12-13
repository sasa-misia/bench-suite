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
