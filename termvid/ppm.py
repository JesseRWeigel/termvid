"""Binary PPM (P6) read and write, standard library only.

P6 is here because it is the simplest format both this package and a checker that imports
nothing from this package can agree on. The checker writes a PPM with pixels it chose, runs
the CLI on it, and compares the decoded escape sequences against those pixels. Nothing in
the middle is shared.
"""

from __future__ import annotations


def _token(blob: bytes, position: int) -> tuple[bytes, int]:
    while position < len(blob):
        if blob[position:position + 1].isspace():
            position += 1
        elif blob[position:position + 1] == b"#":
            while position < len(blob) and blob[position:position + 1] not in (b"\n", b"\r"):
                position += 1
        else:
            break
    start = position
    while position < len(blob) and not blob[position:position + 1].isspace():
        position += 1
    if start == position:
        raise ValueError("truncated PPM header")
    return blob[start:position], position


def read(path: str) -> tuple[int, int, bytes]:
    with open(path, "rb") as handle:
        blob = handle.read()
    magic, position = _token(blob, 0)
    if magic != b"P6":
        raise ValueError(f"{path}: expected a binary PPM (P6), header says {magic!r}")
    width_token, position = _token(blob, position)
    height_token, position = _token(blob, position)
    maxval_token, position = _token(blob, position)
    width, height, maxval = int(width_token), int(height_token), int(maxval_token)
    if maxval != 255:
        raise ValueError(f"{path}: only 8 bit PPM is supported, maxval is {maxval}")
    # Exactly one whitespace byte separates the header from the raster.
    position += 1
    data = blob[position:position + width * height * 3]
    if len(data) != width * height * 3:
        raise ValueError(
            f"{path}: raster is {len(data)} bytes, expected {width * height * 3}"
        )
    return width, height, data


def write(path: str, width: int, height: int, pixels) -> None:
    if len(pixels) != width * height * 3:
        raise ValueError(
            f"buffer is {len(pixels)} bytes, expected {width * height * 3}"
        )
    with open(path, "wb") as handle:
        handle.write(b"P6\n%d %d\n255\n" % (width, height))
        handle.write(bytes(pixels))
