#pragma once

#include <stdint.h>

namespace helengine::snes {

/// Master-brightness fade-in for the splash, driven by elapsed VBlank frames.
/// Mirrors the Demo Disc splash's 0.75 second fade from black: brightness
/// rises linearly from 0 to 15 (INIDISP's 4-bit range) and then holds.
class SuperNintendoSplashFade {
    /// Length of the fade in frames for the current video region.
    uint8_t FadeFrames;

    /// Frames elapsed since the fade started, saturating at FadeFrames.
    uint8_t ElapsedFrames = 0;

public:
    /// 0.75 seconds at 60 Hz.
    static constexpr uint8_t NtscFadeFrames = 45;

    /// 0.75 seconds at 50 Hz, rounded up.
    static constexpr uint8_t PalFadeFrames = 38;

    /// Full INIDISP brightness.
    static constexpr uint8_t MaximumBrightness = 15;

    /// Creates a fade lasting fadeFrames frames; must be non-zero.
    explicit SuperNintendoSplashFade(uint8_t fadeFrames);

    /// Adds elapsed frames (from the NMI frame counter) to the fade, saturating at the end.
    void Advance(uint16_t frames);

    /// Current brightness, round(15 * elapsed / fadeFrames), 0..15.
    uint8_t Brightness() const;

    /// True once the fade has reached full brightness.
    bool IsComplete() const;
};

} // namespace helengine::snes
