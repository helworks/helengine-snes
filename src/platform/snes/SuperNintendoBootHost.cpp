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

    SuperNintendoSplashFade fade(SuperNintendoVideo::IsPal() ? SuperNintendoSplashFade::PalFadeFrames
                                                             : SuperNintendoSplashFade::NtscFadeFrames);
    Video.EnableVBlankInterrupt();
    Video.SetBrightness(fade.Brightness());

    // Fade in on the VBlank frame counter, then hold the splash. There is no
    // menu yet, so the Demo Disc's hold-and-fade-out to the menu is not run.
    uint16_t lastFrame = SuperNintendoVideo::FrameCount();
    for (;;) {
        Video.WaitForVBlank();
        if (fade.IsComplete()) {
            continue;
        }
        const uint16_t frame = SuperNintendoVideo::FrameCount();
        fade.Advance(static_cast<uint16_t>(frame - lastFrame));
        lastFrame = frame;
        Video.SetBrightness(fade.Brightness());
    }
}

} // namespace helengine::snes
