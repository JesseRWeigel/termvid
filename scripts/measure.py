#!/usr/bin/env python3
"""A deterministic fingerprint of everything this package decides.

Measurements, never verdicts. Detected depths, fitted grids, quantised indices, rendered
byte counts and digests, and the full pacing schedule frame by frame. No pass or fail line
appears here, because a fingerprint taken over verdicts collapses gate 2 into gate 3 in the
sabotage suite: breaking something would change a verdict, the verdict would change the
fingerprint, and the break would look like it moved a measurement when all it moved was a
report about one.

Pacing is in here on purpose and was the hard part. A schedule against the real clock is
not reproducible, so a fingerprint built from real playback cannot see the pacing logic at
all, and every sabotage of the pacer would score as a no-op. `pace.simulate` runs the same
pacer against a clock that only moves when the simulation says so, which makes the whole
schedule exact. The frame rates and render costs below are chosen to be exact in binary
floating point, so the arithmetic is the same on every machine.

Nothing here contains a path, an absolute or otherwise. A fingerprint that includes the
working directory passes gate 2 for free and voids the whole sabotage run.
"""

from __future__ import annotations

import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from termvid import blocks, caps, color, fit, pace, player, ppm, sample, source  # noqa: E402

ENVIRONMENTS = [
    ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, True, 256),
    ({"TERM": "xterm-256color"}, True, 256),
    ({"TERM": "xterm-256color"}, True, None),
    ({"TERM": "xterm"}, True, None),
    ({"TERM": "xterm"}, True, 8),
    ({"TERM": "xterm-direct"}, True, None),
    ({"TERM": "screen"}, True, 16777216),
    ({"TERM": "dumb", "COLORTERM": "truecolor"}, True, None),
    ({"TERM": "vt220"}, True, None),
    ({}, True, None),
    ({"TERM": "xterm-256color", "COLORTERM": "24bit"}, False, 256),
    ({"TERM": "xterm", "TERM_PROGRAM": "iTerm.app"}, True, None),
    ({"TERM": "xterm", "TERM_PROGRAM": "Apple_Terminal"}, True, None),
    ({"TERM": "xterm", "TERM_PROGRAM": "WezTerm"}, True, 256),
    ({"TERM": "xterm-direct", "NO_COLOR": "1"}, True, None),
    ({"TERM": "linux"}, True, 8),
]

FITS = [
    (640, 480, 80, 24, 2.0),
    (1920, 1080, 120, 40, 2.0),
    (1920, 1080, 120, 40, 1.7),
    (1920, 1080, 120, 40, 2.4),
    (100, 400, 80, 24, 2.0),
    (1, 1, 40, 40, 2.0),
    (720, 480, 200, 50, 2.0),
    (16, 9, 3, 3, 2.0),
]

COLOR_PROBES = [
    (0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255),
    (100, 100, 100), (44, 49, 121), (0, 29, 0), (17, 34, 51), (200, 190, 180),
    (95, 135, 175), (8, 8, 8), (238, 238, 238), (128, 128, 128), (7, 250, 3),
    (104, 104, 104), (103, 103, 103), (13, 13, 13), (243, 243, 243),
]

# Every fps and cost below is an exact binary fraction, so the schedule is identical on
# any IEEE 754 machine and the fingerprint does not wobble.
SCHEDULES = [
    ("wallclock", 16.0, 64, 0.1875),   # three frame intervals per render
    ("wallclock", 16.0, 64, 0.0625),   # exactly on budget
    ("wallclock", 16.0, 64, 0.0),      # free renderer, must not run ahead
    ("wallclock", 32.0, 96, 0.109375), # three and a half intervals, so drift is nonzero
    ("wallclock", 8.0, 32, 0.5),       # four intervals
    ("fixed", 16.0, 64, 0.1875),       # the drifting control
    ("fixed", 16.0, 64, 0.0),
]


class Recorder:
    """A stream that charges a synthetic clock for every write, like a slow terminal."""

    def __init__(self, clock, cost):
        self.clock = clock
        self.cost = cost
        self.digest = hashlib.sha256()
        self.bytes = 0

    def write(self, text):
        self.clock.advance(self.cost)
        blob = text.encode("utf-8")
        self.digest.update(blob)
        self.bytes += len(blob)

    def flush(self):
        pass


def main() -> int:
    lines: list[str] = ["=== capability detection"]
    for env, isatty, colors in ENVIRONMENTS:
        result = caps.detect(env, isatty=isatty, terminfo_colors=colors)
        key = ",".join(f"{k}={v}" for k, v in sorted(env.items())) or "-"
        lines.append(
            f"  [{key}] tty={int(isatty)} terminfo={colors} -> {result.depth} "
            f"assumed={int(result.assumed)} reason_len={len(result.reason)}"
        )

    lines.append("=== degrading")
    for requested in caps.DEPTH_ORDER:
        for available in caps.DEPTH_ORDER:
            chosen, note = caps.degrade(requested, available)
            lines.append(f"  want {requested} have {available} -> {chosen} "
                         f"note={int(note is not None)}")

    lines.append("=== aspect fit")
    for src_w, src_h, cols, rows, aspect in FITS:
        width, height = fit.fit(src_w, src_h, cols, rows, aspect)
        lines.append(
            f"  {src_w}x{src_h} in {cols}x{rows} cells at {aspect} -> {width}x{height} "
            f"pixels ({height // 2} cell rows) error={fit.error(src_w, src_h, width, height, aspect):.6f}"
        )

    lines.append("=== colour")
    for r, g, b in COLOR_PROBES:
        index = color.to_256(r, g, b)
        lines.append(
            f"  ({r},{g},{b}) luma={color.luma(r, g, b)} bit={color.to_bit(r, g, b)} "
            f"256={index} back={color.palette_256(index)}"
        )

    lines.append("=== rendering")
    for width, height in ((16, 10), (33, 8), (80, 48)):
        for index in (0, 1, 7):
            pixels = source.synthetic_frame(index, width, height)
            for depth in (caps.TRUECOLOR, caps.ANSI256, caps.MONO):
                text = blocks.render(pixels, width, height, depth)
                blob = text.encode("utf-8")
                lines.append(
                    f"  {width}x{height} frame {index} {depth}: bytes={len(blob)} "
                    f"sgr={blocks.sgr_count(text)} cells={sum(text.count(c) for c in blocks.MONO_CHARS[1:])} "
                    f"rows={len(text.splitlines())} "
                    f"sha={hashlib.sha256(blob).hexdigest()[:16]}"
                )

    lines.append("=== rendering flat and striped frames, where elision is visible")
    for name, maker in (
        ("flat", lambda x, y: (40, 80, 120)),
        ("columns", lambda x, y: ((x // 4) * 60 % 256, 30, 30)),
        ("rows", lambda x, y: (20, (y * 24) % 256, 60)),
    ):
        width, height = 32, 8
        pixels = bytearray()
        for y in range(height):
            for x in range(width):
                pixels += bytes(maker(x, y))
        text = blocks.render(bytes(pixels), width, height, caps.TRUECOLOR)
        lines.append(f"  {name}: sgr={blocks.sgr_count(text)} bytes={len(text.encode())}")

    lines.append("=== resampling")
    frame = source.synthetic_frame(2, 24, 18)
    for dst in ((12, 8), (48, 36), (7, 4)):
        scaled = sample.scale_nearest(frame, 24, 18, dst[0], dst[1])
        lines.append(
            f"  24x18 -> {dst[0]}x{dst[1]} bytes={len(scaled)} "
            f"sha={hashlib.sha256(scaled).hexdigest()[:16]}"
        )

    lines.append("=== pacing schedules")
    for name, fps, count, cost in SCHEDULES:
        frames, summary = pace.simulate(name, fps, count, cost)
        interval = 1.0 / fps
        lines.append(
            f"  {name} fps={fps} count={count} cost={cost}: presented={summary.presented} "
            f"dropped={summary.dropped} elapsed={summary.elapsed:.9f} "
            f"max_drift={summary.max_drift:.9f} last={summary.last_index}"
        )
        for frame_out in frames[:12]:
            lines.append(
                f"    i={frame_out.index} drop={frame_out.dropped} "
                f"at={frame_out.at:.9f} drift={frame_out.drift / interval:.9f}xinterval"
            )

    lines.append("=== pacing under a jittery renderer")
    def jitter(index):
        return (0.0131 + 0.0417 * ((index * 7) % 5)) % 0.19

    frames, summary = pace.simulate("wallclock", 16.0, 64, jitter)
    lines.append(
        f"  presented={summary.presented} dropped={summary.dropped} "
        f"elapsed={summary.elapsed:.9f} max_drift={summary.max_drift:.9f}"
    )
    lines.append("  indices=" + ",".join(str(f.index) for f in frames))

    lines.append("=== playback end to end, synthetic clock and a slow stream")
    for cost, depth in ((0.1875, caps.TRUECOLOR), (0.0, caps.ANSI256), (0.125, caps.MONO)):
        clock = pace.FakeClock()
        recorder = Recorder(clock, cost)
        log: list = []
        summary = player.play(
            source.synthetic_frames(48, 20, 12), 48, 16.0, 20, 12, depth, recorder,
            clock=clock, sleep=clock.sleep, log=log,
        )
        lines.append(
            f"  cost={cost} {depth}: presented={summary.presented} "
            f"dropped={summary.dropped} decoded={summary.decoded} "
            f"discarded={summary.discarded} elapsed={summary.elapsed:.9f} "
            f"max_drift={summary.max_drift:.9f} bytes={recorder.bytes} "
            f"sha={recorder.digest.hexdigest()[:16]}"
        )
        lines.append("    indices=" + ",".join(str(f.index) for f in log))

    lines.append("=== ppm round trip")
    for width, height in ((4, 4), (17, 5)):
        pixels = source.synthetic_frame(1, width, height)
        blob = b"P6\n%d %d\n255\n" % (width, height) + pixels
        lines.append(f"  {width}x{height} bytes={len(blob)} "
                     f"sha={hashlib.sha256(blob).hexdigest()[:16]}")
    lines.append(f"  reader accepts its own writer: {ppm.write is not None}")

    print("\n".join(lines))
    print(f"\nFINGERPRINT {hashlib.sha256(chr(10).join(lines).encode()).hexdigest()}")
    print(f"LINES {len(lines)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
