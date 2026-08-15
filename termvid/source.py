"""Where frames come from: a synthetic generator, and ffmpeg.

The synthetic generator exists so the whole test suite runs on pixels whose value is known
in closed form, with no video file and no decoder in the way. Every unit test and the
fingerprint use it.

ffmpeg is the real decoder. It is asked for rgb24 on a pipe, already scaled to the pixel
grid, because resampling a 1080p frame in Python costs more than a frame interval and the
point of this package is that it holds a frame interval.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass


def synthetic_frame(index: int, width: int, height: int) -> bytes:
    """A deterministic frame. Diagonal bars that move, plus fixed corner markers.

    Corner markers are pure red, green, blue and white so a rendering that swaps the
    foreground and background halves of a cell, or flips a row, shows up as a corner in
    the wrong place rather than as a picture that merely looks a bit off.
    """
    out = bytearray(width * height * 3)
    for y in range(height):
        row = y * width * 3
        for x in range(width):
            phase = (x + y * 2 + index * 3) % 24
            r = (phase * 10) % 256
            g = (x * 7 + index * 5) % 256
            b = (y * 11 + index * 2) % 256
            offset = row + x * 3
            out[offset] = r
            out[offset + 1] = g
            out[offset + 2] = b
    corners = (
        (0, 0, (255, 0, 0)),
        (width - 1, 0, (0, 255, 0)),
        (0, height - 1, (0, 0, 255)),
        (width - 1, height - 1, (255, 255, 255)),
    )
    for x, y, rgb in corners:
        offset = (y * width + x) * 3
        out[offset:offset + 3] = bytes(rgb)
    return bytes(out)


def synthetic_frames(count: int, width: int, height: int):
    for index in range(count):
        yield synthetic_frame(index, width, height)


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


@dataclass
class Probe:
    width: int
    height: int
    fps: float
    frames: int | None


def probe(path: str) -> Probe:
    """Ask ffprobe about a file. Raises rather than guessing when it cannot be asked."""
    binary = ffprobe_path()
    if binary is None:
        raise RuntimeError(
            "ffprobe is not on PATH. Install ffmpeg (apt install ffmpeg) or use "
            "`termvid still` on a PPM, which needs no decoder."
        )
    out = subprocess.run(
        [binary, "-v", "error", "-select_streams", "v:0", "-show_streams",
         "-print_format", "json", path],
        capture_output=True, text=True, check=False,
    )
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {out.stderr.strip()}")
    streams = json.loads(out.stdout).get("streams") or []
    if not streams:
        raise RuntimeError(f"{path} has no video stream")
    stream = streams[0]
    numerator, _, denominator = stream.get("r_frame_rate", "0/1").partition("/")
    fps = float(numerator) / float(denominator or 1) if float(denominator or 1) else 0.0
    frames = stream.get("nb_frames")
    return Probe(
        width=int(stream["width"]),
        height=int(stream["height"]),
        fps=fps or 25.0,
        frames=int(frames) if frames and str(frames).isdigit() else None,
    )


def decode(path: str, width: int, height: int, scaler: str = "bilinear"):
    """Yield rgb24 frames of exactly width x height, scaled by ffmpeg.

    A short read at the end of the stream is the end of the video. A short read in the
    middle would be a truncated frame, and this raises rather than rendering it, because
    a torn frame drawn without complaint is the kind of failure nobody reports.
    """
    binary = ffmpeg_path()
    if binary is None:
        raise RuntimeError(
            "ffmpeg is not on PATH. Install it (apt install ffmpeg) or use "
            "`termvid still` on a PPM, which needs no decoder."
        )
    size = width * height * 3
    command = [
        binary, "-v", "error", "-i", path,
        "-vf", f"scale={width}:{height}:flags={scaler}",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        while True:
            chunk = process.stdout.read(size)
            if not chunk:
                break
            if len(chunk) != size:
                raise RuntimeError(
                    f"ffmpeg produced a partial frame: {len(chunk)} of {size} bytes"
                )
            yield chunk
    finally:
        if process.stdout:
            process.stdout.close()
        error = process.stderr.read().decode("utf-8", "replace") if process.stderr else ""
        if process.stderr:
            process.stderr.close()
        code = process.wait()
        if code not in (0, -13) and error:
            raise RuntimeError(f"ffmpeg exited {code}: {error.strip()}")


def make_test_video(path: str, seconds: float = 2.0, fps: int = 25,
                    width: int = 160, height: int = 120) -> str:
    """Build a small deterministic video with ffmpeg, so no binary needs committing."""
    binary = ffmpeg_path()
    if binary is None:
        raise RuntimeError("ffmpeg is not on PATH, so no test video can be built")
    command = [
        binary, "-v", "error", "-y",
        "-f", "lavfi", "-i", f"testsrc=size={width}x{height}:rate={fps}:duration={seconds}",
        "-pix_fmt", "yuv420p", path,
    ]
    out = subprocess.run(command, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise RuntimeError(f"ffmpeg could not build the test video: {out.stderr.strip()}")
    return path
