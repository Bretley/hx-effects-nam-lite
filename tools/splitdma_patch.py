#!/usr/bin/env python3
"""splitdma_patch.py - the reverbs' 8-tap split (primitive 0x43e, routine 0x8e5d7) gets its delay-line reads by
external-port DMA (channel 1), for up to 4 instances (HX Room has 2; Plate, Room, Hall, Glitz, Shimmer ... 1).

The routine: ring B3/L3 (PM(0,I8), DM(9,I0), halved by a mode flag), position p = PM(1,I8); it writes 8 input samples
at p..p+7 (PM(1,I8) = p+8 for the next call), then reads 8 taps of 8: tap 0 at p+8+off_0, tap k at p+off_k
(off_k = DM(k,I0); I3 is reset to p after each tap). At the RTS the next call's reads are known: one circular
scatter/gather TCB (8 taps) fetches them into the instance's slot. Slots by call order in the block (as
diffdma_patch.py). At the next call (hook at 0x8e610, after the input copy, before the taps) the slot is checked
(owner, position, ring, offsets); on a hit a copy of the tap loop reads the slot; on a miss the stock loop runs. A
hit lets the end hook skip its compares. Taps that could meet the next call's input writes (|d| < 8 or > L3-8, d the
tap's offset from the next position) get no DMA. --verify: on a hit the slot is compared with DDR2 and counted.
Outputs and state are bit for bit the stock ones (ssim with the DMA model, --check).

usage: python tools/splitdma_patch.py IMAGE.hxf [--verify] [--check]   -> build/<image>_SplitDma[V].hxf
       python tools/splitdma_patch.py --read LAYOUT.json
"""
import json
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

DMAC1, CPEP1, ICEP1 = 0x180C, 0x1836, 0x1835
DEN, CHEN, CBEN, DFLSH, TLEN = 1, 4, 0x10, 0x20, 0x200
BUSYM = 1 << 20 | 1 << 21 | 1 << 22 | 1 << 24

DATA_LO = int(os.environ.get('SPLIT_LO', '0xC7A50'), 0)      # after diffdma's data (NAM's code room, empty without NAM)
DATA_END = int(os.environ.get('SPLIT_END', '0xC7E00'), 0)
ENTRY, PRE_AT, LOOP_LO, LOOP_HI, AFTER, END_AT = 0x8e5d7, 0x8e610, 0x8e611, 0x8e627, 0x8e627, 0x8e62a
DROP = (0x8e614,)                                            # MODIFY(I3,M4): the copy reads the slot in order
READS = (0x8e615, 0x8e616, 0x8e618, 0x8e619)                 # DM(I3,M3) -> DM(I1,M3)
NT = 8
NSLOT = 4
O_OWN, O_POS, O_B3, O_L3, O_CHK, O_OFF, O_TL, O_TCB, O_BUF = 0, 1, 2, 3, 4, 5, 13, 21, 32
SLOT = 96
C_HIT, C_MISS, C_BAD, C_WAIT, C_SKIP, C_BUILD, C_NODMA, C_START = range(8)
NCNT = 8
CNAMES = ['hit', 'miss', 'bad words', 'waited', 'busy at end', 'rebuilt', 'no DMA (range)', 'started']
STOCK = {0x8e610: 'R4=DM(8,I0)', 0x8e62a: 'RTS(DB,LR)', 0x8e614: 'MODIFY(I3,M4)', 0x8e615: 'R3=DM(I3,M3)',
         0x8e616: 'F1=F3*F7,R3=DM(I3,M3)', 0x8e618: 'F1=F3*F7,R3=DM(I3,M3),PM(I10,M10)=R1',
         0x8e619: 'F1=F3*F7,R3=DM(I3,M3),PM(I10,M10)=R1', 0x8e626: 'I3=R0', 0x8e5f2: 'L1=0x10'}


def code48(normal):
    return 0xC0000 + ((normal - 0xC0000) * 2 + 2) // 3


def layout(code_words):
    c48 = code48(DATA_LO)
    code_lo = 0xC0000 + (c48 - 0xC0000) * 3 // 2
    code_hi = 0xC0000 + (c48 + code_words + 1 - 0xC0000) * 3 // 2 + 1
    a = {'CODE48': c48, 'code_lo': code_lo, 'code_hi': code_hi, 'SV': code_hi, 'CNT': code_hi + 16,
         'IDX': code_hi + 16 + NCNT, 'CUR': code_hi + 17 + NCNT}
    a['SLOTS'] = (a['CUR'] + 16) & ~15
    a['END'] = a['SLOTS'] + NSLOT * SLOT
    if a['END'] > DATA_END:
        raise SystemExit(f'splitdma_patch: data runs to {a["END"]:#x}, past {DATA_END:#x}')
    return a


def inc(a, r='R3'):
    return [f'    {r} = DM({a:#x});', f'    {r} = {r} + 1;', f'    DM({a:#x}) = {r};']


def loop_copy(text):
    labels, out = {}, []
    for a in range(LOOP_LO, LOOP_HI):
        if ' DO ' in text[a]:
            labels[int(text[a].split(' DO ')[1].split()[0], 0)] = None
    for a in range(LOOP_LO, LOOP_HI):
        if a in DROP:
            continue
        t = text[a]
        if ' DO ' in t:
            end = int(t.split(' DO ')[1].split()[0], 0)
            t = t.split(' DO ')[0].rstrip(', ') + f', DO lc_{end:x} UNTIL LCE'
        if a in READS:
            t = t.replace('DM(I3,M3)', 'DM(I1,M3)')
        out.append((f'lc_{a:x}: ' if a in labels else '    ') + t + ';')
    return out


def source(lay, text, verify):
    sv, cnt, S0 = lay['SV'], lay['CNT'], lay['SLOTS']
    s = [f'.section pm {lay["CODE48"]:#x}']
    # ---- PRE at 0x8e610 (R0 = p, I3 = p + 8; R1, R3, R4, R9, R12 are rewritten before they are read)
    s += ['SP:', f'    R1 = DM({S0 + O_OWN:#x});', '    R3 = I0;', '    COMP(R1,R3);', '    IF EQ JUMP sp_z;',
          f'    R1 = DM({lay["IDX"]:#x});', '    R1 = R1 + 1;', '    JUMP sp_i;', 'sp_z:', '    R1 = 0;', 'sp_i:',
          f'    DM({lay["IDX"]:#x}) = R1;', f'    R3 = {NSLOT};', '    COMP(R1,R3);', '    IF GE JUMP sp_none;',
          '    R3 = LSHIFT R1 BY 5;', '    R1 = R3 + R3;', '    R1 = R1 + R3;', f'    R3 = {S0:#x};', '    R1 = R1 + R3;',
          f'    DM({lay["CUR"]:#x}) = R1;', f'    DM({sv:#x}) = I1;', '    I1 = R1;', '    R1 = 0;', f'    DM({O_CHK},I1) = R1;',
          f'    R3 = DM({O_POS},I1);', '    COMP(R3,R0);', '    IF NE JUMP sp_miss;',
          f'    R3 = DM({O_OWN},I1);', '    R9 = I0;', '    COMP(R3,R9);', '    IF NE JUMP sp_miss;',
          f'    R3 = DM({O_B3},I1);', '    R9 = B3;', '    COMP(R3,R9);', '    IF NE JUMP sp_miss;',
          f'    R3 = DM({O_L3},I1);', '    R9 = L3;', '    COMP(R3,R9);', '    IF NE JUMP sp_miss;']
    for k in range(NT):
        s += [f'    R3 = DM({O_OFF + k},I1);', f'    R9 = DM({k},I0);', '    COMP(R3,R9);', '    IF NE JUMP sp_miss;']
    s += [f'    R3 = DM({DMAC1:#x});', f'    R9 = {BUSYM:#x};', '    R3 = R3 AND R9;', '    IF NE JUMP sp_wait;', 'sp_go:',
          '    R3 = 1;', f'    DM({O_CHK},I1) = R3;'] + inc(cnt + C_HIT)
    if verify:
        # tap 0 at I3 + off_0, tap k at R0 + off_k: compare with the slot; then the stock loop
        s += [f'    DM({sv + 1:#x}) = I6;', f'    DM({sv + 2:#x}) = B6;', f'    DM({sv + 3:#x}) = L6;', f'    DM({sv + 4:#x}) = M6;',
              '    R1 = I1;', f'    R3 = {O_BUF};', '    R1 = R1 + R3;', '    I1 = R1;', '    L1 = 0;', '    B6 = B3;', '    L6 = L3;',
              '    R12 = 0;', '    R4 = I3;', f'    R9 = 0;']
        for k in range(NT):
            s += [f'    I6 = {"R4" if k == 0 else "R0"};', f'    R1 = DM({k},I0);', '    M6 = R1;', '    MODIFY(I6,M6);',
                  f'    LCNTR = 8, DO sv_{k} UNTIL LCE;', '        R1 = DM(I6,1);', '        R3 = DM(I1,1);',
                  '        COMP(R1,R3);', f'sv_{k}: IF NE R12 = R12 + 1;']
        s += [f'    R1 = DM({cnt + C_BAD:#x});', '    R1 = R1 + R12;', f'    DM({cnt + C_BAD:#x}) = R1;',
              f'    I6 = DM({sv + 1:#x});', f'    B6 = DM({sv + 2:#x});', f'    L6 = DM({sv + 3:#x});', f'    M6 = DM({sv + 4:#x});',
              f'    I6 = DM({sv + 1:#x});', '    L1 = 0x10;', f'    I1 = DM({sv:#x});', '    R4 = DM(8,I0);', '    JUMP 0x8e611;']
    else:
        s += ['    R1 = I1;', f'    R3 = {O_BUF};', '    R1 = R1 + R3;', '    I1 = R1;', '    L1 = 0;', '    R4 = DM(8,I0);', 'LC0:']
        s += loop_copy(text)
        s += ['    L1 = 0x10;', f'    I1 = DM({sv:#x});', f'    JUMP {AFTER:#x};']
    s += ['sp_wait:'] + inc(cnt + C_WAIT)
    s += ['    R4 = 4000;', 'sw_l:', f'    R3 = DM({DMAC1:#x});', f'    R9 = {BUSYM:#x};', '    R3 = R3 AND R9;', '    IF EQ JUMP sp_go;',
          '    R4 = R4 - 1;', '    IF NE JUMP sw_l;', '    R3 = 0;', f'    DM({DMAC1:#x}) = R3;', f'    DM({CPEP1:#x}) = R3;',
          '    R3 = -1;', f'    DM({O_POS},I1) = R3;']
    s += ['sp_miss:'] + inc(cnt + C_MISS) + [f'    I1 = DM({sv:#x});', '    R4 = DM(8,I0);', '    JUMP 0x8e611;']
    s += ['sp_none:', '    R3 = 64;', '    COMP(R1,R3);', '    IF LT JUMP sp_n2;', '    R1 = 0;', f'    DM({S0 + O_OWN:#x}) = R1;',
          '    R1 = -1;', f'    DM({lay["IDX"]:#x}) = R1;', 'sp_n2:', '    R1 = 0;', f'    DM({lay["CUR"]:#x}) = R1;',
          '    R4 = DM(8,I0);', '    JUMP 0x8e611;']

    # ---- END at the RTS (delay slots ran): I3 = p, PM(1,I8) = p + 8 = the next call's p
    sv2 = sv + 6
    s += ['SE:', '    PUSH STS;', f'    DM({sv2:#x}) = R1;', f'    DM({sv2 + 1:#x}) = R3;', f'    DM({sv2 + 2:#x}) = R9;',
          f'    DM({sv2 + 3:#x}) = I1;', f'    R1 = DM({lay["CUR"]:#x});', '    R1 = PASS R1;', '    IF EQ JUMP se_out;', '    I1 = R1;',
          f'    R1 = DM({DMAC1:#x});', f'    R3 = {BUSYM:#x};', '    R1 = R1 AND R3;', '    IF NE JUMP se_busy;',
          f'    R1 = DM({O_CHK},I1);', '    R1 = PASS R1;', '    IF NE JUMP se_go;',
          f'    R1 = DM({O_OWN},I1);', '    R3 = I0;', '    COMP(R1,R3);', '    IF NE JUMP se_build;',
          f'    R1 = DM({O_B3},I1);', '    R3 = B3;', '    COMP(R1,R3);', '    IF NE JUMP se_build;',
          f'    R1 = DM({O_L3},I1);', '    R3 = L3;', '    COMP(R1,R3);', '    IF NE JUMP se_build;']
    for k in range(NT):
        s += [f'    R1 = DM({O_OFF + k},I1);', f'    R3 = DM({k},I0);', '    COMP(R1,R3);', '    IF NE JUMP se_build;']
    s += ['se_go:', '    R1 = 0;', f'    DM({O_CHK},I1) = R1;', '    R1 = PM(1,I8);', f'    DM({O_POS},I1) = R1;',
          f'    DM({O_TCB + 6},I1) = R1;', '    R3 = I1;', f'    R1 = {O_TCB + 9};', '    R3 = R3 + R1;', '    R1 = 0x7ffff;',
          '    R3 = R3 AND R1;', f'    R1 = {DFLSH:#x};', f'    DM({DMAC1:#x}) = R1;', '    R1 = 0;', f'    DM({CPEP1:#x}) = R1;',
          f'    R1 = {DEN | CHEN | CBEN | TLEN:#x};', f'    DM({DMAC1:#x}) = R1;', f'    DM({CPEP1:#x}) = R3;']
    if verify:
        s += inc(cnt + C_START, 'R1')
    s += ['se_out:', f'    R1 = DM({sv2:#x});', f'    R3 = DM({sv2 + 1:#x});', f'    R9 = DM({sv2 + 2:#x});',
          f'    I1 = DM({sv2 + 3:#x});', '    POP STS;', '    RTS (LR);']
    s += ['se_busy:'] + inc(cnt + C_SKIP, 'R1') + ['    R1 = -1;', f'    DM({O_POS},I1) = R1;', '    R1 = 0;',
                                                   f'    DM({O_CHK},I1) = R1;', '    JUMP se_out;']
    # rebuild: owner, ring, offsets; tap list d_0 = 8 + off_0, d_k = off_k; every 8 <= |d| <= L3 - 8, or no DMA
    s += ['se_build:'] + inc(cnt + C_BUILD, 'R1')
    s += ['    R1 = -1;', f'    DM({O_POS},I1) = R1;', '    R1 = 0;', f'    DM({O_CHK},I1) = R1;', f'    DM({O_L3},I1) = R1;',
          '    R1 = I0;', f'    DM({O_OWN},I1) = R1;', '    R9 = L3;', '    R1 = 8;', '    R9 = R9 - R1;']
    for k in range(NT):
        s += [f'    R1 = DM({k},I0);', f'    DM({O_OFF + k},I1) = R1;']
        if k == 0:
            s += ['    R3 = 8;', '    R1 = R1 + R3;']
        s += [f'    DM({O_TL + k},I1) = R1;', '    R1 = ABS R1;', '    R3 = 8;', '    COMP(R1,R3);', '    IF LT JUMP se_no;',
              '    COMP(R1,R9);', '    IF GT JUMP se_no;']
    s += ['    R1 = B3;', f'    DM({O_B3},I1) = R1;', f'    DM({O_TCB + 2},I1) = R1;', '    R1 = L3;', f'    DM({O_L3},I1) = R1;',
          f'    DM({O_TCB + 1},I1) = R1;', '    JUMP se_go;']
    s += ['se_no:'] + inc(cnt + C_NODMA, 'R1') + ['    JUMP se_out;']
    return '\n'.join(s) + '\n'


def init_data(lay):
    d = {lay['IDX']: 0xFFFFFFFF}
    for k in range(NSLOT):
        a = lay['SLOTS'] + SLOT * k
        d[a + O_POS] = 0xFFFFFFFF
        tcb = [0, 0, 0, (a + O_TL) & 0x7FFFF, NT, 1, 0, 8, 1, a + O_BUF]
        d.update({a + O_TCB + i: v for i, v in enumerate(tcb)})
    return d


def build(base, verify):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw, sasm
    img = dop.Image(base)
    text = {a: vd.disasm_pm({a: img.code[a]}, a, a + 1)[0].text for a in range(0x8e5d7, 0x8e62d)}
    for a, t in STOCK.items():
        if text[a].replace(' ', '') != t:
            raise SystemExit(f'splitdma_patch: {a:#x} holds "{text[a]}", not "{t}"')
    lay = layout(0)
    secs, syms = sasm.assemble(source(lay, text, verify), 'splitdma')
    n = len([x for x in secs if x.kind == 'pm'][0].words)
    lay = layout(n)
    secs, syms = sasm.assemble(source(lay, text, verify), 'splitdma')
    words = [x for x in secs if x.kind == 'pm'][0].words
    assert len(words) == n
    c48 = lay['CODE48']
    if not verify:
        k = 0
        for a in range(LOOP_LO, LOOP_HI):
            if a in DROP:
                continue
            w = words[syms['LC0'] - c48 + k]
            if ' DO ' not in text[a] and a not in READS and w != img.code[a]:
                raise SystemExit(f'splitdma_patch: the copy of {a:#x} assembles to {w:#014x}, not {img.code[a]:#014x}')
            k += 1
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in fg.ldr_records(e2):
        lo_, hi_ = (0xC0000 + (addr - 0xC0000) * 3 // 2, 0xC0000 + (addr + cnt - 0xC0000) * 3 // 2) if tag == 5 \
            else (addr, addr + cnt)
        if lo_ < lay['END'] and lay['code_lo'] - 1 < hi_ and 0xC0000 <= lo_ < 0xC8000:
            raise SystemExit(f'splitdma_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets our room')
    one = lambda t, a: tw.one(f'.section pm {a:#x}\n    {t}\n')[0][0]
    edits = {PRE_AT: one(f'JUMP {syms["SP"]:#x};', PRE_AT), END_AT: one(f'JUMP {syms["SE"]:#x} (DB);', END_AT)}
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, v in edits.items():
        doa.set_pm(w, own, a, v)
    init = init_data(lay)
    blocks = pa.pack_init_l48(c48, words) + pa.pack_init_l32(lay['SV'], [init.get(x, 0) for x in range(lay['SV'], lay['END'])])
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w), blocks)
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + ('_SplitDmaV' if verify else '_SplitDma')
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    json.dump(lay, open(os.path.join(ROOT, 'build', stem + '.layout.json'), 'w'))
    print(f'splitdma{"(verify)" if verify else ""}: {n} instructions at {c48:#x} (normal {lay["code_lo"]:#x}..'
          f'{lay["code_hi"]:#x}), data {lay["SV"]:#x}..{lay["END"]:#x}')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, lay, 'ALL OK' in r.stdout


def dma_model(s):
    if not (s.rd(DMAC1) & DEN) or not (s.rd(CPEP1) & 0x7FFFF):
        return False
    cp = 0x80000 | (s.rd(CPEP1) & 0x7FFFF)
    _, el, eb, tp, tc, em, ei, ic, im, ii = [s.rd(cp - 9 + k) for k in range(10)]
    tp, ii = 0x80000 | (tp & 0x7FFFF), 0x80000 | (ii & 0x7FFFF)
    n = 0
    for k in range(tc):
        off = s.rd(tp + k)
        off = off - (1 << 32) if off & 0x80000000 else off
        for j in range(ic):
            s.wr(ii + im * n, s.rd(eb + ((ei + off + em * j - eb) % el)))
            n += 1
    s.wr(CPEP1, 0)
    s.wr(DMAC1, 0)
    return True


I0S = [0x9722e, 0x97290, 0x97300]


def _case(job):
    """one (seed, case) of check(), in a worker process."""
    import dsp_opt_prove as P
    import par
    stock, out, lay, verify, seed, case = job
    f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
    i0, i1 = par.image(stock), par.image(out)
    skip = set(range(lay['SV'], lay['END'])) | {DMAC1, CPEP1, ICEP1}
    bad, calls, hits = [], 0, 0
    insts = I0S if case != 'six' else I0S + [0x98100, 0x98180, 0x98200]
    sims = [P.make_sim(im, {}, seed, ENTRY, {}) for im in (i0, i1)]
    ib8 = sims[0].u[0x18]
    st = []
    for q, a0 in enumerate(insts):
        a8 = ib8 + 0x10 * q
        ring, L = 0x500000 + 0x4000 * q, 0x1400
        offs = [(-0x1ea - 0x10 * k - 0x20 * q - seed) & 0xFFFFFFFF for k in range(8)]
        if q == 1:
            offs[3] = 0x234
        flag = 0
        if case == 'half ring' and q == 0:
            flag = a0 + 0x40                              # DM(0xa,I0) -> a word that is nonzero
        hh = {9: L, 0xa: flag, 8: f2u(0.4), **{k: v for k, v in enumerate(offs)}}
        h8 = {0: ring, 1: ring + (L - 5 if q == 1 else 0x234 + 0x10 * seed), 2: 0x1400, 3: f2u(0.3)}
        st.append((a0, a8, hh, h8, flag))
    for sm in sims:
        for a in skip:
            sm.dm[a] = 0
        for a, v in init_data(lay).items():
            sm.dm[a] = v
        for a0, a8, hh, h8, flag in st:
            for k, v in hh.items():
                sm.dm[a0 + k] = v
            for k, v in h8.items():
                sm.dm[a8 + k] = v
            if flag:
                sm.dm[flag] = 1
    u0 = [list(sm.u) for sm in sims]
    stop = False
    for rnd in range(4):
        order = list(enumerate(st))
        if case == 'order change' and rnd >= 2:
            order = order[::-1]
        for q, (a0, a8, hh, h8, flag) in order:
            for sm, u in zip(sims, u0):
                sm.u[:] = u
                sm.u[0x10] = sm.u[0x40] = a0
                sm.u[0x18] = sm.u[0x48] = a8
            if rnd == 2 and q == 0:
                for sm in sims:
                    if case == 'off change':
                        sm.dm[a0 + 5] = (sm.dm[a0 + 5] + 2) & 0xFFFFFFFF
                    elif case == 'off too near':
                        sm.dm[a0 + 2] = (-3) & 0xFFFFFFFF
                    elif case == 'pos jump':
                        sm.dm[a8 + 1] += 0x40
            rr = [P.run(sm, ENTRY, 400000) for sm in sims]
            calls += 1
            if rr[0][0] != 'ok' or rr[1][0] != 'ok':
                bad.append((seed, case, rnd, q, rr[0][0], rr[1][1] if rr[1][0] != 'ok' else ''))
                stop = True
                break
            keys = (set(sims[0].dm) | set(sims[1].dm)) - skip
            diff = [k for k in keys if sims[0].rd(k) != sims[1].rd(k)]
            regs = [k for k in range(0x80) if sims[0].u[k] != sims[1].u[k]]
            if diff or regs:
                bad.append((seed, case, rnd, q, [hex(k) for k in sorted(diff)[:4]], [hex(k) for k in regs[:6]]))
                stop = True
                break
            dma_model(sims[1])
        if stop:
            break
    hits += sims[1].rd(lay['CNT'] + C_HIT)
    if os.environ.get('SPLIT_CASES'):
        print('   ', seed, case, [sims[1].rd(lay['CNT'] + c) for c in range(NCNT)])
    if verify and sims[1].rd(lay['CNT'] + C_BAD):
        bad.append((seed, case, 'verify counted bad', sims[1].rd(lay['CNT'] + C_BAD)))
    return bad, calls, hits


def check(stock, out, lay, verify):
    """ssim: up to 3 instances in turn, 4 rounds, the DMA model after each call; cases: steady, an offset change, an offset
    too near (no DMA), the half-ring mode, the position jumping, the call order changing, 6 instances (4 slots). Every
    memory word but our data, every register, after each call, as the stock image."""
    import par
    cases = ['steady', 'off change', 'off too near', 'half ring', 'pos jump', 'order change', 'six']
    jobs = [(stock, out, lay, verify, seed, case) for seed in range(3) for case in cases]
    bad, calls, hits = [], 0, 0
    for b_, c_, h_ in par.pmap(_case, jobs):
        bad += b_
        calls += c_
        hits += h_
    ok = not bad and hits > 0
    print(('  ok   ' if ok else '  FAIL ') + f'ssim, {calls} calls (up to 6 instances in turn, 7 cases, DMA model after '
          f'each, in parallel): every word and register as stock; {hits} hits')
    for b in bad[:5]:
        print('        ', b)
    return ok


def read(layout_file):
    import usb_read as ur
    lay = json.load(open(layout_file))
    r = ur.Reader()
    a = r.read(lay['CNT'], NCNT)
    time.sleep(2)
    b = r.read(lay['CNT'], NCNT)
    print('  '.join(f'{n} {v} (+{(w - v) & 0xFFFFFFFF})' for n, v, w in zip(CNAMES, a, b)))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read(a[1])
    base = os.path.abspath(a[0])
    verify = '--verify' in a
    out, lay, ok = build(base, verify)
    if '--check' in a:
        ok &= check(os.path.abspath(os.environ.get('SPLIT_STOCK', base)), out, lay, verify)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
