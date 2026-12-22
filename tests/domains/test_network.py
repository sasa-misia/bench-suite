"""Network domain: ping/route parsers on samples, RTT statistics, rate window, findings.

Samples: ping_windows_en.txt and route_print_windows.txt are recorded on Windows 11 (English);
ping_windows_it.txt, ping_linux.txt, proc_net_route.txt and route_get_macos.txt are written
from the documented output formats of Windows (Italian), iputils ping, Linux procfs and macOS
`route`, since those systems were not available when the tests were written.
"""

from __future__ import annotations

import shutil
import socket
import time
from pathlib import Path

import pytest

from benchsuite.core.i18n import Text, render
from benchsuite.core.model import Severity
from benchsuite.domains.network import latency, probes, throughput_report
from benchsuite.domains.network.loaded_probe import LoadedProbe
from benchsuite.domains.network.meter import Meter, RunResult, Transfer, window_rate
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "samples"
WORKLOAD = {"streams": 4, "transfer_s": 6.0}


def _read(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def test_parse_ping_windows_english() -> None:
    replies = probes.parse_ping(_read("ping_windows_en.txt"))
    assert replies.rtts_ms == (81.0, 131.0, 151.0, 75.0, 7.0)
    assert replies.below_resolution == 0


def test_parse_ping_windows_italian_with_loss_and_sub_ms() -> None:
    replies = probes.parse_ping(_read("ping_windows_it.txt"))
    assert replies.rtts_ms == (12.0, 1.0, 3.0)  # "durata<1ms" kept as its 1 ms upper bound
    assert replies.below_resolution == 1
    assert probes.rtt_stats(replies.rtts_ms, 4).loss_pct == pytest.approx(25.0)


def test_parse_ping_linux_ignores_duplicates_and_summary() -> None:
    replies = probes.parse_ping(_read("ping_linux.txt"))
    assert replies.rtts_ms == (1.23, 0.987, 2.5)


def test_rtt_stats_jitter_and_percentile() -> None:
    stats = probes.rtt_stats([10.0, 12.0, 11.0, 15.0], 5)
    assert stats.median_ms == pytest.approx(11.5)
    assert stats.jitter_ms == pytest.approx((2 + 1 + 4) / 3)
    assert stats.loss_pct == pytest.approx(20.0)
    assert stats.p95_ms is not None and 12.0 < stats.p95_ms <= 15.0


def test_rtt_stats_all_lost_has_no_values() -> None:
    stats = probes.rtt_stats([], 10)
    assert stats.median_ms is None and stats.loss_pct == 100.0
    metrics = latency.rtt_metrics("gateway", "Router", [], stats)
    assert [m.key for m in metrics] == ["gateway_loss"]


def test_gateway_parsers() -> None:
    assert probes.parse_route_print(_read("route_print_windows.txt")) == "192.168.31.1"
    assert probes.parse_proc_net_route(_read("proc_net_route.txt")) == "192.168.1.1"
    assert probes.parse_route_get(_read("route_get_macos.txt")) == "192.168.1.1"
    assert probes.parse_route_print("no routes") is None


def test_ping_command_rejects_non_ip() -> None:
    with pytest.raises(ValueError):
        probes.ping_command("windows", "evil.com & calc", 3)
    assert probes.ping_command("linux", "10.0.0.1", 3)[:3] == ["ping", "-c", "3"]


def test_latency_findings() -> None:
    gateway = probes.rtt_stats([5.0, 40.0, 3.0, 60.0, 8.0], 6)
    found = latency.findings_for(gateway, True, {"cloudflare": probes.rtt_stats([20.0], 1)}, 30.0)
    ids = {f.id for f in found}
    assert {"network.gateway_loss", "network.gateway_jitter"} <= ids
    assert all(f.severity is Severity.WARNING for f in found)
    healthy = probes.rtt_stats([0.8, 0.9, 1.0], 3)
    assert latency.findings_for(healthy, False, {}, 20.0) == []


def test_window_rate_excludes_ramp() -> None:
    events = [(0.5, 1_000_000), (2.0, 1_000_000), (3.0, 1_000_000)]
    assert window_rate(events, 1.0, 3.0) == pytest.approx(2_000_000 * 8 / 2.0 / 1e6)
    assert window_rate([], 1.0, 3.0) is None
    assert window_rate(events, 3.0, 3.0) is None


def test_meter_stops_at_data_cap() -> None:
    meter = Meter(seconds=60.0, max_bytes=100)
    meter.start()
    meter.add(60)
    assert not meter.done()
    meter.add(60)
    assert meter.done()


def _transfer(mbit: float | None, loaded: tuple[float, ...]) -> Transfer:
    return Transfer(mbit, 10**8, 5.0, loaded, 0, ())


def test_throughput_outcome_bufferbloat_finding() -> None:
    runs = [
        RunResult(20.0, _transfer(300.0, (120.0, 130.0)), _transfer(40.0, (25.0, 30.0))),
        RunResult(22.0, _transfer(310.0, (140.0, 150.0)), _transfer(42.0, (24.0, 28.0))),
    ]
    out = throughput_report.outcome(runs, WORKLOAD)
    by_key = {m.key: m for m in out.metrics}
    assert by_key["down"].value == pytest.approx(305.0)
    assert by_key["bufferbloat_down"].value == pytest.approx(((125 - 20) + (145 - 22)) / 2)
    assert by_key["bufferbloat_up"].value < 60
    assert [f.id for f in out.findings] == ["network.bufferbloat_download"]


def test_throughput_outcome_without_data_reports_no_speed() -> None:
    runs = [RunResult(20.0, _transfer(None, ()), _transfer(40.0, (25.0,)))]
    out = throughput_report.outcome(runs, WORKLOAD)
    assert "down" not in {m.key for m in out.metrics}
    assert "network.no_down" in {f.id for f in out.findings}


def test_a_transfer_that_lost_a_stream_is_left_out() -> None:
    broken = Transfer(90.0, 10**8, 5.0, (25.0,), 0, ("ConnectionResetError",))
    good = _transfer(300.0, (25.0,))
    runs = [RunResult(20.0, good, good), RunResult(20.0, broken, good)]
    out = throughput_report.outcome(runs, WORKLOAD)
    assert next(m for m in out.metrics if m.key == "down").samples == (300.0,)
    assert out.info["download_transfers_left_out"] == 1


def test_a_router_that_ignores_pings_is_not_a_loss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probes, "default_gateway", lambda _os, _log: "192.168.1.1")
    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setattr(probes, "ping", lambda *_a: probes.PingReplies((), 0))
    monkeypatch.setattr(probes, "dns_time", lambda _d: 5.0)
    monkeypatch.setattr(latency, "TCP_INTERVAL_S", 0)
    monkeypatch.setattr(probes, "tcp_rtt", lambda *_a: 12.0)
    out = latency.run(make_context(tmp_path))
    assert not out.findings and not any(m.key.startswith("gateway_") for m in out.metrics)
    monkeypatch.setattr(probes, "tcp_rtt", lambda *_a: None)  # nothing answers: a real loss
    assert "network.gateway_loss" in {f.id for f in latency.run(make_context(tmp_path)).findings}


def test_rtt_series_is_a_series() -> None:
    stats = probes.rtt_stats([10.0, 12.0, 11.0], 3)
    rtt = latency.rtt_metrics("tcp_x", "TCP x", [10.0, 12.0, 11.0], stats)[0]
    assert rtt.key == "tcp_x_rtt" and rtt.summary.series


def test_missing_ping_skips_only_the_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = make_context(tmp_path)
    monkeypatch.setattr(probes, "default_gateway", lambda _os, _log: "192.168.1.1")
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    info: dict[str, object] = {}
    metrics, stats = latency._gateway(ctx, info)
    assert metrics == [] and stats is None
    note = info["gateway_note"]
    assert isinstance(note, Text) and note.key == "network.latency.info.no_ping"
    assert "ping" in render(note, "en") and "ping" in render(note, "it")


def test_findings_render_in_both_languages() -> None:
    gateway = probes.rtt_stats([5.0, 40.0, 3.0, 60.0, 8.0], 6)
    found = latency.findings_for(gateway, True, {"cloudflare": probes.rtt_stats([200.0], 2)}, 300.0)
    for finding in found:
        for lang in ("en", "it"):
            for text in (finding.message, finding.evidence, finding.recommendation, finding.source):
                assert render(text, lang)


def test_loaded_probe_process_measures_local_handshakes() -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(64)
        port = server.getsockname()[1]
        with LoadedProbe("127.0.0.1", port, 0.0, 0.05, 1.0) as probe:
            probe.start()
            time.sleep(0.5)
            rtts = probe.stop()
    assert rtts and all(r is not None and r >= 0 for r in rtts)
