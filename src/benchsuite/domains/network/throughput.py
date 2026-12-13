"""network.throughput: download/upload speed to Cloudflare and latency under load (bufferbloat).

Several parallel HTTPS streams for a fixed time per direction; bytes are time-stamped as they
arrive/leave, and the first seconds (TCP slow start) are excluded. During each transfer a
probe measures the TCP handshake time to the same server: loaded minus idle RTT is the
bufferbloat that makes calls and games stutter while someone downloads. The probe runs in a
separate process (`loaded_probe`) so that it does not wait for the GIL held by the transfer
threads, which would add Python overhead to the loaded RTT.
Upload bytes are counted when a piece has been handed to the socket (`sendall` returned): the
kernel send buffer may still hold up to a few MB, so the first instants overstate the upload
rate; the ramp exclusion and the fixed window keep the error small (buffer / window bytes).
Only the standard library; no personal data is sent (fixed User-Agent, random payload).
"""

from __future__ import annotations

import os
import socket
import statistics
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator

from benchsuite import __version__
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import BenchSkipped, Outcome
from benchsuite.domains.network import probes
from benchsuite.domains.network.loaded_probe import LoadedProbe
from benchsuite.domains.network.meter import Meter, RunResult, Transfer
from benchsuite.domains.network.throughput_report import DIRECTION_TEXT, outcome
from benchsuite.parameters.network import (
    DOWN_REQUEST_BYTES,
    DOWN_URL,
    HTTP_TIMEOUT_S,
    IDLE_PROBES,
    LOADED_PROBE_INTERVAL_S,
    MAX_BYTES_PER_RUN,
    RAMP_S,
    READ_PIECE_BYTES,
    SPEED_HOST,
    SPEED_PORT,
    STREAMS,
    TCP_INTERVAL_S,
    TCP_TIMEOUT_S,
    THROUGHPUT_RUNS,
    TRANSFER_S,
    UP_REQUEST_BYTES,
    UP_URL,
    UPLOAD_PIECE_BYTES,
)

HEADERS = {"User-Agent": f"bench-suite/{__version__}"}


class _Stop(Exception):
    """Raised inside an upload body to end the request at the deadline."""


def _download(meter: Meter) -> None:
    while not meter.done():
        request = urllib.request.Request(DOWN_URL.format(n=DOWN_REQUEST_BYTES), headers=HEADERS)
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
            while not meter.done():
                piece = response.read(READ_PIECE_BYTES)
                if not piece:
                    break
                meter.add(len(piece))


def _upload(meter: Meter, payload: bytes) -> None:
    def body() -> Iterator[bytes]:
        for offset in range(0, UP_REQUEST_BYTES, UPLOAD_PIECE_BYTES):
            if meter.done():
                raise _Stop
            piece = payload[offset : offset + UPLOAD_PIECE_BYTES]
            yield piece
            meter.add(len(piece))

    while not meter.done():
        request = urllib.request.Request(
            UP_URL,
            data=body(),
            method="POST",
            headers={
                **HEADERS,
                "Content-Type": "application/octet-stream",
                "Content-Length": str(UP_REQUEST_BYTES),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
                response.read()
        except _Stop:
            return
        except OSError as exc:  # urllib wraps exceptions raised while sending the body
            if isinstance(exc.__context__, _Stop) or meter.done():
                return
            raise


def transfer(
    probe: LoadedProbe, streams: int, seconds: float, worker: Callable[[Meter], None]
) -> Transfer:
    """Run `streams` workers for `seconds` with the loaded-latency probe alongside."""
    meter = Meter(seconds, MAX_BYTES_PER_RUN)
    errors: list[UserText] = []

    def guarded() -> None:
        try:
            worker(meter)
        except OSError as exc:  # recorded and reported: a broken stream is not hidden
            errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=guarded, daemon=True) for _ in range(streams)]
    meter.start()
    probe.start()
    for t in threads:
        t.start()
    for t in threads:
        t.join(seconds + HTTP_TIMEOUT_S)
    loaded = probe.stop()
    if any(t.is_alive() for t in threads):
        errors.append(T("network.throughput.error.stream_timeout", timeout=HTTP_TIMEOUT_S))
    return meter.result(RAMP_S, loaded, errors)


def idle_rtts(ip: str, count: int) -> list[float]:
    out = []
    for _ in range(count):
        rtt = probes.tcp_rtt(ip, SPEED_PORT, TCP_TIMEOUT_S)
        if rtt is not None:
            out.append(rtt)
        time.sleep(TCP_INTERVAL_S)
    return out


def _measured(
    ctx: Context,
    probe: LoadedProbe,
    run: int,
    direction: str,
    streams: int,
    seconds: float,
    worker: Callable[[Meter], None],
) -> Transfer:
    ctx.progress(
        T(
            "network.throughput.progress.transfer",
            run=run,
            direction=DIRECTION_TEXT[direction],
            streams=streams,
            seconds=seconds,
        )
    )
    return transfer(probe, streams, seconds, worker)


def run(ctx: Context) -> Outcome:
    if ctx.options.offline:
        raise BenchSkipped(T("network.throughput.skip.offline_option"))
    try:
        ip = socket.getaddrinfo(SPEED_HOST, SPEED_PORT, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except OSError as exc:
        raise BenchSkipped(
            T("network.throughput.skip.unresolved", host=SPEED_HOST, error=str(exc))
        ) from exc
    streams, seconds = ctx.param(STREAMS), ctx.param(TRANSFER_S)
    workload = {
        "server": SPEED_HOST,
        "streams": streams,
        "transfer_s": seconds,
        "ramp_excluded_s": RAMP_S,
        "runs": ctx.param(THROUGHPUT_RUNS),
        "idle_probes": ctx.param(IDLE_PROBES),
        "loaded_probe_interval_s": LOADED_PROBE_INTERVAL_S,
        "down_request_bytes": DOWN_REQUEST_BYTES,
        "up_request_bytes": UP_REQUEST_BYTES,
    }
    payload = os.urandom(UP_REQUEST_BYTES)
    runs: list[RunResult] = []
    with LoadedProbe(str(ip), SPEED_PORT, RAMP_S, LOADED_PROBE_INTERVAL_S, TCP_TIMEOUT_S) as probe:
        for i in range(ctx.param(THROUGHPUT_RUNS)):
            idle = idle_rtts(str(ip), ctx.param(IDLE_PROBES))
            if not idle:
                raise BenchSkipped(
                    T("network.throughput.skip.unreachable", host=SPEED_HOST, port=SPEED_PORT)
                )
            down = _measured(ctx, probe, i + 1, "download", streams, seconds, _download)
            up = _measured(
                ctx, probe, i + 1, "upload", streams, seconds, lambda m: _upload(m, payload)
            )
            runs.append(RunResult(statistics.median(idle), down, up))
    return outcome(runs, workload)
