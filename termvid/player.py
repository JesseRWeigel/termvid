"""Putting it together: a source, a pacer, a renderer, and a stream.

Dropping a frame means reading it and throwing it away. A pipe from ffmpeg cannot be
seeked, and decoding is not the expensive part anyway, so the source is walked forward to
the index the pacer chose and the intermediate frames are discarded without rendering.
That is where the time is saved.
"""

from __future__ import annotations

import time

from . import blocks
from .pace import PACERS, Summary


class SequentialFrames:
    """Forward-only random access over a frame iterator, by discarding what is skipped."""

    def __init__(self, iterator):
        self._iterator = iter(iterator)
        self._next = 0
        self._current = None
        self.decoded = 0
        self.discarded = 0
        self.exhausted = False

    def at(self, index: int):
        if index < self._next - 1:
            raise ValueError(f"cannot go back to frame {index}, already at {self._next - 1}")
        while self._next <= index:
            try:
                frame = next(self._iterator)
            except StopIteration:
                self.exhausted = True
                return None
            self.decoded += 1
            if self._next < index:
                self.discarded += 1
            self._current = frame
            self._next += 1
        return self._current


def play(frames, count: int, fps: float, width: int, height: int, depth: str, stream,
         *, pacer: str = "wallclock", clock=time.monotonic, sleep=time.sleep,
         threshold: int = 128, decorate: bool = True, log: list | None = None) -> Summary:
    """Render frames to `stream`, holding sync by dropping. Returns the pacing summary."""
    source = SequentialFrames(frames)
    engine = PACERS[pacer](fps, count, clock=clock, sleep=sleep)
    # The player keeps its own tally rather than the pacer's. The pacer records a frame
    # when it schedules one, and the last scheduled frame can turn out not to exist when
    # the source runs short, so counting from the pacer overreports by one on every video
    # whose real length disagrees with its declared frame count.
    summary = Summary()
    if decorate:
        stream.write(blocks.HIDE_CURSOR + blocks.CLEAR)
    try:
        for presented in engine:
            pixels = source.at(presented.index)
            if pixels is None:
                break
            text = blocks.render(pixels, width, height, depth, threshold=threshold)
            stream.write(blocks.HOME + text if decorate else text)
            if not decorate:
                stream.write("\n")
            flush = getattr(stream, "flush", None)
            if flush is not None:
                flush()
            summary.record(presented)
            if log is not None:
                log.append(presented)
    finally:
        if decorate:
            stream.write(blocks.RESET + blocks.SHOW_CURSOR + "\n")
        flush = getattr(stream, "flush", None)
        if flush is not None:
            flush()
    summary.decoded = source.decoded
    summary.discarded = source.discarded
    return summary
