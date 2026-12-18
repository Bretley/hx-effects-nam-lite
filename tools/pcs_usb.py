#!/usr/bin/env python3
"""pcs_usb.py - silent PC sampling: read the heartbeat interrupt's bucket counters over USB (HOSTPROBE_HB=1 images
built with the bucket table: tools/pcs_blob.py, sent by dspsend_patch.py --blob 0x325000:TABLE.bin).
usage:
  pcs_usb.py snap OUT.json --table T.json            the counters now (with the time read)
  pcs_usb.py run OUT.json --table T.json --seconds S  two snaps S seconds apart; writes the delta
  pcs_usb.py report DELTA.json --table T.json [--top K] [--json OUT.json]
A delta: samples, and counts per bucket, between two snaps. Report: share of samples by bucket kind (isa / visa
stock function, ours, gap, below the first start) and the top K buckets with their starts. The idle loop (0x172769,
0x8CB37) is reported on its own line.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PD, NDIAG = 0x325800, 26                   # = hostprobe_kernel.py HB_PD
IDLE = (0x172769, 0x8CB37)


_R = None


def snap(table):
    global _R
    import usb_read
    n = len(json.load(open(table))['starts'])
    _R = r = _R or usb_read.Reader()                # one claim of the USB interface per process
    t0 = time.time()
    w = r.read(PD, NDIAG + n + 1)
    return dict(t=(t0 + time.time()) / 2, samples=w[7], n=w[23], counts=w[NDIAG:NDIAG + n + 1], diag=w[:NDIAG])


def delta(a, b):
    return dict(seconds=b['t'] - a['t'], samples=(b['samples'] - a['samples']) & 0xFFFFFFFF,
                counts=[(y - x) & 0xFFFFFFFF for x, y in zip(a['counts'], b['counts'])])


def report(d, table, top=20):
    t = json.load(open(table))
    starts, kinds = t['starts'], t['kinds']
    n = len(starts)
    c = d['counts']
    tot = sum(c) or 1
    by = {}
    for i, v in enumerate(c):
        k = kinds[i] if i < n else 'below'
        by[k] = by.get(k, 0) + v
    idle = sum(c[i] for i in range(n) if starts[i] in IDLE)
    print(f"{d['samples']} samples in {d.get('seconds', 0):.0f} s ({d['samples'] / max(d.get('seconds', 1), 1e-9):.0f}/s); "
          f"idle loop {100 * idle / tot:.1f}%; " + ', '.join(f'{k} {100 * v / tot:.1f}%' for k, v in sorted(by.items())))
    order = sorted(range(len(c)), key=lambda i: -c[i])[:top]
    rows = [(starts[i] if i < n else -1, kinds[i] if i < n else 'below', c[i], 100 * c[i] / tot) for i in order if c[i]]
    for s, k, v, p in rows:
        print(f'  {s:#09x} {k:5s} {v:7d} {p:5.1f}%')
    return rows


def main():
    a = sys.argv[1:]
    if len(a) < 2 or '--table' not in a:
        sys.exit(__doc__)
    table = a[a.index('--table') + 1]
    if a[0] == 'snap':
        json.dump(snap(table), open(a[1], 'w'))
        print('snap written')
    elif a[0] == 'run':
        s = float(a[a.index('--seconds') + 1])
        x = snap(table)
        time.sleep(s)
        y = snap(table)
        d = delta(x, y)
        json.dump(d, open(a[1], 'w'))
        print(f"delta: {d['samples']} samples in {d['seconds']:.1f} s")
    elif a[0] == 'report':
        d = json.load(open(a[1]))
        top = int(a[a.index('--top') + 1]) if '--top' in a else 20
        rows = report(d, table, top)
        if '--json' in a:
            json.dump(rows, open(a[a.index('--json') + 1], 'w'))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
