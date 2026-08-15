"""Probe: standard library only. The prover must accept this, or it rejects everything."""
import struct
import zlib

data = zlib.compress(struct.pack(">I", 1))
