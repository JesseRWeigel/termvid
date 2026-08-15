#!/usr/bin/env python3
"""A second opinion that imports nothing from the package it is checking.

The output of this project is escape sequences, which means the checker can take a
genuinely different route to the same answer: run the CLI as a subprocess, parse the
sequences it emitted back into pixels with a state machine written here, and compare them
against an image this file wrote itself. The renderer's own idea of what it produced is
never consulted.

Five claims are re-derived:

  two per cell   the upper half block's foreground is the top pixel and its background is
                 the bottom pixel, checked pixel by pixel against a PPM written here
  degrading      the 256 colour output lands on the nearest entry of an xterm palette
                 rebuilt here from the published table, and never on a theme dependent
                 index below 16
  monochrome     every character matches a Rec. 601 threshold computed here
  aspect ratio   the fitted grid preserves the source's shape for the stated cell ratio
  pacing         the frame index equals floor(elapsed * fps) and drift stays under one
                 frame interval, recomputed from the schedule's own timestamps

Each has a control that must fail it, because a comparison that cannot fail proves nothing.
Independence is proved by walking this file's import graph with `ast`, and the prover is
handed probes it must reject plus one it must accept.
"""

from __future__ import annotations

import ast
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBES = os.path.join(ROOT, "scripts", "probes")
FORBIDDEN = "termvid"

UPPER_HALF = "▀"
MONO_CHARS = (" ", "▄", "▀", "█")
SGR = re.compile(r"\x1b\[([0-9;]*)m")


# ------------------------------------------------------------------ independence

def imported_names(path: str) -> set[str]:
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[0])
            if node.level:
                names.add("<relative>")
        elif isinstance(node, ast.Call):
            target = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if target in ("import_module", "__import__"):
                argument = node.args[0] if node.args else None
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    names.add(argument.value.split(".")[0])
                else:
                    names.add("<computed>")
    return names


def prove_independence() -> list[str]:
    problems: list[str] = []
    reached = imported_names(os.path.abspath(__file__))
    for banned in (FORBIDDEN, "<computed>", "<relative>"):
        if banned in reached:
            problems.append(f"this checker reaches {banned}")
    if not problems:
        print(f"  independent: imports nothing from {FORBIDDEN}, by ast over its own source")
    probes = sorted(f for f in os.listdir(PROBES) if f.startswith("probe_"))
    if not probes:
        return ["no probes on disk, so the prover was never shown able to reject anything"]
    for name in probes:
        reached = imported_names(os.path.join(PROBES, name))
        rejects = bool({FORBIDDEN, "<computed>", "<relative>"} & reached)
        if rejects != ("clean" not in name):
            problems.append(f"{name}: prover said {'reject' if rejects else 'accept'}")
        else:
            print(f"  {'rejected' if rejects else 'accepted'} as required: {name}")
    return problems


# ------------------------------------------------------------------ an xterm palette, rebuilt

CUBE_LEVELS = (0, 95, 135, 175, 215, 255)


def xterm_palette() -> dict[int, tuple[int, int, int]]:
    """Indices 16 to 255 of the xterm palette, built here from the published table."""
    table: dict[int, tuple[int, int, int]] = {}
    index = 16
    for r in CUBE_LEVELS:
        for g in CUBE_LEVELS:
            for b in CUBE_LEVELS:
                table[index] = (r, g, b)
                index += 1
    for step in range(24):
        level = 8 + 10 * step
        table[232 + step] = (level, level, level)
    return table


def rec601(r: int, g: int, b: int) -> int:
    return (299 * r + 587 * g + 114 * b) // 1000


# ------------------------------------------------------------------ the escape parser

def parse_colour_frame(text: str, palette):
    """Escape sequences to a grid of (r, g, b), by a state machine written here."""
    rows: list[list] = []
    for line in text.split("\n"):
        if not line:
            continue
        fg = bg = None
        top: list = []
        bottom: list = []
        position = 0
        while position < len(line):
            if line[position] == "\x1b":
                match = SGR.match(line, position)
                if match is None:
                    raise ValueError(f"unparsed escape: {line[position:position + 12]!r}")
                params = [p for p in match.group(1).split(";") if p]
                if not params:
                    fg = bg = None
                index = 0
                while index < len(params):
                    layer = params[index]
                    if layer in ("38", "48"):
                        kind = params[index + 1]
                        if kind == "2":
                            colour = tuple(int(v) for v in params[index + 2:index + 5])
                            index += 5
                        elif kind == "5":
                            number = int(params[index + 2])
                            if number < 16:
                                raise ValueError(
                                    f"index {number} is theme dependent and must never "
                                    f"be emitted"
                                )
                            colour = palette[number]
                            index += 3
                        else:
                            raise ValueError(f"unknown colour kind {kind}")
                        if layer == "38":
                            fg = colour
                        else:
                            bg = colour
                    elif layer == "0":
                        fg = bg = None
                        index += 1
                    else:
                        raise ValueError(f"unexpected SGR parameter {layer}")
                position = match.end()
                continue
            character = line[position]
            position += 1
            if character != UPPER_HALF:
                raise ValueError(f"unexpected character {character!r}")
            top.append(fg)
            bottom.append(bg)
        if top:
            rows.append(top)
            rows.append(bottom)
    return rows


def parse_mono_frame(text: str):
    """Character grid to two bits per cell."""
    rows: list[list[int]] = []
    for line in text.split("\n"):
        if not line:
            continue
        top, bottom = [], []
        for character in line:
            if character not in MONO_CHARS:
                raise ValueError(f"unexpected character {character!r}")
            code = MONO_CHARS.index(character)
            top.append(code >> 1)
            bottom.append(code & 1)
        rows.append(top)
        rows.append(bottom)
    return rows


# ------------------------------------------------------------------ fixtures written here

def known_image(width: int, height: int) -> list[list[tuple[int, int, int]]]:
    """A picture whose every pixel this file chose, with no two rows alike."""
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            row.append((
                (x * 16 + 3) % 256,
                (y * 25 + 40) % 256,
                (x * 7 + y * 29 + 11) % 256,
            ))
        rows.append(row)
    # Corner markers, so a flip or a transpose is unmistakable.
    rows[0][0] = (255, 0, 0)
    rows[0][width - 1] = (0, 255, 0)
    rows[height - 1][0] = (0, 0, 255)
    rows[height - 1][width - 1] = (255, 255, 255)
    return rows


def write_ppm(path: str, rows) -> None:
    height = len(rows)
    width = len(rows[0])
    with open(path, "wb") as handle:
        handle.write(b"P6\n%d %d\n255\n" % (width, height))
        for row in rows:
            for pixel in row:
                handle.write(bytes(pixel))


def run_cli(args, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", FORBIDDEN, *args],
        capture_output=True, text=True, cwd=cwd or ROOT,
        env={**os.environ, "PYTHONPATH": ROOT, "PYTHONDONTWRITEBYTECODE": "1"},
    )


# ------------------------------------------------------------------ the checks

def check_two_pixels_per_cell(tmp: str, palette) -> list[str]:
    problems: list[str] = []
    width, height = 16, 10
    rows = known_image(width, height)
    path = os.path.join(tmp, "known.ppm")
    write_ppm(path, rows)

    out = run_cli(["still", path, "--cols", str(width), "--rows", str(height // 2),
                   "--exact", "--color", "truecolor"])
    if out.returncode != 0:
        return [f"the CLI failed on a PPM this checker wrote: {out.stderr.strip()}"]
    decoded = parse_colour_frame(out.stdout.rstrip("\n"), palette)

    if len(decoded) != height:
        problems.append(f"decoded {len(decoded)} pixel rows, wrote {height}")
        return problems
    wrong = [
        (x, y) for y in range(height) for x in range(width)
        if decoded[y][x] != rows[y][x]
    ]
    if wrong:
        problems.append(
            f"{len(wrong)} pixel(s) came back different, first at {wrong[0]}: "
            f"sent {rows[wrong[0][1]][wrong[0][0]]}, read "
            f"{decoded[wrong[0][1]][wrong[0][0]]}"
        )
    else:
        print(f"  ok    {width * height} pixels survived the round trip through "
              f"{len(out.stdout)} characters of escape sequences")

    # Control: swap the two layers and require the comparison above to notice.
    swapped = (out.stdout.replace("38;2;", "\x00")
               .replace("48;2;", "38;2;").replace("\x00", "48;2;"))
    control = parse_colour_frame(swapped.rstrip("\n"), palette)
    differences = sum(
        1 for y in range(height) for x in range(width) if control[y][x] != rows[y][x]
    )
    if differences < width * height // 2:
        problems.append(
            "control: swapping foreground and background changed almost nothing, so the "
            "pixel comparison above cannot tell the two halves of a cell apart"
        )
    else:
        print(f"  ok    control: swapping the two layers moves {differences} of "
              f"{width * height} pixels")
    return problems


def check_256(tmp: str, palette) -> list[str]:
    problems: list[str] = []
    width, height = 16, 10
    rows = known_image(width, height)
    path = os.path.join(tmp, "known.ppm")
    write_ppm(path, rows)
    out = run_cli(["still", path, "--cols", str(width), "--rows", str(height // 2),
                   "--exact", "--color", "256"])
    if out.returncode != 0:
        return [f"the CLI failed in 256 colour: {out.stderr.strip()}"]
    decoded = parse_colour_frame(out.stdout.rstrip("\n"), palette)

    worst = 0
    suboptimal = 0
    for y in range(height):
        for x in range(width):
            r, g, b = rows[y][x]
            got = decoded[y][x]
            distance = sum((a - c) ** 2 for a, c in zip((r, g, b), got))
            best = min(
                sum((a - c) ** 2 for a, c in zip((r, g, b), colour))
                for colour in palette.values()
            )
            worst = max(worst, distance)
            if distance > best:
                suboptimal += 1
    if suboptimal:
        problems.append(
            f"{suboptimal} pixel(s) did not land on the nearest entry of a palette this "
            f"checker rebuilt from the xterm table"
        )
    else:
        print(f"  ok    every 256 colour pixel is the nearest fixed entry, worst squared "
              f"distance {worst}")

    indices = [int(v) for v in re.findall(r"[34]8;5;(\d+)", out.stdout)]
    if not indices:
        problems.append("the 256 colour output contains no indexed colours at all")
    elif min(indices) < 16:
        problems.append(f"index {min(indices)} is theme dependent and was emitted anyway")
    else:
        print(f"  ok    {len(indices)} indexed colours, all at or above 16, "
              f"range {min(indices)} to {max(indices)}")
    return problems


def check_mono(tmp: str) -> list[str]:
    problems: list[str] = []
    width, height = 16, 10
    rows = known_image(width, height)
    path = os.path.join(tmp, "known.ppm")
    write_ppm(path, rows)
    out = run_cli(["still", path, "--cols", str(width), "--rows", str(height // 2),
                   "--exact", "--color", "mono"])
    if out.returncode != 0:
        return [f"the CLI failed in monochrome: {out.stderr.strip()}"]
    if "\x1b" in out.stdout:
        problems.append("the monochrome output contains escape sequences")
    decoded = parse_mono_frame(out.stdout.rstrip("\n"))
    expected = [[1 if rec601(*rows[y][x]) >= 128 else 0 for x in range(width)]
                for y in range(height)]
    wrong = [(x, y) for y in range(height) for x in range(width)
             if decoded[y][x] != expected[y][x]]
    if wrong:
        problems.append(f"{len(wrong)} monochrome pixel(s) disagree with a Rec. 601 "
                        f"threshold computed here, first at {wrong[0]}")
    else:
        lit = sum(sum(row) for row in expected)
        print(f"  ok    monochrome matches a threshold computed here, {lit} of "
              f"{width * height} pixels lit")

    # Control: raising the threshold to 255 must extinguish everything except the one
    # pure white corner this checker planted. A renderer ignoring --threshold, or one
    # thresholding on something other than luma, would not follow.
    lit_at_128 = sum(sum(row) for row in decoded)
    dark = run_cli(["still", path, "--cols", str(width), "--rows", str(height // 2),
                    "--exact", "--color", "mono", "--threshold", "255"])
    lit_at_255 = sum(sum(row) for row in parse_mono_frame(dark.stdout.rstrip("\n")))
    if lit_at_255 != 1:
        problems.append(
            f"control: at a threshold of 255 exactly one pixel should survive, the pure "
            f"white corner, and {lit_at_255} did"
        )
    else:
        print(f"  ok    control: raising the threshold to 255 takes the lit count from "
              f"{lit_at_128} to 1, the planted white corner")
    return problems


def check_aspect(tmp: str, palette) -> list[str]:
    problems: list[str] = []
    # A 2:1 source. In an 80x24 terminal at cell aspect 2.0, one rendered pixel is square,
    # so the grid should be about 2:1 too and should not exceed the cells available.
    width, height = 64, 32
    rows = known_image(width, height)
    path = os.path.join(tmp, "wide.ppm")
    write_ppm(path, rows)
    for cols, cell_rows, cell_aspect in ((80, 24, 2.0), (40, 30, 2.0), (80, 24, 1.6)):
        out = run_cli(["still", path, "--cols", str(cols), "--rows", str(cell_rows),
                       "--cell-aspect", str(cell_aspect), "--color", "truecolor"])
        if out.returncode != 0:
            problems.append(f"the CLI failed fitting {cols}x{cell_rows}: {out.stderr.strip()}")
            continue
        decoded = parse_colour_frame(out.stdout.rstrip("\n"), palette)
        got_h = len(decoded)
        got_w = len(decoded[0])
        if got_w > cols or got_h > cell_rows * 2:
            problems.append(f"a {got_w}x{got_h} pixel grid does not fit in "
                            f"{cols}x{cell_rows} cells")
            continue
        # On screen, a pixel is 1 wide and cell_aspect/2 tall.
        shown = got_w / (got_h * cell_aspect / 2)
        wanted = width / height
        error = abs(shown - wanted) / wanted
        if error > 0.08:
            problems.append(
                f"{cols}x{cell_rows} at cell aspect {cell_aspect}: the picture shows at "
                f"{shown:.3f}:1 where the source is {wanted:.3f}:1, {error:.1%} off"
            )
        else:
            print(f"  ok    {cols}x{cell_rows} cells at aspect {cell_aspect}: "
                  f"{got_w}x{got_h} pixels shows {shown:.3f}:1 against {wanted:.3f}:1")

    # Control: filling the grid regardless of the source shape must be visibly wrong.
    out = run_cli(["still", path, "--cols", "80", "--rows", "24", "--exact",
                   "--color", "truecolor"])
    decoded = parse_colour_frame(out.stdout.rstrip("\n"), palette)
    shown = len(decoded[0]) / (len(decoded) * 1.0)
    if abs(shown - 2.0) / 2.0 < 0.08:
        problems.append("control: ignoring the source aspect ratio produced the right "
                        "shape anyway, so the check above proves nothing")
    else:
        print(f"  ok    control: --exact shows the same source at {shown:.3f}:1")
    return problems


def parse_schedule(text: str):
    meta = {}
    frames = []
    for line in text.splitlines():
        if line.startswith("#"):
            key, _, value = line[1:].strip().partition("\t")
            meta[key] = value
        elif line and not line.startswith("index"):
            index, dropped, due, at, drift = line.split("\t")
            frames.append((int(index), int(dropped), float(due), float(at), float(drift)))
    return meta, frames


def check_pacing() -> list[str]:
    problems: list[str] = []
    fps, count, cost = 16.0, 64, 0.1875

    out = run_cli(["pace", "--pacer", "wallclock", "--fps", str(fps),
                   "--frames", str(count), "--cost", str(cost)])
    if out.returncode != 0:
        return [f"the pacing simulation failed: {out.stderr.strip()}"]
    meta, frames = parse_schedule(out.stdout)
    interval = 1.0 / fps

    if not frames:
        return ["the wall clock schedule is empty"]

    # The rule, recomputed here from the timestamps alone.
    off_clock = [f for f in frames if f[0] != math.floor(f[3] * fps + 1e-9)]
    if off_clock:
        problems.append(
            f"{len(off_clock)} frame(s) were not the frame due at their own timestamp, "
            f"first {off_clock[0]}"
        )
    drifts = [f[3] - f[0] * interval for f in frames]
    if max(drifts) >= interval or min(drifts) < -1e-9:
        problems.append(
            f"drift left [0, {interval}): min {min(drifts):.6f} max {max(drifts):.6f}"
        )
    indices = [f[0] for f in frames]
    if indices != sorted(indices) or len(set(indices)) != len(indices):
        problems.append("indices are not strictly increasing")
    dropped = sum(f[1] for f in frames)
    if dropped + len(frames) != indices[-1] + 1:
        problems.append(
            f"{dropped} dropped plus {len(frames)} presented does not account for "
            f"{indices[-1] + 1} source frames"
        )
    elapsed = float(meta["elapsed"])
    nominal = indices[-1] * interval
    if abs(elapsed - nominal) >= interval:
        problems.append(
            f"playback took {elapsed:.3f}s for {nominal:.3f}s of video, so it did not "
            f"hold sync"
        )
    if not problems:
        print(f"  ok    wall clock: {len(frames)} presented, {dropped} dropped, "
              f"{elapsed:.3f}s for {nominal:.3f}s of video, drift under "
              f"{max(drifts) * 1000:.1f}ms against a {interval * 1000:.1f}ms frame")

    # Control: the naive pacer against the same clock and the same cost.
    out = run_cli(["pace", "--pacer", "fixed", "--fps", str(fps),
                   "--frames", str(count), "--cost", str(cost)])
    control_meta, control_frames = parse_schedule(out.stdout)
    control_drifts = [f[3] - f[0] * interval for f in control_frames]
    if max(control_drifts) < 10 * interval:
        problems.append(
            "control: the fixed interval pacer did not drift, so the bound above is not "
            "measuring anything"
        )
    else:
        print(f"  ok    control: the fixed interval pacer ends "
              f"{max(control_drifts) / interval:.0f} frames late and drops none, taking "
              f"{float(control_meta['elapsed']):.3f}s for the same {nominal:.3f}s")
    return problems


def check_real_video(tmp: str, palette) -> list[str]:
    """Decode a video this checker built with ffmpeg, and read the player's output back."""
    problems: list[str] = []
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return ["ffmpeg is not on PATH, so the video path could not be checked at all. "
                "Install it with `apt install ffmpeg`. Everything above used synthetic "
                "frames and a PPM, and none of it exercises a real decoder."]
    path = os.path.join(tmp, "clip.mp4")
    built = subprocess.run(
        [ffmpeg, "-v", "error", "-y", "-f", "lavfi",
         "-i", "testsrc=size=160x120:rate=20:duration=1", "-pix_fmt", "yuv420p", path],
        capture_output=True, text=True,
    )
    if built.returncode != 0:
        return [f"ffmpeg could not build a clip: {built.stderr.strip()}"]

    cols, cell_rows = 40, 10
    out = run_cli(["play", path, "--cols", str(cols), "--rows", str(cell_rows),
                   "--color", "truecolor", "--plain"])
    if out.returncode != 0:
        return [f"the player failed on a real video: {out.stderr.strip()}"]

    lines = out.stdout.split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    grid_rows = None
    for guess in range(2, cell_rows + 1):
        if len(lines) % guess == 0:
            grid_rows = guess
    if grid_rows is None or len(lines) < 4:
        return [f"the player wrote {len(lines)} lines, which is not a whole number of "
                f"frames of any height up to {cell_rows}"]
    frame_count = len(lines) // grid_rows
    first = parse_colour_frame("\n".join(lines[:grid_rows]), palette)
    if len(first) != grid_rows * 2:
        problems.append(f"a frame decoded to {len(first)} pixel rows, expected "
                        f"{grid_rows * 2}")
    elif len(set(first[0])) < 3:
        problems.append("the first decoded frame is nearly one flat colour, which a "
                        "decoder producing black would also be")
    else:
        colours = {pixel for row in first for pixel in row}
        print(f"  ok    a real video played: {frame_count} frames of {len(first[0])}x"
              f"{len(first)} pixels, first frame holds {len(colours)} distinct colours")

    last = parse_colour_frame("\n".join(lines[-grid_rows:]), palette)
    if last == first:
        problems.append("the last frame is identical to the first, so nothing moved")
    else:
        moved = sum(1 for a, b in zip(first, last) for p, q in zip(a, b) if p != q)
        print(f"  ok    {moved} pixels differ between the first and last frame")
    return problems


def main() -> int:
    print("independence of this checker")
    problems = prove_independence()
    if problems:
        for message in problems:
            print(f"  FAIL {message}")
        return 1

    palette = xterm_palette()
    if len(palette) != 240:
        print(f"FAIL the rebuilt palette has {len(palette)} entries, expected 240")
        return 1

    print("\nreading the escape sequences back into pixels")
    with tempfile.TemporaryDirectory(prefix="termvid-independent-") as tmp:
        problems += check_two_pixels_per_cell(tmp, palette)
        problems += check_256(tmp, palette)
        problems += check_mono(tmp)
        print("\naspect ratio")
        problems += check_aspect(tmp, palette)
        print("\nframe pacing, recomputed from the schedule's own timestamps")
        problems += check_pacing()
        print("\na real video, decoded by an ffmpeg this checker invoked itself")
        problems += check_real_video(tmp, palette)

    print()
    if problems:
        for message in problems:
            print(f"FAIL {message}")
        print(f"INDEPENDENT CHECK FAILED with {len(problems)} problem(s)")
        return 1
    print("INDEPENDENT CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
