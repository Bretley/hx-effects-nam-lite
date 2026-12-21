# Synth Guy: plan (Step 1, 2026-12-21)

A synth step-sequencer block: plays a line drawn in the **Synth Guy editor** on its own, in time with tap tempo, mixed
over the guitar as Drum Chapel is. No pitch tracking, no MIDI. Notes and the per-pattern sound live in **User IR slot
120**, up to 20 patterns, picked with a Pattern knob. Code in `effects/synthguy/`, page in `tools/synthguy-editor/`.
**Verified** = read in the firmware or measured in a build; **inferred** = reasoning, not yet run. Nothing built
yet; this is the plan to approve.

## Decisions for you (blocking)

1. **Host: Vintage Swell, mono** (`HD2_DelaySwellVintageDigitalMono`; your choice, 2026-12-21). Legacy "Dig w/Mod"
   failed one check: it is **stereo only** (Entry 3 `subcategory: stereo`, no mono twin). Vintage Swell mono passes
   every check (verified, `re/host_check.py`): on 3.80.0, Delay › Mono, model id 100, name index 0x39c; tempo sync
   (Time, SyncSelect1, TempoSync1); browser item block type 0x08 (an ordinary delay); its name index is on no
   special-delay list (no `movw #0x39c` + `cmp` in Entry 0); no effect in build_all.py uses it. Its stereo version
   stays stock. Synth Guy shows in Delay › Mono as "Synth Guy" in its place.
2. **Primitive id: 0x012c** (no stock model's graph uses it, and it shares its routine with no used primitive;
   verified with verify_all's `stock_prim_users` method on every model blob). The prompt's list is out of date:
   **0x012d and 0x0130 share their routine with 0x92, which a stock block uses** (the Nonlinear risk), and 0x0104 /
   0x0105 are taken (Drum Chapel, Bethblahem). 0x261a is the other clean one: keep it for Bass Guy.
3. The fallback (below): **silence**, recommended, or a built-in demo line.
4. **Blob 0 room for Bass Guy** (not needed for Synth Guy): Synth Guy leaves about 220 words free, too few for Bass
   Guy. See "Measured" for the ways to make room; the simplest is two Ottobit ring slots instead of four (+4,096 words).

## The slot (User IR slot 120): a note bank

2,048 float samples, like the groove bank (`effects/drumchapel/drumchapel.h`, "The user groove bank"). Every value is
an integer under 2^24 times 2^-21: exact, and under 8 (HX Edit's limit is about ±15.8).

| Samples | Content |
|---|---|
| 0..3 | 0.5, -0.5, **6.0** (a note bank; grooves 5.0, NAM 3.0; Bass Guy will use 7.0), 1.0 (version) |
| 4 | patterns (1..20) / 2 |
| 5 | steps in all / 1024 |
| 6 | a check: the sum of every value word mod 2^24, x 2^-21 (the editor writes it; the kernel ignores it, as Drum Chapel does) |
| 7 | 0 |
| 8..27 | each pattern's directory value: first step << 9 \| length (4..384 sixteenths, a multiple of 4), x 2^-21 |
| 28..427 | 20 patches, 20 samples each (below) |
| 428..2047 | the steps, one sample (24 bits) each |

**A step** (24 bits): note 7 bits (0 = rest, 1..127 = MIDI note; the voice plays 24..96, C1..C7), gate 4 bits (length
in 16ths of a sixteenth, 1..16; 16 = the full step), tie/slide 1 bit (no new attack; glides if the note changes),
accent 1 bit, 11 bits spare (velocity later, if wanted). **1,620 steps** in all (20 patterns of 81 sixteenths on
average; one pattern can use 384, e.g. 24 bars of 4/4 at 16 steps).

**A patch** (20 samples, one value each, 0..127 or a list index, x 2^-21): base patch number, osc 1 wave, osc 2 wave,
osc 2 detune (cents), osc 2 octave, pulse width, hard sync on/off, sub level, noise level, osc mix, cutoff,
resonance, filter drive, filter envelope amount, filter decay, amp attack, amp decay, amp sustain, amp release, glide
time, accent amount, LFO rate (a note value of tap tempo), LFO depth, LFO target (cutoff / pitch / pulse width), fuzz
amount. That is 25 settings; they pack 2 to a sample (12 bits each), 13 samples, inside the 20.

## Fallbacks

- **Empty slot, another header, a bad pattern** (directory value not a length of 4..384, a multiple of 4, inside the
  steps; a patch value out of range): **silence** (the guitar passes, nothing is added). Recommended: a synth that
  starts playing a demo line on its own in the middle of a song is worse than one that stays quiet, and the Drum
  Chapel fallback (Classic) only exists because Drum Chapel has built-in grooves anyway. The alternative is a short
  built-in demo line per patch, which costs code and a table in Blob 0; your call.
- A step sample that isn't a value 0 <= v < 8: a rest. A patch value out of range: clamped.
- Slot reading as Drum Chapel: the header's flag and up to seven samples a call, then one sample when a step falls;
  the patch's 13 samples when a pattern starts or Pattern changes (spread over calls, two samples a call).

## Knobs (9, as Drum Chapel has)

| Knob | Word | Range | What it does |
|---|---|---|---|
| Time | 5 | the host's, tap tempo | from the host delay (Click's sync map) |
| Pattern | 6 | 1..20 | the pattern (mod how many there are) |
| Cutoff | 7 | -50..+50 % | offsets the patch's cutoff |
| Reso | 8 | -50..+50 % | offsets resonance |
| Decay | 9 | -50..+50 % | scales the filter and amp decay |
| Glide | 10 | 0..1 | overrides the patch's glide when not 0 |
| Transpose | 11 | -10..+10 | semitones (21 entries: the most a stock list has; a 281-entry list did not draw) |
| Level | 13 | 0..1 | synth level (the guitar is never changed) |
| Patch | 14 | Pattern's / 11 built-ins | 0 = the pattern's own (edited) patch; 1..11 force a built-in |

Every voice setting not on a knob comes from the pattern's patch, so each pattern can sound different.

## The voice (mono, one note at a time)

Per sample: two oscillators (saw / square / pulse with width / triangle; naive, as Sequence's, with a one-pole
anti-alias tilt) with detune and hard sync, a sub-octave square, noise (xorshift), a mixer; a 4-pole ladder lowpass
(four one-poles, feedback = resonance, a soft clip `1.5x - 0.5x³` inside the loop: the Moog-like thickness); the
filter envelope (AD with amount) and amp envelope (ADSR, linear segments); glide on ties; accent (adds to cutoff and
level); an LFO synced to tap tempo (triangle) to cutoff, pitch or pulse width; a fuzz stage (Doom Chug's clip). The
filter's coefficient is updated once a call (16 samples) from cutoff + envelope + LFO, by a polynomial for tan
(no transcendental per sample, bit-exact on the SHARC as the other kernels' tables).

The 11 built-in patches (Fat Lead, Big Bass, Acid, Berlin, Sync Lead, Brass, Pluck, Reese, Wobble, Chip, Doom
Synth) are 25 settings each: **275 words, a read-only table in Blob 0** (DDR2, like Drum Chapel's kits), never in
the overlay data.

**Estimate** (instructions in the kernel / worst cycles a 16-sample call), from Drum Chapel and Sequence:

| Part | Instructions | Worst cycles a call |
|---|---|---|
| entry, slot claim, save/restore (as Drum Chapel) | 90 | 150 |
| clock, step reading, header (Drum Chapel's) | 150 | 400 (the call a step falls) |
| patch decode (13 samples, two a call) + knob offsets | 100 | 250 |
| oscillators: two, sync, sub, noise, mix | 70 | 16 x 30 = 480 |
| ladder filter + drive, coefficient | 70 | 16 x 28 + 60 = 510 |
| envelopes x 2, glide, accent | 55 | 16 x 12 = 190 |
| LFO | 20 | 16 x 4 + 20 = 85 |
| fuzz, level, mix | 25 | 16 x 8 = 130 |
| **total** | **~580** | **~2,200** |

Data: 2 slots x ~40 state words + ~60 constants = **~140 words**.

## Memory and DSP (measured on the current full build: see "Measured")

- **Overlay region**: all overlays swap into one region sized by the largest member. Synth Guy must be no larger in
  code than the current largest (Drum Chapel) and no larger in data than the current largest data (Ottobit).
  ~580 instructions and ~140 words are inside both, with room to spare.
- **Blob 0**: the patch table (275 words) and the host graph (compact_blob0 keeps it to the graph itself).
- **DSP**: the swap is (code + data + slots) x 2.70 cycles = (~870 + ~140 + ~80) x 2.70 ≈ 2,950 cycles, about 2.0
  points (1,509 cycles a point). Overlays of this size read 3.7-4.5 points alone on the unit (HANDOVER, Phase 1),
  so about 4 + 2 = 6 points; by build_all's rule (x 75 x 1.15) **OVL_COST about 500** (6-7 %), inside your 5-10 %.
  Set from the unit's reading later, as for the other overlays.
- **If it doesn't fit**, in your order: hard sync first (Sync Lead goes), then the second oscillator (Fat Lead,
  Reese and Brass thinner). On these numbers neither should be needed. I'll ask before dropping anything.

## Timing with Drum Chapel and Bass Guy

All follow tap tempo through the host's Time knob (Click's map), so their tempos agree. Their **bars** agree only if
they start on the same sample: each block starts its count when it claims its slot (on its first call). Blocks
created at a preset load are, as far as the firmware shows, created together, but that is not proven, and a block
switched on later starts off the beat.

Proposal (**a shared transport**, small and optional): one 4-word record in the overlay stub's resident data
(Block 3: the tempo accumulator, the sixteenth count, the call it was last advanced on, the tempo it ran at).
The first of Drum Chapel / Synth Guy / Bass Guy to run in a call advances it; the others read it. A block
then plays step (transport step mod its pattern's length), so all three stay locked, and switching one on mid-song
joins on the beat. It needs Drum Chapel's kernel to read the transport instead of its own accumulator (a small,
bit-exact-checkable change) and 4 words in Block 3 (measured below). Without it: they agree in tempo and start
together when the preset loads (to be checked on the unit).

## The page: Synth Guy editor (`tools/synthguy-editor/`, site `synthguy-editor/`)

The groove editor's layout and workflow: pattern list (copy/paste, length, meter), a piano roll (scrolling pitch,
3+ octaves, key/scale highlight), draw / erase / drag to lengthen, tie and accent lanes, the patch panel (built-in
pick + every setting), tempo and loop preview, .json save/open, the slot's .wav, Send to unit (slot 120 over WebUSB,
web/flasher.js). `synthguy-core.js` writes the slot; `check_core.py` proves it writes the same bytes as the Python
writer (`effects/synthguy/notes.py`). **Preview**: the same voice in JavaScript, sample by sample in an AudioWorklet,
the C reference's arithmetic in float32 (Math.fround): it should match the reference closely (within rounding),
not bit for bit. Deployed by `tools/deploy_pages.sh`, linked from the other pages and the guide, a screenshot in the
README.

## Measured (current full build, `build.py full` on main 70d03cd, 2026-12-21: MD5 5f41d2e8…, verified ALL OK; not flashed)

| What | Now | With Synth Guy |
|---|---|---|
| Overlay region, largest code (swap words) | Drum Chapel 1,107 (~738 instructions) | Synth Guy ~870 (~580): the region does not grow |
| Overlay region, largest data | Ottobit 316 words | Synth Guy ~140: does not grow |
| **Blob 0** (buffer 0x7f000 words) | 0x7e940 used, **1,728 free** | code copy ~870 + data ~140 + patch table 275 + host graph 219 (+ 7 for its table entry) ≈ **1,510**: **~220 free** |
| Entry 2 (512 KiB partition) | 3,436 bytes free | a primitive record changed in place: no growth expected |
| Host graph in Blob 0 | 219 words each (8 members; measured on Drum Chapel's, Click's) | +219 |
| Primitive | 0x012c free, no shared routine | taken |

**Blob 0 is the real limit.** Synth Guy fits with about 220 words to spare, but **Bass Guy will not fit after it**
(it needs about as much again). Ways to make room, for you to choose before Bass Guy:
- Ottobit's stutter rings: 4 slots of 2,048 words in DDR2. Two slots (two Bam Crushers at once instead of four)
  would free 4,096 words, and the Blob 0 buffer grows by that much (it takes the DDR2 left below DDR2_LIMIT, in
  4,096-word steps). The simplest.
- Store Drum Chapel's Acoustic kit (13,342 words) more tightly, or drop the converted groove families (3,247).
- Trim each overlay's code copy (code is about 70 % of every copy).

## Step 2 onwards (after approval)

C reference and tests, SHARC kernel bit for bit in ssim (overlay, the stub's interleaved check), the page with its
check_core.py, a test image from `build.py full` verified ALL OK, then stop for you to flash and try. Docs as the
other effects.

## Built (2026-12-21, branch synth-guy)

Reference (72 tests), kernel (738 instructions, 140 data words, worst 3,689 cycles; bit for bit in ssim, also
interleaved with all seven other overlays), the Synth Guy editor (its preview equal to the reference sample for sample,
its slot writer equal to notes.py byte for byte) and the build wiring are done. **The image does not fit yet**: the
full build stops at Blob 0, which needs 0x7f085 words against a buffer of 0x7f000 (**133 words over**). Synth Guy adds
1,107 code + 140 data + 381 table words + its host graph. The plan's estimate (about 220 words spare) was low: the
tables grew (the patch's bias/scale/maximum table, the coarse-interval table, the header table: each saved kernel
instructions) and the host graph costs more than measured on Drum Chapel's.

Ways to make room (your choice):
1. **Bam Crusher's stutter rings: 2 slots instead of 4** (two Bam Crushers at once instead of four): the buffer grows
   by 4,096 words, room for Synth Guy and Bass Guy. Changes only Ottobit's NSLOTS and the ring layout.
2. **The Blob 0 buffer rounded to 0x100 words instead of 0x1000** (build_all.py): today 2,550 words below DDR2_LIMIT
   are left unused by the rounding. NAM's DDR2 slots then start at a less-rounded address, never tried on the unit.
3. Cut Synth Guy down by 133+ words (e.g. a coarser cutoff table, one slot instead of two, fewer built-in patches):
   possible but each costs a little sound or flexibility, and leaves nothing for Bass Guy.
