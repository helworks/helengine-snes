import os
import unittest

from tools import mesen_check_script as mcs

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMPLATE = os.path.join(ROOT, "tools", "mesen", "demodisc_check.lua")


def rgba(*pixels):
    return b"".join(bytes(p) + b"\xFF" for p in pixels)


def template():
    with open(TEMPLATE, encoding="utf-8") as handle:
        return handle.read()


class MesenCheckScriptTests(unittest.TestCase):
    def test_reference_is_indexed_in_first_seen_order(self):
        colours, pixels = mcs.encode_reference(3, 1, rgba((0, 0, 0), (255, 0, 16), (0, 0, 0)))
        self.assertEqual(colours, [0x000000, 0xFF0010])
        self.assertEqual(pixels, "000100")

    def test_rejects_more_than_256_colours(self):
        data = b"".join(bytes((i & 0xFF, i >> 8, 0, 255)) for i in range(257))
        with self.assertRaises(ValueError):
            mcs.encode_reference(257, 1, data)

    def test_all_placeholders_are_filled_with_every_reference(self):
        references = [("splash", 2, 1, rgba((1, 2, 3), (4, 5, 6))), ("menu0", 2, 1, rgba((7, 8, 9), (7, 8, 9)))]
        script = mcs.build_check_script(template(), references, 0x20, r"C:\temp\out")
        for name in mcs.PLACEHOLDERS:
            self.assertNotIn(name, script)
        self.assertIn('"C:/temp/out"', script)
        self.assertIn('splash = { colours = { 0x010203, 0x040506 }, pixels = "0001" },', script)
        self.assertIn('menu0 = { colours = { 0x070809 }, pixels = "0000" },', script)

    def test_references_must_share_one_size(self):
        references = [("a", 2, 1, rgba((0, 0, 0), (0, 0, 0))), ("b", 1, 1, rgba((0, 0, 0)))]
        with self.assertRaises(ValueError):
            mcs.build_check_script(template(), references, 0x20, "C:/temp")

    def test_reference_names_must_be_unique_lua_identifiers(self):
        for names in (("menu-0",), ("a", "a")):
            references = [(name, 1, 1, rgba((0, 0, 0))) for name in names]
            with self.assertRaises(ValueError):
                mcs.build_check_script(template(), references, 0x20, "C:/temp")

    def test_template_without_placeholders_is_rejected(self):
        with self.assertRaises(ValueError):
            mcs.build_check_script("-- empty", [("a", 1, 1, rgba((0, 0, 0)))], 0x20, "C:/temp")

    def test_frame_counter_must_be_in_wram(self):
        with self.assertRaises(ValueError):
            mcs.build_check_script(template(), [("a", 1, 1, rgba((0, 0, 0)))], 0x20000, "C:/temp")


if __name__ == "__main__":
    unittest.main()
