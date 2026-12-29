"""Loaded-latency probe of network.throughput, run in a separate process.

A probe thread inside the benchmark process would compete for the GIL with the transfer
threads: the time it waits for the interpreter lands inside the measured handshake and
inflates the "loaded" RTT (and the bufferbloat) by Python overhead, not by network queues.
A child process has its own interpreter, so only the network and the CPU are shared.

Protocol over a pipe: the child says "ready" once imported; then, per transfer, the parent
sends "start", the child probes every `interval_s` (after `ramp_s`) until "stop" and sends
back the list of RTTs (None = failed handshake); "quit" ends the child.
"""

from __future__ import annotations

import contextlib
import multiprocessing
import time
from multiprocessing.connection import Connection
from types import TracebackType

from benchsuite.core import scheduling
from benchsuite.domains.network import probes
from benchsuite.parameters.network import PROBE_STARTUP_TIMEOUT_S, PROBE_STOP_SLACK_S

READY, START, STOP, QUIT = "ready", "start", "stop", "quit"


def _child(
    conn: Connection, ip: str, port: int, ramp_s: float, interval_s: float, timeout_s: float
) -> None:
    conn.send(READY)
    while conn.recv() == START:
        t0 = time.perf_counter()
        out: list[float | None] = []
        while not conn.poll(interval_s):
            if time.perf_counter() - t0 >= ramp_s:
                out.append(probes.tcp_rtt(ip, port, timeout_s))
        if conn.recv() != STOP:
            raise RuntimeError("loaded probe: expected 'stop'")
        conn.send(out)


class LoadedProbe:
    """Context manager owning the probe process; `start()`/`stop()` bracket one transfer."""

    def __init__(
        self, ip: str, port: int, ramp_s: float, interval_s: float, timeout_s: float
    ) -> None:
        mp = multiprocessing.get_context("spawn")  # same behaviour on every OS
        self._conn, child = mp.Pipe()
        self._stop_wait = timeout_s + interval_s + PROBE_STOP_SLACK_S
        self._proc = mp.Process(
            target=_child,
            args=(child, ip, port, ramp_s, interval_s, timeout_s),
            daemon=True,
        )
        self._child_end = child

    def __enter__(self) -> LoadedProbe:
        self._proc.start()
        scheduling.adopt_workers("python")
        self._child_end.close()
        if not self._conn.poll(PROBE_STARTUP_TIMEOUT_S) or self._conn.recv() != READY:
            self._proc.terminate()
            raise RuntimeError(
                f"loaded-latency probe process did not start in {PROBE_STARTUP_TIMEOUT_S} s"
            )
        return self

    def start(self) -> None:
        self._conn.send(START)

    def stop(self) -> list[float | None]:
        self._conn.send(STOP)
        if not self._conn.poll(self._stop_wait):
            raise RuntimeError(f"loaded-latency probe did not answer in {self._stop_wait} s")
        result: list[float | None] = self._conn.recv()
        return result

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        # OSError: the child is already gone (broken pipe); terminate below covers it.
        with contextlib.suppress(OSError):
            self._conn.send(QUIT)
        self._proc.join(self._stop_wait)
        if self._proc.is_alive():
            self._proc.terminate()
        self._conn.close()
