"""Parameters of the integrity domain: which files, libraries and scans it checks."""

# Files Windows cannot work without, below %SystemRoot%. They are always signed by Microsoft.
# Source: Microsoft Learn (boot process, KnownDLLs, graphics and audio stack). Maintainer
# decision 2026-12-13: the ones whose damage explains crashes users actually meet.
SYSTEM_FILES = (
    "explorer.exe",
    *(
        f"System32\\{name}"
        for name in (
            "ntoskrnl.exe", "hal.dll", "ci.dll", "ntdll.dll", "kernel32.dll", "KernelBase.dll",
            "user32.dll", "win32u.dll", "win32k.sys", "win32kfull.sys", "win32kbase.sys",
            "gdi32.dll", "gdi32full.dll", "advapi32.dll", "sechost.dll", "rpcrt4.dll",
            "combase.dll", "ole32.dll", "oleaut32.dll", "shell32.dll", "shlwapi.dll",
            "ucrtbase.dll", "msvcrt.dll", "bcrypt.dll", "crypt32.dll", "wintrust.dll",
            "ws2_32.dll", "winhttp.dll", "wininet.dll", "dwmcore.dll", "uxtheme.dll",
            "d3d11.dll", "d3d12.dll", "dxgi.dll", "AudioSes.dll", "audiodg.exe", "avrt.dll",
            "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
            "svchost.exe", "dwm.exe", "cmd.exe", "reg.exe", "taskmgr.exe",
            "drivers\\ntfs.sys", "drivers\\tcpip.sys", "drivers\\ndis.sys",
            "drivers\\storport.sys", "drivers\\stornvme.sys", "drivers\\dxgkrnl.sys",
            "drivers\\portcls.sys", "drivers\\usbhub3.sys", "drivers\\usbxhci.sys",
        )
    ),
)  # fmt: skip
COMPONENTS_TIMEOUT_S = 120.0

# Shared libraries: id -> (file, part of Windows itself?). A missing Windows part is a problem; a
# missing optional one only matters to the programs that need it, so it is information.
RUNTIMES = {
    "ucrt": ("ucrtbase.dll", True),
    "direct3d_11": ("d3d11.dll", True),
    "direct3d_12": ("d3d12.dll", True),
    "shader_compiler": ("d3dcompiler_47.dll", True),
    "media_foundation": ("mfplat.dll", False),  # absent on Windows N editions
    "vc_runtime": ("vcruntime140.dll", False),
    "vc_library": ("msvcp140.dll", False),
    "vulkan": ("vulkan-1.dll", False),  # installed by the GPU driver
    "opencl": ("opencl.dll", False),
    "directx_9": ("d3dx9_43.dll", False),  # June 2010 redistributable, older games
    "xinput_1_3": ("xinput1_3.dll", False),
}
# .NET Framework 4.8. Source: Microsoft Learn, "Determine which .NET Framework versions are
# installed" (Release >= 528040).
DOTNET_48_RELEASE = 528040

# Programs whose library references are followed, and for how long.
MAX_EXES_PER_PROGRAM = {"quick": 1, "standard": 3, "deep": 10}
LIBRARIES_TIME_S = {"quick": 20.0, "standard": 90.0, "deep": 300.0}
# Files searched inside a program's own folder before a library is called missing.
MAX_PROGRAM_FILES = 20_000
MAX_LISTED = 40

# Library names that are not files (API sets) or that Windows resolves from versioned folders.
API_SET_PREFIXES = ("api-ms-", "ext-ms-")
# Visual C++ 2005/2008 live in WinSxS: library pattern -> folder name fragment.
SIDE_BY_SIDE = {
    r"^(msvc[rpm]|mfcm?|atl|vcomp)80": ".vc80.",
    r"^(msvc[rpm]|mfcm?|atl|vcomp)90": ".vc90.",
}

# Layout of a Windows program file. Source: Microsoft Learn, "PE Format".
PE_POINTER_OFFSET = 0x3C
PE_SECTION_COUNT_OFFSET = 6
PE_OPTIONAL_SIZE_OFFSET = 20
PE_OPTIONAL_HEADER_OFFSET = 24
PE_SECTION_BYTES = 40
PE_SECTION_FIELDS_OFFSET = 8
PE_IMPORT_BYTES = 20
PE_IMPORT_NAME_FIELD = 3
PE32_PLUS = 0x20B
# Offset of the import directory in the optional header, by its magic number.
PE_IMPORT_DIRECTORY_OFFSET = {0x10B: 104, PE32_PLUS: 120}
PE_MAX_LIBRARIES = 1024
PE_MAX_NAME_BYTES = 260

# Windows component store scan. DISM /ScanHealth takes 2-10 minutes, sfc 5-20 (Microsoft docs).
IMAGE_SCAN_TIMEOUT_S = 1800.0
SFC_TIMEOUT_S = 3600.0
SFC_LEVELS = ("deep",)
PACKAGE_VERIFY_TIMEOUT_S = 1200.0
MAX_PACKAGE_LINES = 40
