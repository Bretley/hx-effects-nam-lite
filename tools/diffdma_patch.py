#!/usr/bin/env python3
"""diffdma_patch.py - the reverb diffuser (primitive 0x43c, routine 0x8e502) gets its delay-line reads by external-port
DMA (channel 1), for any number of instances: Glitz Stereo has 3, Dynamic Bloom and Hot Springs 5, the legacy reverbs 1.

The routine's ring is fixed (B3 = DM(6,I0), L3 = 0x3200, line stride 0xa00, n = DM(7,I0) lines); line k reads 8 words
at pos + k*0xa00 + off_k (off_k = DM(1+k,I0)) and writes 8 at pos + k*0xa00. At the routine's RTS the next call's
reads are known: one circular scatter/gather TCB (one tap per line) fetches them into the instance's slot. Slots:
8, by call order in the block (the slot-0 owner starts a block; a 9th call wraps to slot 0 and just misses). The end hook only compares (owner, n, ring,
offsets) and starts the DMA; the tap list is rebuilt only when they change.

At the next call (hook at 0x8e527, before the input copy) the slot is checked (owner, position, ring, n, offsets);
on a hit the routine runs a copy of its line loop that reads the slot instead of DDR2 and leaves I4 as the stock
does; on a miss the stock loop runs untouched. --verify: on a hit the slot is compared with DDR2 and counted, and
the stock loop runs. Offsets outside -0xa00+8..0xa00-16 (reads that could meet this call's earlier writes) or n outside
1..5: no DMA. Outputs and state are bit for bit the stock ones (ssim with the DMA model, --check).

usage: python tools/diffdma_patch.py IMAGE.hxf [--verify] [--check]   -> build/<image>_DiffDma[V].hxf
       python tools/diffdma_patch.py --read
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
EXTS = 1 << 24
BUSYM = 1 << 20 | 1 << 21 | 1 << 22 | EXTS

CODE48 = int(os.environ.get('DIFF_CODE48', '0xC4EF8'), 0)    # NAM's code room (normal 0xC7674..), empty without NAM
DATA_END = 0xC7B60                                            # below revdma's/secclk's/piececlk's data
ENTRY, PRE_AT, LOOP_LO, LOOP_HI, AFTER, END_AT = 0x8e502, 0x8e527, 0x8e528, 0x8e542, 0x8e542, 0x8e54a
DROP = (0x8e52f, 0x8e530)                                     # I4 = I3; MODIFY(I4,M4): the copy reads the slot
LS, NL = 0xa00, 5
NSLOT = 8
# slot (64 words): OWN POS B3 N OFF[5] TL[5] TCB[10] BUF[40]; POS = -1: no DMA for the next call
O_OWN, O_POS, O_B3, O_N, O_OFF, O_TL, O_TCB, O_BUF = 0, 1, 2, 3, 4, 9, 14, 24
SLOT = 64
C_HIT, C_MISS, C_BAD, C_WAIT, C_SKIP, C_BUILD, C_NODMA, C_START = range(8)
NCNT = 8
CNAMES = ['hit', 'miss', 'bad words', 'waited', 'busy at end', 'rebuilt', 'no DMA (range/n)', 'started']
STOCK = {0x8e527: 'MODIFY(I5,1)', 0x8e54a: 'RTS(DB,LR)', 0x8e52f: 'I4=I3', 0x8e530: 'MODIFY(I4,M4)',
         0x8e52b: 'LCNTR=R0,DO0x8e541UNTILLCE', 0x8e541: 'I10=B10'}


def layout(code_words):
    code_hi = 0xC0000 + (CODE48 + code_words + 1 - 0xC0000) * 3 // 2 + 1
    a = {'SV': code_hi, 'CNT': code_hi + 16, 'IDX': code_hi + 16 + NCNT, 'CUR': code_hi + 17 + NCNT}
    a['SLOTS'] = (a['CUR'] + 16) & ~15
    a['END'] = a['SLOTS'] + NSLOT * SLOT
    if a['END'] > DATA_END:
        raise SystemExit(f'diffdma_patch: data runs to {a["END"]:#x}, past {DATA_END:#x}')
    a['code_lo'] = 0xC0000 + (CODE48 - 0xC0000) * 3 // 2
    a['code_hi'] = code_hi
    return a


def inc(a):
    return [f'    R1 = DM({a:#x});', '    R1 = R1 + 1;', f'    DM({a:#x}) = R1;']


def hashed(lay):
    """I4 = the slot of I0 (R1, R3 used)."""
    return ['    R1 = I0;', '    R3 = LSHIFT R1 BY -3;', '    R1 = R1 XOR R3;', '    R3 = LSHIFT R3 BY -3;',
            '    R1 = R1 XOR R3;', f'    R3 = {NSLOT - 1};', '    R1 = R1 AND R3;', '    R1 = LSHIFT R1 BY 6;',
            f'    R3 = {lay["SLOTS"]:#x};', '    R1 = R1 + R3;', '    I4 = R1;']


def loop_copy(text):
    """the stock 0x8e528..0x8e541 (input copy + line loop) without DROP, as source; DO ends become labels."""
    s, labels = [], {}
    for a in range(LOOP_LO, LOOP_HI):
        t = text[a]
        if ' DO ' in t:
            end = int(t.split(' DO ')[1].split()[0], 0)
            labels[end] = f'lc_{end:x}'
            t = t.split(' DO ')[0].rstrip(', ') + f', DO lc_{end:x} UNTIL LCE'
        if a in DROP:
            continue
        s.append((a, t))
    out = []
    for a, t in s:
        out.append((f'{labels[a]}: ' if a in labels else '    ') + t + ';')
    return out


def source(lay, text, verify):
    sv, cnt = lay['SV'], lay['CNT']
    s = [f'.section pm {CODE48:#x}']
    # ---- PRE, at 0x8e527 (R0 = n is live; R1, R3 are rewritten by the input copy; I4 by the line loop if n >= 1)
    # this call's slot: the slot-0 owner starts a block (index 0), else the next index; past the last slot, 0
    s += ['DP:', '    MODIFY(I5,1);', f'    R1 = DM({lay["SLOTS"] + O_OWN:#x});', '    R3 = I0;', '    COMP(R1,R3);',
          '    IF EQ JUMP dp_z;', f'    R1 = DM({lay["IDX"]:#x});', '    R1 = R1 + 1;', '    JUMP dp_i;', 'dp_z:', '    R1 = 0;',
          'dp_i:', f'    DM({lay["IDX"]:#x}) = R1;', f'    R3 = {NSLOT};', '    COMP(R1,R3);', '    IF GE JUMP dp_none;',
          '    R1 = LSHIFT R1 BY 6;', f'    R3 = {lay["SLOTS"]:#x};', '    R1 = R1 + R3;', f'    DM({lay["CUR"]:#x}) = R1;',
          '    R1 = R0 - 1;', '    IF LT JUMP 0x8e528;', f'    R3 = {NL - 1};', '    COMP(R1,R3);', '    IF GT JUMP 0x8e528;',
          f'    I4 = DM({lay["CUR"]:#x});']
    s += [f'    R1 = DM({O_POS},I4);', '    R3 = I3;', '    COMP(R1,R3);', '    IF NE JUMP dp_miss;',
          f'    R1 = DM({O_OWN},I4);', '    R3 = I0;', '    COMP(R1,R3);', '    IF NE JUMP dp_miss;',
          f'    R1 = DM({O_N},I4);', '    COMP(R1,R0);', '    IF NE JUMP dp_miss;',
          f'    R1 = DM({O_B3},I4);', '    R3 = B3;', '    COMP(R1,R3);', '    IF NE JUMP dp_miss;']
    for k in range(NL):
        s += [f'    R1 = DM({O_OFF + k},I4);', f'    R3 = DM({1 + k},I0);', '    COMP(R1,R3);', '    IF NE JUMP dp_miss;']
    s += [f'    R1 = DM({DMAC1:#x});', f'    R3 = {BUSYM:#x};', '    R1 = R1 AND R3;', '    IF NE JUMP dp_wait;', 'dp_go:']
    if verify:
        # compare the slot with what the stock reads will see; then the stock loop
        s += inc(cnt + C_HIT)
        s += [f'    DM({sv:#x}) = I1;', f'    DM({sv + 1:#x}) = R2;', f'    DM({sv + 2:#x}) = M4;', f'    DM({sv + 3:#x}) = I6;',
              f'    DM({sv + 4:#x}) = R4;', f'    DM({sv + 5:#x}) = I5;', '    R1 = I4;', f'    R3 = {O_BUF};', '    R1 = R1 + R3;',
              '    I1 = R1;', '    R2 = 0;', '    I6 = I3;', '    R1 = I0;', '    R1 = R1 + 1;', '    I5 = R1;',
              '    LCNTR = R0, DO dv_l UNTIL LCE;', '        R1 = DM(I5,1);', '        M4 = R1;', '        I4 = I6;',
              '        MODIFY(I4,M4);', '        LCNTR = 8, DO dv_w UNTIL LCE;', '            R1 = DM(I4,1);',
              '            R3 = DM(I1,1);', '            COMP(R1,R3);', 'dv_w:       IF NE R2 = R2 + 1;',
              f'dv_l:   MODIFY(I6,{LS:#x});', f'    R1 = DM({cnt + C_BAD:#x});', '    R1 = R1 + R2;', f'    DM({cnt + C_BAD:#x}) = R1;',
              f'    I1 = DM({sv:#x});', f'    R2 = DM({sv + 1:#x});', f'    M4 = DM({sv + 2:#x});', f'    I6 = DM({sv + 3:#x});',
              f'    R4 = DM({sv + 4:#x});', f'    I5 = DM({sv + 5:#x});', '    JUMP 0x8e528;']
    else:
        s += inc(cnt + C_HIT)
        s += ['    R1 = I4;', f'    R3 = {O_BUF};', '    R1 = R1 + R3;', '    I4 = R1;', '    L4 = 0;']
        s += ['LC0:'] + loop_copy(text)
        # the stock's I4 after its last line: pos_k + off_k + 8 in the ring, = I3 - 0xa00 + M4 + 8 here
        s += ['    L4 = L3;', '    I4 = I3;', '    MODIFY(I4,M4);', f'    MODIFY(I4,{-(LS - 8)});', f'    JUMP {AFTER:#x};']
    s += ['dp_wait:']
    s += inc(cnt + C_WAIT)
    # wait for the channel (n >= 1 here, so R2 is rewritten by the line loop); stuck: switch it off, miss
    s += ['    R2 = 4000;', 'dw_l:', f'    R1 = DM({DMAC1:#x});', f'    R3 = {BUSYM:#x};', '    R1 = R1 AND R3;',
          '    IF EQ JUMP dp_go;', '    R2 = R2 - 1;', '    IF NE JUMP dw_l;', '    R1 = 0;', f'    DM({DMAC1:#x}) = R1;',
          f'    DM({CPEP1:#x}) = R1;', '    R1 = -1;', f'    DM({O_POS},I4) = R1;']
    # past the last slot: no slot; a count far past it means slot 0's owner is gone: free it, claim again
    s += ['dp_none:', '    R3 = 64;', '    COMP(R1,R3);', '    IF LT JUMP dp_n2;', '    R1 = 0;',
          f'    DM({lay["SLOTS"] + O_OWN:#x}) = R1;', '    R1 = -1;', f'    DM({lay["IDX"]:#x}) = R1;', 'dp_n2:', '    R1 = 0;',
          f'    DM({lay["CUR"]:#x}) = R1;', '    JUMP 0x8e528;']
    s += ['dp_miss:']
    s += inc(cnt + C_MISS)
    s += ['    JUMP 0x8e528;']

    # ---- END, at the RTS (its delay slots ran: R0 = I3 = the next position, PM(0,I8) = it)
    sv2 = sv + 6
    s += ['DE:', '    PUSH STS;', f'    DM({sv2:#x}) = R1;', f'    DM({sv2 + 1:#x}) = R2;', f'    DM({sv2 + 2:#x}) = R3;',
          f'    DM({sv2 + 3:#x}) = I4;', f'    R1 = DM({lay["CUR"]:#x});', '    R1 = PASS R1;', '    IF EQ JUMP de_out;',
          '    I4 = R1;']
    s += [f'    R1 = DM({DMAC1:#x});', f'    R3 = {BUSYM:#x};', '    R1 = R1 AND R3;', '    IF NE JUMP de_busy;',
          '    R2 = DM(7,I0);', f'    R1 = DM({O_OWN},I4);', '    R3 = I0;', '    COMP(R1,R3);', '    IF NE JUMP de_build;',
          f'    R1 = DM({O_N},I4);', '    COMP(R1,R2);', '    IF NE JUMP de_build;', f'    R1 = DM({O_B3},I4);', '    R3 = B3;',
          '    COMP(R1,R3);', '    IF NE JUMP de_build;']
    for k in range(NL):
        s += [f'    R1 = DM({O_OFF + k},I4);', f'    R3 = DM({1 + k},I0);', '    COMP(R1,R3);', '    IF NE JUMP de_build;']
    s += ['de_go:', '    R1 = I3;', f'    DM({O_POS},I4) = R1;', f'    DM({O_TCB + 6},I4) = R1;', '    R3 = I4;',
          f'    R1 = {O_TCB + 9};', '    R3 = R3 + R1;', '    R1 = 0x7ffff;', '    R3 = R3 AND R1;', f'    R1 = {DFLSH:#x};',
          f'    DM({DMAC1:#x}) = R1;', '    R1 = 0;', f'    DM({CPEP1:#x}) = R1;', f'    R1 = {DEN | CHEN | CBEN | TLEN:#x};',
          f'    DM({DMAC1:#x}) = R1;', f'    DM({CPEP1:#x}) = R3;']
    if verify:
        s += [f'    R1 = DM({cnt + C_START:#x});', '    R1 = R1 + 1;', f'    DM({cnt + C_START:#x}) = R1;']
    s += ['de_out:', f'    R1 = DM({sv2:#x});', f'    R2 = DM({sv2 + 1:#x});', f'    R3 = DM({sv2 + 2:#x});',
          f'    I4 = DM({sv2 + 3:#x});', '    POP STS;', '    RTS (LR);']
    s += ['de_busy:'] + inc(cnt + C_SKIP) + ['    R1 = -1;', f'    DM({O_POS},I4) = R1;', '    JUMP de_out;']
    # rebuild: owner, n, ring, offsets, tap list k*0xa00 + off_k; offsets in range and 1 <= n <= 5 or no DMA
    s += ['de_build:'] + inc(cnt + C_BUILD)
    # the slot is this instance's from now on (it keeps the call order), with n = 0 (no DMA) until it checks out
    s += ['    R1 = -1;', f'    DM({O_POS},I4) = R1;', '    R1 = I0;', f'    DM({O_OWN},I4) = R1;', '    R1 = 0;',
          f'    DM({O_N},I4) = R1;', '    R1 = R2 - 1;',
          '    IF LT JUMP de_no;', f'    R3 = {NL - 1};', '    COMP(R1,R3);', '    IF GT JUMP de_no;']
    for k in range(NL):
        s += [f'    R1 = DM({1 + k},I0);', f'    DM({O_OFF + k},I4) = R1;', f'    R3 = {(-LS + 8) & 0xFFFFFFFF:#x};', '    COMP(R1,R3);',
              '    IF LT JUMP de_no;', f'    R3 = {LS - 16:#x};', '    COMP(R1,R3);', '    IF GT JUMP de_no;', f'    R3 = {k * LS:#x};',
              '    R1 = R1 + R3;', f'    DM({O_TL + k},I4) = R1;']
    s += [f'    DM({O_N},I4) = R2;', f'    DM({O_TCB + 4},I4) = R2;', '    R1 = B3;',
          f'    DM({O_B3},I4) = R1;', f'    DM({O_TCB + 2},I4) = R1;', '    JUMP de_go;']
    s += ['de_no:'] + inc(cnt + C_NODMA) + ['    JUMP de_out;']
    return '\n'.join(s) + '\n'


def init_data(lay):
    d = {}
    for k in range(NSLOT):
        a = lay['SLOTS'] + SLOT * k
        d[a + O_POS] = 0xFFFFFFFF
        tcb = [0, 0x3200, 0, (a + O_TL) & 0x7FFFF, NL, 1, 0, 8, 1, a + O_BUF]
        d.update({a + O_TCB + i: v for i, v in enumerate(tcb)})
    d[lay["IDX"]] = 0xFFFFFFFF
    return d


def build(base, verify):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw, sasm
    img = dop.Image(base)
    text = {a: vd.disasm_pm({a: img.code[a]}, a, a + 1)[0].text for a in range(0x8e502, 0x8e54d)}
    for a, t in STOCK.items():
        if text[a].replace(' ', '') != t:
            raise SystemExit(f'diffdma_patch: {a:#x} holds "{text[a]}", not "{t}"')
    lay = layout(0)
    secs, syms = sasm.assemble(source(lay, text, verify), 'diffdma')
    n = len([x for x in secs if x.kind == 'pm'][0].words)
    lay = layout(n)
    secs, syms = sasm.assemble(source(lay, text, verify), 'diffdma')
    words = [x for x in secs if x.kind == 'pm'][0].words
    assert len(words) == n
    if not verify:                      # the copy's instructions are the stock words (DOs apart)
        lo = syms['LC0']
        k = 0
        for a in range(LOOP_LO, LOOP_HI):
            if a in DROP:
                continue
            w = words[lo - CODE48 + k]
            if ' DO ' not in text[a] and w != img.code[a]:
                raise SystemExit(f'diffdma_patch: the copy of {a:#x} assembles to {w:#014x}, not {img.code[a]:#014x}')
            k += 1
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in fg.ldr_records(e2):
        lo_, hi_ = (0xC0000 + (addr - 0xC0000) * 3 // 2, 0xC0000 + (addr + cnt - 0xC0000) * 3 // 2) if tag == 5 \
            else (addr, addr + cnt)
        if lo_ < lay['END'] and lay['code_lo'] < hi_ and 0xC0000 <= lo_ < 0xC8000:
            raise SystemExit(f'diffdma_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets our room')
    one = lambda t, a: tw.one(f'.section pm {a:#x}\n    {t}\n')[0][0]
    edits = {PRE_AT: one(f'JUMP {syms["DP"]:#x};', PRE_AT), END_AT: one(f'JUMP {syms["DE"]:#x} (DB);', END_AT)}
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, v in edits.items():
        doa.set_pm(w, own, a, v)
    init = init_data(lay)
    blocks = pa.pack_init_l48(CODE48, words) + pa.pack_init_l32(lay['SV'], [init.get(x, 0) for x in range(lay['SV'], lay['END'])])
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w), blocks)
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + ('_DiffDmaV' if verify else '_DiffDma')
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    json.dump(lay, open(os.path.join(ROOT, 'build', stem + '.layout.json'), 'w'))
    print(f'diffdma{"(verify)" if verify else ""}: {n} instructions at {CODE48:#x} (normal {lay["code_lo"]:#x}..'
          f'{lay["code_hi"]:#x}), data {lay["SV"]:#x}..{lay["END"]:#x}')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, lay, 'ALL OK' in r.stdout


def dma_model(s):
    """channel 1 circular scatter/gather as the unit does it: tap t reads EIEP + TL[t] + j (j = 0..ICEP-1), wrapped."""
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


I0S = [0x9721f, 0x97287, 0x972c0, 0x97300, 0x97341]           # Glitz's 3 and two more (hash 4, 5, 3, ...)


def _case(job):
    """one (seed, case) of check(), in a worker process."""
    import dsp_opt_prove as P
    import par
    stock, out, lay, verify, seed, case = job
    f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
    i0, i1 = par.image(stock), par.image(out)
    skip = set(range(lay['SV'], lay['END'])) | {DMAC1, CPEP1, ICEP1}
    bad, calls, hits = [], 0, 0
    insts = I0S[:5] if case != 'two reverbs' else I0S[:3] + [0x98100, 0x98160, 0x981a0, 0x98200, 0x98260, 0x982c0]
    sims = [P.make_sim(im, {}, seed, ENTRY, {}) for im in (i0, i1)]
    ib8 = sims[0].u[0x18]
    st = []
    for q, a0 in enumerate(insts):
        a8 = ib8 + 0x10 * q
        ring = 0x400000 + 0x4000 * q
        offs = [(-0xd0 - 0x2c * k - 0x40 * q - seed) & 0xFFFFFFFF for k in range(5)]
        if q == 2:
            offs[1] = 0x123
        n = 3 if case == 'n=3' and q == 1 else 6 if case == 'n=6' and q == 0 else 5
        hh = {6: ring, 7: n, 0: f2u(0.4), **{1 + k: v for k, v in enumerate(offs)}}
        h8 = {0: ring + (0x3200 - 3 if q == 1 else 0x123 + 0x40 * seed), 1: 0x6400, 2: f2u(0.3)}
        st.append((a0, a8, hh, h8))
    for sm in sims:
        for a in skip:
            sm.dm[a] = 0
        for a, v in init_data(lay).items():
            sm.dm[a] = v
        for a0, a8, hh, h8 in st:
            for k, v in hh.items():
                sm.dm[a0 + k] = v
            for k, v in h8.items():
                sm.dm[a8 + k] = v
    u0 = [list(sm.u) for sm in sims]
    stop = False
    for rnd in range(4):
        order = list(enumerate(st))
        if case == 'order change' and rnd >= 2:
            order = order[::-1]
        for q, (a0, a8, hh, h8) in order:
            for sm, u in zip(sims, u0):
                sm.u[:] = u
                sm.u[0x10] = sm.u[0x40] = a0
                sm.u[0x18] = sm.u[0x48] = a8
            if rnd == 2 and q == 0:
                for sm in sims:
                    if case == 'off change':
                        sm.dm[a0 + 3] = (sm.dm[a0 + 3] + 2) & 0xFFFFFFFF
                    elif case == 'off out of range':
                        sm.dm[a0 + 2] = (-LS + 2) & 0xFFFFFFFF
                    elif case == 'pos jump':
                        sm.dm[a8] += 0x40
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
    if os.environ.get('DIFF_CASES'):
        print('   ', seed, case, [sims[1].rd(lay['CNT'] + c) for c in range(NCNT)])
    if verify and sims[1].rd(lay['CNT'] + C_BAD):
        bad.append((seed, case, 'verify counted bad', sims[1].rd(lay['CNT'] + C_BAD)))
    return bad, calls, hits


def check(stock, out, lay, verify):
    """ssim: up to 5 instances in turn, several rounds, the DMA model after each call; cases: steady, an offset change,
    an offset out of range, n = 3, n = 6 (no DMA), the position jumping, the call order changing, 9 instances. Every memory word but
    our data, every register, after each call, as the stock image."""
    import par
    cases = ['steady', 'off change', 'off out of range', 'n=3', 'n=6', 'pos jump', 'order change', 'two reverbs']
    jobs = [(stock, out, lay, verify, seed, case) for seed in range(3) for case in cases]
    bad, calls, hits = [], 0, 0
    for b_, c_, h_ in par.pmap(_case, jobs):
        bad += b_
        calls += c_
        hits += h_
    ok = not bad and hits > 0
    print(('  ok   ' if ok else '  FAIL ') + f'ssim, {calls} calls (up to 5 instances in turn, 7 cases, DMA model after '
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
        ok &= check(os.path.abspath(os.environ.get('DIFF_STOCK', base)), out, lay, verify)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
