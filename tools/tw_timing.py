#!/usr/bin/env python3
"""tw_timing.py - tripwire images (tools/tw_patch.py) on the unit: which functions fire when.

usage: python tools/tw_timing.py rearm [N]              clear the N (default 46) hit words at 0x325800 over USB
       python tools/tw_timing.py read LABEL [OUT.json]  which fired since the last rearm; appends {LABEL: [k, ...]}
                                                        to OUT.json (default build/tw_timing.json); one line out
Needs a heartbeat build (dsp_cmd write, usb_read mailbox) and a Probe preset (Pass mode) loaded.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw  # noqa: E402
import dsp_cmd as dc  # noqa: E402
import usb_read as ur  # noqa: E402

HIT = 0x325800
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))


def main():
    a = sys.argv[1:]
    if not a or a[0] not in ('rearm', 'read') or (a[0] == 'read' and len(a) < 2):
        sys.exit(__doc__)
    u = mw.Usb()
    try:
        if a[0] == 'rearm':
            n = int(a[1]) if len(a) > 1 else 46
            bad = 0
            for k in range(n):
                bad += dc.command(u, 1, HIT + k, 0) != 1
                time.sleep(0.002)
            w = ur.Reader(u=u).read(HIT, n)
            print(f'rearmed: {n - bad}/{n} acked, {sum(1 for x in w if x)} still set')
        else:
            out = a[2] if len(a) > 2 else os.path.join(ROOT, 'build', 'tw_timing.json')
            w = ur.Reader(u=u).read(HIT, 46)
            ks = [k for k, x in enumerate(w) if x]
            d = json.load(open(out)) if os.path.exists(out) else {}
            d[a[1]] = ks
            json.dump(d, open(out, 'w'), indent=1)
            print(f'{a[1]}: {len(ks)} fired {ks}')
    finally:
        u.close()


if __name__ == '__main__':
    main()
