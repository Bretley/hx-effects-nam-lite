# Borrowing the Poly / Feedbacker space (design)

## The space

Tested 2026-12-23: all 676 other models, each with noise in and knobs at maximum.

| Region (DM, normal words) | Words | Written only by |
|---|---|---|
| 0xC0000..0xC07FF | 2,048 | Poly Pitch, Feedbacker |
| 0xC1CB6..0xC24B5 | 2,048 | Poly Pitch, Feedbacker (top half also Poly Chorus) |
| 0xE0000..0xE07FF | 2,048 | Poly Pitch, Feedbacker |
| 0xE0A32 (488), 0xE0DE6 (384), 0xE0CE2 (256) | 1,128 | the Poly family |

IR 1024 and 2048 Mono, run with User IR 1 loaded: clean (2026-12-23). The dual stereo IR is out of scope (not
used); it was never tested.

Do not borrow:
- 0xC24C8, which the idle loop reads;
- 0xC3B04, which isn't Poly;
- 0xC1C9E/0xC1C9F, a two-entry dispatch table into the biggest Poly function.

## The rule

The owner is decided per preset, never per block:

- the preset has a Poly-family or Feedbacker block → the space belongs to them;
- otherwise → our borrower owns it.

A preset holding both still plays. The borrower falls back to its home copy (in DDR2, slower), and nothing is ever refused. Refusing a creation would leave the ARM waiting on an object that never comes.

## Measured (2026-12-23, hb8 trim, loadhook_patch.py create + dispatcher hooks in one ring)

OWNER primitives (R8 at the creator, VISA 0x176BD4):
- **0x9c4e**: in every Poly model (Pitch, Wham, Downtune, Chorus, Poly Sustain, 12-String);
- **0x9c78**: Feedbacker.

Composites (0x6001xx) differ per model and aren't needed.

One preset load, as DSP commands (R12 = command, R7 = length):

```
c28/7 c21/2  c5/3 x5..6          one c5 per object of the old preset (count follows it: likely destroy)
c13/4 [creates] c23/3 c21/2      per block: c13, its primitives' creates, c23
...
c21/2 x3  c28/b2  c21 c28/7 c21  c28 with 178 words last (routing / knobs)
```

So the old preset's objects go (c5) before any new one is created. Nothing old runs while the new preset is built.
(Writing a preset to a slot and loading it showed the whole sequence twice.)

## Where

1. **Creation hook** (VISA 0x176BD4, R8 = primitive id, R4 = instance):
   - R8 = 0x9c4e or 0x9c78 → `owner = 1`, and keep R4 (the owner instance);
   - R8 = a borrower primitive → copy in from DDR2 if `owner == 0`.
2. **Owner created after the borrower in the same preset** (or added by a live edit): the hook sets `owner = 1` before the owner's set-up runs.
   - Set-up runs in the background, the borrower in the audio interrupt, which checks `owner` at the start of each call. So a call in progress finishes before set-up can write.
   - The next call runs from DDR2. No switch point is needed.
3. **Owner gone** (`owner = 0` again): when the owner instance is destroyed. c5's arguments aren't decoded yet; log c5's stream words next to the kept R4 to match them.
   - Until that's done, a safe fallback: clear `owner` at the first create of a load (the c13 after a c5 run), since every old object is already gone by then.
   - That fallback is wrong only for a live edit that deletes a non-Poly block from a Poly preset (c5 without a full reload). Then the borrower would copy in while Poly runs. Decode c5 before relying on the fallback.
4. **Borrower start:** `owner == 0` and not yet copied → copy in (2,048 words ≈ 5,400 cycles by core loop, less by DMA), then run fast. `owner == 1` → run from DDR2.

Unverified: that Poly clears its buffers in set-up, so the borrower's leftovers can't reach the audio. Check with markers before relying on it.

## What borrows

- The data must be safe to overwrite and rebuild on every claim: code, coefficients, weights. It must never be state carried between presets.
- Each piece is 2,048 words at most, and pieces are not contiguous: two are in Block 2, one in Block 3, plus small ones in Block 3.
- First candidate: one light amp's coefficient tables, or a NAM layer's weights, sized to one 2,048 piece. Code is possible (any block executes), but a bad copy then means a crash, not a click.

## c5 decoded (2026-12-23, payload words 0 and 1 logged at the dispatcher, Probe -> Poly -> Probe)

- c5's payload is a small pair, not an instance pointer.
  - Probe preset: (1,0x26) (0,0xa) (0x2a,1) (0x2a,2) (0x1f,1).
  - Poly Pitch preset: the same plus **(0,0x10)**, its block.
- The rebuilt Probe composite goes from (0x1f,1) to c13 (0x1f,2), so the pair looks like (class, serial).
- c13's payload for the Poly block read back stale (0x42efc366: the buffer is filled later), so a c13 → c5 match isn't proven.
- Instance addresses repeat per position: Poly 0x9c4e at 0x310EDC on both builds.
- c11 is a frequent command with a rising counter: unrelated traffic.

**Better than decoding destroys: an owner counter.** The owner's audio code runs every frame while the block exists.
- A two-instruction hook in 0x9c4e's and 0x9c78's process code stores the frame count.
- The borrower treats the space as owned while that count is under ~2 frames old, and copies in only after it goes stale.
- This holds for every kind of edit, block delete included. The creation hook still sets `owner` at once, for the first frames before the owner's first process call.

## Registry records (offline, 2026-12-23)

The records are in the image's DM init data at 0x200000 + 8·n. Each is 8 words: id, then words 1..5, which are copied to instance +31..+35, then two more.

| id | DM | w1 set-up | w4 | w5 | w6 |
|---|---|---|---|---|---|
| 0x9c78 Feedbacker | 0x200580 | 0x61530E (DDR2 VISA) | 0x615428 | ISA 0x8E9E6 | 0x32C |
| 0x9c4e Poly | 0x2005E0 | 0x61617E (DDR2 VISA) | 0x6162F1 | ISA 0x8EA2E | 0x340 |

- w5 is a six-instruction ISA→VISA thunk (`CALL 0x8cbf6; CJUMP <fn> (DB); …`) to VISA 0x179F3F (Feedbacker) and 0x17A2FF (Poly). Each thunk is the only reference to its function.
  - 0x17A2FF stores R4/R8 into the instance and calls the shared 0x176B68.
- VISA control code calls instance +31 (set-up, 0x176C63), +32, +33 and +34 indirectly. Nothing in VISA calls +35, so w5 is probably called by the ISA audio engine.
  - **Not proven yet:** neither the per-frame caller nor a PC-sample share. A wrapper this small samples near 0% either way.
- **Owner counter site:** the thunk's CJUMP (PM 0x8EA2F / 0x8E9E7). Point it at a stub that increments a counter, then jumps on to the original VISA function.
  - **PROVEN 2026-12-23** (`tools/ownercnt_patch.py`, hot patched on hb8 trim): each counter runs at 3,000/s (one per 16-sample frame) with its block loaded and 0/s without it. Probe → Poly Pitch → Feedbacker → Poly Wham → Probe changed the right counter each time.

## Open steps

1. Done: owner counters (`tools/ownercnt_patch.py`).
2. Marker check: borrower data in the space, then a live-edit add of Poly Pitch. Poly's audio must be unaffected, and the borrower must drop to DDR2.
3. Build: hook stub, owner flag, borrower copy-in; simulator check; then on the unit, Poly → borrower → Poly loads with markers.
