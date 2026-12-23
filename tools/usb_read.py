"""usb_read.py - read DSP memory over USB through the SPI frame tails (hostprobe_mbox.asm + tools/memwin_patch.py).

usage: usb_read.py ADDR N [-o FILE]     N words from DSP normal-word address ADDR (hex dump, or raw LE words to FILE)
       usb_read.py probe                 find which ARM buffers / word order work; prints the timing

The Probe block must be in the loaded preset (its call answers the requests); the image built with HOSTPROBE_MBOX=1
(effects/hostprobe/sharc/hostprobe_mbox.asm). Close HX Edit first.
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw  # noqa: E402

KEY, RQ, RP, MAXN, SUM = 0x4D424F58, 200, 128, 100, 103       # hostprobe_kernel.py MB
TX = (0x10088858, 0x10088C58)               # ARM -> DSP frames (word 0 = 0xfacef00d)
RX = (0x10088058, 0x10088458)               # DSP -> ARM frames
M32 = 0xFFFFFFFF


def hs(w):
    return ((w << 16) | (w >> 16)) & M32


class Reader:
    def __init__(self, swap_rq=True, swap_rp=True, u=None):
        self.u = u or mw.Usb()
        self.tag = int(time.time() * 1000) & 0x3FFFFFFF        # tags must rise (the DSP ignores lower ones); wraps after 12 days
        self.swap_rq, self.swap_rp = swap_rq, swap_rp

    def poke_req(self, addr, n):
        self.tag += 1
        w = [self.tag, addr, n, self.tag ^ addr ^ n ^ KEY]
        if self.swap_rq:
            w = [hs(x) for x in w]
        for b in TX[:1]:                        # one frame is enough: the DSP sees it within an exchange (both: 2x pokes)
            for k in (3, 2, 1, 0):              # the tag last
                self.u.poke(b + 4 * (RQ + k), w[k])

    def get_reply(self, addr, n, frames=RX):
        for b in frames:
            raw = struct.unpack('<124I', mw.peek(self.u, b + 4 * RP, 4 * 124))
            for sw in ((False, True) if self.swap_rp is None else (self.swap_rp,)):
                w = [hs(x) for x in raw] if sw else list(raw)
                if w[0] != self.tag or w[1] != addr or w[2] != n:
                    continue
                data = w[3:3 + n]
                if (w[0] + w[1] + w[2] + sum(data)) & M32 == w[SUM]:
                    self.swap_rp = sw
                    return data
        return None

    def read_chunk(self, addr, n, timeout=0.3):
        """a request is lost now and then (a frame rebuilt over it): ask again after a few interrupt periods; after
        that, the old patient tries"""
        self.retries = getattr(self, 'retries', 0)
        for k in range(12):
            self.poke_req(addr, n)
            t = time.perf_counter() + (0.006 if k < 9 else timeout)
            i = 0
            while time.perf_counter() < t:
                d = self.get_reply(addr, n, RX[i & 1:(i & 1) + 1] if self.swap_rp is not None else RX)
                i += 1
                if d is not None:
                    return d
            self.retries += 1
        return None

    def read(self, addr, n):
        out = []
        while n:
            k = min(n, MAXN)
            d = self.read_chunk(addr, k)
            if d is None:
                raise SystemExit(f'usb_read: no reply for {addr:#x} (+{k})')
            out += d
            addr += k
            n -= k
        return out


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == 'probe':
        u = mw.Usb()
        for srq in (False, True):
            r = Reader(swap_rq=srq, u=u)
            t0 = time.time()
            d = r.read_chunk(0xC45A4, 24, timeout=0.5)
            if d is not None:
                print(f'request word order {"swapped" if srq else "as is"}, reply {"swapped" if r.swap_rp else "as is"}; '
                      f'{time.time() - t0:.3f} s; SPI TCB words 0xc45a4..: ' + ' '.join(f'{x:x}' for x in d))
                t0 = time.time()
                big = r.read(0xC0000, 1200)
                dt = time.time() - t0
                print(f'1200 words in {dt:.2f} s = {4800 / dt / 1024:.1f} KB/s')
                return
        sys.exit('usb_read probe: no reply either way (Probe block loaded? mailbox image?)')
    addr, n = int(a[0], 16), int(a[1], 0)
    d = Reader().read(addr, n)
    if '-o' in a:
        open(a[a.index('-o') + 1], 'wb').write(struct.pack(f'<{len(d)}I', *d))
        print(f'{len(d)} words written')
    else:
        for k in range(0, len(d), 8):
            print(f'{addr + k:06x}: ' + ' '.join(f'{x:08x}' for x in d[k:k + 8]))


if __name__ == '__main__':
    main()
