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
    say(sim.u[U_TPERIOD] == H['HB_PERIOD'], 'install: period 45M/64')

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
        set(range(syms['MB_S'], syms['MB_S'] + 9)) | {syms['MB_DONE']}
    tails = {tx + k for tx in (TXA, TXB) for k in range(M['MB_RP'], 255)}

    def isr(pc, note=''):
        for k in range(16):
            sim.u[k] = 0x7000 + k
            sim.u[0x10 + k] = 0x9000 + k
        sim.u[0x24] = 0x10                              # L4 as found: the ISR must zero it for its own use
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

    sim.dm[M['MB_TXLEN']] = 0
    before = {a: sim.dm.get(a) for a in tails}
    isr(0x172996, note='no frames')
    say(all(sim.dm.get(a) == before[a] for a in tails), 'frames not set up: tails untouched')
    print('ALL OK' if not bad else f'{len(bad)} FAILED')


if __name__ == '__main__':
    main()
