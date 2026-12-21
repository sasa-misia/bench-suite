"""Step-by-step guides for the problems a run can find: which guide answers which finding.

Texts are catalog entries `fix.<guide>.{title,why,steps,undo}` (one step per line, commands
between backquotes). A guide only tells the user what to do: nothing here runs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase

from benchsuite.core.i18n import T, render
from benchsuite.core.model import Finding, Severity
from benchsuite.core.results import RunRecord
from benchsuite.report.blocks import SEVERITY_ORDER

WINDOWS, LINUX = "windows", "linux"


@dataclass(frozen=True)
class Guide:
    id: str
    answers: tuple[str, ...]  # finding ids, `*` allowed
    verify: tuple[str, ...]  # benchmarks to repeat after the fix
    # Findings that are possible causes of the problem: shown in the guide when the same run
    # has them, so the advice follows this PC. They are hypotheses to test one at a time.
    causes: tuple[str, ...] = ()
    # Systems the steps are written for; empty = any. Elsewhere the finding keeps its own advice.
    platforms: tuple[str, ...] = (WINDOWS,)

    def part(self, name: str) -> str:
        return render(T(f"fix.{self.id}.{name}"))


GUIDES = (
    Guide(
        "audio_dropouts",
        ("audio.deadline_misses", "audio.device_xruns", "audio.device_bursty",
         "audio.dpc_isr_high", "audio.timer_jitter", "audio.loopback_dropouts"),
        ("audio.dsp_rt", "audio.device_stream"),
        causes=("audio.driver_latency_high", "system.power_saving_ac", "system.two_*", "system.tuning_*",
                "system.other_vendor_services", "system.vbs_on", "system.no_pagefile",
                "system.problem_devices", "system.antivirus_realtime", "pcstate.background_load",
                "pcstate.heavy_app", "cpu.sustained_*", "network.gateway_*"),
    ),
    Guide(
        "windows_defaults",
        # audio.mmcss_unavailable: the id of the same finding in runs before 0.2.5
        ("audio.rt_priority_refused", "audio.mmcss_unavailable", "system.tuning_*"),
        ("system.settings", "audio.dsp_rt"),
    ),
    Guide("driver_latency", ("audio.driver_latency_high",), ("audio.driver_latency", "audio.dsp_rt")),
    Guide("linux_realtime", ("audio.rt_priority_refused",), ("audio.dsp_rt",), platforms=(LINUX,)),
    Guide("power_saving", ("system.power_saving_ac",), ("system.settings", "audio.dsp_rt")),
    Guide("pagefile", ("system.no_pagefile",), ("system.inventory",)),
    Guide(
        "local_network",
        ("network.gateway_*", "system.two_wifi"),
        ("network.latency",),
    ),
    Guide(
        "internet",
        ("network.loss_*", "network.rtt_*", "network.no_*", "network.bufferbloat_*"),
        ("network.latency", "network.throughput"),
        causes=("network.gateway_*", "system.two_wifi"),
        platforms=(),
    ),
    Guide("dns", ("network.dns_slow",), ("network.latency",)),
    Guide("two_bluetooth", ("system.two_bluetooth",), ("system.settings",)),
    Guide("other_vendor_services", ("system.other_vendor_services",), ("system.settings",)),
    Guide(
        "overheating",
        ("cpu.sustained_*", "gpu.sustained_throttling", "system.disk_temp"),
        ("cpu.sustained", "gpu.sustained"),
        causes=("pcstate.background_load", "pcstate.heavy_app"),
        platforms=(),
    ),
    Guide(
        "failing_disk",
        ("system.disk_health", "system.disk_wear", "system.disk_errors", "pcstate.disk_errors",
         "integrity.volumes"),
        ("pcstate.events", "storage.diskspd"),
    ),
    Guide(
        "slow_disk",
        ("storage.slow_sustained_write", "storage.nvme_slow_seq_read",
         "storage.small_files_slow_create"),
        ("storage.diskspd", "storage.small_files"),
        causes=("*.low_free_space", "system.disk_*", "system.antivirus_realtime"),
        platforms=(),
    ),
    Guide(
        "free_space",
        ("*.low_free_space", "pcstate.reclaimable_space", "pcstate.junk_*",
         "pcstate.possible_leftovers", "pcstate.unused_programs"),
        ("pcstate.disk_usage",),
    ),
    Guide(
        "slow_startup",
        ("pcstate.slow_boot", "pcstate.boot_slowed_by", "pcstate.many_startup_items",
         "pcstate.broken_startup_items"),
        ("pcstate.startup",),
    ),
    Guide(
        "background_load",
        ("pcstate.background_load", "pcstate.heavy_app"),
        ("pcstate.processes",),
        causes=("pcstate.many_startup_items",),
    ),
    Guide(
        "unwanted_software",
        ("pcstate.suspicious_process", "pcstate.antivirus_detections", "pcstate.setting_*"),
        ("pcstate.anomalies",),
    ),
    Guide(
        "repair_windows",
        ("integrity.system_files_*", "integrity.component_store", "integrity.protected_files",
         "integrity.windows_libraries"),
        ("integrity.components", "integrity.system_scan"),
    ),
    Guide("repair_linux", ("integrity.package_files",), ("integrity.system_scan",),
          platforms=(LINUX,)),
    Guide(
        "drivers",
        ("system.problem_devices", "integrity.drivers_*", "pcstate.bsod",
         "render.blender_gpu_failed", "render.no_hw_encoder", "render.hw_below_realtime_*"),
        ("system.inventory", "integrity.components", "pcstate.events"),
    ),
    Guide(
        "program_errors",
        ("integrity.program_libraries", "pcstate.app_crashes", "pcstate.service_failures"),
        ("integrity.libraries", "pcstate.events"),
    ),
    Guide(
        "hardware_errors",
        ("pcstate.whea_errors", "pcstate.unexpected_shutdowns"),
        ("pcstate.events", "cpu.sustained"),
        causes=("cpu.sustained_*", "system.disk_*"),
    ),
    Guide(
        "update_restart",
        ("pcstate.pending_reboot", "pcstate.long_uptime", "pcstate.stale_updates"),
        ("pcstate.events",),
    ),
    Guide("memory_setup", ("system.ram_*",), ("memory.bandwidth",), platforms=()),
    Guide("vbs", ("system.vbs_on",), ("audio.dsp_rt",)),
    Guide("local_ai", ("ai.model_does_not_fit", "ai.gpu_slower_*"), ("ai.llm",), platforms=()),
    Guide("battery", ("system.battery_health",), ("system.inventory",)),
)  # fmt: skip


def matches(finding_id: str, patterns: Sequence[str]) -> bool:
    return any(fnmatchcase(finding_id, pattern) for pattern in patterns)


def guide_for(finding_id: str, system: str = WINDOWS) -> Guide | None:
    """The guide for a finding on that operating system (`windows`, `linux`, `darwin`)."""
    fits = (g for g in GUIDES if not g.platforms or system in g.platforms)
    return next((g for g in fits if matches(finding_id, g.answers)), None)


@dataclass(frozen=True)
class Applied:
    """A guide, the findings of this run it answers, the possible causes seen in it and the
    benchmarks to repeat: first those that found the problem."""

    guide: Guide
    findings: tuple[Finding, ...]
    causes: tuple[Finding, ...]
    verify: tuple[str, ...]

    @property
    def severity(self) -> Severity:
        return min((f.severity for f in self.findings), key=SEVERITY_ORDER.__getitem__)


def applied(record: RunRecord) -> list[Applied]:
    """The guides of a run, one per problem area, most severe first."""
    findings = record.findings
    system = str(record.meta.platform.get("os") or "")
    out = []
    for guide in GUIDES:
        answered = tuple(f for f in findings if guide_for(f.id, system) is guide)
        if answered:
            others = (f for f in findings if f not in answered)
            causes = tuple(f for f in others if matches(f.id, guide.causes))
            found_by = (
                r.bench_id for r in record.results if any(f in answered for f in r.findings)
            )
            verify = tuple(dict.fromkeys((*found_by, *guide.verify)))
            out.append(Applied(guide, answered, causes, verify))
    return sorted(out, key=lambda a: SEVERITY_ORDER[a.severity])
