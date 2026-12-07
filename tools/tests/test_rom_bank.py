import unittest

from tools import rom_bank


class RomBankTests(unittest.TestCase):
    def test_assets_get_consecutive_lorom_addresses_in_their_bank(self):
        image, layout = rom_bank.pack_bank(1, [("First", b"\x01\x02\x03"), ("Second", b"\x04\x05")])
        self.assertEqual(len(image), 0x8000)
        # Second starts on an even offset after the 3-byte first asset.
        self.assertEqual(layout, [("First", 0x018000, 3), ("Second", 0x018004, 2)])
        self.assertEqual(image[:6], b"\x01\x02\x03\x00\x04\x05")
        self.assertEqual(set(image[6:]), {0})

    def test_bank_number_is_the_address_bank_byte(self):
        _, layout = rom_bank.pack_bank(3, [("Data", b"\xAA")])
        self.assertEqual(layout[0][1], 0x038000)

    def test_overflow_fails_loudly(self):
        with self.assertRaises(rom_bank.BankError) as caught:
            rom_bank.pack_bank(1, [("Big", bytes(0x6000)), ("More", bytes(0x2001))])
        self.assertIn("More", str(caught.exception))

    def test_exactly_full_bank_is_accepted(self):
        image, _ = rom_bank.pack_bank(1, [("Full", bytes(range(256)) * 128)])
        self.assertEqual(image, bytes(range(256)) * 128)

    def test_rejects_bad_names_duplicates_empty_assets_and_bank_zero(self):
        for bank, entries in ((1, [("lower", b"\x00")]), (1, [("A", b"\x00"), ("A", b"\x00")]),
                              (1, [("Empty", b"")]), (0, [("Data", b"\x00")])):
            with self.assertRaises(rom_bank.BankError):
                rom_bank.pack_bank(bank, entries)

    def test_header_declares_each_address_and_size(self):
        _, layout = rom_bank.pack_bank(1, [("MenuTiles", b"\x00" * 64)])
        lines = rom_bank.format_header(1, layout).splitlines()
        self.assertIn("constexpr uint32_t MenuTilesAddress = 0x018000;", lines)
        self.assertIn("constexpr uint16_t MenuTilesByteCount = 64;", lines)
        self.assertIn("namespace helengine::snes::RomBank1 {", lines)


if __name__ == "__main__":
    unittest.main()
