#!/usr/bin/env python3
"""tankdma_patch.py - the reverb tank (primitive 0x43f, routine 0x8e721) gets its delay-line reads by external-port
DMA, channel 1 (unused by the stock and by NAM), instead of by the core from DDR2.

Each call, line k (0..7) reads 8 words of the ring (DDR2, B3 = DM(7,I0), L3 = 0x13000) at
base + k*0x2600 + off_k, base = DM(8,I0), off_k = DM(0xf + 5k, I0). At the end of a call (the routine's RTS) the
next call's base is known; with the offsets of now, one circular scatter/gather TCB fetches those 64 words into BUF
(Block 2) while the rest of the block runs. At the start of the next call's line loop (0x8e751) a check: the TCB
was for this instance (I0), this base, these offsets, this fill count DM(9,I0), and the channel is idle. Then the
loop reads BUF (production) or the core compares BUF with DDR2 and counts (--verify). Else the core fills BUF from
DDR2 as the stock reads did. Offsets not all in -0x25F8..-16 or all in 0..0x25E8 (a read window that could meet
the writes of the call before) get no DMA. Outputs and state are bit for bit the stock ones (ssim, with a model of the DMA: --check).

usage: python tools/tankdma_patch.py IMAGE.hxf [--verify] [--check]  -> build/<image>_TankDma[V].hxf
       python tools/tankdma_patch.py --read                            counters (and the first mismatch, --verify)
"""
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

ENTRY = 0x8e721
CODE48 = 0xC4CCC                       # Block 2 gap above the FX EQ (0xC6F00..0xC7327): normal words 0xC7332..
D = 0xC7500                            # data, normal words; then tankfix's scratch 0xC7620; the gap ends 0xC7674
BUF, TL, TCB, TAG, SV, CNT = D, D + 0x40, D + 0x50, D + 0x60, D + 0x70, D + 0x90
SNB, SNE = D + 0xA0, D + 0xE0          # --verify: the first mismatch: BUF, and the ring as the core reads it
DEND = D + 0x120
T_I0, T_BASE, T_FILL, T_OFF = TAG, TAG + 1, TAG + 2, TAG + 3
C_HIT, C_MISS, C_BAD, C_WAIT, C_SKIP, C_START, C_STUCK, C_SNAP, C_BADCALLS = range(CNT, CNT + 9)
DMAC1, CPEP1, ICEP1 = 0x180C, 0x1836, 0x1835
DEN, CHEN, CBEN, DFLSH, TLEN = 1, 4, 0x10, 0x20, 0x200
BUSYM = 1 << 20 | 1 << 21 | 1 << 22 | 1 << 24          # DMAS, CHS, TLS, EXTS
EP1IMSK = 1 << 17
S = 0x2600
OFFMAX = 0x25E8
OFFNEG = 0x25F8
TCB_INIT = [0, 0x13000, 0, TL & 0x7FFFF, 8, 1, 0, 8, 1, BUF]   # CP EL EB TP TC EM EI IC IM II (HRM table 3-27)
LOOP_EDITS = {0x8e75c: 'MODIFY(I3, 0x2600);', 0x8e75d: 'R2 = DM(I1,M2);',
              0x8e75e: 'R2 = DM(I1,M2), PM(I9,M9) = R2;', 0x8e760: 'R2 = DM(I1,M2), PM(I9,M9) = R2;',
              0x8e761: 'R2 = DM(I1,M2), PM(I9,M9) = R2;', 0x8e771: 'NOP;'}
STOCK_AT = {0x8e751: 'DM(0xa,I0)=R7', 0x8e7a6: 'RTS(DB,LR)', 0x8e75c: 'MODIFY(I3,M3)', 0x8e75d: 'R2=DM(I3,M2)',
            0x8e75e: 'R2=DM(I3,M2),PM(I9,M9)=R2', 0x8e760: 'R2=DM(I3,M2),PM(I9,M9)=R2',
            0x8e761: 'R2=DM(I3,M2),PM(I9,M9)=R2', 0x8e771: 'MODIFY(I3,M7)'}


def inc(a):
    return [f'    R0 = DM({a:#x});', '    R0 = R0 + 1;', f'    DM({a:#x}) = R0;']


def source(verify):
    s = [f'.section pm {CODE48:#x}', 'TD_PRE:', '    DM(0xa,I0) = R7;', '    PUSH STS;']
    s += [f'    DM({SV + k:#x}) = {r};' for k, r in enumerate(('R0', 'R1', 'R2', 'R3', 'R4', 'I1', 'L1', 'M3', 'M7'))]
    s += ['    R3 = 0;', f'    R1 = {BUSYM:#x};', f'    R0 = DM({DMAC1:#x});', '    R0 = R0 AND R1;',
          '    IF EQ JUMP tp_idle;']
    s += inc(C_WAIT)
    # waited for a transfer (ours, or another user's started after ours completed: every user starts only on an idle
    # channel): once idle, our slot is whole; only a stuck channel, switched off, may have cut ours short
    s += ['    R2 = 4000;', 'tp_wt:', f'    R0 = DM({DMAC1:#x});', '    R0 = R0 AND R1;',
          '    IF EQ JUMP tp_idle;', '    R2 = R2 - 1;', '    IF NE JUMP tp_wt;']
    s += inc(C_STUCK)                                   # HRM p. 3-124: DEN off, wait for EXTS, ICEP and DMAC 0
    s += ['    R0 = 0;', f'    DM({DMAC1:#x}) = R0;', f'    R1 = {1 << 24:#x};', '    R2 = 4000;', 'tp_ex:',
          f'    R0 = DM({DMAC1:#x});', '    R0 = R0 AND R1;', '    IF EQ JUMP tp_exd;', '    R2 = R2 - 1;',
          '    IF NE JUMP tp_ex;', 'tp_exd:', '    R0 = 0;', f'    DM({ICEP1:#x}) = R0;', f'    DM({DMAC1:#x}) = R0;',
          f'    DM({CPEP1:#x}) = R0;', '    R3 = 1;']
    s += ['tp_idle:', f'    R0 = DM({T_I0:#x});', '    R1 = I0;', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;',
          f'    R0 = DM({T_BASE:#x});', '    R1 = I3;', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;',
          f'    R0 = DM({T_FILL:#x});', '    R1 = DM(9,I0);', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;']
    for k in range(8):
        s += [f'    R0 = DM({T_OFF + k:#x});', f'    R1 = DM({0xf + 5 * k:#x},I0);', '    COMP(R0,R1);',
              '    IF NE R3 = R3 + 1;']
    s += ['    R0 = 0;', f'    DM({T_I0:#x}) = R0;', f'    I1 = {BUF:#x};', '    L1 = 0;', '    R3 = PASS R3;',
          '    IF NE JUMP tp_fill;']
    s += inc(C_HIT)
    if verify:      # compare BUF with the ring, as the stock loop reads it; I3 comes back to where it was
        s += ['    R4 = 0;', '    LCNTR = 8, DO tv_l UNTIL LCE;', '        R0 = DM(4,I5);', '        M3 = R0;',
              '        R1 = 0x25f8;', '        R1 = R1 - R0;', '        M7 = R1;', '        MODIFY(I3,M3);',
              '        LCNTR = 8, DO tv_w UNTIL LCE;', '            R0 = DM(I3,M2);', '            R1 = DM(I1,M2);',
              '            COMP(R0,R1);', 'tv_w:       IF NE R4 = R4 + 1;', '        MODIFY(I3,M7);',
              'tv_l: MODIFY(I5,M5);', '    I5 = B5;']
        s += [f'    R0 = DM({C_BAD:#x});', '    R0 = R0 + R4;', f'    DM({C_BAD:#x}) = R0;', '    R4 = PASS R4;',
              '    IF EQ JUMP tp_out;']
        s += inc(C_BADCALLS)
        s += [f'    R0 = DM({C_SNAP:#x});', '    R0 = PASS R0;', '    IF NE JUMP tp_out;', '    R0 = 1;',
              f'    DM({C_SNAP:#x}) = R0;', f'    I1 = {SNE:#x};', '    LCNTR = 8, DO ts_l UNTIL LCE;',
              '        R0 = DM(4,I5);', '        M3 = R0;', '        R1 = 0x25f8;', '        R1 = R1 - R0;',
              '        M7 = R1;', '        MODIFY(I3,M3);', '        LCNTR = 8, DO ts_w UNTIL LCE;',
              '            R0 = DM(I3,M2);', 'ts_w:       DM(I1,M2) = R0;', '        MODIFY(I3,M7);',
              'ts_l: MODIFY(I5,M5);', f'    DM({SV + 9:#x}) = I2;', f'    DM({SV + 10:#x}) = L2;', '    L2 = 0;', f'    I1 = {BUF:#x};', f'    I2 = {SNB:#x};',
              '    LCNTR = 64, DO ts_c UNTIL LCE;', '        R0 = DM(I1,M2);', 'ts_c:   DM(I2,M2) = R0;',
              f'    I2 = DM({SV + 9:#x});', f'    L2 = DM({SV + 10:#x});',
              '    I5 = B5;', '    JUMP tp_out;']
    else:
        s += ['    JUMP tp_out;']
    s += ['tp_fill:']
    s += inc(C_MISS)
    if not verify:  # the stock reads, into BUF
        s += ['    LCNTR = 8, DO tf_l UNTIL LCE;', '        R0 = DM(4,I5);', '        M3 = R0;', '        R1 = 0x25f8;',
              '        R1 = R1 - R0;', '        M7 = R1;', '        MODIFY(I3,M3);',
              '        LCNTR = 8, DO tf_w UNTIL LCE;', '            R0 = DM(I3,M2);', 'tf_w:       DM(I1,M2) = R0;',
              '        MODIFY(I3,M7);', 'tf_l: MODIFY(I5,M5);', '    I5 = B5;']
    s += ['tp_out:']
    if verify:
        s += [f'    I1 = DM({SV + 5:#x});', f'    L1 = DM({SV + 6:#x});']
    else:
        s += [f'    I1 = {BUF:#x};']
    s += [f'    {r} = DM({SV + k:#x});' for k, r in enumerate(('R0', 'R1', 'R2', 'R3', 'R4')) ]
    s += [f'    M3 = DM({SV + 7:#x});', f'    M7 = DM({SV + 8:#x});', '    POP STS;', '    JUMP 0x8e752;']

    # the end: R15 = I3 and DM(8,I0) = R15 ran in the JUMP's delay slots; I3 is the next call's base
    s += ['TD_END:', '    PUSH STS;']
    s += [f'    DM({SV + 0x10 + k:#x}) = {r};' for k, r in enumerate(('R0', 'R1', 'R2', 'R4'))]
    if not verify:
        s += [f'    I1 = DM({SV + 5:#x});', f'    L1 = DM({SV + 6:#x});']
    s += [f'    R1 = {BUSYM:#x};', f'    R0 = DM({DMAC1:#x});', '    R0 = R0 AND R1;', '    IF NE JUMP te_skip;',
          '    R0 = LRPTL;', f'    R1 = {EP1IMSK:#x};', '    R0 = R0 AND R1;', '    IF NE JUMP te_skip;',
          '    R2 = 0x80000000;', '    R4 = 0x7fffffff;']
    for k in range(8):
        s += [f'    R0 = DM({0xf + 5 * k:#x},I0);', f'    DM({T_OFF + k:#x}) = R0;', '    R2 = MAX(R2, R0);',
              '    R4 = MIN(R4, R0);', f'    R1 = {k * S:#x};', '    R1 = R0 + R1;',
              f'    DM({TL + k:#x}) = R1;']
    # all in -0x25F8..-16 (behind the writes) or all in 0..0x25E8: no read window meets this call's writes
    s += ['    R1 = -16;', '    COMP(R2,R1);', '    IF GT JUMP te_pos;', f'    R1 = {-OFFNEG & 0xFFFFFFFF:#x};',
          '    COMP(R4,R1);', '    IF LT JUMP te_skip;', '    JUMP te_go;', 'te_pos:', '    R4 = PASS R4;',
          '    IF LT JUMP te_skip;', f'    R1 = {OFFMAX:#x};', '    COMP(R2,R1);', '    IF GT JUMP te_skip;', 'te_go:',
          '    R0 = B3;', f'    DM({TCB + 2:#x}) = R0;', '    R0 = I3;',
          f'    DM({TCB + 6:#x}) = R0;', f'    DM({T_BASE:#x}) = R0;', '    R0 = DM(9,I0);', f'    DM({T_FILL:#x}) = R0;',
          '    R0 = I0;', f'    DM({T_I0:#x}) = R0;', f'    R0 = {DFLSH:#x};', f'    DM({DMAC1:#x}) = R0;', '    R0 = 0;',
          f'    DM({CPEP1:#x}) = R0;', f'    R0 = {DEN | CHEN | CBEN | TLEN:#x};', f'    DM({DMAC1:#x}) = R0;',
          f'    R0 = {(TCB + 9) & 0x7FFFF:#x};', f'    DM({CPEP1:#x}) = R0;']
    s += inc(C_START)
    s += ['    JUMP te_out;', 'te_skip:']
    s += inc(C_SKIP)
    s += ['    R0 = 0;', f'    DM({T_I0:#x}) = R0;', 'te_out:']
    s += [f'    {r} = DM({SV + 0x10 + k:#x});' for k, r in enumerate(('R0', 'R1', 'R2', 'R4'))]
    s += ['    POP STS;', '    RTS (LR);']
    return '\n'.join(s) + '\n'


def build(base, verify):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw, sasm
    img = dop.Image(base)
    for a, t in STOCK_AT.items():
        got = vd.disasm_pm({a: img.code[a]}, a, a + 1)[0].text.replace(' ', '')
        if got != t:
            raise SystemExit(f'tankdma_patch: {a:#x} holds "{got}", not "{t}"')
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    secs, syms = sasm.assemble(source(verify), 'tankdma')
    words = [x for x in secs if x.kind == 'pm'][0].words
    n_lo, n_hi = 0xC0000 + (CODE48 - 0xC0000) * 3 // 2, 0xC0000 + (CODE48 + len(words) + 1 - 0xC0000) * 3 // 2
    if n_hi > D:
        raise SystemExit(f'tankdma_patch: {len(words)} instructions run into the data at {D:#x}')
    for i, tag, cnt, addr in fg.ldr_records(e2):
        lo, hi = (0xC0000 + (addr - 0xC0000) * 3 // 2, 0xC0000 + (addr + cnt - 0xC0000) * 3 // 2) if tag == 5 \
            else (addr, addr + cnt)
        if lo < 0xC7660 and n_lo < hi and 0xC0000 <= lo < 0xC8000:
            raise SystemExit(f'tankdma_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets our room')
    one = lambda t, a: tw.one(f'.section pm {a:#x}\n    {t}\n')[0][0]
    edits = {0x8e751: one(f'JUMP {syms["TD_PRE"]:#x};', 0x8e751),
             0x8e7a6: one(f'JUMP {syms["TD_END"]:#x} (DB);', 0x8e7a6)}
    if not verify:
        edits.update({a: one(t, a) for a, t in LOOP_EDITS.items()})
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, v in edits.items():
        doa.set_pm(w, own, a, v)
    data = [0] * (DEND - D)
    data[TCB - D:TCB - D + 10] = TCB_INIT
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w),
                                     pa.pack_init_l48(CODE48, words) + pa.pack_init_l32(D, data))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + ('_TankDmaV' if verify else '_TankDma')
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    print(f'tankdma{"(verify)" if verify else ""}: {len(words)} instructions at {CODE48:#x} (normal {n_lo:#x}), '
          f'data {D:#x}..{DEND:#x}; {len(edits)} edits')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, 'ALL OK' in r.stdout


def dma_model(s):
    """EP DMA channel 1, circular scatter/gather as the unit does it (2026-12-18, --verify): block t reads
    EIEP + TL[t] + EMEP*j, j = 0..ICEP-1 (HRM table 4-28 says j = 1..ICEP: one word off on the unit), wrapped into
    EBEP..EBEP+ELEP, to IIEP onward. Returns whether it ran."""
    if not (s.rd(DMAC1) & DEN) or not (s.rd(CPEP1) & 0x7FFFF):
        return False
    cp = 0x80000 | (s.rd(CPEP1) & 0x7FFFF)
    t = [s.rd(cp - 9 + k) for k in range(10)]
    _, el, eb, tp, tc, em, ei, ic, im, ii = t
    tp, ii = 0x80000 | (tp & 0x7FFFF), 0x80000 | (ii & 0x7FFFF)
    n = 0
    for k in range(tc):
        off = s.rd(tp + k)
        off = off - (1 << 32) if off & 0x80000000 else off
        for j in range(1, ic + 1):
            ea = eb + ((ei + off + em * (j - 1) - eb) % el)
            s.wr(ii + im * n, s.rd(ea))
            n += 1
    s.wr(CPEP1, 0)
    return True


def _case(job):
    """one (seed, ring position, case) of check(), in a worker process."""
    import dsp_opt_prove as P
    import par
    stock, out, verify, seed, pos, cname, mod = job
    f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
    i0, i1 = par.image(stock), par.image(out)
    skip = set(range(0x9b576, 0x9b5b6)) | set(range(D, DEND)) | set(range(0xC7620, 0xC7660)) | {DMAC1, CPEP1, ICEP1}
    bad, runs, hits, cmpw = [], 0, 0, 0
    h = {7: 0x400000, 8: 0x400000 + pos, 9: 0x100 + seed, 3: f2u(0.5), 4: f2u(0.8), 5: 0, 6: 0,
         0xa: f2u(0.3), 2: f2u(0.2)}
    for k in range(8):
        r = 0xb + 5 * k
        h.update({r: f2u(0.3), r + 1: f2u(0.1 * seed), r + 2: f2u(0.7), r + 3: f2u(0.2),
                  r + 4: ((0x25E8 if k == seed else 0x400 + 0x123 * k + seed * 7) if seed < 2 else
                          (-0x25F8 if k == seed else -0x691 - 0x9b * k - seed) & 0xFFFFFFFF)})
    if mod == 'oor':
        h[0xb + 5 * 3 + 4] = 0x25F0 if seed < 2 else (-15 & 0xFFFFFFFF)
    sims = [P.make_sim(i, {}, seed, ENTRY, h) for i in (i0, i1)]
    for sm in sims:
        for a in (DMAC1, CPEP1, ICEP1):
            sm.dm[a] = 0
        sm.u[0x7D] = 0          # LRPTL
        for a in range(D, DEND):
            sm.dm[a] = 0
        for k in range(10):
            sm.dm[TCB + k] = TCB_INIT[k]
    u0 = [list(sm.u) for sm in sims]
    ok = True
    for call in range(3):
        if call:
            for sm, u in zip(sims, u0):
                sm.u[:] = u
            if mod == 'chg' and call == 2:
                for sm in sims:
                    sm.dm[sm.u[0x10] + 0xb + 5 * 5 + 4] += 3
            if mod == 'fill' and call == 2:
                for sm in sims:
                    sm.dm[sm.u[0x10] + 9] = 0
        rr = [P.run(sm, ENTRY, 400000) for sm in sims]
        runs += 1
        if rr[0][0] != 'ok' or rr[1][0] != 'ok':
            bad.append((seed, hex(pos), cname, call, rr[0][0], rr[1][1] if rr[1][0] != 'ok' else ''))
            ok = False
            break
        keys = (set(sims[0].dm) | set(sims[1].dm)) - skip
        diff = [k for k in keys if sims[0].rd(k) != sims[1].rd(k)]
        regs = [n for n in range(0x50) if sims[0].u[n] != sims[1].u[n] and n not in (0x14, 0x44)]
        cmpw += len(keys)
        if diff or regs:
            bad.append((seed, hex(pos), cname, call, [hex(k) for k in diff[:4]], [hex(n) for n in regs]))
            ok = False
            break
        dma_model(sims[1])
    hits += sims[1].rd(C_HIT)
    if verify and sims[1].rd(C_BAD):
        bad.append((seed, hex(pos), cname, 'verify counted', sims[1].rd(C_BAD)))
    return bad, runs, hits, cmpw


def check(stock, out, verify):
    """ssim, two calls in a row, the DMA model between them: every memory word but the scratches and our data,
    every register but I4/B4 (tankfix), as the stock image; with offsets changed between calls, out of range,
    and a ring position at the wrap. The cases run in parallel (tools/par.py)."""
    import par
    cases = [('same', None), ('off changes', 'chg'), ('off out of range', 'oor'), ('fill reset', 'fill')]
    jobs = [(stock, out, verify, seed, pos, cname, mod) for seed in range(4)
            for pos in (0x1234, 0x13000 - 3, 0x13000 - 0x2600 * 7 - 0x400) for cname, mod in cases]
    bad, runs, hits, cmpw = [], 0, 0, 0
    for b_, r_, h_, c_ in par.pmap(_case, jobs):
        bad += b_
        runs += r_
        hits += h_
        cmpw += c_
    print(('  ok   ' if not bad else '  FAIL ') + f'ssim, {runs} calls (2nd/3rd after the DMA model): every memory word '
          f'but the scratches and every register but I4/B4 as stock ({cmpw} words compared); {hits} DMA hits')
    for b in bad[:5]:
        print('        ', b)
    if not hits:
        print('  FAIL no call took the DMA path')
    return not bad and hits > 0


def read():
    import usb_read as ur
    r = ur.Reader()
    names = ['hit', 'miss', 'bad words', 'busy at start', 'no DMA (skip)', 'DMA started', 'stuck', 'snapshot',
             'bad calls']
    a = r.read(CNT, 9)
    time.sleep(2)
    b = r.read(CNT, 9)
    print('  '.join(f'{n} {v} (+{(w - v) & 0xFFFFFFFF}/2s)' for n, v, w in zip(names, a, b)))
    t = r.read(TAG, 11)
    print('tag: I0 %#x base %#x fill %#x offs %s' % (t[0], t[1], t[2], [hex(x) for x in t[3:]]))
    if b[7]:
        sb, se = r.read(SNB, 64), r.read(SNE, 64)
        d = [(i, hex(x), hex(y)) for i, (x, y) in enumerate(zip(sb, se)) if x != y]
        print('first bad call: %d of 64 differ; first %s' % (len(d), d[:4]))
        print('buf  ', [hex(x) for x in sb[:10]])
        print('ring ', [hex(x) for x in se[:10]])


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read()
    base = os.path.abspath(a[0])
    verify = '--verify' in a
    out, ok = build(base, verify)
    if '--check' in a:
        stock = os.environ.get('TANK_STOCK', base)
        ok &= check(os.path.abspath(stock), out, verify)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
