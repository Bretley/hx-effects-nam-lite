# HX Effects: NAM, Amps and Effects

> [!IMPORTANT]
> ## Find these tools useful? I'm collecting for [Nordoff and Robbins](https://www.nordoff-robbins.org.uk/), the UK's music therapy charity.
>
> Donations go straight to them.
>
> ### [Donate to Nordoff and Robbins →](https://www.nordoff-robbins.org.uk/donate/)

![An HX Effects running a Tweed Blues Brt amp and two NAM A2 Lite blocks](docs/images/hx-effects.jpg)

This repo adds amp and cab modelling to the Line 6 HX Effects:

- **Neural Amp Modeler (NAM) A2 Lite**: captures are loaded into the unit's IR slots and played by the NAM A2 Lite
  block (Distortion → Mono).
- **Line 6's own 111 HX Stomp amps and 112 preamps** now run on the device. They were already in the firmware but
  never listed: there's a new Amps group under Distortion and a Preamps group under EQ.
- **Line 6's own 41 HX Stomp legacy cabs**, also already in the firmware, in a new Cabs group under EQ, with Mic,
  Distance and the rest: up to two per preset, so a cab after NAM or an amp in each path (NAM + Amps and NAM + Amps
  + Effects builds).

If you want them, it also adds some frankly pretty daft noisy effects for those who like to make sounds that bear no
resemblance to guitars: glitchy, stuttering, pure boggin' sounds only a twisted person like me could appreciate. The
'Doom Chug' is a drone maker that sounds like a downtuned set of bagpipes being tortured, especially if you pass it
through the Bolt, Rocket!, Quality Polis, Garrrry Tank or Bam Crusher effects. Pure hummin'!

**No firmware is hosted here.** You build it yourself, on your own computer, from Line 6's stock 3.80.0 file.

**Made and maintained by [scottlynn73](https://github.com/scottlynn73)**: the HX Effects port, the new amps, cabs and
effects, and the web pages. Built on [nocaseguy](https://github.com/nocaseguy)'s
[hx-stomp-nam-lite](https://github.com/nocaseguy/hx-stomp-nam-lite) (see [Thanks](#thanks)); contributions are welcome
as issues and pull requests.

## Get started

Five pages do everything in your browser (Chrome or Edge, Mac or Windows). Nothing is installed and nothing is
uploaded.

**[📖 Guide](https://scottlynn73.github.io/hx-effects-nam-lite/guide/)**: how to use everything, with worked examples.

**[▶ Video tutorial](https://www.youtube.com/watch?v=yktLS1vPSZ4)**: how to set it up and run it, step by step.

**[▶ NAM audition tutorial](https://youtu.be/CRfiC2H_AFI)**: trying TONE3000 captures on the unit with the audition
page.

<table>
<tr>
<td width="33%" valign="top">
<a href="https://scottlynn73.github.io/hx-effects-nam-lite/"><img src="docs/images/setup-page.jpg" alt="The setup page"></a><br>
<b><a href="https://scottlynn73.github.io/hx-effects-nam-lite/">Setup page</a></b>: makes the firmware from Line 6's
file, installs it over USB, and converts and sends your NAM captures.
</td>
<td width="33%" valign="top">
<a href="https://scottlynn73.github.io/hx-effects-nam-lite/preset-builder/"><img src="docs/images/preset-builder.jpg" alt="The preset builder"></a><br>
<b><a href="https://scottlynn73.github.io/hx-effects-nam-lite/preset-builder/">Preset builder</a></b>: builds presets
with NAM, the amps, the cabs and the effects (HX Edit can't) and sends them to the unit.
</td>
<td width="33%" valign="top">
<a href="https://scottlynn73.github.io/hx-effects-nam-lite/groove-editor/"><img src="docs/images/groove-editor.jpg" alt="The groove editor"></a><br>
<b><a href="https://scottlynn73.github.io/hx-effects-nam-lite/groove-editor/">Groove editor</a></b>: designs up to 20
drum patterns for Drum Chapel in any time signature, sixteenth by sixteenth, previews them with the unit's kits, takes
MIDI loops, and sends them to the unit (the Groove knob's User setting).
</td>
</tr>
<tr>
<td width="33%" valign="top">
<a href="https://scottlynn73.github.io/hx-effects-nam-lite/synthguy-editor/"><img src="docs/images/synthguy-editor.jpg" alt="The Synth Guy editor"></a><br>
<b><a href="https://scottlynn73.github.io/hx-effects-nam-lite/synthguy-editor/">Synth Guy editor</a></b>: draws up to 20
synth lines on a piano roll for Synth Guy (a synth sequencer block on tap tempo), each with its own sound from 11
built-in patches you can change, previews them exactly as the unit plays them, and sends them to the unit (User IR
slot 120). Starts with 20 lines: slow minor-key ones, rock basses and classic synth lines
(<a href="https://scottlynn73.github.io/hx-effects-nam-lite/guide/#synthguy">guide</a>).
</td>
<td width="33%" valign="top">
<a href="https://scottlynn73.github.io/hx-effects-nam-lite/bassguy-editor/"><img src="docs/images/bassguy-editor.jpg" alt="The Bass Guy editor"></a><br>
<b><a href="https://scottlynn73.github.io/hx-effects-nam-lite/bassguy-editor/">Bass Guy editor</a></b>: writes up to 20
bass lines for Bass Guy (an electric bass player block on tap tempo), with velocity, mutes, ghost notes, slides,
hammer-ons and vibrato, each in Finger, Pick or Driven sound you can change, previews them exactly as the unit plays
them, and sends them to the unit (User IR slot 119). Starts with 16 lines, plus 12 style loops
(<a href="https://scottlynn73.github.io/hx-effects-nam-lite/guide/#bassguy">guide</a>).
</td>
<td width="33%" valign="top">
<a href="https://scottlynn73.github.io/hx-effects-nam-lite/audition/"><img src="docs/images/audition.jpg" alt="The NAM audition page"></a><br>
<b><a href="https://scottlynn73.github.io/hx-effects-nam-lite/audition/">NAM audition</a></b>: sign in to
<a href="https://www.tone3000.com">TONE3000</a>, pick a tone, and hear its captures on the unit while you play, each
one converted, level-matched and swapped into one IR slot (21 by default) with no downloading or importing by hand;
<b>Keep</b> saves the one you like into a slot of its own. Needs a free TONE3000 account.
<a href="https://youtu.be/CRfiC2H_AFI">▶ Tutorial</a>.
</td>
</tr>
</table>

Prefer a terminal? The same firmware can be built and flashed from this repo: see [Manual install](#manual-install).

> [!WARNING]
> **Unofficial and experimental, at your own risk.** Not made, endorsed or supported by Line 6 or Yamaha Guitar
> Group; modified firmware may void your warranty.
> - Works on **HX Effects 3.80.0 only**: the build checks for the exact file
>   `HX_Effects_v3.80.0_0xd97239907.hxf` (MD5 `7c2ebdf1bffb6bcc5f89dda97f91e40c`) and refuses any other. Don't
>   edit that check: the wrong addresses can leave the unit unable to boot.
> - Know how to put the unit back on stock firmware before you start: [Recovery](#recovery).
> - Using any of this is **your responsibility**, and no liability is accepted: read the [Disclaimer](#disclaimer).

## The three builds

| Build | What's in it |
|---|---|
| **NAM** | NAM A2 Lite, Click (metronome) |
| **NAM + Amps** | the above + the HX Stomp's 111 amps and 112 preamps + its 41 legacy cabs (EQ → Cabs) |
| **NAM + Amps + Effects** | the above + Bolt, Rocket!, Garrrry Tank, Quality Polis, Bam Crusher, Doom Chug, Drum Chapel (a drum machine), Synth Guy (a synth sequencer), Bass Guy (a bass player) and more |

**NAM A2 Lite** (Distortion → Mono, in place of the mono Regal Bass DI): up to three per preset (two in NAM + Amps +
Effects). Model picks the User IR slot holding the capture (1–21); Input ±20 dB; Bass, Mid, Treble and Presence
±12 dB; Ch Vol; Polarity. Knobs centre at 5.0. With Input at 5.0, a capture that records its interface's level
(`input_level_dbu`) gets your guitar at the level the captured amp got, if the HX Effects reaches 0 dBFS at
+11.5 dBu. That figure is the HX Stomp's, measured by users, and has not been measured on an HX Effects; it assumes
Global Settings → Input Level on Instrument. If a capture feels too clean or too hot, use the Input knob.

**Amps** (Distortion → Amps) and **Preamps** (EQ → Preamps): every amp and preamp the HX Stomp has, with its knobs;
up to three per preset, together. No stock block is replaced.

**Cabs** (EQ → Cabs, NAM + Amps and NAM + Amps + Effects): the HX Stomp's 41 legacy cabs, each with Mic, Distance, Low Cut, High
Cut, Early Reflections and Level; up to two cab blocks per preset (say one in each path). No dual cabs: the HX
Effects has no screen to choose a dual's second cab. The new-style cabs and the Amp+Cab blocks are not included:
their sound data isn't in this firmware; for one of those, put an IR block after the amp, with a cab IR in a User IR
slot. `build.py amps --cabs none` leaves the cabs out. The amp builds also carry a small USB diagnostic interface (`tools/memwin.py`) for
reading the unit's log.

**Effects**: each takes over the stock block in brackets (any stereo version stays).

| Effect | Where | What it is |
|---|---|---|
| Click | Delay → Mono (Mod/Chorus Echo) | Metronome, synced to tap tempo (in every build) |
| Bolt, Rocket! | Distortion → Mono (Megaphone) | Bit crusher with 16 shaping curves (two in a preset at once) |
| Garrrry Tank | Distortion → Mono (Xenomorph Fuzz) | Square-wave octave fuzz |
| Quality Polis | Distortion → Legacy (Octave Fuzz) | Tracking square-wave synth |
| Bam Crusher | Distortion → Mono (Bitcrusher) | Sequenced bit crusher with stutters (two in a preset at once) |
| Doom Chug | Distortion → Mono (Pocket Fuzz) | Low drone generator |
| Synth Guy | Delay → Mono (Vintage Swell) | Synth sequencer on tap tempo: plays the lines from the Synth Guy editor (User IR slot 120), 11 built-in sounds |
| Bass Guy | Delay → Mono (Phaze Eko) | Electric bass player on tap tempo: plays the bass lines from the Bass Guy editor (User IR slot 119) in Finger, Pick or Driven sounds |

**Real names** (in every build, from the setup page or `build.py`):
every block
based on real gear shows that gear's name, as Line 6's HX Stomp 3.80 manual lists it in its "Based On" column:
Mandarin Rocker becomes OrangeRockerverb, Scream 808 Ibanez TS808, 4x12 Uber V30 4x12 Bogner V30. Names stop at 16
characters, the unit's limit. Where two blocks are based on the same gear (mostly a model and its Legacy version), the
current one keeps the plain name and the other ends in B (Boss CE-1, Boss CE-1 B). Line 6 originals and this
project's own effects keep their names. Only the names change, so presets work the same with or without it; the
preset builder's Real names box (ticked by default) matches. A preset made before you switched keeps the names saved in it (its footswitch labels): reload the block, or open it in the preset builder with Real names ticked and send it back. The full table is in `tools/real_names.py`. The product names are
trademarks of their owners, used only to say which gear each Line 6 model is based on; none of them is associated
with or endorses this project or Line 6's models.

**Master Volume** (in every build): Global Settings → Ins/Outs gets
a Master Volume knob, row 2 after Send/Retrn2. It sets the level of everything the unit outputs, for every preset,
from 0 % to 100 % in 1 % steps (the HX Stomp's own master volume, which the HX Effects firmware has but never shows).
Pressing the knob sets 100 %. The setting is kept through power cycles; if the saved value is missing or 0 %, the
unit starts at 100 %, so it never starts silent. The percentage is the output gain: if the unit applies it linearly
(not measured yet), 50 % is about −6 dB, 25 % about −12 dB, 10 % about −20 dB. For one preset quieter than the others, put a Gain or Volume block at the end of its
chain instead.

**Master Volume shortcut** (in every build): hold MODE and press FS3 to jump to
Master Volume in Global Settings, ready to turn on the second knob. Press MODE again (alone or with FS3) to go back
to the screen you came from. MODE works like a shift key: press it first. FS3 then doesn't switch its block, and
MODE doesn't change between Stomp and Preset mode when you let go. If FS3 goes down first, it does its normal job.
Without MODE, FS3 and MODE work as before; MODE + TAP is still all-bypass, and holding MODE for about a second still
opens Pedal Edit.

**Global EQ** (in every build): the HX Stomp's Global EQ, for every preset. It's a
Parametric EQ at the very end of the chain, after your blocks and before Master Volume. It doesn't take one of the 9
block places and doesn't show in presets or HX Edit. Its controls are five more screens on Global Settings → Ins/Outs
after Master Volume (step through them with the right button), in the Stomp's band order:

| Screen | Knob 1 | Knob 2 | Knob 3 |
|---|---|---|---|
| 3 | EQ On/Off | Low Cut | High Cut |
| 4 | Low Freq | Low Q | Low Gain |
| 5 | Mid Freq | Mid Q | Mid Gain |
| 6 | High Freq | High Q | High Gain |
| 7 | EQ Level | Reset EQ | |

The knobs work and read like the EQ block's (Hz, kHz, dB). Pressing a knob resets it; pressing Reset EQ puts the
whole EQ back to on and flat. Settings are kept through power cycles: the unit saves a few seconds after a change,
so wait a moment before switching off (or press Save). It starts on and flat, which sounds the same as no EQ. A
preset with all nine blocks after the merge point uses the EQ's place, so it plays without the EQ until the next
power-up. The DSP meter doesn't count the EQ (about 3 %).

**Capture names** (in every build): NAM A2 Lite's Model knob shows the name of the User IR slot it points at,
instead of the slot number, on the block's edit screen and in Pedal Edit. Names are cut to 9 characters, so put
what tells your captures apart first ("JCM800 Crunch" shows as "JCM800 Cr"); an empty slot shows `<EMPTY>`. The
name is the one the slot got when the capture was imported (HX Edit's Impulses tab, or `ir_upload.py put … NAME` /
`rename`). Only what is shown changes: presets still store the slot number, and renaming a slot renames it in every
preset that uses it. HX Edit still shows numbers.

**Input gate** (in every build): a noise gate on your input, for every preset, like the HX Stomp's Input block gate.
It's a Noise Gate right after the input, before your first block, so it cuts noise from your guitar and pedals
without cutting delay and reverb tails. It doesn't take one of the 9 block places and doesn't show in presets or HX
Edit. Its controls are one more screen on Global Settings → Ins/Outs, after the Global EQ:

| Screen | Knob 1 | Knob 2 | Knob 3 |
|---|---|---|---|
| 8 | Gate On/Off | Gate Thresh (−96 to 0 dB) | Gate Decay (10 to 1000 ms) |

It starts off (−48 dB, 500 ms when you switch it on). Pressing a knob resets it. Settings are kept through power
cycles, saved a few seconds after a change like the EQ's. Blocks you place before the split keep their order, after
the gate. A preset with all nine blocks before the split uses the gate's place, so it plays without the gate until
the next power-up.

**Input gate per preset** (test image, not in `build.py` yet: `tools/gatepreset_patch.py` on a build with the input
gate): the gate's three settings are saved in each preset and come back when it loads, instead of one setting for
every preset. Set the gate on Ins/Outs screen 8, then save the preset (turning a gate knob doesn't mark the preset
as edited, so save it yourself). A preset saved without gate settings, or made in HX Edit, plays with the gate off.
At power-up the startup preset's settings win. HX Edit opens and backs up these presets, but a preset imported
through HX Edit loses its gate settings: set them again on the unit and save. Stock firmware ignores the extra
settings.

## Limits

- HX Edit can't edit NAM, the amps, the cabs or the effects ("code −8200"): use the unit or the preset builder. IR
  import works.
- NAM's Model knob reaches User IR slots 1–21. Presets store the slot number, not the capture.
- Only 3-channel A2 Lite captures fit.
- Amps and preamps: three per preset at most, together.
- Cabs: two cab blocks per preset; no dual cabs.
- With one NAM in each path of a split, the bottom path is quieter.
- Doom Chug's Chug knob does little except lower the level.

## Recovery

**The unit won't start** ("Boot Failure", stuck on the splash screen, or dark): put it back on stock. The build never
touches the bootloader, and your presets, IRs and settings survive.

1. Close HX Edit and anything else using the unit over USB. Power the unit off, USB still connected.
2. Hold the **right arrow (>)** button and power on; keep holding about three seconds.
3. Use the **Rescue** section at the bottom of the [setup page](https://scottlynn73.github.io/hx-effects-nam-lite/),
   or Line 6 Updater: select the HX Effects, **Choose File**, pick the stock `HX_Effects_v3.80.0_0xd97239907.hxf`,
   let it finish, then power-cycle.

If Updater doesn't see the unit, try another USB port or cable (no hub) and hold **>** longer. A failed flash can
simply be retried. Line 6's own guide: [reset procedures](https://kb.line6.com/helix-rack-lt-fx-stomp-reset-procedures-and-troubleshooting-tricks).

**A preset locks the unit up**: switch it off and on; if it locks again while starting, hold **FS4 + FS5** as you
switch it on (it starts on 1A, Global Settings reset, presets kept). The preset builder's *If a preset locks up the
unit* has the full steps.

## Manual install

For people happy with a terminal: macOS or Linux (on Windows, build under WSL and flash with Line 6 Updater),
Python 3.10+ and `make` with a C compiler (`xcode-select --install` on a Mac, `build-essential` on Linux).

1. **Get the repo**, and run every command below from its folder:
   ```
   git clone https://github.com/scottlynn73/hx-effects-nam-lite.git && cd hx-effects-nam-lite
   ```
2. **Get the stock firmware**: at <https://line6.com/software/> pick *HX Effects* → *Firmware* → **3.80.0**. Check
   `md5 -q <file>` (macOS) or `md5sum <file>` (Linux) prints `7c2ebdf1bffb6bcc5f89dda97f91e40c`, and put it in
   `firmware/` keeping its name. Get **Line 6 Updater** from the same page.
3. **Set up Python** once (then `source .venv/bin/activate` in every new terminal):
   ```
   python3 -m venv .venv && source .venv/bin/activate
   pip install numpy unicorn==2.1.4 capstone==5.0.9 pyusb libusb-package
   ```
4. **Build**: `python build.py nam`, `amps` or `full` (NAM + Amps + Effects), into `build/`. It takes a few
   minutes (the full one about ten) and prints the MD5 and the flash command. Every build has the real gear names,
   nocaseguy's faster DSP code (with lower DSP charges for the blocks it makes lighter), Master Volume, its MODE +
   FS3 shortcut, the Global EQ, the capture names and the input gate.
   Flash only an image that ends `verified ALL OK`.
5. **Back up** your presets and IRs in HX Edit, then close HX Edit.
6. **Flash** with Line 6 Updater (**Choose File** → your image), or `python tools/flash.py flash build/<image>.hxf`
   (type `flash` to confirm; it waits for the unit to boot, about two minutes).
7. **Load captures**: `python tools/nam2ir.py "My Amp.nam" -o "My Amp.wav" --match` (`--match` levels captures to
   the same loudness), then import the `.wav` into a User IR slot 1–21 in HX Edit's Impulses tab (switch to a preset
   with no NAM block first), or send it with `python tools/ir_upload.py put 5 "My Amp.wav"` (`list`, `rename`,
   `copy`, `delete` and `get` do the rest). Demo captures, already converted, are in `captures/`.

## Disclaimer

**Everything here is provided "as is", without warranty of any kind**, express or implied, including any warranty
that it works, is fit for a particular purpose, or won't damage your equipment or data.

**Using it is entirely your own decision and your own responsibility.** That covers building or installing modified
firmware, using the setup page or the preset builder, sending presets or IRs to your unit, and anything else in this
repository. You are responsible for checking what you install and for backing up your presets, IRs and settings
first.

**To the fullest extent permitted by law, the author and contributors accept no liability** for any loss or damage of
any kind arising from using, or being unable to use, this repository, the web pages or anything built with them.
That includes damage to your HX Effects or any other equipment, a unit that won't start, lost or corrupted presets,
IRs or settings, hearing damage or harm from unexpected or loud sounds, a voided warranty, and any direct, indirect,
incidental or consequential loss. If you don't accept this, don't use it.

Nothing here is affiliated with, endorsed by or supported by Line 6 or Yamaha Guitar Group; don't ask them for help
with a modified unit. The GPL‑3.0 licence's own "no warranty" and "limitation of liability" terms (sections 15 and 16)
also apply.

## Copyright notice

**No Line 6 / Yamaha Guitar Group code or firmware is in this repository, and none is distributed with it.**

- The repository contains original work: Python tools, a SHARC assembler and simulator, a NAM kernel written from
  scratch in SHARC assembly, the two web pages, and documentation, released under the GPL‑3.0 as the upstream
  project is.
- The one piece of Line 6 data is factual and extracted, not copied: the preset builder's model list
  (`tools/preset-builder/fw-catalog.js`, generated by `make_catalog.js`) holds each model's name, knob names and
  ranges and DSP cost, so the page can build presets the unit accepts. No Line 6 file, code or firmware bytes are
  in it.
- Drum Chapel's Acoustic kit plays five drum hits from **Naked Drums** by Wilkinson Audio, licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (the SFZ release,
  [sfzinstruments/WilkinsonAudio.NakedDrums](https://github.com/sfzinstruments/WilkinsonAudio.NakedDrums)): mixed
  from its mics, trimmed, resampled to 24 kHz and stored as 8‑bit mu‑law in `effects/drumchapel/samples_data.h`.
- The stock HX Effects firmware is **not** included. Each user gets their own copy from Line 6's download site
  under Line 6's terms; the build reads it on their own computer. `.gitignore` excludes the firmware, the build
  output and every `.hxf` and `.l6ia` file.
- The build output is Line 6's firmware with modifications, a derivative of their copyrighted work: **don't
  redistribute it** (no uploading, sharing or posting the built `.hxf`). Each person builds their own.
- "Line 6", "Helix", "HX Effects", "HX Edit" and "Line 6 Updater" are trademarks of Line 6, Inc. / Yamaha Guitar
  Group, Inc., used only to identify the product. "Neural Amp Modeler" and "NAM" refer to Steven Atkinson's
  open‑source project. This project is not affiliated with, endorsed by or supported by any of them.
- The tools let an owner run software of their choosing on hardware they own, for personal, non‑commercial use. No
  copy protection, signing or encryption is bypassed: the firmware container uses checksums only, which the tools
  recompute. The offsets and formats documented here come from inspecting the publicly downloadable firmware file.
- Modifying your unit's firmware may void its warranty and is entirely at your own risk: see the
  [Disclaimer](#disclaimer).

If you represent Line 6 or Yamaha Guitar Group and believe any part of this repository infringes your rights, open
an issue or contact the maintainer and it will be addressed promptly.

*This notice describes what the repository contains and how it is meant to be used; it is not legal advice, and the
maintainer is not a lawyer.*

## Thanks

This project exists because of **[nocaseguy](https://github.com/nocaseguy)** and
**[hx-stomp-nam-lite](https://github.com/nocaseguy/hx-stomp-nam-lite)**. Everything hard here is theirs: the NAM A2
Lite kernel written from scratch in SHARC assembly, the SHARC assembler and cycle‑accurate simulator with the
bit‑exact reference check, the `.hxf`/L6IA container tools, the idea of smuggling a capture's weights through a User
IR slot, and the whole reverse‑engineering of how the Helix firmware builds a block from its model table, graph
library and DSP boot stream. The HX Effects port is a few hundred lines of offsets and workarounds on top of that
foundation; without it there would have been nothing to port. Thank you. The faster amp, drive and reverb code in
every build is nocaseguy's too: their bit-exact rewrites of the stock DSP routines (their patch list is in
`tools/dsp_opt/`), carried across to the HX Effects' memory layout.

Live editing in the [preset builder](https://scottlynn73.github.io/hx-effects-nam-lite/preset-builder/), where knobs
and block on/off stay in sync between the browser and the unit, is the work of
**[GreyFettle](https://github.com/greyfettle)** ([pull request
6](https://github.com/scottlynn73/hx-effects-nam-lite/pull/6)). Thank you for building it and sharing it.

The NAM audition page uses the [TONE3000](https://www.tone3000.com) API: the tones, captures and pictures are
TONE3000's and their creators', loaded in your browser at the time and never stored in this repo or on its website.
Thank you to TONE3000 for the API and to the creators for sharing their captures.

Drum Chapel's Acoustic kit is [Naked Drums](https://github.com/sfzinstruments/WilkinsonAudio.NakedDrums) by
Wilkinson Audio (CC BY 4.0), converted to SFZ by kinwie. Thank you for making it free.

## Licence

Copyright © 2026 [scottlynn73](https://github.com/scottlynn73), owner and maintainer of this repository; the parts
taken from hx-stomp-nam-lite remain © their author (see `NOTICE`). GPL‑3.0‑or‑later, as the upstream project, for the tools, pages and documentation. No Line 6 code or firmware is
included; the preset builder's extracted model list is described in the copyright notice. The demo captures in
`captures/` are my own and may be used freely.
