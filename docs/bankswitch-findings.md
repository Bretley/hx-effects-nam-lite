# Bank switches as stomp switches: findings (offline study, 2026-12-20)

HX Effects 3.80.0 (`HX_Effects_v3.80.0_0xd97239907.hxf`, MD5 7c2ebdf1bffb6bcc5f89dda97f91e40c), Entry 0, read offline
with `re/fw.py`, capstone and unicorn, building on HANDOVER "2026-12-04: Part E2" and `tools/mvcombo_patch.py`.
Nothing was built or flashed and the unit was not touched. **Verified** means read in the firmware's code, or run in
the emulator by `re/bankswitch_study.py` (stock code, ALL OK); **inferred** means a reading not yet checked by
running it. Addresses are Entry 0 virtual addresses.

## Short answer

**Feasible, as a patch of moderate size, with one real risk: the display.**

- The two "bank" switches are **FS1 (id 18) and FS4 (id 22)**. In the preset view they already act on **release**
  (stock holds them back, because FS1 + FS4 together is a combo). So a patch can make a lone **tap** of FS1 or FS4
  toggle whatever the preset assigns to footswitch 1 or 4, while a **hold** still changes bank and **FS1 + FS4**
  still switches between the preset and snapshot layouts. No timing changes.
- The toggle itself can be the stomp view's own routine, **0x280a1004(stomp state, switch 0..5, id)**. It works on
  the preset's footswitch assignments, not on the stomp view's screen. It does block bypass and footswitch
  controllers, and records the change in the current snapshot (with the Snapshot Edits setting), exactly as a stomp
  press does.
- **The main risk is drawing.** 0x280a1004 ends by redrawing the *stomp* view's strip (0x2807cf68). Also, the preset
  view redraws "BANK" on strips 1 and 4 every time it redraws (0x2807f988), which happens on most presses and on a
  timer. So showing the block's name and colour on those two switches needs a second hook (at the end of the preset
  view's redraw), not only the dispatcher hook. What 0x2807cf68 draws while the preset view is showing can only be
  seen on the unit.
- Fallback is easy and exact: the preset's assignment list for a switch is a linked list whose head points to itself
  when empty (0x280a101c), so **a switch with nothing assigned keeps its stock bank function**.

## Facts

### 1. The preset view's switch listener (verified)

- **pstv-sw**, handler **0x2807fde0**, file `./src/app/fsPresetView.c` (string at 0x280a1898). It is registered in the
  view's create message (0x2807fcd8: 0x28099390 at 0x2807fd12, name `pstv-sw` 0x280a1c2c; encoder `pstv-enc`
  0x2807f6d8; tick 0x2807f734). The app creates it with state **0x2812f5e0** (0x280a6a06), the state whose + 0x93
  the MODE + FS3 hook already clears. Its listeners are registered only while the view is open (state + 0x58 = 1).
- Snapshot selection is **not a separate view**: it is a layout of the preset view, byte **state + 0x7e**:
  0 presets, 1 snapshots, 2 a third mode (FS2 and FS3 open dialogs, views 0xb and 0xa: inferred snapshot copy and
  swap, from the strings at 0x2809dfac..). FS1 + FS4 tapped together switches 0 and 1 (0x280a1ccc).
- Press, hold and release each go through a table by control id (press 0x2807fe10, ids 5..25; hold 0x2807fe74, ids
  10..22; release by compares at 0x2807ffa4). In the emulator (`re/bankswitch_study.py`, 18 cases):

  | Switch | Preset layout (0) | Snapshot layout (1) |
  |---|---|---|
  | FS5 (23) press | preset A (0x280a19fc, 0) | snapshot 1 (0x280a1810, 0) |
  | FS6 (24) press | preset B | snapshot 2 |
  | FS2 (19) press | preset C | snapshot 3 |
  | FS3 (20) press | preset D | snapshot 4 |
  | FS1 (18) | press: nothing (sets + 0x90); **release**: up/down 0x280a18b4(+1); **hold**: up (Banks only) and the release then does nothing | same |
  | FS4 (22) | press: nothing (sets + 0x94); **release**: up/down 0x280a18b4(-1); **hold**: down (Banks only) | same |
  | FS1 + FS4 | tapped: switch layout (0x280a1ccc); FS1 held with FS4 down: cycle global 0x14 | same (run here in the snapshot layout; the preset layout read from the code) |
  | MODE (21) | press sets + 0x93; release: snapshot layout or Stomp view, by globals 0x43 / 0x12 (inferred, not run) | |

- **Up/Down Switches, global 0x14** (labels: 27-byte records from 0x280a7fc8, record = global id): 0 Banks, 1 Preset,
  2 Snapshot (0x280a18b4; option strings "Banks / Preset / Snpsht" at 0x280a7c94). With Banks, an up/down step also
  sets the layout to presets (0x280a18e0) so the next press picks a preset from the new bank. A hold steps only with
  Banks. Global **0x75** (no screen label found) swaps which of FS1 / FS4 is up (verified in the emulator).
- **Snapshot Mode Switches, global 0x43** and **Preset Mode Switches, global 0x12**: after a snapshot (0x280a1810) or
  preset (0x280a19fc) is picked, the value 0 goes back to Stomp view (view 1), otherwise the preset view stays
  (options "Moment / Latch"): this is the "set snapshots to latching" setting. The layout is the same with any of
  these settings; the ids don't change.
- **Stomp Mode Switches, global 0x13** (4 Swtch / 6 Swtch) only matters in the stomp view (HANDOVER Part E2).

### 2. The toggle routine 0x280a1004 (verified by reading; not run, see Open questions)

- **Arguments**: r0 the stomp view's state (0x28130414), r1 the switch index 0..5, r2 the control id (or 0). Direct
  callers (bl scan): only the stomp view's listener (0x2807ea52 with the id, 0x2807f092 with 0).
- **What it reads**: the footswitch model 0x2812f8b4 (0x280a64e0): switch k's assignment list is at model + 32 x (k
  + 1), behind a lock (0x281153b0 / 0x281153b8) (0x280b43c4). It walks the list; each entry's byte 9 is its kind:
  - **3, a block** (0x280b4418 finds the block): flips its on/off (entry + 0x20), applies it through the edit model
    0x2812cb24 (0x280af2c4), takes the LED colour (0x2809887c → entry + 0x21..0x23), and for switch functions 2, 5,
    7 and 12 (mask 0x10a4) tells the snapshot model (0x280b8ee8). Functions 0xe, 0xf and 0x10 are switch functions
    other than bypass (preset up/down etc.: 0x280cde74 loads a preset).
  - **2, a footswitch controller**: flips entry + 0x20, and after the walk sets controller source **k + 3** to 0.0
    or 1.0 (0x280ac3a4 on the controller model 0x2812cc9c). Sources 3..8 are footswitches 1..6, as in the preset
    format (section 4 lists 3..8). So **yes, knobs assigned to a footswitch move between Min and Max too.**
  - **1**, a command (0x281114bc on 0x280e82f4's model; inferred Command Center or MIDI): sends it; some of these write
    stomp state + 0x16c / + 0x16d and redraw one stomp strip (0x2807c0b0).
- **What it writes besides the models**: stomp state + 0x16c, + 0x16d (command entries only), and it calls
  **0x2807cf68(stomp state)**, the stomp view's footswitch strip redraw, after each block and at the end (0x280a10f2,
  0x280a12fe). 0x2807c0b0 (one strip) returns at once while the stomp view is closed (state + 0x58 = 0, 0x2807c0be);
  **0x2807cf68 has no such check** (only a re-entry flag at + 0x96 and global 0x13's type), so it may draw the stomp
  layout over the preset view (inferred; to see on the unit).
- It does **not** depend on the stomp view being on screen for the toggle itself: the lists, block, controller and
  snapshot models are global. The stomp view's state is only used for drawing.

### 3. Preset data (verified)

- A preset's footswitch assignments are section 3 → 8 → [switch 0..5] = FS1..FS6 (docs/hxedit-preset-format.md):
  bypass entries `{11: {0: 1, 5: label, 6: colour, 7: True, 8: position}}` and knob entries `{11: {0: 2, …}}`, and
  the footswitch controllers are section 4 lists 3..8. The firmware's switch index k in 0x280a1004 is the same 0..5
  (stomp view: ids 18..20 → 0..2, 22..24 → 3..5), and its controller source is k + 3, matching lists 3..8.
- **FS1 and FS4 are switches 0 and 3.** Presets can already assign blocks to them: the preset builder allows
  footswitch 1..6 (preset-core.js, `f >= 1 && f <= body[3][8].length`), and in Stomp view they toggle those blocks
  today. In the preset view the assignments are loaded the same way (the model is global); they are just never
  pressed there.

### 4. Snapshots (verified by reading; the edited flag inferred)

- Because the patch would call the same 0x280a1004, a toggle is recorded exactly as a stomp press is: 0x280b8ee8
  (snapshot model 0x28130850) stores the new state in the current snapshot (0x26c bytes per snapshot, current at
  + 0x9d5) after reading **Snapshot Edits, global 0x49** (Recall / Discard, options at 0x280a7c1c). So with Recall the
  change is kept when you come back to the snapshot; with Discard it is dropped.
- Whether it marks the preset as edited (the dot or flag on the main screen) is inside 0x280af2c4 / 0x280b8ee8; not
  traced. A stomp press does whatever it does, and this would do the same.

### 5. Display (verified where the code is read; the rest inferred)

- The preset view's redraw **0x2807f988** draws each scribble strip with the display primitives 0x2808f1e8 (clear),
  0x2808f344, 0x2808f384, 0x2808f308, 0x2808f2a4 (text: "BANK" 0x280a0c7c, "PRESET" 0x2809fd9c, or the snapshot
  equivalent, by global 0x14), 0x2808f5b4 / 0x2808f5f8 / 0x2808f638, and 0x2808f564 (inferred: arrow / LED colour),
  inside 0x2808fc50 … 0x2808fc5c / 0x2808fc44 (begin / end). **Strips 0 and 3 are FS1 and FS4** (0x2807fa68..0x2807fb38).
- It is called after most presses and on the view's tick, so anything the patch draws on strips 0 and 3 is drawn
  over by the next redraw. The patch has to draw **after** 0x2807f988, i.e. hook its end (or replace its strip 0
  and 3 calls) and, when the switch has an assignment, draw the block's label and colour instead of "BANK".
- The stomp view's one-strip routine **0x2807c0b0(stomp state, switch)** draws exactly that (label from the
  assignment, colour) but returns while the stomp view is closed. Reusing it means either faking + 0x58 for the
  call (risky: it also reads + 0x5c, the stomp view's selected switch) or copying its drawing sequence into the
  patch (safer, longer). The LED colours are in the assignment entry (+ 0x21..0x23) once 0x280a1004 has run.

### 6. Fallback (verified)

- 0x280b43c4(0x2812f8b4, k) gives switch k's list head; **[head] == head means nothing is assigned** (0x280a101a..
  0x280a101e, where 0x280a1004 itself returns). The hook can test this (under the same lock, or without it as the
  stomp view's 0x2807f07c check does with 0x280b4a10) and pass the event to stock when it is empty. Presets with
  nothing on FS1 / FS4 then behave exactly as stock, banks and all.

### 7. Conflicts (verified unless marked)

- **FS1 + FS4** (layout switch, and Up/Down cycling when held): kept, if the hook passes everything once the other
  switch is down.
- **Hold FS1 / FS4** (bank step, Banks only): kept, if a hold passes on and its release too.
- **MODE + FS3** (mvcombo) and **MODE + TAP**: other ids; the hook already sees them first and passes them on. The
  extension only takes ids 18 and 22.
- **Touches** (ids 10 and 14 are FS1 and FS4 touched): untouched. Touch-hold FS4 opens view 0xb (0x2807ff5e); keep.
- **Stomp view, Tuner, Pedal Edit, Global Settings, the menu**: the hook acts only when the current view
  (0x2812f184) is 0 and the preset view is open, so none of them change.
- **Layout 2** (the third preset view mode): pass on.
- **Lost**: a *tap* of FS1 / FS4 no longer steps bank (or preset / snapshot) in presets that assign something to
  them; hold still does with Up/Down = Banks, but **with Up/Down = Preset or Snapshot a hold does nothing**, so in
  that case those presets lose up/down on that switch. Presets without assignments are unchanged.
- **Latency**: none added: stock FS1 / FS4 already wait for release in the preset view.

## Patch design

- **Where**: extend the MODE + FS3 hook (`tools/mvcombo_patch.py`, `b.w` from 0x280989b4 to the segment at
  0x29041000). Same entry, a second branch for ids 18 and 22, more state bytes in the same segment (3 spare now;
  grow the segment). No second hook at the dispatcher.
- **Scope**: only when 0x2812f184 == 0, preset view open (0x2812f5e0 + 0x58), layout + 0x7e == 1 (snapshots), and
  input not off (0x2812568c). Your case is the snapshot layout; in the preset layout FS1 / FS4 stay stock (you need
  them for banks there). (A choice: also in the preset layout.)
- **Events**: FS1 / FS4 **press**: passed on (stock only sets + 0x90 / + 0x94); the hook notes "down", and "combo" if
  the other is already down. **Hold**: passed on; noted "held". **Release**: passed on if combo, held, or nothing
  assigned to switch 0 / 3. Otherwise held back: clear the preset view's + 0x90 / + 0x94 (and + 0x81 / + 0x82) as
  stock's release would, call **0x280a1004(0x28130414, 0 or 3, 0)**, then redraw (below).
- **State**: per switch down / combo / held (2 x 3 bits), in the segment.
- **Redraw**: a second, separate hook at the end of 0x2807f988 (its final `pop`), which, in the preset view's
  snapshot layout, redraws strips 0 and 3 for switches with assignments (label, on/off colour) using the primitives
  above; and after each toggle call 0x2807f988(0x2812f5e0) so the strip is right and anything 0x2807cf68 drew over
  it is replaced. (To decide after seeing the unit: if 0x2807cf68 draws nothing in the preset view, the second hook
  is only for the label.)

## Check plan

In the style of `tools/mvcombo_patch.py`'s `emulate()`, each case run in unicorn through the patched dispatcher and,
for the first ones, through the stock pstv-sw too (as `re/bankswitch_study.py` does), with 0x280a1004, 0x2807f988
and the list check stubbed and logged:

1. Snapshot layout, switch 0 assigned: FS1 tap → press passed, release held back, 0x280a1004(…, 0, 0) once, + 0x90
   cleared, redraw; no up/down call.
2. The same for FS4 / switch 3.
3. Nothing assigned: FS1 and FS4 taps reach stock (up/down ±1), nothing held back.
4. Hold FS1 (assigned): press, hold, release all passed; one up/down at the hold, no toggle.
5. FS1 + FS4 either order, assigned: everything passed; layout switch; no toggle.
6. Preset layout (+ 0x7e = 0) and layout 2: everything passed.
7. Other views (1 stomp, 8, 9, 12), input off, encoder / tick events, touches 10 and 14: passed.
8. MODE + FS3 and MODE + TAP cases from mvcombo still pass (run its `emulate()` unchanged).
9. Registers and stack as in mvcombo's checks (passed events look like the two replaced instructions ran).
10. Deliberate bugs that must fail: switch index 0 ↔ 3 swapped; acting on press instead of release; ignoring the
    combo flag; ignoring the empty-list check.

On the unit, later (a spare preset with blocks on FS1 and FS4, Snapshot Mode Switches = Latch, Up/Down = Banks):
tap FS1 / FS4 in snapshot layout toggles the block and its LED / label; hold banks; FS1 + FS4 switches layout; a
preset with nothing on FS1 / FS4 banks as stock; the toggle is kept in the snapshot (Recall) or dropped (Discard);
Stomp view unchanged; MODE + FS3, MODE + TAP, Tuner, Pedal Edit unchanged; `memwin.py fault` clean.

## Open questions (need the unit)

1. **Running 0x280a1004 for real**: in the emulator the preset's lists and models are empty RAM, so a call proves
   nothing. A RAM image of the running unit (0x2812xxxx..0x2813xxxx, read over the memory window as for the combo
   work) would let it run in unicorn with a real preset: that needs the unit, so it's your call.
2. What 0x2807cf68 draws while the preset view is showing (if anything).
3. Whether a toggle in the preset view marks the preset edited, and how the LEDs of FS1 / FS4 are driven in the
   preset view (the LED manager was not traced).
4. What layout 2 is (inferred snapshot copy / swap) and whether a patch needs to care.
5. Global 0x75's name on the unit (it swaps FS1 / FS4 direction).

Study scripts: `re/bankswitch_study.py` (the stock listener in unicorn, 18 cases, ALL OK) and `re/lit.py` (literal
loaders and call sites).
