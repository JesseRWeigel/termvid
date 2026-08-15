"""The deliverable test: pacing that drops rather than drifts.

Everything here runs against a synthetic clock, so the schedule is exact and the same on
any machine. One test at the end uses the real clock with loose bounds, because a
guarantee that only holds against a clock we control is a guarantee about the test.
"""

from __future__ import annotations

import time
import unittest

from termvid import pace


class WallClockPacing(unittest.TestCase):
    fps = 16.0
    interval = 1.0 / 16.0
    count = 64

    def test_a_renderer_three_times_too_slow_keeps_up_by_dropping(self):
        cost = 3 * self.interval
        frames, summary = pace.simulate("wallclock", self.fps, self.count, cost)

        # The index is chosen by wall clock, so it is the floor of elapsed time in frames.
        for frame in frames:
            self.assertEqual(frame.index, int(frame.at * self.fps), frame)

        # Drift is bounded by one frame interval, by construction, for every frame.
        for frame in frames:
            self.assertGreaterEqual(frame.drift, 0.0, frame)
            self.assertLess(frame.drift, self.interval, frame)

        # Playback took about as long as the video is, not three times as long.
        nominal = summary.last_index * self.interval
        self.assertLess(abs(summary.elapsed - nominal), self.interval)

        # It paid for the slow renderer in dropped frames.
        self.assertGreater(summary.dropped, self.count * 0.6)
        self.assertEqual(summary.presented + summary.dropped, summary.last_index + 1)

    def test_drift_stays_bounded_under_a_jittery_renderer(self):
        # A cost that is not a multiple of the frame interval, so drift is real and small
        # rather than exactly zero. This is the case a clean multiple would hide.
        def cost(index):
            return (0.0131 + 0.0417 * ((index * 7) % 5)) % 0.19

        frames, summary = pace.simulate("wallclock", self.fps, self.count, cost)
        self.assertLess(summary.max_drift, self.interval)
        self.assertGreater(summary.max_drift, 0.0)
        for frame in frames:
            self.assertEqual(frame.index, int(frame.at * self.fps), frame)

    def test_a_fast_renderer_does_not_run_ahead(self):
        frames, summary = pace.simulate("wallclock", self.fps, self.count, 0.0)
        self.assertEqual(summary.dropped, 0)
        self.assertEqual(summary.presented, self.count)
        self.assertEqual([f.index for f in frames], list(range(self.count)))
        # It slept instead of racing: elapsed matches the nominal duration.
        self.assertAlmostEqual(summary.elapsed, (self.count - 1) * self.interval, places=9)

    def test_the_fixed_interval_pacer_drifts_without_limit(self):
        """The naive pacer, kept as a control. A bound nothing violates is not a bound."""
        cost = 3 * self.interval
        frames, summary = pace.simulate("fixed", self.fps, self.count, cost)
        self.assertEqual(summary.dropped, 0)
        self.assertEqual(summary.presented, self.count)
        # Lateness grows linearly with the frame number.
        self.assertGreater(summary.max_drift, 100 * self.interval)
        self.assertAlmostEqual(frames[-1].drift, (self.count - 1) * cost, places=6)
        # And playback took four times as long as the video.
        self.assertGreater(summary.elapsed, 3.5 * self.count * self.interval)

    def test_the_two_pacers_disagree_only_because_one_uses_the_clock(self):
        cost = 2 * self.interval
        _, wall = pace.simulate("wallclock", self.fps, self.count, cost)
        _, fixed = pace.simulate("fixed", self.fps, self.count, cost)
        self.assertLess(wall.max_drift, self.interval)
        self.assertGreater(fixed.max_drift, 60 * wall.max_drift + 1.0)

    def test_a_stall_is_absorbed_by_one_big_drop(self):
        def cost(index):
            return 1.0 if index == 0 else 0.0

        frames, summary = pace.simulate("wallclock", self.fps, self.count, cost)
        self.assertEqual(frames[0].index, 0)
        self.assertEqual(frames[1].index, 16)
        self.assertEqual(frames[1].dropped, 15)
        self.assertLess(summary.max_drift, self.interval)

    def test_it_never_shows_a_frame_past_the_end(self):
        def cost(index):
            return 10.0

        frames, summary = pace.simulate("wallclock", self.fps, 8, cost)
        self.assertTrue(all(f.index < 8 for f in frames))
        self.assertEqual(frames[0].index, 0)
        self.assertEqual(len(frames), 1)

    def test_rejects_nonsense(self):
        with self.assertRaises(ValueError):
            pace.WallClockPacer(0, 10)
        with self.assertRaises(ValueError):
            pace.WallClockPacer(-1, 10)
        with self.assertRaises(ValueError):
            pace.WallClockPacer(10, -1)
        clock = pace.FakeClock()
        with self.assertRaises(ValueError):
            clock.advance(-1)


class RealClock(unittest.TestCase):
    def test_the_bound_holds_against_the_real_clock_too(self):
        fps = 50.0
        interval = 1.0 / fps
        count = 25
        cost = 0.03  # 1.5 frame intervals, so it must drop
        started = time.monotonic()
        pacer = pace.WallClockPacer(fps, count)
        seen = []
        for frame in pacer:
            seen.append(frame)
            time.sleep(cost)
        elapsed = time.monotonic() - started

        self.assertLess(pacer.summary.max_drift, 4 * interval)
        self.assertGreater(pacer.summary.dropped, 0)
        # Half a second of video takes about half a second, with slack for a busy machine.
        self.assertLess(elapsed, 1.2)
        self.assertGreater(elapsed, 0.4)


if __name__ == "__main__":
    unittest.main()
