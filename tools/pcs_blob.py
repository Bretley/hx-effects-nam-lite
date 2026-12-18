#!/usr/bin/env python3
"""pcs_blob.py - the bucket table for the Probe's PC sampling (HOSTPROBE_PCS=1, hostprobe_pcs.asm), from a built image.
usage: python tools/pcs_blob.py IMAGE.hxf OUT.bin [--json OUT.json]
OUT.bin: the words for tools/dspsend_patch.py --blob 0x325000:OUT.bin: from PCS_TAB the magic, N and the N sorted bucket
starts; from PCS_D the 26 diagnostic words (8 and 11 all ones: AND accumulators) and N + 1 zero counters.
The buckets (OUT.json keeps them with their kinds, for tools/pcs_read.py):
  stock code: every function start in Entry 2's ISA (PC < 0xC0000) and internal VISA (short-word 0x100000..0x200000):
              the targets of CALL / CJUMP, and code addresses stored in the boot stream's data (registry routines,
              tables of handlers), plus the start of each code run;
  ours:       one bucket per run of the build's own ISA code (PC >= 0xC0000) and of DDR2 VISA code;
  gap:        the address after the end of every run (a PC there is in no code).
A PC below the first start counts in counter N.
"""
import json
import os
import re
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'),
                os.path.join(ROOT, 'effects', 'hostprobe', 'sharc')]
sys.path.append(os.environ.get('UPSTREAM_SHARC', 'E:/Projects/hx-stomp-nam-lite/tools/sharc'))   # visa_dis.py (upstream)
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402

PCS_TAB, PCS_D, PCS_MAGIC, PCS_MAXN = 0x325000, 0x325800, 0x50435354, 26 * 30 - 1   # = hostprobe_kernel.py


def runs(addrs):
    out = []
    for a in sorted(addrs):
        if out and a <= out[-1][1] + 1:
            out[-1][1] = a
        else:
            out.append([a, a])
    return [(a, b + 1) for a, b in out]


def buckets(img_path):
    import visa_dis as vd
    arc, _ = pa.load_l6ia_from_any(img_path)
    e = l6ia.parse(arc)[2]
    im = vd.parse_entry2(arc[e['payload_off']:e['payload_off'] + e['payload_len']])
    isa, sw = runs(im.pm), runs(im.sw)
    stock = [r for r in isa if r[1] <= 0xC0000] + [r for r in sw if 0x100000 <= r[0] < 0x200000]
    ours = [r for r in isa if r[0] >= 0xC0000] + [r for r in sw if r[0] >= 0x200000]

    def in_stock(a):
        return any(s <= a < t for s, t in stock)
    starts = {s for s, _ in stock}
    tgt = re.compile(r'\b(?:CALL|CJUMP)\b[^;]*?(0x[0-9a-f]+)')
    for s, t in stock + ours:
        ins = vd.disasm_pm(im.pm, s, t) if s < 0xC0000 or (s, t) in isa else vd.disasm(im.sw, s, t)
        for i in ins:
            m = tgt.search(i.text)
            if m and in_stock(int(m.group(1), 16)):
                starts.add(int(m.group(1), 16))
    starts |= {v for v in im.dm.values() if in_stock(v)}
    hi = PCS_D + 26 + PCS_MAXN + 1
    used = [k for k in im.dm if PCS_TAB <= k < hi] + \
        [k for k in im.sw if k >= vd.DDR_VISA and PCS_TAB <= 0x300000 + (k - vd.DDR_VISA) // 2 < hi]
    if used:
        sys.exit(f'pcs_blob: the boot stream writes {len(used)} words in {PCS_TAB:#x}..{hi:#x} (first {min(used):#x})')
    kind = {s: 'isa' if s < 0xC0000 else 'visa' for s in starts}
    for s, t in ours:
        kind[s] = 'ours'
    for s, t in stock + ours:
        kind.setdefault(t, 'gap')
    return sorted(kind.items())


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    b = buckets(a[0])
    n = len(b)
    if n > PCS_MAXN:
        sys.exit(f'pcs_blob: {n} buckets, over the {PCS_MAXN} the Probe\'s pages read')
    starts = [s for s, _ in b]
    assert all(x < y for x, y in zip(starts, starts[1:]))
    tab = [PCS_MAGIC, n] + starts
    assert PCS_TAB + len(tab) <= PCS_D
    words = tab + [0] * (PCS_D - PCS_TAB - len(tab)) + [0xFFFFFFFF if k in (8, 11) else 0 for k in range(26)] + [0] * (n + 1)
    open(a[1], 'wb').write(struct.pack('<%dI' % len(words), *words))
    if '--json' in a:
        json.dump(dict(image=os.path.abspath(a[0]), starts=starts, kinds=[k for _, k in b]),
                  open(a[a.index('--json') + 1], 'w'))
    kinds = [k for _, k in b]
    print(f'pcs_blob: {n} buckets ({kinds.count("isa")} ISA, {kinds.count("visa")} VISA, {kinds.count("ours")} ours, '
          f'{kinds.count("gap")} gaps), {len(words)} words from {PCS_TAB:#x}')


if __name__ == '__main__':
    main()
