#!/usr/bin/env python3
"""Generate docs/index.html from what the package actually emits.

The page does not describe the output, it contains it. Every frame on it is the literal
string `blocks.render` produced, and the page's own script parses those escape sequences
back into coloured cells, which is the same route `scripts/check_independent.py` takes. If
the renderer changed, the page would change with it, and `--check` fails when the committed
file no longer matches a rebuild.

The demo frames are generated with integer arithmetic only. Floating point trigonometry
would put a libm difference between two machines into a file that has to compare byte for
byte, and this file is compared byte for byte.

Usage:
    build_docs.py            write docs/index.html
    build_docs.py --check    rebuild in memory and fail if the committed file differs
"""

from __future__ import annotations

import html
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from termvid import blocks, caps, color, fit, pace  # noqa: E402

OUT = os.path.join(ROOT, "docs", "index.html")

COLS = 56
CELL_ROWS = 14
PIXEL_W = COLS
PIXEL_H = CELL_ROWS * 2
FRAME_COUNT = 16
DEMO_FPS = 10.0


# ------------------------------------------------------------------ demo frames

def triangle(value: int) -> int:
    """A 0..255 triangle wave from any integer, with no floating point anywhere."""
    value %= 510
    return value if value < 255 else 509 - value


def demo_frame(index: int, width: int, height: int) -> bytes:
    """Three moving ring patterns, one per channel. Integers only, so it is portable."""
    out = bytearray(width * height * 3)
    centres = (
        (width // 2 + (index * 3) % width - width // 2, height // 3),
        (width // 4, height // 2 + (index * 2) % height - height // 2),
        (width - 1 - (index * 4) % width, height - 1 - (index * 3) % height),
    )
    speeds = (11, 9, 7)
    phases = (index * 13, index * 17, index * 7)
    for y in range(height):
        row = y * width * 3
        for x in range(width):
            offset = row + x * 3
            for channel in range(3):
                cx, cy = centres[channel]
                dx, dy = x - cx, (y - cy) * 2
                distance = math.isqrt(dx * dx + dy * dy)
                out[offset + channel] = triangle(distance * speeds[channel] + phases[channel])
    return bytes(out)


def demo_frames():
    return [demo_frame(i, PIXEL_W, PIXEL_H) for i in range(FRAME_COUNT)]


# ------------------------------------------------------------------ page pieces

def anatomy() -> dict:
    """One 2x2 frame, its pixels and the exact bytes that carry them."""
    pixels = bytes([
        255, 0, 0, 0, 255, 0,
        0, 0, 255, 255, 255, 0,
    ])
    rendered = {
        depth: blocks.render(pixels, 2, 2, depth)
        for depth in (caps.TRUECOLOR, caps.ANSI256, caps.MONO)
    }
    return {
        "pixels": [[[255, 0, 0], [0, 255, 0]], [[0, 0, 255], [255, 255, 0]]],
        "rendered": rendered,
        "escaped": {k: v.replace("\x1b", "ESC") for k, v in rendered.items()},
    }


def capability_rows() -> list[dict]:
    cases = [
        ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, True, 256),
        ({"TERM": "xterm-direct"}, True, None),
        ({"TERM": "xterm", "TERM_PROGRAM": "iTerm.app"}, True, None),
        ({"TERM": "xterm", "TERM_PROGRAM": "Apple_Terminal"}, True, None),
        ({"TERM": "screen-256color"}, True, None),
        ({"TERM": "foo"}, True, 16777216),
        ({"TERM": "linux"}, True, 8),
        ({"TERM": "dumb", "COLORTERM": "truecolor"}, True, None),
        ({"TERM": "xterm-direct", "NO_COLOR": "1"}, True, None),
        ({"TERM": "vt220"}, True, None),
        ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, False, 256),
    ]
    rows = []
    for env, isatty, colors in cases:
        result = caps.detect(env, isatty=isatty, terminfo_colors=colors)
        rows.append({
            "env": ", ".join(f"{k}={v}" for k, v in sorted(env.items())) or "(nothing set)",
            "tty": "yes" if isatty else "no",
            "terminfo": "not asked" if colors is None else str(colors),
            "depth": result.depth,
            "reason": result.reason,
            "assumption": result.assumption,
        })
    return rows


def drift_chart() -> str:
    """An SVG of drift per frame for both pacers, drawn from a real simulation."""
    fps, count, cost = 16.0, 64, 0.1875
    interval = 1.0 / fps
    series = {}
    for name in ("wallclock", "fixed"):
        frames, _ = pace.simulate(name, fps, count, cost)
        series[name] = [(f.index, f.drift / interval) for f in frames]

    width, height, pad = 720, 260, 44
    top = max(d for points in series.values() for _, d in points)
    top = max(top, 1.0)

    def point(index, drift):
        x = pad + (width - pad * 2) * index / (count - 1)
        y = height - pad - (height - pad * 2) * drift / top
        return f"{x:.1f},{y:.1f}"

    lines = []
    for name, colour in (("fixed", "#e0574a"), ("wallclock", "#4ad6a0")):
        path = " ".join(point(i, d) for i, d in series[name])
        lines.append(f'<polyline points="{path}" fill="none" stroke="{colour}" '
                     f'stroke-width="2.5"/>')
    ticks = []
    for step in range(5):
        value = top * step / 4
        y = height - pad - (height - pad * 2) * step / 4
        ticks.append(f'<line x1="{pad}" y1="{y:.1f}" x2="{width - pad}" y2="{y:.1f}" '
                     f'stroke="#2a3138"/>')
        ticks.append(f'<text x="{pad - 8}" y="{y + 4:.1f}" text-anchor="end" '
                     f'class="tick">{value:.0f}</text>')
    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="drift per frame for both pacers">'
        + "".join(ticks) + "".join(lines)
        + f'<text x="{pad}" y="{height - 12}" class="tick">frame 0</text>'
        + f'<text x="{width - pad}" y="{height - 12}" text-anchor="end" class="tick">'
          f'frame {count - 1}</text>'
        + f'<text x="12" y="20" class="tick">drift, in frame intervals</text>'
        + "</svg>"
    )


def pacing_summary() -> dict:
    fps, count, cost = 16.0, 64, 0.1875
    interval = 1.0 / fps
    out = {}
    for name in ("wallclock", "fixed"):
        _, summary = pace.simulate(name, fps, count, cost)
        out[name] = {
            "presented": summary.presented,
            "dropped": summary.dropped,
            "elapsed": round(summary.elapsed, 4),
            "max_drift_frames": round(summary.max_drift / interval, 3),
        }
    out["nominal"] = round(count * interval, 4)
    out["fps"] = fps
    out["cost_frames"] = cost / interval
    return out


def palette_json() -> list[list[int]]:
    return [list(color.palette_256(index)) for index in range(16, 256)]


# ------------------------------------------------------------------ the page

def build() -> str:
    frames = demo_frames()
    rendered = {
        depth: [blocks.render(f, PIXEL_W, PIXEL_H, depth) for f in frames]
        for depth in (caps.TRUECOLOR, caps.ANSI256, caps.MONO)
    }
    sizes = {
        depth: sum(len(text.encode("utf-8")) for text in texts) // len(texts)
        for depth, texts in rendered.items()
    }
    data = {
        "frames": rendered,
        "palette": palette_json(),
        "cols": COLS,
        "cellRows": CELL_ROWS,
        "fps": DEMO_FPS,
        "count": FRAME_COUNT,
    }
    parts = anatomy()
    caps_rows = capability_rows()
    pacing = pacing_summary()
    fitted = fit.fit(1920, 1080, 80, 24)

    rows_html = "\n".join(
        "<tr><td class=env>{env}</td><td>{tty}</td><td>{terminfo}</td>"
        "<td class=depth-{depth}>{depth}</td><td>{reason}{assume}</td></tr>".format(
            env=html.escape(row["env"]), tty=row["tty"],
            terminfo=html.escape(row["terminfo"]), depth=row["depth"],
            reason=html.escape(row["reason"]),
            assume=(f'<br><span class=assumed>assumed: '
                    f'{html.escape(row["assumption"])}</span>') if row["assumption"] else "",
        )
        for row in caps_rows
    )

    anatomy_html = "\n".join(
        f"<div class=anat><h4>{depth}</h4><pre>{html.escape(parts['escaped'][depth])}</pre>"
        f"<p class=note>{len(parts['rendered'][depth].encode('utf-8'))} bytes</p></div>"
        for depth in (caps.TRUECOLOR, caps.ANSI256, caps.MONO)
    )

    return TEMPLATE.format(
        data=json.dumps(data, separators=(",", ":")),
        rows=rows_html,
        anatomy=anatomy_html,
        chart=drift_chart(),
        cols=COLS,
        cell_rows=CELL_ROWS,
        pixel_w=PIXEL_W,
        pixel_h=PIXEL_H,
        fps=int(DEMO_FPS),
        count=FRAME_COUNT,
        true_bytes=sizes[caps.TRUECOLOR],
        ansi_bytes=sizes[caps.ANSI256],
        mono_bytes=sizes[caps.MONO],
        wall_presented=pacing["wallclock"]["presented"],
        wall_dropped=pacing["wallclock"]["dropped"],
        wall_elapsed=pacing["wallclock"]["elapsed"],
        wall_drift=pacing["wallclock"]["max_drift_frames"],
        fixed_elapsed=pacing["fixed"]["elapsed"],
        fixed_drift=pacing["fixed"]["max_drift_frames"],
        nominal=pacing["nominal"],
        fit_w=fitted[0],
        fit_h=fitted[1],
        cell_rows_note=CELL_ROWS,
    )


TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>termvid, video in a terminal</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin: 0; background: #12161a; color: #d7dee4;
         font: 16px/1.55 ui-sans-serif, system-ui, sans-serif; }}
  main {{ max-width: 900px; margin: 0 auto; padding: 40px 20px 80px; }}
  h1 {{ font-size: 30px; margin: 0 0 6px; letter-spacing: -0.01em; }}
  h2 {{ font-size: 20px; margin: 44px 0 10px; border-top: 1px solid #232a31; padding-top: 22px; }}
  h4 {{ margin: 0 0 6px; font-size: 14px; color: #8fa0ad; font-weight: 600; }}
  p {{ margin: 0 0 14px; }}
  a {{ color: #6cc7ff; }}
  .lede {{ color: #9fb0bd; }}
  .screen {{ background: #000; padding: 14px; border-radius: 8px; overflow-x: auto;
             border: 1px solid #232a31; }}
  #screen {{ font-family: "DejaVu Sans Mono", "Noto Sans Mono", ui-monospace, monospace;
             font-size: 13px; line-height: 1; letter-spacing: 0; white-space: pre;
             display: inline-block; }}
  #screen span {{ white-space: pre; }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 14px; align-items: center;
               margin: 14px 0; font-size: 14px; }}
  .controls label {{ display: flex; gap: 6px; align-items: center; }}
  .readout {{ font-family: ui-monospace, monospace; font-size: 13px; color: #9fb0bd;
              background: #171c21; border: 1px solid #232a31; border-radius: 6px;
              padding: 10px 12px; overflow-x: auto; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
  th, td {{ text-align: left; padding: 7px 9px; border-bottom: 1px solid #232a31;
            vertical-align: top; }}
  th {{ color: #8fa0ad; font-weight: 600; }}
  td.env {{ font-family: ui-monospace, monospace; color: #c6d2db; }}
  .depth-truecolor {{ color: #4ad6a0; }}
  .depth-256 {{ color: #e8c46a; }}
  .depth-mono {{ color: #8fa0ad; }}
  .assumed {{ color: #e0954a; }}
  pre {{ font-family: ui-monospace, monospace; font-size: 12px; background: #171c21;
         border: 1px solid #232a31; border-radius: 6px; padding: 10px;
         overflow-x: auto; margin: 0; }}
  .anat {{ margin-bottom: 14px; }}
  .note {{ color: #7d8d99; font-size: 12px; margin: 4px 0 0; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
           gap: 14px; }}
  .card {{ background: #171c21; border: 1px solid #232a31; border-radius: 8px;
           padding: 12px 14px; min-width: 0; }}
  .big {{ font-size: 24px; font-family: ui-monospace, monospace; }}
  .tick {{ fill: #7d8d99; font: 11px ui-monospace, monospace; }}
  svg {{ width: 100%; height: auto; }}
  .legend span {{ display: inline-block; margin-right: 16px; font-size: 13px; }}
  .swatch {{ display: inline-block; width: 12px; height: 12px; border-radius: 2px;
             margin-right: 5px; vertical-align: -1px; }}
</style>
</head>
<body>
<main>
<h1>termvid</h1>
<p class="lede">Video in a terminal at two pixels per character cell, with frame pacing that
drops rather than drifts. Every frame below is the literal escape sequence string the
renderer emitted, parsed back into coloured cells by this page.</p>

<h2>The demo</h2>
<p>{cols} by {cell_rows} cells, so {pixel_w} by {pixel_h} pixels, {count} frames at {fps} fps.
Turn on the slow renderer to make each frame cost more than its interval and watch the
frame index keep pace while frames are dropped.</p>
<div class="controls">
  <label>depth
    <select id="depth">
      <option value="truecolor">24 bit</option>
      <option value="256">256 colour</option>
      <option value="mono">monochrome</option>
    </select>
  </label>
  <label><input type="checkbox" id="slow"> slow renderer (+90ms per frame)</label>
  <label><input type="checkbox" id="naive"> pace by counter instead of clock</label>
</div>
<div class="screen"><div id="screen"></div></div>
<div class="readout" id="readout">starting</div>
<p class="note">The counter option is the naive pacer: sleep a fixed interval and never
drop. With the slow renderer on, it falls behind and stays behind.</p>

<h2>Two pixels in one cell</h2>
<p>U+2580 UPPER HALF BLOCK paints the top half of the cell in the foreground colour and
leaves the bottom half showing the background. So one cell carries two pixels, and the
vertical resolution doubles. Here is a two by two picture, red and green above blue and
yellow, in each of the three depths. ESC stands for the escape byte.</p>
{anatomy}
<p class="note">Averaged over the demo frames: {true_bytes} bytes per frame at 24 bit,
{ansi_bytes} at 256 colour, {mono_bytes} in monochrome. Redundant colour sequences are
elided, so a run of identical cells costs one sequence rather than one per cell.</p>

<h2>Pacing: drop, do not drift</h2>
<p>Choose the frame by wall clock, <code>index = floor((now - start) * fps)</code>, and the
drift is bounded by one frame interval whatever the renderer costs. The frame due at time
<em>t</em> has due time <em>index / fps</em>, and by the definition of the floor that is
within one interval below <em>t</em>. Sleeping a fixed interval instead accumulates the
render cost on every frame, and there is no audio here to shout about it.</p>
<div class="grid">
  <div class="card"><h4>wall clock</h4><div class="big">{wall_drift}</div>
    <p class="note">frame intervals of drift, worst case. {wall_presented} frames shown,
    {wall_dropped} dropped, {wall_elapsed}s for {nominal}s of video.</p></div>
  <div class="card"><h4>fixed interval</h4><div class="big">{fixed_drift}</div>
    <p class="note">frame intervals of drift, worst case. Nothing dropped,
    {fixed_elapsed}s for the same {nominal}s of video.</p></div>
</div>
<p class="legend" style="margin-top:18px">
  <span><i class="swatch" style="background:#4ad6a0"></i>wall clock</span>
  <span><i class="swatch" style="background:#e0574a"></i>fixed interval</span>
</p>
{chart}
<p class="note">Simulated against a synthetic clock with a renderer costing three frame
intervals, which is also what the fingerprint measures. A schedule taken from the real
clock is not reproducible, and a measurement that cannot see the pacer would score every
sabotage of it as a no-op.</p>

<h2>What the terminal can actually do</h2>
<p>Detection is a pure function of the environment, whether the stream is a terminal, and
what terminfo reports. When no rule fires it degrades to monochrome and says which
assumption it made, because a guess that looks like knowledge is worse in a log than a
refusal.</p>
<table>
<thead><tr><th>environment</th><th>tty</th><th>terminfo</th><th>depth</th>
<th>because</th></tr></thead>
<tbody>
{rows}
</tbody>
</table>

<h2>Aspect ratio</h2>
<p>A terminal cell is about twice as tall as it is wide, and no portable way exists to ask
it, so 2.0 is the assumption and <code>--cell-aspect</code> overrides it. With two stacked
pixels per cell, each pixel is then exactly square. A 1920 by 1080 source in an 80 by 24
terminal fits to {fit_w} by {fit_h} pixels, which is {fit_h} halves of {cell_rows_note}
cell rows.</p>

<h2>Getting it</h2>
<pre>git clone https://github.com/JesseRWeigel/termvid
cd termvid
python3 -m termvid probe
python3 -m termvid play clip.mp4
bash scripts/verify.sh</pre>
<p class="note">Standard library only. ffmpeg decodes the video and nothing else is
imported from outside Python.</p>
</main>

<script>
"use strict";
var DATA = {data};

function parseFrame(text, palette) {{
  // The same state machine the independent checker uses, in the same shape: escape
  // sequences in, cells out. Returns rows of {{fg, bg, ch}}.
  var rows = [];
  var lines = text.split("\\n");
  for (var li = 0; li < lines.length; li++) {{
    var line = lines[li];
    var fg = null, bg = null, cells = [], i = 0;
    while (i < line.length) {{
      if (line.charCodeAt(i) === 27) {{
        var end = line.indexOf("m", i);
        if (end < 0) {{ break; }}
        var body = line.slice(i + 2, end);
        var params = body.length ? body.split(";") : [];
        if (!params.length) {{ fg = null; bg = null; }}
        var p = 0;
        while (p < params.length) {{
          var layer = params[p];
          if (layer === "38" || layer === "48") {{
            var kind = params[p + 1], colour;
            if (kind === "2") {{
              colour = [ +params[p + 2], +params[p + 3], +params[p + 4] ];
              p += 5;
            }} else {{
              colour = palette[+params[p + 2] - 16];
              p += 3;
            }}
            if (layer === "38") {{ fg = colour; }} else {{ bg = colour; }}
          }} else {{
            fg = null; bg = null; p += 1;
          }}
        }}
        i = end + 1;
        continue;
      }}
      cells.push({{ fg: fg, bg: bg, ch: line[i] }});
      i += 1;
    }}
    if (cells.length) {{ rows.push(cells); }}
  }}
  return rows;
}}

function rgb(c) {{ return "rgb(" + c[0] + "," + c[1] + "," + c[2] + ")"; }}

function frameToHtml(text, palette) {{
  var rows = parseFrame(text, palette);
  var out = [];
  for (var r = 0; r < rows.length; r++) {{
    var cells = rows[r], line = [], run = null;
    for (var c = 0; c < cells.length; c++) {{
      var cell = cells[c];
      var key = cell.fg ? rgb(cell.fg) + "|" + (cell.bg ? rgb(cell.bg) : "#000") : "mono";
      if (!run || run.key !== key) {{
        if (run) {{ line.push(run); }}
        run = {{ key: key, cell: cell, text: "" }};
      }}
      run.text += cell.ch;
    }}
    if (run) {{ line.push(run); }}
    var parts = [];
    for (var k = 0; k < line.length; k++) {{
      var piece = line[k];
      var style = piece.cell.fg
        ? 'color:' + rgb(piece.cell.fg) + ';background:'
          + (piece.cell.bg ? rgb(piece.cell.bg) : '#000')
        : 'color:#d7dee4';
      parts.push('<span style="' + style + '">' + piece.text + '</span>');
    }}
    out.push(parts.join(""));
  }}
  return out.join("\\n");
}}

if (typeof document !== "undefined") {{
  (function () {{
    var screenEl = document.getElementById("screen");
    var readout = document.getElementById("readout");
    var depthEl = document.getElementById("depth");
    var slowEl = document.getElementById("slow");
    var naiveEl = document.getElementById("naive");

    var cache = {{}};
    function frameHtml(depth, index) {{
      var key = depth + ":" + index;
      if (!cache[key]) {{
        cache[key] = frameToHtml(DATA.frames[depth][index], DATA.palette);
      }}
      return cache[key];
    }}

    var start = performance.now();
    var next = 0, presented = 0, dropped = 0, maxDrift = 0, shownAt = 0;
    var interval = 1000 / DATA.fps;

    function reset() {{
      start = performance.now();
      next = 0; presented = 0; dropped = 0; maxDrift = 0; shownAt = 0;
    }}
    depthEl.addEventListener("change", reset);
    naiveEl.addEventListener("change", reset);
    slowEl.addEventListener("change", reset);

    function tick() {{
      var now = performance.now() - start;
      var index;
      if (naiveEl.checked) {{
        if (now - shownAt < interval) {{ requestAnimationFrame(tick); return; }}
        index = next % DATA.count;
        shownAt = now;
      }} else {{
        var target = Math.floor(now / interval);
        if (target < next) {{ requestAnimationFrame(tick); return; }}
        index = target;
        dropped += index - next;
      }}
      var loopIndex = index % DATA.count;
      screenEl.innerHTML = frameHtml(depthEl.value, loopIndex);
      if (slowEl.checked) {{
        var until = performance.now() + 90;
        while (performance.now() < until) {{ /* burn, like a slow renderer */ }}
      }}
      presented += 1;
      next = index + 1;
      var drift = naiveEl.checked
        ? (performance.now() - start) - presented * interval
        : now - index * interval;
      if (Math.abs(drift) > Math.abs(maxDrift)) {{ maxDrift = drift; }}
      var elapsed = (performance.now() - start) / 1000;
      readout.textContent =
        "frame " + index + "  presented " + presented + "  dropped " + dropped +
        "  drift " + drift.toFixed(1) + "ms of a " + interval.toFixed(1) + "ms frame" +
        "  worst " + maxDrift.toFixed(1) + "ms" +
        "  elapsed " + elapsed.toFixed(2) + "s against " +
        ((index + 1) / DATA.fps).toFixed(2) + "s of video";
      requestAnimationFrame(tick);
    }}
    requestAnimationFrame(tick);
  }})();
}}
</script>
</body>
</html>
"""


def main() -> int:
    check = "--check" in sys.argv
    page = build()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    if check:
        if not os.path.exists(OUT):
            print("  docs/index.html does not exist. Run scripts/build_docs.py.")
            return 1
        with open(OUT, encoding="utf-8") as handle:
            existing = handle.read()
        if existing != page:
            print(f"  docs/index.html is stale: committed {len(existing)} bytes, a rebuild "
                  f"gives {len(page)}. Run scripts/build_docs.py.")
            return 1
        print(f"  docs/index.html matches what the generator produces "
              f"({len(page) // 1024} KB)")
        return 0
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write(page)
    print(f"  wrote docs/index.html, {len(page) // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
