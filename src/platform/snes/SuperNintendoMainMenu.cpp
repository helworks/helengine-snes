#include "platform/snes/SuperNintendoMainMenu.hpp"

#include <snes.h>

#include "SuperNintendoRomBank1.hpp"

namespace helengine::snes {

namespace {

constexpr uint8_t ColoursPerPalette = 16;
constexpr uint16_t PaletteByteCount = ColoursPerPalette * 2;

static_assert(RomBank1::MenuPalettesIdleByteCount == RomBank1::MenuPalettesSelectedByteCount,
              "idle and selected palette sets cover the same CGRAM range");
static_assert(RomBank1::MenuPalettesIdleByteCount >=
                  (SuperNintendoMainMenu::FirstItemPalette + SuperNintendoMainMenu::ItemCount) * PaletteByteCount,
              "every menu item has its own palette");
static_assert(RomBank1::MenuTilemapByteCount == 32 * 32 * 2, "one 32x32 tilemap");
static_assert(RomBank1::MenuTilesByteCount % 32 == 0 && RomBank1::MenuTilesByteCount / 32 <= 1024,
              "4bpp tiles addressable by a tilemap entry");

/// Writes one item's 16-colour palette from the idle or selected set.
void WriteItemPalette(SuperNintendoVideo& video, uint8_t item, bool selected) {
    const uint8_t palette = static_cast<uint8_t>(SuperNintendoMainMenu::FirstItemPalette + item);
    const uint32_t source = (selected ? RomBank1::MenuPalettesSelectedAddress : RomBank1::MenuPalettesIdleAddress) +
                            static_cast<uint32_t>(palette) * PaletteByteCount;
    video.UploadCgramFromRom(static_cast<uint8_t>(palette * ColoursPerPalette), source, PaletteByteCount);
}

} // namespace

void SuperNintendoMainMenu::Upload(SuperNintendoVideo& video) {
    Selection = 0;
    PendingDeselect = NoItem;
    SelectionDirty = false;
    video.UploadCgramFromRom(0, RomBank1::MenuPalettesIdleAddress, RomBank1::MenuPalettesIdleByteCount);
    WriteItemPalette(video, Selection, true);
    video.UploadVramFromRom(Bg1CharacterWordAddress, RomBank1::MenuTilesAddress, RomBank1::MenuTilesByteCount);
    video.UploadVramFromRom(Bg1TilemapWordAddress, RomBank1::MenuTilemapAddress, RomBank1::MenuTilemapByteCount);
}

void SuperNintendoMainMenu::HandleInput(const SuperNintendoJoypad& joypad) {
    uint8_t next = Selection;
    if (joypad.WasPressed(JOY_UP)) {
        next = Selection == 0 ? static_cast<uint8_t>(ItemCount - 1) : static_cast<uint8_t>(Selection - 1);
    } else if (joypad.WasPressed(JOY_DOWN)) {
        next = Selection + 1 == ItemCount ? 0 : static_cast<uint8_t>(Selection + 1);
    }
    if (next == Selection) {
        return;
    }
    // Only the palette restored first needs remembering: a second move
    // within one frame cannot happen because input is polled once per frame.
    PendingDeselect = Selection;
    Selection = next;
    SelectionDirty = true;
}

void SuperNintendoMainMenu::ApplyHighlight(SuperNintendoVideo& video) {
    if (PendingDeselect != NoItem) {
        WriteItemPalette(video, PendingDeselect, false);
        PendingDeselect = NoItem;
    }
    if (SelectionDirty) {
        WriteItemPalette(video, Selection, true);
        SelectionDirty = false;
    }
}

uint8_t SuperNintendoMainMenu::SelectedItem() const {
    return Selection;
}

} // namespace helengine::snes
