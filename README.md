# Helengine Super Nintendo Host

Super Nintendo platform host for Helengine. Current milestone: the Helworks
Demo Disc splash screen (the Helen of Code logo on black) drawn on BG1 with
real SNES tiles, tilemap and palette, fading in with the INIDISP master
brightness. Built with a pinned llvm-mos-65816 C++ toolchain inside Docker.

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

- `helengine_snes.sfc`: headerless 32 KiB LoROM image, title `HELENGINE SNES`, checksum patched (the splash uses about 16.5 KiB of the bank)
- `build/helengine_snes.elf`, `build/helengine_snes.map`
- `build/build-record.json` with the ROM SHA-256 and the pins used

`make` finalizes the title and checksum with `tools/finalize_rom.py` and
refuses to finish unless `tools/validate_rom.py` passes.

`scripts/build.ps1 -Clean` runs `make clean` first; two clean builds must give
the same ROM SHA-256.

## Check in an emulator

Headless acceptance through MesenCE's test-runner mode:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_in_emulator.ps1
```

The script embeds `assets/splash/splash_reference.png` into
`build/splash_check.generated.lua` (`tools/mesen_check_script.py`) and runs it
in MesenCE's test-runner mode. Exit code 0 means:

- at NMI frame 20 the picture is mid-fade (lit, never brighter than the
  reference, not yet equal to it);
- at NMI frame 120 the full 256x224 picture equals the reference render pixel
  for pixel, and the border rows of MesenCE's 256x239 buffer are black
  (buffer row 7 is the first visible scanline);
- the VBlank frame counter advanced.

The Lua script saves the emulator's own frame buffer to
`C:\temp\helworks-snes\mesen_splash_frame.bmp` and a report next to it
(`-OutputDirectory` changes the folder). Writing files needs MesenCE's Lua IO
access, which the script grants for that run only with the command-line
override `--debug.scriptWindow.allowIoOsAccess=true`; `settings.json` is not
changed. Nothing captures the desktop.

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

Runtime: `SuperNintendoBootHost` uploads CGRAM and VRAM by DMA while
force-blanked, sets BG1's vertical scroll to -1 so tilemap row 0 is the first
visible line, enables the NMI and raises INIDISP brightness 0..15 over 45
frames (38 on PAL), the Demo Disc's 0.75 s fade-in, counted on the NMI frame
counter. It then holds the splash: there is no menu yet, so the Demo Disc's
3.5 s hold and fade-out to the menu are not run.

## Host tool tests

```powershell
python -m unittest discover -s tools/tests -t . -v
```

## Layout

- `src/main.cpp`: entry point
- `src/platform/snes/`: `SuperNintendoBootHost` (boot sequence), `SuperNintendoVideo` (PPU, DMA, NMI, brightness), `SuperNintendoSplashScene` (generated splash data), `SuperNintendoSplashFade` (fade-in)
- `assets/splash/`: generated splash palette, tiles, tilemap, reference render and manifest
- `tools/`: `finalize_rom.py`, `validate_rom.py`, `snes_background.py`, `png_codec.py`, `mesen_check_script.py`, `mesen/splash_check.lua`
- `scripts/`: setup, build, check and launch

## Toolchain notes

- The SDK's base `snes` platform is LoROM with one 32 KiB near-code bank.
  `snes-far` and `snes-hirom` exist for larger ROMs.
- `mos-snes-clang++` compiles C++20 without exceptions or RTTI.
- The SDK's weak `nmi` symbol is overridden by a C++ `extern "C"` handler
  with the `interrupt` attribute.
