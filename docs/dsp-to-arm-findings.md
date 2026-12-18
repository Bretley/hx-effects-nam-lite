# A DSP-to-ARM path: the tuner's pitch message (2026-12-11)

Question: can a value computed on the DSP (for example a compressor's gain reduction) reach the ARM, which draws
the screen? The notes said "no DSP-to-ARM path is known". The tuner proves one exists, since its pitch detector
(`HD2Tuner`, primitive 0x271d) runs on the DSP and the ARM draws the result. This is where it shows up.

## How it was read

- Unit running the FX gate image (e492ae14), which includes the memory window. `memwin.py check`: answers, no fault.
- Script: snapshots of 0x10088000..0x10089100 (the SPI RX slots at 0x10088054, 0x10088454, 0x10088854,
  0x10088c54, 0x400 bytes apart) through `memwin.Usb` / `memwin.peek`, every 0.15-0.2 s.
- Words in these slots are 32-bit with their two 16-bit halves swapped (the SPI moves 16-bit frames): a float
  reads as `struct.unpack("<f", pack("<I", (w & 0xffff) << 16 | w >> 16))`.

## What is there

- Slots 0x10088054 and 0x10088454 carry the same message, alternately (double-buffered; frame word 0xfacef00d or
  0xf00dface at +4, a counter at +8 that steps on every message). Its header words do not change:
  `001c1800 01100380 c8x800b3 00000000 00030000 002c0002 00010000`.
- **The float at +0x2c (0x10088080) is the detected pitch as a MIDI note number, cents in the fraction.**
  Tuner screen off, guitar played (8-string, the user):
  - open A string: 44.95-45.06 (A2 = MIDI 45 = 110 Hz), harmonics read 57.0 (A3);
  - open high E: 63.98-64.03 (E4 = 64);
  - open low E: 39.98-40.02 (E2 = 40) for six seconds of sustain, steady to ±0.02;
  - silence: 13.971; idle noise earlier read 21.0, 26.0 and −1.0 (no pitch).
- The float at +0x34 stays 13.971 throughout (the silence value): probably a second tuner input that is unused.
- It runs **with the tuner screen off**: the DSP's pitch detector and this message are always on.
- Slots 0x10088854 and 0x10088c54 carry a different message (frame 0xd00fecaf / 0xfacef00d, counter, and two words
  that step together: `0800xx00` / `00b9xxxx`), not related to the playing.

## What it means

- The earlier statement "the SPI RX slots carry parameter messages and static pool entries only" was too broad: one
  slot pair carries a live DSP result, the tuner's pitch, about as often as the slots were sampled (at least ~6 a
  second; the real rate is not measured).
- A gain-reduction (or any) meter on the screen becomes plausible, but not yet possible. Still unknown:
  1. Where the DSP builds this message: whether 0x271d writes its result into a generic "send this value to the ARM"
     mechanism that any member could use, or the tuner's message is hard-wired in the DSP's SPI code.
  2. What the header words mean (a member / object index and a value slot would make it generic).
  3. Where the ARM reads +0x2c and hands it to the tuner view: that code is what a meter view would copy.
- Next step, offline: search the DSP program for the 0x271d member's output and the code that fills the SPI TX
  buffer; search the ARM firmware for the reader of these slots (the 0xfacef00d frame check) and follow the float.

## Offline, ARM side (2026-12-11, stock 3.80 Entry 0, read only)

- **The SPI link is a general packet transport, not a tuner channel.** The RX DMA buffers are set up at
  0x280e38ec (per SPI index n: 0x10088058 + n·0x800 and 0x10088858 + n·0x800, 0x400 bytes each). The receive
  handler is 0x10002ae4 in `PODPlay/shared/src/driver/SPIComm.c` (runs from internal RAM):
  - it swaps the halves of word 0, word 1 and the last word; word 0 must be 0xfacef00d (0xd00fecaf also accepted;
    0xdeadbeef = the DSP's panic frame, "Got panic indicator! PC:0x%08X");
  - word 1: bits 31..24 = sequence, 23..16 = acknowledge, 15..0 = payload length in words;
  - length 0 = an empty frame (counted, nothing queued). Otherwise the payload is swapped word by word, copied into a
    free RX packet ("No free SPI rx packet!") and queued (0x1000d628) for the messaging layer:
    `PODPlay/shared/src/messaging/MsgRouter.c`, `MsgPortManager.c`, `MsgDatagramPort.c`, `MsgStreamPort.c`
    (streams have a remote address, sequence numbers and a heartbeat).
  - The captured frames were mostly empty (length 0); the DSP's TX buffer still held its last packet, the tuner's,
    which is why the pitch is visible in the RX buffer between packets.
- On top of that the DSP client: `PODPlay/mcu/src/dsp/` dspManager, dspControlClient (+ _MsgPort), dspSlot,
  dspContext, dspMetaManager, dspMetaSymbols, dspResourceManager. dspControlClient checks value-buffer sizes
  ("IS_WORD_SIZE_ALIGNED(valueBufSz)"), so it has get-value requests, and dspManager logs
  "DSPMGR_GPIDBS E-21 paramsym=%d": parameters are addressed by DSP-side symbols.
- **Line 6 started a compressor meter and left it unfinished on this unit:** `hci_checkDynamicsModelMeter` at
  0x28107340 logs "TODO: hci_checkDynamicsModelMeter", calls 0x28114664 and 0x2811466c (both `movs r0,#0; bx lr`
  stubs), then posts event 0x402 to a callback. Its only caller is 0x28102f68 (a set-parameter path at 0x28102f1c).
- The tuner: `helix/src/app/appDspTuner.c` (0x280f9c00 ..) has no float code; it calls appDspFlow functions
  (0x280ecbec .. 0x280eccb0). The view (`src/app/fsTunerView.c`, around 0x28088400 .. 0x28089070) converts
  integers to floats (fields +0x74, +0x7c) and compares a float with two constants. Where the pitch packet is
  decoded is not found yet.

Still open: the tuner packet's message-port address and its ARM handler; on the DSP, what writes the packet.

## The request/reply protocol and the meters (2026-12-11)

- **Packets** (payload words after swapping halves): word 0 = `0x1800 << 16 | length` (0x1800 = packet type,
  length in words), word 1 = `0x0380 << 16 | 0x0110` (the two message-port addresses), word 2 = a sequence /
  flags word, word 3 = a cookie, then the body.
- **ARM → DSP** (TX buffers 0x10088854 / 0x10088c54) repeat two requests:
  `00072800 ffffffff 00020000 00000000 002c0000 ...` and `00022100 ffffffff 00110000 ...`.
- **DSP → ARM** (RX): `00000000 00000003 0002002c` then pairs `{1, float}`, `{1, float}`: the reply for id 0x2c,
  two values, i.e. the tuner's state (two tuner inputs: the played pitch and the unused second input at 13.971).
  The reply's sequence word steps while the request stays the same: the ARM subscribes once and the DSP keeps
  sending (or the ARM re-requests at a fixed rate; not yet told apart).
- **Model "states" are the DSP's outputs.** Entry 3 model record word 8 = number of states, word 12 = their table,
  7-word records `{0, 0x790e8, name, type 3, index, min, max}`. Across all 815 models:
  - `GainEvent` on **every stock compressor and gate** (25 models; range -30..0 dB on Deluxe Comp, -90..0 on the
    gates), `GainEventLow/Mid/High` on the 3-Band Comp (-42..0), and `gainReductionMeterCount` in their metadata
    (1, or 3 for the 3-Band, 0 for Autoswell);
  - `meter.send` / `meter.return` (-120..+20 dB) on the Send and Return blocks, `meter.L/R` / `meter` / `clip` on
    the App's output, `LoopState` / `UndoFlag` on the loopers, `Note` on the tuner.
- So the Helix platform already has gain-reduction metering: the DSP's compressor graphs publish a `GainEvent`
  state, and other Helix units' screens draw it. On the HX Effects the UI side is stubbed out
  (`hci_checkDynamicsModelMeter`: "TODO", stubs return 0). Whether this unit's DSP code computes and sends
  `GainEvent` when asked is not yet checked; it is the same DSP library, so it is likely.

## What a gain-reduction meter would take

1. ARM patch: subscribe to the compressor block's `GainEvent` state the way appDspTuner subscribes to `Note`
   (find the code that builds the 0x0728 request with id 0x2c and learn how the id is assigned per block), and
   receive the replies.
2. Show it: on the screen (a new or reused view, the most work), as a footswitch LED colour/brightness, or sent out
   over USB MIDI as a CC so the PC bridge can show it (the least UI work).
3. No DSP work for stock compressors and gates. A custom compressor would need its graph to publish a state too.

## The DSP client's commands (2026-12-11, continued)

- dspControlClient_MsgPort's method table is at 0x1000b774 (28 methods). Commands are built by 0x1000aa54:
  word 0 = `cmd << 24 | body words`, word 1 = target (always -1 here), then the arguments and data. A second
  helper, 0x1000ac1c, sends `cmd, -1, a, b, data` for commands 5, 6, 9 and 0x21.
- Command per method (vtable offset): +0x18 cmd 5 and +0x1c cmd 6 (both `(a, b, word-aligned buffer)`, the
  asserts "IS_WORD_SIZE_ALIGNED(valueBufSz)" at lines 0x194 / 0x1ba), +0x28 cmd 9, +0x4c cmd 0x21, +0x44 cmd 0xc,
  +0x60 cmd 0x12, +0x64 cmd 0x27, +0x68 cmd 0x13, +0x6c cmd 0x28.
- **Correction:** cmd 0x28 is a **batch of parameter writes**, not the tuner's subscription. dspManager queues
  `{handle, parameter id, value}` records (0x10009c60: count at 0x28121650, up to 0x360 records of 12 bytes at
  0x2811edd0) and 0x10009648 sends them with cmd 0x28. The TX buffer simply held the last batch.
- The earliest capture also held `05000003 ffffffff 00000000 0000002c`: cmd 5 with a = 0, b = 0x2c, the same id
  as the pitch reply. So cmd 5 (or 6) with id 0x2c is the likely tuner request; not yet confirmed.
- Still open: the RX side (where `0, 3, 0x0002002c, {1, f}, {1, f}` is parsed and handed to the tuner), and whether
  0x2c is a per-block state handle that a compressor's `GainEvent` would also get.

## A test on the unit that would settle the DSP side quickly

Capture the RX buffers (as above) with a Deluxe Comp in the preset, playing hard, tuner screen on and off. If the
DSP already sends `GainEvent` updates unasked, a second id with a value in -30..0 dB will show up in the replies; if
not, the ARM has to ask for it (cmd 5/6 with the block's state id), which is what the ARM patch would add.

## Test on the unit: compressor in the preset (2026-12-11)

300 snapshots of the RX buffers in 15 s (every 50 ms) while the user played with a compressor in the preset. Every
packet seen was the pitch reply (`0, 3, 0x0002002c, {1, note}, ...`, notes 64-81 as played). No other packet type
and no float in a gain-reduction range (-30..0 dB). So the DSP does not send `GainEvent` unasked, at least not often:
the buffer only shows the last packet before an empty frame, so a rare packet between snapshots would be missed.
A meter patch on the ARM therefore has to ask for the state itself.

## Looking for how the state number is chosen (2026-12-11, not found yet)

Ruled out as the tuner's state request:
- cmd 5 (vtable +0x18, built at 0x10009b9c and 0x1000a6d4 in dspManager) = **set one parameter now**:
  `{handle = object[4], parameter id, value}`, value types by a tag byte (tbb switch). The capture's
  `05000003, -1, 0, 0x2c` was a parameter write (handle 0, parameter 0x2c), so 0x2c there is a parameter id.
- cmd 0x28 = batched parameter writes (above).
- 0x280e98b8 / 0x280e98d4, called a dozen times by the tuner view, are the **global-parameter** get/set
  (id < 0x17e; e.g. 0x56 = tuner reference), not the pitch.
- cmd 0x21 (vtable +0x4c, 0x1000ada0) sends `{a, data}`; 0x1000addc copies an IOStream to the DSP in 0x200-byte
  chunks (a resource upload). The idle TX buffer showed `0x21000002, -1, 0x11, 0`.
- The DSP client object (`{vtable 0x1000b774, stream, x}`, set up at 0x1000b708) only writes to its stream; no
  receive parser was found in dspControlClient. Replies are read elsewhere (dspContext / dspSlot / the MsgPort
  layer); not traced.

Best next step: a capture of the **TX** buffers on the unit while the tuner screen is opened and closed. The
request the ARM sends when the tuner opens (and stops sending when it closes) is the state request; its words
give the command and how the state is named, which is faster than tracing the receive side statically.

## TX capture while opening and closing the tuner (2026-12-11)

400 snapshots in 20 s; the user held TAP to open the tuner (~3.6 s and ~17 s) and closed it (~11.4 s, ~16 s).
- **Tuner opens:** two cmd 5 writes, `{handle 0x2c, parameter 1, 440.0}` (the reference pitch, 0x43dc0000) and
  `{handle 0, parameter 0x3f, 5}` (an App parameter on handle 0).
- **Tuner closes:** cmd 5 `{handle 0, parameter 0x26 / 0x2c, 0}` and a cmd 0x28 batch of two writes on handle 0.
- In between, the idle traffic is cmd 0x21 `{0x11, ...}` and parameter batches; **no other request appears** when
  the tuner opens.
- So **0x2c is the DSP object handle of the tuner** (the same handle the ARM writes the tuner's reference pitch
  to), and the reply `0, 3, 0x0002002c, {1, note}, {1, note}` is a state report keyed by object handle:
  `count << 16 | handle`, then `{valid, value}` per state. The tuner's object reports all the time, screen open or
  not, with no subscription request.
- cmd 0x12 / 0x13 / 0x27 (vtable +0x60 / +0x68 / +0x64) take one or two 3-word records: they look like graph
  connections (endpoints), not state subscriptions.

So the ARM does not pick a state number: the DSP reports by object handle, and the ARM already knows every
block's handle (it uses it for parameter writes, object[4]). Still open: why the tuner's object reports and a
compressor's does not. Either the compressor's DSP object never publishes `GainEvent` on this unit, or publishing
is switched on per object by something not seen here (what Line 6's stub `hci_checkDynamicsModelMeter` would call;
its two callees are empty on this unit).

## Helix Floor 3.80 comparison: how state reports are switched on (2026-12-11)

Firmware: `firmware/Helix_Floor_v3.80.0_0x7d01f5efb.hxf` (user-supplied, git-ignored). The HX Stomp 3.80 has
no meter code at all (not even the TODO stub), so it is no help.

- The Floor has a whole module the HX Effects lacks: `HelixCore/HelixCoreMetering.c` (0x2814c0f8..0x2814e900,
  ~25 functions). It reads model metadata key **0xe9 (233) = gainReductionMeterCount** (and 0x45 = model type),
  then subscribes to the block's states.
- Both units have the **same DSP client** (28 methods, same order) and the **same dspSlot listener code**.
  - **Add state listener**: Floor 0x1000fc08, **HX 0x1000bac8**. It links a listener record
    `{owner, state, callback, ...}` into the slot's list (slot+0x18) and calls client method **+0x30** with
    `(handle | slotIndex << 16, stateId, ...)`.
  - Client method +0x30 (HX 0x1000b530) sends **cmd 0x0E** (`0x0e000003, -1, handle|idx<<16, state, arg`):
    the **subscribe** request.
  - Remove listener: Floor 0x1000fc7c, HX 0x1000bb4e area (calls client +0x34, unsubscribe).
  - Incoming reports are dispatched to listeners by state id at Floor 0x1000fcd4 / HX 0x1000bb60 area.
  - Floor dspManager 0x1000d6e4 = "listen to state by name": finds the state in the model's metadata, then adds
    the listener. HX equivalent: **0x1000a340** (calls 0x1000bac8), reached from the app by veneer 0x281151c0,
    app wrapper **0x280eccb0**.
- On the HX, 0x280eccb0 is called by **appDspTuner.c** (0x280fa122, the tuner's pitch subscription, done once,
  which is why no request appeared when the tuner screen opened) and **HelixCoreInternal.c** (0x2810c53e and two
  more, 0x2810c56e / 0x2810c5ba).

**Conclusion.** The HX Effects has every piece a gain-reduction meter needs on the ARM side except the caller:
the DSP model computes `GainEvent`, and the subscribe and listener code is present and used by the tuner.
A meter patch would call 0x280eccb0 for the compressor block's `GainEvent` state (as appDspTuner does for `Note`)
with a callback that forwards the value (USB MIDI CC for the bridge is the simplest display). No DSP work.
Untested: that this unit's compressor publishes `GainEvent` once subscribed.
Next step: decode appDspTuner's call at 0x280fa122 (the record at r4+0x1f0 and listener at r4+0x200) to get the
exact argument layout, then write a small test patch that subscribes to one compressor block.

## Decoded: how the tuner subscribes, and the meter recipe (2026-12-11)

HX appDspTuner init (0x280fa098, context struct `t` of 0x218 bytes):
1. `t+0x0c` = the tuner's DSP object (slot), `t+0x08` = DSP context.
2. **Find state**: `0x280f9b70(ctx, object, key = 7, info = t+0x1d4)`. It loops over the object's states
   (count 0x280ecc1c, get info i 0x280ecc24) until `info[+8] == key`. Floor: same function at 0x28125f08.
3. **State reference** (12 bytes at `t+0x1f0`): `{object = t+0x0c, stateId = info[+0x10], type byte = info[+0x0c]}`.
4. **Subscribe**: `0x280eccb0(ctx, listener = t+0x200 (16 bytes), &stateRef, callback = 0x280fa55d, [sp] = t)`.
   → dspManager 0x1000a340 checks the state is in the object's metadata → 0x1000bac8 links the listener into the
   slot and sends cmd 0x0E.
5. **Callback** `cb(record, arg)`: record is the listener's state record; the slot dispatcher copies the new value
   to `record+0x0c` before the call (Floor 0x1000fcd4 / HX 0x1000bb60: switch on the type byte). The tuner's
   callback takes a lock (0x281153b0), processes the value (0x280fa394), calls its client, and unlocks (0x281153b8).

**Keys the Floor's metering uses** (`HelixCoreMetering.c`, 0x2814e3a8): it reads model metadata **0xe9** (meter
count) for the block, then:
- count 1 → state key **0xe6** (`GainEvent`);
- count 3 → keys **0x3e1, 0x3df, 0x3e0** (the 3-Band Comp's three bands);
- other keys in the module: 0xf63, 0xfa1, 0xfa2 (other meters, probably level/clip), plus a table-driven set.
The record copy is the same shape as the tuner's (`{object, stateId, type}`).

**Meter patch recipe for the HX** (ARM only, no DSP change):
- For the compressor block's DSP object: `0x280f9b70(ctx, object, 0xe6, &info)`, build `{object, info.id,
  info.type}`, then `0x280eccb0(ctx, &listener, &ref, myCallback, arg)` with 16 bytes of listener storage that
  stays alive (static RAM).
- `myCallback(record, arg)`: read the value at `record+0x0c` (float dB, −30..0 on Deluxe Comp) and send it out,
  e.g. as a USB MIDI CC (0 dB → 0, −30 dB → 127), rate-limited.
- Unsubscribe (0x1000bb3x path, client +0x34) when the block or preset changes, or re-subscribe per preset load.
Still to find: where the app gets a block's DSP object (the tuner gets its own from 0x280ecbec), a safe hook
point (preset load), and a USB MIDI send function.

## The three missing pieces (2026-12-11)

**State keys on this unit** (Entry 3 state records, word 2 = key, word 4 = index): HD2_AppTuner `7` (Note, 0..72);
Deluxe Comp and every compressor `0xe6` (GainEvent, −30..0 dB); gates `0xe6` (−90..0); 3-Band Comp `0x3df`,
`0x3e0`, `0x3e1` (−42..0); FX Loop `0xf1`/`0xfd` (meters, −120..+20). Same keys as the Floor.

**1. A block's DSP object.** HelixCoreInternal's looper code shows it:
- `core` = the HelixCore context; **block table** at `core + i*0x54`, entry E at `+0x14`:
  E+0 = graph node id (−1 empty), E+4.. = filled by 0x2810c334, **E+8 = model id** (0x2f2 = none),
  E+0x18 = category byte (0x0e = looper). Number of blocks: `[r6+0xb08]` in the preset-build loop.
- **0x280f5164(core+0x349c, nodeId, &obj)**: locks the graph, finds the node (0x280f1e64), checks it is a DSP
  model node (`node[5]==1`, `node[0x28]==0x16`), returns `obj = node[0x34]`.
- **0x28107d74(core, obj, index)**: find state by index into `core+0x3460`; the looper uses indexes 1 and 2.
  For a key match use the tuner's 0x280f9b70(ctx, obj, key, &info) instead; ctx = `[core+0x34a8]` (0x28102674).
- Looper subscribe (0x2810c4b4) is the model to copy: find state → `{obj, info.id, info.type}` at core+0x3450
  → `0x280eccb0(ctx, core+0x3440, core+0x3450, callback, arg)`.

**2. Hook point.** The preset-build loop (around 0x2810d40e) walks every block: `0x280ee5e8` gets the block's
model info, `0x2810cde0(core, nodeId, E)` fills entry E, then it checks `E+0x18 == 0x0e` to remember the looper
(`core+0x5fc`). The looper's subscription runs from 0x28105830 → 0x2810c4b4 after that. A meter patch can hook
the same place: after the loop, scan the table for a model id with a GainEvent state, unsubscribe the old one,
subscribe the new one. Blocks added/removed later go through the same `str [core+0x5fc]` sites
(0x2810e0d2, 0x2810e2f6, 0x2810e5c8, 0x2810f1c4 …), which are the other hook points.

**3. Sending MIDI.** `appMidiClkSend.c` (0x280ab9a0 init) shows the pattern:
- create a channel struct: `0x280e6914(&chan, id, handler)`, register it: `0x280e6968(midiManager(), &chan)`
  (`0x280e8494` returns the manager);
- send: **`0x280e6b30(&chan, &event)`**, event = an internal struct with the type in byte 0
  (clock uses 0x13 and 0x15). It goes to both DIN and USB per the MIDI settings.
- Not decoded yet: the event layout for a **Control Change** (type byte and where channel/CC/value go). The
  Command Center CC sender (controllersModel / midiIO.c, 0x280bc100 refs) is where to read it.

## On-screen meter: the scribble-strip bar (2026-12-11)

`fsPedalEditView` (0x280a4b74, the expression-pedal edit display) draws **a label, a level bar and a value** on a
**scribble strip** with a small set of setter functions. First argument = strip index 0..5 (they return at once
for > 5); second = item index. Each strip is a 0x276-byte descriptor (base from the literal at 0x2808f68c);
item k at `strip + 0x1e0 + 8k`; a dirty mask at `strip + 0x0a` (bit per item); every setter locks (0x281155d0)
and unlocks (0x28115560) the same mutex.
- 0x2808f1e8(strip): clear the strip's layout.
- Bar item 0, as the pedal view sets it up: 0x2808f6c0(s, 0, 0xff, 0xff) (item bytes +6/+7, colour or range),
  0x2808f700(s, 0, 0x40, 0x0a) (+1/+2: 64 x 10 pixels), 0x2808f740(s, 0, 1), 0x2808f77c(s, 0, 0x5f),
  0x2808f7b8(s, 0, 0, 0), then **0x2808f678(s, 0, level)** writes the bar level (item byte +5) and marks it dirty.
  The pedal view computes `level` as float × scale → u8 (0x280a4cf6).
- Text items: 0x2808f384 / 0x2808f344 / 0x2808f308 (setup) and **0x2808f2a4(s, item, text)** (draw text).
So a gain-reduction **bar on the compressor's footswitch strip** needs no new drawing code: set up the strip
like the pedal view, then call 0x2808f678 from the GainEvent callback. The main LCD uses other views
(fsStompView, fsModelEditUI 0x2807a7dc) and was not studied for drawing primitives.

## Built: the gain-reduction meter, `tools/grmeter_patch.py` (2026-12-11)

(The patch tool itself is kept out of this repository; this section records how it works.)

Working on the unit as of v10. The tool builds `build/<base>_GRMeter10.hxf` from a local base image and checks it
(only Entry 0 differs; only the hooked call outside the new segment; an ARM emulator runs the code through ~60
cases; every archive checksum holds). Where it runs, what it reads and why each version failed are in its header;
the facts found on the way:

**Running it.** The meter hooks the strip renderer's wait (`bl 0x28115528` at 0x2808ecf0) and polls instead,
on a private 2 KB stack (the renderer's static 512-byte stack at 0x28123e5c had about 108 bytes spare). The
firmware's sleep 0x28115430 takes **microseconds** (10 us ticks; the renderer sleeps 75000 at its loop end):
v2 slept "20" and starved every task. No lookups until about 5 s of steps have passed **and** the main view is up.

**Finding the block's DSP object.** 0x280f5164 only accepts the looper's node type (record[0x28] == 0x16). The
Floor's metering reads the object straight from the node record: graph = core + 0x349c; record = graph[4] +
0x24 + node * 4; record[5] == 1 for a block; record[0x34] = its DSP object. GainEvent is state key 0xe6; the
3-Band Comp has none and reports three bands (0x3df, 0x3e0, 0x3e1) instead, so its bar shows the deepest band.

**Which strip.** Footswitch assignments live in a global object at 0x2812f8b4 (getter 0x280a64e0): for switch f
(= strip f) eight slots at +0xe0 + f * 0x1c0 + s * 0x38; slot +8 = slot number (8 = free), +9 = kind (1 = a
block's bypass, 3 = a command), +0xc = the block's table entry + 1 (core + 0x14 + i * 0x54).

**When to draw.** Strip layout bytes at descriptor + 0x10 (read live): `40 10 04 03` a footswitch block's name;
`40 00 01 03` the block selected with its knobs on the strip; `17 05 01 06` the edit page's knob view;
`40 10 04 04` command strips. The action menu keeps `40 10 04 03`, so two UI bytes decide it (read live in each
view): 0x2813047d = 1 only while the action menu is open; 0x2813046c = 1 while the main view is up, 0 in the
save and hamburger menus (the UI object at 0x28130414 is cleared there). 0x2815a274/5 looked like a candidate
and is the tap-tempo averaging state (0x280bd5ec).

**The bar.** The renderer (0x2808eeca) passes a bar item's bytes (descriptor + 0x1e1 + 8k) to the draw at
0x28099c08: +1 x, +2 y, +3 **alignment mode** (1 centred on x, 2 right edge at x, 3..8 the same with y moved up),
+4 draw style (0 clears the 4-row band then draws; 1 only ORs), +5 level (columns 0..level drawn solid, the rest
as outline), +6/+7 marker columns (0xff = none), +8 width. The setters above write +1/+2 (0x2808f700), +3
(0x2808f740), +4 (0x2808f7b8), +5 (0x2808f678, sets the dirty bit), +6/+7 (0x2808f6c0), +8 (0x2808f77c). The
strip framebuffer is 1 bit per pixel (128 x 32, page = y >> 3), so there is no colour. A bar at y 26 or more
spills into the next strip's framebuffer. v10 draws one centred bar, 100 wide at y 24: solid up to width - 1 -
reduction, the reduction as outline at the right end, 24 dB = full scale.

## The DSP's command dispatcher (2026-12-16, with nocaseguy's visa_dis.py)

Disassembled with `hx-stomp-nam-lite/tools/sharc/visa_dis.py` on the Effects firmware (76,358 VISA instructions,
72 unknown; the control code is VISA, in DDR2 at short-word 0x600000.. and in internal memory).
- Dispatcher at VISA 0x175a26: `R12 = word >> 24` (cmd), `R7 = FEXT word BY 0:24` (length); `cmd - 1 < 0x28` jumps
  through the table at **DM 0xc53f5** (40 words, cmd 1..0x28). Unused commands point at 0x175a62 (the default):
  **0x14-0x17, 0x1a-0x1f, 0x24-0x26 are free**. Pointing one at our own handler is one data word in Entry 2.
- Handlers read their header words from the message stream with 0x1758d7 (stream object 0xc64d0; buffer R12, count
  on the stack). Object handles are < 1024 (`handle >> 10 == 0`), looked up in tables at 0x12de214 / 0x12de614.
- **cmd 3** (0x175c10): 1 header word (handle); the rest of the message goes to 0x179535 for that object (a
  description the DSP parses, as seen on preset loads). Not a memory write.
- **cmd 0x18** (0x17630b): 2 header words (a, handle); calls 0x17556c / 0x175564 first, then 0x178e19 with a, the
  rest of the message, and stores the result as the handle's object: it creates an object. Not a memory write.
- So a "write N words at address A" command would be a new handler on a free command number (read A with
  0x1758d7, then read the rest straight to A), plus an ARM patch that sends it.
- **The ARM side** (`tools/dspsend_patch.py`): DSP-manager sends are serialized by the mutex at 0x28115670
  (0x100876ec lock / 0x1008770c unlock; the parameter-batch sender 0x10009648 and the other dspManager entry points
  take it). The client is 0x28115688 ({vtable 0x1000b774, port 0x28115694}); 0x1000aa54 writes a command's header
  and arguments to the port (`cmd << 24 | words`, target, args); the payload goes to the port's write method (its
  vtable 0x280e37f0, word 1: 0x280e22f4, which takes the port's own lock per call and returns the bytes taken).
  Hook: main.c's "Load DSP Root" (`bl 0x28115188` at 0x280e8998, dspManager's asset load 0x1000a5c8 with asset 0)
  -> a stub that makes that call, then sends a table of {DSP address, words} blocks with command 0x14.
  On the unit (2026-12-16, rig image c9eaade2): STATUS 1 block sent, no error; the Probe read the 104-word
  pattern back at 0xC7A00, all 104 words right.
