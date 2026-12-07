#include "platform/snes/SuperNintendoSplashScene.hpp"

namespace helengine::snes {

namespace {

constexpr uint16_t PaletteData[] = {
#include "splash/splash_palette.inc"
};

constexpr uint8_t TileData[] = {
#include "splash/splash_tiles.inc"
};

constexpr uint16_t TilemapData[] = {
#include "splash/splash_tilemap.inc"
};

static_assert(sizeof(PaletteData) % 32 == 0 && sizeof(PaletteData) <= 256, "one to eight 16-colour palettes");
static_assert(sizeof(TileData) % 32 == 0 && sizeof(TileData) / 32 <= 1024, "4bpp tiles addressable by a tilemap entry");
static_assert(sizeof(TilemapData) == 32 * 32 * 2, "one 32x32 tilemap");

} // namespace

const uint16_t* SuperNintendoSplashScene::Palette() {
    return PaletteData;
}

uint16_t SuperNintendoSplashScene::PaletteByteCount() {
    return sizeof(PaletteData);
}

const uint8_t* SuperNintendoSplashScene::Tiles() {
    return TileData;
}

uint16_t SuperNintendoSplashScene::TileByteCount() {
    return sizeof(TileData);
}

const uint16_t* SuperNintendoSplashScene::TilemapEntries() {
    return TilemapData;
}

uint16_t SuperNintendoSplashScene::TilemapByteCount() {
    return sizeof(TilemapData);
}

} // namespace helengine::snes
