#include "platform/snes/SuperNintendoJoypad.hpp"

#include <snes.h>

namespace helengine::snes {

void SuperNintendoJoypad::Poll() {
    // The auto-read runs for about three scanlines at the start of VBlank;
    // JOY1 holds the previous frame's state until it finishes.
    while ((REG_HVBJOY & HVBJOY_JOYBUSY) != 0) {
    }
    const uint16_t now = REG_JOY1;
    Pressed = static_cast<uint16_t>(now & ~Held);
    Held = now;
}

bool SuperNintendoJoypad::WasPressed(uint16_t mask) const {
    return (Pressed & mask) != 0;
}

} // namespace helengine::snes
