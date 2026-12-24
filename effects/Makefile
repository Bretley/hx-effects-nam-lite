# Reference effects: C99, no dependencies beyond libm.
#   make            build fxrender and the tests
#   make test       run every test (no hardware needed)
#   make demo       render the fixtures and Geiger's variants into out/
#   make golden     re-record Geiger's golden metrics (after an intended change)
#   make sharc-check  run the SHARC kernels in the simulator against the reference (bit for bit)
CC ?= cc
CFLAGS ?= -std=c99 -O2 -ffp-contract=off -Wall -Wextra -Wpedantic -Werror -Wshadow -Wconversion -Wno-sign-conversion
LDLIBS = -lm
# the Python for the SHARC checks; on Windows: make PY=../.venv/Scripts/python.exe (tools/check.py sets it)
PY ?= ../.venv/bin/python3

COMMON = common/fx.c common/wav.c common/signals.c
EFFECTS = geiger/geiger.c metronome/metronome.c commander/commander.c corrupt/corrupt.c ottobit/ottobit.c stutter/stutter.c syntax/syntax.c grains/grains.c sequence/sequence.c warp/warp.c doomchug/doomchug.c bethblahem/bethblahem.c puggy/puggy.c greasy/greasy.c drumchapel/drumchapel.c purewhitey/purewhitey.c hostprobe/hostprobe.c cleanface/cleanface.c friedegg/friedegg.c twofold/twofold.c synthguy/synthguy.c bassguy/bassguy.c
LIGHTAMP = lightamp/lightamp.c lightamp/la_claudia.c lightamp/la_friedegg.c lightamp/la_twofold.c
HEADERS = lightamp/*.h common/*.h geiger/*.h metronome/*.h commander/*.h corrupt/*.h ottobit/*.h stutter/*.h syntax/*.h grains/*.h sequence/*.h warp/*.h doomchug/*.h bethblahem/*.h puggy/*.h greasy/*.h drumchapel/*.h purewhitey/*.h hostprobe/*.h cleanface/*.h friedegg/*.h twofold/*.h synthguy/*.h bassguy/*.h
OUT = out

all: $(OUT)/fxrender $(OUT)/test_geiger $(OUT)/test_metronome $(OUT)/test_commander $(OUT)/test_corrupt $(OUT)/test_ottobit $(OUT)/test_stutter $(OUT)/test_syntax $(OUT)/test_grains $(OUT)/test_sequence $(OUT)/test_warp $(OUT)/test_doomchug $(OUT)/test_bethblahem $(OUT)/test_puggy $(OUT)/test_greasy $(OUT)/test_drumchapel $(OUT)/test_purewhitey $(OUT)/test_hostprobe $(OUT)/test_cleanface $(OUT)/test_friedegg $(OUT)/test_twofold $(OUT)/test_lightamp $(OUT)/test_synthguy $(OUT)/demo_bassguy

$(OUT):
	mkdir -p $(OUT)

$(OUT)/fxrender: common/render.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ common/render.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_geiger: geiger/test_geiger.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ geiger/test_geiger.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_metronome: metronome/test_metronome.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ metronome/test_metronome.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_commander: commander/test_commander.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ commander/test_commander.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_corrupt: corrupt/test_corrupt.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ corrupt/test_corrupt.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_ottobit: ottobit/test_ottobit.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ ottobit/test_ottobit.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_stutter: stutter/test_stutter.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ stutter/test_stutter.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_syntax: syntax/test_syntax.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ syntax/test_syntax.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_grains: grains/test_grains.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ grains/test_grains.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_sequence: sequence/test_sequence.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ sequence/test_sequence.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_warp: warp/test_warp.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ warp/test_warp.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_doomchug: doomchug/test_doomchug.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ doomchug/test_doomchug.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_purewhitey: purewhitey/test_purewhitey.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ purewhitey/test_purewhitey.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_drumchapel: drumchapel/test_drumchapel.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ drumchapel/test_drumchapel.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_cleanface: cleanface/test_cleanface.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ cleanface/test_cleanface.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_friedegg: friedegg/test_friedegg.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ friedegg/test_friedegg.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_twofold: twofold/test_twofold.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ twofold/test_twofold.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_lightamp: lightamp/test_lightamp.c $(LIGHTAMP) $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ lightamp/test_lightamp.c $(LIGHTAMP) $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_greasy: greasy/test_greasy.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ greasy/test_greasy.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_puggy: puggy/test_puggy.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ puggy/test_puggy.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_hostprobe: hostprobe/test_hostprobe.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ hostprobe/test_hostprobe.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/demo_bassguy: bassguy/demo_bassguy.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ bassguy/demo_bassguy.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_synthguy: synthguy/test_synthguy.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ synthguy/test_synthguy.c $(COMMON) $(EFFECTS) $(LDLIBS)

$(OUT)/test_bethblahem: bethblahem/test_bethblahem.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ bethblahem/test_bethblahem.c $(COMMON) $(EFFECTS) $(LDLIBS)

# the groove editor's preview sounds (tools/groove-editor/sounds): make kit-sounds
$(OUT)/render_kits: drumchapel/render_kits.c $(COMMON) $(EFFECTS) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -o $@ drumchapel/render_kits.c $(COMMON) $(EFFECTS) $(LDLIBS)

kit-sounds: $(OUT)/render_kits
	mkdir -p ../tools/groove-editor/sounds
	$(OUT)/render_kits ../tools/groove-editor/sounds

# the reference as a shared library, for the SHARC kernels' checks (ctypes)
$(OUT)/libfx.so: $(COMMON) $(EFFECTS) $(LIGHTAMP) $(HEADERS) | $(OUT)
	$(CC) $(CFLAGS) -shared -fPIC -o $@ $(COMMON) $(EFFECTS) $(LIGHTAMP) $(LDLIBS)

sharc-check: $(OUT)/libfx.so
	$(PY) metronome/sharc/click_kernel.py --check
	$(PY) metronome/sharc/click_kernel.py --check --place b3 --seconds 0.5
	$(PY) geiger/sharc/geiger_kernel.py --check --seconds 0.25
	$(PY) commander/sharc/commander_kernel.py --check --seconds 0.25
	$(PY) corrupt/sharc/corrupt_kernel.py --check --seconds 0.25
	$(PY) corrupt/sharc/commander_corrupt_kernel.py --check --seconds 0.25
	$(PY) ottobit/sharc/ottobit_kernel.py --check --seconds 0.25
	$(PY) stutter/sharc/stutter_kernel.py --check --seconds 0.25
	$(PY) syntax/sharc/syntax_kernel.py --check --seconds 0.25
	$(PY) grains/sharc/grains_kernel.py --check --seconds 0.25
	$(PY) sequence/sharc/sequence_kernel.py --check --seconds 0.25
	$(PY) warp/sharc/warp_kernel.py --check --seconds 0.25
	$(PY) doomchug/sharc/doomchug_kernel.py --check --seconds 0.25
	$(PY) purewhitey/sharc/purewhitey_kernel.py --check --seconds 0.25
	$(PY) drumchapel/sharc/drumchapel_kernel.py --check --seconds 0.25
	$(PY) greasy/sharc/greasy_kernel.py --check --seconds 0.25
	$(PY) puggy/sharc/puggy_kernel.py --check --seconds 0.25
	$(PY) bethblahem/sharc/bethblahem_kernel.py --check --seconds 0.25
	$(PY) hostprobe/sharc/hostprobe_kernel.py --check --seconds 0.25
	$(PY) synthguy/sharc/synthguy_kernel.py --check --seconds 0.25
	$(PY) bassguy/sharc/bassguy_kernel.py --check --seconds 0.25
	$(PY) cleanface/sharc/cleanface_kernel.py --check --seconds 0.25
	$(PY) friedegg/sharc/friedegg_kernel.py --check --seconds 0.25
	$(PY) lightamp/sharc/la_kernel.py la_claudia,la_friedegg,la_twofold --check --seconds 0.25
	$(PY) hostprobe/sharc/hb_check.py
	$(PY) hostprobe/sharc/mbox_check.py
	$(PY) hostprobe/sharc/pcs_check.py

test: all
	$(OUT)/test_geiger geiger/golden.txt
	$(OUT)/test_metronome
	$(OUT)/test_commander
	$(OUT)/test_corrupt
	$(OUT)/test_ottobit
	$(OUT)/test_stutter
	$(OUT)/test_syntax
	$(OUT)/test_grains
	$(OUT)/test_sequence
	$(OUT)/test_warp
	$(OUT)/test_doomchug
	$(OUT)/fxrender describe doomchug | diff -u doomchug/params.json - && echo "doomchug params.json up to date"
	$(OUT)/test_purewhitey
	$(OUT)/fxrender describe purewhitey | diff -u purewhitey/params.json - && echo "purewhitey params.json up to date"
	$(OUT)/test_drumchapel
	$(OUT)/fxrender describe drumchapel | diff -u drumchapel/params.json - && echo "drumchapel params.json up to date"
	$(OUT)/test_greasy
	$(OUT)/test_cleanface
	$(OUT)/test_friedegg
	$(OUT)/test_twofold
	$(OUT)/test_lightamp
	$(OUT)/fxrender describe twofold | diff -u twofold/params.json - && echo "twofold params.json up to date"
	$(OUT)/fxrender describe greasy | diff -u greasy/params.json - && echo "greasy params.json up to date"
	$(OUT)/test_puggy
	$(OUT)/fxrender describe puggy | diff -u puggy/params.json - && echo "puggy params.json up to date"
	$(OUT)/test_bethblahem
	$(OUT)/fxrender describe bethblahem | diff -u bethblahem/params.json - && echo "bethblahem params.json up to date"
	$(OUT)/test_hostprobe
	$(OUT)/fxrender describe hostprobe | diff -u hostprobe/params.json - && echo "hostprobe params.json up to date"
	$(OUT)/test_synthguy
	$(OUT)/fxrender describe synthguy | diff -u synthguy/params.json - && echo "synthguy params.json up to date"
	$(OUT)/fxrender describe warp | diff -u warp/params.json - && echo "warp params.json up to date"
	$(OUT)/fxrender describe sequence | diff -u sequence/params.json - && echo "sequence params.json up to date"
	$(OUT)/fxrender describe grains | diff -u grains/params.json - && echo "grains params.json up to date"
	$(OUT)/fxrender describe syntax | diff -u syntax/params.json - && echo "syntax params.json up to date"
	$(OUT)/fxrender describe stutter | diff -u stutter/params.json - && echo "stutter params.json up to date"
	$(OUT)/fxrender describe ottobit | diff -u ottobit/params.json - && echo "ottobit params.json up to date"
	$(OUT)/fxrender describe corrupt | diff -u corrupt/params.json - && echo "corrupt params.json up to date"
	$(OUT)/fxrender describe commander | diff -u commander/params.json - && echo "commander params.json up to date"
	$(OUT)/fxrender describe metronome | diff -u metronome/params.json - && echo "metronome params.json up to date"
	$(OUT)/fxrender describe geiger | diff -u geiger/params.json - && echo "params.json up to date"

golden: $(OUT)/test_geiger
	$(OUT)/test_geiger --write-golden geiger/golden.txt

demo: all
	mkdir -p $(OUT)/fixtures $(OUT)/geiger
	$(OUT)/fxrender fixtures $(OUT)/fixtures
	$(OUT)/fxrender geiger $(OUT)/fixtures/chord_e.wav $(OUT)/geiger/crush.wav gain=12 rate=6000 bits=4 curve=0 tone=0.7 output=-6
	$(OUT)/fxrender geiger $(OUT)/fixtures/chord_e.wav $(OUT)/geiger/fold.wav gain=24 rate=48000 bits=16 curve=4 tone=0.9 output=-9 aa=1
	$(OUT)/fxrender geiger $(OUT)/fixtures/chord_e.wav $(OUT)/geiger/radio.wav gain=18 rate=3000 bits=6 curve=13 tone=0.35 output=-3
	mkdir -p $(OUT)/metronome
	$(OUT)/fxrender metronome $(OUT)/fixtures/chord_e.wav $(OUT)/metronome/click_4-4.wav time=0.5 meter=4 level=0.4
	$(OUT)/fxrender metronome $(OUT)/fixtures/silence.wav $(OUT)/metronome/wood_3-4_eighths.wav time=0.436364 meter=3 sound=1 subdiv=2 level=0.7
	$(OUT)/fxrender metronome $(OUT)/fixtures/silence.wav $(OUT)/metronome/beep_5-4.wav time=0.666667 meter=5 sound=2 level=0.6
	@echo "demo WAVs in $(OUT)/geiger and $(OUT)/metronome"

clean:
	rm -rf $(OUT)

.PHONY: all test golden demo clean sharc-check
