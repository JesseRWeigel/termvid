#!/usr/bin/env bash
# The verify command. Its exit code is the result.
#
# Nothing here prints success for a step it did not run. A missing dependency is a FAILURE
# and not a skip, because a skipped check and a passing check look identical in a log a week
# later, and being readable a week later is the whole point.
#
# The tree is digested before and after. A verify run that edits the repository can pass on
# a later run for reasons an earlier run created, which is indistinguishable from working.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

export PYTHONPATH="$ROOT"
export PYTHONDONTWRITEBYTECODE=1

STEP=0
FAILED=0

step() {
  STEP=$((STEP + 1))
  printf '\n== %d. %s\n' "$STEP" "$1"
}

check() {
  if [ "$1" -eq 0 ]; then
    printf '   PASS\n'
  else
    printf '   FAIL (exit %d)\n' "$1"
    FAILED=$((FAILED + 1))
  fi
}

digest() {
  python3 - <<'EOF'
import hashlib, os, subprocess
out = subprocess.run(["git", "ls-files"], capture_output=True, text=True)
d = hashlib.sha256()
for name in sorted(out.stdout.split()):
    if os.path.exists(name):
        with open(name, "rb") as handle:
            d.update(name.encode())
            d.update(handle.read())
print(d.hexdigest())
EOF
}

# ---------------------------------------------------------------- interpreter and tools

step "interpreter and external tools"
python3 - <<'EOF'
import shutil
import sys

missing = []
for tool, why, install in (
    ("ffmpeg", "decoding video", "apt install ffmpeg"),
    ("ffprobe", "reading frame rate and size", "apt install ffmpeg"),
    ("node", "running the published page's own script", "apt install nodejs"),
):
    if shutil.which(tool) is None:
        missing.append(f"{tool} ({why}), install with `{install}`")
if missing:
    print("   FAIL missing external tools, so those paths cannot be verified honestly:")
    for line in missing:
        print(f"     {line}")
    raise SystemExit(1)

third_party = []
for name in ("numpy", "PIL", "pytest"):
    try:
        __import__(name)
        third_party.append(name)
    except ImportError:
        pass
print(f"   python {sys.version.split()[0]}, ffmpeg, ffprobe and node all present")
print(f"   this package imports none of numpy, Pillow or pytest"
      f"{' (installed here, and unused)' if third_party else ''}")
EOF
check $?
if [ "$FAILED" -ne 0 ]; then
  printf '\nVERIFY FAILED: tools are missing, so nothing below could be run honestly.\n'
  exit 1
fi

BEFORE="$(digest)"

# ---------------------------------------------------------------- the checks

step "the package imports nothing outside the standard library"
python3 - <<'EOF'
import ast
import os
import sys

allowed = set(sys.stdlib_module_names) | {"termvid"}
problems = []
for name in sorted(os.listdir("termvid")):
    if not name.endswith(".py"):
        continue
    with open(os.path.join("termvid", name), encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in allowed:
                    problems.append(f"{name} imports {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if node.module.split(".")[0] not in allowed:
                problems.append(f"{name} imports from {node.module}")
for message in problems:
    print(f"   FAIL {message}")
print(f"   {len(os.listdir('termvid'))} files, standard library only")
raise SystemExit(1 if problems else 0)
EOF
check $?

step "unit tests"
python3 -m unittest discover -s tests 2>&1 | tail -4
check "${PIPESTATUS[0]}"

step "the measurement is deterministic"
A="$(python3 scripts/measure.py | grep '^FINGERPRINT')"
B="$(python3 scripts/measure.py | grep '^FINGERPRINT')"
if [ -n "$A" ] && [ "$A" = "$B" ]; then
  printf '   %s\n' "$A"
  check 0
else
  printf '   two runs disagreed:\n     %s\n     %s\n' "$A" "$B"
  check 1
fi

step "sabotage suite, three gates and a null control"
python3 scripts/sabotage.py 2>&1 | tail -4
check "${PIPESTATUS[0]}"

step "independent recomputation, parsing the escape sequences without the package"
python3 scripts/check_independent.py 2>&1 | tail -8
check "${PIPESTATUS[0]}"

step "privacy scan with planted controls"
python3 scripts/privacy_scan.py
check $?

step "the published page is not stale"
python3 scripts/build_docs.py --check
check $?

step "the published page's script runs and agrees with the renderer"
python3 scripts/check_page.py
check $?

step "a real video plays, and the pacing holds against the real clock"
CLIP="$(mktemp -d)"
ffmpeg -v error -y -f lavfi -i "testsrc=size=320x240:rate=25:duration=2" \
  -pix_fmt yuv420p "$CLIP/clip.mp4" 2>/dev/null
PLAY_STATUS=$?
if [ "$PLAY_STATUS" -ne 0 ]; then
  printf '   ffmpeg could not build a clip\n'
  check 1
else
  python3 - "$CLIP" <<'EOF'
import os
import subprocess
import sys
import time

clip = os.path.join(sys.argv[1], "clip.mp4")
started = time.monotonic()
out = subprocess.run(
    [sys.executable, "-m", "termvid", "play", clip, "--cols", "60", "--rows", "16",
     "--color", "truecolor", "--plain"],
    capture_output=True, text=True,
)
elapsed = time.monotonic() - started
if out.returncode != 0:
    print(f"   the player failed: {out.stderr.strip()[:400]}")
    raise SystemExit(1)

lines = [line for line in out.stdout.split("\n") if line]
report = out.stderr.strip().splitlines()[-1]
print(f"   {report}")
problems = []
# Two seconds of video at 25 fps. Playback must take about two seconds of wall clock,
# whatever it costs to render, because late frames are dropped rather than queued.
if not 1.6 < elapsed < 3.2:
    problems.append(f"two seconds of video took {elapsed:.2f}s of wall clock")
if len(lines) < 16:
    problems.append(f"only {len(lines)} lines of output")
if "\x1b[38;2;" not in out.stdout:
    problems.append("no 24 bit colour sequences in the output")
distinct = len(set(lines))
if distinct < len(lines) // 4:
    problems.append(f"only {distinct} distinct lines of {len(lines)}, so the picture is "
                    f"barely moving")
print(f"   {len(lines)} rows written in {elapsed:.2f}s, {distinct} of them distinct")
for message in problems:
    print(f"   FAIL {message}")
raise SystemExit(1 if problems else 0)
EOF
  check $?
fi
rm -rf "$CLIP"

step "on a real pty, detection reads the terminal it was given"
python3 - <<'EOF'
import os
import pty
import subprocess
import sys

# A pseudo terminal, so isatty is true and the detection path that only runs on a real
# terminal is actually exercised. Piping into a file never reaches it.
cases = [
    ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, "truecolor"),
    ({"TERM": "xterm-256color"}, "256"),
    ({"TERM": "dumb"}, "mono"),
    ({"TERM": "xterm-256color", "NO_COLOR": "1"}, "mono"),
]
problems = []
for extra, expected in cases:
    primary, secondary = pty.openpty()
    env = {k: v for k, v in os.environ.items() if k not in ("COLORTERM", "NO_COLOR")}
    env.update(extra)
    env["PYTHONPATH"] = os.getcwd()
    process = subprocess.Popen(
        [sys.executable, "-m", "termvid", "probe", "--cols", "40", "--rows", "10"],
        stdout=secondary, stderr=subprocess.PIPE, env=env, text=True,
    )
    os.close(secondary)
    chunks = []
    while True:
        try:
            data = os.read(primary, 65536)
        except OSError:
            break
        if not data:
            break
        chunks.append(data)
    os.close(primary)
    process.wait()
    text = b"".join(chunks).decode("utf-8", "replace")
    if "stdout is a terminal: True" not in text:
        problems.append(f"{extra}: the pty was not seen as a terminal")
    line = next((l for l in text.splitlines() if l.startswith("depth:")), "")
    if not line.startswith(f"depth: {expected}"):
        problems.append(f"{extra}: expected {expected}, got {line.strip()!r}")
    else:
        print(f"   {extra} -> {expected}")

# And a frame really written to a pty, not to a file.
primary, secondary = pty.openpty()
env = dict(os.environ)
env.update({"TERM": "xterm-256color", "COLORTERM": "truecolor", "PYTHONPATH": os.getcwd()})
env.pop("NO_COLOR", None)
process = subprocess.Popen(
    [sys.executable, "-m", "termvid", "demo", "--cols", "24", "--rows", "6",
     "--frames", "6", "--fps", "12"],
    stdout=secondary, stderr=subprocess.DEVNULL, env=env, text=True,
)
os.close(secondary)
chunks = []
while True:
    try:
        data = os.read(primary, 65536)
    except OSError:
        break
    if not data:
        break
    chunks.append(data)
os.close(primary)
process.wait()
frame_text = b"".join(chunks).decode("utf-8", "replace")
if "\x1b[38;2;" not in frame_text:
    problems.append("no 24 bit sequences were written to the pty")
if "\x1b[?25l" not in frame_text or "\x1b[?25h" not in frame_text:
    problems.append("the cursor was not hidden and restored")
print(f"   {len(frame_text)} bytes of frames written to a pty, cursor hidden and restored")
for message in problems:
    print(f"   FAIL {message}")
raise SystemExit(1 if problems else 0)
EOF
check $?

step "the README carries this script's own result"
python3 - <<'EOF'
import re

with open("README.md", encoding="utf-8") as handle:
    text = handle.read()

# Fenced blocks hold the pasted transcript of this very check, so a scaffold-marker search
# over them matches its own output. Strip the fences for that search and only that one.
without_fences = re.sub(r"```.*?```", "", text, flags=re.S)
problems = []
if "## Status" not in text:
    problems.append("no Status section")
for marker in ("TODO", "NOT YET VERIFIED", "replace with a real description"):
    if marker in without_fences:
        problems.append(f"scaffold marker {marker!r} still in the prose")
if "## Unfinished" not in text:
    problems.append("no Unfinished section")
status = text.split("## Status", 1)[-1]
if "VERIFY PASSED: termvid" not in status:
    problems.append("the Status section does not contain a pasted passing verify line")
match = re.search(r"Ran (\d+) tests", status)
if match is None:
    problems.append("the Status section does not show a test count")
else:
    import subprocess
    import sys
    out = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                         capture_output=True, text=True)
    live = re.search(r"Ran (\d+) tests", out.stderr)
    if live is None or live.group(1) != match.group(1):
        problems.append(f"the README claims {match.group(1)} tests, the suite has "
                        f"{live.group(1) if live else 'an unknown number'}")
    else:
        print(f"   README quotes {match.group(1)} tests and the suite still has that many")
for message in problems:
    print(f"   FAIL {message}")
raise SystemExit(1 if problems else 0)
EOF
check $?

# ---------------------------------------------------------------- the tree must be unchanged

step "verify did not modify the tree it was verifying"
AFTER="$(digest)"
if [ "$BEFORE" = "$AFTER" ]; then
  printf '   %s tracked files unchanged\n' "$(git ls-files | wc -l)"
  check 0
else
  printf '   the tree changed during verification\n     before %s\n     after  %s\n' \
    "$BEFORE" "$AFTER"
  check 1
fi

# ---------------------------------------------------------------- result

printf '\n'
if [ "$FAILED" -eq 0 ]; then
  printf 'VERIFY PASSED: termvid, %d of %d steps\n' "$STEP" "$STEP"
  exit 0
fi
printf 'VERIFY FAILED: %d of %d steps failed\n' "$FAILED" "$STEP"
exit 1
