-- Headless acceptance check for the Demo Disc splash ROM, run through
-- MesenCE's --testrunner mode. tools/mesen_check_script.py fills in the
-- placeholders: the frame counter address from the linker map, the output
-- directory and the expected 256x224 picture decoded from
-- assets/splash/splash_reference.png (the converter's own render of the
-- palette, tiles and tilemap it produced).
--
-- Exit codes (via emu.stop):
--   0 pass, 2 script error, 3 picture differs from the reference,
--   4 frame counter did not advance (NMI not firing), 5 frame counter address
--   unresolved, 6 fade-in not observed, 7 could not write the output files.
--
-- Needs --debug.scriptWindow.allowIoOsAccess=true on the command line to save
-- the emulator's frame buffer as a BMP and a text report into OUTPUT_DIR.

local FRAME_COUNTER_ADDRESS = __FRAME_COUNTER_ADDRESS__
local OUTPUT_DIR = "__OUTPUT_DIR__"
local REF_WIDTH = __REF_WIDTH__
local REF_HEIGHT = __REF_HEIGHT__
local COLOURS = { __COLOURS__ }
local PIXELS = "__PIXELS__"

-- MesenCE 2.2.1 returns a 256x239 buffer for 224-line SNES output: buffer
-- row 7 holds the first visible scanline (the red-square ROM measured the
-- same +6/+7 origin), rows 0..6 and 231..238 are border.
local BUFFER_WIDTH = 256
local BUFFER_HEIGHT = 239
local PICTURE_TOP = 7

-- Splash timing in NMI frames: the fade-in lasts 45 frames at 60 Hz.
local MID_FADE_COUNTER = 20
local SETTLED_COUNTER = 120
local GIVE_UP_FRAMES = 600

local frames = 0
local midFadeSeen = false
local stopped = false

local function readCounter()
  return emu.readWord(FRAME_COUNTER_ADDRESS, emu.memType.snesWorkRam)
end

local function expectedAt(x, y)
  local i = (y * REF_WIDTH + x) * 2
  return COLOURS[tonumber(PIXELS:sub(i + 1, i + 2), 16) + 1]
end

local function writeBmp(path, buf, w, h)
  local rows = {}
  for y = h - 1, 0, -1 do
    local row = {}
    for x = 0, w - 1 do
      local px = buf[y * w + x + 1]
      row[#row + 1] = string.char(px & 0xFF, (px >> 8) & 0xFF, (px >> 16) & 0xFF)
    end
    rows[#rows + 1] = table.concat(row)
  end
  local pixels = table.concat(rows)
  local header = "BM" .. string.pack("<I4I2I2I4", 54 + #pixels, 0, 0, 54)
    .. string.pack("<I4i4i4I2I2I4I4i4i4I4I4", 40, w, h, 1, 24, 0, #pixels, 2835, 2835, 0, 0)
  local handle = assert(io.open(path, "wb"))
  handle:write(header, pixels)
  handle:close()
end

local function comparePicture(buf)
  local mismatches, borderNonBlack, report = 0, 0, {}
  for y = 0, REF_HEIGHT - 1 do
    for x = 0, REF_WIDTH - 1 do
      local actual = buf[(y + PICTURE_TOP) * BUFFER_WIDTH + x + 1] & 0xFFFFFF
      local expected = expectedAt(x, y)
      if actual ~= expected then
        mismatches = mismatches + 1
        if #report < 20 then
          report[#report + 1] = string.format("mismatch x=%d y=%d expected=%06X actual=%06X", x, y, expected, actual)
        end
      end
    end
  end
  for y = 0, BUFFER_HEIGHT - 1 do
    if y < PICTURE_TOP or y >= PICTURE_TOP + REF_HEIGHT then
      for x = 0, BUFFER_WIDTH - 1 do
        if buf[y * BUFFER_WIDTH + x + 1] & 0xFFFFFF ~= 0 then borderNonBlack = borderNonBlack + 1 end
      end
    end
  end
  return mismatches, borderNonBlack, report
end

-- Mid-fade: the picture must be neither black nor the full-brightness reference,
-- and no channel may exceed the reference (brightness only darkens).
local function checkMidFade(buf)
  local lit, equal, brighter = 0, 0, 0
  for y = 0, REF_HEIGHT - 1, 4 do
    for x = 0, REF_WIDTH - 1, 4 do
      local actual = buf[(y + PICTURE_TOP) * BUFFER_WIDTH + x + 1] & 0xFFFFFF
      local expected = expectedAt(x, y)
      if actual ~= 0 then lit = lit + 1 end
      if actual == expected then equal = equal + 1 end
      for shift = 0, 16, 8 do
        if ((actual >> shift) & 0xFF) > ((expected >> shift) & 0xFF) then brighter = brighter + 1 end
      end
    end
  end
  return lit > 0 and brighter == 0 and equal < (REF_WIDTH // 4) * (REF_HEIGHT // 4), lit, equal, brighter
end

local function finish(buf, size, counter, code, lines)
  local ok = pcall(function()
    writeBmp(OUTPUT_DIR .. "/mesen_splash_frame.bmp", buf, size.width, size.height)
    local handle = assert(io.open(OUTPUT_DIR .. "/mesen_splash_report.txt", "wb"))
    handle:write(string.format("screen=%dx%d emulatorFrames=%d frameCounter=%d exitCode=%d\n",
      size.width, size.height, frames, counter, code))
    for _, line in ipairs(lines) do handle:write(line, "\n") end
    handle:close()
  end)
  if not ok and code == 0 then code = 7 end
  stopped = true
  emu.stop(code)
end

local function onFrame()
  if stopped then return end
  frames = frames + 1
  local ok, err = pcall(function()
    if FRAME_COUNTER_ADDRESS == 0 then stopped = true emu.stop(5) return end
    local counter = readCounter()
    if not midFadeSeen and counter >= MID_FADE_COUNTER then
      midFadeSeen = true
      local buf = emu.getScreenBuffer()
      local fading, lit, equal, brighter = checkMidFade(buf)
      if not fading then
        local size = emu.getScreenSize()
        finish(buf, size, counter, 6, { string.format("mid-fade at counter %d: lit=%d equal=%d brighter=%d", counter, lit, equal, brighter) })
      end
      return
    end
    if counter >= SETTLED_COUNTER then
      local size = emu.getScreenSize()
      local buf = emu.getScreenBuffer()
      if size.width ~= BUFFER_WIDTH or size.height ~= BUFFER_HEIGHT then
        finish(buf, size, counter, 3, { string.format("unexpected screen size %dx%d", size.width, size.height) })
        return
      end
      local mismatches, borderNonBlack, report = comparePicture(buf)
      table.insert(report, 1, string.format("pictureMismatches=%d of %d borderNonBlackPixels=%d", mismatches, REF_WIDTH * REF_HEIGHT, borderNonBlack))
      finish(buf, size, counter, (mismatches == 0 and borderNonBlack == 0) and 0 or 3, report)
      return
    end
    if frames >= GIVE_UP_FRAMES then
      local size = emu.getScreenSize()
      finish(emu.getScreenBuffer(), size, counter, 4, { "frame counter never reached " .. SETTLED_COUNTER })
    end
  end)
  if not ok then
    pcall(function()
      local handle = io.open(OUTPUT_DIR .. "/mesen_splash_report.txt", "wb")
      if handle then handle:write("script error: ", tostring(err), "\n") handle:close() end
    end)
    stopped = true
    emu.stop(2)
  end
end

emu.addEventCallback(onFrame, emu.eventType.endFrame)
