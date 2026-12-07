"""Minimal TrueType reader and 1-bit text rasteriser, standard library only.

Enough of the format to draw short labels with a game's own font: the table
directory, head/hhea/maxp/hmtx/OS-2 metrics, cmap formats 4 and 12, loca and
glyf (simple and composite glyphs). Outlines are flattened and filled with a
non-zero winding rule using 4x4 supersampling per pixel; a pixel is on when
at least half of its samples are inside. No hinting and no kerning.
"""

import struct


class FontError(ValueError):
    """Raised when a font cannot be read or a character has no glyph."""


class TrueTypeFont:
    def __init__(self, data):
        if data[:4] not in (b"\x00\x01\x00\x00", b"true"):
            raise FontError("not a TrueType (glyf) font")
        self.data = data
        count = struct.unpack(">H", data[4:6])[0]
        self.tables = {}
        for i in range(count):
            tag, _, offset, length = struct.unpack(">4sIII", data[12 + 16 * i:28 + 16 * i])
            self.tables[tag.decode("latin-1")] = (offset, length)
        for required in ("head", "hhea", "maxp", "hmtx", "cmap", "loca", "glyf"):
            if required not in self.tables:
                raise FontError(f"font has no '{required}' table")
        head = self._table("head")
        self.units_per_em = struct.unpack(">H", head[18:20])[0]
        self.long_loca = struct.unpack(">h", head[50:52])[0] == 1
        self.glyph_count = struct.unpack(">H", self._table("maxp")[4:6])[0]
        hhea = self._table("hhea")
        ascender, descender = struct.unpack(">hh", hhea[4:8])
        self.metric_count = struct.unpack(">H", hhea[34:36])[0]
        if "OS/2" in self.tables:
            os2 = self._table("OS/2")
            # GDI positions text on the Windows ascent/descent.
            self.ascent, self.descent = struct.unpack(">HH", os2[74:78])
        else:
            self.ascent, self.descent = ascender, -descender
        self.cmap = self._read_cmap()

    def _table(self, tag):
        offset, length = self.tables[tag]
        return self.data[offset:offset + length]

    def _read_cmap(self):
        cmap = self._table("cmap")
        count = struct.unpack(">H", cmap[2:4])[0]
        best = None
        for i in range(count):
            platform, encoding, offset = struct.unpack(">HHI", cmap[4 + 8 * i:12 + 8 * i])
            fmt = struct.unpack(">H", cmap[offset:offset + 2])[0]
            if platform == 3 and encoding in (1, 10) and fmt in (4, 12):
                if best is None or fmt == 12:
                    best = (fmt, offset)
            elif platform == 0 and fmt in (4, 12) and best is None:
                best = (fmt, offset)
        if best is None:
            raise FontError("font has no Unicode cmap (format 4 or 12)")
        fmt, offset = best
        mapping = {}
        if fmt == 4:
            seg_count = struct.unpack(">H", cmap[offset + 6:offset + 8])[0] // 2
            ends = offset + 14
            starts = ends + 2 * seg_count + 2
            deltas = starts + 2 * seg_count
            ranges = deltas + 2 * seg_count
            for s in range(seg_count):
                end = struct.unpack(">H", cmap[ends + 2 * s:ends + 2 * s + 2])[0]
                start = struct.unpack(">H", cmap[starts + 2 * s:starts + 2 * s + 2])[0]
                delta = struct.unpack(">h", cmap[deltas + 2 * s:deltas + 2 * s + 2])[0]
                range_offset = struct.unpack(">H", cmap[ranges + 2 * s:ranges + 2 * s + 2])[0]
                for code in range(start, min(end, 0xFFFE) + 1):
                    if range_offset == 0:
                        glyph = (code + delta) & 0xFFFF
                    else:
                        where = ranges + 2 * s + range_offset + 2 * (code - start)
                        glyph = struct.unpack(">H", cmap[where:where + 2])[0]
                        if glyph:
                            glyph = (glyph + delta) & 0xFFFF
                    if glyph:
                        mapping[code] = glyph
        else:
            groups = struct.unpack(">I", cmap[offset + 12:offset + 16])[0]
            for g in range(groups):
                start, end, first = struct.unpack(">III", cmap[offset + 16 + 12 * g:offset + 28 + 12 * g])
                for code in range(start, end + 1):
                    mapping[code] = first + code - start
        return mapping

    def glyph_index(self, char):
        glyph = self.cmap.get(ord(char))
        if glyph is None:
            raise FontError(f"font has no glyph for {char!r}")
        return glyph

    def advance(self, glyph):
        hmtx = self._table("hmtx")
        index = min(glyph, self.metric_count - 1)
        return struct.unpack(">H", hmtx[4 * index:4 * index + 2])[0]

    def _glyph_range(self, glyph):
        loca = self._table("loca")
        if self.long_loca:
            start, end = struct.unpack(">II", loca[4 * glyph:4 * glyph + 8])
        else:
            start, end = (2 * v for v in struct.unpack(">HH", loca[2 * glyph:2 * glyph + 4]))
        return start, end

    def contours(self, glyph, depth=0):
        """List of contours, each a list of (x, y, on_curve) in font units."""
        if depth > 8:
            raise FontError("composite glyph nesting too deep")
        start, end = self._glyph_range(glyph)
        if start == end:
            return []
        offset = self.tables["glyf"][0] + start
        data = self.data
        count = struct.unpack(">h", data[offset:offset + 2])[0]
        pos = offset + 10
        if count >= 0:
            ends = struct.unpack(f">{count}H", data[pos:pos + 2 * count])
            pos += 2 * count
            instruction_length = struct.unpack(">H", data[pos:pos + 2])[0]
            pos += 2 + instruction_length
            total = ends[-1] + 1 if count else 0
            flags = []
            while len(flags) < total:
                flag = data[pos]
                pos += 1
                flags.append(flag)
                if flag & 0x08:
                    repeat = data[pos]
                    pos += 1
                    flags.extend([flag] * repeat)
            coords = []
            for short_bit, same_bit in ((0x02, 0x10), (0x04, 0x20)):
                values = []
                value = 0
                for flag in flags[:total]:
                    if flag & short_bit:
                        delta = data[pos]
                        pos += 1
                        value += delta if flag & same_bit else -delta
                    elif not flag & same_bit:
                        value += struct.unpack(">h", data[pos:pos + 2])[0]
                        pos += 2
                    values.append(value)
                coords.append(values)
            points = [(coords[0][i], coords[1][i], bool(flags[i] & 1)) for i in range(total)]
            result = []
            first = 0
            for last in ends:
                result.append(points[first:last + 1])
                first = last + 1
            return result
        result = []
        while True:
            flags, component = struct.unpack(">HH", data[pos:pos + 4])
            pos += 4
            if flags & 0x0001:
                arg1, arg2 = struct.unpack(">hh", data[pos:pos + 4])
                pos += 4
            else:
                arg1, arg2 = struct.unpack(">bb", data[pos:pos + 2])
                pos += 2
            if not flags & 0x0002:
                raise FontError("composite glyphs anchored by point numbers are not supported")
            a, b, c, d = 1.0, 0.0, 0.0, 1.0
            if flags & 0x0008:
                a = d = struct.unpack(">h", data[pos:pos + 2])[0] / 16384.0
                pos += 2
            elif flags & 0x0040:
                a, d = (v / 16384.0 for v in struct.unpack(">hh", data[pos:pos + 4]))
                pos += 4
            elif flags & 0x0080:
                a, b, c, d = (v / 16384.0 for v in struct.unpack(">hhhh", data[pos:pos + 8]))
                pos += 8
            for contour in self.contours(component, depth + 1):
                result.append([(a * x + c * y + arg1, b * x + d * y + arg2, on) for x, y, on in contour])
            if not flags & 0x0020:
                return result


def _flatten(contour, steps=8):
    """Quadratic B-spline contour -> closed polygon (list of (x, y))."""
    if not contour:
        return []
    points = list(contour)
    # Start on an on-curve point, inserting an implied one if none exists.
    start = next((i for i, p in enumerate(points) if p[2]), None)
    if start is None:
        a, b = points[0], points[1]
        points.insert(1, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, True))
        start = 1
    points = points[start:] + points[:start]
    expanded = []
    for i, point in enumerate(points):
        previous = points[i - 1]
        if not point[2] and not previous[2]:
            expanded.append(((point[0] + previous[0]) / 2, (point[1] + previous[1]) / 2, True))
        expanded.append(point)
    polygon = []
    count = len(expanded)
    i = 0
    current = expanded[0]
    polygon.append((current[0], current[1]))
    while i < count:
        nxt = expanded[(i + 1) % count]
        if nxt[2]:
            polygon.append((nxt[0], nxt[1]))
            i += 1
        else:
            end = expanded[(i + 2) % count]
            for s in range(1, steps + 1):
                t = s / steps
                u = 1 - t
                polygon.append((u * u * current[0] + 2 * u * t * nxt[0] + t * t * end[0],
                                u * u * current[1] + 2 * u * t * nxt[1] + t * t * end[1]))
            i += 2
        current = expanded[i % count]
    return polygon


def fill_polygons(polygons, width, height, samples=4):
    """Rasterise pixel-space polygons (non-zero winding) into a width x height list of row lists of bools."""
    edges = []
    for polygon in polygons:
        for i in range(len(polygon)):
            x0, y0 = polygon[i - 1]
            x1, y1 = polygon[i]
            if y0 != y1:
                edges.append((x0, y0, x1, y1))
    coverage = [[0] * width for _ in range(height)]
    for py in range(height):
        for sy in range(samples):
            y = py + (sy + 0.5) / samples
            crossings = []
            for x0, y0, x1, y1 in edges:
                if (y0 <= y < y1) or (y1 <= y < y0):
                    crossings.append((x0 + (y - y0) * (x1 - x0) / (y1 - y0), 1 if y1 > y0 else -1))
            if not crossings:
                continue
            crossings.sort()
            row = coverage[py]
            winding = 0
            for index, (x, direction) in enumerate(crossings[:-1]):
                winding += direction
                if winding == 0:
                    continue
                span_end = crossings[index + 1][0]
                first = max(0, int((x * samples) - 0.5) - 1)
                last = min(width * samples - 1, int(span_end * samples + 0.5) + 1)
                for sx in range(first, last + 1):
                    centre = (sx + 0.5) / samples
                    if x <= centre < span_end:
                        row[sx // samples] += 1
    threshold = samples * samples / 2
    return [[value >= threshold for value in row] for row in coverage]


class TextBitmap:
    """A rendered line of text: mask[y][x] is True where ink is."""

    def __init__(self, width, height, baseline, mask):
        self.width = width
        self.height = height
        self.baseline = baseline
        self.mask = mask

    def ink_bounds(self):
        """(left, top, right, bottom) of the inked pixels, exclusive right/bottom, or None."""
        xs = [x for row in self.mask for x, on in enumerate(row) if on]
        ys = [y for y, row in enumerate(self.mask) if any(row)]
        if not xs:
            return None
        return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def render_text(font, text, pixels_per_em):
    """Lay out text with the font's advance widths and rasterise it.

    The box is ceil(advance sum) wide and ceil((ascent + descent) * scale)
    tall, with the baseline at round(ascent * scale), like a GDI text cell.
    """
    scale = pixels_per_em / font.units_per_em
    baseline = round(font.ascent * scale)
    height = int(-(-(font.ascent + font.descent) * scale // 1))
    pen = 0.0
    polygons = []
    for char in text:
        glyph = font.glyph_index(char)
        for contour in font.contours(glyph):
            polygon = _flatten(contour)
            polygons.append([(pen + x * scale, baseline - y * scale) for x, y in polygon])
        pen += font.advance(glyph) * scale
    width = max(1, int(-(-pen // 1)))
    return TextBitmap(width, height, baseline, fill_polygons(polygons, width, height))
