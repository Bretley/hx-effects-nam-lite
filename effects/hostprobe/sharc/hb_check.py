"""hb_check.py - ssim: hb_install sets the vector, period, TIMEN, IMASK bit 4; hb_isr (entered directly, PCSTK =
the interrupted PC) writes counter / PC / MB_POLLS into both TX frames' words 252..254 and keeps R0-R15, I0-I15, L0-L15,
MODE1, ASTAT; nothing else written but HB_S/HB_CNT/HB_PC."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 'effects', 'common')]
os.environ['HOSTPROBE_MBOX'] = '1'; os.environ['HOSTPROBE_HB'] = '1'
os.environ.pop('SSIM_GO', None)
import hostprobe_kernel as hk, ssim
U_PCSTK, U_MODE1, U_MODE2, U_IRPTL, U_IMASK, U_TPERIOD, U_TCOUNT = 0x64, 0x72, 0x74, 0x7A, 0x7B, 0x6E, 0x6F
TXA, TXB = 0xB8400, 0xB8500
src, secs, syms, end, data = hk.SPEC.assemble('b2')
bad = []
def say(c, m):
    print(('  ok   ' if c else '  FAIL ') + m)
    if not c: bad.append(m)
sim = ssim.Sim(); sim.load(secs)
sim.u[U_IMASK], sim.u[U_MODE2], sim.u[U_TPERIOD] = 0x8045F80F, 0x20, 45_000_000
sim.u[U_IRPTL] = 0x10
sim.call(syms['HB_INSTALL'])
say(sim.dm[syms['HB_ON']] == 1, 'HB_ON set')
say(sim.u[U_IMASK] == 0x8045F81F and sim.u[U_IRPTL] & 0x10 == 0 and sim.u[U_MODE2] & 0x20, 'IMASK +bit 4, latch cleared, TIMEN')
say(sim.u[U_TPERIOD] == 0xABA95, 'period 45M/64')
M = hk.MB
sim.dm[M['MB_TXA']], sim.dm[M['MB_TXB']], sim.dm[M['MB_TXLEN']] = TXA, TXB, 256
sim.dm[syms['MB_POLLS']] = 777
for k in range(256):
    sim.dm[TXA + k] = sim.dm[TXB + k] = 0x2222
for n, pc in enumerate((0x172769, 0x208D7F5, 0x8c341), 1):
    for k in range(16): sim.u[k] = 0x7000 + k + n
    sim.u[0x14], sim.u[0x24] = 0x123, 0x10           # I4, L4
    sim.u[U_PCSTK] = pc
    before = dict(sim.dm); regs = list(sim.u[:0x30]); m1 = sim.u[U_MODE1]
    sim.call(syms['HB_ISR'])
    for tx in (TXA, TXB):
        say([sim.dm[tx + 252 + j] for j in range(3)] == [n, pc, 777], f'run {n}: TX {tx:#x} words 252..254 = {n}, {pc:#x}, 777')
    allowed = {TXA + 252 + j for j in range(3)} | {TXB + 252 + j for j in range(3)} | set(range(syms['HB_S'], syms['HB_S'] + 4)) | {syms['HB_CNT'], syms['HB_PC']}
    other = [a for a in set(before) | set(sim.dm) if sim.dm.get(a) != before.get(a) and a not in allowed]
    say(not other, f'run {n}: nothing else written')
    say(list(sim.u[:0x30]) == regs and sim.u[U_MODE1] == m1, f'run {n}: R, I, L, MODE1 kept')
sim.dm[M['MB_TXLEN']] = 128
before = dict(sim.dm); sim.u[U_PCSTK] = 1; sim.call(syms['HB_ISR'])
say(all(sim.dm.get(TXA + 252 + j) == before.get(TXA + 252 + j) for j in range(3)), 'TX length 128: frames untouched')
print('ALL OK' if not bad else f'{len(bad)} FAILED')
