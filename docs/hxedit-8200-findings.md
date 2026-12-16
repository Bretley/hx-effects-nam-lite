# HX Edit "code −8200" on the taken-over blocks: findings and fix (2026-12-10)

HX Edit 3.82 for Windows wouldn't edit the blocks this firmware builds on stock models: NAM (on Regal Bass DI), Click
(on Mod/Chorus Echo), the added effects, and since `--fx-gate` the FX Loop and Return blocks. It showed "code −8200".
**Fix:** `tools/hxedit_defs_patch.py` rewrites HX Edit's model definitions to match the image on the unit. A patched
copy of HX Edit, run against the unit with image e492ae14, opened NAM, Click and FX Loop blocks without the error,
under their own names, and its knobs worked.

## 1. Which files HX Edit for Windows reads

All of them come from the `res` folder next to `HX Edit.exe`. The exe builds the path from its own location
(`GetModuleFileNameW`, then `\res`, at 0x9b4538), so a copy of the HX Edit folder reads its own `res`. That is how
this was tested without touching Program Files.

| File | Use |
|---|---|
| `HelixModelDefs.bin` | **The model definitions** (knobs, types, ranges, display types). Loaded first (0x91141f). |
| `*.models` | Only when the `.bin` fails to load: a directory scan for `models` files (0x8fe204) loaded as text. The two hold the same data (all 681 models compared equal). |
| `Helix.sym` | Per model, with Mono/Stereo spelled out: the knob order a preset stores on the unit (0x91161f). |
| `HelixControls.json` | Display types: how a value is shown (lists, dB, %, ms...). |
| `HX_ModelCatalog.bin` / `.json` | The model browser: names, knob labels. A flag picks `.bin` or `.json` (0x7c8ea2 / 0x7c8f82). Their data is identical. |

The `.bin` files are msgpack whose strings carry their NUL, with float32 numbers. `msgpack.packb(obj,
use_bin_type=False, use_single_float=True)` rebuilds both files byte for byte, so editing them is safe.

## 2. How −8200 is raised

−8200 is "Unknown communication error." (`appErrorStrings_eng.json`). It isn't a specific check. A single mapping
function (0x8fe3a0) turns a lower-level result (a HelixCore code, −1..−101, or a few transport codes) into the
app's error codes. Anything it doesn't map falls to its default case (0x8fe452), which returns −8200. About 112
device-command paths call it. The unmapped HelixCore codes include −1 unknown, −4 invalid state, −10 invalid format,
−21 object not found, −46 parameter out of range, −302 invalid model and −303 incompatible model.

So −8200 means "something underneath failed with a code the app has no message for". For these blocks, the trigger
is HX Edit's definition disagreeing with the block the unit reports. Example: the unit sends NAM's 8 knob values
(Model, Input, Bass, Mid, Treble, Presence, Ch Vol, Polarity) for `HD2_DistRegalBassDIMono`, and HX Edit expects
Regal Bass DI's 4 (Bass, Treble, Low Cut, Volume) with different types. Proof: making the definitions match removed
the error. The raw code underneath wasn't captured, because the run of the unmodified copy never got as far as
opening a NAM block. `build/hxedit-8200.gdb` logs that code if it's ever needed: it breaks on the default case and
prints the input code and caller. Run it under MinGW gdb on a copy whose exe has ASLR cleared (DllCharacteristics
0x40), so the addresses match.

## 3. What the patch changes (image e492ae14 against stock 3.80)

`plan` lists every model in the image whose knobs or name differ from stock, or that stock lacks. HX Edit's
definition is rebuilt only where its knob order (`Helix.sym`) differs in length, or a knob's type differs, by
position. That happens for 18 models: the 10 effects, NAM, Click, FX Loop 1/2/1-2 and Return 1/2/1-2. The new
definition takes the firmware's own knob names, types, ranges, defaults, labels and value lists. List knobs get new
`namlite_*` display types in `HelixControls.json` (e.g. NAM's Model 1..21, Click's Sound Click/Wood/Beep). HX Edit's
display type is kept where the knob is the same (Time, Note Sync...).

Other changes:
- **Names**: 12 models (NAM A2 Lite, Click, Bolt, Rocket!...), in the definition and the browser.
- **Mono/Stereo**: HX Edit keeps one definition for both versions of a model. Where only Mono is taken over, its
  Stereo version is turned off in HX Edit and removed from the browser, so it can't show the wrong knobs. On this
  image that affects the stereo Regal Bass DI, Mod/Chorus Echo, and the stereo versions of the 10 effects' hosts.
  The unit still has them; HX Edit no longer offers them.
- **Devices**: 22 of the Stomp's amps and preamps (Derailed Ingrid, Voltage Queen, Cartographer, Brit Trem, Agua 51,
  Placater, Cali Texas) list devices without HX Effects, so HX Effects is added. The other 240 amps, preamps and
  cabs already match HX Edit's definitions as they are.
- The `*.models` files holding a changed model are rewritten to match the `.bin` (the fallback).

Every output is read back and checked before anything is written: the `.bin`/`.json` pairs agree, each changed
model's order matches the image, and every display type exists. No Line 6 file goes into the repo: everything is
read from the install when the tool runs.

## 4. Using it

```
.venv/Scripts/python tools/hxedit_defs_patch.py plan IMAGE.hxf             # what would change, writes nothing
.venv/Scripts/python tools/hxedit_defs_patch.py portable IMAGE.hxf DEST    # patched copy of HX Edit, no admin
.venv/Scripts/python tools/hxedit_defs_patch.py install IMAGE.hxf          # admin shell: patch the install
.venv/Scripts/python tools/hxedit_defs_patch.py restore                    # admin shell: put the originals back
```

`install` first copies the originals to `res\nam-lite-backup\` with their SHA-256 (`manifest.json`). Later installs
always start from that backup, so changing to another image is just another `install`. `restore` copies them back,
checks the hashes and removes the backup. An HX Edit update replaces the files: run `install` again afterwards. Use
the image that's on the unit: the definitions follow its knobs (with an image without `--fx-gate`, the FX Loop keeps
its stock 3 knobs).

The tested copy is in `build/hxedit-patched` (its exe has ASLR cleared for gdb; a copy from `portable` doesn't). It
runs as it is.

## 5. Not covered

- Amps, preamps and cabs in HX Edit weren't tested. Their definitions already matched, and only the device lists
  were fixed. Whether HX Edit's HX Effects screen handles amp blocks at all is untested.
- DSP load: HX Edit's own `load` figures are the stock ones, not this firmware's charges, so HX Edit may refuse (or
  allow) a block where the unit does the opposite. The firmware costs are in `fw-catalog.js` if needed.
- The raw HelixCore code behind −8200 (see section 2).
