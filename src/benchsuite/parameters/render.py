"""Parameters of the rendering and video domain (`render`): ffmpeg encoding and Blender."""

# --- render.video_encode -------------------------------------------------------------------

# Synthetic source. lavfi `testsrc2` alone compresses to almost nothing (flat colours, linear
# motion), so encoders run far faster than on camera footage. Temporal uniform noise
# (`noise=alls=…:allf=t+u`) adds grain that changes every frame, like a high-ISO camera clip:
# x264 medium needs ~10 Mbit/s at 1080p60 on it (measured 2026-12-13) instead of < 1 Mbit/s.
# The `loop` filter keeps SOURCE_LOOP_FRAMES generated frames in RAM and replays them, so
# generating the source costs ~0 after the first loop (measured: 4K nv12 at ~570 fps from the
# loop vs ~110 fps generating). Maintainer decision 2026-12-13.
SOURCE_NOISE_STRENGTH = 12
SOURCE_LOOP_FRAMES = 30
SOURCE_RATE_FPS = 60

# Output sizes: CPU encoders at 1080p (the common delivery format), hardware encoders at 4K
# (where offloading matters; a 1080p hardware encode is limited by the host, not the ASIC).
CPU_WIDTH, CPU_HEIGHT = 1920, 1080
GPU_WIDTH, GPU_HEIGHT = 3840, 2160

# Frames encoded per pass. A pass must last several seconds after start-up so the steady rate
# (see STEADY_SKIP_PCT) has enough progress reports. Measured on i7-1260P: x264 medium ~28 fps,
# x265 medium ~13 fps, SVT-AV1 preset 8 ~30 fps at 1080p; QSV h264 4K ~73 fps steady.
CPU_FRAMES = {"quick": 120, "standard": 300, "deep": 600}
GPU_FRAMES = {"quick": 300, "standard": 600, "deep": 1200}

# A pass too short for a steady rate (fast PC: x264 at ~160 fps encodes the 120 quick frames in
# 0.75 s, measured 2026-12-15) is repeated with FRAMES_GROWTH times the frames, at most
# FRAMES_GROWTH_STEPS times (64x: minutes, not hours, on a PC 64 times faster). The frames used
# are recorded; the rate measured is the same quantity. Maintainer decision 2026-12-15.
FRAMES_GROWTH = 4
FRAMES_GROWTH_STEPS = 3

# Measured passes per encoder (each pass is a new ffmpeg process). ≥ 3 at standard (contract).
RUNS = {"quick": 2, "standard": 3, "deep": 5}

# Share of the encoded frames ignored at the start of a pass when computing the steady rate:
# encoder initialisation (hardware session, lookahead fill) and the first source loop are not
# what is measured. Maintainer decision 2026-12-13.
STEADY_SKIP_PCT = 25.0

# Shortest time between the two reports the steady rate is computed from (4 report periods); the
# final report is never one of them. Shorter passes are repeated with more frames
# (FRAMES_GROWTH). Maintainer decision 2026-12-22.
STEADY_MIN_WINDOW_S = 2.0

# Progress reports every STATS_PERIOD_S seconds (ffmpeg `-stats_period`, default 0.5 s).
STATS_PERIOD_S = 0.5

# SVT-AV1 runs from standard up: it is the slowest of the three CPU encoders to start.
SVTAV1_MIN_LEVEL = "standard"

# CPU encoders: (metric key, encoder, preset arguments). Presets from the task brief: x264 and
# x265 "medium" (their defaults, used by most guides and HandBrake's "Fast/HQ" families),
# SVT-AV1 preset 8 (the speed range used for real-time-ish AV1 encodes; ffmpeg default is 10).
CPU_ENCODERS = (
    ("x264_1080p", "libx264", ("-preset", "medium")),
    ("x265_1080p", "libx265", ("-preset", "medium")),
    ("svtav1_1080p", "libsvtav1", ("-preset", "8")),
)

# Hardware encoders, tried in this order for each codec; the first one that opens is measured.
# NVIDIA NVENC, AMD AMF, Intel QSV (Windows/Linux), Apple VideoToolbox (macOS). VAAPI is not
# tried: it needs a device and a hwupload filter chain per GPU (backlog).
GPU_VENDORS = ("nvenc", "amf", "qsv", "videotoolbox")
# The encoder that belongs to a GPU, by PCI vendor id (pcisig.com member list): the test must
# measure the chosen GPU, not the first encoder that opens. macOS gives no vendor: all are tried.
ENCODER_BY_PCI_VENDOR = {0x10DE: "nvenc", 0x1002: "amf", 0x8086: "qsv"}
GPU_CODECS = ("h264", "hevc", "av1")

# Timeout of one ffmpeg pass, seconds (x265 deep pass: 600 frames at ~10 fps ≈ 60 s).
FFMPEG_TIMEOUT_S = 900.0
# Timeout of the short probe that checks whether a hardware encoder opens.
PROBE_FRAMES = 10
PROBE_TIMEOUT_S = 60.0

# --- render.blender -------------------------------------------------------------------------

# Blender Open Data: Blender version benchmarked. 4.5.0 is the current LTS line (supported to
# 2027) and is offered by launcher 3.3.0 (`blender list`, 2026-12-13); results are comparable
# only between runs of the same Blender version on opendata.blender.org.
BLENDER_VERSION = "4.5.0"

# Scenes per level. The three scenes of the Open Data benchmark 3.x are monster, junkshop and
# classroom; deep runs all three (the full, comparable set). Standard runs only `monster` when
# the benchmark is selected explicitly (`--only render.blender`): a check of the setup.
SCENES = {
    "quick": ("monster",),
    "standard": ("monster",),
    "deep": ("monster", "junkshop", "classroom"),
}

# Download sizes reported by the launcher (`blender list`, `scenes list`, 2026-12-13), MB.
BLENDER_DOWNLOAD_MB = 400.0
SCENE_DOWNLOAD_MB = {"monster": 76.5, "junkshop": 352.5, "classroom": 68.4}

# GPU device types of Cycles, best first (OptiX uses RT cores; CUDA/HIP/oneAPI/Metal are the
# vendors' compute APIs). Source: Blender manual, "GPU Rendering".
GPU_DEVICE_TYPES = ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL")

# Timeouts, seconds: downloads of ~900 MB and one benchmark of one scene (30 s time limit per
# scene plus warm-up and scene loading; slow CPUs take ~3 min per scene).
BLENDER_DOWNLOAD_TIMEOUT_S = 3600.0
BLENDER_SCENE_TIMEOUT_S = 1200.0
BLENDER_LIST_TIMEOUT_S = 300.0

# Windows paths are limited to 260 characters unless long paths are enabled; the deepest file
# of Blender 4.5 is 103 characters below its folder and the launcher adds ~80 characters
# (blender-benchmark-launcher\blender-versions\<hash>\blender-4.5.0-windows-x64\). Measured
# 2026-12-13: with a deep cache folder Blender fails to start ("engine not found 'CYCLES'").
WINDOWS_MAX_PATH = 260
BLENDER_DEEPEST_RELATIVE_PATH = 190
