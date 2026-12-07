#pragma once

#include <stdint.h>

#include "platform/snes/SuperNintendoJoypad.hpp"
#include "platform/snes/SuperNintendoVideo.hpp"

namespace helengine::snes {

/// The Demo Disc main menu panel: Rendering, Physics, Games, Benchmarks,
/// Options. The whole screen is one BG1 picture made by
/// tools/snes_background.py (assets/menu/, packed into LoROM bank 1). Each
/// item row uses its own BG palette, so the selection highlight is a CGRAM
/// swap of one 16-colour palette: the idle palette back into the old row,
/// the selected palette into the new one. Up/Down move the selection and
/// wrap like the desktop menu; confirm does nothing yet (no scenes).
class SuperNintendoMainMenu {
    /// Selected item, 0..ItemCount-1.
    uint8_t Selection = 0;

    /// Item whose idle palette must be restored at the next VBlank, or NoItem.
    uint8_t PendingDeselect = NoItem;

    /// True when the selected palette must be written at the next VBlank.
    bool SelectionDirty = false;

    static constexpr uint8_t NoItem = 0xFF;

public:
    /// Number of entries in the main panel.
    static constexpr uint8_t ItemCount = 5;

    /// BG palette used by item 0; item k uses FirstItemPalette + k.
    static constexpr uint8_t FirstItemPalette = 1;

    /// Uploads palettes, tiles and tilemap. Call only while force-blanked.
    /// Leaves the first entry selected.
    void Upload(SuperNintendoVideo& video);

    /// Applies this frame's D-pad presses: Up selects the previous entry,
    /// Down the next, wrapping at both ends.
    void HandleInput(const SuperNintendoJoypad& joypad);

    /// Writes any pending highlight change to CGRAM. Call during VBlank.
    void ApplyHighlight(SuperNintendoVideo& video);

    /// Currently selected entry.
    uint8_t SelectedItem() const;
};

} // namespace helengine::snes
