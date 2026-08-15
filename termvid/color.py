"""Colour conversion: 24 bit RGB down to the xterm 256 cube, and down to one bit.

Two assumptions are stated here rather than buried.

Indices 0 to 15 of the 256 colour palette are never emitted. Those sixteen are whatever
the user's theme says they are, so a frame that used them would be a different picture in
every terminal. Only the 6x6x6 cube (16 to 231) and the 24 step grey ramp (232 to 255)
have fixed RGB values, so those are the only ones this quantiser can return.

Monochrome uses Rec. 601 luma, 0.299 R + 0.587 G + 0.114 B, computed in integers as
(299 R + 587 G + 114 B) // 1000. Rec. 709 would weight green higher. The choice matters
because it decides which pixels survive the one bit threshold, so it is written down and
the independent checker recomputes it from this definition.
"""

from __future__ import annotations

# The 6x6x6 cube does not use even steps. The first step is 95 and the rest are 40 apart,
# which is xterm's actual table and not a linear ramp.
CUBE_LEVELS = (0, 95, 135, 175, 215, 255)
GREY_START = 8
GREY_STEP = 10
GREY_COUNT = 24

CUBE_FIRST = 16
GREY_FIRST = 232

LUMA_R, LUMA_G, LUMA_B = 299, 587, 114


def luma(r: int, g: int, b: int) -> int:
    """Rec. 601 luma in 0..255."""
    return (LUMA_R * r + LUMA_G * g + LUMA_B * b) // 1000


def _nearest_level(value: int) -> int:
    best, best_distance = 0, 1 << 30
    for index, level in enumerate(CUBE_LEVELS):
        distance = (value - level) ** 2
        if distance < best_distance:
            best, best_distance = index, distance
    return best


def palette_256(index: int) -> tuple[int, int, int]:
    """The RGB a terminal shows for a 256 colour index, for the fixed part of the palette."""
    if not CUBE_FIRST <= index <= 255:
        raise ValueError(
            f"index {index} is outside the fixed part of the palette; 0 to 15 are theme "
            f"dependent and this module never emits them"
        )
    if index < GREY_FIRST:
        offset = index - CUBE_FIRST
        return (
            CUBE_LEVELS[offset // 36],
            CUBE_LEVELS[(offset // 6) % 6],
            CUBE_LEVELS[offset % 6],
        )
    level = GREY_START + GREY_STEP * (index - GREY_FIRST)
    return (level, level, level)


def to_256(r: int, g: int, b: int) -> int:
    """Nearest fixed palette index by squared RGB distance, cube or grey ramp.

    Both halves are searched exactly rather than approximately, which is cheap here and
    was worth doing: the cube is separable so per-channel nearest is optimal, and the grey
    ramp's optimum is the step nearest the mean of the three channels. An earlier version
    picked the grey step by luma, which weights green nine times more than blue and picked
    the wrong step whenever a colour was far from grey. The unit test brute forces all 240
    fixed indices and requires this to match, so the shortcut has to be exactly right.
    """
    cube_index = (
        CUBE_FIRST
        + 36 * _nearest_level(r)
        + 6 * _nearest_level(g)
        + _nearest_level(b)
    )
    cr, cg, cb = palette_256(cube_index)
    best_index = cube_index
    best_distance = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2

    raw = ((r + g + b) / 3.0 - GREY_START) / GREY_STEP
    for step in {int(raw), int(raw) + 1}:
        step = max(0, min(GREY_COUNT - 1, step))
        index = GREY_FIRST + step
        gr, gg, gb = palette_256(index)
        distance = (r - gr) ** 2 + (g - gg) ** 2 + (b - gb) ** 2
        if distance < best_distance:
            best_index, best_distance = index, distance
    return best_index


def to_bit(r: int, g: int, b: int, threshold: int = 128) -> int:
    """One bit: 1 when the pixel is at least as bright as the threshold."""
    return 1 if luma(r, g, b) >= threshold else 0
