"""Space categories measured by pcstate.disk_usage: where each junk/cache/info item lives on
each OS and what the user can do about it. Definitions only (paths with %VARS% and globs)."""

from __future__ import annotations

import glob
from dataclasses import dataclass

from benchsuite.core.i18n import T, Text
from benchsuite.domains.pcstate.common import expand

JUNK = "junk"  # safe to clear: counted in the reclaimable total
INFO = "info"  # shown for context, never counted as reclaimable

TEMP_FILES = T("pcstate.disk_usage.advice.temp_files")
BROWSER = T("pcstate.disk_usage.advice.browser")
DOWNLOADS = T("pcstate.disk_usage.advice.downloads")
USER_CACHE = T("pcstate.disk_usage.advice.user_cache")


@dataclass(frozen=True)
class Category:
    id: str  # stable metric key part: "disk_<id>_gb"
    title: Text
    kind: str  # JUNK or INFO
    patterns: tuple[str, ...]  # %VARS%, ~ and glob wildcards allowed
    advice: Text

    def paths(self) -> list[str]:
        """Existing paths of this category on this machine (globs expanded, sorted)."""
        out: list[str] = []
        for pattern in self.patterns:
            path = expand(pattern)
            if path is None:
                continue
            # An absent plain path stays in the list: walk_size reports exists=False (0 is real).
            out += sorted(glob.glob(path)) if glob.has_magic(path) else [path]
        return out


def _dev(cid: str, title: Text, patterns: tuple[str, ...], advice: Text) -> Category:
    return Category(cid, title, JUNK, patterns, advice)


def _clear_with(command: str) -> Text:
    return T("pcstate.disk_usage.advice.clear_with", command=command)


_BROWSERS = (
    "%LOCALAPPDATA%\\Google\\Chrome\\User Data\\*\\Cache",
    "%LOCALAPPDATA%\\Google\\Chrome\\User Data\\*\\Code Cache",
    "%LOCALAPPDATA%\\Google\\Chrome\\User Data\\*\\GPUCache",
    "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\*\\Cache",
    "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\*\\Code Cache",
    "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\*\\GPUCache",
    "%LOCALAPPDATA%\\BraveSoftware\\Brave-Browser\\User Data\\*\\Cache",
    "%LOCALAPPDATA%\\BraveSoftware\\Brave-Browser\\User Data\\*\\Code Cache",
    "%LOCALAPPDATA%\\Mozilla\\Firefox\\Profiles\\*\\cache2",
)

WINDOWS: tuple[Category, ...] = (
    Category(
        "temp_user", T("pcstate.disk_usage.category.temp_user"), JUNK, ("%TEMP%",), TEMP_FILES
    ),
    Category(
        "temp_windows",
        T("pcstate.disk_usage.category.temp_windows"),
        JUNK,
        ("%SystemRoot%\\Temp",),
        TEMP_FILES,
    ),
    Category(
        "windows_update",
        T("pcstate.disk_usage.category.windows_update"),
        JUNK,
        ("%SystemRoot%\\SoftwareDistribution\\Download",),
        T("pcstate.disk_usage.advice.windows_update"),
    ),
    Category(
        "delivery_optimization",
        T("pcstate.disk_usage.category.delivery_optimization"),
        JUNK,
        (
            "%SystemRoot%\\ServiceProfiles\\NetworkService\\AppData\\Local\\Microsoft\\Windows\\DeliveryOptimization\\Cache",
        ),
        T("pcstate.disk_usage.advice.delivery_optimization"),
    ),
    Category(
        "crash_dumps",
        T("pcstate.disk_usage.category.crash_dumps"),
        JUNK,
        (
            "%LOCALAPPDATA%\\CrashDumps",
            "%SystemRoot%\\Minidump",
            "%SystemRoot%\\MEMORY.DMP",
            "%SystemRoot%\\LiveKernelReports",
        ),
        T("pcstate.disk_usage.advice.crash_dumps"),
    ),
    Category(
        "error_reports",
        T("pcstate.disk_usage.category.error_reports"),
        JUNK,
        (
            "%ProgramData%\\Microsoft\\Windows\\WER\\ReportArchive",
            "%ProgramData%\\Microsoft\\Windows\\WER\\ReportQueue",
            "%LOCALAPPDATA%\\Microsoft\\Windows\\WER",
        ),
        T("pcstate.disk_usage.advice.error_reports"),
    ),
    Category(
        "thumbnails",
        T("pcstate.disk_usage.category.thumbnails"),
        JUNK,
        (
            "%LOCALAPPDATA%\\Microsoft\\Windows\\Explorer\\thumbcache_*.db",
            "%LOCALAPPDATA%\\Microsoft\\Windows\\Explorer\\iconcache_*.db",
        ),
        T("pcstate.disk_usage.advice.thumbnails"),
    ),
    Category(
        "browser_cache", T("pcstate.disk_usage.category.browser_cache"), JUNK, _BROWSERS, BROWSER
    ),
    _dev(
        "dev_npm",
        T("pcstate.disk_usage.category.dev_npm"),
        ("%LOCALAPPDATA%\\npm-cache",),
        _clear_with("npm cache clean --force"),
    ),
    _dev(
        "dev_pip",
        T("pcstate.disk_usage.category.dev_pip"),
        ("%LOCALAPPDATA%\\pip\\Cache",),
        _clear_with("pip cache purge"),
    ),
    _dev(
        "dev_uv",
        T("pcstate.disk_usage.category.dev_uv"),
        ("%LOCALAPPDATA%\\uv\\cache",),
        _clear_with("uv cache clean"),
    ),
    _dev(
        "dev_yarn",
        T("pcstate.disk_usage.category.dev_yarn"),
        ("%LOCALAPPDATA%\\Yarn\\Cache",),
        _clear_with("yarn cache clean"),
    ),
    _dev(
        "dev_pnpm",
        T("pcstate.disk_usage.category.dev_pnpm"),
        ("%LOCALAPPDATA%\\pnpm\\store", "%LOCALAPPDATA%\\pnpm-store"),
        _clear_with("pnpm store prune"),
    ),
    _dev(
        "dev_nuget",
        T("pcstate.disk_usage.category.dev_nuget"),
        ("~\\.nuget\\packages",),
        _clear_with("dotnet nuget locals all --clear"),
    ),
    _dev(
        "dev_gradle",
        T("pcstate.disk_usage.category.dev_gradle"),
        ("~\\.gradle\\caches",),
        T("pcstate.disk_usage.advice.gradle_windows"),
    ),
    _dev(
        "dev_maven",
        T("pcstate.disk_usage.category.dev_maven"),
        ("~\\.m2\\repository",),
        _clear_with("mvn dependency:purge-local-repository"),
    ),
    _dev(
        "dev_cargo",
        T("pcstate.disk_usage.category.dev_cargo"),
        ("~\\.cargo\\registry",),
        _clear_with("cargo cache --autoclean (cargo-cache)"),
    ),
    Category(
        "windows_old",
        T("pcstate.disk_usage.category.windows_old"),
        JUNK,
        ("%SystemDrive%\\Windows.old",),
        T("pcstate.disk_usage.advice.windows_old"),
    ),
    Category(
        "downloads",
        T("pcstate.disk_usage.category.downloads"),
        INFO,
        ("~\\Downloads",),
        T("pcstate.disk_usage.advice.downloads_windows"),
    ),
    Category(
        "hibernation",
        T("pcstate.disk_usage.category.hibernation"),
        INFO,
        ("%SystemDrive%\\hiberfil.sys",),
        T("pcstate.disk_usage.advice.hibernation"),
    ),
    Category(
        "pagefile",
        T("pcstate.disk_usage.category.pagefile"),
        INFO,
        ("%SystemDrive%\\pagefile.sys", "%SystemDrive%\\swapfile.sys"),
        T("pcstate.disk_usage.advice.pagefile"),
    ),
    Category(
        "virtual_disks",
        T("pcstate.disk_usage.category.virtual_disks"),
        INFO,
        (
            "%LOCALAPPDATA%\\Docker\\wsl\\disk\\*.vhdx",
            "%LOCALAPPDATA%\\Docker\\wsl\\data\\*.vhdx",
            "%LOCALAPPDATA%\\Packages\\*\\LocalState\\ext4.vhdx",
            "%LOCALAPPDATA%\\wsl\\*\\ext4.vhdx",
        ),
        T("pcstate.disk_usage.advice.virtual_disks"),
    ),
)

_PORTABLE_DEV = (
    _dev(
        "dev_npm",
        T("pcstate.disk_usage.category.dev_npm"),
        ("~/.npm",),
        _clear_with("npm cache clean --force"),
    ),
    _dev(
        "dev_gradle",
        T("pcstate.disk_usage.category.dev_gradle"),
        ("~/.gradle/caches",),
        T("pcstate.disk_usage.advice.gradle_portable"),
    ),
    _dev(
        "dev_maven",
        T("pcstate.disk_usage.category.dev_maven"),
        ("~/.m2/repository",),
        _clear_with("mvn dependency:purge-local-repository"),
    ),
    _dev(
        "dev_cargo",
        T("pcstate.disk_usage.category.dev_cargo"),
        ("~/.cargo/registry",),
        _clear_with("cargo cache --autoclean (cargo-cache)"),
    ),
)

LINUX: tuple[Category, ...] = (
    Category(
        "trash",
        T("pcstate.disk_usage.category.trash"),
        JUNK,
        ("~/.local/share/Trash",),
        T("pcstate.disk_usage.advice.trash_linux"),
    ),
    Category(
        "user_cache",
        T("pcstate.disk_usage.category.user_cache_linux"),
        JUNK,
        ("~/.cache",),
        USER_CACHE,
    ),
    *_PORTABLE_DEV,
    Category(
        "temp_system",
        T("pcstate.disk_usage.category.temp_system"),
        INFO,
        ("/tmp",),
        T("pcstate.disk_usage.advice.temp_system"),
    ),
    Category(
        "downloads", T("pcstate.disk_usage.category.downloads"), INFO, ("~/Downloads",), DOWNLOADS
    ),
)

DARWIN: tuple[Category, ...] = (
    Category(
        "trash",
        T("pcstate.disk_usage.category.trash"),
        JUNK,
        ("~/.Trash",),
        T("pcstate.disk_usage.advice.trash_darwin"),
    ),
    Category(
        "user_cache",
        T("pcstate.disk_usage.category.user_cache_darwin"),
        JUNK,
        ("~/Library/Caches",),
        USER_CACHE,
    ),
    *_PORTABLE_DEV,
    Category(
        "downloads", T("pcstate.disk_usage.category.downloads"), INFO, ("~/Downloads",), DOWNLOADS
    ),
)

BY_OS = {"windows": WINDOWS, "linux": LINUX, "darwin": DARWIN}

RECYCLE_BIN = Category(
    "recycle_bin",
    T("pcstate.disk_usage.category.recycle_bin"),
    JUNK,
    (),
    T("pcstate.disk_usage.advice.recycle_bin"),
)

# Roots scanned for possible leftovers on Windows (top-level folders only).
LEFTOVER_ROOTS = (
    "%APPDATA%",
    "%LOCALAPPDATA%",
    "%ProgramData%",
    "%ProgramW6432%",
    "%ProgramFiles(x86)%",
)
