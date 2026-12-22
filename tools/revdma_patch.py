#!/usr/bin/env python3
"""revdma_patch.py - Glitz's other delay-line readers get their reads by external-port DMA (channel 1), like the tank
(tools/tankdma_patch.py): the diffuser (primitive 0x43c, routine 0x8e502, 3 instances in a Glitz: 3 buffer slots)
and the 8-tap split (0x43e, 0x8e5d7, 1 slot).

At a routine's RTS the next call's reads are known (positions, offsets): one circular scatter/gather TCB fetches them
into the instance's slot. At the next call, before the reads, the slot's tags (instance, ring, position, fill count,
offsets) are checked; if any differs the core fills the slot from DDR2 as the stock reads did. The loop then reads
the slot (production) or the core compares the slot with DDR2 and counts (--verify). Reads that could meet writes of
this or the call before get no DMA. Outputs and state are bit for bit the stock ones (ssim, with the DMA model:
--check, which also runs 3 diffuser instances in turn).

Diffuser (per call): n = DM(7,I0) lines (<= 5), ring B3 = DM(6,I0), L3 = 0x3200, line stride 0xa00, position
PM(0,I8), offsets DM(1+k,I0); line k reads 8 at pos + k*0xa00 + off_k and writes 8 at pos + k*0xa00.
Split: ring B3/L3 (set from PM(0,I8), DM(9,I0) and a half-length flag), I3 after the input copy = pos; tap k reads 8
at pos + sum(off_0..off_k) + 8k, offsets DM(0..7,I0).

usage: python tools/revdma_patch.py IMAGE.hxf [--verify] [--only diff|split] [--check]  -> build/<image>_RevDma[V].hxf
       python tools/revdma_patch.py --read
"""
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
EP1IMSK = 1 << 17
CODE48 = int(os.environ.get('REV_CODE48', '0xC4CCC'), 0)   # Block 2 gap above the FX EQ (normal 0xC7332..)
MAIN_END = 0xC7620                                         # tankfix's scratch from here
B_LO, B_HI = (int(x, 0) for x in os.environ.get('REV_B', '0xC7B60,0xC7BF0').split(','))   # free Block 2 top (no NAM code), above piececlk's table

DS = 0xa00                                                 # diffuser line stride
NMAX = 5
# diffuser slot: OWN VALID POS B3 FILL N OFF[5] TL[5] TCB[10] BUF[40]
D_OWN, D_VALID, D_POS, D_B3, D_FILL, D_N, D_OFF, D_TL, D_TCB, D_BUF = 0, 1, 2, 3, 4, 5, 6, 11, 16, 26
DSZ = D_BUF + 8 * NMAX
# split slot
S_OWN, S_VALID, S_B3, S_L3, S_BASE, S_FILL, S_OFF, S_TL, S_TCB, S_BUF = 0, 1, 2, 3, 4, 5, 6, 14, 22, 32
SSZ = S_BUF + 64
C_HIT, C_MISS, C_BAD, C_WAIT, C_STUCK, C_SKIP, C_START, C_WAITEND = range(8)
NCNT = 8

D_AT = {'pre': 0x8e527, 'end': 0x8e54a}
S_AT = {'pre': 0x8e610, 'end': 0x8e62a}
STOCK_AT = {0x8e527: 'MODIFY(I5,1)', 0x8e54a: 'RTS(DB,LR)', 0x8e52f: 'I4=I3', 0x8e530: 'MODIFY(I4,M4)',
            0x8e610: 'R4=DM(8,I0)', 0x8e62a: 'RTS(DB,LR)', 0x8e615: 'R3=DM(I3,M3)', 0x8e616: 'F1=F3*F7,R3=DM(I3,M3)',
            0x8e618: 'F1=F3*F7,R3=DM(I3,M3),PM(I10,M10)=R1', 0x8e619: 'F1=F3*F7,R3=DM(I3,M3),PM(I10,M10)=R1'}
D_EDITS = {0x8e52f: 'NOP;', 0x8e530: 'NOP;'}
S_EDITS = {0x8e615: 'R3 = DM(I1,M3);', 0x8e616: 'F1 = F3 * F7, R3 = DM(I1,M3);',
           0x8e618: 'F1 = F3 * F7, R3 = DM(I1,M3), PM(I10,M10) = R1;',
           0x8e619: 'F1 = F3 * F7, R3 = DM(I1,M3), PM(I10,M10) = R1;'}


class L:
    """data layout: code first (CODE48 in Block 2), then named blocks in the main gap or region B."""
    def __init__(self, only, code_words):
        self.code_lo = 0xC0000 + (CODE48 - 0xC0000) * 3 // 2
        self.code_hi = 0xC0000 + (CODE48 + code_words + 1 - 0xC0000) * 3 // 2 + 1
        want = [('LAST', 2), ('SV', 80)]
        if 'diff' in only:
            want += [('DCNT', NCNT)] + [(f'DS{k}', DSZ) for k in range(3)]
        if 'split' in only:
            want += [('SCNT', NCNT), ('SS', SSZ)]
        self.a, main, b = {}, self.code_hi, B_LO
        for name, n in want:
            if main + n <= MAIN_END:
                self.a[name], main = main, main + n
            elif b + n <= B_HI:
                self.a[name], b = b, b + n
            else:
                raise SystemExit(f'revdma_patch: no room for {name} ({n} words)')
        self.spans = [(self.code_hi, main), (B_LO, b)]

    def __getitem__(self, k):
        return self.a[k]


def inc(a):
    return [f'    R0 = DM({a:#x});', '    R0 = R0 + 1;', f'    DM({a:#x}) = R0;']


def save(sv, regs):
    return [f'    DM({sv + k:#x}) = {r};' for k, r in enumerate(regs)]


def load(sv, regs, skip=()):
    return [f'    {r} = DM({sv + k:#x});' for k, r in enumerate(regs) if r not in skip]


def tcb_start(_unused):
    """the caller has the TCB's IIEP address (& 0x7FFFF) in R0: flush, CP 0, enable, CP (HRM p. 3-121)."""
    return ['    R1 = R0;', f'    R0 = {DFLSH:#x};', f'    DM({DMAC1:#x}) = R0;', '    R0 = 0;', f'    DM({CPEP1:#x}) = R0;',
            f'    R0 = {DEN | CHEN | CBEN | TLEN:#x};', f'    DM({DMAC1:#x}) = R0;', f'    DM({CPEP1:#x}) = R1;']


def wait_sub():
    """RD_WAIT: channel 1 idle? R0 = 0 at once, 1 after waiting, 2 stuck (then switched off, HRM p. 3-124)."""
    return ['RD_WAIT:', f'    R1 = {BUSYM:#x};', f'    R0 = DM({DMAC1:#x});', '    R0 = R0 AND R1;', '    IF EQ RTS;',
            '    R2 = 4000;', 'rw_l:', f'    R0 = DM({DMAC1:#x});', '    R0 = R0 AND R1;', '    IF EQ JUMP rw_ok;',
            '    R2 = R2 - 1;', '    IF NE JUMP rw_l;', '    R0 = 0;', f'    DM({DMAC1:#x}) = R0;', f'    R1 = {EXTS:#x};',
            '    R2 = 4000;', 'rw_x:', f'    R0 = DM({DMAC1:#x});', '    R0 = R0 AND R1;', '    IF EQ JUMP rw_xd;',
            '    R2 = R2 - 1;', '    IF NE JUMP rw_x;', 'rw_xd:', '    R0 = 0;', f'    DM({ICEP1:#x}) = R0;',
            f'    DM({DMAC1:#x}) = R0;', f'    DM({CPEP1:#x}) = R0;', '    R0 = 2;', '    RTS;', 'rw_ok:', '    R0 = 1;',
            '    RTS;']


def diff_src(lay, verify):
    sv, cnt, last = lay['SV'], lay['DCNT'], lay['LAST']
    slots = [lay[f'DS{k}'] for k in range(3)]
    rr = last + 1
    regs = ('R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'I1', 'I4', 'I6', 'L4', 'L6', 'M4', 'I5')
    s = ['DP:', '    MODIFY(I5,1);', '    PUSH STS;'] + save(sv, regs)
    s += ['    R0 = I0;', '    R4 = -1;']
    for a in slots:
        s += [f'    R1 = DM({a + D_OWN:#x});', '    COMP(R0,R1);', f'    R5 = {a:#x};', '    IF EQ R4 = PASS R5;']
    s += ['    R4 = PASS R4;', '    IF GE JUMP dp_have;',
          f'    R1 = DM({rr:#x});', '    R1 = R1 + 1;', '    R2 = 3;', '    COMP(R1,R2);', '    IF GE R1 = R1 - R2;',
          f'    DM({rr:#x}) = R1;', f'    R4 = {slots[0]:#x};', '    R2 = 1;', '    COMP(R1,R2);', f'    R5 = {slots[1]:#x};',
          '    IF EQ R4 = PASS R5;', '    R2 = 2;', '    COMP(R1,R2);', f'    R5 = {slots[2]:#x};',
          '    IF EQ R4 = PASS R5;', '    I1 = R4;', '    R3 = 1;', '    JUMP dp_wt;',
          'dp_have:', '    I1 = R4;', '    R3 = 0;',
          'dp_wt:', f'    R0 = DM({last:#x});', '    R1 = I1;', '    COMP(R0,R1);', '    IF NE JUMP dp_tags;',
          '    CALL RD_WAIT;', '    R0 = PASS R0;', '    IF EQ JUMP dp_tags;', '    R1 = 1;', '    COMP(R0,R1);',
          '    IF GT R3 = R3 + 1;']
    s += inc(cnt + C_WAIT)
    s += ['dp_tags:', f'    R0 = DM({D_VALID},I1);', '    R0 = PASS R0;', '    IF EQ R3 = R3 + 1;',
          f'    R0 = DM({D_POS},I1);', '    R1 = I3;', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;',
          f'    R0 = DM({D_B3},I1);', '    R1 = B3;', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;',
          f'    R0 = DM({D_FILL},I1);', '    R1 = PM(1,I8);', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;',
          f'    R0 = DM({D_N},I1);', '    R1 = DM(7,I0);', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;']
    for k in range(NMAX):
        s += [f'    R0 = DM({D_OFF + k},I1);', f'    R1 = DM({1 + k},I0);', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;']
    s += ['    R0 = I0;', f'    DM({D_OWN},I1) = R0;', '    R0 = 0;', f'    DM({D_VALID},I1) = R0;',
          # n lines, at most NMAX (the ring holds 5); the reads as the stock does them, into or against BUF
          '    R5 = DM(7,I0);', f'    R0 = {NMAX};', '    R5 = MIN(R5, R0);', '    R5 = PASS R5;', '    IF LE JUMP dp_out;',
          '    R0 = I1;', f'    R1 = {D_BUF};', '    R0 = R0 + R1;', '    I6 = R0;', '    L6 = 0;', '    R4 = 0;',
          f'    R6 = {DS:#x};', '    R7 = 0;', '    R3 = PASS R3;']
    if verify:
        s += ['    IF NE JUMP dp_miss;']
        s += inc(cnt + C_HIT)
        s += ['    LCNTR = R5, DO dv_l UNTIL LCE;', '        R0 = DM(I5,1);', '        R1 = R0 + R4;', '        M4 = R1;',
              '        I4 = I3;', '        MODIFY(I4,M4);', '        LCNTR = 8, DO dv_w UNTIL LCE;',
              '            R0 = DM(I4,M3);', '            R1 = DM(I6,M3);', '            COMP(R0,R1);',
              'dv_w:       IF NE R7 = R7 + 1;', 'dv_l: R4 = R4 + R6;',
              f'    R0 = DM({cnt + C_BAD:#x});', '    R0 = R0 + R7;', f'    DM({cnt + C_BAD:#x}) = R0;', '    JUMP dp_out;',
              'dp_miss:']
        s += inc(cnt + C_MISS)
    else:
        s += ['    IF EQ JUMP dp_hit;']
        s += inc(cnt + C_MISS)
        s += ['    LCNTR = R5, DO df_l UNTIL LCE;', '        R0 = DM(I5,1);', '        R1 = R0 + R4;', '        M4 = R1;',
              '        I4 = I3;', '        MODIFY(I4,M4);', '        LCNTR = 8, DO df_w UNTIL LCE;',
              '            R0 = DM(I4,M3);', 'df_w:       DM(I6,M3) = R0;', 'df_l: R4 = R4 + R6;', '    JUMP dp_out;',
              'dp_hit:']
        s += inc(cnt + C_HIT)
    s += ['dp_out:']
    if verify:
        s += load(sv, regs) + ['    POP STS;', '    JUMP 0x8e528;']
    else:
        s += ['    R0 = I1;', f'    R1 = {D_BUF};', '    R0 = R0 + R1;', '    I4 = R0;', '    L4 = 0;']
        s += load(sv, regs, skip=('I4', 'L4')) + ['    POP STS;', '    JUMP 0x8e528;']

    # END: I3 = PM(0,I8) = the next call's position (the delay slots ran)
    sv2 = sv + 16
    regs2 = ('R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'I1', 'I4', 'I6', 'L4', 'L6', 'M4')
    s += ['DE:', '    PUSH STS;'] + save(sv2, regs2)
    s += ['    R0 = I0;', '    R4 = -1;']
    for a in slots:
        s += [f'    R1 = DM({a + D_OWN:#x});', '    COMP(R0,R1);', f'    R5 = {a:#x};', '    IF EQ R4 = PASS R5;']
    s += ['    R4 = PASS R4;', '    IF LT JUMP de_out;', '    I1 = R4;', '    R5 = DM(7,I0);', '    R3 = 0;',
          f'    R0 = {NMAX};', '    COMP(R5,R0);', '    IF GT R3 = R3 + 1;', '    R5 = PASS R5;', '    IF LE R3 = R3 + 1;',
          '    R3 = PASS R3;', '    IF NE JUMP de_skip;',
          # offsets: every one in -0xa00+16..-16 or 0..0xa00-24; TL[k] = k*0xa00 + off_k
          '    R0 = I0;', '    R0 = R0 + 1;', '    I6 = R0;', '    L6 = 0;', '    R0 = I1;', f'    R1 = {D_TL};',
          '    R0 = R0 + R1;', '    I4 = R0;', '    L4 = 0;', '    R2 = 0x7fffffff;', '    R6 = 0x80000000;', '    R4 = 0;',
          '    R7 = 15;', '    LCNTR = R5, DO dc_l UNTIL LCE;', '        R0 = DM(I6,1);', '        R2 = MIN(R2, R0);',
          '        R6 = MAX(R6, R0);', '        R1 = R0 + R4;', '        DM(I4,1) = R1;', f'        R1 = {DS:#x};',
          '        R4 = R4 + R1;', '        R1 = R0 + R7;', '        IF LT R1 = PASS R7;', '        COMP(R1,R7);',
          'dc_l:   IF LT R3 = R3 + 1;', f'    R1 = {(-DS + 16) & 0xFFFFFFFF:#x};', '    COMP(R2,R1);', '    IF LT R3 = R3 + 1;',
          f'    R1 = {DS - 24:#x};', '    COMP(R6,R1);', '    IF GT R3 = R3 + 1;', '    R3 = PASS R3;',
          '    IF NE JUMP de_skip;', '    R0 = LRPTL;', f'    R1 = {EP1IMSK:#x};', '    R0 = R0 AND R1;',
          '    IF NE JUMP de_skip;', '    CALL RD_WAIT;', '    R0 = PASS R0;', '    IF EQ JUMP de_go;', '    R1 = 1;',
          '    COMP(R0,R1);', '    IF GT JUMP de_skip;']
    s += inc(cnt + C_WAITEND)
    s += ['de_go:']
    for k in range(NMAX):
        s += [f'    R0 = DM({1 + k},I0);', f'    DM({D_OFF + k},I1) = R0;']
    s += ['    R0 = I3;', f'    DM({D_POS},I1) = R0;', f'    DM({D_TCB + 6},I1) = R0;', '    R0 = B3;', f'    DM({D_B3},I1) = R0;',
          f'    DM({D_TCB + 2},I1) = R0;', '    R0 = PM(1,I8);', f'    DM({D_FILL},I1) = R0;', f'    DM({D_N},I1) = R5;',
          f'    DM({D_TCB + 4},I1) = R5;', '    R0 = I1;', f'    R1 = {D_TL};', '    R1 = R0 + R1;', '    R2 = 0x7ffff;',
          '    R1 = R1 AND R2;', f'    DM({D_TCB + 3},I1) = R1;', f'    R1 = {D_BUF};', '    R1 = R0 + R1;',
          f'    DM({D_TCB + 9},I1) = R1;', f'    R1 = {D_TCB + 9};', '    R0 = R0 + R1;', '    R0 = R0 AND R2;']
    s += tcb_start([])
    s += ['    R0 = 1;', f'    DM({D_VALID},I1) = R0;', '    R0 = I1;', f'    DM({last:#x}) = R0;']
    s += inc(cnt + C_START)
    s += ['    JUMP de_out;', 'de_skip:']
    s += inc(cnt + C_SKIP)
    s += ['    R0 = 0;', f'    DM({D_VALID},I1) = R0;', 'de_out:']
    if verify:
        s += load(sv2, regs2)
    else:
        # the stock leaves L4 = L3, I4 = pos_old + (n-1)*0xa00 + off_(n-1) + 8 = I3 + (n-1)*0xa00 + off_(n-1),
        # M4 = off_(n-1) (n = 0: I4 = B3 from B4 = B3, M4 as it was)
        rr_ = ('R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7')
        s += load(sv2, regs2, skip=('I4', 'L4', 'M4') + rr_)
        s += ['    L4 = 0;', '    R2 = DM(7,I0);', '    R2 = PASS R2;', '    IF LE JUMP de_n0;', '    R1 = I0;',
              '    R1 = R1 + R2;', '    I4 = R1;', '    R1 = DM(0,I4);', '    R0 = 0;', '    R2 = R2 - 1;', f'    R3 = {DS:#x};']
        for i in range(1, NMAX):
            s += [f'    R4 = {i};', '    COMP(R2,R4);', '    IF GE R0 = R0 + R3;']
        s += ['    R0 = R0 + R1;', '    M4 = R0;', '    L4 = L3;', '    I4 = I3;', '    MODIFY(I4,M4);', '    M4 = R1;',
              '    JUMP de_fin;', 'de_n0:', '    L4 = L3;', '    I4 = B3;', f'    M4 = DM({sv2 + regs2.index("M4"):#x});',
              'de_fin:'] + [f'    {r} = DM({sv2 + regs2.index(r):#x});' for r in rr_]
    s += ['    POP STS;', '    RTS (LR);']
    return s


def split_src(lay, verify):
    sv, cnt, last, ss = lay['SV'] + 48, lay['SCNT'], lay['LAST'], lay['SS']
    regs = ('R0', 'R1', 'R2', 'R3', 'R5', 'R6', 'I1', 'L1', 'B6', 'I6', 'L6', 'M4')
    s = ['SP:', '    R4 = DM(8,I0);', '    PUSH STS;'] + save(sv, regs)
    s += ['    R3 = 0;', f'    R0 = DM({ss + S_OWN:#x});', '    R1 = I0;', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;',
          f'    R0 = DM({last:#x});', f'    R1 = {ss:#x};', '    COMP(R0,R1);', '    IF NE JUMP sp_tags;', '    CALL RD_WAIT;',
          '    R0 = PASS R0;', '    IF EQ JUMP sp_tags;', '    R1 = 1;', '    COMP(R0,R1);', '    IF GT R3 = R3 + 1;']
    s += inc(cnt + C_WAIT)
    s += ['sp_tags:', f'    R0 = DM({ss + S_VALID:#x});', '    R0 = PASS R0;', '    IF EQ R3 = R3 + 1;']
    for t, r in ((S_B3, 'B3'), (S_L3, 'L3'), (S_BASE, 'I3')):
        s += [f'    R0 = DM({ss + t:#x});', f'    R1 = {r};', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;']
    s += [f'    R0 = DM({ss + S_FILL:#x});', '    R1 = PM(2,I8);', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;']
    for k in range(8):
        s += [f'    R0 = DM({ss + S_OFF + k:#x});', f'    R1 = DM({k},I0);', '    COMP(R0,R1);', '    IF NE R3 = R3 + 1;']
    s += ['    R0 = I0;', f'    DM({ss + S_OWN:#x}) = R0;', '    R0 = 0;', f'    DM({ss + S_VALID:#x}) = R0;',
          '    B6 = B3;', '    L6 = L3;', '    I6 = I3;', f'    I1 = {ss + S_BUF:#x};', '    L1 = 0;', '    R5 = 0;',
          '    R3 = PASS R3;']
    loop = lambda tag, body: ['    LCNTR = 8, DO %s_l UNTIL LCE;' % tag, '        R0 = DM(I5,M3);', '        M4 = R0;',
                              '        MODIFY(I6,M4);', '        LCNTR = 8, DO %s_w UNTIL LCE;' % tag] + body + \
                             ['%s_l: NOP;' % tag]
    if verify:
        s += ['    IF NE JUMP sp_miss;']
        s += inc(cnt + C_HIT)
        s += loop('sv', ['            R0 = DM(I6,M3);', '            R1 = DM(I1,M3);', '            COMP(R0,R1);',
                         'sv_w:       IF NE R5 = R5 + 1;'])
        s += [f'    R0 = DM({cnt + C_BAD:#x});', '    R0 = R0 + R5;', f'    DM({cnt + C_BAD:#x}) = R0;', '    JUMP sp_out;',
              'sp_miss:']
        s += inc(cnt + C_MISS)
        s += ['sp_out:'] + load(sv, regs, skip=('B6', 'I6')) + [f'    B6 = DM({sv + 8:#x});', f'    I6 = DM({sv + 9:#x});']
    else:
        s += ['    IF EQ JUMP sp_hit;']
        s += inc(cnt + C_MISS)
        s += loop('sf', ['            R0 = DM(I6,M3);', 'sf_w:       DM(I1,M3) = R0;'])
        s += ['    JUMP sp_out;', 'sp_hit:']
        s += inc(cnt + C_HIT)
        s += ['sp_out:', f'    I1 = {ss + S_BUF:#x};', '    L1 = 0;']
        s += load(sv, regs, skip=('B6', 'I6', 'I1', 'L1')) + [f'    B6 = DM({sv + 8:#x});', f'    I6 = DM({sv + 9:#x});']
    s += ['    POP STS;', '    JUMP 0x8e611;']

    # END: the next call's I3 (after its input copy) = PM(1,I8) + 8 in this ring
    sv2 = sv + 12
    regs2 = ('R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7')
    s += ['SE:', '    PUSH STS;'] + save(sv2, regs2)
    if not verify:
        s += [f'    I1 = DM({sv + 6:#x});', f'    L1 = DM({sv + 7:#x});']
    s += [f'    R0 = DM({ss + S_OWN:#x});', '    R1 = I0;', '    COMP(R0,R1);', '    IF NE JUMP se_skip;',
          '    R0 = PM(1,I8);', '    R0 = R0 + 8;' if False else '    R1 = 8;', '    R0 = R0 + R1;', '    R1 = B3;', '    R2 = L3;',
          '    R5 = R0 - R1;', '    COMP(R5,R2);', '    IF GE R0 = R0 - R2;', '    R4 = 0;', '    R3 = 0x80000000;',
          '    R5 = 0x7fffffff;']
    for k in range(8):
        s += [f'    R6 = DM({k},I0);', f'    DM({ss + S_OFF + k:#x}) = R6;', '    R4 = R4 + R6;', f'    R7 = {8 * k};',
              '    R7 = R4 + R7;', f'    DM({ss + S_TL + k:#x}) = R7;', '    R3 = MAX(R3, R7);', '    R5 = MIN(R5, R7);']
    s += ['    R7 = -24;', '    COMP(R3,R7);', '    IF GT JUMP se_skip;', '    R7 = L3;', '    R7 = -R7;', '    COMP(R5,R7);',
          '    IF LT JUMP se_skip;', '    R7 = LRPTL;', f'    R6 = {EP1IMSK:#x};', '    R7 = R7 AND R6;', '    IF NE JUMP se_skip;',
          '    R6 = R0;', '    CALL RD_WAIT;', '    R0 = PASS R0;', '    IF EQ JUMP se_go;', '    R1 = 1;', '    COMP(R0,R1);',
          '    IF GT JUMP se_skip;']
    s += inc(cnt + C_WAITEND)
    s += ['se_go:', f'    DM({ss + S_BASE:#x}) = R6;', f'    DM({ss + S_TCB + 6:#x}) = R6;', '    R0 = B3;',
          f'    DM({ss + S_B3:#x}) = R0;', f'    DM({ss + S_TCB + 2:#x}) = R0;', '    R0 = L3;', f'    DM({ss + S_L3:#x}) = R0;',
          f'    DM({ss + S_TCB + 1:#x}) = R0;', '    R0 = PM(2,I8);', f'    DM({ss + S_FILL:#x}) = R0;',
          f'    R0 = {(ss + S_TCB + 9) & 0x7FFFF:#x};']
    s += tcb_start([])
    s += ['    R0 = 1;', f'    DM({ss + S_VALID:#x}) = R0;', f'    R0 = {ss:#x};', f'    DM({last:#x}) = R0;']
    s += inc(cnt + C_START)
    s += ['    JUMP se_out;', 'se_skip:']
    s += inc(cnt + C_SKIP)
    s += ['    R0 = 0;', f'    DM({ss + S_VALID:#x}) = R0;', 'se_out:'] + load(sv2, regs2) + ['    POP STS;', '    RTS (LR);']
    return s


def source(lay, only, verify):
    s = [f'.section pm {CODE48:#x}'] + wait_sub()
    if 'diff' in only:
        s += diff_src(lay, verify)
    if 'split' in only:
        s += split_src(lay, verify)
    return '\n'.join(s) + '\n'


def init_data(lay, only):
    d = {}
    for k in range(3 if 'diff' in only else 0):
        a = lay[f'DS{k}']
        tcb = [0, 0x3200, 0, (a + D_TL) & 0x7FFFF, NMAX, 1, 0, 8, 1, a + D_BUF]
        d.update({a + D_TCB + i: v for i, v in enumerate(tcb)})
    if 'split' in only:
        a = lay['SS']
        tcb = [0, 0, 0, (a + S_TL) & 0x7FFFF, 8, 1, 0, 8, 1, a + S_BUF]
        d.update({a + S_TCB + i: v for i, v in enumerate(tcb)})
    return d


def build(base, only, verify):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw, sasm
    img = dop.Image(base)
    want = {a: t for a, t in STOCK_AT.items() if ('diff' in only and a < 0x8e5d7) or ('split' in only and a >= 0x8e5d7)}
    for a, t in want.items():
        got = vd.disasm_pm({a: img.code[a]}, a, a + 1)[0].text.replace(' ', '')
        if got != t:
            raise SystemExit(f'revdma_patch: {a:#x} holds "{got}", not "{t}"')
    lay = L(only, 0)                                   # a first layout, to size the code
    secs, syms = sasm.assemble(source(lay, only, verify), 'revdma')
    n = len([x for x in secs if x.kind == 'pm'][0].words)
    lay = L(only, n)
    secs, syms = sasm.assemble(source(lay, only, verify), 'revdma')
    words = [x for x in secs if x.kind == 'pm'][0].words
    assert len(words) == n
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    spans = [(lay.code_lo, lay.code_hi)] + lay.spans
    for i, tag, cnt, addr in fg.ldr_records(e2):
        lo, hi = (0xC0000 + (addr - 0xC0000) * 3 // 2, 0xC0000 + (addr + cnt - 0xC0000) * 3 // 2) if tag == 5 \
            else (addr, addr + cnt)
        for a, b in spans:
            if a < b and lo < b and a < hi and 0xC0000 <= lo < 0xC8000:
                raise SystemExit(f'revdma_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets {a:#x}..{b:#x}')
    one = lambda t, a: tw.one(f'.section pm {a:#x}\n    {t}\n')[0][0]
    edits = {}
    if 'diff' in only:
        edits[D_AT['pre']] = one(f'JUMP {syms["DP"]:#x};', D_AT['pre'])
        edits[D_AT['end']] = one(f'JUMP {syms["DE"]:#x} (DB);', D_AT['end'])
        if not verify:
            edits.update({a: one(t, a) for a, t in D_EDITS.items()})
    if 'split' in only:
        edits[S_AT['pre']] = one(f'JUMP {syms["SP"]:#x};', S_AT['pre'])
        edits[S_AT['end']] = one(f'JUMP {syms["SE"]:#x} (DB);', S_AT['end'])
        if not verify:
            edits.update({a: one(t, a) for a, t in S_EDITS.items()})
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, v in edits.items():
        doa.set_pm(w, own, a, v)
    init = init_data(lay, only)
    blocks = pa.pack_init_l48(CODE48, words)
    for a, b in lay.spans:
        if a < b:
            blocks += pa.pack_init_l32(a, [init.get(x, 0) for x in range(a, b)])
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w), blocks)
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + ('_RevDmaV' if verify else '_RevDma')
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    import json
    json.dump({k: v for k, v in lay.a.items()}, open(os.path.join(ROOT, 'build', 'revdma_layout.json'), 'w'))
    print(f'revdma{"(verify)" if verify else ""} {",".join(only)}: {len(words)} instructions at {CODE48:#x} '
          f'(normal {lay.code_lo:#x}..{lay.code_hi:#x}); data {[(hex(a), hex(b)) for a, b in lay.spans]}; {len(edits)} edits')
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
    return True


def check(stock, out, lay, only, verify):
    """ssim: several instances called in turn (3 diffusers, or the split), the DMA model after each call; every memory
    word but our data and the scratches, every register but I4/B4 after each call, as the stock image."""
    import dsp_opt_prove as P, dsp_opt_port as dop
    f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
    i0, i1 = dop.Image(stock), dop.Image(out)
    skip = set(range(0x9b576, 0x9b5b6)) | set(range(0xC7620, 0xC7660)) | {DMAC1, CPEP1, ICEP1}
    for a, b in lay.spans:
        skip |= set(range(a, b))
    ok, report = True, []
    for kind in only:
        entry = 0x8e502 if kind == 'diff' else 0x8e5d7
        ninst = 3 if kind == 'diff' else 1
        bad, calls, hits = [], 0, 0
        for seed in range(4):
            for case in ('same', 'off changes', 'off out of range', 'fill reset', 'pos jump'):
                sims = [P.make_sim(im, {}, seed, entry, {}) for im in (i0, i1)]
                base0 = sims[0].u[0x10]
                ib8 = sims[0].u[0x18]
                inst = []
                for q in range(ninst):
                    a0, a8 = base0 + 0x30 * q, ib8 + 0x10 * q
                    if kind == 'diff':
                        offs = [(-0xd0 - 0x2c * k - 0x40 * q - seed) & 0xFFFFFFFF for k in range(5)]
                        if seed == 3:
                            offs[2] = 0x123
                        h = {6: 0x400000 + 0x4000 * q, 7: 5, 0: f2u(0.4)}
                        h.update({1 + k: v for k, v in enumerate(offs)})
                        h8 = {0: 0x400000 + 0x4000 * q + (0x3200 - 3 if q == 1 else 0x123 + 0x40 * seed), 1: 0x6400,
                              2: f2u(0.3)}
                    else:
                        offs = [(-0x1ea - 0x10 * k - seed) & 0xFFFFFFFF for k in range(8)]
                        h = {9: 0x1400, 0xa: 0, 8: f2u(0.4)}
                        h.update({k: v for k, v in enumerate(offs)})
                        h8 = {0: 0x500000, 1: 0x500000 + (0x13fb if seed & 1 else 0x234), 2: 0x1400}
                    inst.append((a0, a8, h, h8))
                for sm in sims:
                    for a in skip:
                        sm.dm[a] = 0
                    for a, v in init_data(lay, only).items():
                        sm.dm[a] = v
                    sm.u[0x7D] = 0
                    for a0, a8, h, h8 in inst:
                        for k, v in h.items():
                            sm.dm[a0 + k] = v
                        for k, v in h8.items():
                            sm.dm[a8 + k] = v
                u0 = [list(sm.u) for sm in sims]
                stop = False
                for rnd in range(4):
                    for q, (a0, a8, h, h8) in enumerate(inst):
                        for sm, u in zip(sims, u0):
                            sm.u[:] = u
                            sm.u[0x10] = sm.u[0x40] = a0
                            sm.u[0x18] = sm.u[0x48] = a8
                        if rnd == 2:
                            for sm in sims:
                                if case == 'off changes':
                                    sm.dm[a0 + (3 if kind == 'diff' else 5)] += 2
                                elif case == 'off out of range':
                                    sm.dm[a0 + (2 if kind == 'diff' else 0)] = (-8) & 0xFFFFFFFF
                                elif case == 'fill reset':
                                    sm.dm[a8 + (1 if kind == 'diff' else 2)] = 0
                                elif case == 'pos jump':
                                    sm.dm[a8 + (0 if kind == 'diff' else 1)] += 0x40
                        rr = [P.run(sm, entry, 400000) for sm in sims]
                        calls += 1
                        if rr[0][0] != 'ok' or rr[1][0] != 'ok':
                            bad.append((kind, seed, case, rnd, q, rr[0][0], rr[1][1] if rr[1][0] != 'ok' else ''))
                            stop = True
                            break
                        keys = (set(sims[0].dm) | set(sims[1].dm)) - skip
                        diff = [k for k in keys if sims[0].rd(k) != sims[1].rd(k)]
                        regs = [n for n in range(0x50) if sims[0].u[n] != sims[1].u[n]]
                        if diff or regs:
                            bad.append((kind, seed, case, rnd, q, [hex(k) for k in diff[:4]], [hex(n) for n in regs]))
                            stop = True
                            break
                        dma_model(sims[1])
                    if stop:
                        break
                cnt = lay['DCNT' if kind == 'diff' else 'SCNT']
                hits += sims[1].rd(cnt + C_HIT)
                if verify and sims[1].rd(cnt + C_BAD):
                    bad.append((kind, seed, case, 'verify counted', sims[1].rd(cnt + C_BAD)))
        print(('  ok   ' if not bad and hits else '  FAIL ') + f'{kind}: ssim, {calls} calls ({ninst} instance(s) in turn, '
              f'DMA model after each): every word and register as stock; {hits} DMA hits')
        for b in bad[:4]:
            print('        ', b)
        ok &= not bad and hits > 0
    return ok


def read():
    import json, usb_read as ur
    lay = json.load(open(os.path.join(ROOT, 'build', 'revdma_layout.json')))
    r = ur.Reader()
    names = ['hit', 'miss', 'bad words', 'waited (pre)', 'stuck', 'no DMA', 'started', 'waited (end)']
    for k in ('DCNT', 'SCNT'):
        if k in lay:
            a = r.read(lay[k], NCNT)
            time.sleep(2)
            b = r.read(lay[k], NCNT)
            print(('diffuser ' if k == 'DCNT' else 'split    ') + '  '.join(
                f'{n} {v} (+{(w - v) & 0xFFFFFFFF})' for n, v, w in zip(names, a, b)))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read()
    base = os.path.abspath(a[0])
    verify = '--verify' in a
    only = a[a.index('--only') + 1].split(',') if '--only' in a else ['diff', 'split']
    out, lay, ok = build(base, only, verify)
    if '--check' in a:
        ok &= check(os.path.abspath(os.environ.get('REV_STOCK', base)), out, lay, only, verify)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
