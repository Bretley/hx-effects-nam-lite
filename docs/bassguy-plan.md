# Bass Guy: plan (Step 1 draft, 2026-12-21; decisions and the reference, 2026-12-22)

## Decided and built (2026-12-22)

- **Host: Phaze Eko** (the unit loses Phaze Eko). **Fallback: silence.** **Editor: its own page**
  (tools/bassguy-editor), not a mode of the Synth Guy editor.
- **Three sounds only** (your choice): **Finger** (clean, SVT-style), **Pick**, **Driven** (TS50B-style). No slap,
  pop, upright or fretless. Finger is fitted by measurement to your clean sample (one low C held 1.15 s), Driven to
  your driven one; Pick is not fitted to a recording yet.
- **The reference** is `effects/bassguy/` (bassguy.c/.h); `out/demo_bassguy DIR` renders the demos and checks the
  tuning (every note within 5 cents once the pluck has settled); `demo_bassguy fit OUT.wav BPM v0..v15` renders one
  held C1 with a patch, for fitting. No SHARC kernel, no image yet.
- **What changed from the draft below** (the reference is the authority):
  - a patch is **16 settings, one a sample** (tech, pluck, bright, sustain, damp, human, slide, comp, low, mid, midf,
    top, drive, clean, level, pickup), so the steps start at **348** (1,700 steps);
  - a step: note 7 bits | gate - 1 4 bits | velocity 2 bits | articulation 3 bits (normal, mute, ghost, slide,
    hammer, vibrato) | **tie** (bit 16: held into the next step; a long note is a chain of ties);
  - knobs: Time, Pattern, Tone, Drive, Pluck, Humanise, Transpose (-10..+10, as Synth Guy's), Level, Patch (0..3);
  - the voice adds **a pickup comb** (the pickup's position shapes the harmonics), **string stiffness** (four
    allpasses: the upper partials run sharp, 0.3-1.7 % on the low C, as your clean sample's), a pitch settle (a pluck
    starts ~20 cents sharp), a 4:1 feed-forward compressor, a two-pole 48 Hz low cut, and the tone stack after the
    drive, as on an amp.


A bass-player block: plays a bass line drawn on a page, in time with tap tempo, mixed over the guitar, and meant to
pass for a real bass through a PA. Plucked-string (Karplus-Strong) synthesis with real players' articulations and a
built-in amp stage (a clean SVT-style and a pushed TS50B-style voicing). Notes in **User IR slot 119**, up to 20
patterns, a Pattern knob. Code in `effects/bassguy/`. Built **after** Synth Guy and reusing it: its clock, slot
reader, slot format and editor page. **Verified** = read in the firmware; **inferred** = reasoning.

**This is a draft.** Your prompt asks for the memory and DSP limits "against the current full build WITH Synth Guy
in it", which can only be measured once Synth Guy is built. Those numbers are marked *to measure*; everything else is
ready for your decisions.

## Decisions for you

1. **The host passes every check** (verified, `re/host_check.py`): "Phaze Eko" (`L6PhazeEko`) exists on 3.80.0, is
   **mono** (Entry 3 `subcategory: mono`, Delay › Legacy), has tempo sync (Time, SyncSelect1, TempoSync1), browser
   block type 0x08, is on no special-delay list, and no effect uses it. Note: it is the only Phaze Eko (no stereo
   version), so the unit loses Phaze Eko altogether.
2. **Primitive id: 0x261a** (no stock model uses it, shares no routine with a used one; verified). Synth Guy takes
   0x012c.
3. **Fallback**: silence (recommended, as for Synth Guy), or a built-in demo line.
4. **Editor**: Bass Guy as a mode of the Synth Guy editor (recommended) or its own page (below).

## The slot (User IR slot 119)

Synth Guy's layout (docs/synthguy-plan.md) with its own magic: samples 0..3 = 0.5, -0.5, **7.0** (Bass Guy; Synth
Guy 6.0, grooves 5.0, NAM 3.0), 1.0. A Synth Guy bank in slot 119 (or a Bass Guy bank in 120) is recognised by its
magic and ignored. Patterns directory at 8..27, 20 patches at 28..427 (Bass Guy's settings), steps from 428:
**1,620 steps**, 20 patterns of 4..384 sixteenths.

**A step** (24 bits): note 7 bits (0 rest; E1 = 28 ... G3 = 55, low B0 = 23 with 5-string), length 4 bits (16ths of
a step, 1..16), velocity 2 bits (soft / medium / hard; 0 = medium), articulation 3 bits (normal, muted, ghost,
slide into the next, hammer-on/pull-off, slap, pop, vibrato), 8 bits spare.

**A patch** (20 samples): base patch, technique (finger / pick / slap), pluck position, brightness, string damping
(sustain), fret damping (note-end speed), release noise, humanise amount, vibrato depth/rate, amp voicing blend
(clean <-> drive), drive, low shelf, mid gain and frequency, top (lowpass), compression, clean blend under the drive,
level; packed 2 to a sample as Synth Guy's.

## Fallbacks

As Synth Guy: an empty slot, another magic, or a bad pattern plays **silence**; a bad step is a rest; patch values
are clamped.

## Knobs (9)

| Knob | Word | Range | What it does |
|---|---|---|---|
| Time | 5 | the host's, tap tempo | Click's sync map |
| Pattern | 6 | 1..20 | the pattern |
| Tone | 7 | -50..+50 % | offsets the top (lowpass) and brightness |
| Drive | 8 | 0..1 | 0 = the clean SVT-style voicing; up = the TS50B-style drive (the patch's blend when left at its default) |
| Pluck | 9 | -50..+50 % | pluck position: bridge (bright, thin) <-> neck (round) |
| Humanise | 10 | 0..1 | 0 = machine-tight (exactly repeatable); scales the pattern's humanise |
| Transpose | 11 | -12..+12 | semitones (clamped to the range) |
| Level | 13 | 0..1 | bass level (the guitar is never changed) |
| Patch | 14 | Pattern's / 9 built-ins | 0 = the pattern's own patch; 1..9 force a built-in |

## The voice

**String**: a delay line of the note's period (low B0 30.87 Hz at 48 kHz = **1,555 samples**; E1 1,165), read with a
first-order allpass for the fractional part (exact tuning, smooth slides and hammer-ons: the length moves without a
new excitation); a one-pole loop lowpass (brightness falling over the note) and a loop gain (sustain).
**Excitation** (written into the line at the attack): a noise burst shaped per technique: finger (low-passed, with a
thump: a decaying sine at the fundamental), pick (sharp burst + a click), slap (thumb thump), pop (bright, hard); then
a comb (the pluck position: subtract the burst delayed by position x period). Velocity scales level and brightness
together (3 levels).
**Note ends**: the fretting hand damps: loop gain drops fast over ~30 ms, with a short release noise. Mute: high damping
from the start. Ghost: excitation only, damped at once (a thud). Slide: the length glides to the next note over the
step. Hammer-on/pull-off: new length, no new excitation. Vibrato: a slow length modulation.
**Humanise**: per note, a few ms of timing, velocity and brightness from a seeded xorshift (0 = none, repeatable).
**Amp**: low shelf, a mid band, a lowpass (three biquads), then two paths: clean (a soft compressor + gentle
asymmetric soft clip: SVT-style warmth and growl when hit hard) and drive (high-pass the drive path so the lows stay
clean, harder asymmetric clip, mid bite), blended, the clean lows kept under the drive.
**Built-in patches** (Finger Bass, Pick Bass, Mute Bass, Slap Bass, Fretless, Upright, Dub, Grind Bass, Fat Clean):
~20 settings each, **~180 words, a read-only table in Blob 0** (DDR2).

**Estimate** (instructions / worst cycles a 16-sample call):

| Part | Instructions | Worst cycles a call |
|---|---|---|
| entry, slot, save/restore | 90 | 150 |
| clock, step reading (Synth Guy's) | 150 | 400 |
| patch decode, knobs, humanise | 110 | 280 |
| excitation (on an attack: burst + comb into the line) | 60 | 16 x 14 = 220 |
| string: DDR2 read, allpass, loop filter, damping, write | 60 | 16 x 26 = 420 |
| amp: 3 biquads, compressor, two clips, blend | 90 | 16 x 40 = 640 |
| vibrato, slide | 25 | 16 x 6 = 100 |
| **total** | **~585** | **~2,200** (+ DDR2 latency) |

**The delay line**: 1,555 words a block, in **the block's own SDRAM**, asked for by its graph member (proven on the
unit with the Probe, 2026-11-27: the host gave exactly the 65,536 words its member asked for; HANDOVER "the host
probe"). Ask for 2,048 words: no DDR2 ring, nothing from Blob 0, one block per instance. Two SDRAM accesses a sample
(read and write), which ssim doesn't time: the unit's reading will tell. If it doesn't fit (your order): vibrato
first, then slap/pop; both amp voicings stay.

## Memory and DSP limits (*to measure*, on the full build with Synth Guy)

Measured now (full build without Synth Guy, 2026-12-21): Blob 0 has **1,728 words free**, and Synth Guy will use
about 1,510 of them. Bass Guy needs about as much again (code copy ~880, data ~150, patch table ~180, host graph
226), so **it won't fit unless Blob 0 is given room first**. Ways to do that are in docs/synthguy-plan.md, "Measured";
the simplest is two Ottobit ring slots instead of four (+4,096 words). **Chosen and done (2026-12-21, branch
synth-guy)**: Ottobit has two ring slots, so Blob 0 has room for Bass Guy; measure it again when it is built.
The overlay region: Bass Guy (~585 instructions, ~150 data words) stays under the largest member (Drum Chapel's code,
Ottobit's data), so it does not grow. DSP: worst + swap by build_all's rule, expected **OVL_COST about 500**
(6-7 %); set from the unit's reading. The delay line is in the block's own SDRAM (above), not DDR2.

## Timing

The shared transport proposed in docs/synthguy-plan.md: Drum Chapel, Synth Guy and Bass Guy read one step count, so
the drums, synth and bass stay on the same bar, and a block switched on mid-song joins on the beat.

## The editor

**A Synth Guy / Bass Guy switch on the Synth Guy editor** (recommended): the pattern list, timing, preview engine,
.json and Send to unit are shared; Bass Guy adds a bass-range piano roll (E1/B0..G3) with a 4/5-string fretboard
view option, an articulation lane, velocity (3 levels), humanise and the bass patch panel, and sends to slot 119. A
separate page would duplicate all of the shared code for no gain. The preview runs Bass Guy's voice in an
AudioWorklet in float32, close to the reference but not bit for bit.

## Step 2 (after approval)

C reference and tests (every articulation, pitch measured across the range, note-end damping, humanise 0 repeatable,
fallbacks, the fullest bank, hostile values, silence), then **demo renders** (finger, pick, slap, fretless, Fat Clean,
Grind Bass) as .wav for you to judge by ear before the kernel; then the kernel, editor, test image and docs.
