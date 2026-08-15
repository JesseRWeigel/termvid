# termvid

Video in a terminal at two pixels per character cell, 24 bit colour, frame pacing that
drops rather than drifts, and capability detection that says which assumption it made.

Catalog task: `WEIRD-013`. One of a public catalog of build ideas:
https://github.com/JesseRWeigel/722-things-to-build

[Demo page, animated, with the drift chart](https://jesserweigel.github.io/termvid/)

Standard library only. ffmpeg decodes the video and nothing else comes from outside Python.

## Two pixels per cell

U+2580 UPPER HALF BLOCK paints the top half of a cell in the foreground colour and leaves
the bottom half showing the background. One cell therefore carries two pixels and the
vertical resolution doubles:

```
row 2y      -> foreground, SGR 38
row 2y + 1  -> background, SGR 48
```

Getting that mapping backwards is invisible on a symmetric test pattern and wrong on every
real frame, so it is checked by reading the emitted escape sequences back into pixels and
comparing them against an image the checker wrote itself.

Redundant colour sequences are elided. Colour state persists along a row, so a run of
identical cells costs one sequence instead of one per cell, and every row ends with a reset
so a wide background cannot bleed to the right edge.

## Pacing is the real work

Choose each frame by wall clock:

```
index = floor((now - start) * fps)
```

Because `index` is the floor of `now * fps`, the frame's due time `index / fps` is within
one interval below `now`, so presentation drift is in `[0, 1/fps)` no matter what the
renderer costs. A slow renderer is paid for in dropped frames rather than in lateness.

Sleeping a fixed interval instead accumulates the render cost on every frame. `FixedIntervalPacer`
is kept in the package as a control, because a bound nothing can violate is not a bound
anybody checked. Against the same synthetic clock and a renderer costing three frame
intervals, over 64 frames at 16 fps:

| pacer | presented | dropped | wall clock | worst drift |
|---|---|---|---|---|
| wall clock | 22 | 42 | 3.94s | 0 frames |
| fixed interval | 64 | 0 | 15.75s | 189 frames |

Playing a real 2 second clip through ffmpeg on this machine: 46 frames presented, 4
dropped, 1.960s elapsed against 1.960s of video, worst drift 21.9ms against a 40ms frame.

## Capability detection

`caps.detect` is a pure function of the environment, whether the stream is a terminal, and
what terminfo reports, so the whole decision table is testable. It never assumes silently.
When no rule fires it degrades to monochrome, sets `assumed=True`, and names the
assumption in a sentence. Piping to a file is one of those cases, which is why captures
need an explicit `--color`.

Monochrome still carries two pixels per cell, using space, `▀`, `▄` and `█` chosen by
Rec. 601 luma. It emits no escape sequences at all.

The 256 colour path never emits an index below 16. Those sixteen are whatever the user's
theme says they are, so a frame using them would be a different picture in every terminal.
Only the 6x6x6 cube and the 24 step grey ramp have fixed RGB values.

## Aspect ratio

A terminal cell is roughly twice as tall as it is wide, and there is no portable way to ask
it, so 2.0 is the stated assumption and `--cell-aspect` overrides it. With two stacked
pixels per cell, each rendered pixel at that ratio is exactly square. A 1920x1080 source in
an 80x24 terminal fits to 64x48 pixels.

## Running it

```bash
python3 -m termvid probe                       # what can this terminal do
python3 -m termvid play clip.mp4               # play a video
python3 -m termvid play clip.mp4 --color 256 --cell-aspect 1.8
python3 -m termvid still picture.ppm           # one binary PPM
python3 -m termvid demo                        # synthetic frames, no decoder needed
python3 -m termvid pace --pacer fixed --cost 0.1875   # print a schedule
```

## Verifying it

```bash
bash scripts/verify.sh
```

Thirteen steps. The interesting ones:

- **`scripts/sabotage.py`** breaks the package 41 ways and requires the tests to notice each
  one. A sabotage scores only if it applies, moves the measured output, and is then caught.
  Disabling dormant guard code inverts the middle gate. A null control runs first.
- **`scripts/check_independent.py`** imports nothing from the package, proved with `ast` and
  four probes. It writes a PPM, runs the CLI, and parses the escape sequences back into
  pixels with its own state machine, rebuilding the xterm palette from the published table
  to check the 256 colour path.
- **`scripts/check_page.py`** pulls the inline script out of the published page and runs it
  under node against the embedded frames, because a page's script can fail to parse while
  every unit test passes.
- Step 11 opens a real pty, so the detection path that only runs on a terminal is exercised
  rather than assumed.

## Findings

**A fingerprint taken from real playback cannot see the pacer.** Wall clock schedules are
not reproducible, so the first version of `measure.py` would have scored all six pacing
sabotages as no-ops: the code that matters most here would have been the only code nothing
measured. `pace.simulate` runs the same pacer against a clock that moves only when the
simulation says so, which makes the schedule exact and puts it in the fingerprint. Every
frame rate and render cost in that fingerprint is an exact binary fraction so the
arithmetic is identical on any IEEE 754 machine.

**The sabotage suite found two real gaps.** `fit` returned odd pixel heights for thousands
of small grids, which leaves half a cell row undrawn and makes the renderer refuse the
frame, and the test that was supposed to catch it swept too sparsely to land on one. And
`caps.degrade`'s guard against an unknown depth was untestable as written: removing it left
`DEPTH_ORDER.index` to raise `ValueError` a line later, so a bare `assertRaises` passed on
the broken tree. It now asserts the message.

**The 256 colour quantiser was picking the wrong grey.** Choosing the grey ramp step by
luma weights green nine times more than blue, which is right for a brightness threshold and
wrong for a nearest-colour search. The fix is the step nearest the mean of the three
channels. A unit test now brute forces all 240 fixed indices and requires the shortcut to
match the optimum distance, so it cannot drift back.

**Counting from the pacer overreported by one frame.** The pacer records a frame when it
schedules one, and the last scheduled frame can turn out not to exist when the source runs
short, so the player keeps its own tally.

## Status

Verified on 2026-08-15. `bash scripts/verify.sh`, exit code 0. Pasted output:

```text
VERIFY PASSED: termvid, 13 of 13 steps
Ran 81 tests
```

## Unfinished

- **Nobody has watched a real video in a real terminal.** The output has been written to a
  pty, decoded back into pixels, and measured, and the animated demo page has been run in
  node. No human has looked at a moving picture on a physical terminal and said it looks
  right, and no screenshot is committed.
- **No audio.** The pacing exists to stay in sync with a soundtrack that is not there. That
  is the honest shape of it: the clock is the reference, and nothing plays alongside it.
- **No terminal size changes during playback.** SIGWINCH is not handled, so resizing the
  window mid-play leaves the frame the size it started at.
- **No keyboard control.** No pause, no seek, no quit key. Ctrl-C restores the cursor
  because the writer is in a `finally`, and that is the whole of the interaction model.
- **Sixel and the Kitty graphics protocol are not attempted.** Terminals that support them
  would show a much better picture than half blocks, and detection does not look for them.
- **The cell aspect ratio is assumed, never measured.** Some terminals answer a CSI 16 t
  query with the cell size in pixels. Nothing here asks.
- **ffmpeg does the scaling.** The Python nearest neighbour resampler is only used for
  stills and synthetic frames, so the video path's picture quality is ffmpeg's swscale
  rather than anything measured here.
