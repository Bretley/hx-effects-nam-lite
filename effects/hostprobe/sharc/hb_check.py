"""hb_check.py - ssim checks of hostprobe_hb.asm: hb_install (vector, period, TIMEN, IMASK bit 4); hb_isr entered
directly (PCSTK = the interrupted PC): heartbeat and register snapshot in both TX frames, a memory read served,
command 1 (write) and 2 (end the loop if the PC is in range, else not), a bad check and a repeated tag ignored;
R0-R15, I0-I15, L0-L15 and MODE1 kept; nothing written outside the frames' tails and the code's own words."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 'effects', 'common')]
os.environ['HOSTPROBE_MBOX'] = '1'
os.environ['HOSTPROBE_HB'] = '1'
os.environ.pop('HOSTPROBE_PCS', None)
os.environ.pop('SSIM_GO', None)
import hostprobe_kernel as hk  # noqa: E402
import ssim  # noqa: E402

U_PCSTK, U_MODE1, U_MODE2, U_IRPTL, U_IMASK, U_TPERIOD, U_CURLCNTR = 0x64, 0x72, 0x74, 0x7A, 0x7B, 0x6E, 0x67
M, H = hk.MB, hk.HBC
RXA, RXB, TXA, TXB, SRC, TGT = 0xB8000, 0xB8100, 0xB8400, 0xB8500, 0xB9000, 0xB9800
M32 = 0xFFFFFFFF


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
    say(sim.dm[syms['HB_ON']] == 1, 'install: HB_ON set')
    say(sim.u[U_IMASK] == 0x8045F81F and not sim.u[U_IRPTL] & 0x10 and sim.u[U_MODE2] & 0x20, 'install: IMASK +bit 4, latch cleared, TIMEN')
    say(sim.u[U_TPERIOD] == H['HB_PERIOD'], f"install: period {H['HB_PERIOD']}")

    sim.dm[M['MB_RXA']], sim.dm[M['MB_RXB']], sim.dm[M['MB_TXA']], sim.dm[M['MB_TXB']] = RXA, RXB, TXA, TXB
    sim.dm[M['MB_RXLEN']] = sim.dm[M['MB_TXLEN']] = 256
    sim.dm[syms['MB_POLLS']] = 777
    for b in (RXA, RXB, TXA, TXB):
        for k in range(256):
            sim.dm[b + k] = 0x2222
    for k in range(64):
        sim.dm[SRC + k] = 0xA000 + k
    sim.dm[TGT] = 5
    own = set(range(syms['HB_S'], syms['HB_S'] + 4)) | {syms['HB_CNT'], syms['HB_PC'], syms['CMD_LAST'], syms['MB_LAST']} | \
        set(range(syms['HB_SNAP'], syms['HB_SNAP'] + 8)) | set(range(syms['CMD_S'], syms['CMD_S'] + 6)) | \
        set(range(syms['MB_S'], syms['MB_S'] + 9)) | {syms['MB_DONE']} | \
        set(range(syms['HB_E'], syms['HB_E'] + 6)) | set(range(syms['CMD_T'], syms['CMD_T'] + 2)) | set(range(syms['REG_DUMP'], syms['REG_DUMP'] + 121))
    tails = {tx + k for tx in (TXA, TXB) for k in range(M['MB_RP'], 255)}

    def isr(pc, note=''):
        for k in range(16):
            sim.u[k] = 0x7000 + k
            sim.u[0x10 + k] = 0x9000 + k
        sim.u[0x34] = 0x10                              # L4 as found: the ISR must zero it for its own use
        sim.u[U_PCSTK] = pc
        before = dict(sim.dm)
        regs = list(sim.u[:0x30]) + [sim.u[U_MODE1]]
        sim.call(syms['HB_ISR'])
        changed = {a for a in set(before) | set(sim.dm) if sim.dm.get(a) != before.get(a)}
        say(list(sim.u[:0x30]) + [sim.u[U_MODE1]] == regs, f'{note}: R, I, L, MODE1 kept')
        return changed

    ch = isr(0x208DAEE, note='plain run')
    for tx in (TXA, TXB):
        hb = [sim.dm[tx + H['HB_W'] + j] for j in range(3)]
        snap = [sim.dm[tx + H['HB_SNAPW'] + j] for j in range(8)]
        say(hb == [1, 0x208DAEE, 777], f'plain run: TX {tx:#x} heartbeat')
        say(snap[:6] == [0x9000, 0x9001, 0x9002, 0x9003, 0x9008, 0x7000], f'plain run: TX {tx:#x} snapshot I0-I3, I8, R0')
    say(ch <= own | tails, f'plain run: nothing else written ({[hex(a) for a in sorted(ch - own - tails)][:4]})')

    tag, n = 0x51, 7
    for k, v in enumerate((tag, SRC + 3, n, tag ^ (SRC + 3) ^ n ^ M['MB_KEY'])):
        sim.dm[RXB + M['MB_RQ'] + k] = v
    isr(0x172996, note='read')
    got = [sim.dm[TXA + M['MB_RP'] + 3 + k] for k in range(n)]
    say(sim.dm[TXA + M['MB_RP']] == tag and got == [0xA003 + k for k in range(n)], 'read: served from the interrupt')

    def cmd(frame, tag, op, a, b, chk=None):
        c = tag ^ op ^ a ^ b ^ H['CMD_KEY'] if chk is None else chk
        for k, v in enumerate((tag, op, a, b, c)):
            sim.dm[frame + H['CMD_RQ'] + k] = v & M32

    def ack(tx=TXA):
        return [sim.dm[tx + H['CMD_ACK'] + j] for j in range(3)]

    cmd(RXA, 0x61, 1, TGT, 0x12345678)
    isr(0x172996, note='op 1')
    say(sim.dm[TGT] == 0x12345678 and ack(TXA) == [0x61, 1, 1] and ack(TXB) == [0x61, 1, 1], 'op 1: DM(a) = b, acknowledged in both frames')
    sim.dm[TGT] = 5
    isr(0x172996, note='op 1 again')
    say(sim.dm[TGT] == 5, 'op 1: same tag again: not repeated')
    cmd(RXA, 0x62, 1, TGT, 0x99, chk=0xBAD)
    isr(0x172996, note='bad check')
    say(sim.dm[TGT] == 5 and ack()[0] == 0x61, 'bad check: nothing done')

    cmd(RXB, 0x71, 2, 0x8DAED, 0x8DAF2)
    sim.u[U_CURLCNTR] = 0
    isr(0x208DAF0, note='op 2 in range')
    say(sim.u[U_CURLCNTR] == 1 and ack() == [0x71, 2, 1], 'op 2: PC in range (bit 25 ignored): CURLCNTR = 1, result 1')
    cmd(RXB, 0x72, 2, 0x8DAED, 0x8DAF2)
    sim.u[U_CURLCNTR] = 0
    isr(0x172996, note='op 2 out of range')
    say(sim.u[U_CURLCNTR] == 0 and ack() == [0x72, 2, 0], 'op 2: PC out of range: untouched, result 0')
    cmd(RXA, 0x73, 9, 0, 0)
    isr(0x172996, note='op 9')
    say(ack() == [0x73, 9, M32], f'unknown op: result 0xffffffff ({[hex(x) for x in ack()]})')
    cmd(RXA, 0x70, 1, TGT, 0x77)
    sim.dm[TGT] = 5
    isr(0x172996, note='old tag')
    say(sim.dm[TGT] == 5 and ack()[0] == 0x73, 'a lower tag (stale command): not run')

    TT = TGT + 0x40
    cmd(RXA, 0x74, 4, TT, 0)
    isr(0x172996, note='op 4 read')
    a4 = ack()
    say(a4[:2] == [0x74, 4] and 16 <= a4[2] <= 20, f'op 4 reads: cycles {a4[2]} (16 reads)')
    cmd(RXA, 0x75, 4, TT, 0xAB)
    isr(0x172996, note='op 4 write')
    a4 = ack()
    say(a4[:2] == [0x75, 4] and 16 <= a4[2] <= 20 and all(sim.dm[TT + k] == 0xAB for k in range(16))
        and sim.dm.get(TT + 16) != 0xAB, f'op 4 writes: 16 words written, cycles {a4[2]}')
    sim.u[0x24] = 0x77                                  # M4 as found: op 5 must keep it
    cmd(RXA, 0x76, 5, TT, 0x100)
    isr(0x172996, note='op 5 stride')
    a5 = ack()
    say(a5[:2] == [0x76, 5] and 16 <= a5[2] <= 20 and sim.u[0x24] == 0x77, f'op 5 strided reads: cycles {a5[2]}, M4 kept')
    # op 6: 50 words from the frame to TT2, with their sum in word 71; a bad sum writes nothing; M4 kept
    TT2 = TT + 0x40
    pay = [(0x5A000000 + 7 * k) & M32 for k in range(50)]
    for k, v in enumerate(pay):
        sim.dm[RXA + 72 + k] = v
    sim.dm[RXA + 71] = (sum(pay) + 0x77) & M32
    for k in range(52):
        sim.dm[TT2 + k] = 0x33
    sim.u[0x24] = 0x55
    cmd(RXA, 0x77, 6, TT2, 50)
    ch6 = isr(0x172996, note='op 6')
    a6 = ack()
    say(a6 == [0x77, 6, 50] and [sim.dm[TT2 + k] for k in range(50)] == pay and sim.dm[TT2 + 50] == 0x33
        and sim.u[0x24] == 0x55, f'op 6: 50 words written, nothing past them, M4 kept ({a6})')
    sim.dm[RXA + 71] = (sum(pay) + 0x78 + 1) & M32
    sim.dm[RXA + 72] = 0x99
    cmd(RXA, 0x78, 6, TT2, 50)
    isr(0x172996, note='op 6 bad sum')
    say(ack() == [0x78, 6, 0] and sim.dm[TT2] == pay[0], 'op 6: bad sum: nothing written, result 0')
    for k in range(50):                                 # a cleared frame: zeros and a zero sum
        sim.dm[RXA + 72 + k] = 0
    sim.dm[RXA + 71] = 0
    cmd(RXA, 0x79, 6, TT2, 50)
    isr(0x172996, note='op 6 cleared frame')
    say(ack() == [0x79, 6, 0] and sim.dm[TT2] == pay[0], 'op 6: cleared frame (zeros): nothing written')
    cmd(RXA, 0x7A, 6, TT2, 121)
    isr(0x172996, note='op 6 too many')
    say(ack() == [0x7A, 6, 0], 'op 6: 121 words: refused')
    # op 7: scattered pairs, one run
    pairs = [(TT2 + 3 * k, 0x6B000000 + k) for k in range(20)]
    flat = [x for pr in pairs for x in pr]
    for k, v in enumerate(flat):
        sim.dm[RXA + 72 + k] = v
    sim.dm[RXA + 71] = (sum(flat) + 0x7B) & M32
    cmd(RXA, 0x7B, 7, 0, 20)
    isr(0x172996, note='op 7')
    say(ack() == [0x7B, 7, 20] and all(sim.dm[a] == v for a, v in pairs) and sim.dm[TT2 + 1] == pay[1],
        f'op 7: 20 scattered words written in one run ({ack()})')
    sim.dm[RXA + 71] = 1
    sim.dm[RXA + 73] = 0x1234
    cmd(RXA, 0x7C, 7, 0, 20)
    isr(0x172996, note='op 7 bad sum')
    say(ack() == [0x7C, 7, 0] and sim.dm[TT2] == 0x6B000000, 'op 7: bad sum: nothing written')
    # op 3: a real interrupt entry: callers on the PC stack, the interrupted PC on top; run to the RTI
    for simd in (False, True):
        note = 'op 3' + (' (SIMD)' if simd else '')
        cmd(RXA, 0x80 + simd, 3, 0, 0)
        mregs = [0x2000 + k for k in range(16)]
        for k in range(16):
            sim.u[k] = 0x7100 + k                       # R
            sim.u[0x10 + k] = 0x91000 + k               # I
            sim.u[0x20 + k] = mregs[k]                  # M
            sim.u[0x30 + k] = 0x10 if k == 4 else 0     # L (L4 non-zero: the dump takes the saved copy)
            sim.u[0x40 + k] = 0x92000 + k               # B
        mode1 = 0x1000 | (0x200000 if simd else 0)       # PEYEN is bit 21
        sim.u[U_MODE1] = mode1
        sim.pcstk = [0x111111, 0x222222, 0x8DAEF]
        sim.pc, sim.loops, sim.pending_branch = syms['HB_ISR'], [], None
        n = 0
        while sim.pc != 0x8DAEF and n < 200000:
            sim.step()
            n += 1
        rd = syms['REG_DUMP']
        dump = [sim.dm.get(rd + k, 0) for k in range(121)]
        regs_ok = dump[1:17] == [0x7100 + k for k in range(16)] and dump[17:33] == [0x91000 + k for k in range(16)]
        say(regs_ok, f'{note}: R0-R15, I0-I15 as interrupted')
        say(dump[33:49] == mregs, f'{note}: M0-M15')
        say(dump[49:65] == [0x10 if k == 4 else 0 for k in range(16)], f'{note}: L0-L15 (L4 from the saved copy)')
        say(dump[65:81] == [0x92000 + k for k in range(16)], f'{note}: B0-B15')
        say(dump[81] == mode1, f'{note}: MODE1 as interrupted ({dump[81]:#x})')
        say(dump[90] == 6 and dump[94:97] == [0x8DAEF, 0x222222, 0x111111], f'{note}: PC stack depth 6, interrupted PC and callers ({[hex(x) for x in dump[90:97]]})')
        say(sim.pcstk == [0x111111, 0x222222] and sim.pc == 0x8DAEF, f'{note}: PC stack intact, returned to the interrupted PC')
        say(ack()[:2] == [0x80 + simd, 3] and ack()[2] == rd, f'{note}: acknowledged with the dump address')
        say([sim.u[k] for k in range(16)] == [0x7100 + k for k in range(16)] and sim.u[U_MODE1] == mode1, f'{note}: R0-R15, MODE1 kept')

    sim.dm[M['MB_TXLEN']] = 0
    before = {a: sim.dm.get(a) for a in tails}
    isr(0x172996, note='no frames')
    say(all(sim.dm.get(a) == before[a] for a in tails), 'frames not set up: tails untouched')

    # PC sampling: a table in DDR2, then PCs that land in known buckets
    tab, pd = H['HB_PTAB'], H['HB_PD']
    starts = [0x8C000, 0x8D000, 0x172000, 0x600000]
    for k, v in enumerate([H['HB_PMAGIC'], len(starts)] + starts):
        sim.dm[tab + k] = v
    for k in range(26 + len(starts) + 1):
        sim.dm[pd + k] = 0
    for pc, b in ((0x208DAEE, 1), (0x172996, 2), (0x172996, 2), (0x8C000, 0), (0x646194, 3), (0x1000, 4)):
        ch = isr(pc, note=f'sample {pc:#x}')
        cnt = sim.dm[pd + 26 + b]
        say(cnt >= 1, f'sample {pc:#x}: bucket {b} counted ({cnt})')
        t = sim.u[0x6F]
        say(H['HB_PERIOD'] - 0x10000 <= t < H['HB_PERIOD'] + 0x10000, f'sample {pc:#x}: timer restarted jittered ({t})')
        own_p = own | {syms['HB_PX']} | set(range(syms['HB_PS'], syms['HB_PS'] + 3)) | set(range(pd, pd + 26 + len(starts) + 1))
        say(ch <= own_p | tails, f'sample {pc:#x}: nothing else written ({[hex(a) for a in sorted(ch - own_p - tails)][:4]})')
    say([sim.dm[pd + 26 + b] for b in range(5)] == [1, 1, 2, 1, 1], 'sampling: counts per bucket 1,1,2,1,1')
    say(sim.dm[pd + 7] == 6 and sim.dm[pd + 22] == 0x1000 and sim.dm[pd + 23] == 4 and sim.dm[pd + 25] == 4,
        'sampling: samples 6, below-first PC, N, highest bucket')
    sim.dm[tab] = 0
    n7 = sim.dm[pd + 7]
    isr(0x172996, note='no table')
    say(sim.dm[pd + 7] == n7, 'no table: nothing counted')
    print('ALL OK' if not bad else f'{len(bad)} FAILED')


if __name__ == '__main__':
    main()
