"""Finalize a raw LoROM image emitted by the SDK linker.

Appends any extra 32 KiB data banks (see tools/rom_bank.py) after the linked
bank $00, writes the cartridge title and the ROM size byte into the internal
header, and computes the checksum/complement pair over the whole image. Only
power-of-two image sizes are supported, so the checksum is a plain sum with
no mirrored tail.
"""

import argparse
import sys

HEADER_OFFSET = 0x7FC0
TITLE_LENGTH = 21
ROM_SIZE_OFFSET = 0x7FD7
COMPLEMENT_OFFSET = 0x7FDC
CHECKSUM_OFFSET = 0x7FDE
MIN_SIZE = 0x8000
BANK_SIZE = 0x8000


def rom_size_byte(size):
    """Header ROM size byte: size == 1 KiB << value."""
    value = (size // 1024).bit_length() - 1
    if 1024 << value != size:
        raise ValueError(f"image size {size} is not a power of two")
    return value


def finalize(image, title, appended_banks=()):
    """Return a new image with banks appended, then title, size byte and checksum pair written."""
    for index, bank in enumerate(appended_banks):
        if len(bank) == 0 or len(bank) % BANK_SIZE:
            raise ValueError(f"appended bank {index} is {len(bank)} bytes, not a multiple of {BANK_SIZE}")
    image = bytes(image) + b"".join(bytes(bank) for bank in appended_banks)
    size = len(image)
    if size < MIN_SIZE or (size & (size - 1)) != 0:
        raise ValueError(f"image size {size} is not a power of two of at least {MIN_SIZE} bytes")
    encoded = title.encode("ascii")
    if len(encoded) > TITLE_LENGTH:
        raise ValueError(f"title {title!r} is longer than {TITLE_LENGTH} bytes")
    result = bytearray(image)
    result[HEADER_OFFSET:HEADER_OFFSET + TITLE_LENGTH] = encoded.ljust(TITLE_LENGTH, b" ")
    result[ROM_SIZE_OFFSET] = rom_size_byte(size)
    result[COMPLEMENT_OFFSET:COMPLEMENT_OFFSET + 2] = b"\xFF\xFF"
    result[CHECKSUM_OFFSET:CHECKSUM_OFFSET + 2] = b"\x00\x00"
    checksum = sum(result) & 0xFFFF
    complement = checksum ^ 0xFFFF
    result[COMPLEMENT_OFFSET:COMPLEMENT_OFFSET + 2] = complement.to_bytes(2, "little")
    result[CHECKSUM_OFFSET:CHECKSUM_OFFSET + 2] = checksum.to_bytes(2, "little")
    return bytes(result)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True)
    parser.add_argument("--append", action="append", default=[], help="32 KiB bank image to append (repeatable, in order)")
    parser.add_argument("input")
    parser.add_argument("output")
    args = parser.parse_args(argv)
    with open(args.input, "rb") as handle:
        image = handle.read()
    banks = []
    for path in args.append:
        with open(path, "rb") as handle:
            banks.append(handle.read())
    result = finalize(image, args.title, banks)
    with open(args.output, "wb") as handle:
        handle.write(result)
    checksum = int.from_bytes(result[CHECKSUM_OFFSET:CHECKSUM_OFFSET + 2], "little")
    print(f"finalized {args.output}: {len(result)} bytes, checksum 0x{checksum:04X}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
