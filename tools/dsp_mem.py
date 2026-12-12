#!/usr/bin/env python3
"""dsp_mem.py - read DSP memory from the Probe's Mode Mem (4) frames in a recording of the unit's output.

usage:
  dsp_mem.py decode REC.wav [--channel N]            every page found, with the words that changed between its reports
  dsp_mem.py listen --seconds S [--device D] [--channel N] [--save REC.wav]
                                                     record from an audio input (sounddevice), then decode
  dsp_mem.py diff A.wav B.wav [--channel N]          the words that differ between two recordings (say, two presets)
  dsp_mem.py wtest REC.wav [--channel N]             Mode Write (5): the write test's frames

The probe image (build_all.py --hostprobe) has "Probe" in Drum Chapel's place (Delay > Mono). With Mode at 4 (Mem)
it sends, every 3.02 s, one page of DSP memory: 26 words from a start address at a stride, the pages taken in turn
from effects/hostprobe/sharc/hostprobe_kernel.py PAGES (18 pages, about 54 s a round). The frame is the Report
frame's (input_level.py decodes it): sync, "PRBM", frames sent, page, start, stride, the idle word, 26 words, a sum.
Read only: the probe writes nothing outside its own slot in this mode.

Mode Write (5) is the one that writes: at each frame it reads 26 words (WTEST in hostprobe_kernel.py: across Block 1's
bottom, 0xAC000 + k x 983), counts the ones that no longer hold what it wrote a frame before, and writes them anew
(address XOR a key that changes every frame). Its frame: "PRBW", frames tested, bad words this frame and in all, the
words as read.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import input_level as il  # noqa: E402

MAGIC_M, MAGIC_W, NS = 0x5052424D, 0x50524257, 26
LABEL = {                                        # = hostprobe_kernel.py PAGES (and the earlier pages, for old recordings)
    0x9D31A: 'heap descriptors (1/2)', 0x9D334: 'heap descriptors (2/2)', 0x965DE: 'audio buffer pointer table',
    0x96A5A: 'heap 1 (Block 0, program DM)', 0x9B676: 'heap 4 (Block 0)', 0x9C016: 'heap 8 (Block 0)',
    0x9C998: 'heap 9 (Block 0)', 0xB2000: 'heap 5 (Block 1)', 0xE19F4: 'heap 2 (Block 3, program PM)',
    0x328000: 'heap 3 (DDR2)', 0x292E2C: 'heap 6, stock place (DDR2)', 0x30D100: 'heap 6, moved place (DDR2)',
    0x905DC: 'Block 0 region (code view + hole)', 0x965C4: 'Block 0 region, top 26 words', 0xC6F00: 'Block 2 gap: the EQ (or Block 2 top, older stride 174)',
    0xC7FE6: 'Block 2, last 26 words', 0xAC000: 'Block 1 hole (not memory)', 0xAFFE6: 'Block 1, below 0xB0000',
    0xB0000: 'Block 1, from 0xB0000', 0xC6EE8: 'Block 2: stock data end / gap start', 0xC7272: 'Block 2 gap above the EQ',
    0xC765A: 'Block 2 gap, last 26 words below NAM',
}


def frames_of(x, rate):
    return [w for w in il.decode(x, rate) if w[1] == MAGIC_M]


def pages(frames):
    """{(start, stride): [the words of each report, in order]}"""
    out = {}
    for w in frames:
        out.setdefault((w[4], w[5]), []).append(w[7:7 + NS])
    return out


def show(frames, out=print):
    if not frames:
        out('no Mem frames found (is the Probe\'s Mode at 4, and is its burst reaching the recording?)')
        return
    out(f'{len(frames)} Mem frames, idle word {il.f32(frames[-1][6]):.1f} % at the last')
    for (a, st), reps in sorted(pages(frames).items()):
        last = reps[-1]
        changed = {k for r in reps[:-1] for k in range(NS) if r[k] != last[k]}
        zeros = sum(1 for v in last if v == 0)
        out(f'\n{a:#08x} stride {st} ({LABEL.get(a, "?")}): {len(reps)} report(s), {zeros} of {NS} words zero, '
            f'{len(changed)} changed between reports')
        for row in range(0, NS, 6):
            out('  ' + '  '.join(f'{a + k * st:#08x}={last[k]:08x}{"*" if k in changed else " "}'
                                 for k in range(row, min(row + 6, NS))))


def load(path, ch):
    x, rate = il.read_wav(path)
    return frames_of(il.pick_channel(x, rate, ch), rate)


def diff(fa, fb, out=print):
    pa, pb = pages(fa), pages(fb)
    for key in sorted(set(pa) & set(pb)):
        a, st = key
        wa, wb = pa[key][-1], pb[key][-1]
        d = [k for k in range(NS) if wa[k] != wb[k]]
        out(f'{a:#08x} stride {st} ({LABEL.get(a, "?")}): {len(d)} of {NS} words differ')
        for k in d:
            out(f'    {a + k * st:#08x}: {wa[k]:08x} -> {wb[k]:08x}')
    for key in sorted(set(pa) ^ set(pb)):
        out(f'{key[0]:#08x}: in only one recording')


def wtest(path, ch, out=print):
    x, rate = il.read_wav(path)
    fr = [w for w in il.decode(il.pick_channel(x, rate, ch), rate) if w[1] == MAGIC_W]
    if not fr:
        out('no Write frames found (is the Probe\'s Mode at 5?)')
        return
    for w in fr:
        out(f'frame {w[2]}: test {w[3]}, bad words {w[4]} of {NS} (in all {w[5]}), idle {il.f32(w[6]):.1f} %; '
            f'first words {" ".join(f"{v:08x}" for v in w[7:11])}')
    last = fr[-1]
    out(f'{len(fr)} Write frames; after {last[3]} tests, {last[5]} bad words in all: '
        + ('every word held what was written (real memory, not touched by anything else)' if last[3] > 1 and last[5] == 0
           else 'see the bad counts'))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    ch = il.opt(a, '--channel', int)
    if a[0] == 'decode':
        show(load(a[1], ch))
    elif a[0] == 'wtest':
        wtest(a[1], ch)
    elif a[0] == 'diff':
        diff(load(a[1], ch), load(a[2], ch))
    elif a[0] == 'listen':
        import sounddevice as sd
        secs = il.opt(a, '--seconds', float, 60.0)
        dev = il.opt(a, '--device')
        dev = int(dev) if dev and dev.isdigit() else dev
        info = sd.query_devices(dev, 'input')
        rate = int(info['default_samplerate'])
        nch = min(2, int(info['max_input_channels']))
        print(f'recording {secs:g} s from "{info["name"]}" ({nch} channel(s), {rate} Hz)...', flush=True)
        x = sd.rec(int(secs * rate), samplerate=rate, channels=nch, dtype='float32', device=dev)
        sd.wait()
        x = x.astype(np.float64)
        if '--save' in a:
            il.write_wav(il.opt(a, '--save'), x, rate)
        if np.abs(x).max() > 0.98:
            print('warning: the recording clips: turn the Probe\'s Level down')
        show(frames_of(il.pick_channel(x, rate, ch), rate))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
