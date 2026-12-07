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
    pixels = []
    for taps in y_taps:
        for x in range(out_width):
            sums = [sum(rows[y][k][x] * w for y, w in taps) for k in range(4)]
            coverage = sums[3] / 255.0
            out = []
            for k in range(3):
                value = sums[k] / 255.0 + background[k] * (1.0 - coverage)
                out.append(max(0, min(255, int(value + 0.5))))
            pixels.append(tuple(out))
    return pixels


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

    def palette_words(self):
        return [word for palette in self.palettes for word in palette]

    def tile_bytes(self):
        return b"".join(self.tiles)

    def tilemap_bytes(self):
        return b"".join(word.to_bytes(2, "little") for word in self.tilemap)

    def palette_bytes(self):
        return b"".join(word.to_bytes(2, "little") for word in self.palette_words())


def encode_background(screen, palettes, max_tiles=MAX_TILES, use_flips=True):
    """Encode a 256x224 BGR555 screen for a 4bpp BG with a 32x32 tilemap.

    `palettes` is a list of 1..8 palettes; each entry 0 must be the shared
    backdrop colour, which every tile shows through index 0. Each 8x8 tile
    uses the first palette containing all its colours. Map rows below the
    visible 224 lines use the blank tile 0.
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
            if not 0 <= word <= 0x7FFF:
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
            palette_number = next((n for n, lookup in enumerate(lookups) if colours.issubset(lookup)), None)
            if palette_number is None:
                raise ConversionError(
                    f"tile at column {map_column}, row {map_row} uses {len(colours)} colours "
                    f"({', '.join(f'0x{w:04X}' for w in sorted(colours))}) that no single palette covers")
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


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    splash = sub.add_parser("splash", help="convert the Demo Disc splash logo")
    splash.add_argument("--source", required=True, help="logo PNG (assets/textures/splash/helen_of_code_logo.png)")
    splash.add_argument("--out-dir", required=True)
    splash.add_argument("--colours", type=int, default=COLOURS_PER_PALETTE)
    splash.add_argument("--min-distance", type=float, default=6.0)
    splash.add_argument("--max-tiles", type=int, default=MAX_TILES)
    args = parser.parse_args(argv)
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
