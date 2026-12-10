# FX Loop / Return noise gate: port of HXtra's FX Loop Noise Gate (2026-12-09)

**Status:** built and checked offline (`tools/fxgate_patch.py`, `src/sharc/fx_gate.asm`, the opt-in `build.py ...
--fx-gate`). **Not flashed, not played.** The test plan for the unit is at the end.

The request: a noise gate after the amp, for a 4-cable-method rig with a BOSS IR-2 as the amp (HX Send 1 -> IR-2 in,
IR-2 send -> HX Return 1, HX out -> IR-2 return). An FX Loop 1 block in the amp's place, with a gate on what comes back
from Return 1, gates the amp's output without spending a block place. HXtra (HX Stomp firmware) shipped this feature
in 1.2; it can't be merged here because HXtra targets a different unit. This is a port.

## What HXtra does (wisemandenny/hxtra, issue #69, PR #105, merge ca7fa3f; GPL-3.0-or-later)

Read from the merge's tree: `tools/patch_gate.py`, `src/sharc/fx_gate.asm`, `docs/research/sharc/cores/gates.md`,
`docs/research/features/fx-gate.md`.

- **The knobs:** Gate (Off by default), Threshold and Decay on the 12 FX Loop and Return models (mono 1..4, stereo
  1/2 and 3/4), after each model's own. The return is gated before its Return level and Mix; the Send and the dry
  signal are not. Stereo blocks gate each side on its own.
- **First design, dropped:** a Noise Gate core (`0x2720`) inserted into the blocks' composites. The block went dead
  (passes its input, no knob works) whenever the new member got a binding, in 11 RAM-run variations. Cause unknown.
- **Second design, shipped (verified on the unit, noise-gate-12/13):** a wrapper around the return reader, primitive
  `0x2618` (the one member the FX Loop and Return composites have that reads the jack). Its registry record's process
  entry runs the stock reader, then gates the 16 samples it wrote at I2. Its control function keeps pids 100..102
  (Gate, Threshold dB, Decay s) and hands every other pid to the stock function. No member and no binding is added;
  Blob 0 is untouched.
- **The other entries:** Entry 4: per model, one parameter-map input node per knob, a root default each, and writers
  handing each knob to each reader's path (named by the reader's init record) as pid 100..102. Entry 3: the three
  parameter and state records (copied from the HX Stomp Input block's noiseGate, threshold, decay) plus new strings.
  Entry 0: the UI Model Info Table row's parameter counts, and the Static Model Table charge + 20 a reader.
- **Its DSP code:** per sample, an envelope follower (20 ms release), a gain moving towards 1 in 1 ms when open or
  down by the Decay coefficient when closed; an 8-entry table keyed by reader instance; a full register save. 151
  instructions, 63 data words, under the Metronome's kernel in Block 3.

## The mapping to the HX Effects

| Piece | HXtra (HX Stomp 3.80) | Here (HX Effects 3.80) |
|---|---|---|
| Models | the same 12 (`HD2_FXLoopMono1..4`, `HD2_ReturnMono1..4`, `...Stereo1_2`, `...Stereo3_4`) | the same 12, the same composites (Return: `0x2618`, `0x2390` meter, `0x80` level, `0x84` mix) |
| Return reader `0x2618` | process `0x8d872`, control `0x60f99a` | process `0x8d86f`, control `0x60f961`: the same code at the HX Effects' usual shifts (-3 instructions, -0x39), record at `0x2002d0` |
| Jacks (reader init pid 1) | 4 = L, 5 = R | 4..7 = Return 1..4 (stereo 1/2: 4, 5; 3/4: 7, 6) |
| Reader's ring | `0xe45fa..` (jack 4) | `0xe458a + 16 x (jack - 4)` (found by running the stock reader in ssim on marked memory) |
| Charges (Table 1) | FX Loop 140 / 173, Return 141 / 186 | the same; Table 1 is the stock one or the amps build's copy (`fair_costs.live_table`) |
| Table 2 (counts) | moved by HXtra's add-model | stock place (`0x280bd8fc`, 777 rows) in every build here; rows read 3,3,3 (FX Loop) / 2,2,2 (Return) |
| Knob records | the Stomp Input block's gate (the HX Effects' Input block has no gate) | Threshold and Decay: the stock Noise Gate's records (same ranges, -48 dB, 0.5 s, same meta lists); Gate: a bool named `Gate` pointing at the stock AM switch's Off/On labels |
| Strings | new ones appended | **none**: `Gate`, `GateState`, `Threshold(State)`, `Decay(State)` are all stock strings |
| Parameter-map edits | `blob_add_gate` | unchanged (bool input op `0x0d`, float `0x0a`, as every stock bool (472) and float (5,479) slot here) |
| DSP code room | Block 3 under the Metronome (299 words free) | **~157 words**: see below |
| Registers | full save (R0..R9, I4, L4, MODE1) | none needed: see below |

## What differs, and why the DSP code was rewritten

**Room.** Block 3 here is full: NAM's slots run up to Click's data (0xe7c14 in the nam/amps builds; the full build packs
the resident effects there instead). The only room no builder uses is inside Click's own reservation: 48-bit
0xe54fa..0xe5554 after Click's code (90 instructions) and normal words 0xe7d43..0xe7d58 between Click's data and its
code (21 words). HXtra's code (151 instructions + 63 words) does not fit, so `src/sharc/fx_gate.asm` is a smaller
gate on the same wrapper idea: **87 instructions and 16 data words**, in that room in all three builds. Entry 2 has
room: 2,776 bytes left in `full` after the gate, 6,912 in `nam`/`amps`.

How it got small:

- **No register save.** In ssim, 269 runs of stock kernels (every DDR2 kernel-table entry, two seeds) change R0..R15,
  I4, L4 and more freely; the stock reader itself changes R0, R1, I12, B12, M2, M12, L2. The dispatcher relies on I7,
  B7, L7, M5..M7, M13..M15 and MODE1 (`tools/dsp_opt_prove.py`). The gate uses R0..R8 and I4/L4 only and leaves
  I0..I3, every M register, MODE1 and the stacks as found (checked in ssim on every call).
- **One table entry a jack** (4 x 4 words) instead of 8 entries searched by instance: no search, no stale entries.
  Two blocks on one jack can't be in a preset at once. The Gate state is the threshold word's sign bit.
- **Per block, not per sample:** the envelope falls by the 20 ms release once a block and takes the block's peak; the
  gain moves once a block (towards 1 with a 1 ms attack, or down by the Decay coefficient) and the 16 samples get a
  straight ramp from the old gain to the new one, so the gain never steps. The peak is taken before the gain is
  applied, so the gate opens on the block that brings the note.
- **Cheap conversions in the control function:** Threshold dB -> linear by building the float's bits (exact at every
  6 dB, linear between: within 0.51 dB over -96..0); Decay -> 1 - K / Decay with RECIPS (1 / Decay within 0.4 %).

DSP cost (ssim, instructions a 16-sample call, one reader): stock reader 38; with the wrapper 49 when Gate is Off or
no knobs have arrived, 184 when On. A call has about 150,000 cycles, so 0.1 % when on. The charge goes up by 20 a
reader (0.27 %), as HXtra's.

## Other differences worth knowing

- **Per preset by nature.** The knobs are block parameters, so they are saved in the preset with the block, and can be
  put on snapshots and controllers like any parameter. Nothing like `gatepreset_patch.py` is needed for this gate.
- **It stacks with the input gate** (global, `inputgate_patch.py`) and the per-preset input gate (`gatepreset_patch.py`):
  different blocks, different entries. Checked offline on top of the image the unit runs (fd32fecb, PresetGate1).
- **Entry 3 grows ~3.7 KB** (the 12 models' parameter and state arrays are copied to the end with three more each).
  HXtra saw a Stomp drop its amps when Entry 3 grew 11 KB past its default; here Entry 3 already grew 166 KB from
  stock in the full build and plays, so this is likely fine, but it is on the test plan.
- **Charges.** A preset at the DSP limit that has an FX Loop or Return block will have 20 (mono) or 40 (stereo) units
  less room. A preset already over that may refuse the block.
- **HX Edit** (3.82) knows the stock FX Loop and Return as two or three knobs. What it does with three more is
  unknown: it may hide them, or a preset exported and imported through it may lose them (as it loses the per-preset
  gate's ids). On the test plan.

## Using it

- `python build.py full --fx-gate` (or nam / amps): the usual build, then the gate as the last step; the image's name
  ends `_FxGate`.
- `.venv/Scripts/python tools/fxgate_patch.py BASE.hxf` on any build.py image (it needs Click's reservation, so not
  stock), e.g. the PresetGate1 image the unit runs. Writes `build/<base>_FxGate.hxf` and checks it.

Offline images made 2026-12-09 (each `verified ALL OK`; not flashed):

| Base | Output | MD5 |
|---|---|---|
| full, 5f41d2e8 (`web/recipe-full.bin`) | `build/HX_Effects_v3.80.0_NAM_Amps_Effects_Gate_FxGate.hxf` | `94bae038…` |
| full + per-preset input gate, fd32fecb (on the unit) | `build/HX_Effects_v3.80.0_NAM_Amps_Effects_Gate_PresetGate1_FxGate.hxf` | `e492ae14…` |
| nam, 25630486 | (tool run on the recipe output) | `fb9390f8…` |
| amps, 7a110d06 | (tool run on the recipe output) | `7fb64368…` |

What the tool checks on the image it writes: only Entries 0, 2, 3, 4 differ; Entry 0 only in the 12 count triples,
12 charge words and the header; Entry 2 is the base's stream plus three loader records (code, data, the registry
record) that land only in the free room; the other 815 models in Entry 3 read the same; the 12 models' new
parameters, slots and writers; and in ssim on the image's own Entry 2 with the stock reader: no knobs and Gate Off
pass the reader's samples bit for bit; pids other than 100..102 reach the stock control function untouched; Gate On
at -30 dB silences -45 dB hiss and passes a -10 dB tone (within 1 dB by 2.7 ms, no output steps); Decay 0.1 s closes
in 132 ms, Decay 1 s is still open at 500 ms; each jack has its own entry.

What it can't check offline: the app side (screens, saving, HX Edit), the real C caller of the control function and
its frame (the return sequence is HXtra's, which works on the Stomp), and the real DSP load.

## Test plan for the unit (needs the user's go-ahead to flash)

Back up presets and IRs in HX Edit first. Flash `..._PresetGate1_FxGate.hxf` (e492ae14…, the unit's current image plus
the gate) with `tools/flash.py flash`. Recovery as usual: the previous image (fd32fecb), or hold > at power-on for Line
6 Updater.

1. **Boot and the old presets.** It boots; presets with FX Loop / Return blocks load and sound as before (Gate is Off
   by default, the wrapper passes the samples unchanged).
2. **The knobs.** FX Loop 1 (mono): the edit screen shows Send, Return, Mix, then Gate (Off/On), Threshold (dB),
   Decay (s). Same on Return 1, FX Loop 1/2 (stereo) and Return 3/4.
3. **It gates.** With the IR-2 wired as planned (or a cable Send 1 -> Return 1 and a hissy drive before the block):
   Gate On, Threshold -30 dB: the hiss between notes goes to silence, notes pass; Gate Off or Threshold -96 dB lets
   the hiss through; Decay 1 s closes slower than 0.05 s. The dry path (FX Loop Mix below 100 %) is not gated.
4. **Stereo.** FX Loop 1/2 with a cable on one return only: that side gates; the other side unaffected.
5. **Saving.** Save the preset with Gate On, -40 dB, 0.2 s; switch away and back, power-cycle: the values come back.
   A snapshot change of Threshold works.
6. **HX Edit 3.82.** Open the preset: are the three knobs shown? Back up and restore the preset; export and import an
   .hlx: does the gate survive? (If not, it is as with the per-preset input gate: set it on the unit again.)
7. **Everything else still works:** NAM, the amps and preamps (Entry 3 grew ~3.7 KB), the input gate, the Global EQ,
   a full preset near the DSP limit with an FX Loop (the charge is 20/40 units higher).
8. **DSP load (optional):** `tools/dsp_load.py measure` with an FX Loop, Gate On and Off, against the stock block.

If a block goes dead (passes its input, knobs do nothing) or the unit stalls on loading one: that would point at the
control-function return or the parameter-map writers; the memory window can't see the SHARC, so flash back and report.

## Files

- `src/sharc/fx_gate.asm`: the DSP code (process and control wrappers).
- `tools/fxgate_patch.py`: the patch and its checks (HXtra's `blob_add_gate` and `pmap_sizes`, unchanged; the Entry 2,
  Entry 3 and Entry 0 parts written for the HX Effects).
- `build.py --fx-gate`: the opt-in step, after the input gate.
