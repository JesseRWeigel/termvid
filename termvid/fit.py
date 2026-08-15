"""Fitting a picture into a grid of cells that are not square.

A terminal cell is roughly twice as tall as it is wide. The exact number depends on the
font and is not queryable in any portable way, so this module takes it as a parameter and
defaults to 2.0, stated rather than assumed silently. Override with --cell-aspect when the
font says otherwise.

With the upper half block, one cell holds two stacked pixels, so each rendered pixel is
cell_aspect / 2 as tall as it is wide. At the default 2.0 that is exactly square, which is
the reason half blocks are worth the trouble: one pixel per cell would stretch everything
to twice its height.

`fit` returns the pixel grid, not the cell grid. Height is always even so it fills whole
cell rows.
"""

from __future__ import annotations


def pixel_aspect(cell_aspect: float = 2.0) -> float:
    """Height over width of one rendered pixel, in units of cell width."""
    if cell_aspect <= 0:
        raise ValueError(f"cell aspect must be positive, got {cell_aspect}")
    return cell_aspect / 2.0


def fit(src_w: int, src_h: int, cols: int, rows: int, cell_aspect: float = 2.0):
    """Largest pixel grid inside cols x rows cells that keeps the source's shape."""
    if src_w <= 0 or src_h <= 0:
        raise ValueError(f"source must have positive size, got {src_w}x{src_h}")
    if cols <= 0 or rows <= 0:
        raise ValueError(f"terminal must have at least one cell, got {cols}x{rows}")
    ratio = pixel_aspect(cell_aspect)

    max_h = rows * 2
    width = cols
    height = _even(round(width * (src_h / src_w) / ratio))
    if height > max_h:
        height = _even(max_h)
        width = max(1, min(cols, round(height * ratio * (src_w / src_h))))
    return width, height


def _even(value: float) -> int:
    value = int(value)
    if value < 2:
        return 2
    return value - (value % 2)


def error(src_w: int, src_h: int, width: int, height: int, cell_aspect: float = 2.0) -> float:
    """Relative aspect error of a fit, 0.0 when the shape is preserved exactly."""
    ratio = pixel_aspect(cell_aspect)
    shown = width / (height * ratio)
    wanted = src_w / src_h
    return abs(shown - wanted) / wanted
