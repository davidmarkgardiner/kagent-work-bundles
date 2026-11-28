"""A small PNG decoder for the screenshot test: 8-bit colour types 2 (RGB) and 6 (RGBA), not interlaced.

Python 3.11 or later, standard library only.
"""

from __future__ import annotations

import struct
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {2: 3, 6: 4}  # colour type -> bytes per pixel


def _chunks(data):
    position = len(SIGNATURE)
    while position < len(data):
        if position + 8 > len(data):
            raise ValueError("truncated PNG")
        length, kind = struct.unpack(">I4s", data[position:position + 8])
        end = position + 8 + length
        if end + 4 > len(data):  # the CRC follows the body
            raise ValueError("truncated PNG")
        yield kind, data[position + 8:end]
        if kind == b"IEND":
            return
        position = end + 4
    raise ValueError("truncated PNG")


def _paeth(left, up, corner):
    guess = left + up - corner
    to_left, to_up, to_corner = abs(guess - left), abs(guess - up), abs(guess - corner)
    if to_left <= to_up and to_left <= to_corner:
        return left
    return up if to_up <= to_corner else corner


def _unfilter(kind, row, previous, step):
    """Undo one row's filter in place."""
    if kind == 0:
        return
    if kind not in (1, 2, 3, 4):
        raise ValueError(f"unknown PNG filter type {kind}")
    for index in range(len(row)):
        left = row[index - step] if index >= step else 0
        up = previous[index]
        if kind == 1:
            added = left
        elif kind == 2:
            added = up
        elif kind == 3:
            added = (left + up) // 2
        else:
            added = _paeth(left, up, previous[index - step] if index >= step else 0)
        row[index] = (row[index] + added) & 0xFF


def read_png(path):
    """(width, height, pixel) of a PNG file, where pixel(x, y) is (r, g, b). Raises ValueError otherwise."""
    with open(path, "rb") as handle:
        data = handle.read()
    if not data.startswith(SIGNATURE):
        raise ValueError("not a PNG file")
    header, packed = None, []
    for kind, body in _chunks(data):
        if header is None:
            if kind != b"IHDR" or len(body) != 13:
                raise ValueError("the first PNG chunk is not IHDR")
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            packed.append(body)
    if header is None:
        raise ValueError("truncated PNG")
    width, height, depth, colour, compression, filtering, interlace = header
    if depth != 8 or colour not in CHANNELS or compression or filtering or interlace or not width or not height:
        raise ValueError("unsupported PNG format")
    step = CHANNELS[colour]
    stride = width * step
    try:
        raw = zlib.decompress(b"".join(packed))
    except zlib.error:
        raise ValueError("bad PNG data") from None
    if len(raw) != (stride + 1) * height:
        raise ValueError("bad PNG data length")
    rows, previous = [], bytes(stride)
    for start in range(0, len(raw), stride + 1):
        row = bytearray(raw[start + 1:start + stride + 1])
        _unfilter(raw[start], row, previous, step)
        rows.append(row)
        previous = row

    def pixel(x, y):
        if not (0 <= x < width and 0 <= y < height):
            raise IndexError("pixel outside the image")
        return tuple(rows[y][x * step:x * step + 3])

    return width, height, pixel
