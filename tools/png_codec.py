"""Minimal PNG reader and writer using only the Python standard library.

The SNES asset tools run on the host and inside the toolchain container,
neither of which is guaranteed to have Pillow, so this module covers exactly
what they need: reading non-interlaced 8-bit PNGs of every colour type and
writing 8-bit RGB PNGs deterministically.
"""

import struct
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Colour type -> samples per pixel.
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class PngError(ValueError):
    """Raised for PNG files this codec cannot or will not decode."""


def _chunks(data):
    if data[:8] != SIGNATURE:
        raise PngError("not a PNG file (bad signature)")
    offset = 8
    while offset < len(data):
        if offset + 8 > len(data):
            raise PngError("truncated chunk header")
        length, kind = struct.unpack(">I4s", data[offset:offset + 8])
        body = data[offset + 8:offset + 8 + length]
        crc = data[offset + 8 + length:offset + 12 + length]
        if len(body) != length or len(crc) != 4:
            raise PngError(f"truncated {kind!r} chunk")
        if zlib.crc32(kind + body) & 0xFFFFFFFF != struct.unpack(">I", crc)[0]:
            raise PngError(f"CRC mismatch in {kind!r} chunk")
        yield kind, body
        offset += 12 + length
        if kind == b"IEND":
            return
    raise PngError("missing IEND chunk")


def _unfilter(raw, width, height, bpp):
    """Undo the per-scanline PNG filters and return the image bytes without filter bytes."""
    stride = width * bpp
    if len(raw) != height * (stride + 1):
        raise PngError(f"decompressed size {len(raw)} does not match {width}x{height}")
    out = bytearray(height * stride)
    previous = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        line = bytearray(raw[start + 1:start + 1 + stride])
        if kind == 0:
            pass
        elif kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif kind == 2:
            line = bytearray((a + b) & 0xFF for a, b in zip(line, previous))
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif kind == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = previous[i]
                c = previous[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa = abs(p - a)
                pb = abs(p - b)
                pc = abs(p - c)
                if pa <= pb and pa <= pc:
                    predictor = a
                elif pb <= pc:
                    predictor = b
                else:
                    predictor = c
                line[i] = (line[i] + predictor) & 0xFF
        else:
            raise PngError(f"unknown filter type {kind} on row {y}")
        out[y * stride:(y + 1) * stride] = line
        previous = line
    return out


def read_png_rgba(path_or_bytes):
    """Decode a PNG into (width, height, rgba) where rgba is a bytes object of width*height*4.

    Supports bit depth 8, colour types 0, 2, 3, 4 and 6, no interlacing. Anything
    else raises PngError rather than being decoded approximately.
    """
    if isinstance(path_or_bytes, (bytes, bytearray)):
        data = bytes(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as handle:
            data = handle.read()
    header = None
    palette = None
    transparency = None
    idat = bytearray()
    for kind, body in _chunks(data):
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            transparency = body
        elif kind == b"IDAT":
            idat.extend(body)
    if header is None:
        raise PngError("missing IHDR chunk")
    width, height, depth, colour_type, compression, filtering, interlace = header
    if depth != 8:
        raise PngError(f"bit depth {depth} is not supported (8 only)")
    if colour_type not in _CHANNELS:
        raise PngError(f"colour type {colour_type} is not valid")
    if compression != 0 or filtering != 0:
        raise PngError("unknown compression or filter method")
    if interlace != 0:
        raise PngError("interlaced PNGs are not supported")
    channels = _CHANNELS[colour_type]
    pixels = _unfilter(zlib.decompress(bytes(idat)), width, height, channels)
    count = width * height
    if colour_type == 6:
        return width, height, bytes(pixels)
    rgba = bytearray(count * 4)
    if colour_type == 2:
        rgba[0::4] = pixels[0::3]
        rgba[1::4] = pixels[1::3]
        rgba[2::4] = pixels[2::3]
        rgba[3::4] = b"\xFF" * count
    elif colour_type == 0:
        for k in range(3):
            rgba[k::4] = pixels
        rgba[3::4] = b"\xFF" * count
    elif colour_type == 4:
        for k in range(3):
            rgba[k::4] = pixels[0::2]
        rgba[3::4] = pixels[1::2]
    else:
        if palette is None:
            raise PngError("palette image without PLTE chunk")
        entries = len(palette) // 3
        alpha = bytes(transparency or b"").ljust(entries, b"\xFF")
        lookup = [palette[3 * i:3 * i + 3] + alpha[i:i + 1] for i in range(entries)]
        for i, index in enumerate(pixels):
            if index >= entries:
                raise PngError(f"palette index {index} out of range")
            rgba[4 * i:4 * i + 4] = lookup[index]
    return width, height, bytes(rgba)


def encode_png_rgb(width, height, rgb):
    """Encode width*height*3 RGB bytes as a deterministic 8-bit RGB PNG (filter 0, zlib level 9)."""
    if len(rgb) != width * height * 3:
        raise PngError(f"RGB buffer has {len(rgb)} bytes, expected {width * height * 3}")
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * stride:(y + 1) * stride])

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (SIGNATURE
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))
