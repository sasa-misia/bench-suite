"""Latency probes: system `ping` (parsed locale-independently), TCP connect RTT, DNS, the
default gateway and the interface that routes to the Internet."""

from __future__ import annotations

import ipaddress
import itertools
import re
import socket
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil

from benchsuite.core import proc
from benchsuite.core.i18n import T
from benchsuite.core.stats import percentile
from benchsuite.parameters.network import (
    PING_INTERVAL_S,
    PING_SLACK_S,
    PING_TIMEOUT_MS,
    ROUTE_PROBE_ADDR,
    RTT_PERCENTILE,
    WIFI_NAME_HINTS,
)

MS = 1000.0
# A reply line carries a TTL in every locale ("TTL=64", "ttl=57"); its time token is
# "<sep><number> ms" with sep "=" or "<" ("time=12ms", "durata=12ms", "Zeit<1ms", "time=1.2 ms").
_TTL = re.compile(r"\bttl[=:]\s*\d+", re.IGNORECASE)
_TIME = re.compile(r"([=<])\s*(\d+(?:[.,]\d+)?)\s*ms\b", re.IGNORECASE)
_IPV4 = r"\d{1,3}(?:\.\d{1,3}){3}"


@dataclass(frozen=True)
class PingReplies:
    rtts_ms: tuple[float, ...]
    below_resolution: int  # replies printed as "<N ms" (recorded as N, an upper bound)


@dataclass(frozen=True)
class RttStats:
    sent: int
    received: int
    median_ms: float | None
    p95_ms: float | None
    jitter_ms: float | None  # mean absolute difference of successive RTTs (RFC 3550 IPDV idea)

    @property
    def loss_pct(self) -> float:
        return (self.sent - self.received) / self.sent * 100


def parse_ping(text: str) -> PingReplies:
    rtts: list[float] = []
    below = 0
    for line in text.splitlines():
        if not _TTL.search(line) or "DUP!" in line:
            continue
        match = _TIME.search(line)
        if match is None:
            continue
        rtts.append(float(match.group(2).replace(",", ".")))
        below += match.group(1) == "<"
    return PingReplies(tuple(rtts), below)


def rtt_stats(rtts: list[float] | tuple[float, ...], sent: int) -> RttStats:
    if sent < 1:
        raise ValueError("sent must be >= 1")
    if not rtts:
        return RttStats(sent, 0, None, None, None)
    ordered = sorted(rtts)
    jitter = (
        statistics.fmean(abs(b - a) for a, b in itertools.pairwise(rtts)) if len(rtts) > 1 else None
    )
    return RttStats(
        sent, len(rtts), statistics.median(rtts), percentile(ordered, RTT_PERCENTILE), jitter
    )


def ping_command(os_name: str, host: str, count: int) -> list[str]:
    ipaddress.ip_address(host)  # only literal IPs reach the command line
    if os_name == "windows":
        return ["ping", "-n", str(count), "-w", str(PING_TIMEOUT_MS), host]
    wait = str(PING_TIMEOUT_MS) if os_name == "darwin" else str(max(1, PING_TIMEOUT_MS // 1000))
    return ["ping", "-c", str(count), "-i", str(PING_INTERVAL_S), "-W", wait, host]


def ping(os_name: str, host: str, count: int, log_to: Path) -> PingReplies:
    timeout = count * (PING_INTERVAL_S + PING_TIMEOUT_MS / MS) + PING_SLACK_S
    if os_name == "windows":
        timeout += count  # Windows waits one second between echo requests
    result = proc.run(
        ping_command(os_name, host, count), timeout_s=timeout, log_to=log_to, check=False
    )  # ping exits 1 when replies are lost: that is data
    return parse_ping(result.stdout)


def tcp_rtt(host: str, port: int, timeout_s: float) -> float | None:
    """Time of a TCP handshake (SYN -> SYN/ACK) in ms; None when it fails or times out."""
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return (time.perf_counter() - start) * MS
    except OSError:
        return None


def dns_time(domain: str) -> float | None:
    start = time.perf_counter()
    try:
        socket.getaddrinfo(domain, None, type=socket.SOCK_STREAM)
    except OSError:
        return None
    return (time.perf_counter() - start) * MS


# --- default gateway -------------------------------------------------------------------------


def parse_route_print(text: str) -> str | None:
    """Gateway of the 0.0.0.0/0 route with the lowest metric in Windows `route print -4`."""
    best: tuple[int, str] | None = None
    pattern = re.compile(rf"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+({_IPV4})\s+{_IPV4}\s+(\d+)\s*$")
    for line in text.splitlines():
        match = pattern.match(line)
        if match and (best is None or int(match.group(2)) < best[0]):
            best = (int(match.group(2)), match.group(1))
    return best[1] if best else None


def parse_proc_net_route(text: str) -> str | None:
    """Gateway of the default route in Linux /proc/net/route (little-endian hex)."""
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) > 2 and fields[1] == "00000000" and fields[2] != "00000000":
            return str(ipaddress.IPv4Address(bytes.fromhex(fields[2])[::-1]))
    return None


def parse_route_get(text: str) -> str | None:
    """Gateway in macOS `route -n get default`."""
    match = re.search(rf"gateway:\s*({_IPV4})", text)
    return match.group(1) if match else None


def default_gateway(os_name: str, log_to: Path) -> str | None:
    if os_name == "linux":
        route = Path("/proc/net/route")
        return parse_proc_net_route(route.read_text()) if route.is_file() else None
    if os_name == "windows":
        result = proc.run(
            ["route", "print", "-4", "0.0.0.0"], timeout_s=PING_SLACK_S, log_to=log_to
        )
        return parse_route_print(result.stdout)
    result = proc.run(
        ["route", "-n", "get", "default"], timeout_s=PING_SLACK_S, log_to=log_to, check=False
    )
    return parse_route_get(result.stdout)


def internet_interface() -> dict[str, Any]:
    """Name, link speed and Wi-Fi guess of the interface the OS routes Internet traffic to."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(ROUTE_PROBE_ADDR)  # UDP connect: picks a route, sends nothing
        except OSError as exc:
            return {"error": T("network.latency.info.no_route", error=str(exc))}
        local_ip = sock.getsockname()[0]
    for name, addrs in psutil.net_if_addrs().items():
        if any(a.address == local_ip for a in addrs):
            stats = psutil.net_if_stats().get(name)
            return {
                "name": name,
                "wifi": any(h in name.lower() for h in WIFI_NAME_HINTS),
                "link_mbps": stats.speed if stats and stats.speed else None,
            }
    return {"error": T("network.latency.info.no_interface", address=local_ip)}
