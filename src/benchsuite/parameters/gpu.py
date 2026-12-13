"""Tunables of the `gpu` domain (GPU compute, game-like rendering, frame-time capture)."""

# --- adapter choice -----------------------------------------------------------------------
# Backend preference per OS: the API games use there (Windows: Direct3D 12 first, as in the
# Steam Hardware Survey's DX12 share of recent titles; Linux: Vulkan; macOS: Metal).
BACKEND_PREFERENCE = {
    "windows": ("D3D12", "Vulkan"),
    "linux": ("Vulkan", "OpenGL"),
    "darwin": ("Metal",),
}
# Adapter type preference: a discrete GPU is what plays games when present.
ADAPTER_TYPE_PREFERENCE = ("DiscreteGPU", "IntegratedGPU", "VirtualGPU", "Unknown")

# --- gpu.compute ---------------------------------------------------------------------------
WORKGROUP_SIZE = 256
# FMA kernel: each invocation runs FMA_ITERS iterations of FMA_CHAINS independent vec4 FMAs
# (independent chains hide the FMA latency, like a GEMM micro-kernel); 2 FLOP per lane.
FMA_ITERS = 1024
FMA_CHAINS = 8
FMA_LANES = 4
FLOP_PER_FMA = 2
FMA_WORKGROUPS = 4096
# Each timed sample submits enough dispatches to last about this long (driver overhead and
# clock ramp become negligible). Maintainer decision 2026-12-13.
COMPUTE_TARGET_S = 0.25
COMPUTE_RUNS = {"quick": 3, "standard": 5, "deep": 10}
# Copy kernel: reads one buffer and writes another (vec4<f32>); bytes moved = 2 x size.
# 256 MB per buffer is far beyond any GPU cache (largest LLC/Infinity Cache: 128 MB).
COPY_BUFFER_MB = {"quick": 256, "standard": 512, "deep": 512}
BYTES_PER_MB = 1_000_000
BYTES_PER_VEC4 = 16
MAX_WORKGROUPS_PER_DIM = 65_535  # WebGPU default limit maxComputeWorkgroupsPerDimension

# --- gpu.raster (game-like offscreen render loop) --------------------------------------------
RESOLUTIONS = {
    "quick": ((1920, 1080),),
    "standard": ((1920, 1080), (2560, 1440), (3840, 2160)),
    "deep": ((1920, 1080), (2560, 1440), (3840, 2160)),
}
# Scene: a UV sphere (SPHERE_RINGS x SPHERE_SEGMENTS) drawn INSTANCES times in DRAW_CALLS draw
# calls; the fragment shader shades LIGHTS point lights with Blinn-Phong plus a procedural
# pattern. Sized so an integrated GPU (Iris Xe) renders 1080p at roughly 30-90 fps, like a
# current game at low settings. Maintainer decision 2026-12-13.
SPHERE_RINGS = 24
SPHERE_SEGMENTS = 48
INSTANCES = 4096
DRAW_CALLS = 256
LIGHTS = 12
GRID_SPACING = 2.5  # world units between instances
CAMERA_FOV_DEG = 60.0
CAMERA_NEAR = 0.1
CAMERA_FAR = 400.0
# Camera above one edge of the instance grid, looking across it (a third-person view).
CAMERA_EYE = (0.0, 30.0, -90.0)
CAMERA_TARGET = (0.0, 0.0, 30.0)
ANIMATION_STEP = 0.01  # radians per frame: animation depends on the frame index, not the clock
RASTER_WARMUP_FRAMES = 60
RASTER_SECONDS = {"quick": 10.0, "standard": 15.0, "deep": 30.0}
# p99.9 needs >= 1000 frames to differ from the maximum; standard keeps 4K runs short.
RASTER_MIN_FRAMES = {"quick": 300, "standard": 500, "deep": 2000}
RASTER_RUNS = {"quick": 1, "standard": 3, "deep": 3}
# Frame timing. With the "timestamp-query" feature the GPU time of each frame's render pass is
# read from GPU timestamps; frames are submitted in batches of TIMESTAMP_BATCH_FRAMES and the
# timestamps read back once per batch (one wait per batch, not per frame). Without it, the
# loop keeps FRAMES_IN_FLIGHT frames queued like a game's swap chain (DXGI default maximum
# frame latency is 3: IDXGIDevice1::SetMaximumFrameLatency docs) and the frame time is the
# interval between completions of consecutive frames (frame pacing). Either way the CPU time
# to encode and submit each frame is recorded separately. Maintainer decision 2026-12-13.
TIMESTAMP_BATCH_FRAMES = 32
FRAMES_IN_FLIGHT = 3
NS_PER_MS = 1_000_000.0

# --- frame-time statistics (gpu.raster, gpu.sustained, gpu.frametimes) ----------------------
# 1% / 0.1% low = fps equivalent of the 99th / 99.9th percentile frame time (CapFrameX
# "P1/P0.1" and PresentMon/FrameView percentile definition). The other common definition, the
# average fps of the slowest 1% of frames, gives lower numbers; it is not used here.
LOW_1_PCT = 99.0
LOW_01_PCT = 99.9
# A stutter is a frame longer than 2x the median frame time (CapFrameX "stuttering" default
# threshold factor 2.5 is close; 2x is the definition requested by the maintainer 2026-12-13).
STUTTER_FACTOR = 2.0
MS_PER_S = 1000.0
S_PER_MIN = 60.0

# --- gpu.sustained -------------------------------------------------------------------------
SUSTAINED_SECONDS = {"quick": 120.0, "standard": 180.0, "deep": 300.0}
SUSTAINED_WINDOW_S = 10.0
# fps of the first FIRST_S seconds vs the last half of the run.
SUSTAINED_FIRST_S = 30.0
# A drop above this is thermal or power throttling; boost behaviour alone stays within ~5%
# (Intel/AMD turbo specifications). Maintainer decision 2026-12-13.
SUSTAINED_DROP_WARN_PCT = 10.0

# --- gpu.frametimes (PresentMon) ------------------------------------------------------------
CAPTURE_SECONDS = {"quick": 30.0, "standard": 60.0, "deep": 120.0}
# Extra seconds allowed beyond the capture for PresentMon to start and flush its CSV.
PRESENTMON_GRACE_S = 60.0
PRESENTMON_SESSION = "benchsuite"
# Well-known SID of the "Performance Log Users" group (allowed to start ETW sessions).
PERFORMANCE_LOG_USERS_SID = "S-1-5-32-559"
# PresentMon rows dropped (NA/empty/non-numeric/<= 0 frame time, other swap chains) above this
# share of all rows: the capture does not describe the game (wrong process, overlay or
# launcher presenting most frames) and the benchmark is skipped. The first row of a capture is
# always NA and an overlay adds a few %; 50% means most rows were not the game's frames.
# Maintainer decision 2026-12-13.
PRESENTMON_MAX_DROPPED_PCT = 50.0
