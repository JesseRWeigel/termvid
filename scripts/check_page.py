#!/usr/bin/env python3
"""Run the published page's script for real, rather than trusting that it exists.

A page's entire script can fail to parse while every unit test passes, because the tests
import modules and never load the page. So this pulls the inline script out of
docs/index.html, hands it to node, and makes it do work: parse the first embedded frame of
each depth back into cells and report the geometry. If the script has an unbalanced
parenthesis, or the parser disagrees with the renderer, this fails.

The DOM half of the script is guarded by `typeof document !== "undefined"`, so the parsing
half runs under node untouched. That is the half worth checking here; the animation loop is
checked by node only for syntax.

node is required. A missing node is a failure and not a skip, because a skipped check reads
the same as a passing one a week later.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "docs", "index.html")

EPILOGUE = r"""
// Appended by scripts/check_page.py. Uses only what the page defines.
var report = { depths: [], palette: DATA.palette.length };
["truecolor", "256", "mono"].forEach(function (depth) {
  var rows = parseFrame(DATA.frames[depth][0], DATA.palette);
  var widths = {};
  rows.forEach(function (r) { widths[r.length] = 1; });
  var coloured = 0, distinct = {};
  rows.forEach(function (r) {
    r.forEach(function (c) {
      if (c.fg) { coloured += 1; distinct[c.fg.join(",")] = 1; }
    });
  });
  var html = frameToHtml(DATA.frames[depth][0], DATA.palette);
  report.depths.push({
    depth: depth,
    rows: rows.length,
    widths: Object.keys(widths).map(Number),
    coloured: coloured,
    distinct: Object.keys(distinct).length,
    spans: (html.match(/<span/g) || []).length,
    htmlRows: html.split("\n").length
  });
});
console.log(JSON.stringify(report));
"""


def main() -> int:
    node = shutil.which("node")
    if node is None:
        print("  FAIL node is not on PATH. Install it (apt install nodejs) so the page's "
              "script can be executed. Without it nothing here checks the page at all, "
              "only that the file exists.")
        return 1
    if not os.path.exists(PAGE):
        print("  FAIL docs/index.html does not exist")
        return 1

    with open(PAGE, encoding="utf-8") as handle:
        page = handle.read()
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    if len(scripts) != 1:
        print(f"  FAIL expected one inline script, found {len(scripts)}")
        return 1

    with tempfile.TemporaryDirectory(prefix="termvid-page-") as tmp:
        path = os.path.join(tmp, "page.js")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(scripts[0] + EPILOGUE)

        syntax = subprocess.run([node, "--check", path], capture_output=True, text=True)
        if syntax.returncode != 0:
            print(f"  FAIL the page script does not parse:\n{syntax.stderr.strip()}")
            return 1

        out = subprocess.run([node, path], capture_output=True, text=True)
        if out.returncode != 0:
            print(f"  FAIL the page script threw when run:\n{out.stderr.strip()}")
            return 1

    try:
        report = json.loads(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        print(f"  FAIL the page script printed nothing usable: {out.stdout[:200]!r}")
        return 1

    problems = []
    if report["palette"] != 240:
        problems.append(f"the page carries {report['palette']} palette entries, expected 240")
    expected_rows = None
    for entry in report["depths"]:
        if len(entry["widths"]) != 1:
            problems.append(f"{entry['depth']}: rows of differing width {entry['widths']}")
        if entry["htmlRows"] != entry["rows"]:
            problems.append(f"{entry['depth']}: {entry['rows']} parsed rows became "
                            f"{entry['htmlRows']} rendered rows")
        if expected_rows is None:
            expected_rows = entry["rows"]
        elif entry["rows"] != expected_rows:
            problems.append(f"{entry['depth']}: {entry['rows']} rows against "
                            f"{expected_rows} for the first depth")
        if entry["depth"] == "truecolor" and entry["distinct"] < 50:
            problems.append(f"truecolor: only {entry['distinct']} distinct foreground "
                            f"colours, which a broken parser would also produce")
        if entry["depth"] == "mono" and entry["coloured"] != 0:
            problems.append("mono: the parser found colours in output that has none")
        if entry["spans"] < 1:
            problems.append(f"{entry['depth']}: the page produced no spans at all")

    for entry in report["depths"]:
        print(f"  {entry['depth']}: {entry['rows']} rows of {entry['widths'][0]} cells, "
              f"{entry['distinct']} distinct colours, {entry['spans']} spans")
    if problems:
        for message in problems:
            print(f"  FAIL {message}")
        return 1
    print("  the page's own parser ran under node and agreed with the renderer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
