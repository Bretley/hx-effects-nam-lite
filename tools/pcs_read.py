#!/usr/bin/env python3
"""pcs_read.py - read the Probe's PC-sampling counters (HOSTPROBE_PCS=1 images) from a recording of its Mode Mem frames.
usage:
  pcs_read.py listen --seconds S --table T.json [--device D] [--channel N] --save REC.wav [--classes C.pkl]
  pcs_read.py report REC.wav --table T.json [--channel N] [--classes C.pkl] [--top K]
  pcs_read.py delta BEFORE.wav AFTER.wav --table T.json [...]   counts between two recordings (wall clock)
T.json: tools/pcs_blob.py --json of the flashed image. Each page (the diagnostic words, then 30 pages of 26 counters)
comes round every 31 frames (about 94 s), so a recording should be at least 2 rounds (190 s): per page, the counters'
change from its first report to its last, over the frames between, gives counts per second per bucket.
Report: the diagnostic words (installed, IMASK, MODE2, TPERIOD at install, samples, IRPTL / MODE1 accumulators, the stock
tick's live count, the first PCs), the share of samples per bucket kind and, with --classes (a pickle of (sl, size,
edges, A, C) and an optional mov.pkl beside it: the static call-graph classes), per class; the top K buckets. Writes
REC.json with each bucket's rate (counts/s) for comparing scenarios.
"""
import bisect
import json
import os
import pickle
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dsp_mem  # noqa: E402

PCS_D, NS, FRAME_S = 0x325800, 26, 3.02     # = hostprobe_kernel.py; the Mode Mem frame period
DIAG = ['installed', 'IMASK', 'MODE2', 'TPERIOD', 'TCOUNT', 'LIRPTL', 'MODE1', 'samples', 'IRPTL and', 'IRPTL or',
        'MODE1 or', 'MODE1 and', 'TMZLI live', 'pc1', 'pc2', 'pc3', 'pc4', 'pc5', 'pc6', 'pc7', 'pc8', 'last pc',
        'below first', 'N', 'TCOUNT at ISR', 'max bucket']


def collect(path, ch, absolute=False):
    """{page index: [(frames sent, words)]} for the PCS pages."""
    il = dsp_mem.il
    x, rate = il.read_wav(path)
    where = []
    fr = il.decode(il.pick_channel(x, rate, ch), rate, where=where)
    t0 = os.path.getmtime(path) - len(x) / rate if absolute else 0.0
    out = {}
    for w, pos in zip(fr, where):                 # timed by place in the recording: a preset change restarts the
        a, st = w[4], w[5]                        # Probe's frame count
        if w[1] == dsp_mem.MAGIC_M and st == 1 and PCS_D <= a < PCS_D + 31 * NS and (a - PCS_D) % NS == 0:
            out.setdefault((a - PCS_D) // NS, []).append((t0 + pos / rate, list(w[7:7 + NS])))
    return out


def classes(path):
    sl, size, edges, A, C = pickle.load(open(path, 'rb'))
    mov = set()
    mp = os.path.join(os.path.dirname(path), 'mov.pkl')
    if os.path.exists(mp):
        mov = set(pickle.load(open(mp, 'rb'))[0])

    def cls(s):
        j = bisect.bisect_right(sl, s) - 1
        if j < 0:
            return '-'
        f = sl[j]
        if f >= 0x600000:
            return 'ddr2'
        return 'movable' if f in mov else 'audio' if f in A else 'control' if f in C else 'unreached'
    return cls


def report(path, table, ch=None, cls_path=None, top=25, before=None):
    t = json.load(open(table))
    starts, kinds = t['starts'], t['kinds']
    n = len(starts)
    pages = collect(path, ch, absolute=before is not None)
    if before is not None:                        # delta: each page's last report before, its first after
        pb = collect(before, ch, absolute=True)
        pages = {p: [pb[p][-1], pages[p][0]] for p in pages if p in pb}
    if not pages:
        sys.exit('pcs_read: no PCS pages in the recording (Probe in Mode Mem? the PCS image?)')
    if 0 in pages:
        d = pages[0][-1][1]
        print('diag: ' + ', '.join(f'{DIAG[k]} {d[k]:#x}' for k in (0, 1, 2, 3, 5, 6, 8, 9, 10, 11)) +
              f'; samples {d[7]}, TMZLI live {d[12]}, below first {d[22]:#x}, N {d[23]}, max bucket {d[25]}')
        print('first PCs: ' + ' '.join(f'{v:#x}' for v in d[13:21]))
        if len(pages[0]) > 1:
            (f0, a), (f1, b) = pages[0][0], pages[0][-1]
            print(f'samples/s {(b[7] - a[7]) / (f1 - f0):.1f} over {f1 - f0:.0f} s')
    rate = [None] * (n + 1)
    short = []
    for p in range(1, 31):
        reps = pages.get(p, [])
        if len(reps) < 2:
            short.append(p)
            continue
        (f0, a), (f1, b) = reps[0], reps[-1]
        dt = f1 - f0
        if dt <= 0:
            short.append(p)
            continue
        for k in range(NS):
            i = (p - 1) * NS + k
            if i <= n:
                rate[i] = ((b[k] - a[k]) & 0xFFFFFFFF) / dt
    missing = [p for p in short if (p - 1) * NS <= n]
    if missing:
        print(f'pages with under 2 reports (no rate): {missing}')
    tot = sum(r for r in rate if r)
    if not tot:
        sys.exit('pcs_read: no counts')
    cls = classes(cls_path) if cls_path else None
    by = {}
    for i, r in enumerate(rate):
        if not r:
            continue
        k = kinds[i] if i < n else 'below'
        c = cls(starts[i] & 0xFFFFFF) if cls and i < n and k in ('isa', 'visa') else k
        by[c] = by.get(c, 0) + r
    print(f'{tot:.0f} samples/s; share: ' + ', '.join(f'{c} {100 * v / tot:.1f}%' for c, v in sorted(by.items(), key=lambda x: -x[1])))
    order = sorted((i for i in range(n + 1) if rate[i]), key=lambda i: -rate[i])
    for i in order[:top]:
        s = starts[i] if i < n else -1
        c = (cls(s & 0xFFFFFF) if cls and kinds[i] in ('isa', 'visa') else kinds[i]) if i < n else 'below'
        print(f'  {s:#08x} {c:9s} {100 * rate[i] / tot:5.2f}%')
    out = os.path.splitext(path)[0] + '.json'
    json.dump(dict(table=table, rates=rate), open(out, 'w'))
    print(f'rates: {out}')


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d  # noqa: E731
    ch = int(opt('--channel')) if opt('--channel') else None
    if a[0] == 'listen':
        import numpy as np
        import sounddevice as sd
        il = dsp_mem.il
        dev = opt('--device')
        dev = int(dev) if dev and dev.isdigit() else dev
        info = sd.query_devices(dev, 'input')
        rate, nch, secs = int(info['default_samplerate']), min(2, int(info['max_input_channels'])), float(opt('--seconds'))
        print(f'recording {secs:g} s from "{info["name"]}"...', flush=True)
        x = sd.rec(int(secs * rate), samplerate=rate, channels=nch, dtype='float32', device=dev)
        sd.wait()
        x = x.astype(np.float64)
        il.write_wav(opt('--save'), x, rate)
        if np.abs(x).max() > 0.98:
            print('warning: the recording clips: turn the Probe\'s Level down')
        report(opt('--save'), opt('--table'), ch, opt('--classes'), int(opt('--top', 25)))
    elif a[0] == 'report':
        report(a[1], opt('--table'), ch, opt('--classes'), int(opt('--top', 25)))
    elif a[0] == 'delta':                         # delta BEFORE.wav AFTER.wav: the counts between the two
        report(a[2], opt('--table'), ch, opt('--classes'), int(opt('--top', 25)), before=a[1])
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
