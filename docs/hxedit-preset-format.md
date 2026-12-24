# HX Edit 3.82 – reverse engineering notes

Target: `/Applications/Line6/HX Edit.app` (com.line6.hxedit, 3.8.2), universal Mach-O (arm64 + x86_64), 95 MB.
Binary SHA-256 (arm64 slice per REA): `92d22d28d89936795108ca9a20f73de2364d00f3eaf06953fbd0d7562eccb119`
Symbols are NOT stripped – full mangled C++ names available (43,985 procedures, 7,946 strings).

## Tooling
- REA `rea-agents@4.0.1`, run locally with Hopper as the backend.
- REA expects Hopper in `/Applications`; it's in `~/Applications`, so set:
  `export HOPPER_LAUNCHER_PATH="$HOME/Applications/Hopper Disassembler.app/Contents/MacOS/hopper"`
- Ghidra backend not configured (needs `GHIDRA_INSTALL_DIR` + Java).

## Transport: USB bulk via bundled libusb
- `Contents/MacOS/libusb-1.0.0.dylib` bundled; app also links IOKit.
- `L6HelixDevice::connectWithObjHelperLibUsb` @ 0x10003fd70
  - libusb_init → get_device_list → match device descriptor → get_config_descriptor
  - Picks endpoints by walking the descriptor: bulk = `bmAttributes & 3 == 2`, direction from bit 0x80
  - libusb_open → libusb_claim_interface
  - `L6HelixDevice::GetBulkMtuFromDriver()` → MTU
  - Creates `L6UsbBulkMsgChannel(router, handle, device, ...)`, `initialize(…, 0x3ff)`
  - Registers with a message router: `_McBspMessaging_GetRouter`, `_MsgRouter_AddChannel`,
    `_MsgRouter_AddRoutingEntry(router, addr << 8, 0xff, 1, …)` → logical addressing on top of USB
  - Creates up to three `L6HelixMsgPort` instances (separate logical ports)
- `L6UsbBulkMsgChannel_OSX::Open` @ 0x1004f38f4: starts a periodic timer, waits for channel state 3, issues a device→host read.
- `L6UsbBulkMsgChannel_OSX::HandleQueueOutPkt` @ 0x1004f3ce0 (host→device send):
  - Copies message segments into a buffer
  - **Pads length up to a multiple of 4 bytes**
  - libusb transfer type 2 (bulk), **timeout 0x1388 = 5000 ms**

Other entry points worth decompiling:
- 0x1004f3fa4 `HandleDeviceToHostCompletion` (receive path / framing)
- 0x1004f40a4 `HandleInPacketDone`
- 0x10061ed80 `L6LibUsbControlEndpointItf::ControlRequest` (control-endpoint mode)
- `L6HelixMsgPort` methods, `McBspMessaging` / `MsgRouter` / `MsgPacket` (message format)
- `FindDfuDescriptor` / `ProbeDfuConfiguration` = firmware update (DFU) path – avoid poking at this on real hardware.

## Message layer (from objdump, no Hopper) – partial, parked
Each USB bulk packet = 8-byte transport header + payload, padded to a multiple of 4.
`MsgTransportHeader_Pack` @ 0x10083a8c0 (two little-endian u32 words):
- word0 bits 28–31: header type (1 or 2, see below)
- word0 bits 26–27: always 2 (set in `MsgPort_PrepareTransportHeader`; likely a version)
- word0 bits 0–15: length of what follows the 8-byte header
- word1 low u16: source address (port +0x28 = node byte << 8 | port byte; ports 0x80–0xEE dynamically allocated)
- word1 high u16: destination address (port +0x2a, set by `MsgPort_SetRemote`)
Uses:
- Datagram send (`MsgPort_Datagram_Send`): type 1, length = payload length, no sub-header
- Stream send (`SendNextPacketTask`): an extra stream sub-header follows. Type 1 + 8-byte sub-header,
  or type 2 + 12-byte sub-header. The sub-header holds a sequence byte (<<8), a flags byte (<<24) and a 32-bit value
  that's probably an ack/window. Not decoded further.
- Payloads appear to be msgpack (msgpack-c is linked).
Not needed for an offline preset builder.

## Preset building (no USB needed)
`.hlx` = JSON: `{version:6, schema:"L6Preset", data:{meta, device, device_version, tone:{dsp0, dsp1, global, snapshot0..7}}}`.
Each dspN has split/join/inputA/B/outputA/B; blocks are added alongside with `@model`, `@position`, `@enabled` + params.
- `*.models` (amp, cab, delay, …): full model definitions – symbolicID, display name, category, DSP `load`,
  default cab links, and per-param `min`/`max`/`default`/`displayType`
- `HelixControls.json`: per-parameter display formatting/units/step

Block entries (`dspN.blockK`, K = order): `@model`, `@position` (0–7), `@path` (0 = A), `@type`, `@enabled`,
`@no_snapshot_bypass`, then every param from the model by symbolicID (including `@stereo`, `@trails`, `@mic`, `@bypassvolume`).
`@type` comes from `BlockTypeFromCategory(eCategory, b1, b2)` @ 0x1001fc12c (read with objdump):
- amp (cat 1): 1, or 3 when it has a linked cab (`@cab: "cabN"` → `dspN.cabN`)
- preamp (13): 1
- cab (2, 19): 2, or 4 for dual cab
- IR (16): 5 · looper (15): 6
- everything else: 0, or 7 when b1 is set. b1 is true exactly for models with a `@trails` param (delays, reverbs, some send/returns)
HX Effects (`default_preset_hfx.hlx`): one DSP, so everything is in `dsp0` (`dsp1` stays `{}`), global
`@topology0: "A"`, inputs/outputs are `HelixFx_AppDSPFlowInput`/`Output`; the unit's limit is nine blocks
(see `docs/amps-findings.md`), so the builder uses positions 0–8.
Device IDs: 2162689 Helix Floor (template), 2162693 HX Effects (template), 2162694 HX Stomp (template).
Inferred from model `devices` lists, not confirmed: 2162690 Rack, 2162692 LT, 2162699 Stomp XL, 2162944/2162945 Native.

## Data files (Contents/Resources) – plain text
- `HX_ModelCatalog.json` – categories → models (id, name, image)
- `Helix.sym` – JSON: model symbol (e.g. `HD2_AmpCali400Ch1`) → ordered parameter names
- `default_preset*.hlx`, `empty_preset.hlx` – JSON preset templates
- `*.models`, `HelixControls.json`, UI layout `.xml` files
- Binary: `HelixModelDefs.bin`, `HX_ModelCatalog.bin`

## On the wire: presets over USB (capture 2026-11-21, `usblog/20261121-224242-hxedit.txt`)

Same channel and rules as the IR ops (HANDOVER, "User IR slots over USB": port 0x1001 → 0x03ef, service 2,
`[u16 1][u16 type][u32 n]` + **old-spec msgpack**). Type 2 = requests; **type 6 = "live" requests** (their own id
counter, from 1000); type 4 = notifications {105: kind, 106: data}. What the user did, and what HX Edit sent:

| Action | Request | Answer |
|---|---|---|
| preset list | t2 op 1 {107: setlist 0, 101: 2} | [{index: {109 name, 123, 124, 125}}] |
| read a preset (backup) | t2 op 4 {107: 0, 108: index, 101: 2} | the preset blob (~3.4 KB) |
| current preset | t6 op 23 | {107, 108, 109 name, 117, 83, 92} |
| current preset's blob | t6 op 22 | the blob |
| load preset (1C clicked) | t6 op 20 {107: 0, 108: 2} | 1 then done; notifications |
| move a knob (Elephant Man Level → −10.1 dB) | t6 op 30 {98: 6, 29: True, 26: 0, 28: 5, 119: −10.1} | echo; one per step of the drag |
| block off / on | t6 op 41 {98: 6, 59: False / True} | 0 |
| save current to its slot (1C) | t6 op 71 {107: 0, 108: 2, 109: 'Warbler'} | 0; notification 5 gives a new id (116) |
| import an .hlx to 22D | t2 255; t2 op 8 {107: 0, 108: 87, 109: name, 123: F, 124: F, 125: 0, 110: blob}; t2 254 | 1 then done |
| rename (22D) | t2 op 6 {107: 0, 108: 87, 109: 'my new preset'} | 1 then done |

Preset index = (bank − 1) × 4 + (A 0, B 1, C 2, D 3): 1C = 2, 22D = 87. Block numbers (98) look like the blob's
block list position (Elephant Man was 98: 6 and the 7th entry); knob numbers (28) are positions in the model's
parameter list (Level is Elephant Man's 6th).

**Live editing findings** (2026-12-07/08, `tools/preset-builder/live.js`):
- op 23 answers {107: setlist, 108: index, 109: name, 117: ?, 83: [n, 0], 92}. 83 went from [7000, 0] to [7759, 0]
  after a block was added: possibly DSP units (75 per 1%), unconfirmed.
- Places: path A 1..9, path B 12..20. op 30's 119 is typed by the firmware
  parameter: bool, int or float32 (the page encodes with `PRESET.encode`, which writes float32; `flasher.js`'s encoder
  takes integers only).
- op 71 answered 0 and the slot kept the edits (checked by switching presets on the unit and back).
- Notifications the unit sends while a session is open ({105: kind, 106: {…, 106: data}}):

| Kind | When | Data |
|---|---|---|
| 39 | a block selected on the unit | {98: place} |
| 49 | a block turned on/off (unit or op 41) | {59: on, 98: place} |
| 8, then 4 | a preset selected / loaded on the unit | {107, 108: index} |
| 22, 68: 9 | a state value changed | {118: id, 119: value}; 118: 21 is edit mode (0 Exit, 1 Edit); 118: 16 and 28 took the new preset index on a preset change |
| 22, 68: 10 | about five times a second once the running preset has been read | {82: 0, 106: null, 121: 27}; meaning unknown |

  A knob turned on the unit sends nothing: to follow it, read op 23 + op 22 again.
- Never cancel a pending read on the notification endpoint: a cancelled transfer can lose a packet, after which the
  unit waits for its acknowledgement and stops answering until it's replugged. WebUSB in Chrome doesn't cancel reads,
  but a native host (libusb, DriverKit) has to keep one read pending.

**The blob** (what op 4 returns and op 8 takes; HX Edit made it from the `.hlx` itself): `"l6-helix\0"` (msgpack
fixstr), a 48-byte raw string (12 LE u32 section offsets), then one msgpack map:
- 0: {21: 0, 22: [blocks]}: each block {19: kind (6 = effect, 8 = empty, 0 = input, 1 = output, 2 = split/merge?),
  20: {9: ?, 10: **on**, 11: {2: n, 3: m, 4: [**knob values, in the model's parameter order**]}, 12: {…},
  24: {23: False, 25: **model id**, 26: −1}}}. Model ids are the firmware's (Entry 3), e.g. 431, 420, 476.
- 3: {8: [footswitch assignments, with block names and colours]}; 5: global/preset settings (tempo 16: 160.7…);
  7: {35, 36: 'F15', 37: build id}; 10: snapshots (4: name, 5: tempo, per-block on/off and knob values).

So a preset addresses knobs **by position**, not by HX Edit's names. That is the point for the builder: our custom
models' own knobs are just positions in their Entry 3 parameter lists, so a blob written straight to the unit can
set every one of them; no `.hlx` and no HX Edit in the way.

Not captured yet: saving to a *different* slot (save-as), deleting a preset, snapshots, IR/amp blocks in a blob.

### Building presets (2026-11-21, `tools/preset_send.py build`, tested on the unit)

Worked out from all 91 presets on the unit (read with op 4; not committed: they're the user's):
- **A block** is `{19: 6, 20: {24: {23: False, 25: preset id, 26: -1}, 9: block type, 10: on, 11: {2: n, 3: m,
  4: [values]}, 12: {2: 0, 3: 0, 4: []}}`. Plain msgpack (old spec, float32) reproduces all 460 blocks byte for byte.
  An empty position is `{19: 8, 20: None}`.
- **preset id** = Entry 0 Table 1's id for the model's name index (e.g. NAM's host Regal Bass DI Mono = 799);
  **block type** = the model's browser item byte 0 (1 most effects, 8 delays/reverbs, 17 amps, 19 IR, 23 synths,
  24 Ratchet-style); **values** = the model's Entry 3 parameters in order, typed 1 bool / 2 int / 3 float. In a
  built image a custom effect's host model carries the custom effect's own parameters, so they are its knobs.
- Block types 8, 9, 13 end their values with a Trails switch: the model's own last parameter when it is DryThru/
  Trails, else one more bool. There, m = n − 1; elsewhere m = n.
- **The 12-word table** after "l6-helix" holds section positions (ends of the top-level values and the map start); on
  a change of size, every entry after the change moves by the same amount.
- **Snapshots** (key 10 → 10 → [snapshot] → 3 → [position] → [None, on]) keep each position's on/off; a new block
  gets its state in every snapshot.
- **Footswitches** (key 3 → 8 → [switch 0..5]) are `[{10: 7, 11: {0: 1, 5: label, 6: LED colour, 7: False,
  8: block position}, 12: False, 14: '', 13: False, 16: 0, 15: False}]` as the unit writes them, or None. A preset
  imported from .hlx carried `10: 0` entries with an extra key that the unit did not honour on a rebuilt preset.
- Not covered yet: IR and cab blocks (more fields; a hash key 27), amps, path B, snapshot-specific knob values,
  controller (expression) assignments.

### Amps, IR blocks, the lower path and snapshots (2026-11-22, tested on the unit: 24B "Builder Test")

From test presets 23C, 23D and 24A made in HX Edit (read with op 4), checked byte for byte against HX Edit's own:
- **Amps and preamps** are ordinary blocks (block type 17). The amps build moves Entry 0 Table 1 to 0x29000000 with
  688 rows: read it through `TAB1_BASE_PTRS[0]`, with the largest of the `TAB1_CNT_INSNS` counts.
- **IR blocks** (type 19): values `[IR slot, Low Cut, High Cut, Mix, Level]`, **no key 12**, and key 27 = the MD5 (hex)
  of the IR's samples in that slot, as `ir_upload.py list` shows it (HX Edit writes it with or without a NUL).
- **The lower path**: positions 12..20. The split (11, `15: {8: 257, 13: where it sits}`) and merge (21, `17: {8: 151,
  13: where it sits}`) carry `18: True` and map 0 key 21 = 1 while the lower path holds a block. **Always write the
  split/merge places** (1 and 10 normally): a base with 0 and 0 (HX Edit saved 24A that way) left the unit's block
  diagram empty for every preset built on it, and the first one crashed the unit when its signal flow was opened.
- **The split and merge knobs**: the split's `15 → 7 → 4` = [Balance A, Balance B, bypass] (0..1, 0.5 centre) and
  the merge mixer's `17 → 7 → 4` = [A Level, A Pan, B Level, B Pan, B Polarity, Level] (dB −60..+12, pans 0..1),
  HX Edit's `HD2_AppDSPFlowSplitY` and `HD2_AppDSPFlowJoin` (io.models) in that order; read from 91 presets.
- **Snapshot in use: 10 → 10 → [k] → 0 must be True for every snapshot the preset uses** (2026-12-21, 2D "CC Test").
  The unit plays a snapshot with this False using the current snapshot's block states, whatever it stores, so every
  builder preset before this fix played Snapshot 1 in all four. Both builders now set it on all four. With it set,
  HX Snapshot commands on FS1–FS4 switched snapshots on the unit.
- **Snapshots** (map key 10 → 10 → [4 snapshots]): `4` name, `3` [position] = [?, on], `2` [slot] = [False, slot,
  value] or `[False, 64, None]` when unused. A snapshot knob is one entry in **section 4's list 10** (the snapshot
  controller; lists 1 and 2 are the expression pedals): `{0: knob, 1: {0: 10, 1: 4, 2: min, 3: max, 4: 0, 5: block
  position, 6: {28: 0, 29: slot, 41: False}, 7: 0, 13: False}}`, latest first. Key 10 → 6 is the current snapshot
  (the blocks hold its values) and 10 → 8 the number of snapshot knobs. Top-level key 6 is the selected position.
- Not covered: expression pedal and footswitch controller assignments (section 4 lists 1, 2 …), Command Center
  (section 2), snapshot-specific tempo, per-snapshot footswitch labels.

### Controllers, footswitches, MIDI and snapshot bypass (2026-11-22, from 25C made in HX Edit; tested on the unit)

- **Section 4 is one list per controller source**: 1 EXP pedal 1, 2 EXP pedal 2, 3..8 footswitches 1..6, 9 MIDI CC,
  10 snapshots; entries newest first. A knob entry is `{0: id, 1: {0: source, 1: CC number (4 when not MIDI), 2: min,
  3: max, 4: 0, 5: block position, 6: {28: 0, 29: KNOB NUMBER, 41: False}, 7: 0, 13: False}}`. **Field 0 is an id**
  unique in the preset (not the knob: 24A only looked that way because they were equal); 6 → 29 is the knob.
  Min/max: floats for decimal knobs, ints for whole-number knobs, False/True for switches.
- **Every controlled knob, of any source, has a slot in every snapshot**: `[False, id, value]`; key 10 → 8 counts them.
- **MIDI bypass**: in list 9, `{0: id, 1: {0: 9, 1: CC, 2: None, 3: None, 4: 2, 5: position, 9: 5, 10: 300, 11: True,
  12: 0}}`. (An EXP bypass in the factory presets looks the same in list 1, with `1: 0`.)
- **Snapshot bypass**: key 10 → 13 [position], True = snapshots switch the block. **With it off, the block's on/off
  must be the same in every snapshot** (25C); different states per snapshot froze the unit at load (28A).
- **Footswitches** (section 3 → 8 [switch]) hold a list: bypass entries `{10: n, 11: {0: 1, 5: label, 6: colour,
  7: True, 8: position}, 12, 14, 13, 16, 15}` and knob entries `{10: 0, 11: {0: 2, 5: label, 6: colour, 7: False,
  8: position, 2: 0, 9: {28: 0, 29: knob, 41: False}}, ...}`. **11 → 7 must be True** on a bypass entry (False made
  the switches an either/or group), and **several blocks on one switch are numbered in field 10: 7 for the first
  assigned, 6 for the next** (25C). Two entries both numbered 7 (with 7 False) froze the unit at load (25D, 27D).
  One bypass switch per block (as HX Edit allows).
### Command Center (section 2) (2026-12-21: firmware tables in Entry 0, one unit-saved preset 2C)

- **Section 2** is `{0: [14 command types], 1: [14 × 7 values]}`, one entry per source in this order: Instant 1–6,
  Footswitch 1–6, EXP 1–2. Type 0 and seven zeros = no command (every preset carries the section). **Value slot k
  is the command's k-th setting as the unit lists it, slot 0 being "Command" itself (stored 0)**: 2C's FS1–FS4 =
  type 15 with `[0, 0, 3|4|5|6, 0, 0, 0, 0]`, Press = Snap 1..4 (verified on the unit).
- **A command on a footswitch also gets an entry in that switch's list** (section 3 → 8): `{10: 6, 11: {0: 3,
  5: "Snapshot", 6: 462860, 7: False}, 12: False, 14: "", 13: False, 16: 0, 15: False}` (2C, 3.80; kind 3 = a
  command; label and colour as the unit set them). Blocks on other switches in 2C were `{10: 6|7, 11: {0: 1, …,
  7: False, 8: position}}` as saved by the unit itself.
- **Types** (Entry 0: short names 0x280b0334, setting names 0x280b0478 + 0x70 × type, setting count 0x280b03e4,
  setting kinds 0x280b12e8 + 7 × type). One name, several types: footswitch, EXP and Instant versions differ.

  | Type | Command | Settings (slots 1..) |
  |---|---|---|
  | 0 | None | |
  | 1 | MIDI CC (footswitch) | MIDI Ch, CC #, Value |
  | 2 | CC Toggle | MIDI Ch, CC #, Dim Value, Lit Value, Type |
  | 3 | MIDI CC (EXP) | MIDI Ch, CC #, Min Value, Max Value |
  | 4 | Bank/Prog | MIDI Ch, Bank CC00, Bank CC32, Program |
  | 5 | Note On | MIDI Ch, Note, Velocity, Note Off |
  | 6 | MMC | Message |
  | 7 | Ext Amp (footswitch) | Select, Type |
  | 8 | Ext Amp (Instant) | Select, Wait Time |
  | 9 | CV Out | CV Value |
  | 10 | CV Out (EXP) | CV Min Val, CV Max Val |
  | 11 | CV Toggle | Dim Value, Lit Value, Type |
  | 12 | Hotkey (footswitch) | Modifier 1, Modifier 2, Modifier 3, Keystroke, Type |
  | 13 | Hotkey (Instant) | Modifier 1, Modifier 2, Modifier 3, Keystroke, Wait Time |
  | 14 | HX Preset | Preset |
  | 15 | HX Snapshot | Behavior, Press, Release (or Hold) |
  | 16 | HX Looper (footswitch) | Behavior, Press, Release (or Hold) |
  | 17 | HX Looper (Instant) | Function, Wait Time |
  | 18 | MIDI CC (Instant) | MIDI Ch, CC #, Value, Wait Time |
  | 19 | Bank/Prog (Instant) | MIDI Ch, Bank CC00, Bank CC32, Program, Wait Time |
  | 20 | MMC (Instant) | Message, Wait Time |
  | 21 | CV Out (Instant) | CV Value, Wait Time |

  (The CV commands exist in the shared code; the HX Effects has no CV output, so the unit may never offer them.)
- **Setting ranges** (0x280b03fc + 4 × kind: min, max, flag, default): MIDI Ch 0–16 (0 = Base); CC #, Value,
  Dim, Lit, Min, Max, Velocity 0–127 (Lit and Max default 127, Velocity 100); Bank CC00 / CC32 / Program 0–128
  (with an "Off": inferred 128); Note 0–127 (default 48 = C3); Note Off and Type 0–1 (latching / momentary); MMC
  Message 0–7 = Stop, Play, Forward, Rewind, Pause, Record, PunchIn, PnchOut; Ext Amp Select (footswitch) 0–5 =
  1(Tip), 1(Ring), 2(Tip), 2(Ring), 1(T+R), 2(T+R), (Instant) 0–7; CV Value 0–100; Modifier 0–4 = None, Shift,
  Alt, Ctrl, Mac/PC; Keystroke 0–99 (names at 0x280b152c, 13 bytes each: None, A..Z, 1..9, 0, Enter, Esc, …);
  HX Preset 0–129 (inferred Next, Prev, then 01A..32D); Snapshot Press / Release 0–6 (Snap 1 = 3, verified;
  inferred 0 Next, 1 Prev, 2 None from the string order); Behavior 0–1 = Prs/Rel, Prs/Hld; Looper Press / Release
  and Function 0–14 = None, Play, Stop, Ply/Stop, Rec, ODub, Rec/OD, PlyOnce, Rev, Fwd, Rev/Fwd, Half Spd, Full Spd,
  ToglSpd, Undo; Wait Time 0–20 (inferred 50 ms steps, 0–1000 ms).
- **Every command's settings are per snapshot** (2C second read, 2026-12-21): each snapshot (10 → 10 → [k]) has key
  1, a list of 12 `[source, False, [7 values]]`, source 0..13 as above (14 = unused entry); the command *type* is per
  preset (section 2 → 0). **Section 2 → 1 holds the current snapshot's values** (2C was saved on Snapshot 2 and its
  section 2 showed Snapshot 2's Instant 1 value). So a builder writes the values into all four snapshots and the
  current one into section 2. Only 12 entries per snapshot: inferred at most 12 commands per preset.
- **Confirmed from the unit's own save**: Snapshot Press / Release 0 None, 1 Next, 2 Prev, 3..6 Snap 1..4;
  Release (slot 3) is the Release or Hold snapshot; CC Toggle `[0, ch 2, CC 20, Dim 5, Lit 120, Type 1 =
  momentary, 5]` (slot 6, not shown on the unit, held the Dim value: inferred the value last sent); Instant MIDI CC
  Wait Time 5 = 250 ms (50 ms steps); Hotkey Keystroke 19 = S (None 0, A 1, …). Footswitch-list labels for
  commands: "Snapshot", "Preset", "CC Toggle" (kind 3).
- **HX Snapshot on a footswitch behaves as a toggle** (2D "CC Test", 2026-12-21, Stomp mode): the switch lights and
  dims on alternate presses; a press that dims it ran its Release setting, and every snapshot change relit the
  switches, so Press = Snap N with Release = None needed two presses. **Press = Release = Snap N switched on every
  press.** Press = None, Release = Snap N switched on letting go after a long press, or after two short presses.
  The builder's examples and defaults set Release to the Press snapshot.
  Pressing a command switch also leaves its settings on the screen (Type, Press, Release) until something else is
  selected, whatever Stomp Select is set to: Line 6's own behaviour (the unit-saved 2C did the same, and so did
  stock 3.80 firmware, checked by the user 2026-12-21). The manual doesn't mention it.
- **Unit settings that matter** (manual p. 50, Global Settings › Switches): Stomp Select (Touch / Press / Both; on
  Press, pressing a switch also opens its edit screen), Stomp Mode Switches (4 / 6), Up/Dn Switch (global 0x14),
  Swap Up/Down (global 0x75).
- **Also confirmed** (the user's choices on Snapshot 1): Behavior 0 = Prs/Rel (so Prs/Hld = 1, inferred); Modifier
  1 = Shift (the firmware's order: None, Shift, Alt, Ctrl, Mac/PC); HX Preset 0 = Next (inferred 1 Prev, then 01A..).
- **Still to confirm**: Prs/Hld = 1, HX Preset's Prev and preset numbers, the Instant Ext Amp choices (0..7).
- Freeze recovery used here: the unit restarts on the last preset, so a script waited for it on USB and overwrote
  that slot in the moments before it froze again; one more power cycle then loaded the fixed preset.
- `tools/preset_send.py` reads the unit's live state with type-6 op 22 (the loaded preset's blob, with the current
  on/off of every block): a footswitch press shows up there within a second.
