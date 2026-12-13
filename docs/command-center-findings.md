# Command Center: how instants are stored and sent (HX Effects 3.80, static reading)

Source file in the app: `commandCenterModel.c` (asserts at 0x280aebb8, 0x280afde8, 0x280b02d8).

## Slots
Fourteen command slots, named by the table at 0x280a3844: 0..5 Instant 1..6, 6..11 Footswitch 1..6, 12..13 EXP
Pedal 1..2. 14 (0xe) means "no slot" (0x280afdc2, 0x280af972, 0x280afd4c).

## The model's layout (r0 = the Command Center model)
- **+0x74 + slot**: the slot's command type, one byte per slot (14 bytes, 0x74..0x81).
- **+0x81 + 7 x slot**: the slot's command data, 7 bytes per slot (98 bytes, 0x81..0xe3), offset further by a
  per-type byte from the table at the literal 0x280af5d4 (read at 0x280af49a).
- **+0x158 + 4 x instant**: a per-instant word (data byte x 50) written while the instants are sent.
- The arrays are packed back to back, so a seventh instant has no room in place: more instants means a second,
  larger table elsewhere (as the block records were moved for twelve blocks), or extra instants kept apart.

## Sending (0x280af474, called from 0x280af5e0 on a model message)
- **Instants**: a loop over slots 0..5 (bounds: model + 0x74 .. + 0x79, 0x280af482 / 0x280af48c) reads each type,
  and dispatches on it (tbb, 20 types) to the senders: CC / PC / note style messages (0x280aebbc, 0x280aec0c,
  0x280aec64 -> 0x280e6b30), MMC (0x280aecc8), the amp switches (0x280af03c), tap / clock (0x280af1dc, 0x280af0bc)
  and so on.
- **Footswitches**: a second loop over slots 6..11 (0x280af4f0 .. 0x280af4fc) only restores latched states (type 2
  -> 0x280aef14, type 7 -> 0x280aef84).
- The instant loop's bound is two constants; a longer loop is a small patch once the data has somewhere to live.

## Not traced yet
- How a preset's Command Center (blob section 2; `.hlx` keys `commandInstant1..6`, `commandFS1..6`, ...) is parsed
  into these slots, and whether the parser takes a longer list or stops at 14.
- Whether HX Edit keeps entries it doesn't know when it saves a preset (it probably rewrites section 2 with 14).
- The Command Center screen (it would show only Instant 1..6).
