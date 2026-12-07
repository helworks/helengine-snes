# Helengine Super Nintendo Host

Super Nintendo platform host for Helengine. Current milestone: the Helworks
Demo Disc from its splash screen to a live main menu, drawn on BG1 with real
SNES tiles, tilemaps and palettes. The splash fades in, holds and fades out
with the INIDISP master brightness, then the main menu fades in and the
D-pad moves its selection. Built with a pinned llvm-mos-65816 C++ toolchain
inside Docker.

Design: `docs/superpowers/specs/2026-09-17-snes-red-square-boot-design.md`.
Background reading: `docs/SuperNintendoDevelopment.md`, `docs/super-nintendo-cpp.md`.

## One-time setup

Requires Docker Desktop, PowerShell and Python 3 on `PATH` (the build script
validates the ROM on the host and the tool tests run on the host).

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-toolchain.ps1
```

Downloads the toolchain package pinned in `dependencies.json` into `.deps/`,
verifies its SHA-256, builds the `helengine-snes-toolchain` image and records
the image id and compiler version back into `dependencies.json`.

## Build

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

Runs `make` in the container and writes:

- `helengine_snes.sfc`: headerless 64 KiB LoROM image (two banks), title `HELENGINE SNES`, ROM size byte and checksum patched
- `build/helengine_snes.elf`, `build/helengine_snes.map`
- `build/generated/rom_bank1.bin` and `build/generated/SuperNintendoRomBank1.hpp`
- `build/build-record.json` with the ROM SHA-256 and the pins used

ROM layout: bank `$00` is what the SDK's `snes` platform links (code, the
splash data, header, vectors). The menu graphics are only ever read by DMA,
so `tools/rom_bank.py` packs `assets/menu/*.bin` into bank `$01`
(`$01:8000-$01:FFFF`, file offset `0x8000`) and generates a header with each
asset's 24-bit address and size; nothing in the C++ needs far pointers.
`tools/finalize_rom.py --append` puts the bank after the linked image, sets
the ROM size byte (`0x06` = 64 KiB) and computes the checksum over the whole
image. `make` refuses to finish unless `tools/validate_rom.py` passes.

`scripts/build.ps1 -Clean` runs `make clean` first; two clean builds must give
the same ROM SHA-256.

## Check in an emulator

Headless acceptance through MesenCE's test-runner mode:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_in_emulator.ps1
```

The script embeds the splash and menu reference renders into
`build/demodisc_check.generated.lua` (`tools/mesen_check_script.py`,
template `tools/mesen/demodisc_check.lua`) and runs it in MesenCE's
test-runner mode. Checks, by NMI frame counter (NTSC):

| Counter | Check |
|---|---|
| 20 | splash mid-fade: lit, never brighter than the reference, not yet equal |
| 120 | splash equals `splash_reference.png` pixel for pixel |
| 300 | whole frame black (splash faded out, menu not yet in) |
| 420 | menu equals `menu_reference_0.png` (Rendering selected) |
| 450 | after Down at 430: `menu_reference_1.png` (Physics) |
| 500 | after Up at 460 and Up at 480: `menu_reference_4.png` (wrapped to Options) |
| 530 | after Down at 510: `menu_reference_0.png` (wrapped to Rendering) |

Exact comparisons cover the full 256x224 picture plus the black border rows
of MesenCE's 256x239 buffer (buffer row 7 is the first visible scanline).
Reaching the last check proves the frame counter kept advancing. Presses are
injected with `emu.setInput` and held for four frames, which also proves a
held button moves the selection once.

The Lua script saves the emulator's own frame buffers to
`C:\temp\helworks-snes\` (`mesen_splash_frame.bmp`, `mesen_menu_frame.bmp`,
`mesen_menu_selection1.bmp`, `mesen_menu_selection4.bmp`,
`mesen_menu_wrapped0.bmp`) with `mesen_demodisc_report.txt`
(`-OutputDirectory` changes the folder). Two command-line overrides apply to
that run only; `settings.json` is not changed:
`--debug.scriptWindow.allowIoOsAccess=true` lets Lua write files, and
`--snes.port1.type=SnesController` plugs a controller into port 1, which the
shared settings leave empty. Nothing captures the desktop.

To press buttons yourself in a visible MesenCE window, port 1 needs a SNES
controller with key bindings (Settings, Input): the shared `settings.json`
has none.

MesenCE shows a first-run wizard when it has no `settings.json`, and the
wizard blocks test-runner mode. A `settings.json` containing `{}` next to
`Mesen.exe` puts it in portable mode and skips the wizard.

For a look with your own eyes:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\launch_in_emulator.ps1 -ArtifactPath .\helengine_snes.sfc -Visible
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\launch_in_emulator.ps1 -ArtifactPath .\helengine_snes.sfc -Visible -EmulatorPath C:\dev\helworks\emus\ares-v148-windows-x64\ares-v148\ares.exe
```

## Splash asset pipeline

`tools/snes_background.py` (standard library only, PNG codec in
`tools/png_codec.py`) converts the Demo Disc logo into BG1 data:

```powershell
python tools/snes_background.py splash --source C:\dev\helprojs\demodisc\assets\textures\splash\helen_of_code_logo.png --out-dir assets/splash
```

- Layout follows `HelenOfCodeSplashSceneFactory`: square logo of
  `round(224 * 0.9)` = 202 px, centred at (27, 11) on black.
- The 2048x2048 RGBA source is composited over black and area-averaged to
  202x202. The palette is the source's most-covered flat colours in BGR555
  (black first as the backdrop, near duplicates within 6 five-bit units
  skipped, 16 entries). Pixels map to the nearest entry without dithering.
- The 256x224 screen is cut into 8x8 4bpp tiles, deduplicated including
  horizontal and vertical flips; tile 0 is blank. Tilemap rows 28..31 are off
  screen.
- It raises an error instead of degrading when a tile's colours are not
  covered by one palette, a palette exceeds 16 colours, more than 8 palettes
  are requested, or more than 1024 unique tiles are needed.
- Outputs in `assets/splash/`: `splash_palette.inc`, `splash_tiles.inc`,
  `splash_tilemap.inc` (included by `SuperNintendoSplashScene.cpp`),
  `splash_reference.png` (decoded back from those three files: what the PPU
  must show at full brightness) and `splash_manifest.json` (source SHA-256,
  layout, counts). The generated files are committed, so the Docker build
  does not need the Demo Disc checkout. Rerun the command when the logo
  changes; the output is deterministic.

## Main menu asset pipeline

```powershell
python tools/snes_background.py menu --demodisc-root C:\dev\helprojs\demodisc --out-dir assets/menu
```

Reads the Demo Disc menu background and logo textures and its menu fonts
(read only) and draws the first menu panel the way
`DemoDiscStandardMainMenuSceneFactory` lays it out, stretched from 1280x720
to 256x224 like the PS1 port's cooked layout:

- the background grid texture at one texel per pixel around its centre,
  tinted 192/255 (the desktop rotates it slowly; the SNES shows rotation 0);
- the left surface panel (104 px, 232/255 opaque) with its border;
- the five entries Rendering, Physics, Games, Benchmarks, Options as rows of
  28 px on a 32 px pitch from y = 32, teal with a purple border when idle and
  lilac with a teal border when selected, labels in white with a 1 px purple
  outline;
- the helengine logo (137 px, bottom right), "HELENGINE" / "DEMO DISC"
  top right, and the footer strip with "MADE BY HELENA / HELEN OF CODE";
- square corners (as on N64), no logo idle animation, and a static footer
  line (the desktop scrolls it as a marquee).

Text is rasterised from the Demo Disc's own TrueType fonts by
`tools/ttf_raster.py` (standard library only, no hinting or kerning, 1-bit)
at the Demo Disc's Nintendo DS sizes: buttons 17, title 13, footer 9 px/em.

The screen is quantised per palette region: palette 0 for the background,
panel, title and footer, palettes 1..5 for the five item rows (each row owns
four whole tile rows), palette 6 for the logo. The composition is drawn twice,
all rows idle and all rows selected, and each item palette is built over
(idle, selected) colour pairs, so the selection highlight is a pure palette
swap. Outputs in `assets/menu/`: `menu_palettes_idle.bin`,
`menu_palettes_selected.bin`, `menu_tiles.bin`, `menu_tilemap.bin`,
`menu_reference_0.png`..`menu_reference_4.png` (one decoded render per
selection) and `menu_manifest.json`.

## Runtime

`SuperNintendoBootHost` runs the Demo Disc start-up on the NMI frame
counter:

1. Splash: CGRAM and VRAM uploaded by DMA under force-blank, BG1 vertical
   scroll -1 so tilemap row 0 is the first visible line, INIDISP brightness
   0..15 over 45 frames (38 on PAL), the 0.75 s fade-in.
2. Hold 210 frames (175 on PAL), 3.5 s.
3. Fade out over 45 frames to black.
4. Force-blank, upload the menu from bank 1, fade it in over 45 frames. The
   Demo Disc's splash fades out over the already loaded menu; the SNES has
   one picture, so it goes through black.
5. Menu loop, once per VBlank: write any pending highlight change (two
   32-byte CGRAM DMAs: the old row's idle palette, the new row's selected
   palette), wait for the joypad auto-read (enabled in NMITIMEN) and read
   JOY1, then apply Up/Down presses (edge-detected, wrapping at both ends).
   Confirm does nothing yet: there are no scenes.

## Host tool tests

```powershell
python -m unittest discover -s tools/tests -t . -v
```

## Layout

- `src/main.cpp`: entry point
- `src/platform/snes/`: `SuperNintendoBootHost` (start-up sequence), `SuperNintendoVideo` (PPU, DMA, NMI, brightness), `SuperNintendoSplashScene` (generated splash data), `SuperNintendoSplashFade` (brightness fades), `SuperNintendoMainMenu` (menu upload, selection, highlight), `SuperNintendoJoypad` (auto-read and edge detection)
- `assets/splash/`, `assets/menu/`: generated graphics, reference renders and manifests
- `tools/`: `finalize_rom.py`, `validate_rom.py`, `rom_bank.py`, `snes_background.py`, `png_codec.py`, `ttf_raster.py`, `mesen_check_script.py`, `mesen/demodisc_check.lua`
- `scripts/`: setup, build, check and launch

## Toolchain notes

- The SDK's base `snes` platform is LoROM with one 32 KiB near-code bank.
  `snes-far` and `snes-hirom` exist for larger ROMs; DMA-only data goes into
  appended banks instead (see ROM layout).
- `mos-snes-clang++` compiles C++20 without exceptions or RTTI.
- The SDK's weak `nmi` symbol is overridden by a C++ `extern "C"` handler
  with the `interrupt` attribute.
