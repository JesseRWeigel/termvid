"""Colour conversion, resampling, PPM, and the player end to end."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest

from termvid import blocks, color, pace, player, ppm, sample, source

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Colour(unittest.TestCase):
    def test_luma_weights_are_rec_601(self):
        self.assertEqual(color.luma(255, 255, 255), 255)
        self.assertEqual(color.luma(0, 0, 0), 0)
        self.assertEqual(color.luma(255, 0, 0), 76)
        self.assertEqual(color.luma(0, 255, 0), 149)
        self.assertEqual(color.luma(0, 0, 255), 29)

    def test_the_theme_dependent_first_sixteen_are_never_produced(self):
        for r in range(0, 256, 17):
            for g in range(0, 256, 51):
                for b in range(0, 256, 85):
                    self.assertGreaterEqual(color.to_256(r, g, b), 16, (r, g, b))

    def test_the_palette_table_matches_xterm(self):
        self.assertEqual(color.palette_256(16), (0, 0, 0))
        self.assertEqual(color.palette_256(231), (255, 255, 255))
        self.assertEqual(color.palette_256(232), (8, 8, 8))
        self.assertEqual(color.palette_256(255), (238, 238, 238))
        self.assertEqual(color.palette_256(196), (255, 0, 0))
        self.assertEqual(color.palette_256(21), (0, 0, 255))

    def test_asking_for_a_theme_colour_is_refused(self):
        for index in (0, 15, 256, -1):
            with self.assertRaises(ValueError):
                color.palette_256(index)

    def test_the_grey_ramp_beats_the_cube_on_near_greys(self):
        # 100,100,100 is 5 away from grey 232+9=(98) and 35 from the nearest cube level.
        index = color.to_256(100, 100, 100)
        self.assertGreaterEqual(index, 232)

    def test_quantisation_finds_the_true_nearest_in_the_fixed_palette(self):
        """Brute force every fixed index and require the fast path to match its distance.

        Not the same index: the cube and the grey ramp both contain (0,0,0)-ish entries
        and ties are allowed. The distance is what must be optimal.
        """
        table = [(index, color.palette_256(index)) for index in range(16, 256)]
        probes = [(r, g, b)
                  for r in range(0, 256, 23)
                  for g in range(0, 256, 29)
                  for b in range(0, 256, 37)]
        # Greys as well, every single level. The grey ramp is a separate search and a
        # sweep that never lands on r == g == b would never exercise it.
        probes += [(v, v, v) for v in range(256)]
        for r, g, b in probes:
            best = min(
                (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
                for _, (cr, cg, cb) in table
            )
            qr, qg, qb = color.palette_256(color.to_256(r, g, b))
            got = (r - qr) ** 2 + (g - qg) ** 2 + (b - qb) ** 2
            self.assertEqual(got, best, (r, g, b))

    def test_the_bit_threshold_is_inclusive(self):
        self.assertEqual(color.to_bit(128, 128, 128, 128), 1)
        self.assertEqual(color.to_bit(127, 127, 127, 128), 0)


class Resampling(unittest.TestCase):
    def test_identity(self):
        pixels = source.synthetic_frame(0, 8, 6)
        self.assertEqual(sample.scale_nearest(pixels, 8, 6, 8, 6), pixels)

    def test_sampling_is_at_pixel_centres(self):
        # Halving 4 to 2 samples at 1 and 3, the centres of each half, not at 0 and 2.
        self.assertEqual(sample.scale_map(4, 2), [1, 3])
        self.assertEqual(sample.scale_map(2, 4), [0, 0, 1, 1])
        self.assertEqual(sample.scale_map(3, 3), [0, 1, 2])
        self.assertEqual(sample.scale_map(5, 1), [2])

    def test_an_upscale_repeats_pixels_rather_than_blending_them(self):
        pixels = source.synthetic_frame(0, 4, 4)
        big = sample.scale_nearest(pixels, 4, 4, 8, 8)
        self.assertEqual(len(big), 8 * 8 * 3)
        self.assertEqual(tuple(big[0:3]), (255, 0, 0))
        self.assertEqual(tuple(big[3:6]), (255, 0, 0))
        self.assertEqual(set(bytes(big)), set(bytes(pixels)))

    def test_a_downscale_keeps_the_frame_size_and_loses_no_shape(self):
        pixels = source.synthetic_frame(0, 16, 16)
        small = sample.scale_nearest(pixels, 16, 16, 8, 8)
        self.assertEqual(len(small), 8 * 8 * 3)
        self.assertGreater(len(set(small)), 8)

    def test_a_wrong_sized_buffer_is_refused(self):
        with self.assertRaises(ValueError):
            sample.scale_nearest(bytes(10), 4, 4, 2, 2)


class Ppm(unittest.TestCase):
    def test_round_trip(self):
        pixels = source.synthetic_frame(3, 5, 4)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.ppm")
            ppm.write(path, 5, 4, pixels)
            self.assertEqual(ppm.read(path), (5, 4, pixels))

    def test_comments_in_the_header_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "c.ppm")
            with open(path, "wb") as handle:
                handle.write(b"P6\n# made by hand\n2 1\n255\n" + bytes([1, 2, 3, 4, 5, 6]))
            self.assertEqual(ppm.read(path), (2, 1, bytes([1, 2, 3, 4, 5, 6])))

    def test_a_text_ppm_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p3.ppm")
            with open(path, "wb") as handle:
                handle.write(b"P3\n1 1\n255\n0 0 0\n")
            with self.assertRaises(ValueError):
                ppm.read(path)

    def test_a_truncated_raster_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "short.ppm")
            with open(path, "wb") as handle:
                handle.write(b"P6\n4 4\n255\n" + bytes(10))
            with self.assertRaises(ValueError):
                ppm.read(path)


class Player(unittest.TestCase):
    def test_a_slow_renderer_drops_frames_and_holds_sync(self):
        fps, count, width, height = 16.0, 48, 12, 8
        clock = pace.FakeClock()
        stream = io.StringIO()

        class Slow:
            """Charges the clock three frame intervals for every frame written."""

            def __init__(self, clock):
                self.clock = clock

            def write(self, text):
                self.clock.advance(3 / fps)
                stream.write(text)

            def flush(self):
                pass

        log = []
        summary = player.play(
            source.synthetic_frames(count, width, height), count, fps, width, height,
            "truecolor", Slow(clock), clock=clock, sleep=clock.sleep, log=log,
        )
        self.assertGreater(summary.dropped, count * 0.5)
        self.assertLess(summary.max_drift, 1 / fps)
        self.assertEqual(summary.decoded, summary.last_index + 1)
        self.assertEqual(summary.discarded, summary.dropped)
        for frame in log:
            self.assertEqual(frame.index, int(frame.at * fps))

    def test_dropping_discards_decoded_frames_rather_than_rendering_them(self):
        frames = player.SequentialFrames(iter(range(10)))
        self.assertEqual(frames.at(0), 0)
        self.assertEqual(frames.at(4), 4)
        self.assertEqual(frames.decoded, 5)
        self.assertEqual(frames.discarded, 3)
        self.assertIsNone(frames.at(20))
        self.assertTrue(frames.exhausted)

    def test_it_cannot_go_backwards(self):
        frames = player.SequentialFrames(iter(range(10)))
        frames.at(5)
        with self.assertRaises(ValueError):
            frames.at(1)

    def test_the_stream_ends_with_the_cursor_restored(self):
        stream = io.StringIO()
        clock = pace.FakeClock()
        player.play(source.synthetic_frames(4, 6, 4), 4, 8.0, 6, 4, "mono", stream,
                    clock=clock, sleep=clock.sleep)
        text = stream.getvalue()
        self.assertTrue(text.startswith(blocks.HIDE_CURSOR))
        self.assertTrue(text.rstrip("\n").endswith(blocks.SHOW_CURSOR))
        self.assertEqual(text.count(blocks.HOME), 4)

    def test_a_short_source_stops_cleanly(self):
        stream = io.StringIO()
        clock = pace.FakeClock()
        summary = player.play(source.synthetic_frames(3, 6, 4), 10, 8.0, 6, 4, "mono",
                              stream, clock=clock, sleep=clock.sleep)
        self.assertEqual(summary.presented, 3)


class Ffmpeg(unittest.TestCase):
    """The real decoder. A missing ffmpeg is a failure here, never a skip."""

    def test_ffmpeg_is_installed(self):
        self.assertIsNotNone(
            source.ffmpeg_path(),
            "ffmpeg is not on PATH. Install it with `apt install ffmpeg`. Without it the "
            "video path is untested and only the synthetic frame path above ran.",
        )
        self.assertIsNotNone(source.ffprobe_path(), "ffprobe is not on PATH")

    def test_a_generated_video_decodes_to_frames_of_the_size_asked_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.mp4")
            source.make_test_video(path, seconds=0.4, fps=25, width=160, height=120)
            info = source.probe(path)
            self.assertEqual((info.width, info.height), (160, 120))
            self.assertAlmostEqual(info.fps, 25.0, places=3)
            frames = list(source.decode(path, 40, 24))
            self.assertGreaterEqual(len(frames), 8)
            self.assertTrue(all(len(f) == 40 * 24 * 3 for f in frames))
            # testsrc is not a blank screen, and a decoder that silently produced black
            # would pass every structural check above.
            self.assertGreater(len(set(frames[0])), 8)

    def test_the_cli_plays_a_real_video_and_reports_its_pacing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.mp4")
            source.make_test_video(path, seconds=0.4, fps=25, width=160, height=120)
            out = subprocess.run(
                [sys.executable, "-m", "termvid", "play", path, "--cols", "40",
                 "--rows", "12", "--color", "truecolor", "--plain"],
                capture_output=True, text=True, cwd=ROOT,
                env={**os.environ, "PYTHONPATH": ROOT},
            )
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("frames presented", out.stderr)
            self.assertIn("\x1b[38;2;", out.stdout)
            self.assertGreater(out.stdout.count(blocks.UPPER_HALF), 40 * 12 * 5)


if __name__ == "__main__":
    unittest.main()
