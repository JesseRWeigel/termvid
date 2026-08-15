"""Capability detection: the whole decision table, plus what it does when it cannot tell."""

from __future__ import annotations

import io
import unittest

from termvid import caps


def detect(env, isatty=True, colors=None):
    return caps.detect(env, isatty=isatty, terminfo_colors=colors)


class Detection(unittest.TestCase):
    def test_colorterm_truecolor(self):
        for value in ("truecolor", "24bit", "TrueColor"):
            result = detect({"TERM": "xterm", "COLORTERM": value})
            self.assertEqual(result.depth, caps.TRUECOLOR, value)
            self.assertFalse(result.assumed)
            self.assertIn("COLORTERM", result.reason)

    def test_direct_colour_terminfo_entry(self):
        result = detect({"TERM": "xterm-direct"})
        self.assertEqual(result.depth, caps.TRUECOLOR)
        self.assertFalse(result.assumed)

    def test_known_truecolor_terminal_programs(self):
        for program in ("iTerm.app", "WezTerm", "vscode", "kitty"):
            result = detect({"TERM": "xterm", "TERM_PROGRAM": program})
            self.assertEqual(result.depth, caps.TRUECOLOR, program)

    def test_apple_terminal_is_not_given_24_bit_it_does_not_have(self):
        result = detect({"TERM": "xterm", "TERM_PROGRAM": "Apple_Terminal"})
        self.assertEqual(result.depth, caps.ANSI256)

    def test_256_from_the_term_name(self):
        result = detect({"TERM": "screen-256color"})
        self.assertEqual(result.depth, caps.ANSI256)
        self.assertFalse(result.assumed)

    def test_terminfo_is_believed_when_the_environment_is_quiet(self):
        self.assertEqual(detect({"TERM": "foo"}, colors=1 << 24).depth, caps.TRUECOLOR)
        self.assertEqual(detect({"TERM": "foo"}, colors=256).depth, caps.ANSI256)
        result = detect({"TERM": "foo"}, colors=8)
        self.assertEqual(result.depth, caps.MONO)
        self.assertIn("8 colours", result.reason)
        self.assertFalse(result.assumed)

    def test_no_color_wins_over_everything(self):
        result = detect({"TERM": "xterm-direct", "COLORTERM": "truecolor", "NO_COLOR": "1"})
        self.assertEqual(result.depth, caps.MONO)
        self.assertFalse(result.assumed)

    def test_dumb_and_missing_terminals(self):
        for term in ("dumb", "unknown", ""):
            result = detect({"TERM": term} if term else {})
            self.assertEqual(result.depth, caps.MONO, term)
            self.assertFalse(result.assumed)


class WhenItCannotTell(unittest.TestCase):
    def test_an_unknown_terminal_says_which_assumption_it_made(self):
        result = detect({"TERM": "vt220"})
        self.assertEqual(result.depth, caps.MONO)
        self.assertTrue(result.assumed)
        self.assertIn("monochrome", result.assumption)
        self.assertIn("--color", result.assumption)
        self.assertIn("ASSUMED", result.describe())

    def test_a_pipe_is_an_assumption_and_says_so(self):
        result = detect({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, isatty=False)
        self.assertEqual(result.depth, caps.MONO)
        self.assertTrue(result.assumed)
        self.assertIn("not a terminal", result.reason)

    def test_every_confident_answer_carries_no_assumption(self):
        confident = [
            {"TERM": "xterm", "COLORTERM": "truecolor"},
            {"TERM": "xterm-256color"},
            {"TERM": "dumb"},
            {"NO_COLOR": ""},
        ]
        for env in confident:
            result = detect(env)
            self.assertFalse(result.assumed, env)
            self.assertEqual(result.assumption, "")


class Degrading(unittest.TestCase):
    def test_the_ladder_only_goes_down(self):
        self.assertEqual(caps.degrade(caps.TRUECOLOR, caps.ANSI256),
                         (caps.ANSI256, caps.degrade(caps.TRUECOLOR, caps.ANSI256)[1]))
        self.assertEqual(caps.degrade(caps.TRUECOLOR, caps.ANSI256)[0], caps.ANSI256)
        self.assertEqual(caps.degrade(caps.TRUECOLOR, caps.MONO)[0], caps.MONO)
        self.assertEqual(caps.degrade(caps.ANSI256, caps.MONO)[0], caps.MONO)

    def test_asking_for_less_than_available_is_honoured(self):
        chosen, note = caps.degrade(caps.MONO, caps.TRUECOLOR)
        self.assertEqual(chosen, caps.MONO)
        self.assertIsNone(note)

    def test_a_degrade_is_reported(self):
        _, note = caps.degrade(caps.TRUECOLOR, caps.MONO)
        self.assertIn("degraded", note)

    def test_unknown_depths_are_refused_by_name(self):
        """The message matters. Without the guard, indexing the ladder raises ValueError
        anyway, so a bare assertRaises passes on a tree with the guard removed."""
        with self.assertRaises(ValueError) as caught:
            caps.degrade("16", caps.MONO)
        self.assertIn("unknown colour depth", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            caps.degrade(caps.MONO, "16")
        self.assertIn("unknown colour depth", str(caught.exception))


class Streams(unittest.TestCase):
    def test_a_stringio_is_not_a_terminal(self):
        result = caps.detect_stream(io.StringIO(), {"TERM": "xterm-256color"})
        self.assertEqual(result.depth, caps.MONO)
        self.assertTrue(result.assumed)

    def test_terminfo_returns_none_rather_than_zero_when_it_cannot_check(self):
        # "could not check" and "checked, found none" must not be the same value.
        self.assertIsNone(caps.terminfo_colors("no-such-terminal-entry-anywhere", 1))


if __name__ == "__main__":
    unittest.main()
