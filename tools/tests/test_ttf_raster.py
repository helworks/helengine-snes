import unittest

from tools import ttf_raster
from tools.tests.font_fixtures import make_font


def inked(bitmap):
    return {(x, y) for y, row in enumerate(bitmap.mask) for x, on in enumerate(row) if on}


class TrueTypeFontTests(unittest.TestCase):
    def setUp(self):
        self.font = ttf_raster.TrueTypeFont(make_font())

    def test_reads_metrics_and_cmap(self):
        self.assertEqual(self.font.units_per_em, 1000)
        self.assertEqual((self.font.ascent, self.font.descent), (800, 200))
        self.assertEqual(self.font.glyph_index("A"), 1)
        self.assertEqual(self.font.glyph_index("#"), 2)
        self.assertEqual(self.font.advance(1), 600)

    def test_composite_glyph_is_the_component_shifted(self):
        simple = self.font.contours(1)
        composite = self.font.contours(2)
        self.assertEqual([(x + 300, y) for x, y, _ in simple[0]], [(x, y) for x, y, _ in composite[0]])

    def test_missing_character_fails_loudly(self):
        with self.assertRaises(ttf_raster.FontError):
            ttf_raster.render_text(self.font, "A?", 10)

    def test_rejects_non_truetype_data(self):
        with self.assertRaises(ttf_raster.FontError):
            ttf_raster.TrueTypeFont(b"OTTO" + bytes(64))


class RenderTextTests(unittest.TestCase):
    def setUp(self):
        self.font = ttf_raster.TrueTypeFont(make_font())

    def test_square_glyph_fills_exactly_its_pixels(self):
        bitmap = ttf_raster.render_text(self.font, "A", 10)
        # 10 px/em: x 100..500 -> 1..5, y 0..400 above a baseline at round(800/100) = 8 -> rows 4..7.
        self.assertEqual((bitmap.width, bitmap.height, bitmap.baseline), (6, 10, 8))
        self.assertEqual(inked(bitmap), {(x, y) for x in range(1, 5) for y in range(4, 8)})
        self.assertEqual(bitmap.ink_bounds(), (1, 4, 5, 8))

    def test_advance_widths_place_following_glyphs(self):
        bitmap = ttf_raster.render_text(self.font, "AA", 10)
        self.assertEqual(bitmap.width, 12)
        self.assertEqual(inked(bitmap), {(x + dx, y) for dx in (0, 6) for x in range(1, 5) for y in range(4, 8)})

    def test_space_advances_without_ink(self):
        bitmap = ttf_raster.render_text(self.font, " ", 10)
        self.assertEqual(inked(bitmap), {(x, y) for x in range(1, 5) for y in range(4, 8)})  # fixture maps ' ' to the square too

    def test_half_covered_pixels_follow_the_majority_rule(self):
        # 15 px/em: x 1.5..7.5, so columns 1 and 7 are half covered (on: >= half the samples).
        bitmap = ttf_raster.render_text(self.font, "A", 15)
        columns = {x for x, _ in inked(bitmap)}
        self.assertEqual(columns, set(range(1, 8)))

    def test_fill_polygons_uses_non_zero_winding(self):
        outer = [(0, 0), (4, 0), (4, 4), (0, 4)]
        inner_same_direction = [(1, 1), (3, 1), (3, 3), (1, 3)]
        mask = ttf_raster.fill_polygons([outer, inner_same_direction], 4, 4)
        self.assertTrue(all(all(row) for row in mask))
        inner_reversed = list(reversed(inner_same_direction))
        mask = ttf_raster.fill_polygons([outer, inner_reversed], 4, 4)
        self.assertFalse(mask[1][1] or mask[2][2])
        self.assertTrue(mask[0][0] and mask[3][3])


if __name__ == "__main__":
    unittest.main()
