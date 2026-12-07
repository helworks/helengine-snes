"""Convert an image into SNES background data: palette, 4bpp tiles and a 32x32 tilemap.

Host-side asset pipeline for the SNES port, standard library only. The
`splash` command composes the Demo Disc splash exactly like the Demo Disc
scene factory (a square logo sized to 90 percent of the screen height, centred
on a black background), reduces it to one 16-colour BGR555 palette, cuts the
256x224 screen into deduplicated 8x8 tiles (horizontal/vertical flips
included) and writes:

- `splash_palette.inc`: CGRAM words (BGR555), 16 per palette
- `splash_tiles.inc`: VRAM bytes, SNES planar 4bpp, 32 bytes per tile
- `splash_tilemap.inc`: 32x32 tilemap words for BG1
- `splash_reference.png`: 256x224 RGB render decoded back from the three
  files above, i.e. exactly what the PPU should show at full brightness
- `splash_manifest.json`: source hash, layout and the resulting counts

Anything the hardware cannot represent (a tile whose colours no single
palette covers, more than 8 palettes, a palette over 16 colours, more unique
tiles than the tilemap can address) raises ConversionError instead of being
degraded silently.
"""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools.png_codec import encode_png_rgb, read_png_rgba  # noqa: E402
else:
    from .png_codec import encode_png_rgb, read_png_rgba

SCREEN_WIDTH = 256
SCREEN_HEIGHT = 224
TILE_SIZE = 8
MAP_COLUMNS = 32
MAP_ROWS = 32
BYTES_PER_TILE = 32
COLOURS_PER_PALETTE = 16
MAX_PALETTES = 8
# Tilemap entries carry a 10-bit character number.
MAX_TILES = 1024

TILEMAP_HFLIP = 0x4000
TILEMAP_VFLIP = 0x8000

# Demo Disc splash: HelenOfCodeSplashSceneFactory sizes the square logo to
# Math.Round(canvasHeight * 0.9) and centres it on an opaque black background.
SPLASH_LOGO_HEIGHT_FRACTION = 0.9
SPLASH_BACKGROUND_RGB = (0, 0, 0)


class ConversionError(ValueError):
    """The image cannot be represented with the requested SNES background format."""


# --- colour helpers --------------------------------------------------------

def rgb888_to_bgr555(rgb):
    r, g, b = rgb
    return (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10)


def bgr555_to_rgb888(word):
    """Expand BGR555 to 8-bit RGB the way the emulator's default filter does: c << 3 | c >> 2."""
    r, g, b = word & 0x1F, (word >> 5) & 0x1F, (word >> 10) & 0x1F
    return ((r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2))


def _five_bit(word):
    return (word & 0x1F, (word >> 5) & 0x1F, (word >> 10) & 0x1F)


def _composite(r, g, b, a, background):
    """Straight-alpha 'over' onto an opaque background colour, rounded to 8 bits."""
    return tuple((c * a + bg * (255 - a) + 127) // 255 for c, bg in zip((r, g, b), background))


# --- image reduction -------------------------------------------------------

def _box_taps(source, target):
    """For each target sample, the (source index, weight) pairs of an exact area average."""
    scale = source / target
    taps = []
    for index in range(target):
        start = index * scale
        end = (index + 1) * scale
        row = []
        position = int(start)
        while position < end and position < source:
            weight = min(end, position + 1) - max(start, position)
            if weight > 1e-12:
                row.append((position, weight / scale))
            position += 1
        taps.append(row)
    return taps


def downscale_over_background(width, height, rgba, out_width, out_height, background=SPLASH_BACKGROUND_RGB):
    """Composite RGBA onto `background` and area-average it to out_width x out_height.

    Returns a list of (r, g, b) 8-bit tuples in row-major order.
    """
    if len(rgba) != width * height * 4:
        raise ConversionError("RGBA buffer does not match the image size")
    pixels = []
    for sums in _area_sums(width, height, rgba, out_width, out_height):
        coverage = sums[3] / 255.0
        out = []
        for k in range(3):
            value = sums[k] / 255.0 + background[k] * (1.0 - coverage)
            out.append(max(0, min(255, int(value + 0.5))))
        pixels.append(tuple(out))
    return pixels


def _area_sums(width, height, rgba, out_width, out_height):
    """Exact area average of alpha-weighted channels: per output pixel
    [sum(w*a*r), sum(w*a*g), sum(w*a*b), sum(w*a)], row-major."""
    if len(rgba) != width * height * 4:
        raise ConversionError("RGBA buffer does not match the image size")
    x_taps = _box_taps(width, out_width)
    y_taps = _box_taps(height, out_height)
    stride = width * 4
    # Horizontal pass on alpha-weighted channels: sum(w*a*c) and sum(w*a).
    rows = []
    for y in range(height):
        line = rgba[y * stride:(y + 1) * stride]
        alpha = line[3::4]
        weighted = [
            [c * a for c, a in zip(line[0::4], alpha)],
            [c * a for c, a in zip(line[1::4], alpha)],
            [c * a for c, a in zip(line[2::4], alpha)],
            alpha,
        ]
        rows.append([[sum(weighted[k][i] * w for i, w in taps) for taps in x_taps] for k in range(4)])
    result = []
    for taps in y_taps:
        for x in range(out_width):
            result.append([sum(rows[y][k][x] * w for y, w in taps) for k in range(4)])
    return result


def select_palette(rgba, background=SPLASH_BACKGROUND_RGB, colour_count=COLOURS_PER_PALETTE, min_distance=6.0):
    """Pick up to colour_count BGR555 colours from the full-resolution source.

    Index 0 is always the background colour (it is the SNES backdrop). The rest
    are the source's most-covered colours, in coverage order, skipping any
    within `min_distance` (Euclidean, in 5-bit units) of one already chosen.
    Taking the artist's own flat colours keeps the logo crisp; no dithering.
    """
    if not 1 <= colour_count <= COLOURS_PER_PALETTE:
        raise ConversionError(f"colour count {colour_count} must be 1..{COLOURS_PER_PALETTE}")
    raw = Counter(bytes(rgba[i:i + 4]) for i in range(0, len(rgba), 4))
    coverage = Counter()
    for (r, g, b, a), count in ((tuple(key), value) for key, value in raw.items()):
        coverage[rgb888_to_bgr555(_composite(r, g, b, a, background))] += count
    chosen = [rgb888_to_bgr555(background)]
    limit = min_distance * min_distance
    for word, _ in sorted(coverage.items(), key=lambda item: (-item[1], item[0])):
        if len(chosen) >= colour_count:
            break
        candidate = _five_bit(word)
        if all(sum((p - q) ** 2 for p, q in zip(candidate, _five_bit(other))) >= limit for other in chosen):
            chosen.append(word)
    return chosen


def quantise(pixels, palette):
    """Map 8-bit RGB pixels to the nearest palette colour (BGR555). Ties go to the lower index."""
    expanded = [bgr555_to_rgb888(word) for word in palette]
    cache = {}
    result = []
    for pixel in pixels:
        word = cache.get(pixel)
        if word is None:
            best = min(range(len(expanded)),
                       key=lambda i: (sum((p - q) ** 2 for p, q in zip(pixel, expanded[i])), i))
            word = cache[pixel] = palette[best]
        result.append(word)
    return result


def splash_layout(screen_width=SCREEN_WIDTH, screen_height=SCREEN_HEIGHT, fraction=SPLASH_LOGO_HEIGHT_FRACTION):
    """(size, x, y) of the square logo, using the Demo Disc factory's own rounding."""
    size = int(round(screen_height * fraction))
    return size, (screen_width - size) // 2, (screen_height - size) // 2


def compose_screen(logo, logo_size, x, y, background_word):
    """Place a logo_size x logo_size BGR555 image at (x, y) on a 256x224 background."""
    screen = [background_word] * (SCREEN_WIDTH * SCREEN_HEIGHT)
    if x < 0 or y < 0 or x + logo_size > SCREEN_WIDTH or y + logo_size > SCREEN_HEIGHT:
        raise ConversionError(f"logo {logo_size}px at ({x}, {y}) does not fit on {SCREEN_WIDTH}x{SCREEN_HEIGHT}")
    for row in range(logo_size):
        start = (y + row) * SCREEN_WIDTH + x
        screen[start:start + logo_size] = logo[row * logo_size:(row + 1) * logo_size]
    return screen


# --- SNES tile format ------------------------------------------------------

def encode_tile_4bpp(indices):
    """64 palette indices (row-major) -> 32 bytes: rows of (plane0, plane1), then rows of (plane2, plane3)."""
    if len(indices) != 64:
        raise ConversionError("a tile has exactly 64 pixels")
    data = bytearray(BYTES_PER_TILE)
    for row in range(8):
        planes = [0, 0, 0, 0]
        for column in range(8):
            value = indices[row * 8 + column]
            if not 0 <= value < COLOURS_PER_PALETTE:
                raise ConversionError(f"palette index {value} does not fit in 4 bits")
            bit = 0x80 >> column
            for plane in range(4):
                if value & (1 << plane):
                    planes[plane] |= bit
        data[2 * row] = planes[0]
        data[2 * row + 1] = planes[1]
        data[16 + 2 * row] = planes[2]
        data[16 + 2 * row + 1] = planes[3]
    return bytes(data)


def decode_tile_4bpp(data):
    """Inverse of encode_tile_4bpp."""
    indices = []
    for row in range(8):
        planes = (data[2 * row], data[2 * row + 1], data[16 + 2 * row], data[17 + 2 * row])
        for column in range(8):
            bit = 0x80 >> column
            indices.append(sum(1 << plane for plane in range(4) if planes[plane] & bit))
    return indices


def _hflip(indices):
    return tuple(indices[row * 8 + 7 - column] for row in range(8) for column in range(8))


def _vflip(indices):
    return tuple(indices[(7 - row) * 8 + column] for row in range(8) for column in range(8))


class BackgroundData:
    """Encoded background: palette words, tile bytes and tilemap words."""

    def __init__(self, palettes, tiles, tilemap, flipped_entries):
        self.palettes = palettes          # list of palettes, each a list of 16 BGR555 words
        self.tiles = tiles                # list of 32-byte tiles; tile 0 is blank
        self.tilemap = tilemap            # 1024 tilemap words
        self.flipped_entries = flipped_entries

    def palette_words(self, component=None):
        """CGRAM words; for pair-keyed palettes pick one component (0 idle, 1 selected)."""
        if component is None:
            return [word for palette in self.palettes for word in palette]
        return [key[component] for palette in self.palettes for key in palette]

    def tile_bytes(self):
        return b"".join(self.tiles)

    def tilemap_bytes(self):
        return b"".join(word.to_bytes(2, "little") for word in self.tilemap)

    def palette_bytes(self):
        return b"".join(word.to_bytes(2, "little") for word in self.palette_words())


def encode_background(screen, palettes, max_tiles=MAX_TILES, use_flips=True, tile_palette=None):
    """Encode a 256x224 screen for a 4bpp BG with a 32x32 tilemap.

    `palettes` is a list of 1..8 palettes; each entry 0 must be the shared
    backdrop colour, which every tile shows through index 0. Colours are
    BGR555 words, or any hashable key (the menu uses (idle, selected) word
    pairs) as long as screen and palettes agree. Each 8x8 tile uses the
    first palette containing all its colours, unless `tile_palette(column,
    row)` returns a palette number, in which case that palette must cover the
    tile. Map rows below the visible 224 lines use the blank tile 0.
    """
    if len(screen) != SCREEN_WIDTH * SCREEN_HEIGHT:
        raise ConversionError(f"screen must be {SCREEN_WIDTH}x{SCREEN_HEIGHT}")
    if not 1 <= len(palettes) <= MAX_PALETTES:
        raise ConversionError(f"{len(palettes)} palettes requested; a 4bpp BG can use 1..{MAX_PALETTES}")
    backdrop = palettes[0][0] if palettes[0] else None
    lookups = []
    for number, palette in enumerate(palettes):
        if not 1 <= len(palette) <= COLOURS_PER_PALETTE:
            raise ConversionError(f"palette {number} has {len(palette)} colours; a 4bpp palette holds 1..{COLOURS_PER_PALETTE}")
        if palette[0] != backdrop:
            raise ConversionError(f"palette {number} entry 0 is not the shared backdrop colour")
        lookup = {}
        for index, word in enumerate(palette):
            if isinstance(word, int) and not 0 <= word <= 0x7FFF:
                raise ConversionError(f"palette {number} colour 0x{word:X} is not BGR555")
            lookup.setdefault(word, index)
        lookups.append(lookup)

    blank = (0,) * 64
    tiles = [encode_tile_4bpp(blank)]
    known = {(blank, 0): 0}
    tilemap = []
    flipped = 0
    for map_row in range(MAP_ROWS):
        for map_column in range(MAP_COLUMNS):
            if (map_row + 1) * TILE_SIZE > SCREEN_HEIGHT:
                tilemap.append(0)
                continue
            words = [screen[(map_row * 8 + y) * SCREEN_WIDTH + map_column * 8 + x]
                     for y in range(8) for x in range(8)]
            colours = set(words)
            forced = tile_palette(map_column, map_row) if tile_palette else None
            if forced is not None:
                if not 0 <= forced < len(lookups):
                    raise ConversionError(f"tile at column {map_column}, row {map_row} is assigned missing palette {forced}")
                palette_number = forced if colours.issubset(lookups[forced]) else None
            else:
                palette_number = next((n for n, lookup in enumerate(lookups) if colours.issubset(lookup)), None)
            if palette_number is None:
                names = ", ".join(f"0x{w:04X}" if isinstance(w, int) else repr(w) for w in sorted(colours, key=repr))
                where = f"palette {forced}" if forced is not None else "single palette"
                raise ConversionError(
                    f"tile at column {map_column}, row {map_row} uses {len(colours)} colours "
                    f"({names}) that no {where} covers")
            indices = tuple(lookups[palette_number][w] for w in words)
            variants = [(indices, 0)]
            if use_flips:
                h = _hflip(indices)
                v = _vflip(indices)
                variants += [(h, TILEMAP_HFLIP), (v, TILEMAP_VFLIP), (_vflip(h), TILEMAP_HFLIP | TILEMAP_VFLIP)]
            entry = None
            for variant, flags in variants:
                number = known.get((variant, palette_number))
                if number is not None:
                    entry = number | flags
                    if flags:
                        flipped += 1
                    break
            if entry is None:
                number = len(tiles)
                if number >= max_tiles:
                    raise ConversionError(
                        f"more than {max_tiles} unique tiles needed (ran out at column {map_column}, row {map_row}); "
                        "the image has too much detail for one 4bpp background")
                tiles.append(encode_tile_4bpp(indices))
                known[(indices, palette_number)] = number
                entry = number
            tilemap.append(entry | (palette_number << 10))
    padded = [list(p) + [backdrop] * (COLOURS_PER_PALETTE - len(p)) for p in palettes]
    return BackgroundData(padded, tiles, tilemap, flipped)


def render_background(palette_words, tile_bytes, tilemap):
    """Decode palette/tiles/tilemap the way the PPU does (BG1, scroll so map row 0 is the
    first visible line, full brightness) and return 256x224 RGB bytes."""
    if len(tile_bytes) % BYTES_PER_TILE:
        raise ConversionError("tile data is not a whole number of 4bpp tiles")
    decoded = [decode_tile_4bpp(tile_bytes[i:i + BYTES_PER_TILE]) for i in range(0, len(tile_bytes), BYTES_PER_TILE)]
    colours = [bgr555_to_rgb888(word) for word in palette_words]
    out = bytearray(SCREEN_WIDTH * SCREEN_HEIGHT * 3)
    for y in range(SCREEN_HEIGHT):
        for x in range(SCREEN_WIDTH):
            entry = tilemap[(y // 8) * MAP_COLUMNS + x // 8]
            tile = decoded[entry & 0x3FF]
            tx, ty = x % 8, y % 8
            if entry & TILEMAP_HFLIP:
                tx = 7 - tx
            if entry & TILEMAP_VFLIP:
                ty = 7 - ty
            index = tile[ty * 8 + tx]
            # Index 0 is transparent and shows the backdrop, CGRAM entry 0.
            colour = colours[0] if index == 0 else colours[((entry >> 10) & 7) * COLOURS_PER_PALETTE + index]
            out[(y * SCREEN_WIDTH + x) * 3:(y * SCREEN_WIDTH + x) * 3 + 3] = bytes(colour)
    return bytes(out)


def screen_to_rgb(screen):
    return b"".join(bytes(bgr555_to_rgb888(word)) for word in screen)


# --- outputs ---------------------------------------------------------------

def format_include(values, width, per_line, comment):
    """C/C++ initializer list body, deterministic, LF line endings."""
    digits = 4 if width == 2 else 2
    lines = [f"// {comment}", "// Generated by tools/snes_background.py; do not edit."]
    for start in range(0, len(values), per_line):
        lines.append(", ".join(f"0x{v:0{digits}X}" for v in values[start:start + per_line]) + ",")
    return "\n".join(lines) + "\n"


def convert_splash(source_bytes, source_name, colour_count=COLOURS_PER_PALETTE, min_distance=6.0, max_tiles=MAX_TILES):
    """Run the whole splash pipeline in memory. Returns (BackgroundData, reference_rgb, manifest dict)."""
    width, height, rgba = read_png_rgba(source_bytes)
    size, x, y = splash_layout()
    palette = select_palette(rgba, SPLASH_BACKGROUND_RGB, colour_count, min_distance)
    logo = quantise(downscale_over_background(width, height, rgba, size, size, SPLASH_BACKGROUND_RGB), palette)
    screen = compose_screen(logo, size, x, y, palette[0])
    data = encode_background(screen, [palette], max_tiles=max_tiles)
    reference = render_background(data.palette_words(), data.tile_bytes(), data.tilemap)
    if reference != screen_to_rgb(screen):
        raise ConversionError("decoded tiles do not reproduce the quantised screen (encoder bug)")
    manifest = {
        "source": {"file": source_name, "sha256": hashlib.sha256(source_bytes).hexdigest(), "width": width, "height": height},
        "layout": {"screen": [SCREEN_WIDTH, SCREEN_HEIGHT], "logoSize": size, "logoX": x, "logoY": y,
                   "background": "#000000", "logoHeightFraction": SPLASH_LOGO_HEIGHT_FRACTION},
        "reduction": {"resample": "area average over black", "palette": "most-covered source colours",
                      "minDistance5Bit": min_distance, "dither": "none"},
        "bgMode": 1, "bitsPerPixel": 4,
        "palettes": len(data.palettes),
        "colours": [f"0x{w:04X}" for w in palette],
        "tiles": len(data.tiles),
        "flippedTilemapEntries": data.flipped_entries,
        "bytes": {"palette": len(data.palette_bytes()), "tiles": len(data.tile_bytes()), "tilemap": len(data.tilemap_bytes())},
        "referenceRgbSha256": hashlib.sha256(reference).hexdigest(),
    }
    return data, reference, manifest


def write_splash_outputs(out_dir, data, reference, manifest):
    os.makedirs(out_dir, exist_ok=True)
    source = manifest["source"]["file"]
    files = {
        "splash_palette.inc": format_include(data.palette_words(), 2, 8, f"CGRAM BGR555 words, {len(data.palettes)} palette(s), from {source}"),
        "splash_tiles.inc": format_include(list(data.tile_bytes()), 1, 16, f"{len(data.tiles)} SNES 4bpp tiles, from {source}"),
        "splash_tilemap.inc": format_include(data.tilemap, 2, 16, f"32x32 BG tilemap words, from {source}"),
        "splash_manifest.json": json.dumps(manifest, indent=2, sort_keys=True) + "\n",
    }
    for name, text in files.items():
        with open(os.path.join(out_dir, name), "w", encoding="ascii", newline="\n") as handle:
            handle.write(text)
    with open(os.path.join(out_dir, "splash_reference.png"), "wb") as handle:
        handle.write(encode_png_rgb(SCREEN_WIDTH, SCREEN_HEIGHT, reference))


# --- Demo Disc main menu ---------------------------------------------------
#
# The desktop menu (DemoDiscStandardMainMenuSceneFactory, 1280x720) is
# stretched to 256x224 the way the PS1 port's cooked layout stretches it,
# with item rows snapped to whole tiles so each row owns its own palette:
# x * 0.2, y * 0.311. Images (background texels, logo) keep their aspect.

MENU_LABELS = ("Rendering", "Physics", "Games", "Benchmarks", "Options")
MENU_SURFACE = (60, 41, 76)
MENU_SURFACE_ALPHA = 232
MENU_SURFACE_BORDER = (135, 94, 163)
MENU_ACCENT = (201, 147, 255)
MENU_ACCENT_SECONDARY = (118, 219, 209)
MENU_TEXT = (249, 243, 255)
MENU_MUTED_TEXT = (211, 198, 228)
MENU_BACKGROUND_TINT = 192
MENU_FOOTER_TEXT = "MADE BY HELENA / HELEN OF CODE"
MENU_TITLE_LINES = ("HELENGINE", "DEMO DISC")

MENU_PANEL_WIDTH = 104          # 512 * 0.2 = 102.4, snapped to 13 tiles
MENU_ITEM_TOP = 32              # 90 * 0.311 = 28, snapped to tile row 4
MENU_ITEM_HEIGHT = 28           # 96 * 0.311 = 29.9
MENU_ITEM_STEP = 32             # one item per 4 tile rows (14 px spacing -> 4)
MENU_ITEM_LABEL_X = 4           # 20 * 0.2
MENU_ITEM_LABEL_TOP = 3         # 10 * 0.311
MENU_LOGO_SIZE = 137            # 440 * 0.311, square
MENU_LOGO_X = 256 - 9 - MENU_LOGO_SIZE    # right margin 44 * 0.2
MENU_LOGO_Y = 224 - 24 - MENU_LOGO_SIZE   # bottom margin 76 * 0.311
MENU_TITLE_RIGHT = 256 - 9      # right margin 44 * 0.2
MENU_TITLE_TOPS = (9, 29)       # 28 * 0.311 and + 64 * 0.311
MENU_FOOTER_TOP = 209           # bottom 8 * 0.311, height 42 * 0.311
MENU_FOOTER_HEIGHT = 13
MENU_FOOTER_TEXT_X = 4
MENU_FOOTER_TEXT_TOP = 210
# Font sizes (pixels per em) are the Demo Disc's own per-platform sizes for the
# Nintendo DS, the other 256-pixel-wide target: buttons 17, title 13, footer 9.
MENU_BUTTON_PPEM = 17
MENU_TITLE_PPEM = 13
MENU_FOOTER_PPEM = 9

MENU_FIRST_ITEM_PALETTE = 1
MENU_LOGO_PALETTE = 1 + len(MENU_LABELS)
MENU_COLOURS_PER_PALETTE = COLOURS_PER_PALETTE
MENU_MIN_DISTANCE = 3.0


class Canvas:
    """A 256x224 RGB drawing surface with the few primitives the menu needs."""

    def __init__(self, fill=(0, 0, 0)):
        self.pixels = [tuple(fill)] * (SCREEN_WIDTH * SCREEN_HEIGHT)

    def get(self, x, y):
        return self.pixels[y * SCREEN_WIDTH + x]

    def put(self, x, y, rgb):
        if 0 <= x < SCREEN_WIDTH and 0 <= y < SCREEN_HEIGHT:
            self.pixels[y * SCREEN_WIDTH + x] = tuple(rgb)

    def fill_rect(self, x, y, width, height, rgb, alpha=255):
        for py in range(max(0, y), min(SCREEN_HEIGHT, y + height)):
            for px in range(max(0, x), min(SCREEN_WIDTH, x + width)):
                under = self.get(px, py)
                self.put(px, py, tuple((c * alpha + u * (255 - alpha) + 127) // 255 for c, u in zip(rgb, under)))

    def frame_rect(self, x, y, width, height, rgb):
        self.fill_rect(x, y, width, 1, rgb)
        self.fill_rect(x, y + height - 1, width, 1, rgb)
        self.fill_rect(x, y, 1, height, rgb)
        self.fill_rect(x + width - 1, y, 1, height, rgb)

    def blit_area_sums(self, x, y, size, sums):
        """Composite a premultiplied area-averaged image (see _area_sums) over the canvas."""
        for row in range(size):
            for column in range(size):
                s = sums[row * size + column]
                coverage = s[3] / 255.0
                under = self.get(x + column, y + row)
                self.put(x + column, y + row, tuple(
                    max(0, min(255, int(s[k] / 255.0 + under[k] * (1.0 - coverage) + 0.5))) for k in range(3)))

    def draw_text(self, bitmap, x, top, colour, outline=None):
        """Draw a TextBitmap with its box at (x, top); outline is a 1-pixel 8-neighbour ring."""
        mask = bitmap.mask
        if outline is not None:
            for y in range(-1, bitmap.height + 1):
                for xx in range(-1, bitmap.width + 1):
                    inside = 0 <= y < bitmap.height and 0 <= xx < bitmap.width and mask[y][xx]
                    if inside:
                        continue
                    near = any(0 <= y + dy < bitmap.height and 0 <= xx + dx < bitmap.width and mask[y + dy][xx + dx]
                               for dy in (-1, 0, 1) for dx in (-1, 0, 1))
                    if near:
                        self.put(x + xx, top + y, outline)
        for y in range(bitmap.height):
            for xx in range(bitmap.width):
                if mask[y][xx]:
                    self.put(x + xx, top + y, colour)


def menu_item_tile_rows(item):
    first = (MENU_ITEM_TOP + item * MENU_ITEM_STEP) // TILE_SIZE
    return range(first, first + MENU_ITEM_STEP // TILE_SIZE)


def menu_tile_palette(column, row):
    """Palette of each map tile: one per menu item row, one for the logo, 0 elsewhere."""
    if column < MENU_PANEL_WIDTH // TILE_SIZE:
        for item in range(len(MENU_LABELS)):
            if row in menu_item_tile_rows(item):
                return MENU_FIRST_ITEM_PALETTE + item
    logo_columns = range(MENU_LOGO_X // TILE_SIZE, (MENU_LOGO_X + MENU_LOGO_SIZE - 1) // TILE_SIZE + 1)
    logo_rows = range(MENU_LOGO_Y // TILE_SIZE, (MENU_LOGO_Y + MENU_LOGO_SIZE - 1) // TILE_SIZE + 1)
    if column in logo_columns and row in logo_rows:
        return MENU_LOGO_PALETTE
    return 0


def compose_menu(background_texture, logo_sums, fonts, selected):
    """Draw the menu with every item idle (selected=False) or every item selected (True)."""
    tex_width, tex_height, tex_rgba = background_texture
    canvas = Canvas()
    # Background: the menu texture at one texel per pixel around its centre
    # (rotation 0), tinted by the sprite colour 192/255.
    ox = (tex_width - SCREEN_WIDTH) // 2
    oy = (tex_height - SCREEN_HEIGHT) // 2
    for y in range(SCREEN_HEIGHT):
        for x in range(SCREEN_WIDTH):
            i = ((y + oy) % tex_height * tex_width + (x + ox) % tex_width) * 4
            r, g, b, a = tex_rgba[i:i + 4]
            canvas.put(x, y, tuple((c * a // 255 * MENU_BACKGROUND_TINT + 127) // 255 for c in (r, g, b)))
    # Left panel surface (232/255 opaque) with its border; square corners as on N64.
    canvas.fill_rect(0, 0, MENU_PANEL_WIDTH, SCREEN_HEIGHT, MENU_SURFACE, MENU_SURFACE_ALPHA)
    canvas.frame_rect(0, 0, MENU_PANEL_WIDTH, SCREEN_HEIGHT, MENU_SURFACE_BORDER)
    # Decorative logo, bottom right.
    canvas.blit_area_sums(MENU_LOGO_X, MENU_LOGO_Y, MENU_LOGO_SIZE, logo_sums)
    # Item rows: teal fill with purple border when idle, lilac with teal border when selected.
    fill = MENU_ACCENT if selected else MENU_ACCENT_SECONDARY
    border = MENU_ACCENT_SECONDARY if selected else MENU_SURFACE_BORDER
    for item, label in enumerate(MENU_LABELS):
        top = MENU_ITEM_TOP + item * MENU_ITEM_STEP
        canvas.fill_rect(0, top, MENU_PANEL_WIDTH, MENU_ITEM_HEIGHT, fill)
        canvas.frame_rect(0, top, MENU_PANEL_WIDTH, MENU_ITEM_HEIGHT, border)
        canvas.draw_text(fonts["button"][label], MENU_ITEM_LABEL_X, top + MENU_ITEM_LABEL_TOP, MENU_TEXT, MENU_SURFACE_BORDER)
    # Platform info, right aligned top right.
    for line, top, colour in zip(MENU_TITLE_LINES, MENU_TITLE_TOPS, (MENU_TEXT, MENU_MUTED_TEXT)):
        bitmap = fonts["title"][line]
        canvas.draw_text(bitmap, MENU_TITLE_RIGHT - bitmap.width, top, colour, MENU_SURFACE_BORDER)
    # Footer strip with its maker line (static: the desktop marquee is not reproduced).
    canvas.fill_rect(0, MENU_FOOTER_TOP, SCREEN_WIDTH, MENU_FOOTER_HEIGHT, MENU_SURFACE, MENU_SURFACE_ALPHA)
    canvas.fill_rect(0, MENU_FOOTER_TOP, SCREEN_WIDTH, 1, MENU_MUTED_TEXT)
    canvas.fill_rect(0, MENU_FOOTER_TOP + MENU_FOOTER_HEIGHT - 1, SCREEN_WIDTH, 1, MENU_MUTED_TEXT)
    canvas.draw_text(fonts["footer"][MENU_FOOTER_TEXT], MENU_FOOTER_TEXT_X, MENU_FOOTER_TEXT_TOP, MENU_MUTED_TEXT)
    return canvas.pixels


def _distance_squared(a, b):
    return sum((p - q) ** 2 for p, q in zip(a, b))


def select_pair_palette(counts, backdrop, colour_count, min_distance):
    """Greedy coverage-ordered palette over (idle, selected) BGR555 pairs; entry 0 is the backdrop."""
    chosen = [backdrop]
    limit = min_distance * min_distance
    for pair, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        if len(chosen) >= colour_count:
            break
        if all(max(_distance_squared(_five_bit(pair[0]), _five_bit(c[0])),
                   _distance_squared(_five_bit(pair[1]), _five_bit(c[1]))) >= limit for c in chosen):
            chosen.append(pair)
    return chosen


def nearest_pair(pair, palette):
    idle, selected = bgr555_to_rgb888(pair[0]), bgr555_to_rgb888(pair[1])
    return min(palette, key=lambda c: (_distance_squared(idle, bgr555_to_rgb888(c[0]))
                                       + _distance_squared(selected, bgr555_to_rgb888(c[1])), c))


def convert_menu_screens(idle_rgb, selected_rgb, tile_palette=menu_tile_palette, palette_count=MENU_LOGO_PALETTE + 1,
                         item_count=len(MENU_LABELS), max_tiles=MAX_TILES, min_distance=MENU_MIN_DISTANCE):
    """Quantise the idle/selected compositions per palette region and encode them.

    Returns (BackgroundData keyed by (idle, selected) pairs, pair screen).
    Only item palettes may differ between the two states; anything else fails.
    """
    pairs = [(rgb888_to_bgr555(a), rgb888_to_bgr555(b)) for a, b in zip(idle_rgb, selected_rgb)]
    region_counts = [Counter() for _ in range(palette_count)]
    region_of = []
    for index, pair in enumerate(pairs):
        x, y = index % SCREEN_WIDTH, index // SCREEN_WIDTH
        region = tile_palette(x // TILE_SIZE, y // TILE_SIZE)
        if not 0 <= region < palette_count:
            raise ConversionError(f"pixel ({x}, {y}) is assigned missing palette {region}")
        is_item = MENU_FIRST_ITEM_PALETTE <= region < MENU_FIRST_ITEM_PALETTE + item_count
        if pair[0] != pair[1] and not is_item:
            raise ConversionError(f"pixel ({x}, {y}) changes with the selection but is not in an item palette")
        region_counts[region][pair] += 1
        region_of.append(region)
    if not region_counts[0]:
        raise ConversionError("palette 0 covers no pixels; it supplies the backdrop colour")
    backdrop = min(region_counts[0].items(), key=lambda item: (-item[1], item[0]))[0]
    palettes = [select_pair_palette(counts, backdrop, MENU_COLOURS_PER_PALETTE, min_distance) for counts in region_counts]
    lookups = [{} for _ in palettes]
    screen = []
    for pair, region in zip(pairs, region_of):
        mapped = lookups[region].get(pair)
        if mapped is None:
            mapped = lookups[region][pair] = nearest_pair(pair, palettes[region])
        screen.append(mapped)
    return encode_background(screen, palettes, max_tiles=max_tiles, tile_palette=tile_palette), screen


def menu_selection_palette_words(data, selection, first_item_palette=MENU_FIRST_ITEM_PALETTE):
    """CGRAM as the runtime sets it: idle palettes, with the selected item's palette swapped in."""
    words = data.palette_words(0)
    selected = data.palette_words(1)
    start = (first_item_palette + selection) * COLOURS_PER_PALETTE
    words[start:start + COLOURS_PER_PALETTE] = selected[start:start + COLOURS_PER_PALETTE]
    return words


def menu_expected_rgb(screen, selection, tile_palette=menu_tile_palette):
    """The pair screen resolved for one selection: selected colours only inside that item's palette."""
    target = MENU_FIRST_ITEM_PALETTE + selection
    out = []
    for index, pair in enumerate(screen):
        x, y = index % SCREEN_WIDTH, index // SCREEN_WIDTH
        out.append(pair[1] if tile_palette(x // TILE_SIZE, y // TILE_SIZE) == target else pair[0])
    return screen_to_rgb(out)


def convert_menu(sources, max_tiles=MAX_TILES):
    """Run the menu pipeline. `sources` maps background, logo, button_font, title_font,
    footer_font to (file name, bytes). Returns (data, references, manifest)."""
    if __package__ in (None, ""):
        from tools.ttf_raster import TrueTypeFont, render_text
    else:
        from .ttf_raster import TrueTypeFont, render_text
    background = read_png_rgba(sources["background"][1])
    logo_width, logo_height, logo_rgba = read_png_rgba(sources["logo"][1])
    logo_sums = _area_sums(logo_width, logo_height, logo_rgba, MENU_LOGO_SIZE, MENU_LOGO_SIZE)
    button_font = TrueTypeFont(sources["button_font"][1])
    title_font = TrueTypeFont(sources["title_font"][1])
    footer_font = TrueTypeFont(sources["footer_font"][1])
    fonts = {
        "button": {label: render_text(button_font, label, MENU_BUTTON_PPEM) for label in MENU_LABELS},
        "title": {line: render_text(title_font, line, MENU_TITLE_PPEM) for line in MENU_TITLE_LINES},
        "footer": {MENU_FOOTER_TEXT: render_text(footer_font, MENU_FOOTER_TEXT, MENU_FOOTER_PPEM)},
    }
    for label, bitmap in fonts["button"].items():
        if MENU_ITEM_LABEL_X + bitmap.width + 1 > MENU_PANEL_WIDTH:
            raise ConversionError(f"label {label!r} is {bitmap.width} px wide and does not fit the {MENU_PANEL_WIDTH} px panel")
    idle = compose_menu(background, logo_sums, fonts, selected=False)
    selected = compose_menu(background, logo_sums, fonts, selected=True)
    data, screen = convert_menu_screens(idle, selected, max_tiles=max_tiles)
    references = []
    for selection in range(len(MENU_LABELS)):
        rendered = render_background(menu_selection_palette_words(data, selection), data.tile_bytes(), data.tilemap)
        if rendered != menu_expected_rgb(screen, selection):
            raise ConversionError(f"decoded tiles do not reproduce selection {selection} (encoder bug)")
        references.append(rendered)
    manifest = {
        "sources": {key: {"file": name, "sha256": hashlib.sha256(blob).hexdigest()} for key, (name, blob) in sorted(sources.items())},
        "labels": list(MENU_LABELS),
        "layout": {"panelWidth": MENU_PANEL_WIDTH, "itemTop": MENU_ITEM_TOP, "itemHeight": MENU_ITEM_HEIGHT,
                   "itemStep": MENU_ITEM_STEP, "logo": [MENU_LOGO_X, MENU_LOGO_Y, MENU_LOGO_SIZE],
                   "titleTops": list(MENU_TITLE_TOPS), "footerTop": MENU_FOOTER_TOP,
                   "fontPixelsPerEm": {"button": MENU_BUTTON_PPEM, "title": MENU_TITLE_PPEM, "footer": MENU_FOOTER_PPEM}},
        "bgMode": 1, "bitsPerPixel": 4,
        "palettes": len(data.palettes),
        "palettePurpose": ["background, panel, title, footer"] + [f"item {i}: {label}" for i, label in enumerate(MENU_LABELS)] + ["logo"],
        "firstItemPalette": MENU_FIRST_ITEM_PALETTE,
        "tiles": len(data.tiles),
        "flippedTilemapEntries": data.flipped_entries,
        "bytes": {"palettes": len(data.palettes) * 32, "tiles": len(data.tile_bytes()), "tilemap": len(data.tilemap_bytes())},
        "referenceRgbSha256": [hashlib.sha256(r).hexdigest() for r in references],
    }
    return data, references, manifest


def _words_bytes(words):
    return b"".join(word.to_bytes(2, "little") for word in words)


def write_menu_outputs(out_dir, data, references, manifest):
    os.makedirs(out_dir, exist_ok=True)
    blobs = {
        "menu_palettes_idle.bin": _words_bytes(data.palette_words(0)),
        "menu_palettes_selected.bin": _words_bytes(data.palette_words(1)),
        "menu_tiles.bin": data.tile_bytes(),
        "menu_tilemap.bin": data.tilemap_bytes(),
    }
    for selection, reference in enumerate(references):
        blobs[f"menu_reference_{selection}.png"] = encode_png_rgb(SCREEN_WIDTH, SCREEN_HEIGHT, reference)
    for name, blob in blobs.items():
        with open(os.path.join(out_dir, name), "wb") as handle:
            handle.write(blob)
    with open(os.path.join(out_dir, "menu_manifest.json"), "w", encoding="ascii", newline="\n") as handle:
        handle.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


MENU_SOURCE_PATHS = {
    "background": "assets/textures/menu/main_menu_background.png",
    "logo": "assets/textures/menu/helengine-logo.png",
    "button_font": "assets/fonts/DemoDiscMenuButtons.ttf",
    "title_font": "assets/fonts/DemoDiscMenuTitle.ttf",
    "footer_font": "assets/fonts/DemoDiscMenuCarousel.ttf",
}


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    splash = sub.add_parser("splash", help="convert the Demo Disc splash logo")
    splash.add_argument("--source", required=True, help="logo PNG (assets/textures/splash/helen_of_code_logo.png)")
    splash.add_argument("--out-dir", required=True)
    splash.add_argument("--colours", type=int, default=COLOURS_PER_PALETTE)
    splash.add_argument("--min-distance", type=float, default=6.0)
    splash.add_argument("--max-tiles", type=int, default=MAX_TILES)
    menu = sub.add_parser("menu", help="convert the Demo Disc main menu")
    menu.add_argument("--demodisc-root", required=True, help="Demo Disc project checkout (read only)")
    menu.add_argument("--out-dir", required=True)
    menu.add_argument("--max-tiles", type=int, default=MAX_TILES)
    args = parser.parse_args(argv)
    if args.command == "menu":
        sources = {}
        for key, relative in MENU_SOURCE_PATHS.items():
            with open(os.path.join(args.demodisc_root, relative), "rb") as handle:
                sources[key] = (relative, handle.read())
        try:
            data, references, manifest = convert_menu(sources, args.max_tiles)
        except ConversionError as error:
            print(f"snes_background: {error}", file=sys.stderr)
            return 1
        write_menu_outputs(args.out_dir, data, references, manifest)
        print(f"snes_background: menu {len(data.tiles)} tiles ({data.flipped_entries} flipped entries), "
              f"{len(data.palettes)} palettes, {manifest['bytes']['tiles']} tile bytes -> {args.out_dir}")
        return 0
    with open(args.source, "rb") as handle:
        source_bytes = handle.read()
    try:
        data, reference, manifest = convert_splash(source_bytes, os.path.basename(args.source),
                                                   args.colours, args.min_distance, args.max_tiles)
    except ConversionError as error:
        print(f"snes_background: {error}", file=sys.stderr)
        return 1
    write_splash_outputs(args.out_dir, data, reference, manifest)
    print(f"snes_background: {len(data.tiles)} tiles ({data.flipped_entries} flipped entries), "
          f"{len(manifest['colours'])} colours, {manifest['bytes']['tiles']} tile bytes -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
