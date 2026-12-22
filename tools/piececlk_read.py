#!/usr/bin/env python3
"""piececlk_read.py - read a piececlk_patch.py timer table from the running unit (heartbeat build, USB mailbox).

usage: python tools/piececlk_read.py [TABLE]      TABLE: the table's DM address (PIECECLK_DM when built; default 0xC7C00)
Prints, twice 2 s apart, calls and the running mean of cycles per call (sum / 32) for the reverb routines it finds.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usb_read as ur  # noqa: E402

NAMES = {0x8e721: 'tank', 0x8e502: 'diffuser', 0x8e5d7: 'split'}


def main():
    base = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0xC7C00
    r = ur.Reader()
    w = r.read(base, 0xD0)
    for t in range(2):
        out = []
        for e, n in NAMES.items():
            if e in w:
                i = w.index(e)
                c, s = r.read(base + i + 1, 2)
                out.append(f'{n}: calls {c} mean {s / 32:.0f}')
        print('  '.join(out) or 'no known routine in the table')
        if t == 0:
            time.sleep(2)


if __name__ == '__main__':
    main()
