import os
import unittest

from tools import mesen_check_script as mcs

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMPLATE = os.path.join(ROOT, "tools", "mesen", "splash_check.lua")


def rgba(*pixels):
    return b"".join(bytes(p) + b"\xFF" for p in pixels)


class MesenCheckScriptTests(unittest.TestCase):
    def test_reference_is_indexed_in_first_seen_order(self):
        colours, pixels = mcs.encode_reference(3, 1, rgba((0, 0, 0), (255, 0, 16), (0, 0, 0)))
        self.assertEqual(colours, [0x000000, 0xFF0010])
        self.assertEqual(pixels, "000100")

    def test_rejects_more_than_256_colours(self):
        data = b"".join(bytes((i & 0xFF, i >> 8, 0, 255)) for i in range(257))
        with self.assertRaises(ValueError):
            mcs.encode_reference(257, 1, data)

    def test_all_placeholders_are_filled(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            template = handle.read()
        script = mcs.build_check_script(template, 2, 1, rgba((1, 2, 3), (4, 5, 6)), 0x20, r"C:\temp\out")
        for name in mcs.PLACEHOLDERS:
            self.assertNotIn(name, script)
        self.assertIn('"C:/temp/out"', script)

    def test_template_without_placeholders_is_rejected(self):
        with self.assertRaises(ValueError):
            mcs.build_check_script("-- empty", 1, 1, rgba((0, 0, 0)), 0x20, "C:/temp")

    def test_frame_counter_must_be_in_wram(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            template = handle.read()
        with self.assertRaises(ValueError):
            mcs.build_check_script(template, 1, 1, rgba((0, 0, 0)), 0x20000, "C:/temp")


if __name__ == "__main__":
    unittest.main()
