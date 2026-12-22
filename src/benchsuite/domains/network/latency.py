"""network.latency: RTT, jitter and loss to the gateway and the Internet, DNS resolution time."""

from __future__ import annotations

import shutil
import time
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import BenchSkipped, Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.network import probes
from benchsuite.domains.network.probes import RttStats
from benchsuite.parameters.network import (
    DNS_DOMAINS,
    DNS_WARN_MS,
    GATEWAY_JITTER_WARN_MS,
    GATEWAY_PINGS,
    GATEWAY_RTT_WARN_MS,
    INTERNET_RTT_WARN_MS,
    LOSS_WARN_PCT,
    PING_INTERVAL_S,
    PING_TIMEOUT_MS,
    RTT_PERCENTILE,
    SUB_MS_UPPER_BOUND_MS,
    TCP_INTERVAL_S,
    TCP_PROBES,
    TCP_TARGETS,
    TCP_TIMEOUT_S,
)

AREA = "network"
PING_EXE = "ping"


def rtt_metrics(
    key: str,
    target: UserText,
    rtts: list[float] | tuple[float, ...],
    stats: RttStats,
    note: UserText = "",
) -> list[Metric]:
    """Loss, RTT series, RTT percentile and jitter of one target. The single RTTs are a series
    (observations of one measurement); loss, percentile and jitter are computed from it."""
    out = [
        Metric.of(
            f"{key}_loss",
            T("network.latency.metric.loss", target=target),
            "%",
            Better.LOWER,
            stats.loss_pct,
        )
    ]
    if not rtts or stats.median_ms is None or stats.p95_ms is None:
        return out
    out.insert(
        0,
        Metric.of(
            f"{key}_rtt",
            T("network.latency.metric.rtt", target=target),
            "ms",
            Better.LOWER,
            list(rtts),
            note=note,
            series=True,
        ),
    )
    out.insert(
        1,
        Metric.of(
            f"{key}_rtt_p{RTT_PERCENTILE:g}",
            T("network.latency.metric.rtt_pct", target=target, pct=RTT_PERCENTILE),
            "ms",
            Better.LOWER,
            stats.p95_ms,
            note=note,
        ),
    )
    if stats.jitter_ms is not None:
        out.insert(
            2,
            Metric.of(
                f"{key}_jitter",
                T("network.latency.metric.jitter", target=target),
                "ms",
                Better.LOWER,
                stats.jitter_ms,
                note=note,
            ),
        )
    return out


def tcp_series(host: str, port: int, count: int) -> list[float | None]:
    out = []
    for _ in range(count):
        out.append(probes.tcp_rtt(host, port, TCP_TIMEOUT_S))
        time.sleep(TCP_INTERVAL_S)
    return out


def _gateway_findings(gateway: RttStats, link: Text) -> list[Finding]:
    out: list[Finding] = []
    if gateway.loss_pct > LOSS_WARN_PCT:
        out.append(
            Finding(
                "network.gateway_loss",
                Severity.WARNING,
                AREA,
                T("network.latency.finding.gateway_loss.message", loss=gateway.loss_pct),
                evidence=T(
                    "network.latency.finding.gateway_loss.evidence",
                    received=gateway.received,
                    sent=gateway.sent,
                    link=link,
                ),
                recommendation=T("network.latency.finding.gateway_loss.recommendation"),
                source=T("network.latency.finding.gateway_loss.source"),
            )
        )
    if gateway.median_ms is not None and gateway.median_ms > GATEWAY_RTT_WARN_MS:
        out.append(
            Finding(
                "network.gateway_slow",
                Severity.WARNING,
                AREA,
                T(
                    "network.latency.finding.gateway_slow.message",
                    median=gateway.median_ms,
                    link=link,
                ),
                evidence=T(
                    "network.latency.finding.gateway_slow.evidence",
                    p95=gateway.p95_ms,
                    received=gateway.received,
                ),
                recommendation=T("network.latency.finding.gateway_slow.recommendation"),
                source=T("network.latency.finding.gateway_slow.source", limit=GATEWAY_RTT_WARN_MS),
            )
        )
    if gateway.jitter_ms is not None and gateway.jitter_ms > GATEWAY_JITTER_WARN_MS:
        out.append(
            Finding(
                "network.gateway_jitter",
                Severity.WARNING,
                AREA,
                T(
                    "network.latency.finding.gateway_jitter.message",
                    jitter=gateway.jitter_ms,
                    link=link,
                ),
                evidence=T(
                    "network.latency.finding.gateway_jitter.evidence",
                    received=gateway.received,
                    limit=GATEWAY_JITTER_WARN_MS,
                ),
                recommendation=T("network.latency.finding.gateway_jitter.recommendation"),
                source=T("network.latency.finding.gateway_jitter.source"),
            )
        )
    return out


def findings_for(
    gateway: RttStats | None, wifi: bool, internet: dict[str, RttStats], dns_median: float | None
) -> list[Finding]:
    link = T("network.latency.link.wifi") if wifi else T("network.latency.link.lan")
    out: list[Finding] = _gateway_findings(gateway, link) if gateway is not None else []
    for name, stats in internet.items():
        if stats.loss_pct > LOSS_WARN_PCT:
            out.append(
                Finding(
                    f"network.loss_{name}",
                    Severity.WARNING,
                    AREA,
                    T("network.latency.finding.tcp_loss.message", target=name, loss=stats.loss_pct),
                    evidence=T(
                        "network.latency.finding.tcp_loss.evidence",
                        received=stats.received,
                        sent=stats.sent,
                    ),
                    recommendation=T("network.latency.finding.tcp_loss.recommendation"),
                    source=T("network.latency.finding.tcp_loss.source"),
                )
            )
        if stats.median_ms is not None and stats.median_ms > INTERNET_RTT_WARN_MS:
            out.append(
                Finding(
                    f"network.rtt_{name}",
                    Severity.WARNING,
                    AREA,
                    T("network.latency.finding.rtt.message", target=name, median=stats.median_ms),
                    evidence=T(
                        "network.latency.finding.rtt.evidence",
                        p95=stats.p95_ms,
                        received=stats.received,
                    ),
                    recommendation=T("network.latency.finding.rtt.recommendation"),
                    source=T("network.latency.finding.rtt.source", limit=INTERNET_RTT_WARN_MS),
                )
            )
    if dns_median is not None and dns_median > DNS_WARN_MS:
        out.append(
            Finding(
                "network.dns_slow",
                Severity.INFO,
                AREA,
                T("network.latency.finding.dns_slow.message", median=dns_median),
                evidence=T("network.latency.finding.dns_slow.evidence", domains=len(DNS_DOMAINS)),
                recommendation=T("network.latency.finding.dns_slow.recommendation"),
                source=T("network.latency.finding.dns_slow.source", limit=DNS_WARN_MS),
            )
        )
    return out


def _gateway(ctx: Context, info: dict[str, Any]) -> tuple[list[Metric], RttStats | None]:
    """ICMP pings to the default gateway; skipped (with a note) when there is no gateway or no
    `ping` executable (minimal Linux containers ship without it)."""
    gateway = probes.default_gateway(ctx.platform.os, ctx.raw_dir / "route.log")
    info["gateway"] = gateway
    if gateway is None:
        info["gateway_note"] = T("network.latency.info.no_gateway")
        return [], None
    if shutil.which(PING_EXE) is None:
        info["gateway_note"] = T("network.latency.info.no_ping")
        ctx.progress(T("network.latency.info.no_ping"))
        return [], None
    count = ctx.param(GATEWAY_PINGS)
    ctx.progress(T("network.latency.progress.ping", gateway=gateway, count=count))
    replies = probes.ping(ctx.platform.os, gateway, count, ctx.raw_dir / "ping_gateway.log")
    stats = probes.rtt_stats(replies.rtts_ms, count)
    note: UserText = (
        T(
            "network.latency.note.sub_ms",
            count=replies.below_resolution,
            bound=SUB_MS_UPPER_BOUND_MS,
        )
        if replies.below_resolution
        else ""
    )
    target = T("network.latency.target.gateway")
    return rtt_metrics("gateway", target, replies.rtts_ms, stats, note), stats


def _dns(info: dict[str, Any]) -> Metric | None:
    dns = {d: probes.dns_time(d) for d in DNS_DOMAINS}
    resolved = [v for v in dns.values() if v is not None]
    info["dns_ms"] = {d: (round(v, 1) if v is not None else None) for d, v in dns.items()}
    info["dns_failed"] = [d for d, v in dns.items() if v is None]
    if not resolved:
        return None
    return Metric.of(
        "dns",
        T("network.latency.metric.dns"),
        "ms",
        Better.LOWER,
        resolved,
        note=T("network.latency.note.dns_cache"),
        series=True,
    )


def run(ctx: Context) -> Outcome:
    info: dict[str, Any] = {
        "interface": probes.internet_interface(),
        "workload": {
            "gateway_pings": ctx.param(GATEWAY_PINGS),
            "ping_interval_s": PING_INTERVAL_S,
            "ping_timeout_ms": PING_TIMEOUT_MS,
            "tcp_probes": ctx.param(TCP_PROBES),
            "tcp_interval_s": TCP_INTERVAL_S,
            "tcp_timeout_s": TCP_TIMEOUT_S,
            "tcp_targets": ",".join(f"{host}:{port}" for _, host, port in TCP_TARGETS),
            "dns_domains": len(DNS_DOMAINS),
        },
    }
    wifi = bool(info["interface"].get("wifi"))
    metrics, gateway_stats = _gateway(ctx, info)
    # Windows ping: one a second and whole milliseconds; elsewhere PING_INTERVAL_S, decimals.
    ping = {"ping": "windows" if ctx.platform.os == "windows" else "posix"}
    info["metric_workload"] = {m.key: ping for m in metrics}
    internet: dict[str, RttStats] = {}
    for name, host, port in TCP_TARGETS:
        count = ctx.param(TCP_PROBES)
        ctx.progress(T("network.latency.progress.tcp", host=host, port=port, count=count))
        series = tcp_series(host, port, count)
        rtts = [r for r in series if r is not None]
        internet[name] = probes.rtt_stats(rtts, count)
        metrics += rtt_metrics(f"tcp_{name}", f"TCP {host}:{port}", rtts, internet[name])
    if (
        gateway_stats is not None
        and gateway_stats.received == 0
        and any(s.received for s in internet.values())
    ):
        # The Internet is reached through this router, so it works: it only ignores pings.
        info["gateway_note"] = T("network.latency.info.gateway_silent")
        metrics = [m for m in metrics if not m.key.startswith("gateway_")]
        gateway_stats = None
    if gateway_stats is None and all(s.received == 0 for s in internet.values()):
        raise BenchSkipped(T("network.latency.skip.no_network"))
    dns_metric = _dns(info)
    if dns_metric is not None:
        metrics.append(dns_metric)
    dns_median = dns_metric.value if dns_metric is not None else None
    return Outcome(
        metrics=metrics, info=info, findings=findings_for(gateway_stats, wifi, internet, dns_median)
    )
