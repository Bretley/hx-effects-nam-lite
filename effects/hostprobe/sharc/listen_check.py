"""listen_check.py - ssim checks of the listen push (HOSTPROBE_CAP=1, HB, MBOX): hb_isr entered directly with a ring
in CAPH; chunks in both TX frames match the ring (header, samples, sum), the gap holds, a lapped ring skips to now,
listen off gives memory reads back; registers kept, nothing written outside the frames' tails and the code's words."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 'effects', 'common')]
for k in ('HOSTPROBE_MBOX', 'HOSTPROBE_HB', 'HOSTPROBE_CAP'):
    os.environ[k] = '1'
os.environ.pop('SSIM_GO', None)
import hostprobe_kernel as hk  # noqa: E402
import ssim  # noqa: E402

U_PCSTK, U_MODE1, U_MODE2, U_IRPTL, U_IMASK, U_TPERIOD = 0x64, 0x72, 0x74, 0x7A, 0x7B, 0x6E
M = hk.MB
RXA, RXB, TXA, TXB, RING, RSZ = 0xB8000, 0xB8100, 0xB8400, 0xB8500, 0xBA000, 1000
M32 = 0xFFFFFFFF
GAP = 450_000_000 // hk.CAP_PPS


def main():
    src, secs, syms, end, data = hk.SPEC.assemble('b2')
    bad = []

    def say(c, m):
        print(('  ok   ' if c else '  FAIL ') + m)
        if not c:
            bad.append(m)

    sim = ssim.Sim()
    sim.load(secs)
    sim.u[U_IMASK], sim.u[U_MODE2], sim.u[U_TPERIOD], sim.u[U_IRPTL] = 0x8045F80F, 0x20, 45_000_000, 0x10
    sim.call(syms['HB_INSTALL'])
    sim.dm[M['MB_RXA']], sim.dm[M['MB_RXB']], sim.dm[M['MB_TXA']], sim.dm[M['MB_TXB']] = RXA, RXB, TXA, TXB
    sim.dm[M['MB_RXLEN']] = sim.dm[M['MB_TXLEN']] = 256
    for b in (RXA, RXB, TXA, TXB):
        for k in range(256):
            sim.dm[b + k] = 0x2222
    C = syms['CAPH']
    import random, struct
    rnd = random.Random(3)
    f2w = lambda f: struct.unpack('<I', struct.pack('<f', f))[0]
    w2f = lambda w: struct.unpack('<f', struct.pack('<I', w))[0]
    ring = [f2w(rnd.uniform(-0.9, 0.9) * (0.5 ** rnd.randint(0, 12))) for k in range(RSZ)]
    ring[700:900] = [0] * 200                          # a silent stretch
    for k, v in enumerate(ring):
        sim.dm[RING + k] = v
    sim.dm[C + 1], sim.dm[C + 2] = RING, RSZ

    def state(idx, total):
        sim.dm[C + 3], sim.dm[C + 4] = idx, total

    own = set(range(C, C + 27)) | {a for a in range(syms['HB_S'], syms['HB_S'] + 4)} | \
        {syms['HB_CNT'], syms['HB_PC'], syms['CMD_LAST'], syms['MB_LAST'], syms['MB_DONE']} | \
        set(range(syms['HB_SNAP'], syms['HB_SNAP'] + 8)) | set(range(syms['CMD_S'], syms['CMD_S'] + 6)) | \
        set(range(syms['MB_S'], syms['MB_S'] + 9)) | set(range(syms['HB_E'], syms['HB_E'] + 6)) | \
        set(range(syms['CMD_T'], syms['CMD_T'] + 2)) | set(range(syms['HB_PS'], syms['HB_PS'] + 3)) | {syms['HB_PX']}
    tails = {tx + k for tx in (TXA, TXB) for k in range(M['MB_RP'], 255)}

    def isr(note, ready=True):
        if ready:
            sim.dm[C + 16] = (sim.cycles - GAP - 10) & M32
        for k in range(16):
            sim.u[k] = 0x7000 + k
            sim.u[0x10 + k] = 0x9000 + k
        sim.u[0x34] = 0x10
        sim.u[U_PCSTK] = 0x172996
        before = dict(sim.dm)
        regs = list(sim.u[:0x30]) + [sim.u[U_MODE1]]
        sim.call(syms['HB_ISR'])
        ch = {a for a in set(before) | set(sim.dm) if sim.dm.get(a) != before.get(a)}
        say(list(sim.u[:0x30]) + [sim.u[U_MODE1]] == regs, f'{note}: registers kept')
        say(ch <= own | tails, f'{note}: nothing else written {[hex(a) for a in sorted(ch - own - tails)][:4]}')
        return ch

    def chunk(tx):
        b = tx + M['MB_RP']
        tag, mg, n, first = (sim.dm[b + j] for j in range(4))
        d = [sim.dm[b + 4 + j] for j in range(n)] if 0 < n <= hk.CAP_N else []
        ok = (tag + mg + n + first + sum(d)) & M32 == sim.dm[b + M['MB_RP_SUM']]
        return tag, mg, n, first, d, ok

    def want(first, n, idx, total):
        i0 = (idx - (total - first)) % RSZ
        return [ring[(i0 + j) % RSZ] for j in range(n)]

    sim.dm[C + 13] = 1
    state(500, 5000)
    isr('turn on (nothing new yet)')
    say(sim.dm[C + 17] == 1 and sim.dm[C + 14] == 5000, 'turn on: pushing from sample 5000')
    state(560, 5060)
    isr('60 new')
    for tx in (TXA, TXB):
        tag, mg, n, first, d, ok = chunk(tx)
        say(mg == hk.CAP_SMAGIC and n == 60 and first == 5000 and tag == 1 and ok and d == want(5000, 60, 560, 5060),
            f'60 new: chunk in TX {tx:#x} (tag {tag}, n {n}, first {first}, sum {ok})')
    state(760, 5260)
    sim.dm[C + 21] = 1
    isr('busy')
    say(chunk(TXA)[0] == 1, 'busy: no chunk while the pair is half written')
    sim.dm[C + 21] = 0
    sim.dm[C + 16] = sim.cycles & M32           # as if it had just pushed
    isr('too soon', ready=False)
    say(chunk(TXA)[0] == 1, 'too soon: no new chunk')
    isr('200 behind')
    tag, mg, n, first, d, ok = chunk(TXA)
    say(tag == 2 and n == hk.CAP_N and first == 5060 and ok and d == want(5060, n, 760, 5260), f'200 behind: {n} from 5060')
    state(10, 5510)                                    # wraps the ring's end
    isr('wrap')
    tag, mg, n, first, d, ok = chunk(TXB)
    say(tag == 3 and first == 5156 and n == hk.CAP_N and ok and d == want(5156, n, 10, 5510), 'across the ring end')
    state(10, 5156 + 96 + RSZ + 5)
    isr('lapped')
    say(sim.dm[C + 14] == 5156 + 96 + RSZ + 5 and chunk(TXA)[0] == 3, 'lapped: skipped to now, no chunk')
    def packed(tx):
        b = tx + M['MB_RP']
        tag, mg, n, first, e = (sim.dm[b + j] for j in range(5))
        m = (n + 1) // 2
        wd = [sim.dm[b + 5 + j] for j in range(m)] if 0 < n <= hk.CAP_N2 else []
        ok = (tag + mg + n + first + e + sum(wd)) & M32 == sim.dm[b + M['MB_RP_SUM']]
        q = []
        for w in wd:
            q += [((w & 0xFFFF) ^ 0x8000) - 0x8000, ((w >> 16) ^ 0x8000) - 0x8000]
        return tag, mg, n, first, e - (1 << 32) if e >> 31 else e, q[:n], ok

    def expect(first, n, idx, total):
        x = [w2f(v) for v in want(first, n, idx, total)]
        mx = max(abs(v) for v in x)
        if mx == 0:
            return None, [0] * n
        e = ((f2w(mx) >> 23) & 0xFF) - 127
        return e, [max(-32767, min(32767, round(v * 2.0 ** (14 - e)))) for v in x]

    sim.dm[C + 22] = 1
    T = sim.dm[C + 14]
    state(300, T + 151)                                # an odd count
    isr('packed 151')
    for tx in (TXA, TXB):
        tag, mg, n, first, e, q, ok = packed(tx)
        ee, wq = expect(T, 151, 300, T + 151)
        say(mg == hk.CAP_SMAGIC2 and n == 151 and first == T and ok and e == ee and q == wq,
            f'packed 151: TX {tx:#x} (n {n}, e {e}, sum {ok}, {sum(a != b for a, b in zip(q, wq))} samples off)')
    err = max(abs(qq * 2.0 ** (e - 14) - w2f(v)) / 2.0 ** (e - 14) for qq, v in zip(q, want(T, 151, 300, T + 151)))
    say(err <= 0.5, f'packed 151: decoded within {err:.3f} of a step')
    state(300 + 250, T + 151 + 250)                    # 250 behind: a full chunk of 192
    isr('packed full')
    tag, mg, n, first, e, q, ok = packed(TXA)
    ee, wq = expect(T + 151, 192, 550, T + 401)
    say(n == 192 and first == T + 151 and ok and q == wq, f'packed full: n {n}, sum {ok}')
    sim.dm[C + 14] = T + 401 + 330                     # the silent stretch: the samples at index 730..
    state(760, T + 401 + 360)
    isr('packed silence')
    tag, mg, n, first, e, q, ok = packed(TXA)
    say(n == 30 and ok and q == [0] * 30, f'packed silence: n {n}, all zero {q == [0] * 30}, sum {ok}')
    sim.dm[C + 22] = 0
    sim.dm[C + 13] = 0
    tag, n = 0x51, 7
    for k, v in enumerate((tag, RING + 3, n, tag ^ (RING + 3) ^ n ^ M['MB_KEY'])):
        sim.dm[RXA + M['MB_RQ'] + k] = v
    isr('listen off')
    b = TXA + M['MB_RP']
    say(sim.dm[C + 17] == 0 and [sim.dm[b + j] for j in range(3)] == [tag, RING + 3, n] and
        [sim.dm[b + 3 + j] for j in range(n)] == ring[3:3 + n], 'listen off: a memory read answered again')
    print('ALL OK' if not bad else f'{len(bad)} FAILED')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
