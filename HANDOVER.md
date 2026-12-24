# Handover: NAM A2 Lite on the Line 6 HX Effects

Working state as of 2026‑12‑05 (first written 2026‑11‑01). `python3 build.py nam|amps|full` builds, verifies
and prints the MD5 of one of three images, each with NAM on the mono Regal Bass DI and Click on the mono
Mod/Chorus Echo. **Since 2026‑12‑05 every flavour also always has**, with no flags: real gear names, nocaseguy's
DSP rewrites (patch list in `tools/dsp_opt/patch.json`) and the lower charges, Master Volume (Global Settings >
Ins/Outs), the MODE + FS3 shortcut to it, the Global EQ (five more Ins/Outs screens) and the capture names (NAM's
Model knob shows the IR slot's name), since 2026‑12‑07 the input gate (one more Ins/Outs screen), plus the tuner sharps:

| Mode | Contents | Pipeline | Output | MD5 |
|---|---|---|---|---|
| `nam` | NAM + Click | `build_nam_click.py --nam-host regal` | `build/HX_Effects_v3.80.0_NAM.hxf` | `25630486…` |
| `amps` | + Line 6's 111 HX Stomp amps (Distortion → Amps), 112 preamps (EQ → Preamps), 41 cabs | the above, then `build_amps.py --set all --preamps all --cabs all --base-file …` | `…_NAM_Amps.hxf` | `7a110d06…` |
| `full` | + the effects (Geiger, Commander, Corrupt, Ottobit, Doom Chug, Drum Chapel, …) | `build_all.py`, then `build_amps.py` | `…_NAM_Amps_Effects.hxf` | `5f41d2e8…` |

Then, in every mode: tuner sharps, real names, DSP rewrites, lower charges, Master Volume, the combo, the Global EQ,
the capture names (each its own checked tool, see build.py). All three rebuilt with `build.py <mode> --quick` on
2026‑12‑05 with the capture names and verified ALL OK; `full` is byte for byte the capture-names test image 4 on the
unit (played: names on the edit screen and in Pedal Edit); `nam` and `amps` are verified, not played with the names
(without them, `9288c8c6…` / `c5fc1600…`, both played 2026‑12‑05, user: "both work"). The unit runs `full`.

**Earlier state (2026‑11‑17), kept for the recovery position below:** the three builds were then NAM + Click
(`24b00640…`), + amps and preamps (`0dcbad07…`), + effects (`a27dfeda…`), without any of the above.
All three were played on the unit on 2026‑11‑17 (amps and full first without preamps, `e2162bca…` / `edd48969…`,
kept as the recovery position below; then full + preamps, `a27dfeda…`, which is what's on the unit now; the
`amps` + preamps image `0dcbad07…` is verified but was not flashed). The MD5s above are for build.py's output,
whose last step was run directly with `build_amps.py` on the existing bases; a full `build.py` run with preamps
has not been done. The amp images carry the
USB memory window (`tools/memwin.py`) for reading the unit's log. The README (rewritten 2026‑11‑17 in
0e59a43, then edited by the user on GitHub in ede738a: their own intro and voice, keep it) covers only these three builds and the install; everything else lives here and in `docs/`. The older
builders (`build_effects.py` NAM in the IR category, `build_click.py`, `build_all.py --with …`) still work and
are described below. A USB flasher installs any image without Line 6 Updater.
This note is for picking the project up in Claude Code (or anywhere) without re‑deriving anything;
the dated sections further down record how things were found.

**Recovery position (2026‑11‑17).** Git tag `three-builds-2026-11-17` (moved to commit 0585afb, with the preamps)
is the code for the current builds: nam `24b00640…`, amps `0dcbad07…` (verified, not flashed), full `a27dfeda…`
(on the unit). The earlier no-preamps images (amps `e2162bca…`, full `edd48969…`) come from commit 128daa7. A clean
`build.py` rebuild from either was not run: the images were made step by step with the same code. Copies of the three images
and the stock firmware, with `MD5SUMS` and a `README.txt` (flash and rebuild steps), are in
`~/hx-effects-images/2026-11-17/`, outside the repo (Line 6 derivatives: never commit or share). To get back: flash
the wanted copy (`echo flash | .venv/bin/python tools/flash.py flash ~/hx-effects-images/2026-11-17/<file>`), or
`git checkout three-builds-2026-11-17` (or 128daa7 for the no-preamps images) and `python build.py nam|amps|full`. Unit won't boot: hold > at power-on,
Line 6 Updater, the stock file. Back up presets and IRs in HX Edit before any new image.

## What exists

- **Repo:** `/Users/scott/hx-effects-nam-lite` → <https://github.com/scottlynn73/hx-effects-nam-lite>
  (standalone, GPL‑3.0, no Line 6 files tracked; `.gitignore` excludes `firmware/`, `build/`, `*.hxf`,
  `*.l6ia`, `.venv/`, `.DS_Store`, `usblog/`). Everything is on `main`, SSH remote, up to date with GitHub
  on 2026‑11‑17 (ede738a); the local branch `amps` is merged and can be deleted. Pushing from Claude's shell sometimes fails:
  then push from your own terminal.
- **Amps development repo:** `~/hx-effects-stomp` (local git only, no remote): where the amps were worked out
  test by test, with the plan, findings and logs (`docs/plan.md`, `docs/findings.md`). Its tools were copied here
  unchanged; `docs/amps-findings.md` is its findings file.
- **Upstream + scratch work:** `~/hx-stomp-nam-lite` (clone of
  <https://github.com/nocaseguy/hx-stomp-nam-lite> with all the edits applied by `apply_effects*.py`,
  plus the bisection scripts, `*_parts/` entry dumps, `stomp_e2.txt`/`effects_e2.txt`, `*_ddr.txt`).
  Not needed to build; useful if the offsets ever have to be re‑mapped.
- **build.py:** the three modes above (table). NAM's host is chosen by `nam_host.py`, shared by build_all.py and
  build_nam_click.py (`--nam-host`, which writes a manifest for verify_nam_click.py). `--quick` reuses a base image
  already built; `-- …` passes options to the base builder. Venv needs `numpy unicorn==2.1.4 capstone==5.0.9 pyusb
  libusb-package` (unicorn/capstone for verify_amps.py's emulation checks).
- **Base images by hand:** `cd /Users/scott/hx-effects-nam-lite && source .venv/bin/activate`, then
  `python3 build_all.py` (all‑in‑one without amps, MD5 `7b291b5f27ad8bb7c121c15528dbc5d2`; check
  it with `python3 tools/verify/verify_all.py`) or `python3 build_effects.py` (NAM only, MD5
  `aaa5186b41f8db6f7a05487355706bb1` since the 2300 cost; verify_all compares against it, so rebuild it
  after any change to NAM). Both read `firmware/HX_Effects_v3.80.0_0xd97239907.hxf` (MD5
  `7c2ebdf1bffb6bcc5f89dda97f91e40c`) and refuse anything else.
- **Flash:** HX Edit and Line 6 Updater closed, then
  `echo flash | .venv/bin/python tools/flash.py flash build/<image>.hxf` (~2 min, ends `BOOTED` /
  `BOOT FAILED`, exit 0/1). `flash.py info` is read‑only. Needs `pip install pyusb libusb-package` in
  the venv; always the `.venv` Python (system Python has no numpy). Line 6 Updater → Choose File
  still works too. `BOOTED` only means the main app answers on USB: a frozen UI passed it once, so
  after any new kind of change check the screen and footswitches as well.
- **Result on the unit (NAM‑only image):** block under **IR → Single → "NAM A2 Lite"** (takes over the
  1024‑sample IR block's identity; the 2048 IR block is intact, but the unit won't put it in a preset
  beside NAM). In the all‑in‑one image NAM is under Distortion → Mono instead (see below). The standalone build was flashed and booted on
  2026‑11‑03, with both Line 6 Updater and `flash.py`. Knobs: Model (User IR slot), Input, Bass, Mid,
  Treble, Presence, Ch Vol, Polarity. Strip title "NAM / IR_2048". Two NAM blocks + a few effects
  fit in one preset (declared DSP cost 2300 since 2026‑11‑10, was 2700). Sounds right (confirmed by ear after the EQ fixes below).
- **Recovery:** hold the **>** (right arrow) button while powering on → fail‑safe update mode → Updater
  → Choose File → stock `.hxf`. Verified against Line 6's reset‑procedures KB page.

## The port, in one screen

All device logic lives in the copied upstream tools, keyed off Entry 0's code segment load address
(`0x28000000` = HX Effects, via `select_device()` in `tools/patch_amp.py`; `NAM_DEVICE=effects` env for
the kernel):

| Piece | HX Stomp (upstream) | HX Effects (ours) |
|---|---|---|
| Entry 2: Blob 0 buffer size word | split across `w[37192..37193]`, `0x77aac` | whole word `w[37370]`, `0x76a2c` → `0x78000` |
| Entry 2: Heap 6 (start, end, clear) | `w[41966, 41971, 41975]`, `0x293eac..0x2ab243` | `w[42147, 42152, 42156]`, `0x292e2c..0x2a8df6` (end exclusive) → moved to `0x30d100..0x3230ca` |
| Primitive table @ `0x200000` | 282 records | 281 (no `0x2aab`); resolved by ID at build time; `0x9c75` @ `0x200588` |
| Hook record template | hardcoded fn addrs | copied from primitive `0x822`'s record (fns shifted −0x39) |
| Kernel PM home | `0xc4ef8` (Block 2 tail) | same (Block 2 layout identical) |
| Kernel IR store | `IR_FLAG 0x2ab56e`, `IR_TOP 0x2abded` | `0x2a912c`, `0x2a99ab` |
| Kernel working memory | host‑allocated SDRAM via instance struct (`--sdram-words 0x5000`) | **fixed DDR2** `0x294400 + 0x5000 × P_SLOT` (region freed by the Heap 6 move); `--sdram-words 0`; asm swap in `nam_multi.py::_kernel_src()` |
| Host graph | Clarity amp composite `0x6001a9` (3 members) | **IR block** composite `0x6000e9` (8 members), member 1 (`0x271c` convolution) → `0x9c75` |
| Other members' inits | n/a | copied from the IR blob, with overrides: member 3 pid 2 = 19.9 (low cut off), member 4 pid 2 = 20100 (high cut off), member 5 pid 1 = −120 dB (dry off), pid 2 = 0 dB (wet) |
| Entry 3 | new model appended | new model appended, then its descriptor fields (0,1,6,7,10,11,13) copied over `HD2_ImpulseResponse1024Mono`'s |
| Entry 0 | tables relocated, new rows, new folder | **nothing relocated**: 1024 IR's Table 1 cost, Table 2 counts/short name, browser item name, and the "Impulse Response" title string, all in place |

Entry 0 map (HX Effects 3.80.0, segment at `0x28000000`): Table 1 (12‑byte rows) `0x28101084` ×465,
base ptrs at `0x28100b1c/b58/b70/c64/df0`, the two "end" ptrs `0x28100b54/b80` also point at a 7‑entry
harness table at `0x28102650`; count getter `movw #465` at `0x28100b5c` (the other four `movw #465` are
`sq.c` line numbers, not counts). Table 2 (44‑byte rows, sorted by name idx) `0x280bd8fc` ×777, ptr
`0x280bd8f8`, counts `movw #777` at `0x2807b2be/0x280bd85c/0x280ed796`. Browser lists: ptrs `0x281001fc`
(we used `0x2810021c` = Distortion onward), counts `+0xf0`, 13 categories × 4, IR = cat 9 (our index),
subfolder counts `0x281003dc`/`0x281003e4`, names `0x28100074`/`0x281004e8`. `btype` per item is a block‑type enum
(IR = 0x13/0x14/0x15), not a category.

## The all‑in‑one image now (2026‑11‑11)

`python3 build_all.py` with no options:

| Block | Browser | Replaces | Kernel | On the unit |
|---|---|---|---|---|
| NAM A2 Lite | Distortion → Mono | mono Regal Bass DI | Block 2 tail + Block 3, 2 slots, primitive 0x9c75 | works; Model = User IR slots 1..21 |
| Click | Delay → Mono | mono Mod/Chorus Echo | Block 3 top, 0x0128 | works |
| Geiger | Distortion → Mono | mono Megaphone | Block 3, 0x012e, curves in Blob 0 | works |
| Commander | Distortion → Mono | mono Xenomorph Fuzz | Block 3, shared kernel with Corrupt, 0x0100 | works |
| Corrupt | Distortion → Legacy | Octave Fuzz | (shared), 0x0838 | works |
| Ottobit | Distortion → Mono | mono Bitcrusher | overlay, stub on 0x2392, rings in DDR2 | works |
| Doom Chug | Distortion → Mono | mono Pocket Fuzz | Block 3 resident, 0x238f, 1 slot | works; Chug knob barely audible |

Options: `--with none | commander | commander,corrupt | commander,corrupt,ottobit |
commander,corrupt,ottobit,syntax` for other sets, `--nam-host ir` for NAM on the 1024 IR (suffix
`_NamIR`, MD5 `d372b440…` with the default set), `--meter` for the cycle-meter build, `--probe` for the
memory probe, `--no-check` to skip the simulator checks. Room left: about 2 KB of Entry 2 and a few dozen
words of Block 3 (cursor 0xe7c10 against a limit of 0xe7c2f), so no further resident kernel fits.

Why NAM moved: in the IR category, the unit would not list any other IR block beside a NAM block, in
either order, though a second NAM was fine. Most likely an app rule allowing one IR block type per
preset (NAM inherited btype 0x13, the 2048 IR is 0x14); the check itself was not found. On the Regal
Bass DI NAM keeps its IR‑block audio graph and still reads captures from the User IR store with no IR
block in the preset (tested on the unit 2026‑11‑10). IR Select's `dynamicList` display exists only on IR
blocks, so Model became an ordinary list, and stock lists stop at 21 entries. The graph's cut filters
stay in, parked at 19.9 Hz and 20.1 kHz (Q 0.707), with the mix at wet 0 dB, dry off.

Known and left alone: with one NAM in each path of a split, the bottom path is much quieter (the user
called it an edge case; both slots match the reference in the simulator). Doom Chug's Chug knob does
almost nothing audible except lower the level (not investigated; its pulse decays in about 0.15 s, so at
low Rate it mostly turns the drone down between steps). A Fuzz‑on‑Chug plus Sub redesign was proposed and
shelved.

## Custom effects (on `main` since 2026-11-04)

- **Click** (preset-block metronome) **works on the unit**: `python3 build_click.py` →
  `build/HX_Effects_v3.80.0_Click.hxf`, then `tools/flash.py flash` it. It takes over the **mono
  Mod/Chorus Echo** delay (Delay > Mono > "Click"); this image has **no NAM**. Knobs: Time (the delay's
  own, ms or note value, **synced to tap tempo / global BPM**, default synced 1/4), Beats/Bar, Accent,
  Sound, Level, Subdivision; footswitch bypass works. Tempo sync = the stock delay's map nodes 0x2a/0x54
  copied into Click's map; the kernel gets the beat length in seconds.
- Code: C99 reference + tests in `effects/` (`make -C effects test`), SHARC kernel in
  `effects/metronome/sharc/` (`make -C effects sharc-check`: bit-exact against the C reference in ssim),
  image read-back check `tools/verify/verify_click.py`. Geiger: C reference + tests in `effects/geiger/`,
  SHARC kernel in `effects/geiger/sharc/` (also in `make -C effects sharc-check`; its tables come from the
  C library, which the tooling rebuilds before loading). Baseline audit: `docs/baseline-audit.md`.
- **NAM + Click + Geiger** (`python3 build_all.py --with none` → `build/HX_Effects_v3.80.0_All.hxf`, verified offline
  with `tools/verify/verify_all.py` and `build/all_manifest.json`; **works on the unit**, 2026-11-04). Geiger
  (bit crusher, 8 knobs) takes over the mono Megaphone on primitive 0x012e; NAM runs 2 slots (frees Block 3
  for Geiger: data 0xe73d0..0xe78f6, code 48-bit 0xe50a4..0xe5215); the Blob 0 buffer is 0x7a000 words so
  NAM's DDR2 slots start at 0x296400. Geiger's curve tables are 64 steps (16 x 65 words) to fit.
  The NAM simulator check needed one rig fix: a test block without a slot must not fill the simulated
  IR store (the real slots end below it, now asserted).
- Hard-won rules for any custom kernel (details in `effects/README.md`):
  1. Restore **I1–I3** on exit (NAM does via B1–B3). Leaving I1/I2 advanced froze knobs and footswitches.
  2. **DM(3) of the instance block is not ours**: non-zero whenever the block is on; never write it,
     and don't treat it as bypass. Write nothing in the instance block except your slot word (12);
     keep state in your own slots (NAM's scheme).
  3. **Don't host a non-IR effect on an IR block.** HX draws IR pages (knob 1 = IR selector). A delay
     host gets ordinary pages, and its bypass works.
  4. Knob records: floats on Clarity's records (Bass, ChVol…) reach the kernel; a chorus "Mix" record
     did not. Lists must stay short (stock max 21 entries); a 281-entry list broke page drawing.
- **NAM + Click in one image** (**works on the unit**, 2026-11-04):
  `python3 build_nam_click.py` → `build/HX_Effects_v3.80.0_NAM_Click.hxf`; check it with
  `python3 tools/verify/verify_nam_click.py` (needs the NAM-only and Click-only images built first).
  NAM as before (1024 IR, primitive 0x9c75, Block 2 tail); Click on primitive 0x0128 (zero uses in stock
  graphs) with code/data in the top of Block 3 (data 0xe7c20.., code 48-bit 0xe5390..0xe54fa; the stock
  boot stream stops at 0xe47d2 and the stacks are in Block 2). Two host graphs need a bigger Blob 0 buffer:
  0x79000 words (0x21c400..0x295400), so NAM's DDR2 slots move up to 0x295400 (`NAM_SDR_BASE`) — the
  one NAM instruction that differs from the NAM-only image.
- **Commander and Corrupt** (merged to `main` 2026-11-04; **both images work on the unit**: they boot
  and both effects sound right): `python3 build_all.py --with commander` → `build/HX_Effects_v3.80.0_All_Commander.hxf`
  (NAM + Click + Geiger + Commander on the mono Xenomorph Fuzz, primitive 0x0100) and
  `--with commander,corrupt` → `..._All_Commander_Corrupt.hxf` (+ Corrupt on Octave Fuzz, Distortion >
  Legacy, primitive 0x0838); check with `python3 tools/verify/verify_all.py build/all_commander[_corrupt]_manifest.json`.
  C references and tests in `effects/commander`, `effects/corrupt`; kernels bit-exact in ssim
  (`effects/common/kernel_rig.py` is the shared builder/rig). Memory: NAM `--far-d 17` frees ~1,600
  Block 3 words; the binding limit is now **Entry 2's 512 KiB partition** (zero-fill LDR records save
  ~5.3 KB; the five-kernel image has 812 bytes left, with Commander and Corrupt merged into one kernel,
  `effects/corrupt/sharc/commander_corrupt_kernel.asm`). Details: `docs/baseline-audit.md`.
- **The next six** (on `main` since 2026-11-11; written on a branch from 2026-11-04): Ottobit, Stutter, Syntax, Grains, Sequence and Warp each
  have a C reference, tests and a SHARC kernel checked bit for bit (`effects/README.md`, "The next six";
  `make -C effects test sharc-check`). Ottobit is in the default image. Syntax was tried (`--with ...,syntax`)
  and dropped: it locked the unit's interface on knob turns beside Geiger or Ottobit, cause unknown. Stutter,
  Grains, Sequence and Warp are not in an image: they would have to be overlays.
  The route found (`docs/baseline-audit.md`, "Finding more memory"): overlays. Their code and data travel inside
  Blob 0, and a resident stub copies the code into internal memory through the normal-word view and calls it; probe 4
  proved that copy and call on the unit. Running 48-bit code directly from DDR2 froze the unit. Swapping different code
  into one region every call also worked (probe 5). **Ottobit runs this way on the unit** (`build_all.py --with commander,corrupt,ottobit`, MD5 `0d403adc...`). `BOOTED` from flash.py only means the main app answers on USB. Each new effect still needs a stock block to replace
  (ask the user which).

## Why the takeover approach

Anything that adds a *new listed* model fails the boot self‑test (`"Boot Failure res = -21"`): the
app resolves listed items through a path ending in an 8‑entry deprecated‑model table at `0x280fb8f4`
and returns −21 when nothing matches. Bisected exhaustively (E1–E16): compaction OK, relocation OK (once
the harness‑table pointers were understood), rows alone OK, any listed new model → −21, even a pure
duplicate of the IR block, any preset id, any btype. Taking over an existing model's identity sidesteps
it entirely. Cost: HX Edit can't edit the block (code −8200, its 5‑knob definition vs our 8), and the
1024 IR block is gone.

Other failures seen on the way and their causes: −33 = Heap 6 end word off by one (exclusive vs
inclusive); silent splash hang = Table 1 walk running to the old end pointer; "boxy" = IR graph's cut
filters at their static 1 kHz; "two signals" = wet/dry sum at −3/−3 dB; "dry only" = mix pair swapped;
"no low end" = cut frequencies swapped.

## The USB flasher, in one screen

Taken from a capture of Line 6 Updater 1.28 flashing this build (`tools/usb/capture.sh` injects
`usblog.dylib` with `DYLD_INSERT_LIBRARIES`; the Updater has no hardened runtime; `decode.py` reads the
log). `flash.py replay <hxf> <log>` reproduces the Updater's traffic byte for byte. The log is in
`usblog/` (git‑ignored: it contains firmware bytes).

1. Main app (`0e41:4245`, class 0xef, device‑info name `F15Main`): update‑port handshake, cmd 01/03/02,
   close. It restarts into the NXP ROM DFU loader (`1fc9:000c`).
2. DFU 1.1: the `.hxf`'s kind‑5 region (83,472‑byte updater app) in 2048‑byte DNLOAD blocks + GETSTATUS,
   then a zero‑length DNLOAD. The unit comes back as `0e41:4245` class 0 (`F15Updater` v0.09.5a).
3. Updater app: cmd 04 per image (status), then per L6IA entry: 05 begin (id, words, entry‑header
   Fletcher pair), 06 start, 07 chunks of 4096 words (index, chunk Fletcher pair, LE data), 09 end; then
   0a finish. About 100 s, limited by the unit (~200 kB/s).
4. Boot check: the main app answers `F15Main` on its device‑info port. This does not yet tell a clean
   boot from one stopped at "Boot Failure"; look at the screen too.

Transport: 16‑byte header (u16 len‑after‑8, kind 0x28 connect / 0x18 stream, ports 0x1001→0x03ef,
u8 seq, BE u16 flags 02/04/08/10, u32 ack = peer base + bytes received), ≤496‑byte payloads, 512‑byte
window, heartbeat every 1 s (the unit times out at 4 s).

**Image 4 is always flagged (status 5).** The updater app's partition table (in the DFU app, file
offset ~0xf8dc) declares image 4's partition as 0x5000 sectors (10 MiB) and flags any image whose header
length exceeds that. Stock 3.80.0's image 4 is already 12.4 MB (the HX Stomp's too); ours is 14.3 MB.
The physical gap to image 5's header (sector 0x11005) is 0x7bfe sectors (15.5 MiB), which the build's
`E4_MAX` stays under. Not damage. One unproven assumption: nothing else uses the sectors between
stock's end and ours (not in the partition table; presets and IRs live elsewhere; nothing broken so far).

## Things that were tried and are still in the scratch tree (not in the standalone repo)

- `NAM_E0_PART`, `NAM_SKIP`, `NAM_NO_SWAP`, `NAM_NO_EXTRA`, `NAM_DUP_IR`, `NAM_REPLACE_1024`,
  `NAM_LIST_ONLY_MOVE`, `NAM_E2_PART`, `NAM_SKIP_E0`, `NAM_SDRAM`, `NAM_PID`: bisection env switches in
  `~/hx-stomp-nam-lite/tools/patch_amp.py` and `build.py`. Harmless; could be stripped.
- `add_model_entry0_effects()`: the superseded "new model + folder" Entry 0 path. Dead code now.
- `apply_effects.py` … `apply_effects4.py`: the edit scripts that turned upstream into the Effects
  version, in order. Re‑runnable on a fresh upstream clone (part 2 needs the Effects MD5 as argument;
  then the small follow‑up edits from the chat: Blob0 byte‑order assert, Heap 6 `0x3230ca`, harness
  pointers, `P_SLOT`‑based fixed SDRAM, mix/cut overrides, `strip_title`).

## 2026-11-21: tuner sharps, DSP costs, renames, setup page

- **Tuner sharps** (`tools/tuner_sharps.py`, run by `build.py` unless `--flat-tuner`; user: looks right on the unit).
  Letters are text from 12 pointers at 0x280a43c0 (now C C D D E F F G G A A B). The sign the HX Effects shows is a
  6x19 1-bit scribble-strip icon (set 10, index 11, at 0x280986d8; used only by the tuner), now a '#'. Entry 8's
  Tuner_Flat (the Stomp-style picture) is redrawn too but is not what this unit's tuner shows.
- **Per-effect overlay DSP costs** (`build_all.py` OVL_COST). Since 2026-11-29 (the streaming swap): Drum Chapel
  1000, Ottobit 600, Pure Whitey and Bethblahem 550, Greasy and Puggy 500, Doom Chug 450, from the unit's readings
  (see "Phase 1, the overlay swap"). Before: 1550/1300/1100/1000/1000/1000/900. A flat 700 let Commander + Doom
  Chug + Drum Chapel + Pure Whitey crash the unit under the old swap (2026-11-18); a flat 2300 was too strict (user).
- **Display names** (user, 2026-11-21): Geiger "Bolt, Rocket!", Commander "Garrrry Tank", Corrupt "Quality Polis",
  Ottobit "Bam Crusher". Display only: the HD2_ model names and the code's names stay, so presets keep working.
- **8 snapshots: not feasible.** snapshotModel keeps 4 fixed 0x26c-byte records with `cmp #4` loops at about a dozen
  sites; preset storage, the footswitch UI and HX Edit all assume 4.
- **Setup page** (`web/`, branch `setup-page`): a browser page that makes NAM / NAM + Amps / full from the user's
  stock file with a recipe (`tools/recipe.py make BUILD.hxf web/recipe-<mode>.bin` after every release build; the
  page checks the result's MD5), installs it over WebUSB (`web/flasher.js`, same bytes as `flash.py`) or via Updater,
  converts .nam captures (level-matched), and has a Rescue section that reflashes stock. Unit image now `06fee4c9`
  (full), flashed with flash.py. Hosted at https://scottlynn73.github.io/hx-effects-nam-lite/ (branch gh-pages; since 2026-11-23
  made by `tools/deploy_pages.sh`: web/ plus the preset builder in preset-builder/, then `git push origin gh-pages`). Install and Rescue from the page tested on the unit by the user (2026-11-21).
- **Drum data** (`grooves_data.h`, `samples_data.h`) is committed now (user: none of it is private).

## 2026-11-21: User IR slots over USB (tools/ir_upload.py, the setup page's step 4)

From two captures of HX Edit (`tools/usb/capture_hxedit.sh`: it runs HX Edit with the logger, which needs a copy of
HX Edit.app ad-hoc re-signed without the hardened runtime, `HX_EDIT=<copy>`; the logger is built universal against
HX Edit's own libusb). Same channel as flash.py (port 0x1001 -> 0x03ef); select service 2 with
`010002000100000002`; then [u16 1][u16 type][u32 n] msgpack, requests {102 id, 100 op, 101 args}, answers
{102, 103 status, 104 result}. **Old-spec msgpack only** (str16/str32 raw, no str8/bin: refused with {111: -3}).
- op 13 {101: 2}: IR list [{112 index, 109 name, 104 MD5 of the samples}].
- op 9 import {112 index, 113 sum of the samples' LE 32-bit words, 109 name, 114 1, 115 3, 123 F, 124 F, 125 0,
  110 samples (the .wav data chunk)}: answers 1 "working"; the "done" message only reaches a subscribed client, so
  the tools wait for the list to show the MD5. A wrong 113 renames the slot and keeps no samples.
- op 10 rename {112, 109}; op 15 delete {112}; op 12 info {112}; op 11 samples {112, 101: 2} (answered in a
  message of type 10240). Copy = 12 + 11 from one slot, 9 into the other (HX Edit does it that way).
- **Never ask op 11/12 for an empty slot**: the unit never answers and its USB message channel stays dead until a
  power cycle with USB unplugged (2026-11-21). Both tools check the list first.
- Tested on the unit: put/rename/copy/delete/get (Python), and the page's code (web/flasher.js) from Node with the
  `usb` package's WebUSB and from Chrome (user).

## 2026-11-27 (Part B): legacy cabs (branch `legacy-cabs`; single cabs tested on the unit, the rest pending)

**Decisions (user):** the 41 legacy single cabs (type 0x0f) the HX Stomp lists, in one "Cabs" list as EQ's fourth
(EQ: Mono, Stereo, Preamps, Cabs), with the Stomp's names. **Two cab blocks per DSP** (a cab in each path).
New-style cabs and Amp+Cab blocks: not included (no sound data in this firmware).

**Dual cabs: tried and dropped (user, 2026-11-27).** The first test image (`34d84bab`, then `84b32790` on the
Acoustic kit) also listed the 41 dual cabs (0x10) with a recount change, two weight changes and a 10-byte code cave
counting a dual as one amp + one cab, and a cab limit of 1. On the unit the single cabs listed and played, and the
duals listed, but each dual item plays one cab twice and the HX Effects has no screen to choose the second cab. The
user dropped them in favour of two singles per DSP: the dual items, the recount change, the weight changes and the
cave are gone; the stock weights stay (a dual arriving in a preset would count as both cabs).

**What's built:**
- `tools/cabs_group.py`: the cab list, the item layout (the Stomp's single items) and the one code change: the
  placement check's cab limit 0 -> 2 (0x280f22a8, `cmp r4, #0` -> `cmp r4, #2`). A single cab weighs one cab, no amp,
  no IR, and runs in a LITTLE record like an effect, so the amp limit and records are untouched.
  `tools/amps_group.plan(..., cabs=...)` appends one Table 1 row per cab after the preamps' (688 + 41 = 729 rows) and
  the 41 items after the Preamps items; EQ's list count 3 -> 4, list 11, name "Cabs".
- `build_amps.py --cabs all` (needs `--preamps all`) writes the amps image and its manifest exactly as before, then
  a second image with the cabs (`..._Cabs.hxf`, manifest `amps_all_pre_cabs_<base>_manifest.json`).
  `tools/verify_cabs.py` checks it against the amps image (only the 10 listed sites and the segment differ; rows and
  items against the Stomp's; Table 1 code emulated; the recount + placement check emulated on 4,200 cases against
  the stock and the new rules; the allocator emulated; the container, slots and DSP fit).
- `build.py amps|full` add the cabs by default (`--cabs none` to leave them out) and end "verified ALL OK" only if
  verify_amps.py and verify_cabs.py both pass. With `--cabs none` the image is byte for byte the one without the
  cab code (checked with the first version: full `06fee4c9...`, amps `13cf6c22...`).
- **Test image** (main at e729c4b's firmware, i.e. the v1.1.0 Acoustic kit, plus the cabs; build_amps + verifiers +
  tuner on that base): `build/HX_Effects_v3.80.0_NAM_Amps_Effects_Cabs2.hxf`, MD5 `930bc33e8c15530a8469bdf1c2479e9e`,
  verified ALL OK (verify_amps, verify_cabs, tuner). Flashed 2026-11-27: booted in 119 s, no HardFault.

**On the unit (84b32790, 2026-11-27):** booted, no HardFault; EQ -> Cabs lists the singles and they play.
**On the unit (930bc33e, 2026-11-27):** two cabs, one in each path of a Y split, both play (a first "path B is
silent" report was the split sitting after path A's cab; the log showed no error). A third cab is refused. Mic,
Distance, Low Cut, High Cut, Early Reflections and Level all work. A cab after an amp and after NAM both work.
Bypass works; save, switch preset and return keep the cabs. Log: no HardFault; preset saves "result 0", loads 131
and 162 ms; one `ERROR: check at ./src/app/fsStompView.c:5361` just before `hci_didClearModel 5` (a block
cleared). The same line comes before `hci_didClearModel` in a log with no cabs (2026-11-18_crash_4overlays.log),
so it is not the cabs'. **All the cab tests pass.**
The Acoustic kit (not the cabs) also passed its listening test on this image: "the acoustic kit is fine".

**Setup page (2026-11-27):** `web/recipe-full.bin` is now made from 930bc33e (`tools/recipe.py apply` on the stock
file reproduces its MD5), so NAM + Amps + Effects includes the cabs; the page's text says so (step 2 and step 6).
`recipe-amps.bin` is unchanged (no cabs): an amps image with cabs has not been tested on the unit.

**Preset builder (2026-11-27; the user tested a preset from it on the unit: "works on the unit"):** `fw-catalog.js`
regenerated from the new recipes (full: 701 models, the 41 cabs category `cab`); a **Cab** group; the Mic as a list
(`@mic`, 0..15 in the app's mic table order at 0x280f8abc: 57 Dynamic, 409, 421, 30, 20 Dynamic, 121, 160, 4038
Ribbon, 414, 84, 67, 87, 47 Cond, 112, 12, 7 Dynamic), stored after the five knobs: `{2: 6, 3: 5, 4: [..., mic]}`,
read from a preset the user saved on the unit (2A "Overlay Test 1": Soup Pro Ellipse mic 6, 1x15 Tuck n' Go mic 10).
`preset-core.js` and `tools/preset_send.py` both write it; their cab blocks are byte for byte the unit's (59 bytes
each), and `check_core.py` agrees on 400 random presets. At most two cabs per preset (the page refuses a third). The
cab footswitch LED (0xff0003 on, as the unit stored; 0x0b0000 off) looks right on the unit (user, 2026-11-27).
**Released as v1.2.0 (2026-11-27)**, with the three pages made consistent (the builder's header "HX Effects Preset
Builder", "Firmware: setup page →" and "Grooves: groove editor →" beside its recovery box) and the cabs in every
README and page list; notes in build/briefs/release-notes-v1.2.0.md.
**Not done:** the amps recipe with cabs.

## Open / next

1. ~~Verify the standalone build on the unit~~ — done 2026‑11‑03 (flashed twice, boots). Still worth a
   look: the "NAM / IR_2048" strip title.
2. ~~Add the DSP‑cost tuning note to the README~~ — done (README; `DSP_COST` lowered to the measured 2300
   on 2026‑11‑10).
3. ~~Strip the bisection switches from `tools/patch_amp.py`~~ — done 2026‑11‑03: all `NAM_*` env switches
   (except `NAM_DEVICE`) and the dead `add_model_entry0_effects()` removed; the build output is byte‑identical
   (MD5 `a27780d3ff57612ebd2484a4cc4a9f7e`). The HX Stomp `add-model` path is kept.
4. ~~Upstream issue/PR with the findings~~ — not doing (user, 2026‑11‑17).
5. ~~Edge tests~~ (Model change while playing with two blocks, every heavy effect in one preset, power cycle
   with NAM in the startup preset) — done by the user (2026‑11‑17).
6. ~~NAM's footswitch bypass~~ — checked by the user, works (2026‑11‑17).
7. ~~Model knob reaches only User IR slots 1..21~~ — fine as it is (user, 2026‑11‑17); don't pursue.
8. ~~**Doom Chug's Chug knob → Fuzz**~~ — done 2026‑11‑17, works on the unit (user: "it works"; log clean). The
   knob (sixth, word 10) is now Fuzz, default 0.3: drive = 0.6 + 23.4 Fuzz² on the voice sum into the existing
   clip (1x .. 40x), Level x (1 − 0.45 Fuzz); the thud stays at a fixed 0.4 (K_THUD). C ref + tests
   (effects/doomchug), kernel bit-exact in ssim (390,400 samples). To fit between NAM and Click the kernel's six
   4-instruction pointer steps became `MODIFY(I4, VSIZE)` / `I4 = MODIFY(I3, ST_V0)`: 350 instructions (was 368
   after the change; smaller than before it), worst 2,466 cycles a call. Full + preamps image with it:
   e549c1579fb5830a56b71d38ff2b722c (build_all.py --no-check, then build_amps --preamps all); base full image
   132df9c738fcded23204d5a70803f9db.
9. ~~More overlay effects (Stutter, Grains, Sequence, Warp)~~ — not doing (user, 2026‑11‑17). Stutter's code
   lives on as the base for item 12.
10. **User IR upload without HX Edit** (user asked 2026‑11‑13; later, user 2026‑11‑17). A `tools/ir_upload.py` that writes `.wav`
    files (and `.nam`, converting on the way) into numbered User IR slots over USB, e.g. a folder of `01 …wav`
    .. `19 …wav` into slots 1..19. Plan: capture HX Edit importing one IR with `tools/usb/usblog.dylib`
    (DYLD_INSERT_LIBRARIES, as for Line 6 Updater; HX Edit may have a hardened runtime, then another capture
    route is needed), decode it with `tools/usb/decode.py` (expected: the same 16‑byte message framing as the
    flasher, port 0x1001 -> 0x03ef, unconfirmed), then replay it as flash.py does and check the slot reads back.
11. ~~Level-match captures~~ — done 2026‑11‑13: `nam2ir.py --match [DB]` (default −18) scales the head's output
    scale (the last weight; the head is linear) so the capture plays at DB on a fixed test signal (strummed E‑A‑D
    chord, 1 s, −10 dBFS peak, times the kernel's input trim), K‑weighted per BS.1770. `tools/sharc/nam_level.py`
    runs the network in numpy (float64), checked against nam_a2.asm in ssim to 1.3e‑6 on a high-gain capture; ssim
    itself is too slow (over 50 M instructions for 0.5 s). A set of 19 user captures measured −29.1 .. −11.0 dB
    before matching. Only the output-scale word changes; the rest of the stream is identical.
12. **Pure Whitey** (the user's name, was "Mandala-style glitch block"; user wants it, 2026‑11‑17; to do, nothing built; 11 characters). Modelled on the Bananana Effects
    Mandala, a mini short-time sampler: modes Repeat, Random, Reverse, Trigger, Square Trigger, Square, Up, Down;
    Time (repeat length, random at full), Func (speed x1/x2, reverse x½/x1/x2, octave-down mix in the Square modes),
    latch/momentary (use the unit's own momentary footswitch setting), Kill Dry. No circuit to copy: built from the
    descriptions, tuned by ear. Plan: extend `effects/stutter/` (already does Repeat/Random/Reverse/Trigger, speeds,
    random length; C ref + bit-exact kernel, never in an image) with Corrupt's square tracker for the Square modes and
    a pitch sweep for Up/Down (Warp's technique), plus a Dry knob. Runs as an overlay like Ottobit (no resident room).
    To check first: DDR2 room for Stutter's 32,768-word ring (about 31K words were free above NAM's slots; recheck
    with the amps images), the overlay swap cost beside Ottobit (~19 % DSP), and which stock block to give up (ask;
    avoid tempo-sync hosts like Bleat Chop Trem, given Syntax's unexplained locks). Simulator first, then a test
    image from `build.py full`; ask before flashing.
13. **Greasy Strangler** (user wants it, 2026‑11‑17; to do, nothing built; the user's name for it). A drone that
    follows the guitar: Doom Chug's four-voice drone (root, sharp root, fifth, octave; Drift/Warble) tuned to the
    last note played, via Corrupt's pitch tracker, holding that note until a new one is detected, with a glide
    between notes and a mix with the dry guitar. No audio buffer needed. Doom Chug and Commander/Corrupt are
    resident with no room left, so it runs as an overlay like Ottobit (its own copies of the tracker and drone
    code). Needs a stock block to replace (ask) and a check that "Greasy Strangler" (16 characters) fits the
    browser name and the footswitch scribble strip, or a short form for the strip. C ref + tests + bit-exact
    kernel, then a test image from `build.py full`; ask before flashing.
14. **Drum Chapel** (the user's name; was "Drums", then "Beat It Rocket"; user wants it, 2026‑11‑17; to do, nothing built; 11 characters). A basic drum-machine block built on Click's timing
    (exact rational accumulator, tap tempo via the host delay's Time, bar and 16th-note counting): synthesised kick
    (sine with fast pitch drop + decay, Click's Rotor), snare (filtered noise burst + short tone), hi-hat (short
    high-passed noise; xorshift noise as in Doom Chug). Patterns as 16-step bit grids per voice (as Doom Chug's
    patterns), a Pattern list of up to ~20 (rock, half-time, four-on-the-floor, shuffle, motorik, ...), stock lists
    stop at 21. Knobs (8 words): Time, Pattern, Kit, Kick, Snare, Hat, Swing, Level (Kit replaces Decay/Tone: each
    kit sets its own decays and tone). Kits (user asked for several drum-machine sounds), all synthesised from one
    set of voices with a table of settings per kit, so each extra kit is data, not code:
    - **Boom** (808-style): long low sine kick with a slow pitch fall, snappy noise snare, metallic hat from six
      detuned square oscillators;
    - **Punch** (909-style): short tight kick with a fast sweep and click, brighter snare, bright noise hat;
    - **Tick** (CR-78 / old preset-box style): soft short kick, small snare, ticky high hat;
    - **Bit** (8-bit): square-wave kick and snare tone, noise at a low sample rate, crushed hat;
    - **Doom** (user: "super low tuned and fuzzed out", 2026‑11‑17): every voice tuned way down (kick sweeping
      to ~30 Hz with a long decay, snare body ~90 Hz with a thick noise tail, hat dark and low-passed), then the
      whole kit through heavy fuzz: high gain (~40x) into a hard-ish clip, level-compensated, so hits smear into
      a distorted wall. Shares the drive code with the other kits (they use little or none); the clip shape may
      reuse what item 8's Chug fuzz ends up with;
    - **Eighty** (LinnDrum-style, user asked 2026‑11‑17): the real ones play recorded drums, so this is the
      closest synthesis: kick with a body tone plus a beater click, snare with two tuned body modes (~180 and
      ~330 Hz) plus band-passed noise, crisp short hat, and a gated-reverb-style snare tail (a noise tail cut off
      sharply after ~150 ms: no buffer). Expect "80s drum machine", not samples.
    Labels on the unit stay generic (no product names). Extra code over the plain version: the six-oscillator hat,
    the per-kit drive and the sample-rate hold for Bit; the rest is table data. Separate block, Click
    unchanged: Click is resident with no room in the full build, so Drum Chapel runs as an overlay like Ottobit. Host
    must be a tempo-sync delay (ask which), copying Click's sync map nodes 0x2a/0x54. Unknown: whether enabling the
    block restarts it at beat 1 (metronome.h notes the same open question); test on the unit. C ref + tests +
    bit-exact kernel, then a test image from `build.py full`; ask before flashing.
15. **Bethblahem** (the user's name; a mega low tuned theremin; user wants it, 2026‑11‑17; to do, nothing built;
    11 characters; stock names as long as "Tweed Blues Brt" show on the scribble strip, so it should fit). Corrupt's pitch tracker drives a sine voice that glides between notes (Glide knob) with theremin
    vibrato (Vibrato depth and Rate), transposed far down: Octave knob 0 to −4 (low E at 82 Hz → ~5 Hz at −4, so
    the useful bottom is about −2 to −3, 10–20 Hz fundamentals). A pure sine that low is inaudible on most rigs, so
    a Growl knob adds harmonics (soft clip / wavefold of the sine) so the pitch is heard through a guitar cab or
    small speakers, plus a sub-octave mix and a Dry mix. Holds the last note while the tracker has nothing (as
    Greasy Strangler, item 13; the two can share tracker and hold code). No buffer; overlay like Ottobit; needs a
    stock block (ask). Watch: tracker lag on low notes; a 10 Hz sine at full level moves speaker cones hard, so
    keep a high-pass / level limit option. C ref + tests + bit-exact kernel, test image from `build.py full`;
    ask before flashing.
16. **Puggy Puncher** (the user's name; a "slot machine" glitch; user wants it, 2026‑11‑17; to do, nothing built;
    13 characters). On each step (Step knob: beat, 8th, 16th, synced via the host delay's Time like Click, with
    Click's exact timing) it rolls a random treatment for that step: clean, octave down (Corrupt-style square
    sub), bit crush / sample-rate hold (Geiger/Ottobit-style), mute, filter slam (resonant low-pass snapped shut),
    fuzz (hard clip). Knobs (8 words): Time, Step, Chance (how often a step changes from clean), a mask or Wildness
    choosing which treatments can come up, Hold (repeat the last roll for N steps), Mix, Level, and a Seed/pattern
    list so a good run can be repeated. 32-sample crossfades at step edges to avoid clicks. No buffer (unless a
    short "repeat this step" stutter is added later: then a small ring); overlay like Ottobit; host must be a
    tempo-sync delay (ask which; Drum Chapel, item 14, needs one too). C ref + tests + bit-exact kernel, test image from
    `build.py full`; ask before flashing.
17. ~~**Reclaim memory**~~ — skipped (user, 2026‑11‑17): Entry 2 has 2,096 bytes free and Block 3 a few dozen words, so a resident ~400-instruction effect (~2.5 KB of Entry 2 + ~600 Block 3 words) would need a big restructure; items 12–16 are built as overlays like Ottobit instead (two overlays in one preset cost ~28,000 cycles a swap). The MODIFY trick finds only ~3 instructions in the resident kernels (Commander/Corrupt). Original notes: Goal: room for one or
    more of the new effects to be resident instead of overlays, so two of them in one preset don't pay the
    ~28,000-cycle swap (~19 % DSP) each call. Limits today: Block 3 has ~20‑30 words spare (cursor 0xe7c10 vs
    0xe7c2f) and Entry 2's 512 KiB partition ~2 KB. Candidates: build Geiger's curve tables (1,040 words, now in
    Blob 0) and any other kernel tables at start-up from a short generator instead of storing them; share common
    routines between kernels (noise, clamp, one-pole filters, Click's timing accumulator, Corrupt's tracker, used
    by items 13, 14, 15, 16); more zero-fill LDR records; see what else in Block 3 / Entry 2 is ours and
    compressible (`docs/baseline-audit.md`, "Finding more memory"). Every change must keep the existing effects
    bit-exact in ssim and the images' behaviour unchanged (rebuild and compare against the known MD5s where the
    bytes should not move). Hidden-model scan done 2026‑11‑17: no hidden effects beyond amps, preamps, cabs,
    harness/mic internals and sub-parts, so new sounds all need our own code.
18. **Master volume** — dropped 2026‑11‑17, taken up again 2026‑12‑04 as Part E1 (branch `master-volume`), and **done**:
    in every build since 2026‑12‑05 (tools/mastervol_patch.py, with the MODE + FS3 shortcut tools/mvcombo_patch.py
    and the Global EQ tools/globaleq_settings_patch.py, which shares its records); see "2026-12-04: Part E1, Master
    Volume" and "Global EQ" below. (The notes that follow are the 2026‑11 study, kept for the addresses.) The HX Effects has
    the Stomp's App-model parameter `masterVolume` (HelixFx_App slot 46, 0..1, default 1.0), reached as **global
    parameter 157 (0x9d)**: its live record is at 0x2819eed8 (table 0x2819eda4, 44-byte records for global ids
    150..164; only 157 is used; record: model 0x1023, type 3, value at +8, slot 0x2e at +0x1c, default at +0x28).
    Setter 0x280e98d4(?, id, &{type byte, value}), getter 0x280e98b8. Three writers force it, so changing the
    Entry 3 / Entry 4 defaults alone does nothing (tested at 0.5 and 0.1: no change):
    - 0x280a6914, the HX Effects' start-up routine: 157 = 0.0 at 0x280a693c (start-up mute), then 157 = 1.0 at
      0x280a6ae8 (`mov.w r3, #0x3f800000`) when start-up is done;
    - 0x280c744c, applying the saved global DSP settings: walks ids 150..165 and gives 157 a fixed 1.0
      (`mov.w sb, #0x3f800000` at 0x280c7460) instead of the saved value; so the value IS in the saved settings.
    `tools/mastervol_test.py BASE VALUE --force` changes both constants and both defaults (VALUE must be an ARM
    immediate: 0.125, 0.25, 0.5 ...). Image 64b6d1efaedf602aca60ea35df154aa9 (full + preamps, 0.125): flashed,
    boots, no fault, live value 0.125 over the memory window; user: "Much quieter". So masterVolume reaches the
    DSP's output. Taper (linear or curved) not measured. Next: choose the control (a Global Settings item that is
    saved and restored, an expression pedal, a fixed per-build level, or a knob/footswitch combination); for a
    saved setting, the two forced writes become "use the saved value" and something must set it.
    Planned before it was dropped (an offline study, nothing built): Global Settings UI = ./src/app/fsGlobalsView.c;
    pages 0x280a3ee8 (rows 0x280a3f00, 3 knobs a row), item lists per page (Ins/Outs 0x280a3c30 = 2,3,4 | 5,0,0),
    item records: ids 0x280a3b9c, labels 0x280a3c60, ring max/min 0x280a3da4 / 0x280a3e34; hidden item 1 "Input /
    Pad" could become "Master / Vol" on Ins/Outs row 2; the value formatter 0x280a7544 handles ids <= 0x87 only;
    the setter skips the save flag for 157 (0x280e94c0); boot: 0x280a67b0 -> 0x280c744c (forced 1.0) -> 0x280a6914.

**Hosts chosen by the user (2026‑11‑17)** for items 12–16, all built as overlays (item 17 skipped), each taking
over the MONO version only: Pure Whitey → Tycoctavia Fuzz (Distortion), Greasy Strangler → Boctaver (Pitch/Synth),
Bethblahem → Twin Harmony (Pitch/Synth), Drum Chapel → Ratchet (Delay, tempo sync), Puggy Puncher → Sweep Echo
(Delay, tempo sync). Overlays share one Block 3 region sized by the largest member, so keep each new kernel no
bigger than Ottobit's (code 660, data 316 words); Pure Whitey's ring must fit the DDR2 left above NAM's slots.

## Five new overlay effects (2026‑11‑17; all five play on the unit, 2026‑11‑18)

`python3 build_all.py` now builds NAM, Click, Geiger, Commander, Corrupt and seven overlays: Ottobit, Doom Chug (an
overlay since this change, to free Block 3 for the stub) and the five below. Each has a C reference + tests and a
SHARC kernel checked bit for bit in ssim (effects/<dir>, `make -C effects test`, `<dir>/sharc/<dir>_kernel.py --check`).

| Effect | Dir | Host (mono) | Primitive | Code / data / worst cycles | Notes |
|---|---|---|---|---|---|
| Pure Whitey | purewhitey | Tycoctavia Fuzz | 0x2aac | 421 / 151 / 2,547 | Mandala-style sampler, 8 modes; 1 slot; 4,096-word ring (16-bit pairs at 24 kHz = 0.34 s) in DDR2 |
| Greasy Strangler | greasy | Boctaver | 0x2ab6 | 398 / 128 / 2,788 | Corrupt's tracker + Doom Chug's drone; holds the last note |
| Drum Chapel | drumchapel | Ratchet (tempo sync) | 0x23ac | 515 / 452 / 6,821 | Click's timing; Classic (20 patterns) + 11 converted groove families, 4 voices, 7 kits (Boom, Punch, Tick, Bit, Doom, Eighty, Acoustic: sampled kick and snare); was 451 / 398 / 6,620 before Acoustic, 409 / 296 / 5,345 before the grooves |
| Bethblahem | bethblahem | Twin Harmony | 0x0105 (0x0833 until 2026-11-29) | 399 / 80 / 3,535 | low theremin, Octave 0..-4, Growl, Sub; 6 Hz high-pass + limiter |
| Puggy Puncher | puggy | Sweep Echo (tempo sync) | 0x045e | 377 / 133 / 2,627 | slot-machine glitch per step; Seed repeats a bar |

Build changes (build_all.py): `--with` takes any set (corrupt needs commander, one effect per host); OVERLAYS lists
the overlay effects, RING_OVERLAYS those with a DDR2 ring (rings above NAM's slots, in order); with more overlays
than Ottobit the Blob 0 buffer takes all DDR2 left below DDR2_LIMIT (0x2a8df6). `sync_knob_params` gives an effect on
a tempo-synced delay Click's Time + SyncSelect1/TempoSync1 (slots 1, n+1, n+2) and build_click.click_host_blob.
`compact_blob0` removes the dead composite-table copies that patch_amp.clone_composite_in_blob0 leaves behind
(~3,150 words per added host graph; ~28,600 words with this set); it runs before each added graph when there are
more than two overlays, so older builds are byte-identical. New primitives were picked as ids in the Entry 2
primitive table that appear nowhere in stock Blob 0 (the proven ones pass the same test); 0x0104, 0x0105, 0x012c,
0x012d, 0x0130, 0x0205.. remain. verify_all.py takes the category from the host, the sync knobs, and the rings.
Risks on the unit: the compacted Blob 0 layout (passes sharc_blob0_check) and seven overlays swapping in one stub.

On the unit (2026‑11‑18): all five play; the compacted Blob 0 and seven overlays in one stub boot and run. The one
fault was that **Drum Chapel ignored its footswitch**: Ratchet's metadata says `followEnable` and `loadBypassed`
(type `special`), as the stock generators (3 Note Generator, 4 OSC Generator) and Stutter Edit/Poly Sustain have: the
unit keeps such a block running and hands the DSP its on/off state, so a drum generator kept playing. Dropping the
Entry 3 fields alone (image 15fd1c5d…) changed nothing: the ARM has its own copy, **Entry 0 Table 2 word 36** (byte
36 of the 44-byte row), 1 for exactly the 15 followEnable models and 0 for the other 762. Drum Chapel now has both
cleared (EFFECTS `meta_drop`/`meta_type`; patch_amp.add_model_entry3 `meta_drop`, takeover_entry0_effects
`follow_enable`; verify_all checks both for every effect). Image d4e82c58… (full + preamps) differs from 15fd1c5d…
in that one byte. **That did not fix it either** (on the unit, 2026‑11‑18). What did (user confirmed the footswitch
works): (1) the browser item's first byte is the **block type**, which the takeover keeps: 0x08 an ordinary delay,
0x18 Ratchet/Tesselator/Poly Sustain/Feedback Sim/Poly Pitch, 0x17 the synth generators, 0x16 loopers, 0x13..0x15
IRs; Drum Chapel's is now 0x08. (2) The app also names its special delays in code (`movw rX, #0x789` for Mono
Ratchet at 0x280bd8de, 0x280f41c0, 0x280f612c, next to Tesselator, Poly Sustain...); those three now compare with
0xffff, and the routine at 0x280bd8a4 needs both (type 8 *and* not on the list). `tools/special_delay_patch.py`
(`patch_e0`), called by build_all for EFFECTS `plain_delay`; verify_all checks both. The Entry 3 and Table 2 changes
stay (harmless, consistent). **For any future host, check its block type and whether its name index is in those
lists.**

**Drum Chapel grooves (2026‑11‑18, not yet on the unit).** A new knob **Groove** (instance word 14, display slot 2;
Pattern became a plain "1".."20" list in slot 3): 0 = Classic (the 20 patterns, bit for bit as before, the
default), 1..11 = families of longer grooves (Doublerino, Fake 1st, Proggy 13/4, Crazy 14/4, Antibeat, Free Beat,
Chaos 29/4, Dum Dum, Dam Dam, Tomapalooza, Tomathon) converted from a commercial MIDI loop pack by
`effects/drumchapel/grooves.py FOLDER` into `effects/drumchapel/grooves_data.h`. It is committed (the user lifted the never-commit rule on 2026-11-21). Without it every
Groove plays Classic and everything still builds and checks. Each groove keeps its full length and meter (up to 384
sixteenths), quantised to sixteenths; the step counter wraps at its length, and a Groove/Pattern change continues at
(step mod the new length). A fourth voice, Tom (four pitches, at the Kick knob's level, designed per kit), and an
open-hat/cymbal decay on the hat voice. The pattern data is a read-only bank in DDR2 inside Blob 0, right after
Geiger's curves (3,247 words with the pack, 320 without; manifest `overlay.grooves`), read by the kernel only when a
step falls (two words a sixteenth), never swapped into the overlay region; build_all places it before laying out the
overlay payload and assembles the kernel for its address (`drumchapel_kernel.place_bank`), verify_all checks the
words in Blob 0. Details: `effects/README.md`, "Drum Chapel". verify_all now expects each effect's own instance
words (Drum Chapel's map writes 5..11, 13 and 14). Risks for the unit test: the first overlay that reads DDR2 it
did not write (overlay DDR2 access itself is proven by Ottobit's and Pure Whitey's rings) and the first use of word
14 by an overlay host (NAM uses 15 on its own host); 9 knobs on a Ratchet host (8 before); list labels up to 11
characters ("Proggy 13/4", "Tomapalooza"); Drum Chapel's swap is 678 + 398 = 1,076 words (was 615 + 296), and its
398 data words are now the overlay region's largest (Ottobit's 316 before). Image: `build.py full --quick` ->
`build/HX_Effects_v3.80.0_NAM_Amps_Effects.hxf`, MD5 09732d36f865985d41f4ee0d818bea8d, verified ALL OK (bank at DDR2
0x294839), with the pack converted. With the footswitch fix (`plain_delay`, 14 Entry 0 bytes on top of that image):
MD5 4eb77e0466f794be9f21db06f188454f, verified ALL OK, flashed 2026‑11‑18; the user played the grooves: "sounds good".

**Drum Chapel's Acoustic kit (2026‑11‑18; image d1b14ce7 flashed, the user played it: "sounds good").** Kit 6, **Acoustic**: its kick and snare play
recorded samples, its hat, tom and open hat are synthesised (the open hat, which plays every crash/ride/china of the
grooves, is its closed hat a little open: same tone, 1.75 x the decay, 0.7 x the level; the first version's long
wash sounded bad on the renders). The samples are the user's own bounces (a kick and a snare from their Logic
folder, possibly of a commercial drum plugin), converted by `effects/drumchapel/samples.py KICK SNARE`
into `effects/drumchapel/samples_data.h`, which is committed (never-commit rule lifted 2026-11-21); without it Acoustic plays Punch's synthesised kick and snare and everything builds and checks
(verified in a scratch copy). Trim: the first hit only, from a near-zero sample just before the onset, to 5 ms before
the high band rises again, with a raised-cosine fade over the last 30 %: kick 226 ms (the bounce's next kick starts at
238 ms), snare 229 ms from its onset 25.4 ms in (a noise burst follows at 260 ms); mono, 48 kHz (fixed Kaiser sinc),
same peak, 16 bits two to a word: 10,922 words, a read-only table in Blob 0 right after the groove bank (manifest
`overlay.samples`; verify_all checks its address, T_SAMP and its words), never swapped. Blob 0 is 0x7df45 of its
0x7f000 words (4,283 free; 15,355 before). A sampled voice reads one DDR2 word a sample (two during a 64-sample
retrigger crossfade); Acoustic's DRIVE 0.25 keeps the samples clean (at most 0.2 dB off at a full-scale peak).
Kernel 515 instructions / 452 data / worst 6,821 cycles in ssim (was 451 / 398 / 6,620); the swap is 774 + 452 =
1,226 words (was 678 + 398) and the shared overlay region grew with it (the other overlays' code re-assembles at the
moved address, their data address is unchanged). Details: `effects/README.md`, "Drum Chapel". Image: `build.py full
--quick` -> `build/HX_Effects_v3.80.0_NAM_Amps_Effects.hxf`, MD5 d1b14ce704589e687c6909b1f512a26e, verified ALL OK.
Risks for the unit test: per-sample DDR2 reads from an overlay (up to four a sample: kick and snare both
crossfading, ~64 a call; ssim does not model DDR2 latency, Pure Whitey's ring is the nearest proven case), the larger
swap per call, and Acoustic's output, which can reach about 2 x Level where kick, snare and tom meet at full knobs.

## 2026-11-27: Part A, Drum Chapel's user grooves and the groove editor (branch `user-grooves`)

- **The plan, after the host probe** (branch `probe-build`: a block gets the SDRAM its graph member asks for):
  grooves are read straight from their IR slot (no SDRAM); the Acoustic kit's five voices become 8-bit mu-law at
  24 kHz in Blob 0 (user's choice after an ear test: `effects/drumchapel/formats_demo.py` renders kick, snare and a
  beat as 16-bit/48 kHz, mu-law/48 kHz and mu-law/24 kHz), decoded as they play; a user kit from slots 121-127 is
  copied into the block's own SDRAM block (next). Slot numbers: grooves 128, kit 121-127 (user, 2026-11-27).
- **User grooves: done in the reference and the kernel.** Groove 12 = User reads User IR slot 128 (format:
  `effects/README.md`, "User grooves"). `grooves.py --user FOLDER` writes the slot's .wav from MIDI loops.
- **The groove editor** (`tools/groove-editor/`, linked from the top of the setup page; on the site at
  groove-editor/ via `tools/deploy_pages.sh`): a step grid (any N/4 or N/8 meter, bars, up to 20 patterns, the
  unit's eight sounds: kick, snare, closed and open hat, four toms, with its one-hat/one-tom rules), preview with each
  kit's sounds as the reference makes them (`make -C effects kit-sounds` renders the 56 one-shots into
  `tools/groove-editor/sounds/`), your own hits for previewing, MIDI import (`groove-core.js`, byte for byte
  `grooves.py`: `tools/groove-editor/check_core.py`), .json save/open, the slot's .wav, and Send to unit (slot 128
  over WebUSB, as the setup page sends IRs). Twenty starting points in `beats.js`, written for this project and
  named for their feel (rock, metal, punk, breakbeat, a toms fill, a few odd meters): no MIDI or audio from anyone.
- **Test image** (`build.py full --quick`, kept as `build/HX_Effects_v3.80.0_NAM_Amps_Effects_UserGrooves.hxf`):
  MD5 4722479f79bbc85860c3b5cd94edba83, verified ALL OK; flashed 2026-11-27, booted, no fault. Tested on the unit
  2026-11-27: the editor's Send to unit writes slot 128 and Drum Chapel's User groove plays the patterns as sent.
- **The Acoustic kit, five sampled voices (2026-11-27).** The hits are Naked Drums by Wilkinson Audio (CC BY 4.0,
  the user's pick over Big Rusty Drums; committed with credit by the user's decision, an exception to "no third-party
  samples": README copyright notice and Thanks, samples_data.h's header). Snare 2, tom 3, the hardest hits, close mics
  mixed with overheads; lengths kick 350 / snare 400 / hat 120 / tom 500 / open hat 800 ms (user); 8-bit mu-law at
  24 kHz, 13,020 words in Blob 0; gains 1.2 (hats 0.6). Reference: 16.16 position and step per voice, interpolated,
  the tom at four steps, a 64-sample crossfade on every hit (the closed hat chokes the open hat); 239 checks pass.
  Kernel: bit for bit on 438,400 samples; the seven kits moved from the overlay data to DDR2 (T_DKIT, after the
  samples; a call copies its kit into T_KIT), a decode cache per hit. Figures: 737 instructions / 254 data words /
  worst 9,830 cycles (was 515 / 452 / 6,821): the check's own 9,000 limit fails until the user decides Drum Chapel's
  cost (by build_all's rule about 300 + words copied). The first build before the kit move did not fit (the overlay
  region's data 128 words over, before Click); the image with the move: see below.
- **Test image** (`build.py full --quick`, kept as `build/HX_Effects_v3.80.0_NAM_Amps_Effects_AcousticKit.hxf`):
  MD5 489fb38678d0ff0b1455b4c4608d5617, verified ALL OK; the overlay members' swap words, Drum Chapel 1107 code +
  254 data (was 774 + 452). Flashed 2026-11-27, booted, no HardFault; the kit played on the unit, but Nonlinear froze
  it (the bug below, fixed on main and merged in at fe995d6).
- **Release image** (`build.py full` at fe995d6, kept as `build/HX_Effects_v3.80.0_NAM_Amps_Effects_AcousticKit_Fix.hxf`):
  MD5 bda07f1eae1f58a32e889eb5ad20a8ce, verified ALL OK; flashed 2026-11-27, booted, no HardFault. The user's
  listening test (on 930bc33e, the same firmware plus the cabs, 2026-11-27): "the acoustic kit is fine".
  `web/recipe-full.bin` is made from it (`tools/recipe.py apply` reproduces the MD5). Released as v1.1.0.
- Still to do: Drum Chapel's cost (build_all's rule gives about 1,650 from 1,361 words; the image still declares 1,550), user kits, the preset
  builder's catalogue (regenerate fw-catalog.js from the new full build for Groove's User entry).
## 2026-11-27: Nonlinear froze the DSP (fixed: Drum Chapel's hook moved from 0x23ac to 0x104)

- **The bug** (in every full image with Drum Chapel, v1.0.0 included): selecting Reverb → Nonlinear, even alone in a
  preset, made the DSP panic (`SPI[0]: Got panic indicator! PC:0x00000000` / `0xFFFFFFFF`, then endless SPIComm
  errors; ARM fine, no HardFault). Logs: build/logs/*-freeze.log. Stock 3.80 plays Nonlinear.
- **Ruled out** (offline, verified): DSP memory overlap (the run-time PM heap H1 ends at 0xe3c81, 3,023 words below
  our Block 3 kernels), the moved Heap 6 (Simple Delay and Heliosphere use it and play), Nonlinear's graph, model,
  blob and primitive records (identical to stock), fixed addresses in its code. On the unit: Searchlights, Hot Springs,
  HX Room and Euclidean Delay (sharing some of its routines) play; the release without Drum Chapel plays Nonlinear.
- **The cause:** Drum Chapel hooked primitive 0x23ac. In stock, 0x23ac and 0x23ab are two modes of one routine
  (same shared function 0x60c08d); 0x23ab is used only by Nonlinear (sub-composite 0x6000c3). Replacing 0x23ac's
  record broke 0x23ab's use at run time (mechanism not traced). Only 8 unused primitives share no code with a used
  one: 0x87, 0x104, 0x105, 0x20f, 0x261a, 0x271d, 0x2aa8/0x2aaa (the last two used by the root graph; and see
  2026-11-29: model blobs use 0x20f and 0x271d, and 0x87 shares 0x271d's routine). Drum Chapel now
  uses **0x104**. Image MD5 f18a5714defd3a6c43472d753e2fffde, verified ALL OK; on the unit 2026-11-27: Nonlinear
  alone, Drum Chapel alone and both together play. web/recipe-full.bin regenerated from it (applies to that MD5).
- **Still to check:** our other hooks also share routines with stock ones (Click and Geiger with 0x102/0x127, Puggy
  with 0x216, Bethblahem with 0x832 (moved to 0x105 on 2026-11-29), Corrupt with 0x814, Ottobit with 0x23aa, Greasy with 0x225); no problem seen,
  but the stock blocks using those routines should be tried with nothing else in the preset.
## 2026-11-27: input calibration, documentation only (branch `input-calibration`)

`STOMP_DBU = 11.5` (the dBu that reaches 0 dBFS, from users' measurements of a Helix Floor and an HX Stomp) stays as
it is: measuring it on the HX Effects needs a multimeter, which the user doesn't have, so Part C was cut to
documentation (user, 2026-11-27). Line 6 publishes no maximum input level for the HX Effects. The comment in
`tools/sharc/nam_lite.py` now says the figure is unmeasured here, that it assumes Input Level = Instrument, NAM's
definition of input_level_dbu, and how to measure it later (the probe image's meter, branch `probe-build`, with
`tools/input_level.py --volts`); `web/nam2ir-core.js` points at it; the README says what Input at 5.0 means. No
value, kernel or image changed.

## 2026-11-27: Real names (`build.py --real-names`, `tools/real_names.py`)

- **What:** every block based on real gear shows that gear's name (Mandarin Rocker -> OrangeRockerverb). Off by
  default. The table (Line 6 name -> real name, 16 characters at most) follows the "Based On" column of Line 6's HX
  Stomp 3.80 Owner's Manual (amps, legacy cabs, effects), checked against it 2026-11-27; the user approved it. Two
  blocks on the same gear: the current one keeps the plain name, the other ends in B (`REPEATS`).
- **How:** only two places in Entry 0, the same ones the takeovers rename: Table 2's 16-byte name (row bytes 4..19)
  and every menu item's name (bytes 14..39). Presets store model and preset id, not names. A block is renamed only
  while its menu still shows the Line 6 name, so our takeovers (Bolt, Rocket!, NAM A2 Lite, ...) keep theirs. Menu
  names decide; Table 2's are often cut short ("Mandarin Bass 20", menu forms like "Compulsive Drv" are in `SHORT`)
  and four cab rows (1x12 Cali IV, Cali EXT, both Del Sols) carry "4x12 SoloLead EM", in Table 2 and in Entry 3's
  model data both. The check: only Entry 0's name bytes differ from the verified base; every renamed block shows its
  real name everywhere; no listed Line 6 name left; 16 characters; no two different blocks with the same name.
- `build.py --real-names` runs it last (after the tuner) and names the file `..._RealNames.hxf`. All three builds
  pass. `tools/real_names.py --js` writes `tools/preset-builder/real-names.js` (the builder's Real names box; also the
  cabs' menu names, so the builder no longer lists four cabs as "4x12 SoloLead EM").
- Setup page: a Real names box, offered only for builds in `REAL_NAMES_OK` (NAM + Amps + Effects), which needs
  `web/recipe-full-names.bin` made from the image tested on the unit.
- `build.py full --real-names` (2026-11-27): base rebuilt byte for byte as the released 930bc33e; the real-names
  image is **09cc4345bd1e68cd798824f7f4d86969**, verified ALL OK (only names differ from 930bc33e). **On the unit
  2026-11-27 (flashed with tools/flash.py): works**; a block reloaded shows its real name. Old presets keep their
  saved footswitch labels (a preset stores each label as text: 1C has "Kinky Boost", "Transistor Tape"): reload the
  block, or re-send from the preset builder with Real names ticked (it writes labels from the current names).
  `web/recipe-full-names.bin` made from it (rebuilds 09cc4345 from stock).
- **Amp and preamp footswitch LEDs** (same day): they were distortion's yellow (a guess), so a builder preset loaded
  with yellow amp LEDs and the unit's red only after a press. The unit's own: (0xff0003 on, 0x0d0001 off), read from
  1C saved on the unit with one amp on and one off; the cab's on colour is the same, its off 0x0b0000. Now in
  `preset-core.js` and `preset_send.py` LED (check_core: 400 of 400 agree). On the unit (2A test, restored after): right.
- **A preset over the limits loads empty**: two amps + two preamps showed no blocks at all. `preset_send.py build` now
  refuses more than 3 amps/preamps or 2 cabs, as the builder does. Its default footswitch labels come from Entry 3's
  displayName (Line 6's names, which real names doesn't change); pass "label" for real names.
- **Cabs in NAM + Amps** (same day): `build.py amps` (cabs by default) gives **b03dd0f9aff790d59ac09525aa903c69** and
  with `--real-names` **e41ac37bf27663e1b3e6a7b6cfe57d84**, both verified ALL OK and tested on the unit (cabs in both
  paths, knobs, Mic, third cab refused, bypass, save/recall; plain: NAM plays). `web/recipe-amps.bin` (replacing the
  pre-cab one) and `web/recipe-amps-names.bin` made from them; the setup page offers Real names for NAM + Amps too;
  `fw-catalog.js` regenerated (amps 701 models).

## 2026-11-26: the host probe (branch `probe-build`; for Part A step 0 and Part C's meter)

One diagnostic image answers two questions: how much SDRAM the host gives a block, and the input's level for the NAM
calibration. `python3 build.py full -- --hostprobe` → `build/HX_Effects_v3.80.0_NAM_Amps_Effects_HostProbe.hxf`: the
full image with **Probe** in Drum Chapel's place (same host, the mono Ratchet: Delay → Mono → "Probe"; Drum Chapel
is absent from this image). Its kernel (`effects/hostprobe`: C reference, tests, SHARC kernel bit for bit in ssim)
reports as a data burst on its audio output, decoded by `tools/input_level.py` from a recording of the pedal's output:
memwin reads the ARM's memory, not the DSP's, and no DSP-to-ARM path is known.

- **Found offline first.** Every custom effect's graph is a copy of the 2048 IR block's graph with our primitive in
  member 1, and that member asked for 0 SDRAM words: our hosts lend only their name, menu place and knobs. Stock
  Ratchet's own graph asks for none either (its delay member, 0x9c64, has word 19 = 1, as every stock delay line
  has; delay lines get their memory some other way, not studied). Stock models do ask for SDRAM through member word
  15: 118 of 812, up to 191,488 words (Dynamic Bloom), and the mono effect harness's placeholder reserves 0x60400
  words (394,240) a block slot. So the probe's member asks for 0x10000 words (65,536: a stock delay's order of size,
  Heliosphere Mono asks 66,560).
- **The frame** (`hostprobe.h`), every 3.02 s: 200 ms of a 6 kHz pilot, 34 words at 2.5 ms a bit (2 kHz a 0, 4 kHz
  a 1), 100 ms of silence. Words: the call-list entry (DM(0..3, I3)), the instance struct (DM(0..15, DM(2, I3))),
  an SDRAM memory test (only when words 6/7 give a block of the size asked for: it writes the block's first and last
  word and checks them at every frame), the input meter's last one-second window (peak, sum of squares, sum), counts
  and a checksum. Mode Report sends the burst instead of the input; Pass sends the input. Level sets the burst's peak.
- **Checks:** `make -C effects test` (23 checks), `hostprobe_kernel.py --check` (377 instructions, 180 data words,
  worst 987 cycles a call; with a block and without; three whole frames), `tools/input_level.py selftest` (the
  reference's output through gain, noise, hum, DC, 44.1 kHz and a 40 ppm clock offset: every frame decoded, levels
  within 0.01 dB). `kernel_rig` and the stub's check gained two opt-in hooks (a fixed host call-list entry, and a
  reference setup with the host's words); the other kernels' checks are unchanged.
- **Images:** the regular `build.py full` on this branch is byte-identical to the one on the unit (06fee4c9…). The
  probe image is `a8a0311e65a519709e4e544c5248b06c`, verified ALL OK (verify_all checks the member's 0x10000 request),
  not yet flashed. Drum Chapel's knob words land on the Probe's in presets that hold it (Pattern → Mode, Level →
  Level), so such a preset plays the burst or the guitar. Afterwards reflash 06fee4c9.
- **On the unit (2026-11-27): the host gives a block the SDRAM its member asks for.** Flashed a8a0311e (booted, no
  fault); Probe alone in a preset, recorded as a phone voice memo near the amp; four frames decoded, all checksums
  good. Instance struct (DM(2, I3)): `0x96e59 0x96eea 0x96e59 | 0xe1aa5 0xe1ab2 0xe1aa5 | 0x328c00 0x338c00 0x328c00
  | 0x9b786 ×3 | 0xb2a08 ×3 | 0x30ff8a`: triples of (start, end, start) per arena, DM (0x91 words, as asked), PM
  (0x0d), **SDRAM 0x328c00..0x338c00 = exactly 0x10000 words**, then two empty arenas. The memory test wrote the
  block's first and last word and found them unchanged at every later frame (0 mismatches). Call-list entry
  `0x294362 0x1 0x30fe87 0xe510b`. The input meter read the unplugged input's noise, about −96 dBFS peak.
  So Drum Chapel can have its own SDRAM block: up to what the effect harness reserves per block slot (0x60400 words)
  less the rest of its graph's needs (the probe proved 0x10000; larger is untested). It starts uninitialised (not
  checked whether zeroed), and is per instance.
- The normal full image (06fee4c9) was flashed back the same day: booted, no fault.
- The decoder now divides each tone by its level in the recording: through a guitar speaker and a phone, 4 kHz
  arrived about 20 dB and 6 kHz about 40 dB under 2 kHz, and the first decode found no frames.

## 2026-11-28: DSP load of every block (`tools/dsp_load.py`, the Probe's Mode Load)

- **No load value reaches the ARM**: the SPI RX slots (0x10088054..0x10089054, frames 0xfacef00d / 0xd00fecaf /
  0xdeadbeef) carry parameter messages and static pool entries only. So the Probe reads the DSP's idle word itself:
  DM 0xc28c9 on the HX Effects (the Stomp's is 0xc2fd5), a float of idle percent; load = 100 - idle, about 1,509
  cycles a point (100 % ≈ 150,900 cycles a 16-sample call). Report frames (PRB3) carry it as words 30 (lowest since
  the last frame) and 32 (now).
- **Mode Load (2)**: 6 words (sync 0x9E3779B9, "PRBL", frame count, idle now, lowest idle, sum of words 1-4), 10 ms
  symbols (480 samples): 20 pilot symbols at 6 kHz, 2 kHz a 0, 4 kHz a 1, 10 of gap; 2.22 s a frame. Survives a room:
  recorded by the Mac's microphone at the guitar amp (Level 0.5; 1.0 clipped). `tools/mac_record.swift` (AVAudioEngine;
  ffmpeg's AVFoundation capture dropped 5-10 % of the buffers) writes the WAV; the decoder subtracts each tone's floor
  and, if the pilot is lost, searches for the sync word. C test 29 checks; kernel 426 instructions, worst 1,030 cycles.
- **Calibration**: Probe alone 16.1 %; one NAM A2 Lite +27.5 %, two +27.5 % each (nocaseguy: 27-29 % a NAM on the Stomp).
- **The sweep** (`dsp_load.py sweep 3D --seconds 12`; `--start N`, `--only M1,M2` to resume or redo): each model alone
  before the Probe in 3D (backed up and put back), the base re-measured every 25. 679 of 682 models; Killer Z, Bronze
  Master and 3 OSC Synth gave no frames twice. Loopers, send/returns and IR blocks are skipped. Results:
  build/dsp_load/sweep.jsonl and dsp_load.csv (not in git). **Input unplugged**: signal-dependent work isn't exercised.
- **Findings**: stock blocks use about 0.70 x their Table 1 charge (+0.4 %, r = 0.91), so a preset charged 100 % runs at
  about 86 %. Most over-charged: Feedbacker 5 % vs 29 %, the Poly pitch family 28-32 % vs 48-53 %, 80A Flanger 7 vs 23,
  Tone Sovereign stereo 20 vs 38, Grammatico LG / Fullerton 21-23 vs 37-39 (retest the pitch and feedback ones with a
  signal). Under-charged: stock Industrial Fuzz 42 % mono / 49 % stereo vs 13 / 23. NAM A2 Lite 27.5 vs 30.7 (fair).
- **Overlays read 35-44 %, but that is the swap**: the Probe is an overlay too, so each overlay beside it swaps twice a
  call (~28,000 cycles a swap, as noted in item 17). Alone they use ~3-4 % (the meter: Ottobit 4,100-6,100 cycles) vs
  OVL_COST's 12-17 %; two overlays in one preset pay ~33 % for swapping. A cheaper swap is the biggest single target.
  Measuring an overlay alone needs a resident probe.
- Afterwards the Real Names full build (09cc4345) was flashed back: booted.

## 2026-11-29: the measuring rig, Phase 0 (branch `dsp-rig`; plan: docs/dsp-optimisation-plan.md)

- **Image**: `python build.py full -- --dsprig` -> `..._DspRig.hxf` (29e4aa20, verified ALL OK). The Probe kernel is
  resident in Geiger's place (Distortion > Mono > "Probe", `HD2_DistMegaphoneMono`; Geiger is left out), so it causes
  no overlay swap. New Mode 3 Noise: xorshift32 white noise at Level, input ignored (C test and kernel check cover it).
  Each test preset is Probe (Noise 0.25) -> block -> Probe (Load). `verify_all` reads the manifest's `first` kernel.
- **dsp_load.py**: `--corners` (silent, noise, all max, all min, two seeded random sets from Entry 3's knob list);
  `--silent`; preset_send calls retried (a garbled USB answer, "unexpected notification service answer", came about
  once an hour and once left 3D unrestored before the retry); both decoders run and a frame failing its checksum has
  up to 3 of its 10 least certain bits mended (4 frames of 9 -> 8 in the same recording); frame 1's "lowest" is
  ignored (it covers the preset loading, ~85 %, and was most of the first sweep's "peak").
- **Calibration**: base (two Probes) 18.6-18.7 % all night (the second block adds ~2.6 %, noise or not); one NAM
  +27.5 %, two +27.5 % each, as before.
- **Noise sweep** (`build/dsp_load/sweep-noise.jsonl`, 679 of 682): with a signal, Feedbacker 5 -> 21 %, the Poly
  family ~30 -> 35-38 %; everything else as unplugged (median change 0.0). Steady peaks sit 0.15 points over the mean.
- **Corners** (`sweep-corners.jsonl`, 31 models): knobs move little: Poly Sustain +2.4, 80A Flanger +2.6, Industrial
  Fuzz +1.4, Fullerton Jump +1.1, the rest under 1. NAM at "max" reads 2.5 % (a knob that bypasses it).
- **Overlays alone**: 3.9-4.6 % (Drum Chapel 8.8). **Pairs** (steady): Ottobit x2 +8.2 (no swap); Ottobit + Doom Chug
  +41.9, + Pure Whitey +45.8, Puggy + Ottobit +44.4, Doom Chug + Drum Chapel +54.0, Greasy + Bethblahem +38.7. So
  a swapping pair costs 30-45 points more than the two kernels: Phase 1 stands.
- **BUG, Industrial Fuzz**: its stock graph (mono and stereo) uses primitive 0x0833, the one Bethblahem's kernel
  takes over (stock: Industrial Fuzz is that primitive's only user; no other kernel primitive of ours has a stock
  user). So in every build with Bethblahem, part of Industrial Fuzz runs Bethblahem's kernel; the first sweep's 42/49 %
  was that overlay swapping against the old Probe. With the resident Probe it reads 9-11 / 17 %, i.e. about its
  charge (13 / 23). Fix: move Bethblahem to a primitive with no stock user, and add a verify check that no stock graph
  uses a kernel's primitive. This replaces plan Phase 2.1.
- **Still no frames**: Killer Z, Bronze Master, 3 OSC Synth, at every corner: the recording has no Probe tones at all
  (-45 dBFS at 2 kHz), so the path is muted or the DSP stops with them loaded. Needs a look at the unit's screen.

## 2026-11-29: Industrial Fuzz fixed (branch `bethblahem-prim`; plan Phase 2.1)

- **Fix**: Bethblahem's kernel now hooks primitive **0x0105** (was 0x0833). Re-checked against every model blob, not
  only Blob 0: of the 2026-11-27 list of free primitives, 0x20f is used by the wahs and 0x271d by the tuner, and 0x87
  shares its routine word with 0x271d. 0x105 and 0x261a have no user and share nothing; 0x261a is still free.
- **New verify_all check** (`stock_prim_users`): walks every Entry 3 model's Entry 4 blob, expands composites, and fails
  if any stock model's graph uses a kernel's primitive. It fails on the old DspRig manifest (naming both Industrial
  Fuzz models) and passes on the new build. It also prints, as information, a kernel primitive sharing its routine
  word with a stock one (only 0x045e, Puggy, with 0x216).
- **Image**: Real Names full build, MD5 2b798170f68873ab622614faad3614bc, verified ALL OK, flashed and booted. On the
  unit 2026-11-29: Industrial Fuzz mono and stereo sound like stock, Bethblahem plays alone and with Greasy Strangler.
- **Setup page**: web/recipe-full-names.bin is made from 2b798170 and web/recipe-full.bin from the plain full build
  of the same tree (`tools/recipe.py apply` on stock reproduces each MD5). Other builds with Bethblahem carry the bug
  until rebuilt.
- **Not pursued** (the user's call): Killer Z, Bronze Master and 3 OSC Synth giving no Probe frames.

## 2026-11-29: Phase 1, the overlay swap (branch `overlay-swap`)

- **What a swap moves** (`o_swap` in effects/common/ovl_stub_kernel.py, one word at a time through the core): the
  outgoing member's slots back to DDR2, then the incoming member's code (normal words) and all its data. Per member
  (code / data / slots): Ottobit 660/316/132, Doom Chug 525/77/45, Bethblahem 600/80/56, Puggy 567/133/58, Greasy
  597/128/104, Drum Chapel 1,107/254/170, Pure Whitey 633/151/38. Code is about 70 % of every swap.
- **Cost per word**: the five measured pairs (Phase 0) fit **29.0 cycles a word moved** through zero (each 28.6-29.2;
  free fit 27.5 a word + 2,671 a round). So the copy is the whole cost; trimming constant data saves at most ~20 %.
- **EP DMA channel 1 is free in stock**: a scan of stock Entry 2 for IOP constants in 0x1800..0x18ff finds only
  SDCTL 0x1800, DDR2CTL0-5 0x1812-0x1817, DDR2STAT0 0x181e (one init routine at 0x8c101) and DDR2STAT1 0x1840; nothing
  names DMAC0/1 or any TCB register. The same scan on our build sees NAM's DMAC0, ICEP0 and CPEP0. From the ADSP-214xx
  Hardware Reference (rev 1.1, Appendix B): DMAC1 0x180c; EIEP1 0x1830, EMEP1 0x1831, ECEP1 0x1832, IIEP1 0x1833,
  IMEP1 0x1834, ICEP1 0x1835, CPEP1 0x1836 (not 0x1828..: that guess was wrong).
- **Why 29 cycles a word** (HRM 4-147..4-153): with DDR2 read optimization on (DDR2CTL0 bit 27, the default, modifier
  1), back-to-back sequential core reads stream at about 1 DDR2 clock a word (HRM Table 4-35: core reads 495-742 MB/s
  at 400 MHz, about the same as DMA's 473-700). One instruction between two reads makes each read wait about 11 DDR2
  clocks. The old loops had three. So DMA is not needed: a copy loop whose every instruction reads DDR2 should be
  near DMA speed, about 10x the old one.
- **The new swap** (`o_rd`, `o_wr` in ovl_stub_kernel.py): a two-instruction loop, each `R = DM(I3,M3), PM(I12,M12)
  = R'` (a DDR2 read on DM and a region write on PM in the same cycle), read one ahead, odd counts copying a word
  first. Not a one-instruction loop: **anomaly 15000016** (a PM access in a single-instruction loop of more than 4 may
  be corrupted on a block conflict; the stub and the region are both in Block 3). Others checked: 15000015 (more than
  4,096 sequential DDR2 reads with optimization: ours are at most 1,107), 15000028 (needs a multiply), 15000024 (VISA
  only). The stub saves M3, I12, M12, L12 too (SV is 12 words). Both routines copy N words exactly in ssim for every
  N from 4 to 40; layout() refuses a member with fewer than 4 words to copy.
- **On the unit** (rig image d548c932, `dsp_load.py measure 3D ... --seconds 16`, 3D restored after each; log
  build/dsp_load/swap-run.log): base 18.6 %, as in Phase 0. Overlays alone (over base): Ottobit 4.1, Doom Chug 3.7,
  Bethblahem 4.5, Puggy 4.1, Greasy 3.9, Drum Chapel 7.7, Pure Whitey 4.0. Pairs (over base, then the swap's share
  over the two kernels alone): Ottobit x2 8.2 (no swap, as before); Ottobit + Doom Chug 10.9 / +3.1 (Phase 0: 41.9
  over base); + Pure Whitey 11.4 / +3.3 (45.8); Puggy + Ottobit 11.4 / +3.2 (44.4); Doom Chug + Drum Chapel 15.3 /
  +3.9 (54.0); Greasy + Bethblahem 11.1 / +2.7 (38.7). **2.63 cycles a word moved** (each 2.58-2.70; was 29.0), about
  11x faster: a swapping pair now costs 3-4 points, not 30-45. No DMA needed. The first two base readings decoded no
  frames because of room noise (tones present, background ~10 dB up); quiet room, monitor up: fine.
- **Image**: Real Names full build with the new swap, MD5 352501649db64de332e46679e7e9b982, verified ALL OK, flashed
  and booted 2026-11-29 (replaces 2b798170 on the unit). User, the same day: all working, including Garrrry Tank +
  Doom Chug + Drum Chapel + Pure Whitey (the preset that locked the DSP on 2026-11-18) and every overlay alone. So
  plan Phase 1's acceptance test passes.
- **Re-costed** (OVL_COST, build_all.py): own worst steady reading + (code + data + slots) x 2.70 cycles, x 1.15,
  up to the 50. Drum Chapel 1000, Ottobit 600, Pure Whitey 550, Bethblahem 550, Puggy 500, Greasy 500, Doom Chug 450.
  Plan Phase 1 rewritten as done (DMA, copy shrinking and two regions dropped). Real Names image with these charges:
  MD5 9fd3aa0147e4b8974c26f48a1ead1fcc, verified ALL OK, flashed and booted 2026-11-29 (on the unit). User, the same
  day: all working, including presets filled close to the new limits. Setup page: web/recipe-full-names.bin
  rebuilds 9fd3aa01, web/recipe-full.bin the plain full build of the same tree (19ef759bd8a2831984aed1c58dc457bb,
  verified ALL OK; `recipe.py apply` on stock reproduces each). fw-catalog.js regenerated: only the seven overlay
  costs changed. Not deployed yet.

## 2026-11-29: Phase 2, fairer block costs (branch `fair-costs`; analysis only so far)

- **The fit** (sweep-noise.jsonl + sweep-corners.jsonl, resident Probe, each model's worst steady reading over the
  nearest base; 415 stock models): worst = **0.700 x Line 6's charge** + 0.16 points, r = 0.968 (ratio median 0.73,
  p90 0.85). Line 6's charges track the load closely once a signal is in.
- **The rule** (plan 2.2): fair charge = worst / 0.70 (Line 6's own ratio, so a full preset keeps today's headroom),
  up to the 25 units; lower only where the charge is more than 5 points over that; never raise. Our own kernels and
  Industrial Fuzz (measured before its fix) left out.
- **Result: only 6 models qualify**: Tone Sovereign stereo 2850 -> 2200 (38.0 -> 29.3 %), 80A Flanger 1700 -> 1125
  (22.7 -> 15.0), Fullerton Nrm/Brt 2800 -> 2275 (37.3 -> 30.3), Grammatico LG Nrm 2925 -> 2425 and Brt -> 2450
  (39.0 -> 32.3/32.7). The Jump channels of both amps are fairly charged.
- **The Poly family and Feedbacker are fairly charged**: with a signal they read 35.6-38.7 % (Poly) and 21.3 %
  (Feedbacker), i.e. 51-55 % and 30.5 % by the rule, against charges of 48-53 % and 29.3 %. The first sweep's
  "over-charged" list came from the unplugged input (pitch tracking idle). So only a faster kernel (Phases 4-5)
  can give them more room.
- **Overlay charges are on a tighter rule** than this one: 1.15 x worst (OVL_COST) against 1 / 0.70 = 1.43 x here.
  On the same rule they would be Drum Chapel 1250, Ottobit 750, Bethblahem/Puggy/Pure Whitey 650, Greasy/Doom Chug
  600. The user found presets near the limit fine with the tighter ones (2026-11-29).

## 2026-11-29: Phase 3, NAM speed (stopped by the user; ssim profile only)

- **ssim profile** (2 slots, far d >= 17 as the full build; placeholder model; 56 steady calls; prototype script, not
  yet in nam_multi.py): mean 29,321, worst 32,132 instructions. The convolution (n_conv + its tap loop) is 64 %
  (~18,800); the rest is DMA bookkeeping and the far taps' copy and patch (pump, fcopy, fc_l, fp_0..2: ~4,900),
  input (n_in ~600), write-backs (n_putw ~830), the head (~200) and the mix/tone stack (~800). The tap loop already
  does one multiply a cycle on both PEs (SIMD over sample pairs), the core's peak.
- **The gap to the unit** (~41,500 cycles, ~12,200 more than ssim counts) is most likely memory stalls ssim does not
  model. Counted per steady call: **4,120 instructions with a DM and a PM access to the same block** (all Block 3:
  the near layers' rings and X/HS against the weights; the SHARC Programming Reference: such an instruction stalls);
  ~4,000 DM reads in Block 2 while the code runs from Block 2 (the far layers' staging; whether this stalls is not
  established); the staging DMA also lands in the code's block (an ADSP-21367 anomaly describes DMA vs instruction
  fetch conflicts there); 347 taken jumps/calls/returns (~700 cycles of pipeline refill); 97 DDR2 accesses (~2,000).
  Together about the gap, but unproven.
- **Quick test not possible**: more layers in DDR2 (--far-d 7/3/1) needs 50-914 more words a slot than the fixed
  0x5000-word NAM slots (DDR2 above them holds the overlays' rings and Blob 0).
- **Long steady state** (100+ calls after a load; the fp_0..2 patch only runs in the first ~75): **27,925**
  instructions. The DMA side: pump is entered 108 times a call, 72 of them from fwait's poll loop, i.e. waiting.
- **Software trims made** (user chose this before the on-unit profile; nam_multi_kernel.asm):
  - `n_put`: the one-instruction loop of 16 (DM read and PM write, both Block 3) is now two instructions x 8, for
    **anomaly 15000016**; same instruction count. NAM's only such loop (n_ldz and m_silw write PM in Block 1 with no
    DM access).
  - `fcopy`: SIMD (PEYEN, M7/M10 = 2), two words an access: ~564 fewer instructions copying. But the far layers are
    DMA-bound in ssim's model: the poll loop went from 72 to 86 a call, so the steady mean fell only **216 (27,925 ->
    27,709)**. Reverted: not worth Block 2's last words.
  - Checks: `nam_multi.py --check` passes for 2 slots (far d 17), 3 slots, and 2 slots with b3 staging (bit for
    bit). With the fcopy change the code was 1,243 instructions and Block 2 had 2 words free (one more instruction
    and the layout silently moves staging to Block 3, adding block conflicts: watch for it). With only the n_put
    fix: 1,240 instructions.
- **Conclusion**: little is left to trim in software. The convolution is at the core's peak and its prologue and
  epilogue are needed for bit-exactness (the +0 adds feed the pipelined tap loop). In ssim the remaining waste is
  ~3,000 instructions of waiting on DMA, and ssim's DMA timing (start 20, 40 a TCB, 2.1 a word) is a guess; the
  unit's extra ~13,800 cycles are unexplained. Next: plan step 2 (EMUCLK per stage on the unit, via the Probe), then
  either fewer TCBs per far layer (15 now: one a tap a channel) or a memory re-layout, whichever the numbers favour.
- **Stopped** (user, 2026-11-29: not worth it for a small saving). Kept: the n_put anomaly fix only, carried to the
  Phase 4 branch to be flashed and played with Phase 4's first image (not yet run on the unit). The on-unit stage
  profile is the way back in if NAM's load ever limits presets.

## 2026-11-29: Phase 4, porting nocaseguy's DSP rewrites (branch `dsp-opt-port`; offline so far)

- **Source**: github.com/nocaseguy/hx-stomp-nam-lite, branch `dsp-opt-patch-list` (GPL-3.0-or-later): tools/dsp_opt/
  patch.json (59 groups: per group the stock HX Stomp range, its hash, the units his rewrite sets) and apply.py. Read
  as data from a local clone (~/hx-stomp-nam-lite, `git fetch origin dsp-opt-patch-list`); not copied into this repo.
  His notes confirm Phase 3's guess from chip measurements: a DM access into the code's own block costs a cycle
  unless the instruction also does a PM access, and a same-block DM + PM pair costs one.
- **Match** (fresh, HX Effects 3.80.0 stock Entry 2): 2 groups at the same place, 22 at one shift (48-bit code -3
  instructions; the VISA pitch/reverb engines -0xdf1, -0xf91, -0x7326, -0xe19 parcels), and the other 35 present too
  but with a few instructions differing. Every such difference is an absolute address: direct jumps/calls into code
  moved by -3, and data addresses moved by -1906 (Block 2 tables), -350 (Block 0), -112 (Block 3), -1807 (one).
- **`tools/dsp_opt_port.py`** (new): finds each group, turns every stock difference into a verified address pair
  (98 pairs; identical stock instructions prove their addresses too), moves the new units by the shift and relocates
  each absolute-address field in them (direct jump/call/CJUMP, DM(address), immediate into an I or B register, a
  constant that the stock code proves is an address); relative branches and loop ends must land where the shift
  puts them; an opcode it doesn't decode, or an address it can't verify, refuses the group. `--selftest` relocates
  each group's HX Stomp stock code the same way: it must give the HX Effects' own stock code, unit for unit.
- **Result**: 43 of the 44 48-bit groups ported (all amp, distortion, small shared kernels and the ISA reverb ones),
  **selftest ALL OK** (all 43 reproduce the HX Effects stock code exactly). 16 left for review: the 15 VISA groups
  (poly pitch engine: ring_read, fft_post, e912, copy1/2, binscan/_x2; Dynamic and Non-Linear reverbs) and fb_win
  (Feedbacker, VISA in DDR2): there is no VISA decoder here, so their addresses can't be checked. The Poly family's
  gains are in those.
- **ssim proof (2026-11-30, `tools/dsp_opt_prove.py`, plan step 3)**: the HX Effects stock code and the image with
  all 43 groups applied, run from the same generated state and compared. The state is the kernel dispatcher's
  (0x8cb37: I3 the member record, I15 the entry, I0/I8 the DM/PM blocks, I1/I2 in/out, M15 = 0, the C runtime's
  M5..M7/M13..M15); entries come from the DDR2 kernel table (0x200000.., 8-word records {id, init, 0, 0, control,
  process entry, ..}) by static reachability (direct flow, calls, immediates that are code addresses, and DM jump
  tables such as 0xc6b42). A run passes when both return with the same value in every memory word either wrote and
  the same I7/B7/L7, M5-M7, M13-M15, MODE1. **3,872 runs: 3,701 identical, 0 different** (the rest: both versions
  stopped, e.g. a random loop count). **All 44 instructions whose address fields the port rewrote ran in identical
  runs**; 1,297 of the 1,414 ported instructions did. Not reached: amp2_23f3_m12 (modes 1 and 2, 0/38), k3_dec3 (the
  /3 decimator, 0/12, its rewrite takes the count from its caller's L3), amp_tonestack_b 33/69, amp_k836 76/99 and a
  few single instructions: all are byte-for-byte nocaseguy's units moved by -3, no address changed. The two
  waveshapers are called through a code pointer in their kernel's instance (word 0x1e / 0x13-0x14): `--direct` sets
  it, and both then match from their own kernels. Data registers differ after the waveshapers (scratch; memory and
  the dispatcher's registers match).
- **Simulator fixes found on the way** (tools/sharc/ssim.py): the proof needs `strict_cbufen` with MODE1 CBUFEN (a
  pre-modify offset doesn't wrap on the chip; the loose mode made k3_43e's stock code write its zeros to the wrong
  words, a false difference); added ALU MANT (0xAD), the fixed-point multiplier family (Rn/MRF/MRB = [MR +/-] Rx * Ry,
  signed/unsigned, integer/fractional, rounded; checked against the six hand-written cases on random operands);
  FIX/TRUNC saturate on infinity and give all ones on NaN, as the chip does. Not modelled still: 40-bit registers
  (stock audio runs with RND32 off), so the proof is of the port's addresses, not a re-proof of his bit-exactness,
  which he measured on the chip.
- **Upstream since**: nocaseguy's main has a VISA disassembler (tools/sharc/visa_dis.py, PR #15 by wisemandenny,
  GPL); it decodes the VISA forms, so it could unblock the 16 review groups (VISA relocation needs the address fields
  of the 16/32-bit forms).
- **Apply step** (`tools/dsp_opt_apply.py`; `build.py ... --dsp-opt PATCH.json`, last step, name ends _DspOpt): ports
  fresh (dsp_opt_port.port_all, the same report the proof ran on), checks every applied routine is the stock one in
  the base, edits the units in place in the base's loader blocks, reads back (exactly the ported units changed in
  Entry 2's stream, boot kernel and block shapes the same, every other entry byte for byte), packs, l6ia_verify. Our
  builds don't touch anything the ported code uses: its 35 data addresses (64 words each) and the 13 routines it
  calls are the stock ones in the full build (one false hit: 0x200000 is MODE1's PEYEN bit, not the table).
- **Test image** (2026-11-30): `build.py full --real-names --dsp-opt` → build/HX_Effects_v3.80.0_NAM_Amps_Effects_
  RealNames_DspOpt.hxf, **MD5 6f10bacc806007b381c6b2edf32e1835, verified ALL OK**. Against the unit's 9fd3aa01 only
  Entry 2 differs: the 1,414 ported instructions and 10 in the NAM kernel (0xc53c6..0xc53cf, the n_put anomaly fix).
  Flashed with tools/flash.py 2026-11-30 (written in 99 s): **booted**, main app F15Main v3.80 after 12 s. User, the
  same day, after playing the suggested set (the top savers on the Stomp: amps Sunn Model T Nrm, Fender Twin Vib,
  Grammatico GSG, Cali Texas Ch 1, Bogner Uberschal, Marshall JTM50 B; preamps Div13 JRT 9/15, Line 6 Clarity;
  drives Jordan Boss Tone, Maxon SD9, Arbiter FuzzFace, ProCo RAT, Carvin VLD1, TS808, Klon, Chandler TubeDrv;
  Hot Springs, '63 Spring, Plate, Glitz, Ganymede; EQs, wah, filter, gate, LA-2A, ring mod, FlexoVibe; NAM; a full
  preset): **all working**. The unit now runs 6f10bacc. Not measured yet.
- **Full sweep with the rewrites (2026-12-01)**: rig image `build.py full --dsp-opt PATCH.json -- --dsprig` (MD5
  bc2251e009336e35a841f98a5788a293), flashed, then `dsp_load.py sweep 3D --seconds 12 --out build/dsp_load/
  sweep-dspopt.jsonl`: 682 models, 679 read (the same 679 as sweep-noise.jsonl), 3D put back IDENTICAL. Base 18.2-18.8
  (median 18.3) against 18.6-18.7. Against sweep-noise.jsonl (points over the nearest base, noise point):
  **all 679: 11.35 -> 9.72 (-14 %)**; amps 23.2 -> 19.0 (-18 %), preamps 15.3 -> 12.7 (-17 %), distortion 9.8 -> 8.3
  (-15 %), filter/synth/wah -11..-13 %, delay/mod/reverb/dynamics/cabs -7..-9 %, pitch -4 %. Top: EV Panama Red
  35.9 -> 29.3, PV Vitriol Lead 35.7 -> 29.3, Brit Plexi Jump 31.0 -> 25.0, Grammatico GSG 30.5 -> 24.6, Legendary
  Drive 27.3 -> 22.1. **No regression** (worst -0.24, noise). Still heaviest: the Poly family 53-56 % (VISA, not
  ported: Phase 5), NAM A2 Lite 45.6 %, the PV Vitriols 47.5 %. Comparison script: scratchpad compare.py; table in
  build/dsp_load/compare-dspopt.json.
- **Re-cost, test build (2026-12-01; the user chose a play test over the corners sweep)**: estimated worst now =
  worst without the rewrites (sweep-noise + sweep-corners) less the noise point's drop; Phase 2's rule on it gives
  62 models (34 amps, 11 preamps, 14 distortions, 2 Hot Springs, 80A Flanger), 61 after leaving out Xenomorph Fuzz
  mono (Garrrry Tank's slot: the sweep read our kernel). `tools/fair_costs.py` / `build.py ... --dsp-opt PATCH.json
  --fair-costs` writes only those Table 1 charge words, in the table in use (the amps build's moved copy), each
  checked to hold its stock charge first. E.g. Fullerton Nrm/Brt 2800 -> 1925, GrammaticoLG Nrm/Brt 2925 ->
  2025/2050, Tone Sovereign stereo 2850 -> 1775, Placater Dirty 2800 -> 2125, PV Vitriol Lead/Crunch 3700 ->
  3175/3125. Image `build.py full --real-names --dsp-opt PATCH.json --fair-costs` → build/HX_Effects_v3.80.0_NAM_
  Amps_Effects_RealNames_DspOpt_FairCosts.hxf, **MD5 7fdd8fb491fd0c3f041cc8d16af207f7, verified ALL OK** (a clean
  rebuild gives the same bytes). Flashed 2026-12-01: **booted**. Not checked at the corners; the play test instead:
  five presets each over the old limit and 93-97 % of it now, written to 4A-4D/5A (empty before, put back IDENTICAL
  after): FC1 Fullerton Brt + Fullerton Nrm + GrammaticoLG Nrm + 1x12 Blue Bell + 2x12 Double C12N (7315, was 9965);
  FC2 Tone Sovereign st + Clawthorn + Legendary Drive + 80A Flanger (7075, was 10225); FC3 Heir Apparent + PV Vitriol
  Lead + Placater Dirty + 4x12 Greenback25 (6970, was 8720); FC4 Tone Sovereign mono + EV Panama Red / Revv Gen Red /
  SVT-4 PRO preamps + Hot Springs mono (7250, was 9635); FC5 KWB + Brit Plexi Jump + Brit 2203 + 80A Flanger (7100,
  was 9097). User, knobs up, footswitches, preset changes: **all working**. The unit runs 7fdd8fb4. The preset
  builder's catalog still has the stock charges. Old test presets 2A "Overlay Test 1" and 29A "Controls Test 2"
  cleared to New Preset at the user's request (copies were in the session scratchpad).
- **Widened to 478 blocks (2026-12-01..04)**: at the user's request ("reduce whatever else we can") the threshold
  went: every block whose fair charge (estimated worst / 0.70, rounded up to 25 units) is below its stock charge is
  lowered, never raised: 478 of 678 (most amps, preamps, cabs and drives, many effects). Left out: the 12 takeover
  hosts of our custom effects (`LEFT_OUT` in tools/fair_costs.py; the sweep read our kernels in those slots). The
  table is data, `tools/fair_costs.json` {model: [stock, new]}; `fair_costs.py --js` writes the builder's
  fair-costs.js. Image `build.py full --quick --real-names --dsp-opt PATCH.json --fair-costs`: **MD5
  a9117f232425b362a7542bfa0d2a2164, verified ALL OK**, 478 charges read back. Flashed 2026-12-02, booted in 120 s.
  Play test, all over the old limit: FC6 six mono drives (Legendary, Prize, Vital, Clawthorn, Deez One Mod, KWB),
  FC7 delays and mods, FC8 amp rig, FC9 Red Squeeze + KWB + Placater Dirty + 4x12 Greenback25 + Euclidean + Hall.
  (First versions had 8-9 blocks and only 6 switches, so the last blocks were always on and an Asheville Pattrn
  sounded like a stuck delay: give every test block a switch.) User: **all working** (2026-12-04); 4A-4D put back
  to New Preset, IDENTICAL. Setup page: "Lighter DSP (optional, new)" box for the full build (recipes
  recipe-full-dsp.bin / recipe-full-names-dsp.bin); preset builder: "Lower charges" box.

## 2026-12-04: Part E1, Master Volume (branch `master-volume`; tested on the unit, works)

User's choices: Global Settings > Ins/Outs, row 2 after Send/Retrn2, label "Master / Volume"; shown as 0..100 % in
the firmware's own 1 % steps (linear gain; the dB table option was declined). Study (stock 3.80, Entry 0):
- **Global Settings tables** (fsGlobalsView.c): rows per page 0x280a3f00 = 2 3 2 2 4 1 (Ins/Outs, Preferences,
  Switches, Pedals, MIDI/Tempo, Displays); item lists, 3 a row, 0 = empty (Ins/Outs 0x280a3c30 = 2 3 4 | 5 0 0;
  looked up by 0x28087ccc); 36 item records 0x280a3b9c (low half = global id), labels 0x280a3c60 (2 a item), ring
  max/min 0x280a3da4/0x280a3e34, label style 0x280a3d80 (2 = two lines). Item 1 "Input / Pad" (id 0x1f, as Input
  Level) is on no page. Draw 0x28087dd0: getter -> formatter 0x280a7544 (ids <= 0x87 only, else error -21) -> text;
  ring = (v - min) / (max - min) x 33, a float's v = value x 10. Knob turn 0x28088634 is generic: range from
  0x280e99a0 (ids 150..164: record + 0xc), step 0x280f71d0 -> 0x280f705c (display type; masterVolume has none) ->
  0x280f6604 default: range <= 1 steps by range / 100, so 0.01. Knob press 0x28087d3c resets to the default (1.0).
  A change of any global redraws its item if shown (0x280a3ab0).
- **Saving**: the setter's 150..164 path (0x280e94b4) sets the DSP-globals dirty flag (0x2819f040 + 6) except for
  157 (0x280e94c0). The tick 0x280e91e8 (every 300) -> 0x280e90d8 -> 0x280c6fcc(2) writes all 15 records as a
  MessagePack array, so 157's live value is in the file whenever another DSP global is saved. Boot 0x280eaec0:
  0x280ea9fc fills the table from the model defaults, the file is loaded, then 0x280c74d0 -> 0x280c744c (source 8)
  re-applies 150..165 through getter + setter, 157 forced to 1.0; 0x280c7a28 (no file / factory) does the same after
  0x280ea9fc. Then 0x280a6914: 157 = 0.0 (start-up mute, 0x280a6950, source 0), 157 = 1.0 (0x280a6afc, source 0).
  Those are the only writers of 157 (scan of every #0x9d immediate). The Global Settings knob is source 1.
- **The patch** (tools/mastervol_patch.py; any image, applied last): item 1 -> id 0x9d, labels "Master"/"Volume",
  ring max 10, Ins/Outs list byte 4 = 1; four 4-byte call sites into a new Entry 0 segment at 0x29040000 (232
  bytes; the amps segment is 0x29000000 + 0x53ac; 0x29040000 read over the memory window on a running unit: power-up
  noise, so untouched): value text "NN%" for 157 (integer maths on the float's bits; other ids as stock), the save
  flag for 157 only from source 1, the restore takes the saved value if it is a float 0.01..1.0 else 1.0 and keeps
  it in a stash word, and the unmute writes the stash (starts at 1.0). Thumb-1 only (tools/thumb1.py gained the
  encoders). Checks: only Entry 0 differs; outside its header only the 8 places (34 bytes) and the new segment;
  the hooks run in unicorn: all 101 steps, rounding, NaN/inf/negative, the save decision by source, the restore
  cases, registers kept.
- **Test image**: `build.py full --quick --real-names --dsp-opt PATCH.json --fair-costs --master-vol` (the unit's
  a9117f23 + this). To check on the unit: the item shows and turns, no zipper noise, the value survives a power
  cycle and a preset change, factory reset gives 100 %, the other items unchanged, `memwin.py log` / `fault` clean
  after boot; measure the taper (is 50 % -6 dB?). Not checked: whether HX Edit backups carry the DSP globals file; if a
  restore writes it, the value still goes through the checked restore at the next boot.
- **On the unit (2026-12-04)**: image 7a808734 (the a9117f23 build + `--master-vol`) flashed, booted in 118 s, no
  fault. User: the volume changes and the value survives a power cycle. After that power cycle: no HardFault; the
  stash at 0x29040000 read 0x3f0ccccd (0.55, the restored 55 %), and the live record 1.0 (turned back up since). Not
  measured: the taper in dB; factory reset not tried.
- Merged into main 2026-12-04 (9dbcfa7, merge 0ee852c). E3 (Global EQ study) not done yet.

## 2026-12-04: Part E2, switch combo (branch `switch-combo`; tested on the unit, works)

Stock 3.80, Entry 0. User's choice (2026-12-04): MODE + FS3, MODE first only (no hold-back delay).
- **Input events**: each view registers named listeners with 0x28099390 (obj, name; kind byte at obj + 0x10: 1
  switch, 2 encoder, 3 tick, 6 pedal), kept per kind at 0x2812416c + kind x 8, newest first. The dispatcher
  0x280989b4 calls *every* listener of the kind (nothing consumes an event); switch and encoder events are dropped
  while 0x2812568c is set. Event: byte 0 kind, byte 1 control id, word +4 type (1 press, 2 release, 5 hold).
- **Control ids**: 18 19 20 = FS1 FS2 FS3, 21 = MODE, 22 23 24 = FS4 FS5 FS6, 25 = TAP (the stomp view turns
  18..20 into switch 0..2 and 22..24 into 3..5; MODE + TAP below). 10..17 are the same eight switches touched
  (capacitive). 0..2 are knob pushes; 3..9 front-panel buttons (7 8 9 select/up/down in Global Settings).
- **Always-on app listener** "app-sw" 0x280a5cd4 (registered last, at start-up, so it runs after the view's own):
  MODE + TAP either order -> all-bypass toggle (0x280a5a74; flags 0x28130778 MODE down, 0x28131501 TAP down);
  TAP alone -> tap tempo on press (0x280bd5ec); hold TAP -> Tuner (view 9); hold MODE -> Pedal Edit (view 12);
  touch-and-release TAP -> tempo panel (view 13). The bypass screen's "Press MODE + TAP" (0x2808e9bc) is its exit.
- **Stomp view** (stv-sw 0x2807e25c, state 0x28130414; pressed flags at state + 0x66 + id): FS1..FS6 act on
  **press** (0x280a1004), and do nothing while button 3 is held. MODE acts on **release** (go to view 0, Preset
  mode), and a TAP press while MODE is down cancels that (the MODE + TAP combo). With Stomp Mode (global 0x13) = 0,
  FS1 and FS4 are held back to release, and FS1 + FS4 together go to Preset mode (bank) on release. Those are the
  only two-switch combos found. Start-up switch checks (FS4 + FS5 held at power-on) are not in the app's listeners;
  not looked for further.
- **Views** (0x280a65d8(n) asks for view n; 0x280a65ec goes back; current 0x2812f184): 0 Preset, 1 Stomp, 7 Menu,
  8 Global Settings (state 0x2812f354, zeroed once at boot: page + 0x5c, row + 0x5d, edit state + 0x5e are *kept*
  between visits), 9 Tuner, 12 Pedal Edit, 13 tempo panel. Global Settings is only reached from the Menu; no
  shortcut exists. In Global Settings a MODE press already goes back (gv-sw 0x280889a0, id 21 -> 0x280a65ec).
- **Proposal**: MODE as a shift key. A hook at the dispatcher (0x280989b4, runs before any view) tracks MODE; a
  press of the chosen footswitch while MODE is down is not passed on (so its block does not toggle), nor are its
  release and hold; it sets Global Settings to page 0 (Ins/Outs), row 1 (Master Volume on the second knob) and asks
  for view 8, or goes back if Global Settings is already showing; it clears the MODE-down flags (stomp view + 0x7b,
  app 0x28130778) the way MODE + TAP does, so MODE's release does not change mode. No delay on any switch. Limits:
  MODE must land first (footswitch first = its normal action, no combo), and MODE held past the hold time (the
  input code sets up 950 ms, not measured) opens Pedal Edit first.
- **Built** (tools/mvcombo_patch.py, `build.py ... --master-vol --mv-combo`, file name `_Combo`): 0x280989b4
  `push {r3-r7, lr}; mov r5, r0` -> `b.w` (lr kept) to a hook in a new segment at 0x29041000 (256 bytes; read over
  the memory window on the running unit: power-up noise). Passed-on events run the two instructions and continue at
  0x280989b8; held-back ones return to the dispatcher's caller (none of the 16 callers uses its result). State: 5
  bytes at 0x29041000 (MODE down, combo used, FS3 held back, Global Settings opened by the combo, saved screen). In
  Global Settings opened by the combo, MODE goes back to the saved screen (stock MODE there goes home: changed only
  in this case); from the menu it stays stock. The tool refuses a base without Master Volume. Checks: only Entry 0
  differs, only those 4 bytes and the segment; the hook runs in unicorn through the combo from Home and from a block
  edit screen, the way back, FS3 first, MODE + TAP, MODE held alone, every other switch, other event kinds, input
  off, Global Settings from the menu, leaving it another way, MODE let go before FS3; two deliberate bugs in the
  hook (FS3 -> FS2, view 8 -> 9) each fail checks.
- **Volume from the switches: tried and dropped** (2026-12-04/05). The user asked for a long press, then FS1 / FS4
  as up / down. No switch has a free long press (hold MODE = Pedal Edit, which the user uses; hold TAP = Tuner;
  FS1..FS6 act on press). Built and flashed (c22f76b5, booted, no fault): on the screen the combo opened, FS1 / FS4
  sent five encoder events (kind 2, knob 2, +1 / -1) through the dispatcher, i.e. five clicks of the second knob
  (Global Settings' encoder listener 0x280885e8: byte 1 = knob = column passed in r3 to 0x28087ccc(col, page, row),
  word + 4 = signed clicks; getter 0x280e98b8, step 0x280f71d0, setter 0x280e98d4 source 1, redraw 0x28088244).
  User, after trying it: ditch it, it replaces a valid function of FS4 there. Removed; the tool is back to the
  MODE + FS3 image (d07ffeb3). Don't take FS1..FS6 for anything on a Global Settings screen.
- **To check on the unit**: MODE + FS3 from Home (Stomp and Preset mode) and from a block edit screen opens
  Ins/Outs row 2 with Master Volume on knob 2; FS3's block does not toggle; MODE does not change mode on release;
  MODE (+ FS3) goes back; FS3 alone, MODE alone, MODE + TAP, hold MODE (Pedal Edit), hold TAP (Tuner) unchanged;
  `memwin.py fault` clean.
- **On the unit** (2026-12-05, d07ffeb3, flashed with tools/flash.py): booted in 119 s, no HardFault, state at
  0x29041000 zero after boot; the user ran the checks above: all work.

## 2026-12-05: Part E3, Global EQ study (offline; docs/global-eq-findings.md)

The Stomp's Global EQ is a stock Parametric EQ (Stereo) in a fixed App-graph slot (`GlobalEQ.unbal`, App params
`enableGlobalEQ`, `applyEQ`). The Effects has the EQ block (same graph, routines, charge 252 / fair 175 = 3.4 % /
2.3 %) but not the slot, the params, the bind/save code (its Global EQ save kind 0 writes one fixed byte) or the
screen. Enabling it needs App-model surgery (blob format not decoded) plus app code; see the doc. Nothing built.

## 2026-12-05: Global EQ port, stage 1 (branch `global-eq`; failed on the unit, replaced by the hidden EQ below)

The user chose to copy the Stomp's design. Decoded (docs/global-eq-findings.md, `re/appgraph.py`): Blob 0's root
member table is the DSP's top-level program (header words 10/11; members read and write numbered audio buffers,
in run order); App slot word 4 and App tree tags are member + 1; App paths start with a tag. The Stomp's EQ sits
after the bus read that feeds the main outputs, before Master Volume, and is switched in by two crossfade
mixers. The user chose the same place on the Effects (before Master Volume).

- **Stage 1** (`tools/globaleq_patch.py BASE.hxf` -> `<base>_GlobalEQ1.hxf`): the EQ graph `0x600018` inserted as
  top-level member 67, reading buffers 2/3 (L/R after member 66's bus read) into new buffers 8/9 that nothing
  reads yet; 26 slots, 163 App words renumbered +1; the new table goes in the stock composite table's unused place
  (Blob 0 keeps its length: the full build leaves only 1,728 free words in its buffer). The EQ's filters have no
  defaults of their own, so its output stays unheard until stage 2 sets its start-up values. Checks: the SHARC
  loader model, a symbolic run of both programs (every old member reads the same signals), renumbering by member
  id; three deliberately broken images were all caught.
- Built on the unit's image d07ffeb3: `build/HX_Effects_v3.80.0_NAM_Amps_Effects_RealNames_DspOpt_FairCosts_MasterVol_Combo_GlobalEQ1.hxf`,
  MD5 `8da2432c…`, ALL OK. Not in build.py yet.
- **On the unit (2026-12-05): BOOT FAILURE.** Written fine, then "App enter", "Boot Failure -33", no USB. The last
  -33 in this project was a DSP heap bound (Heap 6 end word off by one), so the likely cause is memory: the
  top-level program's extra 130 DM / 58 PM and two more buffers. Not yet established. Recovered: > held at
  power-on gives a blank screen = the NXP DFU loader (1fc9:000c); `flash.py flash <image> -y` works from there.
  d07ffeb3 flashed back, BOOTED.
- (Superseded.) Stage 2 would have been: two `0x84` mixers (dry / EQ, pid 1 / pid 2) and start-up values for the EQ from the EQ model's own
  inits; stage 3: App parameters, save, Global Settings page.

## 2026-12-05: Global EQ, hidden at the end of the chain, with its Ins/Outs screens (works on the unit; in every build)

The user chose the app-side EQ, hidden (outside the 9 block places). docs/global-eq-findings.md, "Hidden EQ: test
image 1", has the decoding; in short:

- No change to the DSP program, Entry 3 or Entry 4: only Entry 0. The app builds a Parametric EQ (Stereo) in the
  never-used pool slot `fx.9` with its own DSP API calls, links it into `post.8` (the last position, after the
  join) and enables that position. The app's records and its bookkeeping of `post.8` are untouched, so the app
  doesn't know the EQ is there (its DSP meter doesn't count it, about 3 %).
- Correction: the flow's "tenth record" room is the looper's record (block type 0x16 goes to flow+0x64d4), not a
  spare. The EQ uses no app record.
- `tools/hiddeneq_patch.py BASE.hxf` -> `<base>_HiddenEQ1.hxf`: one hook at 0x280f93f2 (the end of the DSP set-up,
  where the stock code stores the context in the global 0x281a1708) into a new segment at 0x29042000 (400 bytes).
  Fixed test setting: High Cut 1 kHz (clearly muffled), everything else the model's defaults (flat).
  Progress for the memory window: `memwin.py peek 0x29042000 12` -> 'HEQ1', step (12 = all done), last result.
- Built on d07ffeb3: `build/HX_Effects_v3.80.0_NAM_Amps_Effects_RealNames_DspOpt_FairCosts_MasterVol_Combo_HiddenEQ1.hxf`,
  MD5 `4b13f75b…`, verified ALL OK (emulated against stand-ins for the DSP API: the 12 calls, a failure at each
  step, no flows; four broken variants all caught). Not in build.py.
- What the first flash should show: boots as before; every preset sounds muffled (the EQ is in), including after
  preset changes; `memwin.py peek` reads step 12. A preset with nine blocks after the join takes `post.8` over (the
  EQ is then gone until the next start-up). Recovery if it fails: > held at power-on (blank screen = DFU), then
  `flash.py flash` d07ffeb3.
- Settings stage (2026-12-05, design only, docs/global-eq-findings.md "Settings stage"): user's choice, five
  rows on Global Settings > Ins/Outs straight after Master Volume's row, in the HX Stomp's band order (On/Off, Low
  Cut, High Cut | Low | Mid | High | Level, Reset EQ); values in 13 of the 14 unused DSP globals (150..156, 158..163), saved by the
  stock DSP-globals file code; hooks for those ids only.
- **Settings image built** (2026-12-05): `tools/globaleq_settings_patch.py BASE.hxf` on d07ffeb3 ->
  `build/HX_Effects_v3.80.0_NAM_Amps_Effects_RealNames_DspOpt_FairCosts_MasterVol_Combo_GlobalEQ.hxf`, MD5
  `2625c093…`, verified ALL OK (36 checks: tables, 15 Entry 0 places, the hooks emulated: set-up, saved values,
  failures, setter for every case, Reset, value text). Not flashed. Replaces hiddeneq_patch (no muffled test setting:
  starts on and flat). To check on the unit: the five rows show and turn with Hz/Q/dB text, the sound follows,
  On/Off, Reset EQ, values survive a power cycle and preset changes, Master Volume still saved.
- **On the unit (2026-12-05), image `2625c093…`:** booted (121 s, no fault), set-up done (step 11, result 4). The
  Global Settings screens (the code's "rows", three knobs each) are stepped with the left / right buttons. Right on
  the Master Volume screen moved to screen 3 and the unit **froze** (no HardFault: a loop). Cause: the boot clears
  all 15 DSP-global records (memset 0x294 bytes at 0x280eaee6) *after* the DSP set-up, so the infos written there
  were gone, and the value text handed an info of type 0 to 0x280f75b8, which spins (`b .` at 0x280f7640) on an
  unknown type. Power cycle recovers it.
- **Fixed build** `…_GlobalEQ.hxf` MD5 `5cf8894c…`, verified ALL OK: the info fill is a routine, run at set-up and
  again at the start of the restore loop (b.w detour at 0x280c744c, after the clear and the file load); the value
  text only calls the formatter with a float info and a float value, "-" otherwise.
- **On the unit (2026-12-05), `5cf8894c…`:** BOOTED (120 s), no fault, set-up step 9; all 13 records hold their
  infos and flat defaults after the boot (read over the memory window), 157 untouched. User: the EQ screens show,
  frequencies read Hz / kHz.
- Saving (2026-12-05): user first saw values kept only after pressing Save. Measured: the DSP-globals dirty byte
  (0x2819f040 + 6) is set by a knob change and cleared by the stock background save (0x280e91e8 counts to 300, then
  0x280e90d8 writes kind 2) within a few seconds. Controlled test: Low Gain +6 dB, 15 s, power cycle, no Save ->
  record 155 = 6.01 dB after boot, user: shows +6 dB. So saving works; a power-off within a few seconds of a change
  can lose it (as for Master Volume and the stock globals).
- User (2026-12-05): the sound follows the knobs; On/Off works; Reset EQ works; gains read dB. **The Global EQ
  settings stage works on the unit** (image `5cf8894c…`). Not in build.py yet; known gaps: a factory reset keeps
  the EQ values only if the Global Settings reset path refills them (untested), HX Edit gets notices for ids 150..164.
- **Now in every build** (2026‑12‑05): build.py always runs real names, the DSP rewrites (`tools/dsp_opt/patch.json`,
  nocaseguy's list, now in the repo at the user's request), the lower charges, Master Volume, the combo and this
  Global EQ; no flags. `build.py full` reproduces `5cf8894c…`; nam `9288c8c6…`, amps `c5fc1600…`. The preset editor's
  Real names and Lower charges boxes are ticked by default (and switched on once for saved settings from before).
- **Setup page** (2026‑12‑05): `web/recipe-nam.bin`, `recipe-amps.bin`, `recipe-full.bin` remade from these three
  builds (`tools/recipe.py make`; the page's firmware-core.js run under Node rebuilds all three MD5s from stock); the
  four variant recipes (-names, -dsp) removed; the Real names and Lighter DSP boxes replaced by an "Every build also
  includes" list (real names, Lighter DSP, Master Volume and its shortcut, Global EQ, tuner sharps). The verified
  message says "tested on a real HX Effects" for builds in `PLAYED` (web/index.html): all three since 2026‑12‑05,
  when nam and amps were flashed and played after full (NAM + Amps boot: GLEQ step 9, no HardFault, all 15
  DSP-global records with their infos). Remove a mode from `PLAYED` whenever its recipe changes until it is played again.
  Recipes remade again with the capture names (nam `fed0c13f…`, amps `bbbf3379…`, full `03fb870e…`; Node rebuilds
  all three); "Capture names" added to the list; `PLAYED` back to full only.
- Not done: the settings page, saving the values, on/off, re-linking after a preset takes `post.8`, and lowering
  the app's DSP budget by the EQ's cost.
- **Image 1 on the unit (2026-12-05):** flashed (119 s), BOOTED, no HardFault; progress word step 5, result -21
  (`ERROR_NOT_FOUND`): the DSP's create (0x1000a048) only takes a model on the slot's allowed list, and
  `HD2_AppFxHarnessMono`'s modelSlot lists only mono models. Steps 1..4 ran, nothing was linked, sound unchanged.
  (Lesson: `memwin.py log` empties the buffer as it reads; save its whole output, never just a tail.)
- **Image 2** (`_HiddenEQ2`): the same with `HD2_AppFxHarnessStereo` (0xc5a; the app picks it for stereo models via
  0x280f8858; fx.9 allows it; its modelSlot lists the EQ). The check now reads both allowed lists from Entry 3 (it
  catches image 1's mistake). `..._Combo_HiddenEQ2.hxf`, MD5 `996bc51d…`, verified ALL OK.   **On the unit (2026-12-05):** flashed (119 s), BOOTED, no HardFault; progress word step 12 (all twelve calls
  succeeded, the last returned 4); boot log as usual (the SD card error is normal: no card). User (2026-12-05):
  "it sounds muffled and stays after preset changes". **The hidden EQ works.** Still untested: a preset with nine
  blocks after the join (takes `post.8`), and whether a serial preset's blocks sit in pre or post.

## 2026-12-05: NAM capture names (a user's request; test image, not in build.py)

NAM's Model knob showed the User IR slot number. Study (offline): the knob row is drawn by 0x2808a830; each value
is formatted into a 17-byte buffer (sp + 0x48) and drawn by `bl 0x2808f2a4` at 0x2808ab2e. The firmware's IR-name
path (0x2808aa3c) runs only for block type 0x0b (IR) and only while the flag at screen + 0x6d is set (cleared by a
countdown at + 0x70): value - 1 → 0x280aa6a8 (slot used?) → 0x280aa6f8 (pointer to the slot's 112-byte record,
name first), else "<EMPTY>" (0x2809edbc). Block info (0x281114bc into sp + 0xbc): model id at + 1, type at + 0xc.
Two more screens show IR names the same way (0x2807acb6, params 0 and 6; 0x280a4d5e); not hooked yet.
- `tools/namnames_patch.py BASE.hxf`: the bl at 0x2808ab2e goes through a hook (segment 0x29043000) that, for the
  first knob (fp 0) of a NAM A2 Lite block (Entry 3 ids 269 and 815 in the current builds) with a value 1..128,
  replaces the text with the slot's name (16 characters at most) or "<EMPTY>". Display only. Counters at
  0x29043000: 'NAMN', calls, last first-knob model id, last NAM value, names, empties (`memwin.py peek 0x29043000 24`).
  Emulator: 23 checks. On the Full build: `…_NamNames.hxf`, MD5 `42660ce1…`, ALL OK. **On the unit:** flashed,
  booted, no HardFault; still numbers, and the call counter stayed 0: 0x2808a830 is not the HX Effects' knob row.
- Image 2: the HX Effects' knob row is 0x2807a7dc (value text sp + 0x54 drawn at 0x2807aebe, value sp + 0x30, block
  info sp + 0xdc). Both calls hooked, each with its own counter (hook 2's at + 0x18); names cut to 9 characters (the knob's text space holds 8 to 10, user). MD5
  `bfd88c81…`, ALL OK. **On the unit:** still numbers. Hook 2 ran (159 calls; 21 more while the user turned
  NAM's Model with NAM selected), but the last first-knob model it saw was 799 (`HD2_AppDSPFlowJoin`, the Mixer),
  never NAM: the model ids are Entry 3's, but that screen was not showing NAM's Model value.
- The 13 callers of the value formatter 0x28113528, by source file: fsControllerEditUI 0x280798c0; fsModelEditUI
  0x2807a976 (hook 2's routine), 0x2807b290 (a knob-press handler, no drawing); fsControllerAssignView 0x280807e4,
  0x28080e38; fsSpillView 0x2808a9be (hook 1's), 0x280a49d6; fsPedalEditView 0x2808bb88, 0x280a4c78, 0x280a4f0e;
  three without a file string (0x280acc44, 0x280b5056, 0x280bc6ea). 0x280a4b74 (fsPedalEditView, r4 = parameter
  index) draws a label, a level bar and the value text (`bl 0x2808f2a4` at 0x280a4d0a, value sp + 0x1c, block info
  sp + 0xac, text sp + 0x38); its IR branch (type 0x0b, index 0, 0x280a4cfa) shows "value name" up to 22 characters.
- Image 3: all three draws hooked (r0..r7 kept), plus a 32-entry log of every call (site, index, model, value,
  text[0:4]; `memwin.py peek 0x29043000 0x220 > f; namnames_patch.py --show f`). The emulator's log check caught a
  bug image 2 did not have: a byte-by-byte load whose destination was also its base. 61 checks. MD5 `1dfdce5f…`,
  ALL OK. **On the unit:** still numbers; the log: site 2 (fsModelEditUI) draws NAM's knobs (index 0 = Model,
  values 2..11 as turned; indexes 1, 2 "5.0"), but its block info (0x281114bc) names model 799, the Mixer. The ids
  are Entry 3's (idx == model_id); that getter and the formatter take different paths for the same handle.
- Image 4: NAM's Model is recognised by its label instead: index 0 and the parameter info's label (info + 0x10:
  sp + 0xa0 / 0xc0 / 0x90 at sites 1 / 2 / 3, what the knob shows as its name) exactly "Model"; only NAM A2 Lite
  (269, 815) has a parameter labelled so (checked in Entry 3). The log also keeps the label's first two letters.
  71 checks. MD5 `03fb870e…`, ALL OK. **On the unit (2026-12-05): works.** User: "Shows the names". Log: 186
  calls, all at site 2; 56 names and 6 empties written for index 0 / label "Mo"; "In" and "Ba" left alone; block
  info still 799; no HardFault. Pedal Edit too (user: "pedal edit shows the names too"): site 3, 15 calls, 13 more
  names; Input / Bass left alone; no HardFault. Site 1 (fsSpillView) never called.
  **In every build since 2026‑12‑05** (build.py runs it after the Global EQ); setup page recipes remade.

## Don'ts

- Don't change the MD5 check to force another firmware through; every offset above is for 3.80.0.
- Don't commit anything from `firmware/` or `build/`; both are Line 6's firmware (the `.l6ia` too).
- Don't flash while HX Edit or Line 6 Updater is open (they hold the USB interface).
- Don't `sudo` anything in the home folder again (that's what broke `~/.config/git` and the venv).

## Meter results (2026-11-10)

Measured on the unit with the `--meter` image (cycles of about 150,000 a call): Ottobit alone 4,100-6,100;
Syntax alone 10,200-12,300; with Commander or Geiger unchanged; Syntax with Ottobit swapping 38,900-41,000.
One swap is about 28,000 cycles for about 1,100 words moved. The interface lock-ups with Syntax are
unexplained: Syntax + Geiger locks with no swap and no change in Syntax's time. The metered block must be
last in the chain or later blocks garble the beeps.

Build notes from that work: the overlay payload goes before the last model's table copy, so it stays right
before the final composite table whatever order the models come in. NAM's `DSP_COST` is in every image, so
the older proven MD5s (899f6904 NAM+Click+Geiger, a486dbed +Commander, e0a3f744 +Corrupt, 27b6dbf1 first
Doom Chug image) are 2700 builds. Rebuilt now they should differ only in that cost and Entry 0's checksum
(checked for the default image).

## Stock amps: working (2026-11-17, on `main` since aa3d5b4)

Solved in a separate repo (`~/hx-effects-stomp`, local only) and brought back here. The earlier attempts below
failed for five separate reasons, none of them guessed then: the block allocator sends amp types to a BIG path
that the HX Effects build left empty; only the DSP slots fx.13..fx.15 accept the amp containers, and the app tied
no block records to them; an amp registry was compiled for zero amps (the first selection failed, the next
overwrote memory); the placement limit was 0; and an amp-container model slot accepts only amps, so a takeover
of an effect block could never load. All five are fixed in `tools/amp_patch.py` (`runtime_changes`). Amps are
added under their own identities, with Table 1 moved into a fifth Entry 0 segment at 0x29000000 and an "Amps"
list under Distortion (`tools/amps_group.py`), so no stock block is replaced. The full story with addresses:
`docs/amps-findings.md`.

`build.py amps|full` end with `build_amps.py --set all --base-file <image> --base-check <its verifier>` and
`tools/verify_amps.py`; `build.py nam` stops before the amps. Each copies its final image to a plain name in build/.
Limits: three amps and preamps per preset together (placement limit patched to 3; the DSP has three amp slots,
fx.13..fx.15; preamps are amp-type blocks, 0x11). No cabs (the user dropped them: legacy cabs need the cab limit and unstudied
screens, new-style cabs need the Stomp's 54 MB cab package, absent here). (Legacy cabs since added: 2026-11-27, Part B.) The images keep the USB memory window
(`tools/memwin.py`). On the unit (2026-11-17): the NAM + Click + amps image (MD5 e2162bcaf9d295612c24ebe1161c7df0,
what `build.py amps` made before the preamps) played NAM, an amp after it and Click; all 111 amps loaded on the
stock-based image. The full + amps image (MD5 edd48969de189b3686bcb8bdfc5f2e93) was flashed on 2026-11-17 and boots: no fault, the same boot-log lines as the NAM + amps image; the user's test the same day: "All played" (the effects, NAM and amps). Its log: 367 model changes, all successful, presets saved, no fault. New in this log only: 34 lines `UNKNOWN FOOTSWITCH MODE 11` + `app.c:1624 ERROR_INVALID_PARAMETER` in one burst after a model change; the message is in the HX Effects' own footswitch code (not in the Stomp's); cause not looked into.

**Preamps (2026-11-17, user asked):** `build_amps.py --preamps all` adds every preamp the HX Stomp lists (112:
94 guitar, 17 bass, 1 mic "Studio Tube Pre"; `tools/preamp_list.py`, written by `re/stomp_amps.py` from the Stomp's
Preamp category 13) as an "EQ → Preamps" list: Distortion already has the four lists the menu allows, so the
preamps take EQ's third list slot (stock EQ has 2 lists and an unused third slot already named "Legacy", renamed).
Their Table 1 rows follow the amps' in the same segment (689 rows), their items follow the Amps items. Same
container and type (0x11) as the amps, so the three-per-preset limit covers both; names are the Stomp's (each the
same as its amp). Every preamp fits the amp container (largest 1350 DM / 506 PM / 154 members). verify_amps.py checks
it all (rows against the Stomp's Table 1, the EQ menu, the three-list EQ view emulated, DSP fit); the amps-only
image still comes out byte-identical (e2162bca). On the unit: full + preamps (a27dfedaff7a803b7f92ccae6b3b8b60)
flashed 2026-11-17, boots, no fault, boot errors unchanged; user: "All played"; log 69 model changes, all
successful, zero errors. The Stomp firmware is now also in this repo's (ignored) firmware/ for the cross-check.

## Stock amps: tried and dropped (2026-11-11 to 13)

The firmware holds all 224 of Line 6's amp and preamp models with every DSP primitive they need, but no Table 1
row, so the app never lists them. What was tried, all as takeovers of stock mono distortions (the amp's own
parameters, states and graph blob; no new code):

- **As effect blocks** (inside FxHarnessMono 0x600005, placeholder 0x6000c4: DM 907, PM 334): US Small Tweed (DM 410)
  and Agua 51 (629) played; Divided Duo (816), Line 6 2204 Mod (833), Tweed Blues (846) and Moo)))n Jump (1013) were
  silent and locked the interface. US Small Tweed was in the committed default (8107954).
- **As amp blocks:** the harness is chosen only by the block type at block+0x28 (tbh at 0x280f3ee0; 0x11 ->
  HD2_AppAmpHarness, placeholder DM 0x596, PM 0x1fa). The placement check at 0x280f221c refuses amp blocks above a
  per-DSP limit of 0 (`cmp r3,#0` at 0x280f2296); patched to 1 (`01 2b`) with the browser item type set to 0x11.
  Tweed Blues Brt on the Arbitrator Fuzz (image a3b295be) played, saved, recalled and bypassed on 2026-11-12.
  Every other amp then locked the screen the moment it was reached in the browser (the previous block stays shown):
  EV Panama Red, Archetype Lead (on Valve Driver, Industrial Fuzz), US Double Nrm (on Hedgehog D9 and on the
  Arbitrator itself, alone). Not size, link count, knob names, host block, amp count or the moved effects. Finally the
  byte-identical a3b295be crashed on Tweed Blues too, in an empty preset: something on the unit (settings/presets
  surviving a flash?) changed after the first success. Unresolved; the user dropped the idea. A global-settings reset
  and a retest of a3b295be was the next suggested step.
- Costs: the HX Stomp 3.80 Table 1 (Stomp Entry 0, rows from offset 0x28657, unaligned) has every amp's cost; the
  two units agree on all 463 shared models (about 75 units per Benvesco percent).

The code (STOCK_AMPS, `patch_amp.effects_allow_amps`, browser btype, verify checks) was removed; the effect-block
version is in commit 8107954 (the amp-block version was never committed). Its US Small Tweed default is reverted: the default image is the
no-amp one again (7b291b5f…).


## 2026-12-07: Input gate, test image 1 (works on the unit; not in build.py)

Study: docs/global-gate-findings.md. `tools/inputgate_patch.py BASE.hxf` -> `<base>_Gate1.hxf`: a Noise Gate (Stereo)
in pool slot `fx.10`, linked into `pre.0` (runs straight after the input), and the app's pre zone shifted by one
(entry k -> pre.(k+1), entry 8 -> pre.0) so presets never reach pre.0. Only Entry 0: the `bl` at 0x280f93f2 now calls
a segment at 0x29044000 that calls the Global EQ's set-up first. Fixed test setting: Threshold -30 dB, Decay 0.1 s;
no settings rows.

- Built on Full 03fb870e: `build/HX_Effects_v3.80.0_NAM_Amps_Effects_Gate1.hxf`, MD5 `2eee19a0…`, verified ALL OK
  (emulated: the 14 DSP calls, the shift, a failure at every call, a busy pre zone, no flows).
- **On the unit (2026-12-07):** BOOTED (121 s), no HardFault. `memwin.py peek 0x29044000 32`: 'GAT1', step 15,
  result 0, preSize 0, busy 0, pre.0 handles 0x28115b70 / 1, slot 0x28116390. GLEQ step 9 as before. Flow 0 at
  0x282a29e8: pre entries hold pre.1..8 then pre.0, no records or flags; sizes pre 0 / post 0 / upper 9.
  **User: the gate works.** Not yet tried: a preset with blocks before the split.
- Unit now runs `2eee19a0…` (Full + Gate1). Next stage (not started): On/Off, Threshold, Decay on Ins/Outs, values
  packed into DSP global 164 (Reset EQ's unused value); decide what happens with nine blocks before the split.

## 2026-12-07: Input gate, settings stage (built, verified, not flashed)

`tools/inputgate_patch.py` now builds the gate with its settings (test image 1's fixed version is replaced; suffix
`_Gate`). Ins/Outs row 8: Gate On/Off | Gate Thresh (-96..0 dB, 1 dB steps) | Gate Decay (10..1000 ms, 10 ms steps);
defaults Off, -48 dB, 500 ms. Ids 165..167 with records in the segment (0x29044040); get / range / reset-to-default
hooked for them (0x280e98b8, 0x280e99a0, 0x280e98f0); the setter, restore start and value text are chained in front
of the Global EQ's. Saved packed into DSP global 164 (Reset EQ's record): {int, 0x5A << 24 | on << 16 | (thr + 96)
<< 8 | decay}; the restore start keeps 164's loaded value before the EQ's fill clears it, and the restore loop's
set(164, source 8) puts it back into the records, the gate and 164. Threshold / Decay go to the gate as floats from
tables; their text comes from tables ("-48dB", "500ms").
- Built on Full 03fb870e: `build/HX_Effects_v3.80.0_NAM_Amps_Effects_Gate.hxf`, MD5 `7ef06c51…`, verified ALL OK
  (every hook emulated; three deliberately broken variants caught).
- To check on the unit: row 8 shows and turns; On/Off switches the gate; values survive a power cycle (wait a few
  seconds after a change); EQ and Master Volume still saved; a press resets a gate knob to its default.
- **On the unit (2026-12-07), image `7ef06c51…`:** booted (120 s), no fault; set-up step 12. User: row 8, On/Off,
  Threshold, Decay, presses all work, **but the gate values did not survive a restart** (EQ fine). Read after the
  restart: the value kept at restore start was 1. The file keeps a bool as true / false, so `{bool, packed}` came back
  as 1. Fixed: 164 now holds `{int, 0x5A << 24 | ...}` (marker below 0x80 so it stays a positive int). Rebuilt:
  `…_Gate.hxf` MD5 `bb1a0fc5…`, verified ALL OK. Not flashed yet.
- **On the unit (2026-12-07), image `bb1a0fc5…`:** booted (120 s), no fault. User: **the gate settings are kept over
  a restart.** Read after it: the value loaded at boot was 0x5a016064 (On, 0 dB, 1000 ms), restores 1; later the
  records and 164 read the defaults again (knobs reset by a press, presumably). The unit runs `bb1a0fc5…` (Full +
  Gate). Not in build.py; not yet tried: a preset with blocks before the split.

## 2026-12-07: Input gate in every build

build.py runs `tools/inputgate_patch.py` last (after the capture names) in every flavour. Builds: nam `25630486…`,
amps `7a110d06…`, full `bb1a0fc5…` (byte for byte the image the user tested gate saving on), all verified ALL OK.
Setup page: recipes remade (Node rebuilds all three MD5s from stock), "Input gate" added to "Every build also
includes"; PLAYED = full only (nam and amps with the gate not yet played). README: an "Input gate" section after
Capture names; the build step lists it.

**Doom Chug quieter by default (2026-12-08).** Users reported a scare from Doom Chug's volume when scrolling past
it: the drone goes straight out at Level × about full scale, and Level defaulted to 50%. The default is now 10% (about
14 dB down): `DOOMCHUG_PARAMS` in build_all.py (the firmware's model default, which the preset builder also reads
from the file), with effects/doomchug/params.json and doomchug.c's descriptor kept in step (the SHARC kernel is
untouched). Greasy Strangler's identical Level line was left at 50%. Saved presets keep their own Level. `build.py
full` → MD5 `5f41d2e8…`, verified ALL OK; web/recipe-full.bin remade (Node rebuilds all three MD5s). Flashed
2026-12-08 with tools/flash.py: booted (main app v3.80, 120 s in all). User played it: Doom Chug
"much better" when scrolled to. The setup page's PLAYED is { full: true } again.

**Preset builder catalogue (2026-12-14).** The note above is wrong about the builder: the page takes its defaults from
`tools/preset-builder/fw-catalog.js`, not from the firmware file (the file is only the fallback), so Doom Chug still
started at 50% there. Only that value was edited by hand. **Don't just rerun make_catalog.js:** today's recipes carry the
lower charges, while the catalogue must hold the stock ones (fair-costs.js and the Lower charges box match on them);
a rerun changes 1,183 costs. After a recipe change, take over only what isn't a cost.

**Live editing (2026-12-14).** Pull request 6 (GreyFettle's `tools/preset-builder/live.js`) is merged (d67512d) and
deployed; the user tested it on the unit: all worked.

## 2026-12-21: Synth Guy (merged to main, flashed and played)

Synth Guy: a monophonic synth sequencer in place of the mono Vintage Swell (Delay › Mono), primitive 0x012c, its
patterns and patches in User IR slot 120 (magic 6.0; silence if the slot isn't a valid bank). Plan and the numbers in
docs/synthguy-plan.md; reference, tests and kernel in effects/synthguy/ (kernel 738 instructions, the overlay region's
size, so the region doesn't grow; bit for bit in ssim, also interleaved with the other seven overlays); the page in
tools/synthguy-editor/ (check_core.py: byte for byte vs notes.py, preview sample for sample vs the reference).

**Bam Crusher now has 2 stutter-ring slots, not 4** (user's choice, 2026-12-21): the first build was 133 words over
Blob 0, and two slots give Blob 0 4,096 more words (now 0x7f041 used of 0x80000, ~4,000 free: room for Bass Guy). A
third Bam Crusher in one preset passes its input through. Ottobit's check: CHECK OK.

`build.py full` → MD5 `76378643…` (763786438770efb197f554b0250b074b), verified ALL OK. Flashed 2026-12-21 with
tools/flash.py (booted, main app v3.80); the user sent a bank to slot 120 and played it: "synth guy works". OVL_COST
stays 500 (the user's choice; not measured). Merged to main (fa9a47f). web/recipe-full.bin remade from that image
(firmware-core.js rebuilds all three MD5s from stock); PLAYED stays { full: true }. fw-catalog.js: only the
`full.changed.HD2_DelaySwellVintageDigitalMono` entry (Synth Guy, cost 500) taken over from a make_catalog.js run;
nothing else changed. The editor's starters: 20 in a new bank (slow minor-key lines first, then Grit/Round bass and
the classic synth lines; the page's own Grit, Round, Dirge and Abyss voices, no fuzz on the basses: Fuzz above 0
squares the signal off), "Load all 20" to restore them.

## 2026-12-07: Input gate per preset (tools/gatepreset_patch.py; works on the unit; not in build.py, not committed)

The gate's settings (ids 165..167) go in each preset's section 5, the preset's own global settings: a msgpack map
{id: value}, written by 0x280c84cc from a 15-id table at 0x280c94d8 (16 tempo, 45..56, 30, 134) through the global
getter, read by 0x280c7ef0 (from the preset load at 0x280c8eee / 0x280c8fba), which resets 30 and 134, then keeps ids
<= 0x88 and skips any other. The tool's header lists the four sites: the writer writes a map16 of 18 ids (its own
table in segment 0x29046000); the loader resets the gate to Off, -48 dB, 500 ms (the gate's reset hook, source 9)
and sends 165..167 to the global setter with source 8 (applied, not saved globally). Checked in unicorn on the
patched Entry 0 (the writer's output decodes; it, a section 5 without gate keys and out-of-range values all load as
expected). Note for emulating the loader: the app's malloc 0x2809d4fc takes a lock in run-time code (stub it), and
test data must use float32 as the unit does (a float64 tempo threw the decoder out of step).

Image `build/HX_Effects_v3.80.0_NAM_Amps_Effects_Gate_PresetGate1.hxf`, MD5 `fd32fecb…` (base: `tools/recipe.py apply
web/recipe-full.bin`, 5f41d2e8), verified ALL OK. **On the unit (2026-12-07):** 1B saved with On, -24 dB, 130 ms
carries the three ids; 1A (none) turns the gate off; back to 1B restores it; a power-cycle on 1B starts with 1B's
values. Each preset switch runs the loader twice (memwin `peek 0x29046000 16`: 'PGT1', loads, keys, keys in the last
load). HX Edit 3.82 opens and backs up the preset; an export imported back through it loses the ids (HX Edit writes
its own 25-id section 5, including 111..116, 252, 253, 380, 381, which the unit also skips).

flash.py on Windows: the first try failed to claim the DFU device (Windows had not finished setting it up; a re-run
continued from DFU mode), and the 120 s boot check timed out though the unit booted.

Open: mark the preset edited when a gate knob turns; whether to add the patch to build.py and the setup page.
