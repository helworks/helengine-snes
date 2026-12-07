"""Fill tools/mesen/splash_check.lua with the expected picture and run-time values.

The MesenCE Lua check compares the emulator's frame buffer against the
converter's reference render. The reference is embedded in the generated
script (a colour table plus two hex digits per pixel) so the comparison does
not depend on the script reading files.
"""

import argparse
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools.png_codec import read_png_rgba  # noqa: E402
else:
    from .png_codec import read_png_rgba

MAX_COLOURS = 256
PLACEHOLDERS = ("__FRAME_COUNTER_ADDRESS__", "__OUTPUT_DIR__", "__REF_WIDTH__", "__REF_HEIGHT__",
                "__COLOURS__", "__PIXELS__")


def encode_reference(width, height, rgba):
    """Return (colours, pixels): colours is a list of 0xRRGGBB ints in first-seen order and
    pixels a string of two hex digits per pixel indexing into it."""
    colours = []
    lookup = {}
    digits = []
    for i in range(width * height):
        r, g, b = rgba[4 * i], rgba[4 * i + 1], rgba[4 * i + 2]
        value = (r << 16) | (g << 8) | b
        index = lookup.get(value)
        if index is None:
            index = len(colours)
            if index >= MAX_COLOURS:
                raise ValueError(f"reference has more than {MAX_COLOURS} distinct colours")
            lookup[value] = index
            colours.append(value)
        digits.append(f"{index:02X}")
    return colours, "".join(digits)


def build_check_script(template, width, height, rgba, frame_counter_address, output_dir):
    """Return the Lua check with every placeholder replaced."""
    missing = [name for name in PLACEHOLDERS if name not in template]
    if missing:
        raise ValueError(f"template lacks placeholders: {', '.join(missing)}")
    if not 0 <= frame_counter_address <= 0x1FFFF:
        raise ValueError(f"frame counter address 0x{frame_counter_address:X} is outside WRAM")
    lua_dir = output_dir.replace("\\", "/")
    if '"' in lua_dir:
        raise ValueError("output directory must not contain quotes")
    colours, pixels = encode_reference(width, height, rgba)
    values = {
        "__FRAME_COUNTER_ADDRESS__": str(frame_counter_address),
        "__OUTPUT_DIR__": lua_dir,
        "__REF_WIDTH__": str(width),
        "__REF_HEIGHT__": str(height),
        "__COLOURS__": ", ".join(f"0x{c:06X}" for c in colours),
        "__PIXELS__": pixels,
    }
    script = template
    for name, value in values.items():
        script = script.replace(name, value)
    return script


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True)
    parser.add_argument("--reference", required=True, help="reference render PNG")
    parser.add_argument("--frame-counter-address", required=True, type=lambda s: int(s, 0))
    parser.add_argument("--output-dir", required=True, help="where the Lua script saves the frame and report")
    parser.add_argument("--out", required=True, help="generated Lua path")
    args = parser.parse_args(argv)
    with open(args.template, encoding="utf-8") as handle:
        template = handle.read()
    width, height, rgba = read_png_rgba(args.reference)
    script = build_check_script(template, width, height, rgba, args.frame_counter_address, args.output_dir)
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(script)
    print(f"mesen_check_script: {args.out} ({width}x{height} reference)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
