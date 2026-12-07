#pragma once

#include <stdint.h>

namespace helengine::snes {

/// VRAM word address of the BG1 32x32 tilemap (2 KiB).
constexpr uint16_t Bg1TilemapWordAddress = 0x0000;

/// VRAM word address of the BG1 4bpp character data. Up to 1024 tiles
/// (32 KiB) fit between here and the end of VRAM at 0x8000.
constexpr uint16_t Bg1CharacterWordAddress = 0x1000;

/// BG vertical scroll of -1 (10-bit): tilemap line 0 lands on the first
/// visible scanline, so the 224 visible lines show tilemap rows 0..27.
constexpr uint16_t FirstLineVerticalScroll = 0x03FF;

/// Thin PPU backend for the boot ROM: register setup, palette writes, VRAM
/// uploads over DMA channel 0, and VBlank synchronisation through the NMI.
/// Every write here must happen while the screen is force-blanked or during
/// VBlank, which is the only time VRAM and CGRAM are safe to touch.
class SuperNintendoVideo {
public:
    /// Force-blanks, zeroes the PPU control registers, selects Mode 1 with
    /// BG1 only on the main screen and points BG1 at the fixed VRAM layout.
    bool Initialize();

    /// Writes one CGRAM entry. Colour is BGR555 as produced by SNES_RGB.
    void WritePalette(uint8_t index, uint16_t bgr555);

    /// Copies byteCount bytes of BGR555 words (low byte first) from near
    /// memory into CGRAM starting at entry firstIndex, using DMA channel 0.
    /// byteCount must be even, at most 512; zero is a no-op.
    void UploadCgram(uint8_t firstIndex, const uint16_t* colours, uint16_t byteCount);

    /// Copies byteCount bytes from near memory (ROM or WRAM in bank 0) to
    /// VRAM starting at the given word address, using DMA channel 0.
    /// byteCount must be even and non-zero; zero is a no-op.
    void UploadVram(uint16_t wordAddress, const void* source, uint16_t byteCount);

    /// Like UploadCgram, but the source is a 24-bit ROM address (bank:offset),
    /// such as an asset packed into an extra LoROM bank by tools/rom_bank.py.
    /// The source must not cross a bank boundary.
    void UploadCgramFromRom(uint8_t firstIndex, uint32_t romAddress, uint16_t byteCount);

    /// Like UploadVram, but the source is a 24-bit ROM address (bank:offset).
    /// The source must not cross a bank boundary.
    void UploadVramFromRom(uint16_t wordAddress, uint32_t romAddress, uint16_t byteCount);

    /// Sets BG1's 10-bit scroll offsets. The PPU never displays scanline 0,
    /// so a vertical offset of 0 hides tilemap row 0; use
    /// FirstLineVerticalScroll to put tilemap line 0 on the first visible line.
    void SetBg1Scroll(uint16_t horizontal, uint16_t vertical);

    /// Enables the VBlank NMI so the frame counter starts advancing. With
    /// autoReadJoypad the CPU also latches the controllers into JOY1..JOY4 at
    /// the start of every VBlank (see SuperNintendoJoypad).
    void EnableVBlankInterrupt(bool autoReadJoypad = false);

    /// Releases force-blank at full brightness.
    void ScreenOn();

    /// Enters force-blank (display off, VRAM/CGRAM freely writable) without
    /// waiting for VBlank; the current frame ends black from this line on.
    void ForceBlank();

    /// Releases force-blank at the given master brightness (0 black .. 15 full).
    /// Call during VBlank (right after WaitForVBlank) for a tear-free change.
    void SetBrightness(uint8_t brightness);

    /// True when the console's PPU reports a 50 Hz (PAL) video region.
    static bool IsPal();

    /// Blocks until the NMI handler has counted one more frame.
    /// Precondition: EnableVBlankInterrupt() has been called; otherwise this
    /// never returns. Do not use the SDK's snes_wait_vblank() alongside this
    /// class: the NMI handler read-clears RDNMI, so that helper never sees
    /// the flag.
    void WaitForVBlank();

    /// Number of VBlank interrupts seen since boot, wrapping at 16 bits.
    static uint16_t FrameCount();

private:
    /// Runs one general-purpose DMA on channel 0 from a 24-bit A-bus address
    /// to B-bus register $21xx (bBusRegister) with the given DMAP mode.
    static void RunDma(uint8_t mode, uint8_t bBusRegister, uint32_t source, uint16_t byteCount);
};

} // namespace helengine::snes
