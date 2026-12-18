"""mbox_check.py - checks hostprobe_mbox.asm (the USB memory read) in ssim: requests in fake SPI RX frames, replies in
fake TX frames, against a Python model. usage: python mbox_check.py

Checked: a good request is answered in both TX frames (tag, address, count, words, sum at MB_RP_SUM), nothing else
written but MB_S/MB_LAST/MB_POLLS/MB_DONE; the same tag twice is answered once; a bad check, a zero tag, count 0 or
over MB_MAXN, a frame length other than 256: no reply; a request in either RX frame works; R0-R15 and I0-I15 kept.
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 'effects', 'common')]
os.environ['HOSTPROBE_MBOX'] = '1'
os.environ.pop('SSIM_GO', None)
import hostprobe_kernel as hk  # noqa: E402
import ssim  # noqa: E402

M = hk.MB
M32 = 0xFFFFFFFF
RXA, RXB, TXA, TXB = 0xB8000, 0xB8100, 0xB8400, 0xB8500
SRC = 0xB9000


def main():
    src, secs, syms, end, data = hk.SPEC.assemble('b2')
    r = random.Random(7)
    srcw = [r.getrandbits(32) for _ in range(200)]
    bad = []

    def say(c, m):
        print(('  ok   ' if c else '  FAIL ') + m)
        if not c:
            bad.append(m)

    def fresh(rxlen=256, txlen=256):
        sim = ssim.Sim()
        sim.load(secs)
        sim.dm[M['MB_RXA']], sim.dm[M['MB_RXB']], sim.dm[M['MB_TXA']], sim.dm[M['MB_TXB']] = RXA, RXB, TXA, TXB
        sim.dm[M['MB_RXLEN']], sim.dm[M['MB_TXLEN']] = rxlen, txlen
        for b in (RXA, RXB, TXA, TXB):
            for k in range(256):
                sim.dm[b + k] = 0x11110000 + k
        for k, w in enumerate(srcw):
            sim.dm[SRC + k] = w
        for k in range(16):  # R0-R15
            sim.u[k] = 0x5000 + k
        return sim

    def req(sim, frame, tag, addr, n, chk=None):
        c = tag ^ addr ^ n ^ M['MB_KEY'] if chk is None else chk
        for k, v in enumerate((tag, addr, n, c)):
            sim.dm[frame + M['MB_RQ'] + k] = v & M32

    def reply(sim, tx):
        b = tx + M['MB_RP']
        tag, addr, n = (sim.dm.get(b + k) for k in range(3))
        return tag, addr, n, [sim.dm.get(b + 3 + k) for k in range(n if n and n <= M['MB_MAXN'] else 0)], sim.dm.get(b + M['MB_RP_SUM'])

    def snap(sim):
        return dict(sim.dm)

    allowed = set(range(syms['MB_S'], syms['MB_S'] + 9)) | {syms['MB_LAST'], syms['MB_POLLS'], syms['MB_DONE']}
    for frame, name in ((RXA, 'RX A'), (RXB, 'RX B')):
        for n in (1, 17, M['MB_MAXN']):
            sim = fresh()
            req(sim, frame, 0x1234 + n, SRC + 5, n)
            before = snap(sim)
            regs = list(sim.u[:32])
            sim.call(syms['MBOX_POLL'])
            want = srcw[5:5 + n]
            s = (0x1234 + n + SRC + 5 + n + sum(want)) & M32
            for tx in (TXA, TXB):
                t, a, nn, w, sm = reply(sim, tx)
                say(t == 0x1234 + n and a == SRC + 5 and nn == n and w == want and sm == s, f'{name}, n={n}: reply in TX {tx:#x}')
            reply_words = {tx + M['MB_RP'] + k for tx in (TXA, TXB) for k in list(range(3 + n)) + [M['MB_RP_SUM']]}
            other = [a for a in set(before) | set(sim.dm) if sim.dm.get(a) != before.get(a) and a not in allowed | reply_words]
            say(not other, f'{name}, n={n}: nothing else written ({[hex(a) for a in other[:4]]})')
            say(list(sim.u[:32]) == regs, f'{name}, n={n}: R0-R15, I0-I15 kept')
            say(sim.dm[syms['MB_DONE']] == 1, f'{name}, n={n}: one reply counted')
            sim.call(syms['MBOX_POLL'])
            say(sim.dm[syms['MB_DONE']] == 1, f'{name}, n={n}: same tag again: not answered twice')
    for what, kw in (('bad check', dict(chk=0xBAD)), ('zero tag', dict(tag=0)), ('count 0', dict(n=0)),
                     ('count MAXN+1', dict(n=M['MB_MAXN'] + 1)), ('count -1', dict(n=M32))):
        sim = fresh()
        a = dict(tag=0x55, addr=SRC, n=4)
        a.update({k: v for k, v in kw.items() if k != 'chk'})
        req(sim, RXA, a['tag'], a['addr'], a['n'], kw.get('chk'))
        before = snap(sim)
        sim.call(syms['MBOX_POLL'])
        changed = [x for x in set(before) | set(sim.dm) if sim.dm.get(x) != before.get(x) and x not in allowed]
        say(not changed and sim.dm.get(syms['MB_DONE'], 0) == 0, f'{what}: no reply')
    for what, kw in (('RX length 255', dict(rxlen=255)), ('TX length 128', dict(txlen=128))):
        sim = fresh(**kw)
        req(sim, RXA, 0x77, SRC, 4)
        before = snap(sim)
        sim.call(syms['MBOX_POLL'])
        changed = [x for x in set(before) | set(sim.dm) if sim.dm.get(x) != before.get(x) and x not in allowed]
        say(not changed, f'{what}: nothing written to the frames')
    sim = fresh()
    req(sim, RXA, 0x99, SRC, M['MB_MAXN'])
    c0 = sim.cycles if hasattr(sim, 'cycles') else None
    sim.call(syms['MBOX_POLL'])
    print(f'  cycles, a full reply: {sim.cycles - c0 if c0 is not None else "?"}; code words {end - syms["MBOX_POLL"]}')
    print('ALL OK' if not bad else f'{len(bad)} FAILED')


if __name__ == '__main__':
    main()
