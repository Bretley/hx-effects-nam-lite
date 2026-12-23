#!/usr/bin/env python3
"""Amp slot trim (a test build): give back the room the three amp slots reserve for amp+cab models HX Effects never loads.

The amp slots fx.13..15 are effect harnesses (composite 0x600004, 942 DM / 486 PM of its own) whose top-level member
records (Blob 0, words 13..14) reserve 1,884 DM / 780 PM. Read live on the unit (every amp and preamp, alone, with
cabs, two amps, cab before amp), no model writes past +1,438 DM / +510 PM of its slot: the top 446 DM / 270 PM
(about a cab's container, 454 / 274) is room for the amp+cab models of the bigger units. This build lowers those
members' words 13 and 14 and the header totals (words 3, 4) by TRIM_DM / TRIM_PM each. Nothing else changes: no
composite, no renumbering, Blob 0 keeps its length. The heaps are carved in member order, so the members after
fx.13 (fx.14, fx.15, the looper ...) get their room lower down and the freed words collect at the heaps' tops.

Amp+cab blocks (preset kind 18) DO load on HX Effects when sent over USB and use the trimmed room (2026-12-22): never
load an amp+cab preset on a trimmed image. HX Edit and the unit can't make them, so the unit's own flow never does.

usage: python3 tools/ampslot_patch.py BASE.hxf [SLOTS]       (default fx.13,fx.14,fx.15) -> build/<base>_AmpTrim.hxf
env: TRIM_DM (446), TRIM_PM (269: amps write 0 into PM +510, seen only with markers)

Checks: only Entry 4 differs, and in it only Blob 0; in Blob 0 only words 3, 4 and the trimmed members' words 13, 14;
the header totals equal the members' sums (+32 DM); the base layout ends at the heaps' ends; every archive checksum holds.
"""
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
from slotshrink_patch import words, pack, blobs, slot_members, layout, totals_ok, HEAP1, HEAP2, STOCK  # noqa: E402

TRIM_DM = int(os.environ.get('TRIM_DM', '446'))
TRIM_PM = int(os.environ.get('TRIM_PM', '269'))
HARNESS = 0x600004


def main():
    args = sys.argv[1:]
    if not args or len(args) > 2 or args[0] in ('-h', '--help'):
        sys.exit(__doc__)
    names = (args[1] if len(args) == 2 else 'fx.13,fx.14,fx.15').split(',')
    base = os.path.abspath(args[0])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    sm = slot_members(bytes(pa.get_entry_swapped(arc, 3)))
    members = [sm[s] for s in names]
    w4 = words(bytes(pa.get_entry_swapped(arc, 4)))
    ln0, off0 = blobs(w4)[0]
    b0 = w4[off0:off0 + ln0]
    b0n = list(b0)
    o = b0[11]
    for m in members:
        r = o + 20 * m
        assert b0[r + 6] == HARNESS and b0[r + 13] == 1884 and b0[r + 14] == 780, f'member {m} is not a stock amp slot'
        b0n[r + 13] -= TRIM_DM
        b0n[r + 14] -= TRIM_PM
        b0n[3] -= TRIM_DM
        b0n[4] -= TRIM_PM
    w4n = w4[:off0] + b0n + w4[off0 + ln0:]
    out_arc, _, _ = l6ia.rebuild_archive(arc, {4: pack(w4n)})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_AmpTrim.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}_AmpTrim.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    ok = True

    def check(c, m):
        nonlocal ok
        ok &= bool(c)
        print(('  ok   ' if c else '  FAIL ') + m)
    new_arc = pa.load_l6ia_from_any(out)[0]
    po, pn = l6ia.parse(arc), l6ia.parse(new_arc)
    raw = lambda img, p, k: img[p[k]['payload_off']: p[k]['payload_off'] + p[k]['payload_len']]   # noqa: E731
    check([k for k in range(len(po)) if raw(arc, po, k) != raw(new_arc, pn, k)] == [4], 'only Entry 4 differs from the base')
    wx = words(bytes(pa.get_entry_swapped(new_arc, 4)))
    check(wx[:off0] == w4[:off0] and wx[off0 + ln0:] == w4[off0 + ln0:] and len(wx) == len(w4), 'Entry 4: only Blob 0 differs')
    b0x = wx[off0:off0 + ln0]
    allowed = {3, 4} | {o + 20 * m + k for m in members for k in (13, 14)}
    check({i for i in range(ln0) if b0[i] != b0x[i]} <= allowed, 'Blob 0: only words 3, 4 and the members\' words 13, 14 differ')
    check(totals_ok(b0) and totals_ok(b0x), 'the header totals equal the members\' sums (+32 DM), on the base and the new')
    lb, db, pb = layout(b0)
    lx, dx, px = layout(b0x)
    check(db == HEAP1[1] and pb == HEAP2[1], f'base layout ends at the heaps\' ends ({db:#x}, {pb:#x})')
    print(f'  ..   freed at the heaps\' tops: DM {dx:#x}..{HEAP1[1]:#x} ({HEAP1[1] - dx} words, Block 0), '
          f'PM {px:#x}..{HEAP2[1]:#x} ({HEAP2[1] - px} words, Block 3)')
    inv = {v: k for k, v in sm.items()}
    print('  ..   moved down: ' + ', '.join(inv.get(m, f'member {m}') for m in range(len(lb)) if lb[m] != lx[m]))
    check('ALL OK' in r.stdout, 'every archive checksum holds (l6ia_verify)')
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
