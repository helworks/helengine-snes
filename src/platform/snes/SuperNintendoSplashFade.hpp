#pragma once

#include <stdint.h>

namespace helengine::snes {

/// Master-brightness fade driven by elapsed VBlank frames. Mirrors the Demo
/// Disc splash's 0.75 second fades: brightness moves linearly between 0 and
/// 15 (INIDISP's 4-bit range) and then holds. Also used for the menu fade-in.
class SuperNintendoSplashFade {
    /// Length of the fade in frames for the current video region.
    uint8_t FadeFrames;

    /// Frames elapsed since the fade started, saturating at FadeFrames.
    uint8_t ElapsedFrames = 0;

    /// True when brightness falls from 15 to 0 instead of rising.
    bool FadesOut;

public:
    /// 0.75 seconds at 60 Hz.
    static constexpr uint8_t NtscFadeFrames = 45;

    /// 0.75 seconds at 50 Hz, rounded up.
    static constexpr uint8_t PalFadeFrames = 38;

    /// Full INIDISP brightness.
    static constexpr uint8_t MaximumBrightness = 15;

    /// Creates a fade lasting fadeFrames frames (zero is treated as one),
    /// rising from black unless fadeOut is set.
    explicit SuperNintendoSplashFade(uint8_t fadeFrames, bool fadeOut = false);

    /// Adds elapsed frames (from the NMI frame counter) to the fade, saturating at the end.
    void Advance(uint16_t frames);

    /// Current brightness, 0..15: round(15 * elapsed / fadeFrames) fading in,
    /// round(15 * remaining / fadeFrames) fading out.
    uint8_t Brightness() const;

    /// True once the fade has reached its final brightness.
    bool IsComplete() const;
};

} // namespace helengine::snes
