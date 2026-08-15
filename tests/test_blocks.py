"""Two pixels per cell, proved by reading the escape sequences back rather than by looking.

The parser here is small and deliberately separate from the renderer. It is not the
independent checker (`scripts/check_independent.py` is, and it imports nothing from the
package), but it does mean these tests assert on decoded pixels rather than on a string
somebody eyeballed once.
"""

from __future__ import annotations

import re
import unittest

from termvid import blocks
from termvid.color import palette_256, to_256, to_bit

SGR = re.compile(r"\x1b\[([0-9;]*)m")


def decode(text: str):
    """Parse rendered colour output back into a grid of (r, g, b) pixels."""
    rows = []
    for line in text.split("\n"):
        fg = bg = None
        top, bottom = [], []
        position = 0
        while position < len(line):
            if line[position] == "\x1b":
                match = SGR.match(line, position)
                if match is None:
                    raise AssertionError(f"unparsed escape at {position}: {line[position:]!r}")
                params = [p for p in match.group(1).split(";") if p != ""]
                if not params:
                    fg = bg = None
                index = 0
                while index < len(params):
                    layer = params[index]
                    if layer in ("38", "48"):
                        kind = params[index + 1]
                        if kind == "2":
                            color = tuple(int(v) for v in params[index + 2:index + 5])
                            index += 5
                        elif kind == "5":
                            color = palette_256(int(params[index + 2]))
                            index += 3
                        else:
                            raise AssertionError(f"unknown colour kind {kind}")
                        if layer == "38":
                            fg = color
                        else:
                            bg = color
                    elif layer == "0":
                        fg = bg = None
                        index += 1
                    else:
                        raise AssertionError(f"unexpected SGR parameter {layer}")
                position = match.end()
                continue
            character = line[position]
            position += 1
            if character != blocks.UPPER_HALF:
                raise AssertionError(f"unexpected character {character!r}")
            top.append(fg)
            bottom.append(bg)
        if top:
            rows.append(top)
            rows.append(bottom)
    return rows


def checkerboard(width, height):
    out = bytearray()
    for y in range(height):
        for x in range(width):
            out += bytes(((x * 37 + 3) % 256, (y * 61 + 11) % 256, (x * y * 13 + 7) % 256))
    return bytes(out)


class HalfBlockMapping(unittest.TestCase):
    def test_the_upper_half_block_is_the_character(self):
        self.assertEqual(blocks.UPPER_HALF, "▀")

    def test_every_pixel_survives_the_round_trip_in_truecolor(self):
        width, height = 7, 6
        pixels = checkerboard(width, height)
        grid = decode(blocks.render(pixels, width, height, "truecolor"))
        self.assertEqual(len(grid), height)
        for y in range(height):
            self.assertEqual(len(grid[y]), width)
            for x in range(width):
                offset = (y * width + x) * 3
                self.assertEqual(grid[y][x], tuple(pixels[offset:offset + 3]), (x, y))

    def test_the_top_pixel_is_the_foreground_and_the_bottom_is_the_background(self):
        # Two rows, one red then one blue. Getting this backwards is invisible on a
        # symmetric pattern and wrong on every real frame.
        pixels = bytes([255, 0, 0] * 3 + [0, 0, 255] * 3)
        text = blocks.render(pixels, 3, 2, "truecolor")
        self.assertIn("38;2;255;0;0", text)
        self.assertIn("48;2;0;0;255", text)
        self.assertNotIn("48;2;255;0;0", text)
        self.assertNotIn("38;2;0;0;255", text)

    def test_a_swapped_render_is_caught_by_this_decoder(self):
        """Control. If swapping fg and bg still decoded correctly, the test above is empty."""
        width, height = 7, 6
        pixels = checkerboard(width, height)
        text = blocks.render(pixels, width, height, "truecolor")
        swapped = text.replace("38;2;", "\x00").replace("48;2;", "38;2;").replace("\x00", "48;2;")
        grid = decode(swapped)
        differences = sum(
            1 for y in range(height) for x in range(width)
            if grid[y][x] != tuple(pixels[(y * width + x) * 3:(y * width + x) * 3 + 3])
        )
        self.assertGreater(differences, width * height // 2)

    def test_rows_arrive_in_order(self):
        # Each row a distinct grey, so a flipped or rotated frame is obvious.
        width, height = 4, 8
        pixels = bytearray()
        for y in range(height):
            pixels += bytes([y * 30, y * 30, y * 30]) * width
        grid = decode(blocks.render(bytes(pixels), width, height, "truecolor"))
        self.assertEqual([row[0][0] for row in grid], [y * 30 for y in range(height)])

    def test_cell_rows_are_half_the_pixel_rows(self):
        text = blocks.render(checkerboard(10, 8), 10, 8, "truecolor")
        self.assertEqual(len(text.split("\n")), 4)


class Elision(unittest.TestCase):
    def test_a_flat_frame_costs_one_sequence_per_row_plus_a_reset(self):
        width, height = 40, 4
        pixels = bytes([12, 34, 56]) * (width * height)
        text = blocks.render(pixels, width, height, "truecolor")
        # Two cell rows. Each needs one colour sequence and one reset.
        self.assertEqual(blocks.sgr_count(text), 4)
        self.assertEqual(text.count(blocks.UPPER_HALF), width * height // 2)

    def test_elision_does_not_change_the_pixels(self):
        width, height = 20, 6
        pixels = bytearray()
        for y in range(height):
            for x in range(width):
                pixels += bytes([(x // 5) * 60, y * 40, 128])
        pixels = bytes(pixels)
        grid = decode(blocks.render(pixels, width, height, "truecolor"))
        for y in range(height):
            for x in range(width):
                offset = (y * width + x) * 3
                self.assertEqual(grid[y][x], tuple(pixels[offset:offset + 3]))

    def test_every_row_ends_reset_so_the_background_cannot_bleed(self):
        text = blocks.render(checkerboard(6, 4), 6, 4, "truecolor")
        for line in text.split("\n"):
            self.assertTrue(line.endswith(blocks.RESET), line[-8:])


class Ansi256(unittest.TestCase):
    def test_each_pixel_decodes_to_its_own_quantisation(self):
        width, height = 9, 6
        pixels = checkerboard(width, height)
        grid = decode(blocks.render(pixels, width, height, "256"))
        for y in range(height):
            for x in range(width):
                offset = (y * width + x) * 3
                r, g, b = pixels[offset:offset + 3]
                self.assertEqual(grid[y][x], palette_256(to_256(r, g, b)), (x, y))

    def test_exact_cube_colours_land_exactly(self):
        for value in (0, 95, 135, 175, 215, 255):
            index = to_256(value, value, value)
            self.assertEqual(palette_256(index), (value, value, value), value)

    def test_no_theme_dependent_index_is_ever_emitted(self):
        text = blocks.render(checkerboard(24, 8), 24, 8, "256")
        indices = [int(m) for m in re.findall(r"[34]8;5;(\d+)", text)]
        self.assertTrue(indices)
        self.assertTrue(all(index >= 16 for index in indices), min(indices))


class Monochrome(unittest.TestCase):
    def test_four_characters_carry_two_pixels(self):
        dark, light = [0, 0, 0], [255, 255, 255]
        # Top row: dark, light, dark, light. Bottom row: dark, dark, light, light.
        pixels = bytes(dark + light + dark + light + dark + dark + light + light)
        text = blocks.render(pixels, 4, 2, "mono")
        self.assertEqual(text, " ▀▄█")

    def test_no_escape_sequences_at_all(self):
        text = blocks.render(checkerboard(20, 10), 20, 10, "mono")
        self.assertNotIn("\x1b", text)
        self.assertEqual(len(text.split("\n")), 5)

    def test_the_threshold_is_the_luma_of_the_pixel(self):
        # Pure green is bright by Rec. 601, pure blue is not.
        self.assertEqual(to_bit(0, 255, 0), 1)
        self.assertEqual(to_bit(0, 0, 255), 0)
        self.assertEqual(blocks.render(bytes([0, 255, 0, 0, 0, 255]), 1, 2, "mono"), "▀")


class Refusals(unittest.TestCase):
    def test_an_odd_height_is_refused(self):
        with self.assertRaises(ValueError):
            blocks.render(bytes(9), 3, 1, "truecolor")

    def test_a_short_buffer_is_refused(self):
        with self.assertRaises(ValueError):
            blocks.render(bytes(10), 4, 2, "truecolor")

    def test_a_zero_sized_frame_is_refused(self):
        with self.assertRaises(ValueError):
            blocks.render(b"", 0, 2, "truecolor")

    def test_an_unknown_depth_is_refused(self):
        with self.assertRaises(ValueError):
            blocks.render(bytes(24), 4, 2, "16colour")


if __name__ == "__main__":
    unittest.main()
