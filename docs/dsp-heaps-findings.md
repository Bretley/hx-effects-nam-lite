# The DSP's heaps (HX Effects 3.80.0, stock Entry 2; 2026-12-11, offline)

Where the SHARC's internal memory goes at run time, read from the stock boot stream. Nothing here was run on the unit.

## Memory blocks (from the boot stream's addresses)

| Block | Normal words | Size | Written at boot | Never written at boot |
|---|---|---|---|---|
| 0 | 0x8C000..0x9E000 | 73,728 | 48,716 | 25,012 (one region 0x905DC..0x965DE, 24,578) |
| 1 | 0xAC000..0xBE000 | 73,728 | 49,101 | 24,627 (one region 0xAC000..0xB2000, 24,576) |
| 2 | 0xC0000..0xC8000 | 32,768 | 28,416 | 4,352 (0xC6F00..0xC8000) |
| 3 | 0xE0000..0xE8000 | 32,768 | 18,385 | 14,383 (0xE47D2..0xE8000: where this repo's kernels go) |

48-bit code in Block 0 runs from 0x8C100 (ISA); much of the program is VISA, loaded as short words (tag 3) at
0x13xxxx (Block 0) and 0x16xxxx..0x17xxxx (Block 1).

## The heap set-up

A VISA routine at short-word 0x1779B4.. (in the tag-3 record at Entry 2 word 41517, short address 0x1775B8) calls
one heap-initialising function, ISA **0x8C6CF**, once per heap, after loading the heap's start, end and size; each
heap's descriptor is three words in Block 0 from 0x9D329 (start / end / size, 0x9D329..0x9D343). Read by pattern
(32-bit immediates in the parcel stream; every size equals end - start, which is the check):

| # | Region | Start..end | Size (words) | Use |
|---|---|---|---|---|
| 1 | Block 0 | 0x96A5A..0x9B576 | 19,228 (0x4B1C) | top-level program DM (= Blob 0 header word 3; global-eq-findings.md) |
| 2 | Block 3 | 0xE19F4..0xE3C81 | 8,845 (0x228D) | top-level program PM (= Blob 0 word 4) |
| 3 | DDR2 | 0x328000..0x32F000 | 28,672 (0x7000) | not traced |
| 4 | Block 0 | 0x9B676..0x9C016 | 2,464 (0x9A0) | not traced |
| 5 | Block 1 | 0xB2000..0xB6C10 | 19,472 (0x4C10) | not traced |
| 6 | DDR2 | 0x292E2C..0x2A8DF6 | 90,058 (0x15FCA) | "Heap 6": large buffers (delays); moved to 0x30D100 by this repo for NAM's slots |
| 7 | DDR2 | 0x2A8DF6..0x2A912C | 822 (0x336) | not traced (just below the IR store at 0x2A912C) |
| 8 | Block 0 | 0x9C016..0x9C998 | 2,434 (0x982) | not traced |
| 9 | Block 0 | 0x9C998..0x9D31A | 2,434 (0x982) | not traced |

The preset's blocks do not get memory from free heap space as they load: each of the 16 effect harnesses in the
top-level program holds a fixed-size model slot (DM, PM and SDRAM words; e.g. the cab container 454 / 274 / 5120,
tools/verify_cabs.py), and those come out of heaps 1 and 2, sized by Line 6 to the stock totals with no slack
(the global EQ's -33). Heap 6's 90,058 DDR2 words are close to 16 x 5,120: probably the slots' SDRAM (not proven).

## The two big unwritten regions are not heaps

Neither 0x905DC..0x965DE (Block 0) nor 0xAC000..0xB2000 (Block 1) is set up by this routine, and no data word in
the boot stream points into them. So they are not free either:

- Block 0's region ends at 0x965DE, which the routine loads first (with 0x965E4) before the heaps; the top-level audio
  buffers' pointer table is at 0x965EA (zero at boot, filled at run time). Most likely the audio buffer pool.
- Block 1's region: ISA code near the heap function (0x8C2FE..0x8C694, 0x8CC97, 0x8CF22) loads 0xB0000, 0xB0C80,
  0xB0870, 0xB0770, 0xAD140, 0xB0400, 0xB0210 (encoding 0x013E..., not decoded: no SHARC disassembler here).
  Most likely the C runtime's stack(s) and system area: a stack top at 0xB0000 growing down to 0xAC000.
- Block 2's 4,352 words at the top: NAM's code and staging in NAM builds; the rest probably stacks (the notes put the
  stacks in Block 2). Not decoded.

## What would free internal memory

Moving one of heaps 4, 5, 8 or 9 (or part of heap 1/2's users) to DDR2, as was done for Heap 6, frees that much
internal memory, at the price of slower memory for whatever uses it. Heap 5 (19,472 words in Block 1) is the biggest.
Before any move: find what allocates from each heap (the callers of the allocator that takes these descriptors) and
measure those blocks. Needs a SHARC (ISA + VISA) disassembler; upstream (nocaseguy's hx-stomp-nam-lite, main) has a
VISA one (tools/sharc/visa_dis.py, GPL).

## Reading them live: the Probe's Mode Mem (built 2026-12-11, not yet on the unit)

Mode 4 (Mem) of the Probe (effects/hostprobe) sends one page of DSP memory a frame, every 3.02 s: 26 words from a
start at a stride, the 19 pages of hostprobe_kernel.py PAGES in turn (about 57 s a round): the heap descriptors,
the audio buffer pointer table, samples across heaps 1-9, the two big unwritten regions and Block 2's top. Read only.
Checked bit for bit against the C reference in ssim (496 instructions, 232 data words, worst 1,355 cycles a call);
tools/dsp_mem.py decodes it (the reference's output through 44.1 kHz, a 40 ppm clock and noise: all 19 pages, 0 words
wrong). The pages least sure to be memory (Block 1's bottom) come last.

Image: build/HX_Effects_v3.80.0_Amps_Effects_NoNam_HostProbe_FxGate_FxEQ_PresetGate1_GRMeter10_LooperRC5.hxf
(MD5 727c219b…, ALL OK): the unit's image (e888b3b4) with the Probe in Drum Chapel's place (Delay > Mono > "Probe").

Session (about 15 minutes):
1. Back up in HX Edit; close it. Flash the probe image.
2. Put the IR-2 in bypass (its footswitch) so the tones reach its USB recording clean; plug the IR-2's USB in.
3. A preset with only the Probe: Mode Mem, Level about 50 %. Do not save the preset with Mode at Mem.
4. `python tools/dsp_mem.py listen --seconds 70 --device <IR-2 input> --save probe_empty.wav`
5. Add heavy blocks to the same preset (an amp, a big reverb, a pitch block), then record again as probe_heavy.wav;
   `python tools/dsp_mem.py diff probe_empty.wav probe_heavy.wav` shows which words the heavy blocks changed.
6. Flash the normal image back (e888b3b4).

If the DSP stops (no sound, no frames) on the last pages, Block 1's bottom is not readable memory: power-cycle; the
Probe starts in Report mode after a restart unless the preset was saved with Mode at Mem.

## On the unit, 2026-12-11 (probe image 727c219b, recorded through the IR-2's USB in bypass, Level 10 %)

Two rounds: the Probe alone (DSP load 21 %), then with an amp, a big reverb and a pitch block before it (61 %).
build/dsp_mem/probe_empty.wav and probe_heavy.wav (not in git); every frame's checksum good; reading Block 1's
bottom did not upset the DSP.

- **Every heap is handed out at boot.** The descriptors at 0x9D31A.. are triples (start, end, allocated-to): heaps
  1, 2, 3, 4, 6, 7 are allocated to their end, heap 5 to 8 words short, heaps 8 and 9 to 1 word short; five small
  buffers at 0x965EA..0x96A5A the same way. Heap 3 is 0x328000..0xED7000 (about 12 M words of DDR2), not the
  0x7000 the pattern read gave. Heaps 8 and 9 hold pointers into heap 5 (slot tables). Nothing is allocated as
  presets load: the slots are fixed.
- **Heavy preset vs Probe alone:** heap 3 filled with small floats (delay and reverb lines: 18 of 26 samples); a few
  words in heaps 1, 2, 4, 5, 8, 9 and moved heap 6 (slot state). Nothing changed in Block 0's big region, Block 1's
  bottom or Block 2's top.
- **Block 0's region 0x905DC..0x965DE:** zero in its lower third, the rest code-like words; the same in both presets,
  so not the preset's code; written at run time by something else (not traced).
- **Block 1's bottom 0xAC000..0xB2000 (24,576 words):** all zero, in both. Either unused or not real memory: a
  write-and-read-back test would tell (not done: something not in these presets, the looper or the tuner, might use
  it).
- **Block 2's top 0xC6F00..about 0xC7600:** power-up noise in both: never written, so free in these presets; above
  it, address-like words (the stack).
- **After the looper (recorded and played) and the tuner (opened, a note played):** Block 1's bottom and Block 2's top
  unchanged (still zero and power-up noise); only heap 3's delay lines and a word of heap 2 moved. So neither the
  looper nor the tuner uses them. (While the RC-5 played its loop into the path no frames decoded; stopped, all 22 did.)
  Next: a write-and-read-back test of Block 1's bottom, to know whether it is real memory.
- **With the guitar plugged in and played (the heavy preset):** Block 1's bottom still all zero, Block 2's top still
  power-up noise; the slot heaps and heap 3 moved as before (a delay word went from 1e-6 to -0.025: real signal). So
  they are not audio buffers in this path. Not yet shown: that Block 1's bottom is real memory (the write test).

## The write test: the Probe's Mode Write (built 2026-12-11, not yet on the unit)

Mode 5 (Write) of the Probe: at each frame's first sample it reads 26 words across Block 1's bottom (0xAC000 + k x
983, the words page 16 of Mode Mem samples), counts the ones that no longer hold what it wrote a frame (3.02 s)
before, then writes each anew: its address XOR a key that moves by 0x9E3779B9 every frame. The frame ("PRBW"):
frames tested, bad words this frame and in all, the idle word, the 26 words as read. All bad words after the first
test: the region is not memory (reads 0 or a constant); none, over minutes of playing: real memory nothing else
touches. It leaves the last pattern there. `tools/dsp_mem.py wtest REC.wav` reports it.

Checked bit for bit against the C reference in ssim (552 instructions, worst 1,465 cycles a call), including a word
changed behind its back between tests (counted, kernel and reference agree); decoded from the reference's output
through 44.1 kHz and noise. Image: build/HX_Effects_v3.80.0_Amps_Effects_NoNam_HostProbe_FxGate_FxEQ_PresetGate1_
GRMeter10_LooperRC5.hxf, MD5 72afe2dd…, ALL OK (Mem and Write both in it; the Mem-only image 727c219b is in
build/keep_before_probe/probe_mem_727c219b.hxf).

Session: as for Mode Mem (the Probe last before the FX Loop, Level 10 %, the IR-2 bypassed, the RC-5 stopped), Mode
Write, guitar plugged in and played; `python tools/dsp_mem.py listen --seconds 120 --device <IR-2> --save probe_wtest.wav`
then `python tools/dsp_mem.py wtest probe_wtest.wav`. Then flash the normal image back (e888b3b4).
- **On the unit (2026-12-11, image 72afe2dd, guitar played, 120 s): Block 1's bottom is not memory.** 48 tests, every
  word of every test bad (1,222 in all): each word reads 0 three seconds after it was written, every frame. Writes
  there go nowhere and reads give 0; the DSP did not mind (no fault, load steady). So Block 1's memory starts at
  0xB2000 (49,152 words to 0xBE000: 1.5 Mbit), and the 24,576 "unwritten" words were never there. Block 2's top
  (about 1,800 words of power-up noise) remains the only never-written internal memory found.

## Block 0's "unwritten region" explained (2026-12-12, offline, stock 3.80 Entry 2)

The region 0x905DC..0x965DE is not a separate area: **its top two thirds are the ISA (48-bit) code, read as 32-bit
words, and its lower third is not memory.**

- The 48-bit code the boot stream loads at 0x8C100..0x8EE93 (instruction addresses) is stored at normal-word addresses
  **N = 0x92000 + 1.5 x (A - 0x8C000)** (two instructions = three normal words, six bytes each, little-endian): it
  occupies 0x92180..0x965DC, ending exactly where the region ends. 14 of the 15 live code-like samples from the Probe
  (Mode Mem) and all 26 top words at 0x965C4.. equal the code's bytes under this rule (the 15th, 0x95A56, differs:
  not traced). The earlier boot-stream map put the code at 0x8C000..0x905DC, which is why the region looked
  unwritten.
- So Block 0's real memory starts at 0x92000, as Block 1's does at 0xB2000: both blocks are 0x6000 words (24,576)
  smaller than their address ranges. 49,152 words (1.5 Mbit) each, plus Blocks 2 and 3 at 32,768 (1 Mbit) each, is
  5 Mbit, the chip's internal RAM. Block 1's hole was proven by the write test; Block 0's lower third (0x8C000..0x92000)
  read zero in every recording and is the same size and place, so it is taken to be the same (not write-tested).
- A scan of the boot stream for addresses in 0x905DC..0x965DE (ISA immediates, 32-bit data, VISA short-word pairs, in
  normal, short and long forms) finds a few dozen values around 0x90F80..0x90F8C and 0x91114 in the DDR2 data records
  and VISA code. Under this result they cannot be addresses of memory: probably other constants (not traced).

**Result: Block 0 has no free memory.** Real memory 0x92000..0x9E000: interrupt vectors and ISA code to 0x965DC, the
audio buffer pointer table and small buffers, heaps 1, 4, 8, 9 and the heap descriptors, then the VISA code loaded at
short-word 0x13A6E6.. (normal 0x9D373..0x9E000). The only never-written internal memory found remains Block 2's top
(about 1,800 words).

## Sizing: Geiger as an overlay, and NAM + the FX Loop EQ together (2026-12-12, offline)

From the manifests of a default full build (NAM, `build_all.py --no-check`) and a `--no-nam` one. Block 3 normal
words, with NAM (48-bit code converted as N = 0xE0000 + 1.5 (A - 0xE0000)):

| What | Where | Words |
|---|---|---|
| NAM (2 slots, far layers d = 17 in DDR2) | 0xE4850..0xE6D68 | 9,496 |
| Geiger: data 278 + code 369 instructions | 0xE6D70..0xE70B2 | about 834 |
| Commander/Corrupt: data 353 + code 542 instructions | 0xE70C0..0xE754E | about 1,166 |
| Overlay region: data 316 (Ottobit) + code 1,107 (Drum Chapel) | 0xE7550..0xE7ADF | 1,423 |
| Overlay stub: data 48 + code 153 instructions | 0xE7AE0..0xE7BF8 | about 280 |
| **Free (b3_free)** | 0xE7C00..0xE7C20 | **32** |
| Click: data, then code to 0xE7F77 | 0xE7C20.. | |

The FX Loop EQ (`tools/fxeq_patch.py`) needs 225 instructions + 542 data words, **about 880 words**. (build.py's
help says about 450; the tool's own figure is the one to use.)

**Geiger as an overlay frees about 834 words**, all of it: its code (554 normal words) and data (278) are smaller than
the region's largest member's (1,107 and 316), so the shared region does not grow. Its curves are already in DDR2.
Free would be about 866 words: **about 15 short of the EQ**, before the stub's per-member descriptor. Trimming the
EQ's data a little, or making Commander/Corrupt an overlay too (frees about 1,130 more: their data, 353, would grow
the region's data by 37), would cover it. Cost: a swap moves Geiger's code, data and slots at 2.63 cycles a word,
about 2,200 cycles, roughly 1.5 % of a 16-sample call; Geiger with another overlay in a preset would cost about 3-4 %
more, as the measured pairs do. Check before use: Geiger bit for bit through the stub in ssim with a swap every call,
its charge by OVL_COST's rule (worst + words moved x 2.70, x 1.15), then a stress preset on the unit.

**A cheaper route: Block 2's gap.** The stock boot stream's last Block 2 data ends at 0xC6EF5, and the first 48-bit
code in the tail (NAM's in a NAM build, the Probe's in the probe image) starts at 0xC4EF8, normal 0xC7674. Between
them, about **1,900 words** were power-up noise in every Probe recording (Mode Mem, page 0xC6F00 stride 174: noise up
to 0xC75CC, code from 0xC767A). That is the same place in a NAM build (NAM's code and staging are above 0xC7674). The
EQ's 880 words would fit there with about 1,000 to spare, no overlay and no swap cost. Open risk: where the C stack is
was not found (the earlier "stack" above the noise was the Probe's own code). Nothing wrote the gap in five sessions,
but a check of the gap on a NAM + EQ build under load (the Probe's Mem mode) should come before relying on it.

### Built: NAM + FX gate + FX EQ with the EQ in Block 2's gap, and the Probe on the gap (2026-12-12, not flashed)

`build.py full --fx-gate --fx-eq -- --hostprobe` (then gatepreset, grmeter, looper_rc5): tools/fxeq_patch.py found
Block 3 too full (32 words) and put the EQ in Block 2's gap: code 0xC6F00..0xC7053, data 0xC7053..0xC7271; above it,
0xC7272..0xC7674, the gap stays unused, then NAM's code. The EQ's data is 522 zeros and 20 band constants, now written
as two zero fills and one 20-word record, which keeps Entry 2 under its 512 KiB partition (it was 816 bytes over with
the data written out; 1,248 bytes left now). The EQ's simulator checks ran on this image's own Entry 2. The Probe's Mem
pages now read the gap's edges, the EQ's words, the unused rest of the gap and Block 2's last words.
Image: build/HX_Effects_v3.80.0_NAM_Amps_Effects_HostProbe_FxGate_FxEQ_PresetGate1_GRMeter10_LooperRC5.hxf,
MD5 728c8659…, ALL OK.

Session: a preset with NAM, the FX Loop (or Return) with some EQ bands moved, and the Probe last before the FX Loop at
Level 10 %, Mode Mem; IR-2 bypassed, RC-5 stopped. Play for a few minutes, including NAM and a heavy preset, while
`python tools/dsp_mem.py listen --seconds 240 --device <IR-2> --save probe_nameq.wav` records. Pass if: the EQ works by
ear, NAM sounds right, the gap above the EQ (0xC7272..0xC7674, and 0xC765A..) reads the same power-up noise in every
round, and the EQ's words hold its code and its band constants.

**On the unit (2026-12-12, image 728c8659, 240 s while playing; 79 Mem frames, 5 rounds of the 16 pages; idle 58.8 %):**
the gap above the EQ (0xC7272..0xC7674: 52 words sampled, including its last 26 below NAM's code) read the same
power-up noise in all 5 rounds: nothing wrote it. The EQ's code reads back at 0xC6F00.., and two of its per-jack
filter-state words (0xC7076, 0xC7098) changed between rounds: the EQ running on audio. The stock data's end and NAM's
staging end (zeros to 0xC7FF7, never-written noise above) are as built. So far Block 2's gap holds the EQ beside NAM
with no sign of another user; the by-ear check is the user's.
By ear (the user, same image, Probe bypassed): the EQ works (+12 dB at 62.5 Hz, -15 dB at 2 and 4 kHz clearly heard).
NAM ran in the preset but was not judged by ear (no capture loaded); its code and memory are untouched by this change.

## The unused effect slots (2026-12-12, offline, stock firmware)

**The top-level program** (Blob 0 header: 115 members at word 11 = 0x16; totals DM 19,228 = 19,196 + 32, PM 8,845,
SDRAM 12,251,136 at words 3/4/5): input, zones, split / join, output stage, tuner (member 85), then the sixteen slots
and the looper. The App slot table (Entry 3, `HelixFx_App` word 9, 32-byte entries, word 4 = member + 1) names them:

| Members | Slot | DM / PM / SDRAM each |
|---|---|---|
| 89..101 | fx.0 .. fx.12 | 942 / 486 / 405,504 (the stereo effect container) |
| 102..104 | fx.13 .. fx.15 | 1,884 / 780 / 405,504 (the amp + cab container) |
| 105 | looper | 311 / 12 / 5,760,000 |
| 107..114 | modulators (0x600009) | 0 |

**Allocation is in member order, exactly.** Heap 1 (DM) = 32 words, then each member's DM in order, ending at
0x9B576, the heap's end; heap 2 (PM) = each member's PM in order from 0xE19F4, ending at 0xE3C81. So a slot's room is
fixed by its member record (words 13..15), and the heaps were sized to the totals with no slack.

**What stock leaves idle**: the stock app's slot table uses fx.0..5 and fx.13..15 only, so fx.6..12 (members 95..101)
are reserved and never used: 7 x 942 = 6,594 DM words (Block 0) and 7 x 486 = 3,402 PM words (Block 3), plus 2.8 M
SDRAM words. In build.py's images fx.9 (Global EQ) and fx.10 (input gate) are used, leaving fx.6..8, fx.11, fx.12:
4,710 DM and 2,430 PM words.

**Reclaiming without renumbering**: shrink the idle members' records in place (words 13..15) and the header totals to
match. No member moves in the numbering, so the slot table, the App blob's tags and the ARM's lookups by name stay as
they are. The members after them (fx.13..15, the looper) get their room lower down, and the room freed collects at the
top of heap 1 and heap 2 (the heaps' bounds are immediates in the DSP code, not taken from the header).

**Checks so far**: the DSP engine takes the member count and sizes from the header (generic; heaps 8 and 9, 2,434
words each, look per member, not per slot: 115 x 21 + 19). A scan of the stock boot stream for constants inside the
members that would move: heap 1 (DM), 5 distinct values, 3 inside fx.10..12; heap 2 (PM), 44 values spread across
every member's range, fx.13..15 included, in `R = imm` form: constants by their look, not proven. **Open**: whether the
boot accepts totals below the heap sizes (it rejects more: -33), and whether any of those constants is a pointer.
Both are a test build's question: one idle slot shrunk, then the unit's boot and log, and the probe reading the heaps.

**Test image (built, not flashed):** `tools/slotshrink_patch.py BASE fx.6` makes fx.6 (member 95) an empty
placeholder and lowers the header totals by 942 / 486 / 405,504 (word 6 by 8). On the normal image:
`..._LooperRC5_Shrink1.hxf`, MD5 e9f4d5b2..., verified ALL OK (only 11 words of Blob 0 differ; the loader model
accepts it). The layout the totals give: fx.7..15, the looper and the modulators move down by 942 DM / 486 PM; freed
DM 0x9B1C8..0x9B576 (942 words, Block 0) and PM 0xE3A9B..0xE3C81 (486 words, Block 3) at the heaps' tops. What moves
and is in use on this image: fx.9 (Global EQ), fx.10 (input gate), fx.13..15 (amps), the looper.
**On the unit (2026-12-12): boot failure -4.** The shrink image (e9f4d5b2) stops at boot with "Boot Failure -4" (the
user's reading of the screen: "fail -4 app ..."). So the boot does not accept the shrunk top-level program as it
stands: either totals below the heap sizes, a placeholder where the app expects the fx.6 harness at start-up, or a
moved address. Normal image reflashed from updater mode.
**What looked for fx.6:** the App model's slot table (Entry 3, `HelixFx_App` word 9) names the model each slot gets
when the App loads at boot: `HD2_AppFxHarnessMono` in all sixteen fx slots, `NO_ASSET` (model 3) in the 36 zone
placeholders. So the boot built a harness in the emptied member. Second test image: the same shrink plus fx.6's
start-up model -> NO_ASSET (one word of Entry 3): MD5 affddcbd..., verified ALL OK, not flashed.
**On the unit (2026-12-13): Boot Failure -4 again** with fx.6's start-up model at NO_ASSET (affddcbd). So the slot
table's model is not (or not the only) cause: something else at start-up needs fx.6's harness member, or rejects the
lowered totals. Normal image reflashed from updater mode.
**Why both shrink images failed (traced offline, 2026-12-13):** the App blob (Entry 4, the App model's DSP
description) has 7 paths into each fx slot's harness, set up at boot for all sixteen: the slot itself (tag = member
+ 1) and its children 2, 3, 6, 7, 8 and 11 (the harness's mixers: bypass, trails). For fx.6 (tag 96): `[1,96]`,
`[2,96,2]`, `[2,96,3]`, `[2,96,6]`, `[2,96,7]`, `[2,96,8]`, `[2,96,11]`. An emptied member has no children, so those
paths fail and the boot stops with -4; the slot table's start-up model is not involved. (Entry 3 holds no copy of the
header totals.) The memory sits almost all in the harness's child 5, the modelSlot (composite 0x600010:
930 DM / 480 PM / 405,504 SDRAM of the harness's 942 / 486 / 405,504); no path names it. So the next try keeps the
harness and its pieces and gives fx.6 a copy of composite 0x600004 whose modelSlot child reserves nothing: the paths
stay valid, and 930 DM / 480 PM per slot come free.
**Third test image (built, not flashed):** `tools/slotshrink_patch.py` rewritten. fx.6 keeps a harness: composite
0x6001CC, a copy of 0x600004 whose model-area record (child 5, 0x600010) reserves nothing; fx.6's member points at it
and needs 12 DM / 6 PM; the header totals drop by 930 / 480 / 405,504; the slot table is untouched. The copy (with a
composite table one entry longer) makes Blob 0 0x7F658 words, past this build's 0x7F000-word buffer, so Entry 2's
buffer size goes to 0x80000, into the 0xA000 words of DDR2 above it that only NAM uses (no-NAM images only; the
overlays' rings start above them). `..._LooperRC5_Shrink1.hxf` MD5 571c7c44..., verified ALL OK. Freed: DM
0x9B1D4..0x9B576 (930 words, Block 0), PM 0xE3AA1..0xE3C81 (480 words, Block 3).
**On the unit (2026-12-13): Boot Failure -4 a third time** (571c7c44: fx.6 on a harness copy with a model area that
reserves nothing, Blob 0 buffer 0x80000). So keeping every child is not enough: either the model area's own
reservation is checked (the App or the DSP needs room there at start-up), or the buffer change, or something else
in start-up still differs. Not chased further on the unit; normal image back from updater mode.
**Seeing the failing check:** `tools/bootlog_patch.py` (a diagnostic patch) records every error the two loggers
(0x280D3894, 0x280D38D8: code, file, line) see in a ring of eight, and the Boot Failure screen draws the last five on
the other strips (file name / "line code", oldest first). Built on the third shrink image:
`..._Shrink1_BootLog.hxf` MD5 b961f6fb..., verified ALL OK (emulator: both loggers record and resume exactly; the
screen hook draws the right five). Not flashed yet.
**What the boot-error screen showed (2026-12-13):** the first logged error is `appDspTuner.c` line 121, code -4:
the tuner's set-up (0x280FA098) looks up its three parameters (0x102A, 0x102B, 0x1022) and sets each on the DSP
(0x280ECC98 -> 0x28115510); that call fails. The tuner (member 85) is before fx.6 and does not move, so it is most
likely the first thing to talk to a DSP whose top-level program did not load. Next: the DSP's boot code, whether it
compares Blob 0's header totals with its fixed heap sizes.
**Deeper (offline):** the tuner's set call goes (0x28115510, a jump to SRAM) to 0x1000A794, which returns -4 when the
parameter's DSP object is not active: 0x1000BC5C tests `([obj + 0x24] & 3) == 3`. An object becomes active when the
DSP has confirmed building it, so with each shrunk program the DSP never finished building its objects: the failure
is on the DSP side, after Blob 0 loads (not the -33 heap bound). The inner error goes to an SRAM copy of the logger
(0x1000D618 / 0x1000D698), which bootlog_patch.py does not hook. Why the DSP fails is not traced (needs the DSP's
build code). An alternative that changes nothing in the program: the model areas of slots that never hold a block
are already unused at fixed addresses (fx.6: DM member start + 6 .. + 936, PM member start + 3 .. + 483), if the
DSP leaves them alone after boot (to be checked with the probe).
**Write test in fx.6's model area (built, not flashed):** `HOSTPROBE_WTEST=0x9846F,35 build.py full --no-nam --fx-gate
--fx-eq -- --hostprobe` (the override is new in hostprobe_kernel.py) -> `..._NoNam_HostProbe_FxGate_FxEQ.hxf`, MD5
f86a485b..., ALL OK. fx.6 is DM 0x98469..0x98817 in it; the 26 words (0x9846F + k x 35) lie in its model area; the
image's probe code loads R3 = 0x9846F (the older probe image: 0xAC000). To watch: playing, the tuner, and preset
changes with delay / reverb trails (preset spillover might borrow spare harnesses).
**On the unit (2026-12-13): fx.6's model area is free.** Probe image f86a485b, Mode Write on 0x9846F + k x 35:
50 frames over 200 s, about five preset loads (the test counter restarts with each), the tuner on and off, playing,
delay / reverb trails across the switches: 0 bad words in all. Nothing touched those words, spillover included
(each new Probe writes at its first frame, about 4 s apart, while the old preset's trails ring).
**Using fx.6's area (built, not flashed):** `tools/fxeq_patch.py ... --data-at 0x9846F,0x98811` puts the FX EQ's 542 data
words at 0x9846F..0x9868D (fx.6's model area) instead of after its code in Block 3; the only base record over that
range is the heap's zero fill (0x965E9..0x9D373, record 11 of 195), and the EQ's records come after it. All the EQ
tool's checks pass (ssim included). With the per-preset gate, GR meter and looper:
`..._NoNam_FxGate_FxEQfx6_PresetGate1_GRMeter10_LooperRC5.hxf`, MD5 7286b8fe. Open: whether the DSP clears the area
again when it builds its program (the EQ's coefficients would be lost).
**On the unit (2026-12-13): the EQ with its data in fx.6's area does not work** (7286b8fe): bands barely change the
sound, and 16 kHz does something odd. So what the boot stream puts there does not survive: the DSP rewrites the area
when it builds its program, after the boot stream (the Probe's write test only covers what happens after that, and
there nothing touched it). The EQ's data is 20 constant words (the band frequencies' cos / sin terms) and 522 state
words that start at zero; with the constants lost, the filters are computed from whatever is left there. Next: keep
the constants where they were and put only the state (written by the EQ itself as it runs) in fx.6's area.
**Next try (flashed 2026-12-13):** only the EQ's band table (E_TAB, 512 words, written by its control function when a
band is set) in fx.6's area at 0x9846F; E_K (constants) and E_SAVE stay after the code (fx_eq.asm now has EQ_TAB_BASE;
fxeq_patch.py --data-at moves only E_TAB; without it the build is byte-identical, cc36cbd5). With the personal patches:
`..._FxEQtab6_PresetGate1_GRMeter10_LooperRC5.hxf`, MD5 2ed4d682, booted.
**On the unit (2026-12-13): it works.** All ten bands swept by ear on 2ed4d682: the EQ behaves as on the normal image.
So an idle slot's model area holds a block's working memory: anything its own code writes after start-up (state,
tables filled by the control function) survives; anything the boot stream loads there does not (the DSP sets the area
up when it builds its program). Constants and code still need a home elsewhere. Freed by this: 512 words of Block 3.
**NAM build with the EQ table in fx.6 (built, not flashed):** fx.6 is at 0x98469 in the NAM build too. On the NAM base
(GlobalEQ_NamNames_Gate_FxGate) `fxeq_patch.py --data-at 0x9846F,0x98811` now fits the EQ's code and constants in
Block 3's leftover room (0xE7791..0xE7902; 1,168 words were free) instead of Block 2's gap, which stays free. With the
personal patches: `NAM_Amps_Effects_FxGate_FxEQtab6_PresetGate1_GRMeter10_LooperRC5.hxf`, MD5 bf8f9ce6. Entry 2 has
4,508 bytes left.
**On the unit (2026-12-13): the NAM build works** (bf8f9ce6): NAM A2 Lite with the 5150 demo capture (User IR slot 2)
and the FX EQ (table in fx.6) both fine by ear.

## Entry 2 (the DSP boot stream): where its 512 KiB go (NAM image bf8f9ce6, 2026-12-13)

519,780 bytes, 4,508 free, 209 loader records. By tag: 10 (8 records, all to DDR2 at 0x300000..0x30D053) 208 KB;
3 (packed 16-bit, internal memory) 128 KB; 4 (32-bit data) 85 KB, of which about 61 KB to DDR2 (0x200000..,
0x2121C8.., 0x2187BC.., 0x219F98.., 0x324500..); 5 (code) 83 KB; zero fills (1, 2) 1 KB. Turning zero runs inside
records into fills saves 34 words (136 bytes): the stream is already packed. Repeated non-zero runs: about 1 KB, and
no fill-with-a-value tag is known. So about 270 KB of the stream is data for DDR2, which has no size limit: loading
it after boot by another path (the IR / NAM capture upload already writes DDR2 at run time) would be the way to free
real room. Not traced: what that DDR2 data is.
What the DDR2-bound part is (from docs/baseline-audit.md and the records): the tag-10 records (208 KB at
0x300000..0x30D053) are **stock code**, VISA run from DDR2 by 88 primitives (entry PC = 2 x the word address), with
absolute addresses inside: it cannot simply move or load late. The tag-4 DDR2 records: 0x200000 the primitive
registry (read at boot), 0x2121C8 / 0x2187BC / 0x219F98 stock data (about 46 KB, not identified), 0x324500 the NAM
tone stack's table. So the boot stream can't be freed this way without relocating stock code. The route that
already avoids Entry 2 is the overlays': code kept in Blob 0 (Entry 4, ~1.9 MB of partition free; Blob 0 lands at
DDR2 0x21C400) and copied into fast memory when used. Its limit is Blob 0's DDR2 buffer (0x7F000 words): 9 words free
in the NAM image, 1,961 in the no-NAM one. Next: map DDR2 above the buffer (NAM's slots, the overlay rings, Heap 6 at
0x30D100) to see if the buffer can grow.
Which code runs from DDR2 (stock Entry 2's registry, 2026-12-13): every one of the 192 primitives that effect graphs
use (ids 0x80 and up) has its **process** routine (record word 5, the per-sample one) in internal memory; 178 of them
keep set-up / control routines (words 1..4: run when a block loads or a knob moves) in DDR2. The 88 primitives whose
process routine is in DDR2 are ids 0x1..0x67, which no graph in Blob 0 or any model uses: system pieces the DSP's
framework runs itself. So no block's audio-rate code runs from DDR2.

## DDR2 map (NAM image bf8f9ce6; words, DSP addresses), 2026-12-13

| Range | Use | Source |
|---|---|---|
| 0x200000..0x2008C8 | primitive registry | boot stream (tag 4) |
| 0x2008C8..0x2121C8 | not traced (~72 K words) | - |
| 0x2121C8.., 0x2187BC.., 0x219F98..0x21AEB3 | stock data (~11 K words, not identified) | boot stream (tag 4) |
| 0x21C400..0x29B400 | Blob 0 buffer (0x7F000; overlay code lives here); 9 words free in the NAM image | Entry 2 word 37370 |
| ..0x2A8DF6 | NAM's DDR2 slots, then the overlays' rings (build_all DDR2_LIMIT) | build_all.py |
| 0x2A8DF6..0x2A912C | heap 7 | heap table |
| 0x2A912C.. | User IR store (extent not traced) | build_all.py |
| 0x300000..0x30D053 | stock VISA code (set-up / control routines, system primitives) | boot stream (tag 10) |
| 0x30D100..0x3230CA | heap 6 (slot state; moved here by this repo) | HANDOVER |
| 0x324500..0x324CE5 | NAM tone stack table | nam_multi.py |
| 0x328000..0xED7000 | heap 3 = the top-level program's SDRAM (12,251,136 words), in member order from 0x328C00 | live heap descriptors + Blob 0 |

Heap 3, from the members' word 15: each of the 16 effect harnesses reserves 405,504 words; fx.0 (member 89) is
0x328C00..0x38BC00 (the Probe's instance struct read 0x328C00 on the unit, so the order is confirmed); fx.6..8
(members 95..97) 0x57AC00..0x6A3C00 and fx.11..12 (100, 101) 0x769C00..0x82FC00. Those five hold no block in a 9-block
build: **2,027,520 words (~8 MB) of runtime-only DDR2**, with the same rule as their DM (set up when the DSP builds
the program; written later, it should stay; fx.6's DM was proven, the SDRAM not yet). Use: NAM's slots and the
overlays' rings (runtime buffers) could move there, which frees 0x29B400..0x2A8DF6 for a bigger Blob 0 buffer.

## What is resident, and what could load on demand (2026-12-17, offline, stock 3.80 Entry 2)

The aim was to find on-chip memory that could be filled on demand, or emptied, from DDR2 or the ARM. The method:
- disassemble all internal code (the ISA with upstream's `visa_dis.py --pm`; VISA from the full listing);
- build a call graph from direct `CALL`/`JUMP` targets plus code addresses used as immediates;
- class every function by what reaches it: the primitives' process routines (record word 5, run every block of audio),
  their set-up and control routines (words 1..4, run when a block loads or a knob moves), or neither.

Scripts are in `E:\Scratch\hx-effects-nam-lite-claude\menu` (prims.py, callgraph.py, reach.py, unreached.py,
ptrs.py).

**Internal code is about 50k of the 131k real on-chip words.** In detail:
- **ISA code:** 11,632 instructions = 17.4k words.
- **VISA code:** 65,163 parcels = 32.6k words. Of this, 3.2k is in Block 0; the rest sits at 0x16D820..0x17BE12,
  most of Block 1's real memory.

Corrected 2026-12-17: the first scan missed `CJUMP`, the compiler's call. With it, and with code addresses stored as
data counted as roots of their own:

| Class | ISA words | VISA words | Notes |
|---|---|---|---|
| Audio: reached from a process routine | 13,858 | 12,783 | |
| Control only: reached from set-up/knob routines | 1,839 | 6,171 | |
| Reached from neither | 1,803 | 13,614 | framework: dispatch tables, the RTOS, boot set-up |
| Movable (control only, and not reached from any data-stored pointer) | - | 2,078 | 42 functions; largest run 0x17A69E..0x17B331 (1,609 words) |

**Audio code by who uses it:**
- 7.5k words serve effects only;
- 3.6k are shared by amps and effects;
- 2.0k serve amps and preamps only (0x0803 / 0x0808 / 0x0809 at 540 words each, 0x0800, 0x0801);
- 0.9k are used by no model.

So unloading the stock audio code for blocks not in the preset saves little: about 10k words at the very best. It
would also have to reload at the same fixed addresses, since the code has absolute addresses inside.

**What runs, measured (PC sampling on the unit, 2026-12-17).** A Probe variant (`HOSTPROBE_PCS=1`, on the
`custom-amps` branch: `effects/hostprobe/sharc/hostprobe_pcs.asm`, `pcs_check.py`, `tools/pcs_blob.py`,
`tools/pcs_read.py`) takes the core timer's high-priority interrupt, TMZHI. Stock leaves it unused: its vector at
0x8c010 is a self-jump. The handler samples the interrupted PC 640 times a second into 753 buckets (every stock function
start, our code runs, gaps) held in DDR2 at 0x325000. The Probe's Mode Mem pages read the counters back.
- **The timer:** stock runs it as a 10 Hz tick (TPERIOD 45,000,000; callback 0x1731de posts an RTOS object) on the
  low-priority vector TMZLI (0x8c080). Its IMASK bit is never set, confirmed on the unit (IMASK 0x8045F80F), so the
  tick never fires. The probe sets TPERIOD to 1/64 of that, with zero-mean jitter of up to +-65,536 cycles. No hang
  and no audible change; 640.0 samples/s.
- **Interrupt facts from stock code:** IRPTL bits 0..23 sit at vectors 4 x bit (P0..P11 = bits 11..22). Bit 31 is the
  RTOS's context-switch software interrupt, set by `BIT SET IRPTL 0x80000000` at 0x8ebed, at vector 0x8c0a4. Stock's
  dispatcher (0x8ea50) switches to the secondary register set.
- **PC stack format:** PCs of ISA code come back with bit 25 set (0x208D7F5 = ISA 0x8D7F5), though not always. VISA
  PCs come back plain. The table carries both forms.
- **Results** (share of DSP time):

  | Scenario | Idle loop (0x172769 + 0x8CB37) | Audio-reached code | Our kernels | Control only | Movable set |
  |---|---|---|---|---|---|
  | Probe alone | 88% | 10% | 0.9% | 0.1% | 0.00% |
  | Heavy (comp, Twofold, cab, chorus, tape echo, plate, Probe), no input | 65% | 30% | 3.7% | 0.4% | 0.2% |
  | Same, 400 s of scripted knob turns, bypasses and preset switches | 67% | 29% | 3.5% | 0.4% | 0.2% |

- **Over all runs** (about 580k samples), code that never got a sample:
  - audio-reached: 10.5k ISA + 12.6k VISA words. That is model code for blocks not in these presets: the
    load-on-demand candidates, by preset.
  - control only: 1.8k ISA + 3.4k VISA words;
  - "reached from neither": 1.2k ISA + 9.1k VISA words.
- **The movable set is not cold.** 13 of its 42 functions (1,018 words) run in steady state at about 0.2% of the
  DSP; 0x17AEF2, 0x17B161 and 0x17A70E are the biggest. Knob turns add nothing visible. Moving it to DDR2 would cost
  that 0.2% times DDR2's slowdown, to free about 2k words.
- **Unchanged:** sampling can't prove code never runs. A block's code runs only while the block is in the preset.

**Ways to load our own things on demand, cheapest first:**
1. **Idle slots' model areas** (fx.6..8, fx.11, fx.12 in a 9-block build): 4,710 DM words in Block 0 and 2,430 PM
   words in Block 3.
   - Proven for fx.6's DM: written at run time, it stays; the boot stream's data there is overwritten when the program
     is built.
   - The right home for per-claim copies, such as the light-amp tables.
2. **DDR2:** about 2M words in idle slots' SDRAM (0x57AC00..0x6A3C00, 0x769C00..0x82FC00), plus Blob 0's buffer.
   - Control code can run there directly. Stock does it for 178 primitives' set-up routines, so our kernels' knob
     programs could stay in DDR2 with no copy.
   - Per-sample loops and their data must be internal.
3. **Overlays** (`effects/common/ovl_stub_kernel.py`): code and data in Blob 0, copied into one shared internal region
   on a swap. This is proven, but there is one region: two overlay effects in one preset swap on every call.
4. **The ARM:** `dspwrite`/`dspsend` (cmd 0x14) write any DSP address, and the app has about 28 MB of SDRAM unused.
   It suits tables sent at boot or at preset load; its throughput hasn't been measured.

## Which "cold" code really runs: tripwires (2026-12-17, on the unit)

PC sampling cannot see code that runs rarely, so 46 of the 54 functions that were never sampled and are
reached only from control code got a tripwire: the first instruction jumps to a stub that writes a mark in
DDR2 (0x325800 + k), runs the displaced instruction and jumps back (tools/tw_patch.py on the custom-amps branch).
The hit words were read over USB (below) after every 10 test presets.

- Exercised: every model in the image (amps, preamps, cabs and IRs 2 per preset, the rest 4 per preset) with
  one knob move and a bypass toggle each, every user preset loaded, and the pitch blocks one at a time. Only the
  Probe's host block and the dual stereo IR block (not buildable by preset_send) were left out.
- **40 of the 46 ran.** 17 of them are reached only through per-object method tables (function pointers in DM
  0x20013c..0x2008ba), which the static reach analysis could not follow; the rest are called from a few setup
  dispatchers (VISA 0x171ce3..0x171e7a, ISA 0x8c53e..0x8c560, 0x16f231..0x16f445). One (VISA 0x172717) contains
  the idle loop.
- Never ran: VISA 0x13bb60, 0x13bbf5, 0x13bce6, 0x16e82e, 0x17ad2e, 0x17b09a, about 750 words (plus 8 short
  functions that could not take a tripwire, 146 words). Removing them would free under 1k words.
- Combined with PC sampling: 36 of the functions that ran are setup-only (about 3.4k VISA + 1.7k ISA words, no
  samples in idle, heavy or knob-turning runs). They are candidates to move to DDR2, where the stock firmware
  already keeps about 107k words of its own VISA code; internal memory would gain those words.

## Reading DSP memory over USB, and a heartbeat (2026-12-17, on the unit)

The DSP and the ARM exchange fixed 256-word SPI frames all the time (DSP driver VISA 0x175096 / 0x1750ae: TX
frames at DM(0xc45b3) / DM(0xc45b7), RX frames at DM(0xc45a7) / DM(0xc45ab); header 0xfacef00d, trailer
0xd00fecaf in the last word). Real packets fill only the first ~70 words; the rest of each frame is carried every
time and read by nobody. The ARM's memory window (tools/memwin.py, already in the images) pokes the ARM's TX
frames (0x10088858 / 0x10088c58) and peeks its RX frames (0x10088058 / 0x10088458); both directions arrive with
their 16-bit halves swapped.

- A request in the RX tail (tag, address, count, check) is answered by DSP code in the TX tail (up to 120 words
  and a sum). Measured on the unit: about 415 KB/s, against about 40 bytes/s through the Probe's audio; contents
  checked against the image. (custom-amps branch: hostprobe_mbox.asm, tools/usb_read.py; answered from the Probe's
  call, so the Probe must be in the preset.)
- A heartbeat from the unused high-priority timer interrupt (TMZHI) writes a counter, the interrupted PC and the
  Probe's call count into the TX tails about 660 times a second (hostprobe_hb.asm, tools/hb_watch.py). It stays
  readable while the DSP is stuck, because the SPI keeps running.
- What it showed: a decimal value written over USB into Twin Harmony's whole-number Key parameter makes its
  2^(n/12) loop (ISA 0x8daed, a hardware loop of n multiplies by 1.05946) run about a billion times; audio stops,
  the timer interrupt and the SPI keep going. The same input froze stock 3.80. HX Edit never sends such a value.
- Writing 1 to the LPC43xx reset unit (0x40053100, as the firmware does at 0x280e83c8) through the memory window
  dropped the USB connection but left the screen blank after such a freeze; a power cycle was still needed.

## Rescuing a stuck DSP over USB

With `HOSTPROBE_HB=1` the heartbeat interrupt (core timer, high priority) also serves the USB memory reads and two
commands, so all of it works while other DSP code is stuck. Tool: `tools/dsp_cmd.py`.

- `snap`: counter, interrupted PC, the Probe's call count, and the interrupted code's I0-I3, I8, R0, CURLCNTR, LCNTR.
- `write ADDR VALUE`: DM(ADDR) = VALUE.
- `endloop LO HI`: if the interrupted PC is in LO..HI, sets CURLCNTR = 1, which ends that hardware loop on its next pass.

Command and read tags must rise; a lower tag is ignored, so a stale request left in the other SPI frame never runs again.
Replies now hold at most 100 words (frame words 128-231); the snapshot sits at 236-243, the command acknowledgement at
248-250 and the heartbeat at 252-254. The Probe only installs the interrupt; after that it stays on until a reboot,
whatever the preset.

Tested on the unit with the Twin Harmony freeze (a float written into the integer Key parameter makes its interval loop
run about a billion times). The snapshot's I0 pointed at the voice state holding the bad Key.

| Rescue | Result |
|---|---|
| Write the good Key only | Recovers once the running loop finishes (about 37 s) |
| End the loop only | The next audio block freezes again: the bad value is still there |
| Write the good Key, then end the loop | Audio back at once, heard on the unit; the ARM answers again; no reboot |

## Register dump, full reset over USB

`tools/dsp_cmd.py regs` (heartbeat command 3): every register of the interrupted DSP code (R, I, M, L, B, modes,
interrupt and loop registers; MODE1/ASTATX captured at interrupt entry) and its whole PC stack, walked by popping and
pushing it back. On the Twin Harmony freeze it showed the stuck interval multiplier (R2 = R3 = 2^-1/12), the pointer
to the bad voice state (I0) and the loop end (LADDR) at once. ssim now models PCSTK/PCSTKP reads for the check.

`tools/hx_reset.py` reboots the unit through the memory window, as the firmware's own clean reboot (0x1000cf44)
does: the boot pins' pin configuration (P1_1, P1_2, P2_8, P2_9) back to 0, then RGU RESET_CTRL0 = 1. Without the
pin step the boot stalls on a blank screen. The ARM boot pulses the DSP's reset (GPIO7[1], 10 ms; 0x10005370) and
reloads it, so one reset recovers both chips, in about 10 s, also from a frozen DSP or a stuck main core. DSP memory
after a USB reset matches a power-up apart from timing values and never-written words.

## When the "setup-only" functions run, and moving code to DDR2

Tripwires re-armed over USB between events (preset loaded, Probe in Pass mode): steady audio, bypass toggles, tap
tempo and snapshot changes fire none of the 46; preset loads fire 3 to 8; two of them (0x17a89f, 0x17ab36) also run
on knob turns, footswitches and the tuner. None runs at audio rate.

`tools/ddrmove_patch.py` moves a VISA function into DDR2: its parcels go verbatim into a new tag-10 record (relative
branches keep working because the whole body moves), its entry becomes a 3-parcel JUMP and the rest of the old body
JUMP-to-itself traps. Proof on the unit: 0x177e2a..0x177e5a to DDR2 word 0x3230CA (free: never written in the
memory dumps of no-NAM builds); a marker at the copy's start read 0x646194 after a preset load, so the copy ran from
DDR2, with the DSP healthy throughout.

## Silent PC sampling over USB, and what an amp costs

The heartbeat interrupt also counts the interrupted PC in a bucket table when one is in DDR2 at 0x325000
(tools/pcs_blob.py's layout, sent with dspsend_patch.py --blob), with the timer restarted at a jittered count; the
counters (0x325800 + 26 + bucket) are read over USB by `tools/pcs_usb.py run / report`. No Probe noise: the Probe
only installs the interrupt (Pass mode). 640 samples a second, one bucket per stock function.

First result, Brit Plexi Nrm against the Probe alone (60 s each): the idle loop (0x172769) falls from 82% to 60%, so
the amp costs about 22% of the DSP, spread over shared ISA primitives rather than one amp routine: two division-based
tube curves (0x8E241, 7.1%; 0x8DD6E, 2.5%), a SIMD biquad-type filter (0x8CE8F), 2x half-band up- and downsampling
around the nonlinearity (0x8CD4E, 0x8CD7E), and the audio-graph dispatcher 0x8CB37 (+2.1%; not idle code, as counted
before). Findings per function are in docs/dsp-map.json (tools/dsp_map.py).

ddrmove_patch.py now moves many functions per image and relocates return-address immediates (calls store the return
PC as `DM(I7,M7) = ret`); it refuses functions whose body the primitive registry (DM 0x2006xx) points into. 18
functions (2,252 parcels) run from DDR2 on the unit, booting and loading presets normally.
