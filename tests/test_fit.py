"""Aspect ratio: terminal cells are not square, so a naive fit distorts."""

from __future__ import annotations

import unittest

from termvid import fit


class PixelAspect(unittest.TestCase):
    def test_two_pixels_in_a_two_to_one_cell_are_square(self):
        self.assertAlmostEqual(fit.pixel_aspect(2.0), 1.0)

    def test_a_narrower_cell_gives_shorter_pixels(self):
        self.assertAlmostEqual(fit.pixel_aspect(1.8), 0.9)

    def test_a_nonsense_cell_is_refused(self):
        with self.assertRaises(ValueError):
            fit.pixel_aspect(0)


class Fitting(unittest.TestCase):
    def test_a_four_by_three_source_in_a_standard_terminal(self):
        # 80 wide would want 60 pixel rows, and 24 cells only hold 48, so it clamps on
        # height and gives back the width: 48 rows at 4:3 is 64 columns.
        self.assertEqual(fit.fit(640, 480, 80, 24), (64, 48))

    def test_height_is_clamped_to_the_cells_available(self):
        width, height = fit.fit(640, 480, 200, 24)
        self.assertLessEqual(height, 48)
        self.assertLessEqual(width, 200)
        self.assertLess(fit.error(640, 480, width, height), 0.03)

    def test_height_is_always_even(self):
        """An odd height leaves half a cell row undrawn, and the renderer refuses one.

        This sweeps densely on purpose. A sparser sweep passed while `fit` was returning
        odd heights for thousands of small grids, which the sabotage suite found.
        """
        sources = ((640, 480), (1920, 1080), (100, 400), (16, 9), (37, 53), (11, 7))
        odd = []
        for src_w, src_h in sources:
            for cols in range(3, 90):
                for rows in range(2, 40):
                    width, height = fit.fit(src_w, src_h, cols, rows)
                    if height % 2 or height > rows * 2 or width > cols or width < 1:
                        odd.append((src_w, src_h, cols, rows, width, height))
        self.assertEqual(odd[:5], [], f"{len(odd)} grids do not fit or are odd")

    def test_every_fitted_grid_can_actually_be_rendered(self):
        from termvid import blocks
        for cols, rows in ((4, 2), (7, 3), (13, 5), (80, 24), (3, 2)):
            width, height = fit.fit(640, 480, cols, rows)
            blocks.render(bytes(width * height * 3), width, height, "mono")

    def test_the_shape_is_preserved(self):
        for src in ((640, 480), (1920, 1080), (100, 400), (1, 1)):
            width, height = fit.fit(src[0], src[1], 100, 40)
            self.assertLess(fit.error(src[0], src[1], width, height), 0.06, src)

    def test_ignoring_the_cell_ratio_would_distort_by_half(self):
        # The naive fit: pixel grid equals the cell grid, one pixel per cell.
        src_w, src_h = 640, 480
        naive_error = fit.error(src_w, src_h, 80, 24, 2.0)
        good_w, good_h = fit.fit(src_w, src_h, 80, 24)
        self.assertGreater(naive_error, 1.0)
        self.assertLess(fit.error(src_w, src_h, good_w, good_h), 0.06)

    def test_a_different_cell_ratio_changes_the_fit(self):
        square_cells = fit.fit(640, 480, 80, 40, cell_aspect=1.0)
        tall_cells = fit.fit(640, 480, 80, 40, cell_aspect=2.4)
        self.assertNotEqual(square_cells, tall_cells)
        self.assertLess(fit.error(640, 480, *square_cells, cell_aspect=1.0), 0.06)
        self.assertLess(fit.error(640, 480, *tall_cells, cell_aspect=2.4), 0.06)

    def test_a_tall_source_uses_the_full_height_and_less_width(self):
        width, height = fit.fit(100, 400, 80, 24)
        self.assertEqual(height, 48)
        self.assertLess(width, 20)

    def test_nonsense_is_refused(self):
        with self.assertRaises(ValueError):
            fit.fit(0, 10, 80, 24)
        with self.assertRaises(ValueError):
            fit.fit(10, 10, 0, 24)
        with self.assertRaises(ValueError):
            fit.fit(10, 10, 80, 0)


if __name__ == "__main__":
    unittest.main()
