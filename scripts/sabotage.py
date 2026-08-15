#!/usr/bin/env python3
"""Break the package on purpose and require the tests to notice.

A green suite proves nothing by itself. It has to be shown failing on a tree that is
actually wrong, or "all passed" only means "nothing ran".

Three gates, and a sabotage counts only if it clears all three.

  1. It APPLIES. The edit changed the source. A patch whose target text has drifted does
     nothing at all, and a suite passing against an unmodified tree looks exactly like a
     suite that caught something.
  2. It MOVES THE MEASUREMENT. `scripts/measure.py` must print a different fingerprint. A
     change that alters no output is a refactor, and requiring the tests to catch it would
     be requiring them to have an opinion about style.
  3. Only then, it is CAUGHT. The unit suite must fail.

Guard code inverts gate 2. Disabling a check that nothing currently trips changes no output
at all, so the requirement becomes the opposite: the fingerprint must stay identical and the
suite must fail anyway. A guard whose removal moves the output was never dormant, and gets
rerun as a plain attack.

The null control runs first. An unmodified copy of the tree, in a directory with a
different name and a different path length, must fingerprint identically. If it does not,
the measurement tracks the working directory rather than the code, gate 2 is free for every
sabotage below, and the run is void.

Pacing is the reason `measure.py` simulates against a synthetic clock. A fingerprint taken
from real playback cannot see the pacer at all, and all six pacing sabotages here would
have scored as no-ops against it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {".git", ".venv", "__pycache__", "docs", "out"}

# (name, file, find, replace, dormant)
SABOTAGES = [
    # ---------------------------------------------------------------- two pixels per cell
    ("the top pixel is drawn as the background", "termvid/blocks.py",
     "                parts.append(_sgr(38, top, truecolor))",
     "                parts.append(_sgr(38, bottom, truecolor))", False),
    ("the two pixel rows of a cell are swapped", "termvid/blocks.py",
     "        top_base = (cell_row * 2) * stride\n"
     "        bottom_base = (cell_row * 2 + 1) * stride\n"
     "        fg = None",
     "        top_base = (cell_row * 2 + 1) * stride\n"
     "        bottom_base = (cell_row * 2) * stride\n"
     "        fg = None", False),
    ("the lower half block is used, so the halves mean the opposite", "termvid/blocks.py",
     'UPPER_HALF = "▀"', 'UPPER_HALF = "▄"', False),
    ("one cell holds one pixel, the thing this package exists not to do",
     "termvid/blocks.py",
     "            bottom = pixels[bottom_base + offset:bottom_base + offset + 3]",
     "            bottom = pixels[top_base + offset:top_base + offset + 3]", False),
    ("the monochrome characters are in the wrong order", "termvid/blocks.py",
     "MONO_CHARS = (BLANK, LOWER_HALF, UPPER_HALF, FULL_BLOCK)",
     "MONO_CHARS = (BLANK, UPPER_HALF, LOWER_HALF, FULL_BLOCK)", False),

    # ---------------------------------------------------------------- escape sequences
    ("redundant colour sequences are emitted for every cell", "termvid/blocks.py",
     "            if top != fg:", "            if True:", False),
    ("rows no longer reset, so a wide background bleeds to the edge", "termvid/blocks.py",
     "        out.append(RESET)\n        if cell_row != height // 2 - 1:",
     "        if cell_row != height // 2 - 1:", False),

    # ---------------------------------------------------------------- colour
    ("luma weights every channel the same", "termvid/color.py",
     "LUMA_R, LUMA_G, LUMA_B = 299, 587, 114",
     "LUMA_R, LUMA_G, LUMA_B = 333, 333, 334", False),
    ("the 256 colour cube is assumed to be evenly spaced", "termvid/color.py",
     "CUBE_LEVELS = (0, 95, 135, 175, 215, 255)",
     "CUBE_LEVELS = (0, 51, 102, 153, 204, 255)", False),
    ("the grey ramp is never searched", "termvid/color.py",
     "    for step in {int(raw), int(raw) + 1}:", "    for step in ():", False),
    ("only the grey step below the mean is considered", "termvid/color.py",
     "    for step in {int(raw), int(raw) + 1}:", "    for step in {int(raw)}:", False),
    ("theme dependent indices below 16 are emitted", "termvid/color.py",
     "CUBE_FIRST = 16", "CUBE_FIRST = 0", False),

    # ---------------------------------------------------------------- aspect ratio
    ("a cell is assumed to hold one pixel when fitting", "termvid/fit.py",
     "    max_h = rows * 2", "    max_h = rows", False),
    ("the cell aspect ratio is ignored, which is the naive fit", "termvid/fit.py",
     "    ratio = pixel_aspect(cell_aspect)\n\n    max_h",
     "    ratio = 1.0\n\n    max_h", False),
    ("the fitted height is allowed to be odd, so a cell row is half empty",
     "termvid/fit.py",
     "    return value - (value % 2)", "    return value", False),

    # ---------------------------------------------------------------- pacing, the point
    ("the next frame comes from a counter instead of the clock", "termvid/pace.py",
     "            target = int(now * self.fps)\n            if target < next_index:",
     "            target = next_index\n            if target < next_index:", False),
    ("an early frame is shown immediately instead of waiting its turn", "termvid/pace.py",
     "                self.sleep(next_index * self.interval - now)",
     "                self.sleep(0.0)", False),
    ("dropped frames are not accounted for, so the counter falls behind",
     "termvid/pace.py",
     "            next_index = index + 1", "            next_index = next_index + 1", False),
    ("drift is measured against the frame counter rather than the frame shown",
     "termvid/pace.py",
     "            frame = Presented(index, index - next_index, due, now, now - due)",
     "            frame = Presented(index, index - next_index, due, now,\n"
     "                              now - next_index * self.interval)", False),
    ("the pacer rounds up, so it shows a frame before it is due", "termvid/pace.py",
     "            target = int(now * self.fps)\n            if target < next_index:",
     "            target = int(now * self.fps) + 1\n            if target < next_index:",
     False),
    ("the drifting control is quietly given the wall clock too", "termvid/pace.py",
     "        for index in range(self.count):\n            if index:\n"
     "                self.sleep(self.interval)",
     "        for index in range(self.count):\n            if index:\n"
     "                self.sleep(max(0.0, index * self.interval - (self.clock() - start)))",
     False),

    # ---------------------------------------------------------------- player
    ("the frame before the one due is shown", "termvid/player.py",
     "        while self._next <= index:", "        while self._next < index:", False),
    ("dropped frames are rendered after all, which is where the time goes",
     "termvid/player.py",
     "            pixels = source.at(presented.index)",
     "            pixels = None\n            for step in range(presented.dropped + 1):\n"
     "                pixels = source.at(presented.index - presented.dropped + step)",
     False),

    # ---------------------------------------------------------------- capability detection
    ("an unknown terminal is assumed to do 256 colour", "termvid/caps.py",
     '    if "256color" in lowered:', "    if True:", False),
    ("NO_COLOR is ignored", "termvid/caps.py",
     '    if "NO_COLOR" in env:', "    if False:", False),
    ("Terminal.app is given 24 bit colour it does not have", "termvid/caps.py",
     "    if program in PROGRAMS_256:", "    if False:", False),
    ("terminfo reporting 8 colours is treated as good enough", "termvid/caps.py",
     "        if terminfo_colors >= 8:", "        if False:", False),
    ("degrading can also promote, so a request is never clamped", "termvid/caps.py",
     "    if DEPTH_ORDER.index(requested) <= DEPTH_ORDER.index(available):",
     "    if True:", False),

    # ---------------------------------------------------------------- resampling
    ("resampling samples at pixel corners rather than centres", "termvid/sample.py",
     "    return [min(src - 1, int((i + 0.5) * src / dst)) for i in range(dst)]",
     "    return [min(src - 1, int(i * src / dst)) for i in range(dst)]", False),

    # ---------------------------------------------------------------- dormant guards
    # Nothing measured trips these, so the fingerprint must NOT move and the suite must
    # fail anyway. A guard whose removal changes the output was never dormant.
    ("the odd frame height refusal is disarmed", "termvid/blocks.py",
     "    if height % 2:", "    if False:", True),
    ("the wrong sized buffer refusal is disarmed", "termvid/blocks.py",
     "    if len(pixels) != width * height * 3:", "    if False:", True),
    ("the unknown colour depth refusal is disarmed", "termvid/blocks.py",
     '    raise ValueError(f"unknown colour depth {depth!r}")', "    return \"\"", True),
    ("the zero sized frame refusal is disarmed", "termvid/blocks.py",
     "    if width <= 0 or height <= 0:", "    if False:", True),
    ("the theme colour refusal is disarmed", "termvid/color.py",
     "    if not CUBE_FIRST <= index <= 255:", "    if False:", True),
    ("the non-PPM refusal is disarmed", "termvid/ppm.py",
     '    if magic != b"P6":', "    if False:", True),
    ("the truncated raster refusal is disarmed", "termvid/ppm.py",
     "    if len(data) != width * height * 3:", "    if False:", True),
    ("the nonsense frame rate refusal is disarmed", "termvid/pace.py",
     "        if fps <= 0:\n            raise ValueError(f\"fps must be positive, got {fps}\")\n"
     "        if count < 0:", "        if False:\n            raise ValueError(f\"fps must be "
     "positive, got {fps}\")\n        if count < 0:", True),
    ("the empty terminal refusal is disarmed", "termvid/fit.py",
     "    if cols <= 0 or rows <= 0:", "    if False:", True),
    ("the seek backwards refusal is disarmed", "termvid/player.py",
     "        if index < self._next - 1:", "        if False:", True),
    ("the unknown depth refusal in degrade is disarmed", "termvid/caps.py",
     "    if requested not in DEPTH_ORDER:", "    if False:", True),
    ("the wrong sized resample buffer refusal is disarmed", "termvid/sample.py",
     "    if len(pixels) != src_w * src_h * 3:", "    if False:", True),
]


def copy_tree(destination: str) -> None:
    os.makedirs(destination, exist_ok=True)
    for name in os.listdir(ROOT):
        if name in SKIP:
            continue
        origin = os.path.join(ROOT, name)
        target = os.path.join(destination, name)
        if os.path.isdir(origin):
            shutil.copytree(origin, target, ignore=shutil.ignore_patterns(*SKIP))
        else:
            shutil.copy2(origin, target)


def run(tree: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *args], cwd=tree, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": tree, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def fingerprint(tree: str) -> str | None:
    out = run(tree, ["scripts/measure.py"])
    for line in out.stdout.splitlines():
        if line.startswith("FINGERPRINT "):
            return line.split(" ", 1)[1].strip()
    return None


def tests_pass(tree: str) -> bool:
    return run(tree, ["-m", "unittest", "discover", "-s", "tests"]).returncode == 0


def main() -> int:
    workspace = tempfile.mkdtemp(prefix="termvid-sabotage-")

    baseline_tree = os.path.join(workspace, "baseline")
    copy_tree(baseline_tree)
    baseline = fingerprint(baseline_tree)
    if baseline is None:
        print("FAIL the baseline tree produced no fingerprint at all")
        return 1

    control_tree = os.path.join(workspace, "a-directory-with-quite-another-name")
    copy_tree(control_tree)
    control = fingerprint(control_tree)
    if control != baseline:
        print("FAIL null control: an unmodified copy fingerprinted differently.")
        print(f"     baseline {baseline}\n     control  {control}")
        print("     The measurement tracks the working directory rather than the code, so")
        print("     gate 2 is free for every sabotage below. Not scoring this run.")
        return 1
    print(f"null control: an unmodified copy fingerprints identically ({baseline[:16]})")

    if not tests_pass(baseline_tree):
        print("FAIL the suite does not pass on an unsabotaged tree, so a failure below "
              "would mean nothing")
        return 1
    print("baseline: the suite passes before anything is broken\n")

    caught = 0
    failures: list[str] = []
    for position, (name, relative, find, replace, dormant) in enumerate(SABOTAGES):
        tree = os.path.join(workspace, f"s{position:02d}")
        copy_tree(tree)
        path = os.path.join(tree, relative)
        with open(path, encoding="utf-8") as handle:
            original = handle.read()
        if find not in original:
            failures.append(f"{name}: DID NOT APPLY, the target text is not in {relative}")
            print(f"  gate 1 FAIL  {name}")
            continue
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(original.replace(find, replace, 1))

        moved = fingerprint(tree)
        if dormant:
            if moved != baseline:
                failures.append(
                    f"{name}: expected a dormant guard, but the measured output moved. It "
                    f"was doing something visible, so it is not dormant. Rerun it as a "
                    f"plain attack."
                )
                print(f"  gate 2 FAIL  {name} (a dormant guard changed the output)")
                continue
        else:
            if moved is None:
                failures.append(
                    f"{name}: the tree stopped producing a fingerprint at all, so there is "
                    f"no measurement to compare. A sabotage that crashes clears gate 2 for "
                    f"free and is not scored."
                )
                print(f"  gate 2 FAIL  {name} (no output to compare)")
                continue
            if moved == baseline:
                failures.append(
                    f"{name}: APPLIED but moved nothing measurable. Either the fingerprint "
                    f"cannot see this code, or the inputs never exercise it."
                )
                print(f"  gate 2 FAIL  {name} (output unchanged)")
                continue

        if tests_pass(tree):
            failures.append(f"{name}: NOT CAUGHT, the suite passed on a broken tree")
            print(f"  gate 3 FAIL  {name}")
            continue

        caught += 1
        print(f"  caught       {name} ({'dormant guard' if dormant else 'output moved'})")

    print()
    total = len(SABOTAGES)
    dormant_count = sum(1 for s in SABOTAGES if s[4])
    print(f"{caught} of {total} sabotages caught "
          f"({dormant_count} of them scored as dormant code)")
    for message in failures:
        print(f"  FAIL {message}")
    if failures:
        print("SABOTAGE SUITE FAILED")
        return 1
    print("SABOTAGE SUITE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
