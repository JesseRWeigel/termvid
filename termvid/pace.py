"""Frame pacing that drops rather than drifts.

A player that renders a frame and then sleeps for one frame interval falls behind by the
render cost on every single frame, and the error accumulates without limit. After a minute
at 30 fps with a renderer 20% over budget, it is six seconds late and will never recover.
There is no audio here, so nothing shouts about it, and the failure looks like a video that
is merely slow.

The fix is to choose the next frame from the wall clock rather than from a counter:

    index = floor((now - start) * fps)

Frames between the last one shown and that index are dropped. The guarantee this buys is
exact and is the thing the tests assert. Because `index` is the floor of `now * fps`, the
frame's due time `index / fps` satisfies

    index / fps <= now < (index + 1) / fps

so the presentation drift `now - index / fps` is always in [0, 1/fps), whatever the
renderer costs. Drift is bounded by one frame interval by construction, and the cost of a
slow renderer is paid in dropped frames instead of in lateness.

Both pacers are here on purpose. `FixedIntervalPacer` is the naive one, kept so the tests
can show the drift it produces against the same synthetic clock, because a bound nothing
can violate is not a bound anybody checked.

Clock and sleep are injected. Under a synthetic clock the whole schedule is deterministic,
which is what puts pacing into the fingerprint. Real playback passes time.monotonic and
time.sleep.
"""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Presented:
    """One frame reaching the screen."""

    index: int          # which source frame
    dropped: int        # frames skipped to reach it
    due: float          # when it should have been shown, seconds from start
    at: float           # when it was shown, seconds from start
    drift: float        # at - due, never negative for the wall clock pacer


@dataclass
class Summary:
    presented: int = 0
    dropped: int = 0
    max_drift: float = 0.0
    elapsed: float = 0.0
    last_index: int = -1
    decoded: int = 0
    discarded: int = 0

    def record(self, frame: Presented) -> None:
        self.presented += 1
        self.dropped += frame.dropped
        self.max_drift = max(self.max_drift, abs(frame.drift))
        self.elapsed = frame.at
        self.last_index = frame.index


class WallClockPacer:
    """Selects each frame by wall clock. Late frames are dropped, never queued."""

    name = "wallclock"

    def __init__(self, fps: float, count: int, clock=time.monotonic, sleep=time.sleep):
        if fps <= 0:
            raise ValueError(f"fps must be positive, got {fps}")
        if count < 0:
            raise ValueError(f"frame count cannot be negative, got {count}")
        self.fps = fps
        self.interval = 1.0 / fps
        self.count = count
        self.clock = clock
        self.sleep = sleep
        self.summary = Summary()

    def __iter__(self):
        start = self.clock()
        next_index = 0
        while next_index < self.count:
            now = self.clock() - start
            target = int(now * self.fps)
            if target < next_index:
                # Ahead of schedule. Wait for this frame's turn instead of racing on.
                self.sleep(next_index * self.interval - now)
                now = self.clock() - start
                target = int(now * self.fps)
            index = target if target > next_index else next_index
            if index >= self.count:
                break
            due = index * self.interval
            frame = Presented(index, index - next_index, due, now, now - due)
            self.summary.record(frame)
            yield frame
            next_index = index + 1


class FixedIntervalPacer:
    """The drifting one. Sleeps a fixed interval and never drops. Kept as a control."""

    name = "fixed"

    def __init__(self, fps: float, count: int, clock=time.monotonic, sleep=time.sleep):
        if fps <= 0:
            raise ValueError(f"fps must be positive, got {fps}")
        self.fps = fps
        self.interval = 1.0 / fps
        self.count = count
        self.clock = clock
        self.sleep = sleep
        self.summary = Summary()

    def __iter__(self):
        start = self.clock()
        for index in range(self.count):
            if index:
                self.sleep(self.interval)
            now = self.clock() - start
            due = index * self.interval
            frame = Presented(index, 0, due, now, now - due)
            self.summary.record(frame)
            yield frame


PACERS = {WallClockPacer.name: WallClockPacer, FixedIntervalPacer.name: FixedIntervalPacer}


class FakeClock:
    """A clock that only moves when something says it did. Deterministic by construction."""

    def __init__(self, start: float = 0.0):
        self.now = start
        self.slept = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("time does not run backwards")
        self.now += seconds

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self.now += seconds
            self.slept += seconds


def simulate(pacer_name: str, fps: float, count: int, cost) -> tuple[list[Presented], Summary]:
    """Run a pacer against a synthetic clock with a renderer of a known cost.

    `cost` is seconds per rendered frame, either a number or a callable taking the frame
    index. Nothing real happens; the clock advances by the cost after each frame is handed
    over, which is exactly what a slow renderer does to a real clock.
    """
    cost_of = cost if callable(cost) else (lambda index: cost)
    clock = FakeClock()
    pacer = PACERS[pacer_name](fps, count, clock=clock, sleep=clock.sleep)
    frames = []
    for frame in pacer:
        frames.append(frame)
        clock.advance(cost_of(frame.index))
    return frames, pacer.summary
