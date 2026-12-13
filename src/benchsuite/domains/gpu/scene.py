"""A deterministic game-like scene rendered offscreen with WebGPU, and its timed frame loop.

Many instanced, animated meshes (vertex work) in many draw calls (driver/CPU submission work),
lit per pixel by several point lights with a procedural pattern (fragment work), depth-tested
into a colour + depth target at the requested resolution. Animation depends only on the frame
index, so every machine renders exactly the same frames.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

from benchsuite.domains.gpu.adapter import Gpu, timestamp_period_ns, wait_idle
from benchsuite.parameters.gpu import (
    ANIMATION_STEP,
    CAMERA_EYE,
    CAMERA_FAR,
    CAMERA_FOV_DEG,
    CAMERA_NEAR,
    CAMERA_TARGET,
    DRAW_CALLS,
    FRAMES_IN_FLIGHT,
    GRID_SPACING,
    INSTANCES,
    LIGHTS,
    MS_PER_S,
    NS_PER_MS,
    SPHERE_RINGS,
    SPHERE_SEGMENTS,
    TIMESTAMP_BATCH_FRAMES,
)

F32 = npt.NDArray[np.float32]
UNIFORM_FLOATS = 24  # mat4x4 + eye vec4 + params vec4
VERTEX_STRIDE = 24  # position + normal, 3 x f32 each
FLOAT_BYTES = 4

WGSL = """
struct Uniforms { view_proj: mat4x4<f32>, eye: vec4<f32>, params: vec4<f32> };
@group(0) @binding(0) var<uniform> u: Uniforms;
struct VOut {
    @builtin(position) pos: vec4<f32>,
    @location(0) world: vec3<f32>,
    @location(1) normal: vec3<f32>,
    @location(2) tint: vec3<f32>,
};
@vertex
fn vs(@location(0) p: vec3<f32>, @location(1) n: vec3<f32>,
      @builtin(instance_index) inst: u32) -> VOut {
    let side = u32(u.params.y);
    let half = f32(side) * 0.5;
    let centre = vec3<f32>((f32(inst % side) - half) * u.params.z, 0.0,
                           (f32(inst / side) - half) * u.params.z);
    let a = u.params.x + f32(inst) * 0.37;
    let c = cos(a);
    let s = sin(a);
    let rp = vec3<f32>(c * p.x + s * p.z, p.y, -s * p.x + c * p.z);
    var o: VOut;
    o.world = rp + centre + vec3<f32>(0.0, 1.0 + 0.5 * sin(a * 1.7), 0.0);
    o.normal = vec3<f32>(c * n.x + s * n.z, n.y, -s * n.x + c * n.z);
    o.tint = 0.5 + 0.5 * cos(vec3<f32>(0.0, 2.0, 4.0) + f32(inst) * 0.1);
    o.pos = u.view_proj * vec4<f32>(o.world, 1.0);
    return o;
}
@fragment
fn fs(v: VOut) -> @location(0) vec4<f32> {
    let nn = normalize(v.normal);
    let vv = normalize(u.eye.xyz - v.world);
    var colour = 0.03 * v.tint;
    for (var i = 0u; i < LIGHTSu; i = i + 1u) {
        let fi = f32(i);
        let lp = vec3<f32>(sin(fi * 1.3 + u.params.x) * 60.0, 15.0 + fi,
                           cos(fi * 0.7 + u.params.x) * 60.0);
        let d = lp - v.world;
        let dist = length(d);
        let l = d / dist;
        let h = normalize(l + vv);
        let diff = max(dot(nn, l), 0.0);
        let spec = pow(max(dot(nn, h), 0.0), 32.0);
        let lc = 0.6 + 0.4 * cos(vec3<f32>(fi, fi + 2.0, fi + 4.0));
        colour += (diff * v.tint + spec) * lc * (40.0 / (1.0 + 0.01 * dist * dist));
    }
    let w = v.world;
    colour *= 0.75 + 0.25 * sin(w.x * 3.0) * sin(w.z * 3.0) * sin(w.y * 5.0);
    return vec4<f32>(colour / (colour + vec3<f32>(1.0)), 1.0);
}
"""


def sphere(rings: int, segments: int) -> tuple[F32, npt.NDArray[np.uint32]]:
    """UV sphere of radius 1: interleaved (position, normal) vertices and triangle indices."""
    theta = np.linspace(0.0, math.pi, rings + 1)
    phi = np.linspace(0.0, 2 * math.pi, segments + 1)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    pos = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1)
    verts = np.concatenate([pos, pos], axis=-1).reshape(-1, VERTEX_STRIDE // FLOAT_BYTES)
    r, s = np.meshgrid(np.arange(rings), np.arange(segments), indexing="ij")
    a = (r * (segments + 1) + s).ravel()
    b = a + segments + 1
    tris = np.stack([a, b, a + 1, a + 1, b, b + 1], axis=-1).reshape(-1)
    return verts.astype(np.float32), tris.astype(np.uint32)


def view_proj(width: int, height: int) -> F32:
    """Perspective (WebGPU depth 0..1) x look-at, returned column-major for WGSL."""
    eye, target = np.array(CAMERA_EYE), np.array(CAMERA_TARGET)
    fwd = (target - eye) / np.linalg.norm(target - eye)
    right = np.cross(fwd, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    view = np.identity(4)
    view[0, :3], view[1, :3], view[2, :3] = right, up, -fwd
    view[:3, 3] = -view[:3, :3] @ eye
    f = 1 / math.tan(math.radians(CAMERA_FOV_DEG) / 2)
    near, far = CAMERA_NEAR, CAMERA_FAR
    proj = np.zeros((4, 4))
    proj[0, 0], proj[1, 1] = f * height / width, f
    proj[2, 2], proj[2, 3] = far / (near - far), near * far / (near - far)
    proj[3, 2] = -1.0
    return np.asarray((proj @ view).T.astype(np.float32))


@dataclass(frozen=True)
class Scene:
    gpu: Gpu
    width: int
    height: int
    pipeline: Any
    bind: Any
    uniforms: Any
    vbuf: Any
    ibuf: Any
    index_count: int
    color_view: Any
    depth_view: Any
    base_uniform: F32


def build(gpu: Gpu, width: int, height: int) -> Scene:
    wgpu, dev = gpu.wgpu, gpu.device
    verts, idx = sphere(SPHERE_RINGS, SPHERE_SEGMENTS)
    vbuf = dev.create_buffer_with_data(data=verts.tobytes(), usage=wgpu.BufferUsage.VERTEX)
    ibuf = dev.create_buffer_with_data(data=idx.tobytes(), usage=wgpu.BufferUsage.INDEX)
    ubuf = dev.create_buffer(
        size=UNIFORM_FLOATS * FLOAT_BYTES,
        usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST,
    )
    module = dev.create_shader_module(code=WGSL.replace("LIGHTS", str(LIGHTS)))
    pipeline = dev.create_render_pipeline(
        layout="auto",
        vertex={
            "module": module,
            "entry_point": "vs",
            "buffers": [
                {
                    "array_stride": VERTEX_STRIDE,
                    "step_mode": "vertex",
                    "attributes": [
                        {"format": "float32x3", "offset": 0, "shader_location": 0},
                        {"format": "float32x3", "offset": VERTEX_STRIDE // 2, "shader_location": 1},
                    ],
                }
            ],
        },
        primitive={"topology": "triangle-list", "cull_mode": "back", "front_face": "cw"},
        depth_stencil={
            "format": "depth24plus",
            "depth_write_enabled": True,
            "depth_compare": "less",
        },
        fragment={"module": module, "entry_point": "fs", "targets": [{"format": "rgba8unorm"}]},
    )
    bind = dev.create_bind_group(
        layout=pipeline.get_bind_group_layout(0),
        entries=[{"binding": 0, "resource": {"buffer": ubuf, "offset": 0, "size": ubuf.size}}],
    )
    size = (width, height, 1)
    color = dev.create_texture(
        size=size, format="rgba8unorm", usage=wgpu.TextureUsage.RENDER_ATTACHMENT
    )
    depth = dev.create_texture(
        size=size, format="depth24plus", usage=wgpu.TextureUsage.RENDER_ATTACHMENT
    )
    side = math.ceil(math.sqrt(INSTANCES))
    base = np.concatenate(
        [view_proj(width, height).ravel(), [*CAMERA_EYE, 1.0], [0.0, side, GRID_SPACING, 0.0]]
    ).astype(np.float32)
    return Scene(
        gpu,
        width,
        height,
        pipeline,
        bind,
        ubuf,
        vbuf,
        ibuf,
        len(idx),
        color.create_view(),
        depth.create_view(),
        base,
    )


@dataclass(frozen=True)
class RenderRun:
    """Frame times of one render loop and how they were measured."""

    frame_ms: tuple[float, ...]  # GPU time per frame (timestamps) or frame interval (pacing)
    encode_ms: tuple[float, ...]  # CPU time to encode and submit each timed frame
    method: str  # METHOD_TIMESTAMP or METHOD_PACING


METHOD_TIMESTAMP = "gpu_timestamp"
METHOD_PACING = "frame_pacing"
TIMESTAMP_FEATURE = "timestamp-query"
TIMESTAMP_BYTES = 8


def _encode(scene: Scene, index: int, timestamps: dict[str, Any] | None) -> Any:
    """Command encoder of frame `index` (uniform upload + render pass), not yet finished."""
    dev = scene.gpu.device
    uni = scene.base_uniform.copy()
    uni[-4] = index * ANIMATION_STEP
    dev.queue.write_buffer(scene.uniforms, 0, uni.tobytes())
    enc = dev.create_command_encoder()
    rp = enc.begin_render_pass(
        color_attachments=[
            {
                "view": scene.color_view,
                "load_op": "clear",
                "store_op": "store",
                "clear_value": (0.05, 0.07, 0.1, 1.0),
            }
        ],
        depth_stencil_attachment={
            "view": scene.depth_view,
            "depth_clear_value": 1.0,
            "depth_load_op": "clear",
            "depth_store_op": "store",
        },
        timestamp_writes=timestamps,
    )
    rp.set_pipeline(scene.pipeline)
    rp.set_bind_group(0, scene.bind)
    rp.set_vertex_buffer(0, scene.vbuf)
    rp.set_index_buffer(scene.ibuf, "uint32")
    per_call = math.ceil(INSTANCES / DRAW_CALLS)
    for first in range(0, INSTANCES, per_call):
        rp.draw_indexed(scene.index_count, min(per_call, INSTANCES - first), 0, 0, first)
    rp.end()
    return enc


def _done(begin: float, frames: int, seconds: float, min_frames: int) -> bool:
    return frames >= min_frames and time.perf_counter() - begin >= seconds


def _render_timestamps(
    scene: Scene, seconds: float, min_frames: int, start: int, period_ns: float
) -> RenderRun:
    """GPU time of every frame's render pass from GPU timestamps. Frames are queued in batches
    (no wait between frames, like a game with frames in flight); the timestamps of a batch are
    resolved and read back at its end."""
    wgpu, dev = scene.gpu.wgpu, scene.gpu.device
    batch = TIMESTAMP_BATCH_FRAMES
    queries = dev.create_query_set(type="timestamp", count=2 * batch)
    resolved = dev.create_buffer(
        size=2 * batch * TIMESTAMP_BYTES,
        usage=wgpu.BufferUsage.QUERY_RESOLVE | wgpu.BufferUsage.COPY_SRC,
    )
    frame_ms: list[float] = []
    encode_ms: list[float] = []
    begin = time.perf_counter()
    index = start
    while not _done(begin, len(frame_ms), seconds, min_frames):
        for slot in range(batch):
            t0 = time.perf_counter()
            writes = {
                "query_set": queries,
                "beginning_of_pass_write_index": 2 * slot,
                "end_of_pass_write_index": 2 * slot + 1,
            }
            enc = _encode(scene, index, writes)
            if slot == batch - 1:
                enc.resolve_query_set(queries, 0, 2 * batch, resolved, 0)
            dev.queue.submit([enc.finish()])
            encode_ms.append((time.perf_counter() - t0) * MS_PER_S)
            index += 1
        ticks = np.frombuffer(dev.queue.read_buffer(resolved), dtype=np.uint64).astype(np.int64)
        spans = (ticks[1::2] - ticks[0::2]) * period_ns / NS_PER_MS
        if np.any(spans <= 0):
            raise RuntimeError(
                f"non-positive GPU timestamp span in a batch: {float(np.min(spans))} ms"
            )
        frame_ms += spans.tolist()
    return RenderRun(tuple(frame_ms), tuple(encode_ms), METHOD_TIMESTAMP)


def _render_pacing(scene: Scene, seconds: float, min_frames: int, start: int) -> RenderRun:
    """Without GPU timestamps: FRAMES_IN_FLIGHT frames stay queued; before encoding frame i the
    loop waits for frame i - FRAMES_IN_FLIGHT (a mapped marker buffer).

    Mapping in wgpu-py polls the device until the whole queue is idle, so completions arrive
    in groups of FRAMES_IN_FLIGHT (measured 2026-12-13 on Iris Xe: submit-to-submit intervals
    of ~40 ms followed by two of ~2.5 ms for 14 ms frames). The frame time is therefore the
    mean submit-to-submit interval over the last FRAMES_IN_FLIGHT frames: the average fps is
    exact, percentiles are smoothed over FRAMES_IN_FLIGHT frames (stated in the note)."""
    wgpu, dev = scene.gpu.wgpu, scene.gpu.device
    source = dev.create_buffer(size=TIMESTAMP_BYTES, usage=wgpu.BufferUsage.COPY_SRC)
    markers = [
        dev.create_buffer(
            size=TIMESTAMP_BYTES, usage=wgpu.BufferUsage.MAP_READ | wgpu.BufferUsage.COPY_DST
        )
        for _ in range(FRAMES_IN_FLIGHT)
    ]
    frame_ms: list[float] = []
    encode_ms: list[float] = []
    submits: list[float] = []  # submit times once the queue is full
    begin = time.perf_counter()
    index = start
    while not _done(begin, len(frame_ms), seconds, min_frames):
        slot = (index - start) % FRAMES_IN_FLIGHT
        queue_full = index - start >= FRAMES_IN_FLIGHT
        if queue_full:
            markers[slot].map_sync(wgpu.MapMode.READ)  # frame index - FRAMES_IN_FLIGHT is done
            markers[slot].unmap()
        t0 = time.perf_counter()
        enc = _encode(scene, index, None)
        enc.copy_buffer_to_buffer(source, 0, markers[slot], 0, TIMESTAMP_BYTES)
        dev.queue.submit([enc.finish()])
        now = time.perf_counter()
        encode_ms.append((now - t0) * MS_PER_S)
        if queue_full:
            submits.append(now)
            if len(submits) > FRAMES_IN_FLIGHT:
                span = now - submits[-1 - FRAMES_IN_FLIGHT]
                frame_ms.append(span / FRAMES_IN_FLIGHT * MS_PER_S)
        index += 1
    wait_idle(scene.gpu)
    return RenderRun(tuple(frame_ms), tuple(encode_ms), METHOD_PACING)


def render(scene: Scene, seconds: float, min_frames: int, start: int = 0) -> RenderRun:
    """Render until both `seconds` and `min_frames` are reached.

    A frame time that included Python encoding and a full wait-idle round trip per frame was
    dominated by CPU overhead on fast GPUs; instead the GPU time per frame is read from
    timestamp queries when the device has the feature (and wgpu-native reports the tick
    period), else frames are kept in flight and their pacing is measured."""
    period = (
        timestamp_period_ns(scene.gpu)
        if TIMESTAMP_FEATURE in scene.gpu.info.get("features_granted", ())
        else None
    )
    if period is not None:
        return _render_timestamps(scene, seconds, min_frames, start, period)
    return _render_pacing(scene, seconds, min_frames, start)
