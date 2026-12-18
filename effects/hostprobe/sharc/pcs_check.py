"""pcs_check.py - checks hostprobe_pcs.asm (the Probe's PC sampling) in ssim: the install, then the ISR run directly
for many interrupted PCs, against a Python model. usage: HOSTPROBE_PCS=1 python pcs_check.py [--samples N]

ssim has no interrupts: the ISR is entered at its label with the PC stack empty and PCSTK set to the interrupted PC,
and its RTI ends the run. Checked: the vector words at 0x8c010..0x8c013 are pcs_vec's; IMASK gains TMZHI only; the
timer's period, TIMEN, the install's diagnostic words; per sample, the counter the model picks and no other word,
R0-R15, I0-I15, L0-L15, MODE1, ASTAT and the status stack as they were, TCOUNT in the jitter's range; with IMASK
bit 26 set, TMZLI's latch cleared at 63 of 64 samples; nothing installed while the table's magic is missing.
"""
import bisect
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 'effects', 'common')]
os.environ['HOSTPROBE_PCS'] = '1'
os.environ.pop('SSIM_GO', None)
import hostprobe_kernel as hk  # noqa: E402
import ssim  # noqa: E402
import sasm  # noqa: E402

U_PCSTK, U_MODE1, U_MODE2, U_ASTATX, U_IRPTL, U_IMASK, U_LRPTL = 0x64, 0x72, 0x74, 0x76, 0x7A, 0x7B, 0x7D
U_TPERIOD, U_TCOUNT = 0x6E, 0x6F
M32 = 0xFFFFFFFF


def fresh(syms, secs, starts, magic=True):
    sim = ssim.Sim()
    sim.load(secs)
    n = len(starts)
    sim.dm[hk.PCS_TAB] = hk.PCS_MAGIC if magic else 0
    sim.dm[hk.PCS_TAB + 1] = n
    for k, s in enumerate(starts):
        sim.dm[hk.PCS_TAB + 2 + k] = s
    for k in range(26):
        sim.dm[hk.PCS_D + k] = M32 if k in (8, 11) else 0
    for k in range(n + 1):
        sim.dm[hk.PCS_CNT + k] = 0
    sim.u[U_IMASK], sim.u[U_MODE2], sim.u[U_TPERIOD], sim.u[U_TCOUNT] = 0x8045F80C, 0, 45_000_000, 1234
    sim.u[U_IRPTL], sim.u[U_LRPTL] = 0x10 | 0x4000000, 0xC400
    return sim


def main():
    a = sys.argv[1:]
    nsamp = int(a[a.index('--samples') + 1]) if '--samples' in a else 3000
    src, secs, syms, end, data = hk.SPEC.assemble('b2')
    r = random.Random(5)
    starts = sorted(r.sample(range(0x8C100, 0x17C000), 700))
    n = len(starts)
    bad = []

    def say(c, m):
        print(('  ok   ' if c else '  FAIL ') + m)
        if not c:
            bad.append(m)

    # no table: nothing happens
    sim = fresh(syms, secs, starts, magic=False)
    before = dict(sim.dm), sim.u[U_IMASK], dict(sim.pm)
    sim.call(syms['PCS_INSTALL'])
    say(sim.dm == before[0] and sim.u[U_IMASK] == before[1] and sim.pm == before[2],
        'no magic: install writes nothing, IMASK and PM as they were')

    sim = fresh(syms, secs, starts)
    dm0 = dict(sim.dm)
    sim.call(syms['PCS_INSTALL'])
    # ssim takes PX = PM(a) / PM(a) = PX as normal words: check the four copies as instructions instead (the stock
    # firmware rewrites RSTI's vector so, 0x1728d2), and that pcs_vec is JUMP pcs_isr and three NOPs
    vec = [sim.pm[syms['PCS_VEC'] + k] for k in range(4)]
    jmp = [s for s in sasm.assemble(f'.section pm {syms["PCS_VEC"]:#x}\n JUMP {syms["PCS_ISR"]:#x};\n NOP; NOP; NOP;\n',
                                    'v')[0] if s.kind == 'pm'][0]
    pairs = [[s for s in sasm.assemble(f'.section pm 0x0\n PX = PM({syms["PCS_VEC"] + k:#x});\n PM({0x8C010 + k:#x}) = PX;\n',
                                       'c')[0] if s.kind == 'pm'][0] for k in range(4)]
    code = [sim.pm.get(a) for a in range(syms['PCS_INSTALL'], syms['PCS_VEC'])]
    found = all(any(code[j:j + 2] == list(p.words) for j in range(len(code) - 1)) for p in pairs)
    say(vec == list(jmp.words) and found, 'pcs_vec = JUMP pcs_isr, NOP x3; the install copies its 4 words to 0x8c010..0x8c013')
    for k in range(4):
        sim.dm.pop(0x8C010 + k, None)
    say(sim.u[U_IMASK] == 0x8045F80C | 0x10, f'IMASK {sim.u[U_IMASK]:#x}: TMZHI added, nothing else')
    say(sim.u[U_IRPTL] == 0x4000000, 'IRPTL: the stale TMZHI latch cleared, nothing else')
    say(sim.u[U_TPERIOD] == hk.PCS_PERIOD and sim.u[U_MODE2] & 0x20, f'TPERIOD {hk.PCS_PERIOD}, TIMEN on')
    d = [sim.dm[hk.PCS_D + k] for k in range(26)]
    say(d[0] == 1 and d[1] == 0x8045F80C and d[2] == 0 and d[3] == 45_000_000 and d[5] == 0xC400 and d[23] == n,
        'diag 0..5 and 23 as the install found them')
    say(sim.dm[syms['PCS_ON']] == 1, 'PCS_ON set')
    changed = {k for k in sim.dm if sim.dm[k] != dm0.get(k)}
    allowed = {syms['PCS_ON']} | {hk.PCS_D + k for k in range(26)} | set(range(syms['SAVE'], syms['SAVE'] + 21))
    say(changed <= allowed, f'install wrote only PCS_ON and diag words ({len(changed)} words)')

    # the ISR
    cnt = [0] * (n + 1)
    model_d = list(d)
    isr = syms['PCS_ISR']
    cycles, tick_live, cleared = [], 0, 0
    pcs = [r.choice(starts) + r.randint(0, 3) for _ in range(nsamp // 3)] + \
        [r.randint(0x8C000, 0x17C000) for _ in range(nsamp - nsamp // 3 - 20)] + \
        [r.randint(0, starts[0] - 1) for _ in range(10)] + [starts[0], starts[-1], starts[-1] + 9] + starts[:7]
    for i, pc in enumerate(pcs):
        live = 1000 <= i < 1200
        sim.u[U_IMASK] = (sim.u[U_IMASK] | 0x4000000) if live else (sim.u[U_IMASK] & ~0x4000000)
        sim.u[U_IRPTL] |= 0x4000000
        for k in range(16):
            sim.u[k] = r.getrandbits(32)
        for code in list(range(0x10, 0x20)) + list(range(0x30, 0x40)):
            sim.u[code] = r.getrandbits(19)
        sim.u[0x34] = 0                               # L4 = 0 as most code has it; some samples with L4 set
        if i % 7 == 0:
            sim.u[0x34] = r.randint(1, 1000)
        sim.u[U_MODE1] = r.choice([0x1000, 0x1800, 0x201000, 0x1000 | 0x1000000])
        sim.set(U_ASTATX, r.getrandbits(32) & 0x7FF)
        regs = list(sim.u[0:16]), [sim.u[c] for c in range(0x10, 0x40)], sim.u[U_MODE1], sim.get(U_ASTATX)
        dm0 = dict(sim.dm)
        sim.u[U_PCSTK] = pc
        sim.pc, sim.pcstk, sim.loops, sim.pending_branch = isr, [], [], None
        c0 = sim.cycles
        while sim.step():
            if sim.cycles - c0 > 5000:
                raise SystemExit(f'ISR: no RTI (pc {sim.pc:#x})')
        cycles.append(sim.cycles - c0)
        # model
        k = bisect.bisect_right(starts, pc) - 1
        if k < 0:
            k = n
            model_d[22] = pc
        cnt[k] += 1
        model_d[7] += 1
        if model_d[7] <= 8:
            model_d[12 + model_d[7]] = pc
        model_d[21] = pc
        model_d[25] = max(model_d[25], k)
        if live:
            model_d[12] += 1
            tick_live += 1
        want_clear = live and model_d[12] % 64 != 0
        cleared += not (sim.u[U_IRPTL] & 0x4000000)
        if bool(sim.u[U_IRPTL] & 0x4000000) == want_clear:
            say(False, f'sample {i}: TMZLI latch {"kept" if want_clear else "cleared"}')
            break
        got = [sim.dm[hk.PCS_CNT + j] for j in range(n + 1)]
        if got != cnt:
            say(False, f'sample {i} pc {pc:#x}: counters differ (model bucket {k})')
            break
        if (list(sim.u[0:16]), [sim.u[c] for c in range(0x10, 0x40)], sim.u[U_MODE1], sim.get(U_ASTATX)) != regs \
                or sim.stsstk:
            say(False, f'sample {i}: registers, MODE1, ASTAT or the status stack not as they were')
            break
        tc = sim.u[U_TCOUNT]
        if not hk.PCS_PERIOD - 0x10000 - 200 <= tc <= hk.PCS_PERIOD + 0x10000:
            say(False, f'sample {i}: TCOUNT {tc}')
            break
        changed = {a for a in sim.dm if sim.dm[a] != dm0.get(a)}
        okw = {hk.PCS_CNT + k, syms['PCS_X']} | {hk.PCS_D + j for j in range(26)} | \
            set(range(syms['PCS_S'], syms['PCS_S'] + 7))
        if not changed <= okw:
            say(False, f'sample {i}: wrote {sorted(hex(a) for a in changed - okw)[:4]}')
            break
    else:
        say(True, f'{len(pcs)} samples: counters as the model, registers / MODE1 / ASTAT / status stack kept, '
                  f'TCOUNT in range, nothing else written')
    dd = [sim.dm[hk.PCS_D + k] for k in range(26)]
    for j in (7, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 25):
        if dd[j] != model_d[j]:
            say(False, f'diag word {j}: {dd[j]:#x}, model {model_d[j]:#x}')
    say(dd[9] & 0x4000000 and dd[11] & 0x1000, 'diag OR / AND words updated')
    say(tick_live == 200 and cleared >= 196, f'TMZLI live for {tick_live} samples: latch cleared {cleared} times')
    print(f'  ISR: {min(cycles)}..{max(cycles)} instructions (ssim, DDR2 latency not modelled)')
    print('PCS check: ' + ('ALL OK' if not bad else f'{len(bad)} FAILED'))
    return not bad


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
