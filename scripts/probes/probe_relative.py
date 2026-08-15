"""Probe: a relative import, which names no module at all. Must be rejected."""
from . import blocks  # noqa: F401
