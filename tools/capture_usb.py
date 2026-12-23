#!/usr/bin/env python3
"""capture_usb.py - read the Probe's audio capture (HOSTPROBE_CAP=1 rig images) over USB.

The Probe in Pass (Mode 1) copies every input sample into a ring in its SDRAM block and keeps running stats; its header's
address is at CAP_PTR. Needs the heartbeat (HOSTPROBE_HB=1) for reads, so a preset with the Probe must be loaded.

usage:
  capture_usb.py stats [--reset] [--watch S]    peak, RMS, biggest sample-to-sample jump, clipped samples
  capture_usb.py grab SECONDS -o OUT.wav        record SECONDS (at most the ring, ~8 s), hold the ring, read it back
  capture_usb.py stream SECONDS -o OUT.wav      read while it records, no pause (needs reads faster than 48k words/s)
  capture_usb.py listen SECONDS -o OUT.wav [--packed]
                                                the DSP pushes the samples itself (no requests; memory reads are off
                                                while it does), then fills any missed chunk from the ring; --packed:
                                                16-bit block float (one exponent per chunk of up to 192 samples, about
                                                96 dB below the chunk's loudest sample), twice the room of floats
  capture_usb.py off                            listen off (after a crash; uses the header address saved by listen)
grab freezes the ring (header word 12) while it reads; the Probe's audio keeps passing, only the recording pauses.
Reads: ~55k words/s on a HOSTPROBE_HBDIV=256 rig (the SPI frames swap ~1200 times a second, a request takes two),
~37k on the 640 Hz heartbeat; stream needs the faster one and says so if the ring laps.
WAV files are 32-bit float mono, 48 kHz, the samples exactly as the Probe saw them.
"""
import math
import os
import struct
import sys
import time

import hotpatch as hp
import dsp_cmd as dc
import memwin as mw

CAP_PTR, CAP_MAGIC = 0x327F00, 0x43415054
RATE = 48000
CHUNK = 2000
SMAGIC, SN, RP, RP_SUM = 0x5354524D, 96, 128, 103       # hostprobe_kernel.py CAP_SMAGIC, CAP_N; MB_RP, MB_RP_SUM
SMAGIC2, SN2 = 0x53545232, 192                          # CAP_SMAGIC2, CAP_N2 (packed)
SAVED = os.path.join(os.environ.get('TMP', '.'), 'capture_usb_caph.txt')


def f32(w):
    return struct.unpack('<f', struct.pack('<I', w & 0xFFFFFFFF))[0]


class Cap:
    def __init__(self):
        self.d = hp.Dsp()
        self.h = self.d.read(CAP_PTR, 1)[0]
        if not 0x80000 <= self.h < 0x100000 or self.d.read(self.h, 1)[0] != CAP_MAGIC:
            sys.exit(f'capture_usb.py: no capture header (CAP_PTR holds {self.h:#x}); a HOSTPROBE_CAP image with the '
                     'Probe in the loaded preset?')

    def head(self):
        for _ in range(20):                     # the Probe between writing the index and the count (word 21): again
            w = self.d.read(self.h, 22)
            if not w[21]:
                break
        return dict(start=w[1], size=w[2], idx=w[3], total=w[4], peak=f32(w[5]), sumsq=f32(w[6]), jump=f32(w[7]),
                    clips=w[8], n=w[10])

    def hold(self, on):
        self.d.write(self.h + 12, [1 if on else 0])

    def reset(self):
        self.d.write(self.h + 5, [0] * 6)

    def read_ring(self, start, size, idx, n):
        """the n samples before ring index idx, oldest first"""
        out, a = [], (idx - n) % size
        while n:
            k = min(n, CHUNK, size - a)
            out += self.d.read(start + a, k)
            a = (a + k) % size
            n -= k
        return out

    def set_word(self, k, v, what):
        for _ in range(8):                      # a poke can be lost when the ARM rebuilds its frames: send again
            t = int(time.time() * 1000)         # dsp_cmd's tag is the millisecond and must rise: a second command
            while int(time.time() * 1000) <= t + 1:   # in the same one is ignored, and its 'ack' is the first's
                time.sleep(0.0005)
            r = dc.command(self.d.u, 1, self.h + k, v, timeout=0.3)
            if r == 1:
                return
            time.sleep(0.002)
        raise SystemExit(f'capture_usb.py: {what}: command not acknowledged ({r})')

    def listen(self, on, packed=False):
        if on:
            open(SAVED, 'w').write(f'{self.h:#x}\n')
            self.set_word(22, 1 if packed else 0, 'format')
        self.set_word(13, 1 if on else 0, f'listen {"on" if on else "off"}')

    def chunk(self, frame):
        """(tag, first sample's number, samples as float32 bit patterns), or None"""
        w = [dc.hs(x) for x in struct.unpack('<104I', mw.peek(self.d.u, frame + 4 * RP, 4 * 104))]
        tag, mg, n, first = w[:4]
        if mg == SMAGIC:
            if not 0 < n <= SN or (sum(w[:4 + n])) & 0xFFFFFFFF != w[RP_SUM]:
                return None
            return tag, first, w[4:4 + n]
        if mg == SMAGIC2:
            m = (n + 1) // 2
            if not 0 < n <= SN2 or (sum(w[:5 + m])) & 0xFFFFFFFF != w[RP_SUM]:
                return None
            e = w[4] - (1 << 32) if w[4] >> 31 else w[4]
            step = 2.0 ** (e - 14)
            out = []
            for x in w[5:5 + m]:
                for q in ((x & 0xFFFF), (x >> 16)):
                    q = (q ^ 0x8000) - 0x8000
                    out.append(struct.unpack('<I', struct.pack('<f', q * step))[0])
            return tag, first, out[:n]
        return None

    def close(self):
        self.d.u.close()


def db(x):
    return 20 * math.log10(x) if x > 0 else float('-inf')


def show(h):
    rms = math.sqrt(h['sumsq'] / h['n']) if h['n'] else 0.0
    print(f"{h['n'] / RATE:7.1f} s  peak {db(h['peak']):6.1f} dBFS  rms {db(rms):6.1f} dBFS  "
          f"max jump {h['jump']:.4f}  clipped {h['clips']}  (ring {h['size'] / RATE:.1f} s, {h['total']} samples in all)",
          flush=True)


def wav(path, words):
    data = b''.join(struct.pack('<I', w & 0xFFFFFFFF) for w in words)
    hdr = b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 3, 1, RATE, RATE * 4, 4,
                                                                                    32)
    open(path, 'wb').write(hdr + b'data' + struct.pack('<I', len(data)) + data)


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == 'off':
        u = mw.Usb()
        h = int(open(SAVED).read(), 0)
        ok = any(dc.command(u, 1, h + 13, 0, timeout=0.3) == 1 for _ in range(8))
        print('listen off:', 'ok' if ok else 'no answer')
        return
    c = Cap()
    try:
        if a[0] == 'stats':
            if '--reset' in a:
                c.reset()
            if '--watch' in a:
                end = time.time() + float(a[a.index('--watch') + 1])
                while time.time() < end:
                    show(c.head())
                    time.sleep(1)
            else:
                show(c.head())
        elif a[0] == 'grab':
            secs, out = float(a[1]), a[a.index('-o') + 1]
            c.hold(False)
            h = c.head()
            n = int(secs * RATE)
            if n > h['size']:
                sys.exit(f"capture_usb.py: at most {h['size'] / RATE:.1f} s")
            t1 = h['total']
            time.sleep(secs + 0.2)
            c.hold(True)
            try:
                time.sleep(0.01)
                h = c.head()
                t0 = time.time()
                words = c.read_ring(h['start'], h['size'], h['idx'], n)
                lost = c.head()['total'] != h['total'] or h['total'] - t1 < n
            finally:
                c.hold(False)
        elif a[0] == 'listen':
            secs, out = float(a[1]), a[a.index('-o') + 1]
            c.hold(False)
            n = int(secs * RATE)
            arr, filled_live, seqs, torn, polls, rewinds, last_rw = [None] * n, 0, set(), 0, 0, 0, 0.0
            base, nxt, have = None, None, 0
            c.listen(True, '--packed' in a)
            t0 = time.time()
            try:
                while have < n and time.time() - t0 < secs + 10:
                    for f in dc.RX:
                        polls += 1
                        ch = c.chunk(f)
                        if ch is None:
                            torn += 1
                            continue
                        tag, first, d = ch
                        if tag in seqs:
                            continue
                        seqs.add(tag)
                        if base is None:
                            base = nxt = first
                        if first > nxt and time.time() - last_rw > 0.03:
                            # a chunk went by unseen: the DSP pushes again from the first missing sample
                            dc.command(c.d.u, 1, c.h + 14, nxt, timeout=0.004)
                            rewinds += 1
                            last_rw = time.time()
                        for k, v in enumerate(d):
                            i = first - base + k
                            if 0 <= i < n and arr[i] is None:
                                arr[i] = v
                                have += 1
                        while nxt - base < n and arr[nxt - base] is not None:
                            nxt += 1
            except KeyboardInterrupt:
                pass
            finally:
                c.listen(False)
            dt = time.time() - t0
            h = c.head()
            filled, missing, i = 0, 0, 0
            while i < n:
                if arr[i] is not None:
                    i += 1
                    continue
                k = i
                while k < n and arr[k] is None:
                    k += 1
                s0 = base + i
                if h['total'] - s0 <= h['size'] and h['total'] >= base + k:
                    arr[i:k] = c.read_ring(h['start'], h['size'], (h['idx'] - (h['total'] - (base + k))) % h['size'], k - i)
                    filled += k - i
                else:
                    arr[i:k] = [0] * (k - i)
                    missing += k - i
                i = k
            words, lost = arr, missing > 0
            print(f'listen: {len(seqs)} chunks in {dt:.1f} s ({len(seqs) / dt:.0f}/s), {polls} polls, {torn} empty or torn, '
                  f'{rewinds} rewinds; {filled} samples filled from the ring afterwards, {missing} lost; first sample {base}')
        elif a[0] == 'stream':
            secs, out = float(a[1]), a[a.index('-o') + 1]
            c.hold(False)
            h = c.head()
            n = int(secs * RATE)
            idx, total, words, lost, t0, behind = h['idx'], h['total'], [], False, time.time(), 0
            while len(words) < n:
                h = c.head()
                new = (h['total'] - total) & 0xFFFFFFFF
                if new > h['size'] - 4800:          # the writer is about to pass the reader
                    lost = True
                    break
                behind = max(behind, new)
                new = min(new, n - len(words))
                if new:
                    words += c.read_ring(h['start'], h['size'], (idx + new) % h['size'], new)
                    idx, total = (idx + new) % h['size'], total + new
                else:
                    time.sleep(0.01)
            print(f'stream: furthest behind {behind / RATE:.2f} s of the ring\'s {h["size"] / RATE:.1f} s')
        else:
            sys.exit(__doc__)
        if a[0] in ('grab', 'stream', 'listen'):
            wav(out, words)
            pk = max((abs(f32(w)) for w in words), default=0)
            print(f'{out}: {len(words)} samples ({len(words) / RATE:.2f} s), read in {time.time() - t0:.1f} s, '
                  f'peak {db(pk):.1f} dBFS{"; LOST: the ring moved during the read or had too few samples" if lost else ""}')
    finally:
        c.close()


if __name__ == '__main__':
    main()
