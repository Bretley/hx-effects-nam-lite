#!/usr/bin/env python3
"""One command for each HX Effects build. Each builds the image, then checks it with the repo's verifier;
only an image that ends "ALL OK" should be flashed.

usage: python3 build.py nam|amps|full [--quick] [--flat-tuner] [--cabs all|none] [--dsp-opt PATCH.json] [--fx-gate]
                         [--fx-eq] [--no-nam] [--no-global-eq] [--no-input-gate] [-- extra options for the builder]

  nam    NAM A2 Lite + Click                                   -> build/HX_Effects_v3.80.0_NAM.hxf
  amps   NAM A2 Lite + Click + 111 amps + 112 preamps + 41 cabs -> build/HX_Effects_v3.80.0_NAM_Amps.hxf
  full   NAM A2 Lite + Click + amps + preamps + the effects     -> build/HX_Effects_v3.80.0_NAM_Amps_Effects.hxf
         (Bolt, Rocket!, Garrrry Tank, Quality Polis, Bam Crusher, Doom Chug, Drum Chapel, ...)

nam and amps use build_nam_click.py --nam-host regal, full uses build_all.py; amps and full then add the amps
and preamps (build_amps.py --set all --preamps all: Distortion > Amps, EQ > Preamps; checked by tools/verify_amps.py, with the USB log reader tools/memwin.py),
then the 41 legacy single cabs (--cabs all: EQ > Cabs, two cab blocks per preset; checked by
tools/verify_cabs.py against the amps image). --cabs none leaves them out: the image is then byte for byte the
one built before the cabs existed.

NAM sits on the mono Regal Bass DI (Distortion > Mono) in both, so a cab IR can follow it.
Every image's tuner shows sharps (A#) instead of flats (Bb) (tools/tuner_sharps.py, checked); --flat-tuner keeps
the stock flats.
Every flavour shows each block based on real gear under that gear's name (Mandarin Rocker as "OrangeRockerverb",
Scream 808 as "Ibanez TS808"; tools/real_names.py, checked: only the names change). Presets are unaffected: a
preset stores its blocks by model, never by name.
Every flavour has nocaseguy's bit-exact DSP rewrites, ported to the HX Effects by tools/dsp_opt_port.py (43 groups:
amps, distortion, shared kernels, ISA reverbs; proven in ssim by tools/dsp_opt_prove.py; tools/dsp_opt_apply.py
checks them), then lower DSP charges for the 477 blocks the rewrites made lighter (tools/fair_costs.py, checked:
only those charges change). His patch list is tools/dsp_opt/patch.json (from his repo, branch dsp-opt-patch-list;
see tools/dsp_opt/README.md); --dsp-opt PATH reads another copy.
Every flavour also has (since 2026-12-05; each checked byte by byte and run in an ARM emulator):
- Master Volume in Global Settings > Ins/Outs, row 2 after Send/Retrn2: the App model's masterVolume (global 157),
  0..100 % in 1 % steps, saved and restored at power-up (a missing or bad saved value gives 100 %;
  tools/mastervol_patch.py).
- Its shortcut: hold MODE and press FS3 to open Global Settings at Master Volume; MODE (or MODE + FS3) goes back.
  FS3's own action and MODE's release are held back for the combo only (tools/mvcombo_patch.py).
- A Global EQ (Parametric EQ, stereo) at the very end of the chain, outside the 9 block places, with the HX Stomp's
  controls as five more screens on Ins/Outs after Master Volume (On/Off, Low Cut, High Cut | Low, Mid, High: Freq,
  Q, Gain | Level, Reset EQ), saved with the DSP globals, starting on and flat (tools/globaleq_settings_patch.py).
- Capture names: NAM A2 Lite's Model knob shows the User IR slot's name (9 characters) or <EMPTY> instead of the
  slot number, on the block edit screen and in Pedal Edit; display only (tools/namnames_patch.py).
- An input gate (Noise Gate, stereo) straight after the input, before every block, outside the 9 block places, with
  Gate On/Off, Threshold and Decay as a row on Ins/Outs after the EQ, saved with the DSP globals, starting off
  (tools/inputgate_patch.py, since 2026-12-07).
Opt-in, --fx-gate (works on the unit; docs/fx-loop-gate-findings.md): a noise gate built into the FX Loop
and Return blocks, Gate (Off by default), Threshold and Decay knobs after each block's own, gating what comes back from
the loop before the block's Return level and Mix (tools/fxgate_patch.py, a port of HXtra's FX Loop Noise Gate; the
image's name ends _FxGate).
Opt-in, --fx-eq (full only; works on the unit): a 10-band graphic EQ built into the FX Loop and Return blocks,
on what comes back from the loop, after the gate if --fx-gate (tools/fxeq_patch.py, name ends _FxEQ). It needs about
880 words: Block 3 has them with --no-nam; with NAM the EQ goes in Block 2's gap below NAM's code (not yet played).
--no-nam (full only): NAM A2 Lite left out (its host, the Regal Bass DI, stays stock), freeing its Block 3 room
(build_all.py --no-nam; the capture-names patch is skipped). The image's name is HX_Effects_v3.80.0_Amps_Effects_NoNam...
Before the build, build_effects.py and build_click.py make the single NAM and Click images the verifiers
compare against; --quick skips them when they already exist. Options after -- go to the builder, e.g.
`python3 build.py full -- --with commander` (fewer effects) or `python3 build.py nam -- --nam-host ir`.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
MODES = {      # builder, its verifier, add the amps, final file name
    'nam': (['build_nam_click.py', '--nam-host', 'regal'], 'tools/verify/verify_nam_click.py', False, 'NAM'),
    'amps': (['build_nam_click.py', '--nam-host', 'regal'], 'tools/verify/verify_nam_click.py', True, 'NAM_Amps'),
    'full': (['build_all.py'], 'tools/verify/verify_all.py', True, 'NAM_Amps_Effects'),
}
DSP_OPT_PATCH = os.path.join(HERE, 'tools', 'dsp_opt', 'patch.json')   # nocaseguy's patch list (tools/dsp_opt/README.md)
REFS = [('build_effects.py', 'build/HX_Effects_v3.80.0_NAM_A2_Lite.hxf'),
        ('build_click.py', 'build/HX_Effects_v3.80.0_Click.hxf')]


def step(args, quiet=True):
    print('$ python3 ' + ' '.join(args), flush=True)
    r = subprocess.run([PY, *args], cwd=HERE, capture_output=True, text=True)
    if r.returncode:
        sys.stdout.write(r.stdout[-4000:])
        sys.stderr.write(r.stderr[-4000:])
        sys.exit(f'build.py: {args[0]} failed')
    if not quiet:
        sys.stdout.write(r.stdout)
    return r.stdout


def main():
    argv = sys.argv[1:]
    extra = argv[argv.index('--') + 1:] if '--' in argv else []
    argv = argv[:argv.index('--')] if '--' in argv else argv
    if not argv or argv[0] not in MODES or '-h' in argv or '--help' in argv:
        sys.exit(__doc__)
    mode = argv[0]
    cabs = argv[argv.index('--cabs') + 1] if '--cabs' in argv else 'all'
    if cabs not in ('all', 'none'):
        sys.exit('build.py: --cabs takes all or none')
    builder, verifier, amps, final = MODES[mode]
    no_nam = '--no-nam' in argv
    if (no_nam or '--fx-eq' in argv) and mode != 'full':
        sys.exit('build.py: --no-nam and --fx-eq go with full')
    if no_nam:
        builder = builder + ['--no-nam']
        final = 'Amps_Effects_NoNam'
    if '--hostprobe' in extra:                       # the diagnostic image keeps its own name
        final += '_HostProbe'
    if '--dsprig' in extra:
        final += '_DspRig'
    for _amp, _tag in (('claudia', '_Claudia'), ('friedegg', '_FriedEgg'), ('twofold', '_Twofold')):
        if '--with' in extra and _amp in extra[extra.index('--with') + 1].split(','):
            final += _tag
    for script, image in REFS:
        if '--quick' in argv and os.path.isfile(os.path.join(HERE, image)):
            print(f'(--quick: using the existing {image})')
            continue
        step([script])
    if '--nam-host' in extra and '--nam-host' in builder:   # an option given after -- replaces the mode's own
        k = builder.index('--nam-host')
        builder = builder[:k] + builder[k + 2:]
    log = step(builder + extra)
    man = next((ln.split('manifest', 1)[1].strip() for ln in log.splitlines() if ln.startswith('[+] manifest')), None)
    out = next(ln.split('Done:', 1)[1].strip() for ln in log.splitlines() if ln.startswith('Done:'))
    report = step([verifier] + ([man] if man else []), quiet=False)
    rel = os.path.relpath(out, HERE)
    if 'ALL OK' not in report.splitlines()[-1]:
        sys.exit(f'\nbuild.py: {rel} FAILED verification: do not flash it.')
    if amps:
        log = step(['build_amps.py', '--set', 'all', '--preamps', 'all'] + (['--cabs', 'all'] if cabs == 'all' else [])
                   + ['--base-file', rel, '--base-check', verifier] + ([man] if man else []))
        amps_man = next(ln.split('verify_amps.py', 1)[1].strip() for ln in log.splitlines() if 'verify_amps.py' in ln)
        out = os.path.join(HERE, next(ln.split('Done:', 1)[1].strip() for ln in log.splitlines() if ln.startswith('Done:')))
        report = step(['tools/verify_amps.py', amps_man], quiet=False)
        rel = os.path.relpath(out, HERE)
        if 'ALL OK' not in report.splitlines()[-1]:
            sys.exit(f'\nbuild.py: {rel} FAILED verification: do not flash it.')
        if cabs == 'all':
            cabs_man = next(ln.split('verify_cabs.py', 1)[1].strip() for ln in log.splitlines() if 'verify_cabs.py' in ln)
            out = os.path.join(HERE, next(ln.split('Done with cabs:', 1)[1].strip() for ln in log.splitlines() if ln.startswith('Done with cabs:')))
            report = step(['tools/verify_cabs.py', cabs_man], quiet=False)
            rel = os.path.relpath(out, HERE)
            if 'ALL OK' not in report.splitlines()[-1]:
                sys.exit(f'\nbuild.py: {rel} FAILED verification: do not flash it.')
    if '--flat-tuner' not in argv:                   # the tuner shows sharps (A#), not flats (Bb): tools/tuner_sharps.py
        log = step(['tools/tuner_sharps.py', os.path.relpath(out, HERE)], quiet=False)
        if 'ALL OK' not in log.splitlines()[-1]:
            sys.exit('\nbuild.py: the tuner patch FAILED its check: do not flash it.')
        out = os.path.join(HERE, log.splitlines()[-3].strip())
    # real-world names (tools/real_names.py): in every flavour (since 2026-12-05)
    log = step(['tools/real_names.py', os.path.relpath(out, HERE)], quiet=True)
    lines = log.splitlines()
    print('\n'.join(ln for ln in lines if not ln.startswith('    ')))
    if 'ALL OK' not in lines[-1]:
        sys.exit('\nbuild.py: the real-names patch FAILED its check: do not flash it.')
    out = os.path.join(HERE, lines[-3].strip())
    # nocaseguy's DSP rewrites, ported (tools/dsp_opt_apply.py), then the fair charges (tools/fair_costs.py): in every
    # flavour (since 2026-12-05). His patch list: tools/dsp_opt/patch.json (or --dsp-opt PATH).
    patch = os.path.abspath(argv[argv.index('--dsp-opt') + 1]) if '--dsp-opt' in argv else DSP_OPT_PATCH
    if not os.path.isfile(patch):
        sys.exit(f'build.py: the DSP rewrites need nocaseguy\'s patch list, {patch} is missing')
    log = step(['tools/dsp_opt_apply.py', os.path.relpath(out, HERE), '--patch', patch], quiet=False)
    if 'ALL OK' not in log.splitlines()[-1]:
        sys.exit('\nbuild.py: the DSP rewrites FAILED their check: do not flash it.')
    out = os.path.join(HERE, log.splitlines()[-3].strip())
    log = step(['tools/fair_costs.py', os.path.relpath(out, HERE)], quiet=True)
    lines = log.splitlines()
    print('\n'.join(ln for ln in lines if not ln.startswith('    ')))
    if 'ALL OK' not in lines[-1]:
        sys.exit('\nbuild.py: the charge patch FAILED its check: do not flash it.')
    out = os.path.join(HERE, lines[-3].strip())
    # Master Volume, its MODE + FS3 shortcut, the Global EQ, the capture names (since 2026-12-05) and the input
    # gate (since 2026-12-07): in every flavour, in this order
    for tool, what in (('tools/mastervol_patch.py', 'master volume'), ('tools/mvcombo_patch.py', 'switch combo'),
                       ('tools/globaleq_settings_patch.py', 'Global EQ'), ('tools/namnames_patch.py', 'capture names'),
                       ('tools/inputgate_patch.py', 'input gate')):
        if no_nam and tool == 'tools/namnames_patch.py':
            continue
        if (tool == 'tools/globaleq_settings_patch.py' and '--no-global-eq' in argv) or \
                (tool == 'tools/inputgate_patch.py' and '--no-input-gate' in argv):
            continue                                 # test builds: frees the DSP slot it holds (fx.9 / fx.10)
        log = step([tool, os.path.relpath(out, HERE)], quiet=True)
        lines = log.splitlines()
        print('\n'.join(lines[:-3]))
        if 'ALL OK' not in lines[-1]:
            sys.exit(f'\nbuild.py: the {what} patch FAILED its check: do not flash it.')
        out = os.path.join(HERE, lines[-3].strip())
    if '--fx-gate' in argv:                          # opt-in: the FX Loop / Return gate (tools/fxgate_patch.py)
        log = step(['tools/fxgate_patch.py', os.path.relpath(out, HERE)], quiet=True)
        lines = log.splitlines()
        print('\n'.join(ln for ln in lines[:-3] if not ln.startswith('  ok ')))
        if 'ALL OK' not in lines[-1]:
            sys.exit('\nbuild.py: the FX Loop gate patch FAILED its check: do not flash it.')
        out = os.path.join(HERE, lines[-3].strip())
        final += '_FxGate'
    if '--fx-eq' in argv:                            # opt-in: the FX Loop / Return 10-band EQ (tools/fxeq_patch.py)
        log = step(['tools/fxeq_patch.py', os.path.relpath(out, HERE), '--manifest', man], quiet=True)
        lines = log.splitlines()
        print('\n'.join(ln for ln in lines[:-3] if not ln.startswith('  ok ')))
        if 'ALL OK' not in lines[-1]:
            sys.exit('\nbuild.py: the FX Loop EQ patch FAILED its check: do not flash it.')
        out = os.path.join(HERE, lines[-3].strip())
        final += '_FxEQ'
    final += '_NoGEQ' if '--no-global-eq' in argv else ''
    final += '_NoInGate' if '--no-input-gate' in argv else ''
    named = os.path.join(HERE, 'build', f'HX_Effects_v3.80.0_{final}.hxf')
    shutil.copyfile(out, named)
    out, rel = named, os.path.relpath(named, HERE)
    md5 = hashlib.md5(open(out, 'rb').read()).hexdigest()
    print(f'\n{mode}: {rel}\nMD5 {md5}, verified ALL OK\n'
          f'Flash: python tools/flash.py flash {rel}   (or Line 6 Updater: Choose File)')


if __name__ == '__main__':
    main()
