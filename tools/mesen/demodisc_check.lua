-- Headless acceptance check for the SNES Demo Disc ROM (splash, then main
-- menu), run through MesenCE's --testrunner mode. tools/mesen_check_script.py
-- fills in the placeholders: the frame counter address from the linker map,
-- the output directory and the expected 256x224 pictures decoded from the
-- converter's reference renders (assets/splash/, assets/menu/).
--
-- Timeline in NMI frames (NTSC), from SuperNintendoBootHost:
--   0..45 splash fade-in, ..255 hold, ..300 fade-out, menu upload under
--   force-blank, then a 45-frame menu fade-in (complete by about 350).
-- D-pad presses are injected through emu.setInput while the menu runs.
--
-- Exit codes (via emu.stop):
--   0 pass, 2 script error, 3 picture differs from a reference,
--   4 frame counter did not advance far enough, 5 frame counter address
--   unresolved, 6 splash fade-in not observed, 7 could not write output files,
--   8 screen not black between splash and menu.
--
-- Needs --debug.scriptWindow.allowIoOsAccess=true on the command line to save
-- the emulator's frame buffers as BMP files and a text report into OUTPUT_DIR.

local FRAME_COUNTER_ADDRESS = __FRAME_COUNTER_ADDRESS__
local OUTPUT_DIR = "__OUTPUT_DIR__"
local REF_WIDTH = __REF_WIDTH__
local REF_HEIGHT = __REF_HEIGHT__
local REFERENCES = {
__REFERENCES__
}

-- MesenCE 2.2.1 returns a 256x239 buffer for 224-line SNES output: buffer
-- row 7 holds the first visible scanline, rows 0..6 and 231..238 are border.
local BUFFER_WIDTH = 256
local BUFFER_HEIGHT = 239
local PICTURE_TOP = 7
local GIVE_UP_FRAMES = 1200

-- Controller 1 presses: { first counter, last counter, button }.
local PRESSES = {
  { 430, 433, "down" },   -- Rendering -> Physics
  { 460, 463, "up" },     -- Physics -> Rendering
  { 480, 483, "up" },     -- Rendering -> Options (wraps upward)
  { 510, 513, "down" },   -- Options -> Rendering (wraps downward)
}

-- Checks in counter order. kind: midfade, exact, black.
local CHECKS = {
  { at = 20,  kind = "midfade", ref = "splash", name = "splash fading in" },
  { at = 120, kind = "exact",   ref = "splash", name = "splash at full brightness", save = "mesen_splash_frame.bmp" },
  { at = 300, kind = "black",   name = "black between splash and menu" },
  { at = 420, kind = "exact",   ref = "menu0",  name = "menu faded in, Rendering selected", save = "mesen_menu_frame.bmp" },
  { at = 450, kind = "exact",   ref = "menu1",  name = "Down: Physics selected", save = "mesen_menu_selection1.bmp" },
  { at = 500, kind = "exact",   ref = "menu4",  name = "Up twice: wrapped to Options", save = "mesen_menu_selection4.bmp" },
  { at = 530, kind = "exact",   ref = "menu0",  name = "Down: wrapped to Rendering", save = "mesen_menu_wrapped0.bmp" },
}

local frames = 0
local nextCheck = 1
local stopped = false
local lines = {}

local function readCounter()
  return emu.readWord(FRAME_COUNTER_ADDRESS, emu.memType.snesWorkRam)
end

local function expectedAt(ref, x, y)
  local i = (y * REF_WIDTH + x) * 2
  return ref.colours[tonumber(ref.pixels:sub(i + 1, i + 2), 16) + 1]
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

local function comparePicture(buf, ref)
  local mismatches, borderNonBlack, report = 0, 0, {}
  for y = 0, REF_HEIGHT - 1 do
    for x = 0, REF_WIDTH - 1 do
      local actual = buf[(y + PICTURE_TOP) * BUFFER_WIDTH + x + 1] & 0xFFFFFF
      local expected = expectedAt(ref, x, y)
      if actual ~= expected then
        mismatches = mismatches + 1
        if #report < 10 then
          report[#report + 1] = string.format("  mismatch x=%d y=%d expected=%06X actual=%06X", x, y, expected, actual)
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

-- Mid-fade: neither black nor the full-brightness reference, and no channel
-- brighter than the reference (brightness only darkens).
local function checkMidFade(buf, ref)
  local lit, equal, brighter = 0, 0, 0
  for y = 0, REF_HEIGHT - 1, 4 do
    for x = 0, REF_WIDTH - 1, 4 do
      local actual = buf[(y + PICTURE_TOP) * BUFFER_WIDTH + x + 1] & 0xFFFFFF
      local expected = expectedAt(ref, x, y)
      if actual ~= 0 then lit = lit + 1 end
      if actual == expected then equal = equal + 1 end
      for shift = 0, 16, 8 do
        if ((actual >> shift) & 0xFF) > ((expected >> shift) & 0xFF) then brighter = brighter + 1 end
      end
    end
  end
  local ok = lit > 0 and brighter == 0 and equal < (REF_WIDTH // 4) * (REF_HEIGHT // 4)
  return ok, string.format("lit=%d equal=%d brighter=%d", lit, equal, brighter)
end

local function countLit(buf)
  local lit = 0
  for i = 1, BUFFER_WIDTH * BUFFER_HEIGHT do
    if buf[i] & 0xFFFFFF ~= 0 then lit = lit + 1 end
  end
  return lit
end

local function writeReport(code)
  local handle = assert(io.open(OUTPUT_DIR .. "/mesen_demodisc_report.txt", "wb"))
  handle:write(string.format("emulatorFrames=%d exitCode=%d\n", frames, code))
  for _, line in ipairs(lines) do handle:write(line, "\n") end
  handle:close()
end

local function finish(code)
  if not pcall(writeReport, code) and code == 0 then code = 7 end
  stopped = true
  emu.stop(code)
end

local function runCheck(check, counter)
  local size = emu.getScreenSize()
  if size.width ~= BUFFER_WIDTH or size.height ~= BUFFER_HEIGHT then
    lines[#lines + 1] = string.format("FAIL %s: unexpected screen size %dx%d", check.name, size.width, size.height)
    return 3
  end
  local buf = emu.getScreenBuffer()
  if check.save then
    if not pcall(writeBmp, OUTPUT_DIR .. "/" .. check.save, buf, size.width, size.height) then return 7 end
  end
  if check.kind == "midfade" then
    local ok, detail = checkMidFade(buf, REFERENCES[check.ref])
    lines[#lines + 1] = string.format("%s %s at counter %d: %s", ok and "PASS" or "FAIL", check.name, counter, detail)
    if ok then return nil end
    return 6
  elseif check.kind == "black" then
    local lit = countLit(buf)
    lines[#lines + 1] = string.format("%s %s at counter %d: litPixels=%d", lit == 0 and "PASS" or "FAIL", check.name, counter, lit)
    if lit == 0 then return nil end
    return 8
  end
  local mismatches, borderNonBlack, report = comparePicture(buf, REFERENCES[check.ref])
  local ok = mismatches == 0 and borderNonBlack == 0
  lines[#lines + 1] = string.format("%s %s at counter %d: reference=%s mismatches=%d of %d borderNonBlack=%d%s",
    ok and "PASS" or "FAIL", check.name, counter, check.ref, mismatches, REF_WIDTH * REF_HEIGHT, borderNonBlack,
    check.save and (" saved=" .. check.save) or "")
  for _, line in ipairs(report) do lines[#lines + 1] = line end
  if ok then return nil end
  return 3
end

local function onFrame()
  if stopped then return end
  frames = frames + 1
  local ok, err = pcall(function()
    if FRAME_COUNTER_ADDRESS == 0 then finish(5) return end
    local counter = readCounter()
    local check = CHECKS[nextCheck]
    if check and counter >= check.at then
      nextCheck = nextCheck + 1
      local code = runCheck(check, counter)
      if code then finish(code) return end
      if nextCheck > #CHECKS then
        lines[#lines + 1] = string.format("frame counter advanced to %d over %d emulated frames", counter, frames)
        finish(0)
      end
      return
    end
    if frames >= GIVE_UP_FRAMES then
      lines[#lines + 1] = string.format("FAIL frame counter at %d after %d frames; next check needs %d",
        counter, frames, check and check.at or -1)
      finish(4)
    end
  end)
  if not ok then
    lines[#lines + 1] = "script error: " .. tostring(err)
    pcall(writeReport, 2)
    stopped = true
    emu.stop(2)
  end
end

local function onInputPolled()
  if stopped or FRAME_COUNTER_ADDRESS == 0 then return end
  local counter = readCounter()
  for _, press in ipairs(PRESSES) do
    if counter >= press[1] and counter <= press[2] then
      emu.setInput({ [press[3]] = true }, 0)
    end
  end
end

emu.addEventCallback(onFrame, emu.eventType.endFrame)
emu.addEventCallback(onInputPolled, emu.eventType.inputPolled)
