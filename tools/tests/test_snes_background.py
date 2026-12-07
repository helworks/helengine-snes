import random
import unittest

from tools import png_codec
from tools import snes_background as sb

W, H = sb.SCREEN_WIDTH, sb.SCREEN_HEIGHT
BLACK, RED, GREEN, BLUE, WHITE = 0x0000, 0x001F, 0x03E0, 0x7C00, 0x7FFF


def blank_screen(word=BLACK):
    return [word] * (W * H)


def paint_tile(screen, column, row, pattern):
    """pattern: 64 BGR555 words, row-major."""
    for y in range(8):
        for x in range(8):
            screen[(row * 8 + y) * W + column * 8 + x] = pattern[y * 8 + x]


def asymmetric_pattern(on, off=BLACK):
    """A tile with a single corner pixel set, so its flips are all distinct."""
    return [on if (x, y) in ((0, 0), (1, 0), (0, 1)) else off for y in range(8) for x in range(8)]


def rgba_image(width, height, colour_at):
    data = bytearray()
    for y in range(height):
        for x in range(width):
            data += bytes(colour_at(x, y))
    return bytes(data)


class ColourTests(unittest.TestCase):
    def test_rgb888_to_bgr555(self):
        self.assertEqual(sb.rgb888_to_bgr555((255, 0, 0)), RED)
        self.assertEqual(sb.rgb888_to_bgr555((0, 0, 255)), BLUE)
        self.assertEqual(sb.rgb888_to_bgr555((7, 7, 7)), BLACK)

    def test_bgr555_expands_with_top_bits_replicated(self):
        self.assertEqual(sb.bgr555_to_rgb888(WHITE), (255, 255, 255))
        self.assertEqual(sb.bgr555_to_rgb888(0x0421), (8, 8, 8))
        self.assertEqual(sb.bgr555_to_rgb888(0x6B7F), (255, 222, 214))


class TileFormatTests(unittest.TestCase):
    def test_solid_index_one_matches_planar_layout(self):
        expected = bytes([0xFF, 0x00] * 8 + [0x00] * 16)
        self.assertEqual(sb.encode_tile_4bpp([1] * 64), expected)

    def test_each_bit_plane_lands_in_its_byte(self):
        indices = [0] * 64
        indices[0] = 15          # row 0, leftmost pixel: all four planes
        indices[7 * 8 + 7] = 4   # row 7, rightmost pixel: plane 2 only
        data = sb.encode_tile_4bpp(indices)
        self.assertEqual((data[0], data[1], data[16], data[17]), (0x80, 0x80, 0x80, 0x80))
        self.assertEqual((data[14], data[15], data[30], data[31]), (0, 0, 0x01, 0))

    def test_decode_inverts_encode(self):
        rng = random.Random(4)
        for _ in range(20):
            indices = [rng.randrange(16) for _ in range(64)]
            self.assertEqual(sb.decode_tile_4bpp(sb.encode_tile_4bpp(indices)), indices)

    def test_rejects_index_over_four_bits(self):
        with self.assertRaises(sb.ConversionError):
            sb.encode_tile_4bpp([16] + [0] * 63)


class EncodeBackgroundTests(unittest.TestCase):
    def test_blank_screen_is_one_blank_tile(self):
        data = sb.encode_background(blank_screen(), [[BLACK, RED]])
        self.assertEqual(len(data.tiles), 1)
        self.assertEqual(set(data.tilemap), {0})
        self.assertEqual(len(data.tilemap), 1024)
        self.assertEqual(len(data.palette_words()), 16)

    def test_flipped_copies_reuse_one_tile(self):
        screen = blank_screen()
        pattern = asymmetric_pattern(RED)
        h = list(sb._hflip(pattern))
        v = list(sb._vflip(pattern))
        paint_tile(screen, 0, 0, pattern)
        paint_tile(screen, 1, 0, h)
        paint_tile(screen, 2, 0, v)
        paint_tile(screen, 3, 0, list(sb._vflip(h)))
        data = sb.encode_background(screen, [[BLACK, RED]])
        self.assertEqual(len(data.tiles), 2)
        self.assertEqual(data.tilemap[:4], [1, 1 | sb.TILEMAP_HFLIP, 1 | sb.TILEMAP_VFLIP,
                                            1 | sb.TILEMAP_HFLIP | sb.TILEMAP_VFLIP])
        self.assertEqual(data.flipped_entries, 3)

    def test_flip_dedup_can_be_disabled(self):
        screen = blank_screen()
        pattern = asymmetric_pattern(RED)
        paint_tile(screen, 0, 0, pattern)
        paint_tile(screen, 1, 0, list(sb._hflip(pattern)))
        self.assertEqual(len(sb.encode_background(screen, [[BLACK, RED]], use_flips=False).tiles), 3)

    def test_tile_takes_first_palette_covering_its_colours(self):
        screen = blank_screen()
        paint_tile(screen, 5, 2, [GREEN] * 64)
        data = sb.encode_background(screen, [[BLACK, RED], [BLACK, GREEN]])
        entry = data.tilemap[2 * 32 + 5]
        self.assertEqual((entry >> 10) & 7, 1)
        self.assertEqual(len(data.palette_words()), 32)

    def test_tile_with_colours_split_across_palettes_fails(self):
        screen = blank_screen()
        paint_tile(screen, 3, 4, [RED] * 32 + [GREEN] * 32)
        with self.assertRaises(sb.ConversionError) as caught:
            sb.encode_background(screen, [[BLACK, RED], [BLACK, GREEN]])
        self.assertIn("column 3, row 4", str(caught.exception))

    def test_colour_missing_from_palette_fails(self):
        screen = blank_screen()
        screen[0] = WHITE
        with self.assertRaises(sb.ConversionError):
            sb.encode_background(screen, [[BLACK, RED]])

    def test_palette_over_sixteen_colours_fails(self):
        with self.assertRaises(sb.ConversionError):
            sb.encode_background(blank_screen(), [[BLACK] + list(range(1, 17))])

    def test_more_than_eight_palettes_fails(self):
        with self.assertRaises(sb.ConversionError):
            sb.encode_background(blank_screen(), [[BLACK, RED]] * 9)

    def test_palettes_must_share_the_backdrop(self):
        with self.assertRaises(sb.ConversionError):
            sb.encode_background(blank_screen(), [[BLACK, RED], [WHITE, GREEN]])

    def test_too_many_unique_tiles_fails(self):
        screen = blank_screen()
        for column in range(4):
            pattern = [RED if i <= column else BLACK for i in range(64)]
            paint_tile(screen, column, 0, pattern)
        with self.assertRaises(sb.ConversionError) as caught:
            sb.encode_background(screen, [[BLACK, RED]], max_tiles=3)
        self.assertIn("more than 3 unique tiles", str(caught.exception))

    def test_render_reproduces_screen_with_flips_and_palettes(self):
        rng = random.Random(9)
        palettes = [[BLACK, RED, WHITE], [BLACK, GREEN, BLUE]]
        screen = blank_screen()
        base = [rng.choice(palettes[0]) for _ in range(64)]
        for column in range(0, 32, 3):
            for row in range(0, 28, 5):
                choice = rng.randrange(3)
                if choice == 0:
                    pattern = base
                elif choice == 1:
                    pattern = list(sb._hflip(base))
                else:
                    pattern = [rng.choice(palettes[1]) for _ in range(64)]
                paint_tile(screen, column, row, pattern)
        data = sb.encode_background(screen, palettes)
        rendered = sb.render_background(data.palette_words(), data.tile_bytes(), data.tilemap)
        self.assertEqual(rendered, sb.screen_to_rgb(screen))
        self.assertEqual(len(rendered), W * H * 3)


class ReductionTests(unittest.TestCase):
    def test_splash_layout_mirrors_demo_disc_rounding(self):
        self.assertEqual(sb.splash_layout(), (202, 27, 11))

    def test_downscale_area_averages(self):
        rgba = rgba_image(2, 2, lambda x, y: (200, 0, 100, 255) if x == 0 else (0, 100, 0, 255))
        self.assertEqual(sb.downscale_over_background(2, 2, rgba, 1, 1), [(100, 50, 50)])

    def test_downscale_composites_transparency_over_background(self):
        rgba = rgba_image(1, 1, lambda x, y: (255, 255, 255, 0))
        self.assertEqual(sb.downscale_over_background(1, 1, rgba, 1, 1, (0, 0, 0)), [(0, 0, 0)])
        half = rgba_image(1, 1, lambda x, y: (255, 255, 255, 128))
        self.assertEqual(sb.downscale_over_background(1, 1, half, 1, 1, (0, 0, 0)), [(128, 128, 128)])

    def test_downscale_fractional_ratio_keeps_flat_colour(self):
        rgba = rgba_image(10, 10, lambda x, y: (80, 160, 240, 255))
        self.assertEqual(set(sb.downscale_over_background(10, 10, rgba, 3, 3)), {(80, 160, 240)})

    def test_palette_starts_with_background_and_skips_near_duplicates(self):
        colours = {0: (248, 0, 0, 255), 1: (240, 0, 0, 255), 2: (0, 0, 248, 255), 3: (0, 0, 0, 0)}
        rgba = rgba_image(10, 10, lambda x, y: colours[0] if x < 5 else colours[1] if x < 7 else colours[2] if x < 9 else colours[3])
        palette = sb.select_palette(rgba, (0, 0, 0), colour_count=16, min_distance=3)
        self.assertEqual(palette, [BLACK, RED, BLUE])

    def test_palette_respects_colour_count(self):
        rgba = rgba_image(32, 1, lambda x, y: (x * 8, 255 - x * 8, 0, 255))
        self.assertEqual(len(sb.select_palette(rgba, (0, 0, 0), colour_count=5, min_distance=1)), 5)

    def test_quantise_maps_to_nearest(self):
        self.assertEqual(sb.quantise([(250, 10, 10), (10, 10, 10), (240, 240, 250)], [BLACK, RED, WHITE]),
                         [RED, BLACK, WHITE])


class ConvertSplashTests(unittest.TestCase):
    def _source(self):
        def colour(x, y):
            if (x - 32) ** 2 + (y - 32) ** 2 < 400:
                return (154, 147, 228, 255)
            if x < 20 and y > 40:
                return (254, 220, 209, 255)
            return (0, 0, 0, 0)
        rgba = rgba_image(64, 64, colour)
        rgb = bytes(b for i, b in enumerate(rgba) if i % 4 != 3)
        # Transparent pixels become black in the RGB PNG, same as composited.
        return png_codec.encode_png_rgb(64, 64, rgb)

    def test_end_to_end_reference_is_the_decoded_render(self):
        data, reference, manifest = sb.convert_splash(self._source(), "test.png")
        self.assertEqual(reference, sb.render_background(data.palette_words(), data.tile_bytes(), data.tilemap))
        self.assertEqual(manifest["palettes"], 1)
        self.assertEqual(manifest["tiles"], len(data.tiles))
        self.assertEqual(manifest["layout"]["logoSize"], 202)
        self.assertLessEqual(len(manifest["colours"]), 16)
        # Logo centred: the screen border outside the logo is backdrop black.
        self.assertEqual(reference[:27 * 3], bytes(27 * 3))

    def test_conversion_is_deterministic(self):
        source = self._source()
        first = sb.convert_splash(source, "test.png")
        second = sb.convert_splash(source, "test.png")
        self.assertEqual(first[0].tile_bytes(), second[0].tile_bytes())
        self.assertEqual(first[0].tilemap, second[0].tilemap)
        self.assertEqual(first[1], second[1])

    def test_too_many_tiles_fails_loudly(self):
        with self.assertRaises(sb.ConversionError):
            sb.convert_splash(self._source(), "test.png", max_tiles=4)

    def test_include_format(self):
        text = sb.format_include([0x0001, 0x7FFF, 0x0010], 2, 2, "words")
        self.assertEqual(text.splitlines()[2:], ["0x0001, 0x7FFF,", "0x0010,"])
        self.assertTrue(text.endswith("\n"))


if __name__ == "__main__":
    unittest.main()
