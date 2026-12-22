"""Parsing of ffmpeg `-progress pipe:1` output: key=value lines, one block per report.

Each block ends with `progress=continue` (or `progress=end` for the last one) and carries the
number of frames encoded so far (`frame`) and the average rate since the start (`fps`). The
time of a report is therefore frame / fps; two reports give the rate between them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Report:
    frame: int
    fps: float  # average since the start of the transcode, as printed by ffmpeg
    final: bool


def parse_progress(text: str) -> list[Report]:
    reports: list[Report] = []
    current: dict[str, str] = {}
    for raw in text.splitlines():
        key, sep, value = raw.strip().partition("=")
        if not sep:
            continue
        if key == "progress":
            frame = current.get("frame", "")
            fps = current.get("fps", "")
            if frame.isdigit() and _is_number(fps):
                reports.append(Report(int(frame), float(fps), value == "end"))
            current = {}
        else:
            current[key] = value
    return reports


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class Rate:
    fps: float
    frames: int
    steady: bool  # True: rate after the start-up window; False: whole-pass average


def encode_rate(reports: list[Report], skip_pct: float, min_window_s: float) -> Rate | None:
    """Steady encoding rate: frames between the first report past `skip_pct` of the frames and
    the last report before the final one, at least `min_window_s` apart. The final interval is
    left out: the encoder empties its queue there, frames come out faster than they are encoded,
    and the shorter the pass the more it counted (7-22% on 120-frame passes, about 1% on 600;
    saved logs, 2026-12-22). When the window is too short the rate is the whole-pass average
    (ffmpeg's own final fps), marked as not steady; that average is 0 when the pass lasted under
    about a second (ffmpeg prints fps=0 until one second of encoding has passed, seen with ffmpeg
    9.1 on a fast laptop, 2026-12-15).
    None when ffmpeg did not finish (no final report) or encoded nothing."""
    finals = [r for r in reports if r.final]
    if not finals or finals[-1].frame <= 0:
        return None
    end = finals[-1]
    threshold = end.frame * skip_pct / 100
    inside = [r for r in reports if not r.final and r.frame >= threshold and r.fps > 0]
    if inside:
        first, last = inside[0], inside[-1]
        frames = last.frame - first.frame
        seconds = last.frame / last.fps - first.frame / first.fps
        if frames > 0 and seconds >= min_window_s:
            return Rate(frames / seconds, end.frame, True)
    return Rate(end.fps, end.frame, False)
