"""What the terminal can actually do, decided from evidence and never from optimism.

`detect` is a pure function of its inputs: the environment mapping, whether the stream is a
terminal, and the number of colours terminfo reports. Nothing here reads os.environ or opens
a device, so the whole decision table is testable and lands in the fingerprint.

Every result carries the rule that produced it. When no rule fires, the result carries
`assumed=True` and a sentence naming the assumption, because a detector that guesses
silently is worse than one that refuses: the guess looks like knowledge in a log.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

TRUECOLOR = "truecolor"
ANSI256 = "256"
MONO = "mono"

DEPTH_ORDER = (MONO, ANSI256, TRUECOLOR)

# TERM_PROGRAM values that ship 24 bit colour. Apple_Terminal is deliberately absent: it
# tops out at 256 and claiming otherwise gives it colours it will round off silently.
TRUECOLOR_PROGRAMS = {
    "iTerm.app": "iTerm2",
    "WezTerm": "WezTerm",
    "vscode": "the Visual Studio Code integrated terminal",
    "Hyper": "Hyper",
    "ghostty": "Ghostty",
    "kitty": "kitty",
    "WarpTerminal": "Warp",
}

PROGRAMS_256 = {
    "Apple_Terminal": "Terminal.app, which is 256 colour and not 24 bit",
}


@dataclass(frozen=True)
class Capability:
    depth: str
    reason: str
    assumed: bool = False
    assumption: str = ""

    def describe(self) -> str:
        text = f"{self.depth}: {self.reason}"
        if self.assumed:
            text += f"\n  ASSUMED: {self.assumption}"
        return text


def detect(env, *, isatty: bool, terminfo_colors: int | None = None) -> Capability:
    """Decide the colour depth. Pure; give it a dict, get a Capability."""
    term = env.get("TERM", "")
    program = env.get("TERM_PROGRAM", "")
    colorterm = env.get("COLORTERM", "")

    if "NO_COLOR" in env:
        return Capability(MONO, "NO_COLOR is set, which asks for no colour at all")

    if not isatty:
        return Capability(
            MONO,
            "the output stream is not a terminal, so no capability can be queried",
            assumed=True,
            assumption=(
                "monochrome, because a pipe or a file has no colour support to detect. "
                "Pass --color explicitly to write colour into a capture."
            ),
        )

    if not term or term in ("dumb", "unknown"):
        return Capability(MONO, f"TERM is {term!r}, which promises nothing")

    if colorterm.lower() in ("truecolor", "24bit"):
        return Capability(TRUECOLOR, f"COLORTERM={colorterm}")

    lowered = term.lower()
    if "direct" in lowered or "truecolor" in lowered:
        return Capability(TRUECOLOR, f"TERM={term} names a direct colour entry")

    if program in TRUECOLOR_PROGRAMS:
        return Capability(TRUECOLOR, f"TERM_PROGRAM={program}, {TRUECOLOR_PROGRAMS[program]}")

    if terminfo_colors is not None:
        if terminfo_colors >= 1 << 24:
            return Capability(TRUECOLOR, f"terminfo reports {terminfo_colors} colours")
        if terminfo_colors >= 256:
            return Capability(ANSI256, f"terminfo reports {terminfo_colors} colours")
        if terminfo_colors >= 8:
            return Capability(
                MONO,
                f"terminfo reports only {terminfo_colors} colours, below the 256 this "
                f"renderer needs",
            )

    if program in PROGRAMS_256:
        return Capability(ANSI256, f"TERM_PROGRAM={program}, {PROGRAMS_256[program]}")

    if "256color" in lowered:
        return Capability(ANSI256, f"TERM={term} names a 256 colour entry")

    return Capability(
        MONO,
        f"TERM={term!r} names no colour depth, COLORTERM is unset, and terminfo was "
        f"unavailable",
        assumed=True,
        assumption=(
            "monochrome, the only depth every terminal has. Nothing here proved the "
            "terminal cannot do more, so pass --color 256 or --color truecolor if you "
            "know better."
        ),
    )


def terminfo_colors(term: str | None = None, fd: int = 1) -> int | None:
    """Ask terminfo how many colours, or None when it cannot be asked.

    None means "could not check" and 0 would mean "checked, found none". Collapsing those
    two into one value is the silent failure this returns an Optional to avoid.
    """
    try:
        import curses
    except ImportError:
        return None
    try:
        curses.setupterm(term, fd)
        value = curses.tigetnum("colors")
    except Exception:
        return None
    return None if value is None or value < 0 else int(value)


def detect_stream(stream, env=None) -> Capability:
    """Detect for a real stream, doing the impure parts here and nowhere else."""
    env = os.environ if env is None else env
    try:
        isatty = bool(stream.isatty())
    except Exception:
        isatty = False
    colors = None
    if isatty:
        try:
            colors = terminfo_colors(env.get("TERM"), stream.fileno())
        except Exception:
            colors = None
    return detect(env, isatty=isatty, terminfo_colors=colors)


def degrade(requested: str, available: str) -> tuple[str, str | None]:
    """Clamp a requested depth to what is available, and say so when it moved."""
    if requested not in DEPTH_ORDER:
        raise ValueError(f"unknown colour depth {requested!r}")
    if available not in DEPTH_ORDER:
        raise ValueError(f"unknown colour depth {available!r}")
    if DEPTH_ORDER.index(requested) <= DEPTH_ORDER.index(available):
        return requested, None
    return available, (
        f"asked for {requested} but the terminal supports {available}, so it degraded"
    )
