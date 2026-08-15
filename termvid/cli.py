"""Command line for termvid."""

from __future__ import annotations

import argparse
import os
import shutil
import sys

from . import blocks, caps, fit, pace, player, ppm, sample, source

DEPTH_CHOICES = ("auto", caps.TRUECOLOR, caps.ANSI256, caps.MONO)


def terminal_size(cols: int | None, rows: int | None) -> tuple[int, int]:
    if cols and rows:
        return cols, rows
    size = shutil.get_terminal_size(fallback=(80, 24))
    return cols or size.columns, rows or max(2, size.lines - 1)


def resolve_depth(requested: str, stream, env=None) -> tuple[str, caps.Capability, str | None]:
    """Pick the depth to render at, and return what detection thought and what moved.

    `auto` takes detection's word. An explicit depth is clamped down to what a real
    terminal supports, so asking a 16 colour console for 24 bit degrades rather than
    filling the screen with sequences it will print as text. When the stream is not a
    terminal there is nothing to clamp against and the request is obeyed exactly, which is
    the case that matters for writing a capture to a file.
    """
    detected = caps.detect_stream(stream, env)
    if requested == "auto":
        return detected.depth, detected, None
    try:
        isatty = bool(stream.isatty())
    except Exception:
        isatty = False
    if not isatty:
        return requested, detected, None
    chosen, note = caps.degrade(requested, detected.depth)
    return chosen, detected, note


def announce(args, detected, note) -> None:
    """Say out loud, on stderr, anything that was assumed or clamped."""
    if args.color == "auto" and detected.assumed:
        print(f"# assumed {detected.assumption}", file=sys.stderr)
    if note:
        print(f"# {note}", file=sys.stderr)


def cmd_probe(args) -> int:
    stream = sys.stdout
    detected = caps.detect_stream(stream, os.environ)
    cols, rows = terminal_size(args.cols, args.rows)
    print(f"stdout is a terminal: {getattr(stream, 'isatty', lambda: False)()}")
    print(f"TERM={os.environ.get('TERM', '')!r} "
          f"COLORTERM={os.environ.get('COLORTERM', '')!r} "
          f"TERM_PROGRAM={os.environ.get('TERM_PROGRAM', '')!r}")
    reported = caps.terminfo_colors(os.environ.get("TERM"))
    print(f"terminfo colours: {'could not check' if reported is None else reported}")
    print(f"depth: {detected.describe()}")
    print(f"cells: {cols}x{rows}, so {cols}x{rows * 2} pixels at two per cell")
    print(f"cell aspect assumed {args.cell_aspect}, "
          f"so one rendered pixel is {fit.pixel_aspect(args.cell_aspect):.3f} "
          f"as tall as it is wide")
    return 0


def cmd_still(args) -> int:
    src_w, src_h, pixels = ppm.read(args.path)
    cols, rows = terminal_size(args.cols, args.rows)
    width, height = fit.fit(src_w, src_h, cols, rows, args.cell_aspect)
    if args.exact:
        width, height = cols, rows * 2
    scaled = sample.scale_nearest(pixels, src_w, src_h, width, height)
    depth, detected, note = resolve_depth(args.color, sys.stdout, os.environ)
    announce(args, detected, note)
    sys.stdout.write(blocks.render(scaled, width, height, depth, threshold=args.threshold))
    sys.stdout.write("\n")
    return 0


def cmd_play(args) -> int:
    info = source.probe(args.path)
    cols, rows = terminal_size(args.cols, args.rows)
    width, height = fit.fit(info.width, info.height, cols, rows, args.cell_aspect)
    fps = args.fps or info.fps
    count = args.frames or info.frames or int(fps * 3600)
    depth, detected, note = resolve_depth(args.color, sys.stdout, os.environ)
    announce(args, detected, note)
    frames = source.decode(args.path, width, height, args.scaler)
    summary = player.play(
        frames, count, fps, width, height, depth, sys.stdout,
        pacer=args.pacer, threshold=args.threshold, decorate=not args.plain,
    )
    print(
        f"{summary.presented} frames presented, {summary.dropped} dropped, "
        f"{summary.elapsed:.3f}s elapsed against {summary.last_index / fps:.3f}s of video, "
        f"max drift {summary.max_drift * 1000:.1f}ms "
        f"(one frame is {1000 / fps:.1f}ms)",
        file=sys.stderr,
    )
    return 0


def cmd_pace(args) -> int:
    """Simulate a schedule against a synthetic clock and print it as TSV.

    Exists so a checker that imports nothing from this package can read the schedule back
    and recompute the wall clock rule itself.
    """
    frames, summary = pace.simulate(args.pacer, args.fps, args.frames, args.cost)
    print(f"# pacer\t{args.pacer}")
    print(f"# fps\t{args.fps}")
    print(f"# cost\t{args.cost}")
    print("index\tdropped\tdue\tat\tdrift")
    for frame in frames:
        print(f"{frame.index}\t{frame.dropped}\t{frame.due:.9f}\t{frame.at:.9f}\t"
              f"{frame.drift:.9f}")
    print(f"# presented\t{summary.presented}")
    print(f"# dropped\t{summary.dropped}")
    print(f"# elapsed\t{summary.elapsed:.9f}")
    print(f"# max_drift\t{summary.max_drift:.9f}")
    return 0


def cmd_demo(args) -> int:
    cols, rows = terminal_size(args.cols, args.rows)
    # Synthetic frames have no aspect ratio of their own, so they fill the grid exactly.
    width, height = cols, rows * 2
    depth, detected, note = resolve_depth(args.color, sys.stdout, os.environ)
    announce(args, detected, note)
    frames = source.synthetic_frames(args.frames, width, height)
    summary = player.play(
        frames, args.frames, args.fps, width, height, depth, sys.stdout,
        pacer=args.pacer, decorate=not args.plain,
    )
    print(f"{summary.presented} presented, {summary.dropped} dropped, "
          f"{summary.elapsed:.3f}s", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="termvid", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--cols", type=int, default=None)
        p.add_argument("--rows", type=int, default=None)
        p.add_argument("--cell-aspect", type=float, default=2.0,
                       help="cell height over cell width, default 2.0")
        p.add_argument("--color", choices=DEPTH_CHOICES, default="auto")
        p.add_argument("--threshold", type=int, default=128,
                       help="luma threshold for monochrome, 0 to 255")
        return p

    p = common(sub.add_parser("probe", help="report what the terminal can do"))
    p.set_defaults(func=cmd_probe)

    p = common(sub.add_parser("still", help="render one PPM image"))
    p.add_argument("path")
    p.add_argument("--exact", action="store_true",
                   help="fill the grid exactly, ignoring the source aspect ratio")
    p.set_defaults(func=cmd_still)

    p = common(sub.add_parser("play", help="play a video file through ffmpeg"))
    p.add_argument("path")
    p.add_argument("--fps", type=float, default=None)
    p.add_argument("--frames", type=int, default=None)
    p.add_argument("--pacer", choices=sorted(pace.PACERS), default="wallclock")
    p.add_argument("--scaler", default="bilinear")
    p.add_argument("--plain", action="store_true",
                   help="no cursor control, one frame after another, for capture")
    p.set_defaults(func=cmd_play)

    p = common(sub.add_parser("demo", help="play synthetic frames, no decoder needed"))
    p.add_argument("--fps", type=float, default=12.0)
    p.add_argument("--frames", type=int, default=24)
    p.add_argument("--pacer", choices=sorted(pace.PACERS), default="wallclock")
    p.add_argument("--plain", action="store_true")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("pace", help="simulate a pacing schedule against a synthetic clock")
    p.add_argument("--pacer", choices=sorted(pace.PACERS), default="wallclock")
    p.add_argument("--fps", type=float, default=16.0)
    p.add_argument("--frames", type=int, default=32)
    p.add_argument("--cost", type=float, default=0.1875,
                   help="seconds the renderer takes per frame")
    p.set_defaults(func=cmd_pace)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"termvid: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
