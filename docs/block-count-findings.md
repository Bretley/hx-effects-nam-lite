# Where the nine-block limit lives (offline research, 2026-12-12)

Read from the stock HX Effects 3.80.0 app (Entry 0) and DSP graph data; nothing run on the unit.

## The app's flow structure (appDspFlow.c)

- One flow structure per DSP flow, **0x6EC8 bytes**, set up by 0x280F1060 (memset 0x6EC8, then the zones and records).
  It has a single caller, 0x280F9382, in a loop over the flows ([base + 0x6EE8] of them), which passes the block-record
  count as a constant: **`movs r2, #9` at 0x280F9374** (the 5th argument). The set-up stores it at flow+0xB14 (byte)
  and also writes 9 to flow+0xB10.
- Zones: pre +0x7F8, upper +0x8B0, post +0x968, lower +0xA20, **nine 20-byte position entries each**, from symbol
  tables (0x280F1A84 / 1AA8 / 1A60 / 1A3C). These match the DSP top-level graph's 36 positions (pre/upper/lower/post
  .0..8).
- Block records: from flow+0xB40, 0x9F4 bytes each. Ten fit: records 0..8 are the blocks (slots from the table at
  0x280F1A18), **record 9 is the looper** (flow+0x64D4; the allocator sends block type 0x16 there). 0xB40 + 10 x
  0x9F4 = 0x6EC8: the records end the structure. **There is no spare record.**
- Fields follow the flow array (base + 0x6EC8 .. 0x6EE9: counts and flags written at 0x280F92FC..). With one flow,
  growing the structure moves them, so extra records are better placed in a new array elsewhere.
- Code that depends on the records (Thumb scan of the app code, 495,263 instructions): **35** uses of the record size
  0x9F4 (mostly `addw rX, rX, #0x9f4` record walks, in 0x280EA5AA..0x280F0D3E and the allocator 0x280ED3EC), **8**
  reads/writes of the count at +0xB14, **2** uses of the array start +0xB40. Records are otherwise reached by pointer
  (position entry +4 = record, record +0x9F0 = position entry).
- The per-zone limit, `APP_DSP_FLOW_MAX_BLOCKS_PER_ZONE` (9), appears in 9 asserts: zone size, source/target index,
  number of blocks, index in zone, and the path sums `pre + upper (+ post) <= 9`. **A single path can never hold more
  than nine blocks** without more DSP positions (the top-level graph has nine per zone).

## Correction from the user (on the unit): one block per column

On the HX Effects each of the nine columns holds one block, on path A *or* B, never both. So the unit's real rule is
nine columns in total. The flow code and the DSP are the generic Helix-family version (separate upper.0..8 and
lower.0..8 positions; the asserts check pre + upper + post <= 9 per path and nothing about columns); the nine block
records cap the total at nine, and the one-per-column rule is enforced elsewhere in the HX Effects app (placement or
the screens): not traced yet. More blocks need both the records and that rule changed.

## What that means

- **More than nine blocks in one path**: needs new DSP chain positions in the top-level graph (renumbers every later
  member; the global EQ work found this hard) plus the per-zone constant and its asserts. Hardest.
- **More blocks in a preset with a split (up to the 16 DSP slots)**: the positions exist (upper and lower are nine
  each, with pre/post shared). The app would need more block records (a new array, the 35 + 8 + 2 sites redirected or
  the count raised past the looper's record), slots for them (fx.6..12 are free, their memory reserved), and the rest
  of the app to cope with more than nine: not yet surveyed.
- Not surveyed yet: the preset loader and saver on the unit (the .hlx format already keys blocks by path and position,
  0/1 x 0..8, so the format may not be the limit), snapshots' per-block states, the footswitch/controller tables, and
  the screens (signal flow view, block browser). These are where an unexpected ninth-block assumption would freeze the
  unit at preset load.
- The Helix Floor (16 blocks a DSP) was checked for comparison: its Entry 0 is a different, smaller app (1.5 MB, one
  "appDspFlow" string, none of these asserts), so it gives no direct template.

## The signal-flow model has 18 places (2026-12-12)

signalFlowModel.c (shared Helix-family code, 0x280B6D14..0x280B7EE4) works on an 18-entry array: loops run to 0x12,
and a path-B place is found as 9 + column (0x280B748C, 0x280B74A4, 0x280B74C6: `add r1, column, #9`; `movs r1, #0x11`
with column 8 for B's last). So the model itself can describe a block on A and on B in the same column, as the
Helix does. The HX Effects' one-block-per-column rule is then most likely in its own screens (fsSignalFlowView.c and
the move/insert actions) and in the nine block records, not in the model or the preset format. Next: trace
fsSignalFlowView's move-to-path action.

## On the unit: two blocks in one column play (2026-12-12)

A preset built with tools/preset_send.py (slot 29A "Two In Col4": split at 0, merge at 10; position 4 = Brit Plexi
Brt preamp on path A, position 15 = Simple EQ on path B, both column 4) was stored and read back identical, loaded
without a freeze, and the live block table (0x282A9C68: 18 entries of 0x54 bytes, A0..A8 then B0..B8) showed A3 and
B3 both filled. By ear both played (crunch plus a clean bassy blend); switching B off over USB (live op 41, block 15)
left only the crunch. The signal-flow screen draws only one of them (the column's A and B overlap). So the
one-block-per-column rule is the screen's move logic only: the preset format, loader, model and DSP all take two
blocks in a column. Still nine block records: 9 blocks at most.

## Ten blocks: test image 1 (built 2026-12-12, not flashed)

`tools/blocks10_patch.py` on the user's normal image (e888b3b4): the count passed to the flow set-up 9 -> 10
(0x280f9374), the slot table literal (0x280f1414) -> a ten-entry copy ending in `fx.6` (0xfb3) in a new segment at
0x2904c000, the looper's set-up (0x280f1282..0x280f133d) jumped over, and the one fixed-length record walk (the
per-type tally at 0x280f0c22) extended to ten. The allocator, the DSP budget sum and every other walk already take
the count from flow+0xb14; the looper tests check record 9's type (0x16) first. flow+0xb10 (also set to 9) is a
zone-size counter, not a record count (live: 9 with two blocks loaded), so it stays. Checks: the image's real flow
set-up code run in unicorn on the base and the new image: ten records on fx.0..5, fx.13..15, fx.6, no looper
objects, every other DSP call the same and in order. Image `..._Blocks10.hxf`, MD5 74f51723..., verified ALL OK.
Test preset (E:\Scratch\...\blocks\ten.json): nine EQs on path A and a bass-boost Simple EQ on path B column 4.

**On the unit (2026-12-12): ten blocks work.** Flashed (74f51723), booted. Preset 29B "Ten Blocks" (written by
preset_send, read back identical) loaded: the live block table holds all ten (A0..A8 and B3), the flow's count is 10,
and all ten records (record 9 on fx.6) are in use. The screen shows the right blocks (one per column; B3 hidden
behind A3). The pedal stayed responsive. By ear: switching the tenth block (path B, position 15) off over USB removed
its bass boost; on brought it back. So past nine needs only the app's record count, slots and the looper's room;
eleven or more needs a larger records array (the structure ends at record 9) and more slots (fx.7..12 free).
Which block shows: with two in a column the signal-flow screen draws the path-B one and hides path A's. Footswitch:
29B rebuilt with the hidden path-A column-4 block (position 4, High Gain -12 dB) on FS1 ("Hidden A4"); FS1 switches it
on the unit (audibly darker/brighter). So a block the screen can't show is still reachable from the unit through a
footswitch (or snapshots).

## Why the screen hides path A's block (2026-12-12, offline)

The signal-flow selection is one global: [0x2816fd78] (set by 0x280cf1cc through 0x280cdb48, read by 0x280cf1a0 /
0x280cdb44). Its values per flow (22 each): A column c = c + 1, B column c = c + 12 (the same numbering as the preset
positions 1..9 / 12..20), and 0xa, 0xb, 0x15 for the split/merge/end places. The cursor move (signalFlowModel
0x280b738c, both directions) picks the next column and then, at 0x280b7434: if that column's B place is occupied
([model + 0x39 + flow*18 + 9 + c]), it selects B (c + 12), else A (c + 1). So a column with both is always entered on
B, and the move goes on to the next column: A's block is never selected. The drawing likewise shows one per column.

Way in: change the move so a column with both is entered on A and the next press in the same direction goes to its B
(and back the other way), e.g. a hook around 0x280b738c. First a live check: set the selection to A's value (4 for
column 4) with the memory window and see whether the view then shows A4's knobs and edits it.

Live check: writing 4 into the selection global changed nothing on screen (the screen redraws on the setter's notice,
not on the value). **A/B cursor, test image (built, not flashed):** `tools/cursorab_patch.py` wraps the cursor move
at its three call sites (0x28082540 b.w, 0x280855e2 / 0x28085662 bl): right from A_c goes to B_c when occupied, left
from B_c to A_c, and a stock move right that lands on B_c with A_c occupied enters A_c; selecting through the app's
setter. On the Blocks10 image: `..._Blocks10_CursorAB.hxf`, MD5 dc5f2fe4..., verified ALL OK (12 emulated cases).
**On the unit (2026-12-12): the A/B cursor works.** Flashed (dc5f2fe4). On 29B the cursor stops on both blocks of
column 4 (A4 then B4 going right), and the selected block's details differ (one on A with FS1, one on B). The flow
drawing still shows one block per column, so with two Simple EQs it's hard to see which is selected. Next: draw the
selected path's block in a shared column (or mark the column as holding two).
**A/B drawing, test image (built, not flashed):** `tools/drawab_patch.py`: the screen's "is B occupied in this
column" helper 0x280b6b98 (ten callers, all screen code) answers no when the column also holds A and A is selected,
so the column draws the selected block. On the cursor image: `..._CursorAB_DrawAB.hxf`, MD5 17e39dcd..., verified ALL
OK (every column x occupancy x selection gives the stock answer except "both, A selected").
**On the unit (2026-12-12): the A/B drawing works.** Flashed (17e39dcd); 29B with A4 Simple EQ and B4 Simple Delay:
column 4 shows the EQ on A4 and the delay on B4 as the cursor steps through it; with the cursor elsewhere it shows
B4 only (as designed), so nothing says the column holds two. Next if wanted: a marker for shared columns.

## More blocks and full splits: what limits what (2026-12-12, offline)

- **DSP slots: 16.** The top-level program's pool has fx.0..15 that take the effect harnesses (Mono, Stereo, single
  cab); fx.13..15 also take the amp / dual cab harnesses. The looper's slot takes only the looper harness, the rest
  are param modulators, outputs, tuner, join. So 16 blocks at most without a DSP program change, of which amps only
  in three; a 9 + 9 split (18) would need two more pool slots (and their memory) in the DSP program.
- **App records: 10 room.** The flow (a static at 0x282a29e8, one flow) ends with the records (0x6ec8 bytes); the
  context's own fields follow at +0x6ec8 and the HelixCore block table at 0x282a9c54, so there is no room to grow in
  place. More than 10 (and the looper back beside them) means moving the records array to free memory and redirecting
  every record walk that starts from the flow base (the flow code: some 20 functions, a few dozen sites), plus the
  count, the slot table (fx.0..15) and the looper's record index.
- **More than 9 in series: not reachable this way.** The DSP has 27 serial positions (pre/upper/post x 9), but the
  shared Helix model, the preset format (positions 1..9 / 12..20) and HX Edit have 9 columns x 2 paths. A tenth
  column would be a new preset format.
- So "full" splits within reach: up to 16 blocks over the two paths (e.g. 8 + 8, or 9 + 7), with two per column
  (today's A/B cursor and drawing), once the records are moved.

### Survey: every place the app reaches its block records (offline, 2026-12-12)

appDspFlow.c is 0x280ecd0c..0x280f17a8 (its asserts). The record stride 0x9f4 appears in 34 instructions in the whole
app, all in four functions of that file; the array start 0xb40 once (the allocator) and record 0 + 0x34 once (the
set-up). So every record is reached in one of these ways:

| Where | What | To move the array |
| --- | --- | --- |
| 0x280ed3ec (allocator) | `add r3, flow, #0xb40`, then steps 0x9f4 up to the count; type 0x16 goes to record 9 (0x280ed4f6) | the one base add; the looper's record index |
| 0x280ed968 | two walks: r4 starts at the flow, loads `[r4 + 0xb40 + field]`, steps 0x9f4 up to the count | start r4 at (new array - 0xb40) |
| 0x280f0b8c | per-type count (r3 from the flow, `[r3 + 0xb64/0xb68]`, up to the count; the many 0x9f4 steps are switch tails of that one loop), the fixed tally at 0x280f0c22 (`flow + 0x5980`), the DSP budget sum at 0x280f0fde | three start points |
| 0x280f1060 (set-up) | `flow + 0xb74` then 0x9f4 per record; the looper's record (`flow + 0x6500`) | start point; looper record |
| 0x280ed4be, 0x280ed9fa, 0x280eee0c | the looper's record directly (`flow + 0x6000/0x6480 + ...`) | point at the looper's new record |

Everything else that looked like a record field is the context's own fields right after the array (flow + 0x6ec8 ..
0x6ee9: about 15 functions at 0x280f3bfc..0x280f9c0e) or another structure (0x280f9f18's 166 hits are on a different
object). They stay where they are, which is why the array can't grow in place.

So a 16-block patch is about a dozen code sites plus: the count (0x280f9374: 16), a 16-entry slot table (fx.0..15),
the looper's set-up back with its record after the 16, and room for 17 records (17 x 0x9f4 = 43 KB) of zeroed RAM.

Open before writing it: where those 43 KB come from (a zero segment in Entry 0, or known-free RAM); how the allocator
places amps (only fx.13..15 take the amp harness, and slots follow record order); anything sized for 9 or 10 that is
indexed by record number rather than by place (none found in the flow file; the HelixCore table and presets are by
place, 18).

### The three open items (offline, 2026-12-12)

1. **Amp placement.** The stock allocator (0x280ed3ec) takes the first free record from record 0 up to the count,
   whatever the block type. Our amps patch (tools/amp_patch.py, `ALLOC_BIG`) already gives amp types their own
   start: `movw r3, #0x46f8` (0xb40 + 6 x 0x9f4), record 6, then the same loop. Records 6..8 are tied to fx.13..15.
   For 16 blocks: records 0..12 -> fx.0..12, records 13..15 -> fx.13..15, and the amp path starts at record 13 of the
   moved array. That is one more record-array site (0x280ed462 in our images) the survey of the stock code could not
   show. Effects still fill from record 0, so they reach 13..15 only when 0..12 are full. The amp limit (3) stays.
2. **Memory.** The SDRAM from about 0x283f0000 to 0x29ff0000 is unused (it holds power-up noise after hours of use;
   our Entry 0 segments already live at 0x29000000..0x2904e040). 17 records (16 blocks + the looper) are 0xa984
   bytes: a zero segment at e.g. 0x29050000 costs 43 KB of image. Entry 0 is 1.26 MB of its 4 MB limit. (Or the
   set-up hook clears the area itself and the image doesn't grow.)
3. **Other things sized by record number.** None found. The record binder's id lookup (0x280f8f10) walks flows (the
   0x6ec8 stride), not records; the HelixCore block table (18 places), the preset positions (18) and the selection
   (22 per flow) are by place; the context's fields after the array (0x6ec8..0x6ee9) are not per record. The amp
   registry there is already switched off by the amps patch.

So the 16-block patch is: the count (16), a 16-entry slot table, the record-array sites (allocator, amp path, the
two walks at 0x280ed968, the three in 0x280f0b8c, the set-up's start and the looper's record, the looper checks),
the looper's set-up back on, and a 43 KB zeroed area.

## Sixteen blocks, test image 1 (built, not flashed, 2026-12-12)

`tools/blocks16_patch.py` on the normal image (no blocks10): the records move to a zeroed segment at 0x29050000
(16 blocks + the looper's, 0xa934 bytes); 17 code sites become `bl` (one `b.w`, in the leaf budget function) to
stubs that load the same register with the matching address in the new area; the count is 16 and the slot table
fx.0..15; the amp path starts at record 13 (fx.13..15); the looper is back. Then the A/B cursor and drawing patches
on top: `..._LooperRC5_Blocks16_CursorAB_DrawAB.hxf`, MD5 d680b35f..., all three verified ALL OK.

Emulated with the image's own code: the flow set-up (16 records on fx.0..15 in the new area, the looper's four
objects as on the base, the old record area untouched); the allocator (17 effects -> records 0..15 then refused; amps
-> 13, 14, 15 then refused; with 0..12 full an amp and two effects -> 13..15; the looper once); and each changed walk
(0x280ed968, 0x280eedcc, 0x280eee0c, the per-type count, the tally and the budget) on the same blocks laid out the old
way and the new way, with the same results. Test preset spec: 9 on A + 7 on B (columns 1..7 shared), A4 / B6 / B7 on
FS1..3.

**On the unit (2026-12-12): the DSP has twelve block slots, not sixteen.** The 16-block image (d680b35f) booted and
two-block presets load (29A's preamp went to record 13, fx.13, as designed), but any preset with a tenth block failed:
the log shows records 0..8 allocated, then `dspManager.c:719 ERROR_NOT_FOUND` when the tenth block (record 9) is bound
to fx.9, and the preset is dropped (`hdiu_loadPresetFile ... failed with error: -21`). So fx.9..12 are named in the
slot list but the HX Effects' DSP program doesn't provide them; the usable slots are fx.0..8 and fx.13..15: twelve.
The tool became `tools/blocks12_patch.py` (records 0..8 -> fx.0..8, 9..11 -> fx.13..15, amps from record 9, count
12); with the cursor and drawing patches: `..._LooperRC5_Blocks12_CursorAB_DrawAB.hxf`, MD5 2041c120..., verified ALL
OK. More than twelve would need more slots in the DSP program (its memory is the tight resource).

**On the unit (2026-12-12): twelve blocks work.** Flashed (2041c120), booted. Preset 29B "Twelve" (9 on A, B4 / B6 /
B7; written with preset_send, read back identical): the log shows twelve blocks allocated (records 0..11 in the new
area at 0x29050000..) and the flow loaded; the block table holds A1..A9, B4, B6 (Simple Delay), B7. The user: FS1 (A4),
FS2 (B6) and FS3 (B7) each switch audibly; the pedal stays responsive; no HardFault. Each preset load (and boot)
logs about 20 `appDsp.c:1720 ERROR_NOT_FOUND` lines (a lookup at 0x280f9b94 that searches a list and logs a miss);
not yet compared with the normal image's log.

### How the signal-flow screen draws a column (offline, 2026-12-12)

The flow is drawn into the lower three scribble strips (the strip structures at 0x28122e78, 0x276 bytes each, the
ones the GR meter draws into): column c -> strip [0x280a2d98 + c] (3, 3, 3, 4, 4, 4, 5, 5, 5), item c % 3. Each item is
six bytes at strip + 0x199 + 6 x item, set per column by the loop at 0x28086586: [0..1] two bytes from the view's
per-column state (0x2808f5b4), [2] and [3] cleared (0x2808f5f8, 0x2808f638), [4] = 5 and [5] = the icon id
(0x2808f564, which also sets the item's bit in the strip's dirty mask at strip + 8). Column 4's item is at
0x281239e9. The two cleared bytes look like style flags: a candidate for marking a shared column without new
drawing.
The strip drawing (0x2808ee0c) draws each item whose bit is set as an icon through 0x28099700(display, x = [0],
y = [1], bitmap, anchor = [2], mode = [3]): [2] is an anchor (1..8 shift the icon by half its width / height), [3]
the pixel mode (0 copy, 1 OR onto what's there, 2 AND). Neither is a marker. Each strip has twelve 6-byte icon items
(the flow uses 0..2) and six 8-byte items at +0x1e1. In the Twelve preset (split at the start) path B's icons sit at
y 0 and path A's at y 0x0c: the two rows already have their own heights, so a shared column can draw both icons, A's
in a spare item (3..5) at A's height, without overlapping. A live poke of [2] didn't show: the view's loop reran and
rewrote the item.

**Draw both, test image (built, not flashed):** `tools/drawboth_patch.py`: the view's column loop's icon call
(0x28086610) goes to a hook that, for a split column (y 0 or 0x0c) holding a block in both places, adds a second icon
item (item + 5; items 3 and 4 are the split / merge marks) for the other block: same x, y = 0x0c - y, its icon from
the normal tables by its category and its own flag (0x28105e90). The view's own y rule (0x280864c4: 0x0c when it
draws place 9 + c, else 0) is what gives the two paths their rows. On the 12-block image with the cursor and drawing
patches: `..._Blocks12_CursorAB_DrawAB_DrawBoth.hxf`, MD5 5045d0e6..., verified ALL OK (emulated: one block or two
outside a split draw as before; two in a split column draw both, each on its row).
**On the unit (2026-12-12): draw both works.** Flashed (5045d0e6); on 29B "Twelve" columns 4, 6 and 7 show both
icons, one per row, and look fine (the user: the icons were sized for one path per column; resizing isn't worth it).

**Correction (2026-12-12): fx.9..12 exist; two are taken by hidden blocks.** The normal image's segments name them:
the Global EQ (`GLEQ`, 0x29042000) binds `fx.9` (0xfb6 at 0x29042380) and the input gate (`GAT2`, 0x29044000) binds
`fx.10` (0xfb7 at 0x290442a8) at start-up. So the 16-block test's tenth block, bound to `fx.9`, met a slot the
Global EQ already holds: that is the dspManager.c:719 ERROR_NOT_FOUND (the earlier reading, "fx.9..12 are not in
the DSP program", was wrong; the Global EQ ran in fx.9 on the unit, docs/global-eq-findings.md). `fx.11` and `fx.12`
are free: each holds a reserved effect slot (fixed memory from the top-level heaps, docs/dsp-heaps-findings.md)
that nothing uses. With them the table could have 14 places: fx.0..8, fx.11, fx.12, fx.13..15.
**On the unit (2026-12-12): fourteen blocks work.** `tools/blocks12_patch.py --slots 14` on the normal image
(7d6473df): records 9 and 10 on fx.11 and fx.12. Preset 29B "Fourteen" (9 on A, B2 B3 B5 B7 B8): 14 allocations, no
NOT_FOUND, no load failure; B2 (FS4) and B3 (FS5), the blocks in the new slots, switch audibly. So fx.11 and fx.12 are
real slots, and the sixteen-block failure was the Global EQ and the input gate holding fx.9 and fx.10.
**On the unit (2026-12-12): sixteen blocks work.** `build.py full --no-nam --fx-gate --fx-eq --no-global-eq
--no-input-gate` (040e83eb) + `tools/blocks12_patch.py --slots 16` (1b9b0283). Preset 29B "Sixteen" (9 on A, 7 on B):
16 allocations per load, no NOT_FOUND, no load failure, no HardFault; B1 (FS4, fx.9) and B2 (FS5, fx.10) switch
audibly. All sixteen fx slots work; the limit is which ones the build's hidden blocks hold: 16 without the Global EQ
and the input gate, 14 with them.
