#include "platform/snes/SuperNintendoBootHost.hpp"

#include "platform/snes/SuperNintendoSplashFade.hpp"
#include "platform/snes/SuperNintendoSplashScene.hpp"

namespace helengine::snes {

int SuperNintendoBootHost::Run() {
    if (!Video.Initialize()) {
        return 1;
    }
    // Still force-blanked: CGRAM and VRAM are safe to fill.
    Video.UploadCgram(SuperNintendoSplashScene::FirstPaletteEntry, SuperNintendoSplashScene::Palette(),
                      SuperNintendoSplashScene::PaletteByteCount());
    Video.UploadVram(Bg1CharacterWordAddress, SuperNintendoSplashScene::Tiles(),
                     SuperNintendoSplashScene::TileByteCount());
    Video.UploadVram(Bg1TilemapWordAddress, SuperNintendoSplashScene::TilemapEntries(),
                     SuperNintendoSplashScene::TilemapByteCount());
    Video.SetBg1Scroll(0, FirstLineVerticalScroll);

    const bool pal = SuperNintendoVideo::IsPal();
    const uint8_t fadeFrames = pal ? SuperNintendoSplashFade::PalFadeFrames : SuperNintendoSplashFade::NtscFadeFrames;
    Video.EnableVBlankInterrupt(true);
    Video.SetBrightness(0);
    LastFrame = SuperNintendoVideo::FrameCount();

    // Demo Disc splash: 0.75 s fade in, 3.5 s hold, 0.75 s fade out.
    RunFade(SuperNintendoSplashFade(fadeFrames));
    WaitFrames(pal ? SplashHoldFramesPal : SplashHoldFramesNtsc);
    RunFade(SuperNintendoSplashFade(fadeFrames, true));

    // Swap scenes under force-blank, then fade the menu in from black.
    Video.ForceBlank();
    Menu.Upload(Video);
    Video.SetBrightness(0);
    Video.WaitForVBlank();
    LastFrame = SuperNintendoVideo::FrameCount();
    RunFade(SuperNintendoSplashFade(fadeFrames));

    for (;;) {
        Video.WaitForVBlank();
        Menu.ApplyHighlight(Video);
        Joypad.Poll();
        Menu.HandleInput(Joypad);
    }
}

uint16_t SuperNintendoBootHost::FramesSinceLastCall() {
    const uint16_t frame = SuperNintendoVideo::FrameCount();
    const uint16_t elapsed = static_cast<uint16_t>(frame - LastFrame);
    LastFrame = frame;
    return elapsed;
}

void SuperNintendoBootHost::RunFade(SuperNintendoSplashFade fade) {
    while (!fade.IsComplete()) {
        Video.WaitForVBlank();
        fade.Advance(FramesSinceLastCall());
        Video.SetBrightness(fade.Brightness());
    }
}

void SuperNintendoBootHost::WaitFrames(uint16_t frames) {
    uint16_t waited = 0;
    while (waited < frames) {
        Video.WaitForVBlank();
        waited = static_cast<uint16_t>(waited + FramesSinceLastCall());
    }
}

} // namespace helengine::snes
