"""WebGPU (wgpu-native) adapter selection: the GPU and the graphics API games would use."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from benchsuite.core.gpus import GpuChoice
from benchsuite.core.i18n import T
from benchsuite.core.model import BenchUnsupported
from benchsuite.parameters.gpu import ADAPTER_TYPE_PREFERENCE, BACKEND_PREFERENCE

INFO_KEYS = (
    "device",
    "vendor",
    "architecture",
    "description",
    "adapter_type",
    "backend_type",
    "vendor_id",
    "device_id",
)


@dataclass(frozen=True)
class Gpu:
    wgpu: ModuleType
    adapter: Any
    device: Any
    info: dict[str, Any]  # chosen adapter + every adapter seen (driver strings differ by API)


def load_wgpu() -> ModuleType:
    try:
        return importlib.import_module("wgpu")
    except (ImportError, OSError) as exc:
        raise BenchUnsupported(T("gpu.adapter.unsupported.no_wgpu", error=str(exc))) from exc


def _describe(adapter: Any) -> dict[str, Any]:
    info = adapter.info
    return {k: info.get(k) for k in INFO_KEYS if info.get(k) not in (None, "")}


def _rank(info: dict[str, Any], os_name: str) -> tuple[int, int]:
    backends = BACKEND_PREFERENCE.get(os_name, ())
    backend = info.get("backend_type", "")
    kind = info.get("adapter_type", "Unknown")
    b = backends.index(backend) if backend in backends else len(backends)
    t = (
        ADAPTER_TYPE_PREFERENCE.index(kind)
        if kind in ADAPTER_TYPE_PREFERENCE
        else len(ADAPTER_TYPE_PREFERENCE)
    )
    return t, b


def open_gpu(
    os_name: str,
    limits: dict[str, int] | None = None,
    features: tuple[str, ...] = (),
    choice: GpuChoice | None = None,
) -> Gpu:
    """The chosen GPU (without a choice, a discrete one first) through the OS's game API, and a
    device on it.
    `limits` asks for larger buffer limits, capped at what the adapter supports; `features`
    are requested only when the adapter has them (`info["features_granted"]` says which)."""
    wgpu = load_wgpu()
    adapters = [
        a for a in wgpu.gpu.enumerate_adapters_sync() if a.info.get("adapter_type") != "CPU"
    ]
    if not adapters:
        raise BenchUnsupported(T("gpu.adapter.unsupported.no_gpu"))
    listed = [_describe(a) for a in adapters]
    if choice is not None:
        adapters = [a for a in adapters if choice.main.is_adapter(a.info)]
        if not adapters:
            raise BenchUnsupported(T("gpus.not_seen", gpu=choice.main.name))
    chosen = min(adapters, key=lambda a: _rank(a.info, os_name))
    required = {k: min(v, chosen.limits[k]) for k, v in (limits or {}).items()}
    granted = [f for f in features if f in chosen.features]
    device = chosen.request_device_sync(required_limits=required, required_features=granted)
    info = {
        "adapter": _describe(chosen),
        "gpu_tested": choice.main.name if choice else chosen.info.get("device"),
        "all_adapters": listed,
        "wgpu_version": getattr(wgpu, "__version__", "?"),
        "limits_granted": {k: device.limits[k] for k in required},
        "features_granted": granted,
    }
    return Gpu(wgpu, chosen, device, info)


def wait_idle(gpu: Gpu) -> None:
    """Block until the GPU finished every submitted command buffer."""
    gpu.device.queue.on_submitted_work_done_sync()


def timestamp_period_ns(gpu: Gpu) -> float | None:
    """Nanoseconds per GPU timestamp tick, from wgpu-native (`wgpuQueueGetTimestampPeriod`).

    wgpu-native resolves raw ticks (52.08 ns each on Iris Xe, D3D12 and Vulkan, measured
    2026-12-13), not nanoseconds; wgpu-py has no public accessor, so the native function is
    called. None when it is not reachable (another backend or a changed wgpu-py internal):
    the caller then measures frame pacing instead of inventing a period."""
    try:
        from wgpu.backends.wgpu_native import lib  # noqa: PLC0415 - optional native accessor
    except ImportError:
        return None
    internal = getattr(gpu.device.queue, "_internal", None)
    if internal is None:
        return None
    period = float(lib.wgpuQueueGetTimestampPeriod(internal))
    return period if period > 0 else None
