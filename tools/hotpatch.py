#!/usr/bin/env python3
"""hotpatch.py - put a patched image's DSP code and data into the running DSP over USB, without a flash.

The unit runs BASE (a heartbeat build, HOSTPROBE_HB=1, with op 6; a preset with the Probe loaded, Pass mode). PATCHED is
BASE plus our patches (tankdma_patch.py, diffdma_patch.py, piececlk_patch.py ...). The two images' DSP memory (Entry 2's
loader stream, as dsp_opt_port.Image reads it: 48-bit code and 32-bit data on one grid of 16-bit parcels) is compared
in normal 32-bit words:
  new words   (BASE loads nothing there: our code, data, slots)  are written first, in runs of up to 120 words;
  hook words  (BASE loads them: stock code or data we change)    are written last, all in one op 7 (up to 60),
              so the heartbeat interrupt switches every hook in the same run: no instruction is half written, and
              no edited loop runs without its entry hook. Before that, the live hook words must equal BASE's (or already PATCHED's).
Every written word is read back. 'revert' writes BASE's hook words back (hooks off; the new words stay, unused).
Patches vanish at power-off; the last image still gets a real flash test.

op 6 / op 7 (hostprobe_hb.asm): RX frame words 72.. = the words (op 7: address, value pairs), 71 = their 32-bit sum plus the tag;
command words: tag, op, address (op 6), count.

usage: python tools/hotpatch.py apply BASE.hxf PATCHED.hxf [--dry]
       python tools/hotpatch.py revert BASE.hxf PATCHED.hxf
       python tools/hotpatch.py state BASE.hxf PATCHED.hxf      (are the hooks BASE's or PATCHED's, live)
"""
import os
import struct
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're')]

M32 = 0xFFFFFFFF
RUN = 120
CHUNK = int(os.environ.get('HP_CHUNK', 30))
PAY, SUMW = 72, 71


def words_of(img):
    """normal word -> (value, mask of the 16-bit halves the image loads)."""
    par = {}
    for p, (form, a, v, k) in img.parcel.items():
        par[p] = (v >> (16 * k)) & 0xFFFF
    out = {}
    for p, h in par.items():
        n = 0x80000 + (p - 0x100000) // 2
        lo = (p - 0x100000) & 1
        v, m = out.get(n, (0, 0))
        out[n] = (v | (h << (16 * lo)), m | (1 << lo))
    for a, v in img.ext.items():                    # DDR2 (code moved there or stock VISA we hook): whole words
        out[a] = (v, 3)
    return out


def plan(base, patched):
    import dsp_opt_port as dop
    b, p = words_of(dop.Image(base)), words_of(dop.Image(patched))
    new, hook, partial = {}, {}, {}
    for n, (v, m) in p.items():
        bv, bm = b.get(n, (0, 0))
        if bm == 3 and m == 3 and bv == v:
            continue
        if bm == 0 and m != 3:
            partial[n] = m                          # half a word, the other half unknown: read it live
        if m != 3:
            keep = 0xFFFF0000 if m == 1 else 0x0000FFFF
            v = (v & ~keep & M32) | (bv & keep)
        if bm == 0:
            new[n] = v
        elif bv != v:
            hook[n] = (bv, v)
    return new, hook, partial


def runs(addrs):
    out, cur = [], []
    for a in sorted(addrs):
        if cur and (a != cur[-1] + 1 or len(cur) >= RUN):
            out.append(cur)
            cur = []
        cur.append(a)
    if cur:
        out.append(cur)
    return out


class Dsp:
    def __init__(self):
        import memwin as mw, usb_read as ur, dsp_cmd as dc
        self.mw, self.dc = mw, dc
        self.u = mw.Usb()
        self.r = ur.Reader(u=self.u)
        self.tag = int(time.time() * 1000) & 0x3FFFFFFF
        self.tries = 0

    def read(self, a, n):
        out = []
        while n:
            k = min(n, 100)
            out += list(self.r.read(a, k))
            a, n = a + k, n - k
        return out

    def _burst(self, op, a, n, flat):
        """payload, sum (+ tag) and command into both TX frames in one quick burst: the ARM rebuilds the frames
        every 10-50 ms, so a slow or unlucky burst fails its sum (nothing written) and is sent again."""
        dc = self.dc
        for attempt in range(8):
            self.tag += 1
            tag = self.tag
            w = [tag, op, a & M32, n, tag ^ op ^ (a & M32) ^ n ^ dc.CMD_KEY]
            sm = (sum(flat) + tag) & M32
            for f in dc.TX:
                for k, v in enumerate(flat):
                    self.u.poke(f + 4 * (PAY + k), dc.hs(v))
                self.u.poke(f + 4 * SUMW, dc.hs(sm))
                for k in (4, 3, 2, 1, 0):           # the tag last
                    self.u.poke(f + 4 * (dc.CMD_RQ + k), dc.hs(w[k]))
            r = self._ack(tag)
            self.tries += 1
            if r == n:
                return
        raise SystemExit(f'hotpatch: op {op} at {a:#x} ({n}): no good result in 8 tries (last {r})')

    def write(self, a, vals):
        """op 6: vals to DM(a), in chunks of CHUNK words."""
        for k in range(0, len(vals), CHUNK):
            part = [v & M32 for v in vals[k:k + CHUNK]]
            self._burst(6, a + k, len(part), part)

    def write_pairs(self, pairs):
        """one op 7: up to 60 {address, value} pairs, all written in one interrupt run."""
        if not 0 < len(pairs) <= 60:
            raise SystemExit(f'hotpatch: {len(pairs)} hook words: op 7 takes 1..60 in one run')
        self._burst(7, 0, len(pairs), [x & M32 for pr in pairs for x in pr])

    def _ack(self, tag):
        dc = self.dc
        end = time.time() + 0.5
        while time.time() < end:
            for rf in dc.RX:
                t, o, res = dc.words(self.u, rf + 4 * dc.CMD_ACK, 3)
                if t == tag:
                    return res
        return None


def main():
    a = sys.argv[1:]
    if len(a) < 3 or a[0] not in ('apply', 'revert', 'state'):
        sys.exit(__doc__)
    t0 = time.time()
    new, hook, partial = plan(os.path.abspath(a[1]), os.path.abspath(a[2]))
    print(f'hotpatch: {len(new)} new words in {len(runs(new))} runs, {len(hook)} hook words in {len(runs(hook))} runs'
          f'{f", {len(partial)} half-known" if partial else ""} ({time.time() - t0:.1f} s to compare)')
    if '--dry' in a:
        for r in runs(hook):
            print(f'  hook {r[0]:#x}..{r[-1]:#x}')
        return
    d = Dsp()
    live = {}
    for r in runs(hook):
        live.update(zip(r, d.read(r[0], len(r))))
    at_base = all(live[n] == bv for n, (bv, v) in hook.items())
    at_patch = all(live[n] == v for n, (bv, v) in hook.items())
    if a[0] == 'state':
        print('hooks: ' + ('BASE' if at_base else 'PATCHED' if at_patch else 'NEITHER (another patch, or not BASE)'))
        return
    if a[0] == 'revert':
        if any(live[n] not in (bv, v) for n, (bv, v) in hook.items()):
            sys.exit('hotpatch: hooks are neither BASE nor PATCHED: not touching them')
        d.write_pairs([(n, hook[n][0]) for n in sorted(hook)])
        back = {n: v for r in runs(hook) for n, v in zip(r, d.read(r[0], len(r)))}
        ok = all(back[n] == hook[n][0] for n in hook)
        print(f'hotpatch revert: {len(hook)} hook words back to BASE: {"ok" if ok else "MISMATCH"} ({time.time() - t0:.1f} s)')
        sys.exit(0 if ok else 1)
    if any(live[n] not in (bv, v) for n, (bv, v) in hook.items()):     # each word BASE's or already PATCHED's
        bad = [hex(n) for n, (bv, v) in hook.items() if live[n] not in (bv, v)][:4]
        sys.exit(f'hotpatch: live hook words are neither BASE nor PATCHED ({bad}): is the unit running BASE?')
    if partial:                                     # keep the live other half of half-known words
        for r in runs(partial):
            for n, lv in zip(r, d.read(r[0], len(r))):
                keep = 0xFFFF0000 if partial[n] == 1 else 0x0000FFFF
                new[n] = (new[n] & ~keep & M32) | (lv & keep)
    t1 = time.time()
    for r in runs(new):
        d.write(r[0], [new[n] for n in r])
    t2 = time.time()
    d.write_pairs([(n, hook[n][1]) for n in sorted(hook)])       # every hook in one interrupt run
    t3 = time.time()
    allw = dict(new)
    allw.update({n: v for n, (bv, v) in hook.items()})
    back = {}
    for r in runs(allw):
        back.update(zip(r, d.read(r[0], len(r))))
    bad = [n for n in allw if back[n] != allw[n]]
    print(f'hotpatch apply: new {t2 - t1:.1f} s, hooks {t3 - t2:.1f} s, read back {time.time() - t3:.1f} s: '
          f'{"ok" if not bad else f"{len(bad)} MISMATCH e.g. {[hex(x) for x in bad[:4]]}"} ({time.time() - t0:.1f} s in all, '
          f'{d.tries} bursts)')
    sys.exit(0 if not bad else 1)


if __name__ == '__main__':
    main()
