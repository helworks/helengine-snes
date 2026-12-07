#pragma once

#include "platform/snes/SuperNintendoJoypad.hpp"
#include "platform/snes/SuperNintendoMainMenu.hpp"
#include "platform/snes/SuperNintendoSplashFade.hpp"
#include "platform/snes/SuperNintendoVideo.hpp"

namespace helengine::snes {

/// Owns the SNES boot sequence, the way the Demo Disc starts: the splash
/// fades in, holds and fades out, then the main menu fades in and runs on
/// the VBlank NMI forever. Every step is timed by the NMI frame counter.
class SuperNintendoBootHost {
    /// PPU backend used for every register and memory write.
    SuperNintendoVideo Video;

    /// Controller 1, polled once per frame while the menu runs.
    SuperNintendoJoypad Joypad;

    /// The Demo Disc main menu.
    SuperNintendoMainMenu Menu;

    /// Frame counter value at the previous FramesSinceLastCall().
    uint16_t LastFrame = 0;

    /// Splash hold between the fades: 3.5 s.
    static constexpr uint16_t SplashHoldFramesNtsc = 210;
    static constexpr uint16_t SplashHoldFramesPal = 175;

    /// Frames counted by the NMI since the previous call.
    uint16_t FramesSinceLastCall();

    /// Steps a brightness fade once per VBlank until it completes.
    void RunFade(SuperNintendoSplashFade fade);

    /// Idles on VBlank for the given number of frames.
    void WaitFrames(uint16_t frames);

public:
    /// Runs the boot sequence. Returns 1 if video initialisation fails;
    /// never returns once the display is running.
    int Run();
};

} // namespace helengine::snes
