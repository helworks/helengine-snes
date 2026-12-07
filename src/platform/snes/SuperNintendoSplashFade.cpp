#include "platform/snes/SuperNintendoSplashFade.hpp"

namespace helengine::snes {

SuperNintendoSplashFade::SuperNintendoSplashFade(uint8_t fadeFrames, bool fadeOut)
    : FadeFrames(fadeFrames == 0 ? 1 : fadeFrames), FadesOut(fadeOut) {
}

void SuperNintendoSplashFade::Advance(uint16_t frames) {
    const uint16_t remaining = static_cast<uint16_t>(FadeFrames - ElapsedFrames);
    ElapsedFrames = static_cast<uint8_t>(ElapsedFrames + (frames < remaining ? frames : remaining));
}

uint8_t SuperNintendoSplashFade::Brightness() const {
    const uint8_t lit = FadesOut ? static_cast<uint8_t>(FadeFrames - ElapsedFrames) : ElapsedFrames;
    const uint16_t scaled = static_cast<uint16_t>(lit * MaximumBrightness + FadeFrames / 2);
    return static_cast<uint8_t>(scaled / FadeFrames);
}

bool SuperNintendoSplashFade::IsComplete() const {
    return ElapsedFrames == FadeFrames;
}

} // namespace helengine::snes
