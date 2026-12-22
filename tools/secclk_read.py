#!/usr/bin/env python3
"""secclk_read.py - per-section cycles of a secclk_patch.py timing image, read from the running unit over USB.

usage: python tools/secclk_read.py [SET]     SET: the point set the image was built with (default diffw)
Reads the counters twice, 3 s apart, and prints calls/s and, per section, cycles and stamps per call.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import secclk_patch as sc  # noqa: E402
import usb_read as ur  # noqa: E402


def main():
    r = ur.Reader()
    sl = sc.layout([sys.argv[1] if len(sys.argv) > 1 else 'diffw'])[0]
    n = len(sl)
    a = r.read(sc.DM0 + 4, 2 * n)
    time.sleep(3)
    b = r.read(sc.DM0 + 4, 2 * n)
    d = [(y - x) & 0xFFFFFFFF for x, y in zip(a, b)]
    calls = d[2 * (n - 1) + 1]
    print('calls/s', calls // 3)
    if not calls:
        return
    for j, (p, nm, _) in enumerate(sl):
        if j:
            print(f'{p:#x} {nm:<22} cyc/call {d[2 * j] / calls:7.0f}  stamps/call {d[2 * j + 1] / calls:4.1f}')


if __name__ == '__main__':
    main()
