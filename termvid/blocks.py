"""Two pixels per character cell, using the upper half block.

U+2580 UPPER HALF BLOCK fills the top half of the cell with the foreground colour and
leaves the bottom half showing the background colour. So one cell carries two pixels:

    row 2*y     -> foreground, SGR 38
    row 2*y + 1 -> background, SGR 48

That doubles vertical resolution against one pixel per cell, and it is the whole reason a
terminal frame looks like a picture rather than like a mosaic. The mapping is easy to get
backwards and impossible to notice by eye on a symmetric test pattern, which is why
`scripts/check_independent.py` parses the escape sequences back into pixels and compares
them against a file it wrote itself.

Redundant SGR sequences are elided. The colour state persists along a row, so a run of
cells with the same pair costs one sequence rather than one per cell. Each row ends with a
reset so a wide background never bleeds to the right edge, and the state is reset with it.

Monochrome emits no escape sequences at all. It picks one of four characters from the two
pixels' luma, which keeps two pixels per cell on a terminal with no colour whatsoever:

    space  both dark        U+2584 lower half   bottom lit
    U+2580 upper half       U+2588 full block   both lit
"""

from __future__ import annotations

from .caps import ANSI256, MONO, TRUECOLOR
from .color import to_256, to_bit

UPPER_HALF = "▀"
LOWER_HALF = "▄"
FULL_BLOCK = "█"
BLANK = " "

# Indexed by (top_bit << 1) | bottom_bit.
MONO_CHARS = (BLANK, LOWER_HALF, UPPER_HALF, FULL_BLOCK)

RESET = "\x1b[m"
HOME = "\x1b[H"
HIDE_CURSOR = "\x1b[?25l"
SHOW_CURSOR = "\x1b[?25h"
CLEAR = "\x1b[2J"


def check_frame(pixels, width: int, height: int) -> None:
    """Refuse a frame that cannot be drawn, rather than drawing a wrong one."""
    if width <= 0 or height <= 0:
        raise ValueError(f"frame must have positive size, got {width}x{height}")
    if height % 2:
        raise ValueError(
            f"frame height must be even because each cell holds two rows, got {height}"
        )
    if len(pixels) != width * height * 3:
        raise ValueError(
            f"frame is {len(pixels)} bytes, expected {width * height * 3} for "
            f"{width}x{height} rgb24"
        )


def render(pixels, width: int, height: int, depth: str, *, threshold: int = 128) -> str:
    """Render one rgb24 frame to a string of terminal output. No trailing newline."""
    check_frame(pixels, width, height)
    if depth == MONO:
        return _render_mono(pixels, width, height, threshold)
    if depth in (TRUECOLOR, ANSI256):
        return _render_color(pixels, width, height, depth)
    raise ValueError(f"unknown colour depth {depth!r}")


def _render_color(pixels, width: int, height: int, depth: str) -> str:
    truecolor = depth == TRUECOLOR
    stride = width * 3
    out: list[str] = []
    for cell_row in range(height // 2):
        top_base = (cell_row * 2) * stride
        bottom_base = (cell_row * 2 + 1) * stride
        fg = None
        bg = None
        for x in range(width):
            offset = x * 3
            top = pixels[top_base + offset:top_base + offset + 3]
            bottom = pixels[bottom_base + offset:bottom_base + offset + 3]
            parts: list[str] = []
            if top != fg:
                parts.append(_sgr(38, top, truecolor))
                fg = top
            if bottom != bg:
                parts.append(_sgr(48, bottom, truecolor))
                bg = bottom
            if parts:
                out.append("\x1b[" + ";".join(parts) + "m")
            out.append(UPPER_HALF)
        out.append(RESET)
        if cell_row != height // 2 - 1:
            out.append("\n")
    return "".join(out)


def _sgr(layer: int, rgb, truecolor: bool) -> str:
    r, g, b = rgb[0], rgb[1], rgb[2]
    if truecolor:
        return f"{layer};2;{r};{g};{b}"
    return f"{layer};5;{to_256(r, g, b)}"


def _render_mono(pixels, width: int, height: int, threshold: int) -> str:
    stride = width * 3
    rows: list[str] = []
    for cell_row in range(height // 2):
        top_base = (cell_row * 2) * stride
        bottom_base = (cell_row * 2 + 1) * stride
        line: list[str] = []
        for x in range(width):
            offset = x * 3
            top = to_bit(
                pixels[top_base + offset],
                pixels[top_base + offset + 1],
                pixels[top_base + offset + 2],
                threshold,
            )
            bottom = to_bit(
                pixels[bottom_base + offset],
                pixels[bottom_base + offset + 1],
                pixels[bottom_base + offset + 2],
                threshold,
            )
            line.append(MONO_CHARS[(top << 1) | bottom])
        rows.append("".join(line))
    return "\n".join(rows)


def sgr_count(text: str) -> int:
    """How many colour sequences a rendered frame contains, for measuring elision."""
    return text.count("\x1b[")
