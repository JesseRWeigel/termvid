"""Nearest neighbour resampling of an rgb24 buffer, standard library only.

Used for still images and synthetic frames. The video path lets ffmpeg scale instead,
because resampling a 1080p frame in Python costs more than the frame interval.
"""

from __future__ import annotations


def scale_map(src: int, dst: int) -> list[int]:
    """Source index for each destination index, sampling at pixel centres."""
    if src <= 0 or dst <= 0:
        raise ValueError(f"scale map needs positive sizes, got {src} to {dst}")
    return [min(src - 1, int((i + 0.5) * src / dst)) for i in range(dst)]


def scale_nearest(pixels, src_w: int, src_h: int, dst_w: int, dst_h: int) -> bytes:
    if len(pixels) != src_w * src_h * 3:
        raise ValueError(
            f"buffer is {len(pixels)} bytes, expected {src_w * src_h * 3} for "
            f"{src_w}x{src_h} rgb24"
        )
    if (src_w, src_h) == (dst_w, dst_h):
        return bytes(pixels)
    xs = scale_map(src_w, dst_w)
    ys = scale_map(src_h, dst_h)
    out = bytearray(dst_w * dst_h * 3)
    for y, sy in enumerate(ys):
        row = sy * src_w * 3
        base = y * dst_w * 3
        for x, sx in enumerate(xs):
            offset = row + sx * 3
            target = base + x * 3
            out[target:target + 3] = pixels[offset:offset + 3]
    return bytes(out)
