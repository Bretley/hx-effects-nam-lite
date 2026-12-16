# Where a new listed block fails the lookup (−21)

Read-only analysis of the stock HX Effects 3.80 file (`re/fw.py`), 2026-12-10. Nothing was built or flashed.

## Summary

`HANDOVER.md` ("Why the takeover approach") puts the boot's −21 at the 8-entry deprecated-model table at
`0x280fb8f4`. That table is only reached when a **preset** is loaded, not at boot. The boot-time −21 for a new listed
block almost certainly comes from **Table 1's name → preset-id binary search** (`0x28100d2c`). Its last index is a
constant in the code (`mov.w ip, #0x1d0`, 464). The E1–E16 experiments appended rows but didn't change that constant
or the sort's. So a new row was never sorted into range or searched, and every listed new model failed.

`tools/amps_group.py` (2026-11-16) already patches all four constants and moves Table 1. That's why the amps work
under their own identities with no stock block replaced. **On the application side, adding listed blocks is a solved
problem.** What's still untested is the DSP side for a model that doesn't exist in Entry 3 yet: an effect with new DSP
code under a new identity.

## The pieces

### 1. Boot: building the preset-id → menu-item map (`0x28109960`..`0x28109a18`)

At start-up the app walks every menu item: 15 categories (`r6`), each list (`r8`) and each item (`0x280fa884`, which
returns a 48-byte item). For an item whose `+8` word is `0xffffffff` (a single model), or whose type is `0x20`:

```
0x281099c2  ldr  r0, [r3, #4]        ; the item's model name index
0x281099c8  bl   0x28100d2c          ; name index -> preset id (Table 1 binary search)
0x281099ce  blt  0x281099f4          ; failure: log (line 0x1728) and RETURN the error -> boot fails
0x281099d4  cmp.w r3, #0x340         ; preset id must be <= 832
0x281099dc  str.w r2, [sb, r3, lsl #2]  ; map[preset id] = item   (map in RAM at 0x282ad430, 833 words)
```

So **any listed item whose name index isn't in Table 1's searchable range stops the boot** with the search's error.

### 2. Table 1's name → preset id search (`0x28100d2c`)

A binary search over 12-byte rows `{name index, preset id, 0, cost}`, with the last index hard-coded:

```
0x28100d38  mov.w ip, #0x1d0         ; last index = 464 (465 stock rows)
...
0x28100db0  mvn   r0, #0x14          ; not found: -21 (ERROR_NOT_FOUND), logged at line 0x4b5
0x28100ddc  mvn   r0, #0x14          ; not found: -21, logged at line 0x4a8
```

The table is sorted in place at start-up (`0x28100b20` → sort `0x28100a30`), also with a hard-coded last index
(`0x28100b44 mov.w r1, #0x1d0`). The name → cost search at `0x28100bcc` has the third (`0x28100bce`). The row count
routine is the fourth (`0x28100b5c movw r0, #0x1d1`).

The E1–E16 path (`patch_amp.add_model_entry0_effects`, now dead code) patched `TAB1_CNT_INSNS = (0x2808d4ca,
0x280c8032, 0x280d7046, 0x280e6aac, 0x28100b5c)`. Of those, only `0x28100b5c` is a table size. The other four are
line numbers in error calls (`docs/amps-findings.md`, Phase 3). The sort and both searches still stopped at row 464, so
appended rows were invisible. That matches every E1–E16 result:
- rows alone were fine, because nothing looks an unlisted row up at boot,
- any listed new model failed with −21, even a duplicate of the IR block.

`tools/amps_group.py` patches all four (`T1_LAST_SITES`, `T1_COUNT_SITE`) and `tools/verify_amps.py` checks them.

### 3. Preset load: the deprecated-model fallback (`0x28109624` → `0x280fa964`)

When a preset names a block by preset id (item kind byte 0, id at `+1`), the app reads `map[preset id]` (from step 1).
Only when that slot is empty does it convert preset id → name index (`0x28100e00`, the 833-entry map at
`0x282a1978`) and try the deprecated table (`0x280fa964`, 8 entries of 0x44 bytes, model name index at `+4`). If
that misses too, it returns −21. This is the path `HANDOVER.md` describes. It handles presets that name retired
models, not the boot.

The 8 entries (old → current): Vintage Digital mono/stereo → V2; `L6SPB_InfSustain` → `VIC_DelayPolySustain`;
Glitch Delay mono/stereo (`ShufflingDelay*_Victoria` → `VIC_DelayGlitch*`); Shuffling Looper mono/stereo
(`ShufflingLooper*_Victoria` → `VIC_LooperShuffling*`); `L6SPB_12String` → `VIC_PitchTwelveStringMono` (block type 1 →
0x16). Layout: `+0` type, `+4` old name index, `+8` `0xffffffff`, `+0x0c` old preset id, `+0x0e` display name,
`+0x30`/`+0x31` two bytes returned to the caller, `+0x34` a word, `+0x38` new type, `+0x3c` new name index.

## What this leaves open

A brand-new effect under its own identity would also need:
- **an Entry 3 model** (the DSP-side registry: name, parameters, graph), as E1–E16 appended, and
- **membership in the container's accept list.** `HD2_AppFxHarnessMono`'s `modelSlot` accepts 277 models. The DSP's
  slot lookup (`0x1000a048`) returns `dspManager.c:719 ERROR_NOT_FOUND (-21)` for a model not in it
  (`docs/amps-findings.md`).

The E1–E16 boots never got past the Table 1 search, so whether those two parts worked is **unknown**. A test image
would combine `amps_group`'s Table 1 handling (patched constants and a moved table), a new menu item and an Entry 3
model appended to the effect container's accept list.
