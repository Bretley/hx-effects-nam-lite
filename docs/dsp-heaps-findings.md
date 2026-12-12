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
