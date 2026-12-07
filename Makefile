.DEFAULT_GOAL := all
.DELETE_ON_ERROR:

TARGET := helengine_snes
BUILD_DIR := build
OBJECT_ROOT ?= $(BUILD_DIR)/obj
ROM_TITLE := HELENGINE SNES
GENERATED_DIR := $(BUILD_DIR)/generated

CXX := mos-snes-clang++
# -Iassets: generated graphics (assets/splash/*.inc from tools/snes_background.py).
# -I$(GENERATED_DIR): the ROM bank 1 asset address header from tools/rom_bank.py.
CXXFLAGS := -std=c++20 -fno-exceptions -fno-rtti -Os -Wall -Wextra -Werror -Isrc -Iassets -I$(GENERATED_DIR) -MMD -MP

SOURCES := $(wildcard src/*.cpp) $(wildcard src/platform/snes/*.cpp)
OBJECTS := $(patsubst src/%.cpp,$(OBJECT_ROOT)/%.o,$(SOURCES))
RAW_ROM := $(BUILD_DIR)/$(TARGET).raw.sfc
ELF := $(BUILD_DIR)/$(TARGET).elf
MAP := $(BUILD_DIR)/$(TARGET).map
ROM := $(TARGET).sfc

# LoROM bank 1 ($01:8000-$01:FFFF): DMA-only menu graphics, appended after
# the linked bank 0. Order here is the order in the bank.
BANK1_ENTRIES := \
	MenuPalettesIdle=assets/menu/menu_palettes_idle.bin \
	MenuPalettesSelected=assets/menu/menu_palettes_selected.bin \
	MenuTilemap=assets/menu/menu_tilemap.bin \
	MenuTiles=assets/menu/menu_tiles.bin
BANK1_FILES := $(foreach entry,$(BANK1_ENTRIES),$(word 2,$(subst =, ,$(entry))))
BANK1_IMAGE := $(GENERATED_DIR)/rom_bank1.bin
BANK1_HEADER := $(GENERATED_DIR)/SuperNintendoRomBank1.hpp

.PHONY: all clean FORCE

all: $(ROM)

$(BANK1_IMAGE) $(BANK1_HEADER) &: $(BANK1_FILES) tools/rom_bank.py
	@mkdir -p $(GENERATED_DIR)
	python3 tools/rom_bank.py --bank 1 --out-bin $(BANK1_IMAGE) --out-header $(BANK1_HEADER) $(BANK1_ENTRIES)

# Sources may include the generated header; make sure it exists before the
# first compile (afterwards -MMD tracks it like any other header).
$(OBJECTS): | $(BANK1_HEADER)

$(OBJECT_ROOT)/%.o: src/%.cpp
	@mkdir -p $(dir $@)
	@echo "    [CXX] $<"
	$(CXX) $(CXXFLAGS) -c -o $@ $<

# The SDK link script emits the raw 32 KiB image directly and drops an ELF
# sidecar next to it as <output>.elf; move the sidecar to the documented name.
$(RAW_ROM): $(OBJECTS)
	@echo "    [LD]  $@"
	$(CXX) $(CXXFLAGS) -Wl,-Map,$(MAP) -o $@ $(OBJECTS)
	mv $@.elf $(ELF)

$(ROM): FORCE $(RAW_ROM) $(BANK1_IMAGE) tools/finalize_rom.py tools/validate_rom.py
	python3 tools/finalize_rom.py --title "$(ROM_TITLE)" --append $(BANK1_IMAGE) $(RAW_ROM) $@
	python3 tools/validate_rom.py --title "$(ROM_TITLE)" $@

clean:
	rm -rf "$(BUILD_DIR)" "$(OBJECT_ROOT)" "$(ROM)"

FORCE:

-include $(OBJECTS:.o=.d)
