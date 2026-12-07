"""A tiny synthetic TrueType font for the rasteriser and menu tests.

Glyph 0 is .notdef (empty), glyph 1 is a filled square, glyph 2 is a composite
of glyph 1 shifted right. 1000 units per em, ascent 800, descent 200.
"""

import struct

UNITS_PER_EM = 1000
ASCENT = 800
DESCENT = 200
ADVANCE = 600
SQUARE = (100, 0, 500, 400)  # x0, y0, x1, y1 in font units


def _table_directory(tables):
    tags = sorted(tables)
    offset = 12 + 16 * len(tags)
    header = struct.pack(">IHHHH", 0x00010000, len(tags), 0, 0, 0)
    directory = b""
    body = b""
    for tag in tags:
        data = tables[tag]
        directory += struct.pack(">4sIII", tag.encode("latin-1"), 0, offset + len(body), len(data))
        body += data + b"\x00" * (-len(data) % 4)
    return header + directory + body


def _simple_square():
    x0, y0, x1, y1 = SQUARE
    points = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]  # clockwise in y-up font space
    data = struct.pack(">hhhhh", 1, x0, y0, x1, y1)
    data += struct.pack(">H", 3) + struct.pack(">H", 0)  # endPts, no instructions
    data += bytes([0x01] * 4)  # on-curve, long coordinates
    previous = 0
    for x, _ in points:
        data += struct.pack(">h", x - previous)
        previous = x
    previous = 0
    for _, y in points:
        data += struct.pack(">h", y - previous)
        previous = y
    return data


def _composite(shift):
    x0, y0, x1, y1 = SQUARE
    # ARG_1_AND_2_ARE_WORDS | ARGS_ARE_XY_VALUES, last component.
    return struct.pack(">hhhhh", -1, x0 + shift, y0, x1 + shift, y1) + struct.pack(">HHhh", 0x0003, 1, shift, 0)


def _cmap(mapping):
    codes = sorted(mapping)
    segments = [(code, code) for code in codes] + [(0xFFFF, 0xFFFF)]
    count = len(segments)

    def delta(code):
        # Signed 16-bit idDelta so that (code + delta) & 0xFFFF is the glyph; the
        # terminating 0xFFFF segment maps to glyph 0.
        glyph = mapping.get(code, 0)
        return ((glyph - code + 0x8000) % 0x10000) - 0x8000

    ends = b"".join(struct.pack(">H", end) for _, end in segments)
    starts = b"".join(struct.pack(">H", start) for start, _ in segments)
    deltas = b"".join(struct.pack(">h", delta(start)) for start, _ in segments)
    ranges = b"\x00\x00" * count
    sub = ends + b"\x00\x00" + starts + deltas + ranges
    table4 = struct.pack(">HHH", 4, 14 + len(sub), 0) + struct.pack(">HHHH", 2 * count, 0, 0, 0) + sub
    return struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12) + table4


def make_font(chars="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz /", composite_char="#", advance=ADVANCE):
    """Every char in `chars` maps to the square (glyph 1); composite_char maps to glyph 2."""
    glyphs = [b"", _simple_square(), _composite(ADVANCE // 2)]
    glyf = b""
    offsets = []
    for glyph in glyphs:
        offsets.append(len(glyf))
        glyf += glyph + b"\x00" * (len(glyph) % 2)
    offsets.append(len(glyf))
    mapping = {ord(c): 1 for c in chars}
    if composite_char:
        mapping[ord(composite_char)] = 2
    head = bytearray(54)
    struct.pack_into(">H", head, 18, UNITS_PER_EM)
    struct.pack_into(">h", head, 50, 1)  # long loca
    hhea = bytearray(36)
    struct.pack_into(">hh", hhea, 4, ASCENT, -DESCENT)
    struct.pack_into(">H", hhea, 34, len(glyphs))
    os2 = bytearray(78)
    struct.pack_into(">HH", os2, 74, ASCENT, DESCENT)
    tables = {
        "head": bytes(head),
        "hhea": bytes(hhea),
        "maxp": struct.pack(">IH", 0x00005000, len(glyphs)),
        "hmtx": b"".join(struct.pack(">Hh", advance if i else 0, 0) for i in range(len(glyphs))),
        "cmap": _cmap(mapping),
        "loca": b"".join(struct.pack(">I", o) for o in offsets),
        "glyf": glyf,
        "OS/2": bytes(os2),
    }
    return _table_directory(tables)
