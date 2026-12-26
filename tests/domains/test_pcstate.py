"""Tests of the pcstate domain: process aggregation, startup parsing, size walker, junk
categories and event-log grouping (pure logic, synthetic and recorded samples)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchsuite.core import registry
from benchsuite.core.i18n import T, Text, UserText, catalog, platform_text, render
from benchsuite.core.model import Severity
from benchsuite.domains.pcstate import common, startup
from benchsuite.domains.pcstate.disk_categories import INFO, JUNK, Category
from benchsuite.domains.pcstate.disk_logic import (
    PARTIAL,
    Measured,
    category_metrics,
    category_row,
    free_space_findings,
)
from benchsuite.domains.pcstate.disk_usage import keep_leftover
from benchsuite.domains.pcstate.events_logic import (
    by_device,
    by_service,
    capped_categories,
    crash_groups,
    group_by,
    hardware_findings,
    pending_reboot_flags,
    pending_reboot_reasons,
    software_findings,
    state_findings,
)
from benchsuite.domains.pcstate.process_logic import (
    AppUsage,
    ProcSample,
    ServiceInfo,
    Snapshot,
    aggregate,
    app_findings,
    classify,
    series,
    third_party_services,
    with_gpu,
)
from benchsuite.domains.pcstate.scan import (
    CAP_ENTRIES,
    CAP_TIME,
    Limits,
    SizeResult,
    measure_paths,
    walk_size,
)
from benchsuite.domains.pcstate.startup_logic import (
    StartupItem,
    approved_enabled,
    boot_summary,
    findings,
    task_enabled,
    windows_items,
)
from benchsuite.parameters.pcstate import (
    EVENT_MAX_PER_QUERY,
    LEFTOVER_MIN_MB,
    STARTUP_MANY_ITEMS,
)
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "samples"
WIN_ROOTS = (common.norm("C:\\Windows"),)


def _keys(text: UserText) -> set[str]:
    """Every catalog key in a (possibly nested) text."""
    if not isinstance(text, Text):
        return set()
    nested = (_keys(v) for v in text.params.values() if isinstance(v, Text))
    return {text.key}.union(*nested)


def _sample(name: str) -> dict:
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


# --- processes ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "exe", "expected"),
    [
        ("System", None, True),
        ("MemCompression", None, True),
        ("svchost.exe", "C:\\Windows\\System32\\svchost.exe", True),
        ("chrome.exe", "C:\\Program Files\\Google\\Chrome\\chrome.exe", False),
        ("C:\\WindowsApps-lookalike.exe", "C:\\WindowsApps\\x.exe", False),  # prefix, not folder
        ("protected.exe", None, None),
    ],
)
def test_classify_windows(name: str, exe: str | None, expected: bool | None) -> None:
    assert classify(name, exe, "windows", WIN_ROOTS) is expected


def test_classify_linux_kernel_thread() -> None:
    assert classify("kworker/0:1", "", "linux", ()) is True


def _snap(t: float, *procs: ProcSample) -> Snapshot:
    return Snapshot(t, {p.pid: p for p in procs})


def test_aggregate_groups_by_executable_and_normalises_cpu() -> None:
    chrome = "C:\\Program Files\\Google\\Chrome\\chrome.exe"
    snaps = [
        _snap(
            0.0,
            ProcSample(1, "chrome.exe", chrome, 10.0, 100_000_000, 0),
            ProcSample(2, "chrome.exe", chrome, 5.0, 50_000_000, 0),
            ProcSample(9, "python.exe", "C:\\py\\python.exe", 0.0, 1, 0),
            ProcSample(0, "System Idle Process", None, 0.0, 0, 0),
        ),
        _snap(
            2.0,
            ProcSample(1, "chrome.exe", chrome, 11.0, 100_000_000, 4_000_000),
            ProcSample(2, "chrome.exe", chrome, 6.0, 150_000_000, 0),
            ProcSample(9, "python.exe", "C:\\py\\python.exe", 16.0, 1, 0),
            ProcSample(0, "System Idle Process", None, 6.0, 0, 0),
        ),
    ]
    apps = aggregate(
        snaps, logical_cpus=4, os_name="windows", os_roots=WIN_ROOTS, excluded_pids=frozenset({9})
    )
    assert [a.app for a in apps] == ["chrome.exe"]  # own process and idle excluded
    a = apps[0]
    # 2 CPU-seconds over 2 s on 4 logical CPUs = 25% of the whole machine.
    assert a.cpu_avg_pct == pytest.approx(25.0)
    assert a.processes == 2
    assert a.ram_avg_gb == pytest.approx(0.2)  # (0.15 + 0.25) / 2
    assert a.ram_peak_gb == pytest.approx(0.25)
    assert a.io_mbps == pytest.approx(2.0)
    assert a.is_os is False


def test_series_skips_unreadable_values_instead_of_zero() -> None:
    snaps = [
        _snap(0.0, ProcSample(1, "x", "x.exe", None, None, None)),
        _snap(1.0, ProcSample(1, "x", "x.exe", None, None, None)),
    ]
    s = series(snaps, {1}, 8)
    assert s.cpu_pct == () and s.ram_bytes == () and s.counts == (1, 1)


def test_aggregate_needs_two_snapshots() -> None:
    with pytest.raises(ValueError, match="two snapshots"):
        aggregate([_snap(0.0)], 4, "windows", WIN_ROOTS)


def test_third_party_services_filters_os_and_microsoft() -> None:
    svcs = [
        ServiceInfo(
            "VSSERV",
            "Virus Shield",
            '"C:\\Program Files\\AV\\bd.exe" -s',
            "automatic",
            "running",
            4,
        ),
        ServiceInfo(
            "Dnscache",
            "DNS",
            "C:\\Windows\\system32\\svchost.exe -k NetworkService",
            "automatic",
            "running",
            5,
        ),
        ServiceInfo(
            "Edge",
            "Edge Update",
            '"C:\\Program Files (x86)\\Microsoft\\EdgeUpdate\\u.exe" /svc',
            "automatic",
            "stopped",
            None,
        ),
    ]
    publishers = {
        common.norm(
            "C:\\Program Files (x86)\\Microsoft\\EdgeUpdate\\u.exe"
        ): "Microsoft Corporation"
    }
    out = third_party_services(svcs, WIN_ROOTS, publishers)
    assert [(s.name, exe) for s, exe, _p in out] == [("VSSERV", "C:\\Program Files\\AV\\bd.exe")]


@pytest.mark.parametrize(
    ("command", "exe"),
    [
        ('"C:\\Program Files\\A B\\app.exe" /background', "C:\\Program Files\\A B\\app.exe"),
        (
            "C:\\Program Files\\pCloud Drive\\pCloud.exe --x",
            "C:\\Program Files\\pCloud Drive\\pCloud.exe",
        ),
        ("rundll32.exe C:\\x\\y.dll,Entry", "rundll32.exe"),
        ("ctfmon", "ctfmon"),
    ],
)
def test_exe_from_command(command: str, exe: str) -> None:
    assert common.exe_from_command(command) == exe


def test_app_findings_thresholds() -> None:
    heavy = AppUsage("miner.exe", "C:\\x\\miner.exe", False, 1, 30.0, 60.0, 0.1, 0.1, 0.0)
    light = AppUsage("tray.exe", "C:\\x\\tray.exe", False, 1, 0.1, 0.2, 0.05, 0.05, 0.0)
    system = AppUsage(
        "svchost.exe", "C:\\Windows\\svchost.exe", True, 90, 50.0, 60.0, 2.0, 2.0, 9.0
    )
    out = app_findings([heavy, light, system], publishers={}, os_name="windows")
    assert [f.id for f in out] == ["pcstate.heavy_app"]
    assert isinstance(out[0].message, Text) and out[0].message.params["app"] == "miner.exe"
    assert out[0].severity is Severity.WARNING
    assert "pcstate.processes.finding.heavy_app.advice_unknown_publisher" in _keys(
        out[0].recommendation
    )


def test_app_findings_unreadable_app_is_not_evaluated() -> None:
    denied = AppUsage("locked.exe", "C:\\x\\locked.exe", False, 1, None, None, None, None, None)
    out = app_findings([denied], publishers={}, os_name="windows")
    assert [f.id for f in out] == ["pcstate.apps_not_evaluated"]
    assert out[0].evidence == "locked.exe"


def test_with_gpu_is_none_when_no_pid_in_counters() -> None:
    apps = [
        AppUsage("a.exe", None, False, 2, 1.0, 1.0, 0.1, 0.1, 0.0),
        AppUsage("b.exe", None, False, 1, 1.0, 1.0, 0.1, 0.1, 0.0),
    ]
    out = with_gpu(apps, {1: 5.0, 7: 9.0}, {"a.exe": {1, 2}, "b.exe": {3}})
    assert [a.gpu_pct for a in out] == [5.0, None]  # only pids found are summed; none -> None


# --- startup --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("byte", "enabled"), [(None, True), (2, True), (6, True), (3, False), (7, False), (1, False)]
)
def test_startup_approved_state(byte: int | None, enabled: bool) -> None:
    assert approved_enabled(byte) is enabled


def test_windows_items_from_recorded_sample() -> None:
    items = windows_items(_sample("pcstate_startup_windows.json"))
    by_name = {i.name: i for i in items}
    assert len(items) == 8
    assert by_name["OneDrive"].exe == "C:\\Program Files\\Microsoft OneDrive\\OneDrive.exe"
    assert by_name["electron.app.Notion"].enabled is False
    assert by_name["pCloud"].enabled is True  # never toggled in Task Manager
    assert by_name["AudientAppLauncher Autostart.lnk"].enabled is True
    assert by_name["\\Vendor\\Updater"].enabled is False
    assert by_name["\\Vendor\\Updater"].exe == "C:\\Program Files\\Vendor\\upd.exe"
    assert by_name["AudientAppLauncher Autostart.lnk"].source == T(
        "pcstate.startup.source.folder_all_users"
    )


@pytest.mark.parametrize(
    ("state", "enabled"),
    [("Ready", True), ("Running", True), ("Disabled", False), (None, None), ("", None)],
)
def test_task_without_state_is_unknown_not_enabled(state: str | None, enabled: bool | None) -> None:
    assert task_enabled(state) is enabled
    raw = {"tasks": [{"path": "\\T", "execute": "x.exe", "state": state, "triggers": ["Logon"]}]}
    assert windows_items(raw)[0].enabled is enabled


def test_boot_summary_and_findings() -> None:
    events = [
        {
            "id": 100,
            "time": "2026-12-10T08:00:00",
            "data": {"BootTime": "45000", "MainPathBootTime": "20000", "BootPostBootTime": "25000"},
        },
        {
            "id": 100,
            "time": "2026-12-12T08:00:00",
            "data": {"BootTime": "90000", "MainPathBootTime": "30000", "BootPostBootTime": "60000"},
        },
        {
            "id": 101,
            "time": "2026-12-12T08:00:00",
            "data": {"Name": "slow.exe", "FriendlyName": "Slow App", "DegradationTime": "5000"},
        },
        {
            "id": 101,
            "time": "2026-12-10T08:00:00",
            "data": {"Name": "slow.exe", "FriendlyName": "Slow App", "DegradationTime": "3000"},
        },
        {
            "id": 102,
            "time": "2026-12-10T08:00:00",
            "data": {"Name": "fast.sys", "DegradationTime": "100"},
        },
    ]
    b = boot_summary(events)
    assert b.boots_s == (90.0, 45.0)  # newest first
    assert b.main_path_s == 30.0 and b.post_boot_s == 60.0
    assert [(r["item"], r["delay_ms"], r["times"]) for r in b.slow_items] == [
        ("Slow App", 5000.0, 2)
    ]
    ids = {f.id for f in findings([], [], b, os_name="windows")}
    assert ids == {"pcstate.slow_boot", "pcstate.boot_slowed_by"}
    (slow_mac,) = [f for f in findings([], [], b, os_name="darwin") if f.id == "pcstate.slow_boot"]
    assert "Login Items" in render(slow_mac.recommendation, "en")
    (slow_linux,) = [f for f in findings([], [], b, os_name="linux") if f.id == "pcstate.slow_boot"]
    assert "Startup Applications" in render(slow_linux.recommendation, "en")


def test_platform_text_rejects_an_unknown_os() -> None:
    with pytest.raises(ValueError, match="no platform text"):
        platform_text("pcstate.startup.advice.where_to_disable", "plan9")


@pytest.mark.parametrize("os_name", ["windows", "linux", "darwin"])
def test_every_platform_text_has_a_catalog_entry(os_name: str) -> None:
    keys = (
        "audio.dsp_rt.note.chains",
        "pcstate.startup.advice.where_to_disable",
        "pcstate.startup.finding.broken_items.recommendation",
        "pcstate.startup.info.state_rule",
        "pcstate.startup.info.microsoft_rule",
        "pcstate.processes.finding.heavy_app.advice_startup",
    )
    for key in keys:
        for lang in ("en", "it"):
            assert platform_text(key, os_name).key in catalog(lang)


@pytest.mark.parametrize(
    ("os_name", "where"),
    [
        ("linux", "pcstate.startup.advice.where_to_disable_linux"),
        ("darwin", "pcstate.startup.advice.where_to_disable_darwin"),
    ],
)
def test_startup_findings_use_the_platform_advice(os_name: str, where: str) -> None:
    items = [
        StartupItem("s", f"p{i}.plist", "cmd", "/missing", True, True)
        for i in range(STARTUP_MANY_ITEMS + 1)
    ]
    broken = StartupItem("s", "old.plist", "cmd", "/gone", True, False)
    found = {f.id: f for f in findings([*items, broken], items, None, os_name=os_name)}
    assert _keys(found["pcstate.many_startup_items"].recommendation) == {where}
    broken_keys = _keys(found["pcstate.broken_startup_items"].recommendation)
    assert broken_keys == {f"pcstate.startup.finding.broken_items.recommendation_{os_name}"}


@pytest.mark.parametrize(
    ("os_name", "scan_name"),
    [("linux", "scan_linux"), ("darwin", "scan_darwin")],
)
def test_startup_run_uses_platform_info_without_microsoft_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, os_name: str, scan_name: str
) -> None:
    ctx = make_context(tmp_path, os_name=os_name)
    monkeypatch.setattr(startup, scan_name, lambda: startup.StartupScan((), None, ()))
    out = startup.run(ctx)
    assert out.info["state_rule"] == T(f"pcstate.startup.info.state_rule_{os_name}")
    assert out.info["microsoft_rule"] == T(f"pcstate.startup.info.microsoft_rule_{os_name}")
    assert "microsoft_entries" not in out.info


@pytest.mark.parametrize(
    ("os_name", "key"),
    [
        ("linux", "pcstate.processes.finding.heavy_app.advice_startup_linux"),
        ("darwin", "pcstate.processes.finding.heavy_app.advice_startup_darwin"),
    ],
)
def test_heavy_app_advice_follows_the_platform(os_name: str, key: str) -> None:
    heavy = AppUsage("miner.exe", "/x/miner.exe", False, 1, 30.0, 60.0, 0.1, 0.1, 0.0)
    (finding,) = app_findings([heavy], publishers={}, os_name=os_name)
    assert key in _keys(finding.recommendation)


# --- size walker ----------------------------------------------------------------------------


def _tree(root: Path) -> None:
    (root / "a" / "b").mkdir(parents=True)
    (root / "f1").write_bytes(b"x" * 100)
    (root / "a" / "f2").write_bytes(b"x" * 200)
    (root / "a" / "b" / "f3").write_bytes(b"x" * 300)


def test_walk_size_complete(tmp_path: Path) -> None:
    _tree(tmp_path)
    r = walk_size(str(tmp_path), Limits(1000, 60.0))
    assert (r.bytes, r.files, r.complete, r.lower_bound) == (600, 3, True, False)


def test_walk_size_depth_and_entry_cap_are_lower_bounds(tmp_path: Path) -> None:
    _tree(tmp_path)
    assert walk_size(str(tmp_path), Limits(1000, 60.0, max_depth=0)).bytes == 100
    capped = walk_size(str(tmp_path), Limits(2, 60.0))
    assert capped.complete is False and capped.cap == CAP_ENTRIES and capped.lower_bound


def test_walk_size_time_cap_with_fake_clock(tmp_path: Path) -> None:
    for i in range(600):
        (tmp_path / f"f{i}").write_bytes(b"")
    ticks = iter(range(10_000))
    r = walk_size(str(tmp_path), Limits(10_000, 5.0), clock=lambda: float(next(ticks)) * 10)
    assert r.complete is False and r.cap == CAP_TIME


def test_walk_size_missing_and_file(tmp_path: Path) -> None:
    missing = walk_size(str(tmp_path / "nope"), Limits(10, 1.0))
    assert missing.exists is False and missing.known
    (tmp_path / "f").write_bytes(b"x" * 7)
    assert walk_size(str(tmp_path / "f"), Limits(10, 1.0)).bytes == 7


def test_measure_paths_sums_roots(tmp_path: Path) -> None:
    _tree(tmp_path)
    r = measure_paths(
        [str(tmp_path / "f1"), str(tmp_path / "a"), str(tmp_path / "none")], Limits(1000, 60.0)
    )
    assert (r.bytes, r.files, r.exists) == (600, 3, True)


# --- disk categories ------------------------------------------------------------------------


def test_reclaimable_counts_only_junk_and_flags_partial() -> None:
    junk = Category("temp_user", T("x"), JUNK, (), T("x"))
    info = Category("downloads", T("x"), INFO, (), T("x"))
    measured = [
        Measured(
            junk, SizeResult("t", True, bytes=2_000_000_000, files=5, complete=False, cap=CAP_TIME)
        ),
        Measured(info, SizeResult("d", True, bytes=9_000_000_000, files=9)),
        Measured(Category("dev_npm", T("x"), JUNK, (), T("x")), SizeResult("n", exists=False)),
    ]
    metrics = {m.key: m for m in category_metrics(measured)}
    assert metrics["reclaimable_gb"].value == pytest.approx(2.0)
    assert metrics["reclaimable_gb"].note == PARTIAL
    assert "disk_dev_npm_gb" not in metrics  # absent folder: no metric
    assert category_row(measured[0])["size_gb"] == T("pcstate.common.at_least_gb", gb=2.0)


def test_unreadable_category_is_unknown_not_zero() -> None:
    unreadable = SizeResult("w", True, unreadable_dirs=1, root_readable=False)
    m = Measured(Category("temp_windows", T("x"), JUNK, (), T("x")), unreadable)
    assert category_row(m)["size_gb"] == T("pcstate.common.not_available")
    assert [x.key for x in category_metrics([m])] == ["reclaimable_gb"]


def test_free_space_finding() -> None:
    assert free_space_findings(50.0, 500.0, 3.0) == []
    assert free_space_findings(20.0, 500.0, 3.0)[0].severity is Severity.WARNING


# --- events ---------------------------------------------------------------------------------


def test_event_grouping_on_recorded_sample() -> None:
    data = _sample("pcstate_events_windows.json")
    services = group_by(data["service_failures"], by_service)
    assert [(g.key, g.count) for g in services][:1] == [("GoogleUpdaterService144.0.7547.0", 2)]
    assert "WSearch" in {g.key for g in services}  # 7011: name is the second property
    crashes = crash_groups(data["app_crash"])
    assert crashes[0].key == "FirmwareUpdateTool.exe" and crashes[0].count == 2
    assert "PROPSYS.dll" in crashes[0].detail
    disk = group_by(data["disk"], by_device)
    assert disk[0].key == "disk 153 (\\Device\\Harddisk2\\DR3)" and disk[0].count == 2


def test_hardware_findings_severity() -> None:
    data = _sample("pcstate_events_windows.json")
    out = {f.id: f for f in hardware_findings(data, 30)}
    assert out["pcstate.disk_errors"].severity is Severity.WARNING  # 11/153: not data loss yet
    risky = {
        "disk": [
            {
                "provider": "disk",
                "id": 7,
                "level": 2,
                "props": ["\\Device\\Harddisk0\\DR0"],
                "time": "t",
            }
        ],
        "whea": [
            {
                "provider": "Microsoft-Windows-WHEA-Logger",
                "id": 18,
                "level": 2,
                "props": [],
                "time": "t",
            }
        ],
    }
    sev = {f.id: f.severity for f in hardware_findings(risky, 30)}
    assert sev == {
        "pcstate.disk_errors": Severity.CRITICAL,
        "pcstate.whea_errors": Severity.CRITICAL,
    }


def test_state_findings() -> None:
    flags = pending_reboot_flags({"cbs": True, "windows_update": False, "file_rename": True})
    assert flags == ["cbs", "file_rename"]
    assert len(pending_reboot_reasons(dict.fromkeys(flags, True))) == 2
    out = {f.id: f.severity for f in state_findings(30.0, flags, 90, "KB1 (2026-09-01)")}
    assert out == {
        "pcstate.pending_reboot": Severity.WARNING,
        "pcstate.long_uptime": Severity.INFO,
        "pcstate.stale_updates": Severity.WARNING,
    }
    rename_only = pending_reboot_flags({"file_rename": True})
    assert state_findings(1.0, rename_only, 3, "")[0].severity is Severity.INFO


def test_domain_is_registered() -> None:
    reg = registry.load()
    ids = [b.id for b in reg.benchmarks if b.domain == "pcstate"]
    assert ids == [
        "pcstate.processes",
        "pcstate.anomalies",
        "pcstate.startup",
        "pcstate.disk_usage",
        "pcstate.events",
        "pcstate.programs",
    ]
    assert reg.domain("pcstate").order == 5


def _events(n: int, provider: str = "disk", eid: int = 153) -> list[dict]:
    return [
        {
            "provider": provider,
            "id": eid,
            "level": 3,
            "props": [r"\Device\Harddisk1\DR1"],
            "time": "t",
        }
        for _ in range(n)
    ]


def test_capped_event_query_says_at_least_and_partial() -> None:
    data = {"disk": _events(3), "app_crash": [], "capped": ["disk disk"]}
    assert capped_categories(data) == {"disk"}
    (finding,) = hardware_findings(data, 30)
    assert finding.message == T(
        "pcstate.events.finding.disk_errors.message",
        count=T("pcstate.events.at_least", count=3),
    )
    assert isinstance(finding.source, Text) and finding.source.key == "pcstate.events.source_capped"
    assert finding.source.params["cap"] == EVENT_MAX_PER_QUERY
    full = {"service_failures": _events(EVENT_MAX_PER_QUERY, "Service Control Manager", 7000)}
    (svc,) = software_findings(full, 30)  # a list that reached the cap is truncated too
    assert isinstance(svc.message, Text)
    assert svc.message.key == "pcstate.events.finding.service_failures.message_partial"


def test_uncapped_event_query_is_a_plain_count() -> None:
    (finding,) = hardware_findings({"disk": _events(2)}, 30)
    assert finding.message == T("pcstate.events.finding.disk_errors.message", count=2)
    assert isinstance(finding.source, Text) and finding.source.key == "pcstate.events.source"


def test_leftover_partial_size_is_kept_as_lower_bound() -> None:
    small = SizeResult("f", True, bytes=1_000, files=1)
    capped = SizeResult("f", True, bytes=1_000, files=1, complete=False, cap=CAP_TIME)
    assert not keep_leftover(small)
    assert keep_leftover(capped)  # may be above the minimum: never dropped as small
    big = SizeResult("f", True, bytes=int(LEFTOVER_MIN_MB * 1e6), files=1)
    assert keep_leftover(big)
    unreadable = SizeResult("f", True, unreadable_dirs=1, root_readable=False)
    assert not keep_leftover(unreadable)  # listed apart by _leftovers, never as a size
