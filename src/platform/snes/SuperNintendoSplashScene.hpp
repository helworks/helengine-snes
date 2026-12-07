#pragma once

#include <stdint.h>

namespace helengine::snes {

/// Static graphics for the Demo Disc splash: the Helen of Code logo on black,
/// composed for 256x224 and converted by tools/snes_background.py into one
/// 16-colour BGR555 palette, deduplicated 4bpp tiles and a 32x32 BG1 tilemap.
/// The data is generated into assets/splash/ and lives in ROM.
class SuperNintendoSplashScene {
public:
    /// First CGRAM entry the palette is written to (palette 0 of BG1).
    static constexpr uint8_t FirstPaletteEntry = 0;

    /// BGR555 CGRAM words; entry 0 is the black backdrop.
    static const uint16_t* Palette();

    /// Size in bytes of Palette().
    static uint16_t PaletteByteCount();

    /// 4bpp character data; tile 0 is blank (backdrop only).
    static const uint8_t* Tiles();

    /// Size in bytes of Tiles(), 32 per tile.
    static uint16_t TileByteCount();

    /// 1024 tilemap words (tile, palette, flip bits); rows 28..31 are off screen.
    static const uint16_t* TilemapEntries();

    /// Size in bytes of TilemapEntries().
    static uint16_t TilemapByteCount();
};

} // namespace helengine::snes
