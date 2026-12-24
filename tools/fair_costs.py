#!/usr/bin/env python3
"""fair_costs.py - lower the DSP charge of the blocks the bit-exact rewrites made lighter (every build.py build,
after the rewrites, since 2026-12-05).

The unit decides whether a block fits a preset from its charge, the last word of its row in Entry 0's Table 1
({name index, preset id, 0, charge}; 75 units a percent of the DSP). That word is the only thing this changes, for
the models listed in COSTS, in the table the application actually uses: the stock one, or the copy the amps build
moves into Entry 0's fifth segment (tools/amps_group.py).

Where the numbers come from (2026-12-01, HANDOVER "Phase 4 sweep"): the full sweep with the rewrites
(build/dsp_load/sweep-dspopt.jsonl) against the stock sweep (sweep-noise.jsonl), each model once with noise in. A
model's worst reading over the base without the rewrites (sweep-noise plus sweep-corners, as Phase 2 used) less what
its noise reading dropped by is its estimated worst now; Phase 2's rule then gives the charge: worst / 0.70, rounded
up to 25 units, wherever that is lower than the stock charge (never raised). The table, tools/fair_costs.json
(model -> [stock charge, new charge]), holds every such model: 477 of the 678 the sweeps read (478 until Phaze Eko became Bass Guy's host). Not checked at the
corners (the user chose play tests instead): a knob setting heavier than the noise point could use more than its
charge allows here. Left out: the thirteen models our builds take over (LEFT_OUT; the sweep read our code in some,
and their charges are ours), and every model the sweep did not read.

Checks, all before anything is written: every listed model has exactly one row in the table in use, holding its
stock charge; the new charge is lower; read back, only Entry 0 differs, and in it only those charge words and the
header; every archive checksum holds (l6ia_verify); the packed .hxf unpacks to the same archive.

usage: .venv/bin/python tools/fair_costs.py BASE.hxf      writes build/<base>_FairCosts.hxf and checks it
       .venv/bin/python tools/fair_costs.py --js           writes tools/preset-builder/fair-costs.js (the same table,
                                                           for the preset builder's Lower charges box)
"""
import hashlib
import json
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
UNITS_A_POINT = 75

# model -> (stock charge, new charge), in Table 1 units
COSTS = {k: tuple(v) for k, v in json.load(open(os.path.join(ROOT, 'tools', 'fair_costs.json'))).items()}
# the stock blocks our builds take over (NAM, Click and the overlay effects): their charges are ours
LEFT_OUT = {'HD2_DelayModChorusEchoMono', 'HD2_DistRegalBassDIMono', 'HD2_DistMegaphoneMono', 'HD2_PitchTwinHarmonyMono',
            'HD2_DelaySweepEchoMono', 'HD2_DistTycoctaviaFuzzMono', 'HD2_DistBitcrusherMono', 'HD2_DM4OctaveFuzz',
            'HD2_DistXenomorphFuzzMono', 'HD2_DistPocketFuzzMono', 'VIC_DelayRatchetMono', 'VIC_PitchBoctaverMono',
            'L6PhazeEko'}   # Bass Guy's host (2026-12-22)
# a stock block a custom block takes over only when it is built in: model -> (our block, the charge it is given); the
# model is left alone when its row holds that charge (taken over), and lowered as usual otherwise
TAKEN_IF = {'HD2_AmpTweedBluesBrt': ('Claudia', 700),      # build_all.py --with claudia (CLAUDIA_COST)
            'HD2_AmpPlacaterClean': ('Fried Egg', 1000),  # build_all.py --with friedegg (FRIEDEGG_COST)
            'HD2_AmpTweedBluesNrm': ('Twofold', 1200)}    # build_all.py --with twofold (TWOFOLD_COST)


def live_table(e0):
    """(Table 1's address, row count, va -> file offset) as the application uses them."""
    import amps_group as ag
    import patch_amp as pa
    segs = pa._parse_e0_segments_any(bytearray(e0))
    fo = lambda va, n=4: pa._e0_vaddr_to_foff(segs, va, n)
    addrs = {struct.unpack_from('<I', e0, fo(va))[0] for va in ag.T1_BASE_LITS}
    assert len(addrs) == 1, f'the Table 1 references disagree: {sorted(map(hex, addrs))}'
    _, count = pa._decode_thumb_movw(e0[fo(ag.T1_COUNT_SITE[0]):][:4])
    addr = addrs.pop()
    assert struct.unpack_from('<I', e0, fo(ag.T1_END_LIT))[0] == addr + 12 * count, 'Table 1 end does not match'
    return addr, count, fo


def plan(e0, e3):
    """[(model, name index, file offset of the charge word, old, new)] and the models not in this build."""
    import patch_amp as pa
    assert not set(COSTS) & LEFT_OUT
    info = pa.parse_entry3_full(e3)
    addr, count, fo = live_table(e0)
    rows = [struct.unpack_from('<IHHI', e0, fo(addr + 12 * i, 12)) + (fo(addr + 12 * i + 8),) for i in range(count)]
    out, missing = [], []
    for model, (old, new) in sorted(COSTS.items()):
        assert new < old and new % 25 == 0, model
        try:
            idx = pa.find_model(info, model)['words'][2]
        except Exception:
            missing.append(model)
            continue
        hit = [r for r in rows if r[0] == idx]
        if not hit:
            missing.append(model)
            continue
        assert len(hit) == 1, f'{model}: {len(hit)} rows'
        if model in TAKEN_IF and hit[0][3] == TAKEN_IF[model][1] != old:
            print(f'{model}: {TAKEN_IF[model][0]} in its place (charge {hit[0][3]}), left alone')
            continue
        if hit[0][3] != old:
            raise SystemExit(f'{model}: charge {hit[0][3]} in this image, not the stock {old}; nothing written')
        out.append((model, idx, hit[0][4], old, new))
    return out, missing


def patch_e0(e0, changes):
    import l6ia
    e0 = bytearray(e0)
    for _, _, off, _, new in changes:
        struct.pack_into('<I', e0, off, new)
    return bytes(l6ia.fix_internal_crcs(bytes(e0)))


def check_image(old_arc, new_arc, changes):
    import l6ia
    import patch_amp as pa
    po, pn = l6ia.parse(old_arc), l6ia.parse(new_arc)
    raw = lambda img, q, k: img[q[k]['payload_off']: q[k]['payload_off'] + q[k]['payload_len']]
    diff = [k for k in range(len(po)) if raw(old_arc, po, k) != raw(new_arc, pn, k)]
    o0, n0 = bytes(pa.get_entry_swapped(old_arc, 0)), bytes(pa.get_entry_swapped(new_arc, 0))
    allowed = set(range(0, 0x34))
    for _, _, off, _, _ in changes:
        allowed |= set(range(off, off + 4))
    d0 = [i for i in range(len(o0)) if o0[i] != n0[i]] if len(o0) == len(n0) else None
    now, _ = plan_read(n0, bytes(pa.get_entry_swapped(new_arc, 3)))
    return [(diff == [0], 'only Entry 0 differs'),
            (d0 is not None and set(d0) <= allowed, 'Entry 0: only the listed charge words and the header changed'),
            (all(now.get(m) == new for m, _, _, _, new in changes), f'{len(changes)} blocks read back their new charge')]


def plan_read(e0, e3):
    """{model: charge} for the listed models, as the image has them."""
    import patch_amp as pa
    info = pa.parse_entry3_full(e3)
    addr, count, fo = live_table(e0)
    by_idx = {}
    for i in range(count):
        n, _, _, c = struct.unpack_from('<IHHI', e0, fo(addr + 12 * i, 12))
        by_idx.setdefault(n, []).append(c)
    out = {}
    for model in COSTS:
        try:
            idx = pa.find_model(info, model)['words'][2]
        except Exception:
            continue
        if len(by_idx.get(idx, ())) == 1:
            out[model] = by_idx[idx][0]
    return out, None


def write_js():
    import json
    out = os.path.join(ROOT, 'tools', 'preset-builder', 'fair-costs.js')
    open(out, 'w').write('// fair-costs.js - written by tools/fair_costs.py --js. Do not edit by hand.\n'
                         '// FAIR_COSTS: firmware model name -> [stock charge, charge in a build.py image (DSP rewrites + fair costs)], in\n'
                         '// Table 1 units (75 a percent). The page uses the second only where its catalogue has the first.\n'
                         f'window.FAIR_COSTS = {json.dumps({k: list(v) for k, v in COSTS.items()}, sort_keys=True)};\n')
    print(f'{os.path.relpath(out, ROOT)}: {len(COSTS)} charges')


def main():
    if sys.argv[1:] == ['--js']:
        return write_js()
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    import l6ia
    import patch_amp as pa
    base = os.path.abspath(sys.argv[1])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    e0 = bytes(pa.get_entry_swapped(arc, 0))
    changes, missing = plan(e0, bytes(pa.get_entry_swapped(arc, 3)))
    out_arc, _, _ = l6ia.rebuild_archive(arc, {0: patch_e0(e0, changes)})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_FairCosts.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}_FairCosts.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    back, _ = pa.load_l6ia_from_any(out)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    checks = check_image(arc, back, changes) + [
        (back == out_arc, 'the packed .hxf unpacks to this archive'),
        ('ALL OK' in r.stdout, 'every archive checksum holds (l6ia_verify)')]
    ok = all(c for c, _ in checks) and bool(changes)
    for c, m in checks:
        print(('  ok   ' if c else '  FAIL ') + m)
    for model, _, _, old, new in changes:
        print(f'    {model:32} {old:5} -> {new:5}  ({old / UNITS_A_POINT:4.1f}% -> {new / UNITS_A_POINT:4.1f}%)')
    if missing:
        print(f'  (not in this build: {", ".join(missing)})')
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
