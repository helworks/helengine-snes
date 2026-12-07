import struct
import unittest
import zlib

from tools import png_codec


def _chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _filter_row(kind, line, previous, bpp):
    out = bytearray()
    for i, value in enumerate(line):
        a = line[i - bpp] if i >= bpp else 0
        b = previous[i]
        c = previous[i - bpp] if i >= bpp else 0
        predictor = {0: 0, 1: a, 2: b, 3: (a + b) >> 1, 4: _paeth(a, b, c)}[kind]
        out.append((value - predictor) & 0xFF)
    return bytes([kind]) + bytes(out)


def make_png(width, height, colour_type, pixels, filters=None, extra_chunks=(), depth=8, interlace=0):
    """Build a PNG with explicit per-row filters, independent of the codec under test."""
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour_type]
    stride = width * bpp
    raw = bytearray()
    previous = bytes(stride)
    for y in range(height):
        line = pixels[y * stride:(y + 1) * stride]
        kind = filters[y % len(filters)] if filters else 0
        raw += _filter_row(kind, line, previous, bpp)
        previous = line
    body = _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour_type, 0, 0, interlace))
    for kind, data in extra_chunks:
        body += _chunk(kind, data)
    return png_codec.SIGNATURE + body + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b"")


class PngCodecTests(unittest.TestCase):
    def test_every_filter_type_decodes_rgba(self):
        width, height = 5, 10
        pixels = bytes((x * 37 + y * 11 + k * 59) & 0xFF for y in range(height) for x in range(width) for k in range(4))
        data = make_png(width, height, 6, pixels, filters=[0, 1, 2, 3, 4])
        self.assertEqual(png_codec.read_png_rgba(data), (width, height, pixels))

    def test_rgb_gains_opaque_alpha(self):
        data = make_png(2, 1, 2, bytes([1, 2, 3, 4, 5, 6]), filters=[4])
        self.assertEqual(png_codec.read_png_rgba(data)[2], bytes([1, 2, 3, 255, 4, 5, 6, 255]))

    def test_palette_with_transparency(self):
        palette = bytes([10, 20, 30, 40, 50, 60])
        data = make_png(2, 1, 3, bytes([1, 0]), extra_chunks=[(b"PLTE", palette), (b"tRNS", b"\x80")])
        self.assertEqual(png_codec.read_png_rgba(data)[2], bytes([40, 50, 60, 255, 10, 20, 30, 128]))

    def test_grey_and_grey_alpha(self):
        self.assertEqual(png_codec.read_png_rgba(make_png(1, 1, 0, b"\x07"))[2], b"\x07\x07\x07\xFF")
        self.assertEqual(png_codec.read_png_rgba(make_png(1, 1, 4, b"\x07\x09"))[2], b"\x07\x07\x07\x09")

    def test_encoder_round_trips_through_decoder(self):
        rgb = bytes(range(256)) * 3
        width, height = 16, 16
        decoded = png_codec.read_png_rgba(png_codec.encode_png_rgb(width, height, rgb))
        self.assertEqual(decoded[:2], (width, height))
        self.assertEqual(bytes(b for i, b in enumerate(decoded[2]) if i % 4 != 3), rgb)

    def test_encoder_is_deterministic(self):
        rgb = bytes(range(48))
        self.assertEqual(png_codec.encode_png_rgb(4, 4, rgb), png_codec.encode_png_rgb(4, 4, rgb))

    def test_rejects_corrupt_crc(self):
        data = bytearray(make_png(1, 1, 2, b"\x01\x02\x03"))
        data[20] ^= 0xFF  # inside IHDR body
        with self.assertRaises(png_codec.PngError):
            png_codec.read_png_rgba(bytes(data))

    def test_rejects_unsupported_formats(self):
        with self.assertRaises(png_codec.PngError):
            png_codec.read_png_rgba(make_png(1, 1, 2, b"\x01\x02\x03", interlace=1))
        with self.assertRaises(png_codec.PngError):
            png_codec.read_png_rgba(make_png(1, 1, 0, b"\x01", depth=16))
        with self.assertRaises(png_codec.PngError):
            png_codec.read_png_rgba(b"GIF89a")


if __name__ == "__main__":
    unittest.main()
