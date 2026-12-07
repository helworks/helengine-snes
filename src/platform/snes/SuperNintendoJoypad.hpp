#pragma once

#include <stdint.h>

namespace helengine::snes {

/// Controller 1 through the CPU's automatic joypad read. Requires
/// SuperNintendoVideo::EnableVBlankInterrupt(true); call Poll() once per
/// frame, during VBlank, after WaitForVBlank().
class SuperNintendoJoypad {
    /// Buttons held at the latest poll (JOY_* bits from snes_joypad.h).
    uint16_t Held = 0;

    /// Buttons that went from released to held at the latest poll.
    uint16_t Pressed = 0;

public:
    /// Waits for the auto-read to finish (HVBJOY bit 0 clear), latches JOY1
    /// and derives this frame's newly pressed buttons.
    void Poll();

    /// True when any button in mask was newly pressed at the latest poll.
    bool WasPressed(uint16_t mask) const;
};

} // namespace helengine::snes
