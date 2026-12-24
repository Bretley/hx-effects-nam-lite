#!/usr/bin/env python3
"""reference_build.py - a "stock" reference image: Line 6's 3.80.0 plus only the memory window.

usage: python tools/reference_build.py          -> build/REF_stock_MemWin.hxf

When something breaks (a preset that will not load, a storage fault, a DSP error), it helps to know whose it is:
Line 6's, upstream's or ours. Flash this, run the same check (tools/triage.py), and compare. The memory window
(tools/memwin_patch.py: PEEK/POKE over USB on the USB core, and a HardFault record) changes nothing the app does,
and lets tools/memwin.py read the ARM's log and preset_health read the slots.
"""
import hashlib
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're')]
STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
STOCK_MD5 = '7c2ebdf1bffb6bcc5f89dda97f91e40c'


def main():
    import l6ia
    import patch_amp as pa
    import memwin_patch as mp
    if hashlib.md5(open(STOCK, 'rb').read()).hexdigest() != STOCK_MD5:
        sys.exit(f'reference_build: {STOCK} is not the stock 3.80.0 file')
    arc, _ = pa.load_l6ia_from_any(STOCK)
    e0 = mp.apply(bytes(pa.get_entry_swapped(arc, 0)))
    new, _, _ = l6ia.rebuild_archive(arc, {0: e0})
    image = os.path.join(ROOT, 'build', 'REF_stock_MemWin.l6ia')
    out = image[:-5] + '.hxf'
    os.makedirs(os.path.dirname(image), exist_ok=True)
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    ok = 'ALL OK' in r.stdout
    print(('  ok   ' if ok else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print(out, hashlib.md5(open(out, 'rb').read()).hexdigest()[:8])
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
