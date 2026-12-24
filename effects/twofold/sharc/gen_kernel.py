"""gen_kernel.py - generate twofold_kernel.asm from twofold.c's constants (run after changing the C; then check).
Its STATE list must match twofold_kernel.py's."""
import os
import re

import numpy as np

F = np.float32
HERE = os.path.dirname(os.path.abspath(__file__))
s = open(os.path.join(HERE, '..', 'twofold_consts.h')).read() + open(os.path.join(HERE, '..', 'twofold.c')).read()


def arr(name): return [F(float(v.strip().rstrip('f'))) for v in re.search(r'%s\[\d*\] = \{([^}]*)\}' % name, s).group(1).split(',')]
def mac(name): return F(float(re.search(r'#define %s +\(?([-\d.e+]+)f' % name, s).group(1)))


def imm(v):
    v = F(v)
    t = f'{v:.9g}'
    if '.' not in t and 'e' not in t:
        t += '.0'
    return t


FIX = {n: (arr(f'K_{n}_B'), arr(f'K_{n}_A')) for n in ('C1HP', 'C1HS', 'C1PK', 'TONE', 'P0', 'P1', 'P2', 'P3', 'P4', 'P5', 'P6')}
PW1, PW2 = arr('K_PW1'), arr('K_PW2')
M = {n: mac('K_' + n) for n in """S1_C S1_S S2_C S2_S S1_DB S2_DB D1_A D1_R D1_E D2_A D2_R D2_E TN_A TN_R CT_A CT_R CT_K CT_KC
     PR_C PR_AL PR_G0 PR_G1 PR_A PR_R MS_A MS_R MS_E MS_U CV_A CV_R CV_E CV_U GIN GOUT B SAG_K ENV EPS LC_B0 LC_B1 LC_P LC_IT BS_T BS_DLO BS_DHI BS_R1 BS_A1 BS_T1P BS_T1M DH HA HR""".split()}
assert abs(M['B']) <= 1
FA1_0 = F(F(F(0.5) * M['B']) * M['B'])          # anti(K_B), |K_B| <= 1
M2C = F(F(-2) * M['PR_C'])
# SIMD pairs sit side by side (PEx's word, then PEy's): the bright shelves' states and coefficients (channel 1's
# and 2's), the voicing's first and second halves' states, and the scratch pairs XP (channel 1, x) and VQ VD VO
# The biquads' words come first: the packed biquads reach them through I5 = I3 + 32 with 6-bit offsets (slot words 0-63)
ST = ([f'Z{k}{j}' for k in (0, 1, 2, 5, 6) for j in (0, 1)]
      + [f'Z{k}{j}' for a, b in ((3, 4), (7, 10), (8, 11), (9, 12)) for j in (0, 1) for k in (a, b)]
      + [f'S{c}{n}' for n in ('B0', 'B1', 'B2', 'A0', 'A1') for c in (1, 2)] + 'PB0 PB1 PB2 PA1'.split()
      + 'VLP CT W1 FA1 ENV GS LX LY SX SY IX IY EH IH H'.split()
      + 'G1 G2 XP0 XP1 VQ VD VO TT OMT CB0 CB1CA1 GM GC SAG SB0 SB1 IB0 IB1 IA1'.replace('CB1CA1', 'CB1 CA1').split()
      + 'KV K5 K6 K7 K8 K9 K10 K11 K13'.split())                 # the knob cache: valid, the knob words last used
I5_BIAS = 48
def st5(n):                # the slot word of state n, short form: through I3 (words 0-31) or I5 = I3 + 48 (16-79)
    o = 2 + ST.index(n)
    if o <= 31:
        return ('I3', o, ('slot', o))
    assert o - I5_BIAS <= 31, n
    return ('I5', o - I5_BIAS, ('slot', o))
# the voicing's coefficients in pairs (the first half's biquad p on PEx, the second half's p + 3 on PEy), read through I4
VK = []
for p_ in range(3):
    for j in range(5):                     # b0 b1 b2 a0 a1
        for q in (p_, p_ + 3):
            b_, a_ = FIX[f'P{q}']
            VK.append((list(b_) + list(a_))[j])
VKI = {}
for n in ('C1HP', 'C1HS', 'C1PK', 'TONE'):
    VKI[n] = len(VK)
    VK.extend(list(FIX[n][0]) + list(FIX[n][1]))
I4_BIAS = 32
def vk4(i):
    assert -32 <= i - I4_BIAS <= 31, i
    return ('I4', i - I4_BIAS, ('vk', i))


def const(word):           # a constant word in the table (VK), shared by value
    if word not in VKW:
        VKW[word] = len(VK)
        VK.append(np.uint32(word).view(np.float32))
    return vk4(VKW[word])
VKW = {int(F(v).view(np.uint32)): k for k, v in reversed(list(enumerate(VK)))}
SREGS = (0, 1, 2, 3, 4, 5, 8, 9, 10, 12, 13)     # the S registers the SIMD parts touch: saved and restored (SSAVE)
o = []
OUT = o.append


def e(text):
    if 'to_f0' not in globals():
        OUT(text)
        return
    if not PACK[0] or 'BIT ' in text:             # SIMD switches (their latency slots) stay as written
        to_f0()
        OUT(text)
        return
    for line in text.split('\n'):
        pline(line)


def poly(name, dst):     # dst = k0 + k1 t + k2 m + k3 l + k4 mm + k5 lm + k6 tm + k7 tl, zero terms skipped (exact)
    k = POLY[name]
    regs = [None, 'F9', 'F10', 'F11', 'F12', 'F13', 'F14', 'F15']
    e(f'    F{dst} = {imm(k[0])};')
    for i in range(1, 8):
        if k[i] == 0:
            continue
        e(f'    F8 = {imm(k[i])};')
        e(f'    F8 = F8 * {regs[i]};')
        e(f'    F{dst} = F{dst} + F8;')


def knob(word, dst):     # F{dst} = the knob clamped to 0..1 (uses F0, F8)
    e(f'    F0 = DM({word}, I0);')
    e('    CALL g_cl;')
    e(f'    F{dst} = PASS F0;')


e('''// twofold_kernel.asm - Twofold (an efficient two-channel amp of our own) for the HX Effects SHARC. A port of
// effects/twofold/twofold.c, generated from its constants; twofold_kernel.py checks it bit for bit against
// that reference in ssim (with the unit's RECIPS) and puts the .equ block and the data at "EQUS".
//
// Conventions as the other kernels (effects/README.md): once per 16-sample block, I0 = the instance's DM block,
// I1 = 16 inputs, I2 = 16 outputs; R0-R15, I1-I4 and MODE1 come back unchanged; L1-L4 left 0; no hardware loops;
// DM(3, I0) never touched; only P_SLOT (12) written; state in one of NSLOTS claimed slots (I3).
// Knob words: DM(5) Drive 1, DM(6) Drive 2, DM(7) Tone, DM(8) Cut, DM(9) Presence, DM(10) Ch Vol, DM(11) Master,
//             DM(13) Sag (all 0..1).

.equ PEYEN,    0x200000
.equ BDCST9,   0x400000

// EQUS

.section pm 0x0c4ef8

TWOFOLD_ENTRY:
    DM(SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;''')
for i in range(16):
    e(f'    DM(SAVE + {i+1}) = R{i};')
e('''    DM(SAVE + 17) = I4;
    DM(SAVE + 18) = I3;
    DM(SAVE + 19) = I1;
    DM(SAVE + 20) = I2;''')
for k, r in enumerate(SREGS):
    e(f'    DM(SSAVE + {k}) = S{r};')
e(f'''    DM(SSAVE + {len(SREGS)}) = ASTATY;
    DM(SSAVE + {len(SREGS) + 1}) = I5;
    L1 = 0; L2 = 0; L3 = 0; L4 = 0; L5 = 0;

    // ---- this instance's slot (I3), as Corrupt
    R9 = DM(G_CALLS);
    R11 = DM(P_SLOT, I0);
    R12 = T_SLOTBASE - 1;
    R12 = R12 + R11;
    I4 = R12;                           // (two instructions before I4 makes an address: no stall)
    R9 = R9 + 1;
    R10 = I0;
    R11 = PASS R11;
    DM(G_CALLS) = R9;                   // (nothing computed right before a conditional branch)
    IF EQ JUMP c_claim;
    R12 = DM(0, I4);
    I3 = R12;
    R11 = 1;                            // (c_claim's first two, early: I3's load gap)
    R14 = NSLOTS;
    R13 = DM(S_OWNER, I3);
    COMP(R13, R10);
    IF EQ JUMP c_have;
c_claim:                                // the first slot free or idle for STALE calls; else pass through
    R11 = 1;
    R14 = NSLOTS;
    I4 = T_SLOTBASE;
    R15 = STALE;
c_find:
    R12 = DM(I4, 1);
    I3 = R12;
    R13 = DM(S_OWNER, I3);
    R13 = PASS R13;
    IF EQ JUMP c_take;
    R13 = DM(S_LAST, I3);
    R13 = R9 - R13;
    COMP(R13, R15);
    IF GT JUMP c_take;
    R11 = R11 + 1;
    R14 = R14 - 1;
    IF NE JUMP c_find;
    JUMP k_pass;
c_take:
    DM(P_SLOT, I0) = R11;
    DM(S_OWNER, I3) = R10;
    R13 = 0;
    I4 = MODIFY(I3, 2);
    R14 = NSTATE;
c_zero:
    DM(I4, 1) = R13;
    R14 = R14 - 1;
    IF NE JUMP c_zero;''')
e(f'''    F0 = {imm(M['B'])};                  // reset(): w1 = K_B, f1 = anti(K_B), gs = 1
    DM(ST_W1, I3) = F0;
    F0 = {imm(FA1_0)};
    DM(ST_FA1, I3) = F0;
    F0 = 1.0;
    DM(ST_GS, I3) = F0;
    DM(ST_IH, I3) = F0;                 // ih = h = 1
    DM(ST_H, I3) = F0;
c_have:
    I5 = I3;
    I4 = I3;
    DM(S_LAST, I3) = R9;
    MODIFY(I5, 48);
    MODIFY(I4, {2 + ST.index('KV')});         // (I4 at the knob cache for its test)''')
KW = (5, 6, 7, 8, 9, 10, 11, 13)
def sdm(n):                # DM(off, I) of state n, short form
    i, off, _ = st5(n)
    return f'DM({off}, {i})'


def kdm(n):                # DM(off, I4) of a knob cache word, with I4 at KV
    return f'DM({ST.index(n) - ST.index("KV")}, I4)'


e('    // ---- the knob maths only when a knob changed (or the slot is new): the coefficients are the same otherwise')
e('    // R4 = (KV - 1) | OR of (knob XOR cached knob): zero when nothing changed')
e(f'    R4 = {kdm("KV")};')
regs_ = (('R1', 'R2', 'R3'), ('R12', 'R13', 'R14'))
pend = 'R4 = R4 - 1'
for k, w in enumerate(KW):
    a, b, x = regs_[k % 2]
    e(f'    {a} = DM({w}, I0);' if k == 0 else f'    {pend}, {a} = DM({w}, I0);')
    e(f'    R4 = R4 - 1, {b} = {kdm(f"K{w}")};' if k == 0 else f'    R4 = R4 OR {regs_[(k - 1) % 2][2]}, {b} = {kdm(f"K{w}")};')
    pend = f'{x} = {a} XOR {b}'
e(f'    {pend};')
e(f'    R4 = R4 OR {regs_[(len(KW) - 1) % 2][2]};')
e('    IF NE JUMP k_calc;')
e('    JUMP k_done2 (DB);')               # the delay slots: k_done's first two
e('    I4 = VK + 32;')
e('    R6 = 16;')
e('k_calc:')
for w in KW:
    e(f'    R1 = DM({w}, I0);'); e(f'    DM(ST_K{w}, I3) = R1;')
e('    R1 = 1;'); e('    DM(ST_KV, I3) = R1;')


def taper(word, a, r):   # F0 = (geiger_exp(a v) - 1) ra, v = the knob clamped (uses F2-F4, F8)
    knob(word, 0)
    e(f'    F8 = {imm(a)};'); e('    F0 = F8 * F0;'); e('    CALL g_exp;')
    e('    F8 = 1.0;'); e('    F0 = F0 - F8;'); e(f'    F8 = {imm(r)};'); e('    F0 = F0 * F8;')


def shelf(word, pw, db, c, s, nm):   # the bright shelf's coefficients from a Drive knob, as twofold.c shelf()
    e(f'\n    // ---- {nm}: g = DB pw(d); A = e^g, sq = e^(g/2) S, p = A + 1, m = A - 1, r = 1 / (p - m c + sq)')
    knob(word, 1)
    e(f'    F8 = {imm(pw[6])};'); e('    F5 = F1 * F8;')
    for i in (5, 4, 3, 2, 1):
        e(f'    F8 = {imm(pw[i])};'); e('    F5 = F8 + F5;'); e('    F5 = F1 * F5;')
    e(f'    F8 = {imm(pw[0])};'); e('    F5 = F8 + F5;')
    e(f'    F8 = {imm(db)};'); e('    F0 = F8 * F5;'); e('    F6 = PASS F0;')
    e('    CALL g_exp;'); e('    F7 = PASS F0;')
    e('    F8 = 0.5;'); e('    F0 = F8 * F6;'); e('    CALL g_exp;'); e(f'    F8 = {imm(s)};'); e('    F0 = F0 * F8;'); e('    F5 = PASS F0;')
    e('    F8 = 1.0;'); e('    F10 = F7 + F8;'); e('    F11 = F7 - F8;')
    e(f'    F8 = {imm(c)};'); e('    F1 = F11 * F8;'); e('    F9 = F10 * F8;')
    e('    F0 = F10 - F1;'); e('    F0 = F0 + F5;'); e('    CALL g_rcp;'); e('    F6 = PASS F0;')
    e('    F2 = F10 + F1;'); e('    F2 = F2 + F5;'); e('    F2 = F7 * F2;'); e('    F2 = F2 * F6;'); e(f'    DM(ST_{nm}B0, I3) = F2;')
    e('    F8 = -2.0;'); e('    F3 = F8 * F7;'); e('    F4 = F11 + F9;'); e('    F3 = F3 * F4;'); e('    F3 = F3 * F6;'); e(f'    DM(ST_{nm}B1, I3) = F3;')
    e('    F2 = F10 + F1;'); e('    F2 = F2 - F5;'); e('    F2 = F7 * F2;'); e('    F2 = F2 * F6;'); e(f'    DM(ST_{nm}B2, I3) = F2;')
    e('    F4 = F11 - F9;'); e('    F8 = 2.0;'); e('    F4 = F8 * F4;'); e('    F4 = F4 * F6;'); e(f'    DM(ST_{nm}A0, I3) = F4;')
    e('    F2 = F10 - F1;'); e('    F2 = F2 - F5;'); e('    F2 = F2 * F6;'); e(f'    DM(ST_{nm}A1, I3) = F2;')


def gain(word, a, r, emin, dst, *more):   # dst = (E + (1 - E) taper(v)) x more...
    taper(word, a, r)
    e(f'    F8 = {imm(F(F(1) - emin))};'); e('    F0 = F8 * F0;'); e(f'    F8 = {imm(emin)};'); e('    F0 = F8 + F0;')
    for m in more:
        e(f'    F8 = {imm(m)};'); e('    F0 = F0 * F8;')
    e(f'    DM(ST_{dst}, I3) = F0;')


shelf(5, PW1, M['S1_DB'], M['S1_C'], M['S1_S'], 'S1')
shelf(6, PW2, M['S2_DB'], M['S2_C'], M['S2_S'], 'S2')
e('\n    // ---- the channel gains, Tone')
gain(5, M['D1_A'], M['D1_R'], M['D1_E'], 'G1')
gain(6, M['D2_A'], M['D2_R'], M['D2_E'], 'G2')
taper(7, M['TN_A'], M['TN_R'])
e('    DM(ST_TT, I3) = F0;'); e('    F8 = 1.0;'); e('    F0 = F8 - F0;'); e('    DM(ST_OMT, I3) = F0;')
e('\n    // ---- Cut: rr = K (1 - taper), kz = KC rr, kp = KC (1 + rr), r = 1 / (1 + kp)')
taper(8, M['CT_A'], M['CT_R'])
e('    F8 = 1.0;'); e('    F0 = F8 - F0;'); e(f'    F8 = {imm(M["CT_K"])};'); e('    F1 = F8 * F0;')
e(f'    F8 = {imm(M["CT_KC"])};'); e('    F2 = F8 * F1;'); e('    F8 = 1.0;'); e('    F3 = F8 + F1;')
e(f'    F8 = {imm(M["CT_KC"])};'); e('    F3 = F8 * F3;'); e('    F8 = 1.0;'); e('    F0 = F8 + F3;'); e('    CALL g_rcp;')
e('    F8 = 1.0;'); e('    F4 = F8 + F2;'); e('    F4 = F4 * F0;'); e('    DM(ST_CB0, I3) = F4;')
e('    F4 = F8 - F2;'); e('    F4 = F4 * F0;'); e('    DM(ST_CB1, I3) = F4;')
e('    F4 = F8 - F3;'); e('    F4 = F4 * F0;'); e('    DM(ST_CA1, I3) = F4;')
e('\n    // ---- Presence: A = exp(G0 + G1 taper), al = AL A, bl = AL / A, r0 = 1 / (1 + bl)')
taper(9, M['PR_A'], M['PR_R'])
e(f'    F8 = {imm(M["PR_G1"])};'); e('    F0 = F8 * F0;'); e(f'    F8 = {imm(M["PR_G0"])};'); e('    F0 = F8 + F0;')
e('    CALL g_exp;'); e('    F5 = PASS F0;'); e('    CALL g_rcp;')
e(f'    F8 = {imm(M["PR_AL"])};'); e('    F6 = F8 * F5;'); e('    F7 = F8 * F0;')
e('    F8 = 1.0;'); e('    F0 = F8 + F7;'); e('    CALL g_rcp;')
e('    F8 = 1.0;'); e('    F1 = F8 + F6;'); e('    F1 = F1 * F0;'); e('    DM(ST_PB0, I3) = F1;')
e(f'    F8 = {imm(M2C)};'); e('    F1 = F8 * F0;'); e('    DM(ST_PB1, I3) = F1;')
e('    F8 = 1.0;'); e('    F1 = F8 - F6;'); e('    F1 = F1 * F0;'); e('    DM(ST_PB2, I3) = F1;')
e('    F1 = F8 - F7;'); e('    F1 = F1 * F0;'); e('    DM(ST_PA1, I3) = F1;')
e('\n    // ---- Master (x 44.3 dB), Ch Vol (x -1 / 44.3 dB), Sag')
gain(11, M['MS_A'], M['MS_R'], M['MS_E'], 'GM', M['MS_U'], M['GIN'])
gain(10, M['CV_A'], M['CV_R'], M['CV_E'], 'GC', M['CV_U'], M['GOUT'])
knob(13, 0); e(f'    F8 = {imm(M["SAG_K"])};'); e('    F0 = F8 * F0;'); e('    DM(ST_SAG, I3) = F0;')
e('\n    // ---- the bass shelf: at = exp(DLO + (DHI - DLO) d2) T; pre (at+1, at-1) R1; inverse r2 = 1 / (at + 1)')
knob(6, 0)
e(f'    F8 = {imm(F(M["BS_DHI"] - M["BS_DLO"]))};'); e('    F0 = F8 * F0;'); e(f'    F8 = {imm(M["BS_DLO"])};'); e('    F0 = F8 + F0;')
e('    CALL g_exp;'); e(f'    F8 = {imm(M["BS_T"])};'); e('    F5 = F0 * F8;')
e('    F8 = 1.0;'); e('    F6 = F5 + F8;'); e('    F10 = F5 - F8;')
e(f'    F8 = {imm(M["BS_R1"])};'); e('    F1 = F6 * F8;'); e('    DM(ST_SB0, I3) = F1;'); e('    F1 = F10 * F8;'); e('    DM(ST_SB1, I3) = F1;')
e('    F0 = PASS F6;'); e('    CALL g_rcp;')
e(f'    F8 = {imm(M["BS_T1P"])};'); e('    F1 = F8 * F0;'); e('    DM(ST_IB0, I3) = F1;')
e(f'    F8 = {imm(M["BS_T1M"])};'); e('    F1 = F8 * F0;'); e('    DM(ST_IB1, I3) = F1;')
e('    F1 = F10 * F0;'); e('    DM(ST_IA1, I3) = F1;')


# ---------------------------------------------------------------- packed code
# Ops go to PEND and are packed into instructions (one multiply, one add/subtract, one DM move each; a multiply and
# an add together only with the multifunction's registers: F0-F3 * F4-F7, F8-F11 +- F12-F15) as early as their
# dependencies allow; anything else emitted (e()) flushes them first.
RSQ_TEXT = '''g_rsq:
    F12 = F0 * F0;
    F13 = 1.0;
    F12 = F13 + F12;
    F13 = 0.5;
    F13 = F13 * F12;
    R14 = LSHIFT R12 BY -1;
    R15 = 0x5F3759DF;
    R14 = R15 - R14;
    F15 = 1.5;
    F0 = F14 * F14;
    F0 = F13 * F0;
    F0 = F15 - F0;
    F14 = F14 * F0;
    F0 = F14 * F14;
    F0 = F13 * F0;
    F0 = F15 - F0;
    F14 = F14 * F0;
    F0 = PASS F14;
    RTS;
'''
PEND = []
NOTES = []                     # comments met while packing: written before the packed instructions
PACK = [False]                 # the loop body's plain code is packed too (e() parses it), between barriers
CUR = ['F0']                   # where the chain's value is


def op(kind, text, reads, writes, mem=None):
    nm = lambda x: 'F' + x[1:] if re.fullmatch(r'[RF]\d+', x) else x
    PEND.append(dict(kind=kind, text=text, r={nm(x) for x in reads}, w={nm(x) for x in writes}, mem=mem, fx=-1, fy=-1))


def schedule(avoid):
    slots = []                 # per instruction: {'mul', 'alu', 'mem'} -> op
    last_w, readers, mem_last = {}, {}, {}
    for o in PEND:
        t = 0
        for r in o['r']:
            if r in last_w: t = max(t, last_w[r] + 1)
        for r in o['w']:
            if r in last_w: t = max(t, last_w[r] + 1)
            for c in readers.get(r, []): t = max(t, c)
        if o['mem']:
            for c in mem_last.get(o['mem'][0], []): t = max(t, c + 1)
        while True:
            while len(slots) <= t: slots.append({})
            sl = slots[t]
            if o['kind'] not in sl and 'solo' not in sl and (o['kind'] != 'solo' or not sl) and ok_pair(sl, o) \
                    and not (avoid and hazard(slots, t, o)):
                break
            t += 1
        sl[o['kind']] = o
        for r in o['r']: readers.setdefault(r, []).append(t)
        for r in o['w']: last_w[r], readers[r] = t, []
        if o['mem']: mem_last.setdefault(o['mem'][0], []).append(t)
    while slots and not slots[-1]:
        slots.pop()
    return slots


def stalls(slots):         # the multiplier-operand and fixed-after-float-multiply stalls in a schedule
    n = 0
    for t in range(1, len(slots)):
        for k in ('mul', 'alu', 'solo'):
            if k in slots[t] and hazard(slots[:t] + [{}], t, slots[t][k]):
                n += 1
                break
    return n


def flush():
    if not PEND:
        return
    best = min((schedule(a) for a in (True, False)), key=lambda s: len(s) + stalls(s))
    for c in NOTES:
        OUT(c)
    NOTES.clear()
    for sl in best:
        parts = [sl[k]['text'] for k in ('solo', 'mul', 'alu', 'mem') if k in sl]
        OUT('    ' + ', '.join(parts) + ';')
    PEND.clear()


FIXED_IN = re.compile(r'=.*\bR\d+')


def fixed_in(o):           # a compute that reads a fixed-point register (it stalls right after a float multiply)
    return o['kind'] in ('alu', 'solo') and not o['mem'] and bool(FIXED_IN.search(o['text'].split('IF ')[-1])) \
        or o['kind'] in ('alu', 'solo') and 'COMP(R' in o['text']


def hazard(slots, t, o):   # the pipeline stalls of the Programming Reference that placing o at t would cause
    prev = slots[t - 1] if t > 0 else {}
    nxt = slots[t + 1] if t + 1 < len(slots) else {}
    if o['kind'] == 'mul':
        made = set().union(*(prev[k]['w'] for k in ('mul', 'alu', 'solo') if k in prev and not prev[k]['mem']))
        if o['r'] and o['r'] <= made:                # both multiplier inputs made by the instruction before
            return True
        if any(fixed_in(nxt[k]) for k in ('alu', 'solo') if k in nxt):
            return True
    if fixed_in(o) and 'mul' in prev:
        return True
    return False


def ok_pair(sl, o):
    x = dict(sl); x[o['kind']] = o
    if 'mul' in x and 'alu' in x:
        m, a = x['mul'], x['alu']
        if not (m['fx'] in range(0, 4) and m['fy'] in range(4, 8) and a['fx'] in range(8, 12) and a['fy'] in range(12, 16)):
            return False
    if 'mem' in x and ('mul' in x or 'alu' in x) and not x['mem']['short']:
        return False
    return True


def reg(n): return int(n[1:])


def mul(d, x, y):
    op('mul', f'{d} = {x} * {y}', [x, y], [d]); PEND[-1].update(fx=reg(x), fy=reg(y))


def alu(d, x, sgn, y):
    op('alu', f'{d} = {x} {sgn} {y}', [x, y], [d, 'FL']); PEND[-1].update(fx=reg(x), fy=reg(y))


def ld(d, src):
    i, off, key = src
    op('mem', f'{d} = DM({off}, {i})', [i], [d], mem=(key,)); PEND[-1]['short'] = -32 <= off <= 31


def st(src, v):
    i, off, key = src
    op('mem', f'DM({off}, {i}) = {v}', [i, v], [], mem=(key,)); PEND[-1]['short'] = -32 <= off <= 31


_k = [0]
def bqp(C, s1, s2):        # the packed biquad: C = sources of b0 b1 b2 a0 a1; state words s1, s2 (sources)
    x = CUR[0]
    y = [f'F{k}' for k in range(4) if f'F{k}' != x][_k[0] % 3]
    _k[0] += 1
    ca, cb = ('F4', 'F5')
    ld(ca, C[0]); ld('F9', s1)
    mul('F12', x, ca); alu(y, 'F9', '+', 'F12')                  # y = b0 x + s1
    ld(cb, C[1]); mul('F8', x, cb)                                # b1 x
    ld(ca, C[3]); mul('F12', y, ca)                               # a0 y
    ld('F13', s2); alu('F8', 'F8', '-', 'F12')                    # b1 x - a0 y
    alu('F8', 'F8', '+', 'F13'); st(s1, 'F8')                     # + s2 -> s1
    ld(cb, C[2]); mul('F9', x, cb)                                # b2 x
    ld(ca, C[4]); mul('F12', y, ca)                               # a1 y
    alu('F9', 'F9', '-', 'F12'); st(s2, 'F9')                     # -> s2
    CUR[0] = y


SRC = open(__file__, encoding='utf-8').read() + RSQ_TEXT
BODY = {n: re.search(n + r':\n(.*?)\n    RTS;', SRC, re.S).group(1).split('\n') for n in ('g_rcp', 'g_rsq')}
NUM = re.compile(r'-?(\d+\.\d*|\d+)(e[-+]?\d+)?$|0x[0-9A-Fa-f]+$')


def pline(line):           # one line of the loop's plain code, in pack mode
    if not PACK[0]:
        OUT(line)
        return
    code = line.split('//')[0].strip()
    if not code:
        if line.strip():
            NOTES.append(line)
        return
    m = re.fullmatch(r'CALL (g_rcp|g_rsq);', code)
    if m:                                          # the helpers, inline
        for b in BODY[m.group(1)]:
            pline(b)
        return
    if code.endswith(':') or 'JUMP' in code or 'CALL' in code or 'RTS' in code:   # a barrier
        to_f0()
        OUT(line)
        if 'JUMP s_loop' in code:
            PACK[0] = False
        return
    if CUR[0] != 'F0':
        op('alu', f'F0 = PASS {CUR[0]}', [CUR[0]], ['F0', 'FL'])
        CUR[0] = 'F0'
    code = code.rstrip(';').strip()
    regs = lambda t: re.findall(r'\b[RF]\d+\b', t)
    m = re.fullmatch(r'([RF]\d+) = DM\((ST_\w+), I3\)', code)
    if m:
        return ld(m.group(1), st5(m.group(2)[3:]))
    m = re.fullmatch(r'DM\((ST_\w+), I3\) = ([RF]\d+)', code)
    if m:
        return st(st5(m.group(1)[3:]), m.group(2))
    m = re.fullmatch(r'DM\(I2, 1\) = ([RF]\d+)', code)
    if m:
        op('solo', code, ['I2', m.group(1)], ['I2'], mem=('out',))
        return
    m = re.fullmatch(r'([RF]\d+) = (\S+)', code)
    if m and NUM.fullmatch(m.group(2)):          # a constant: from the table (it can share an instruction)
        v = m.group(2)
        w = int(v, 16) if v.startswith('0x') else int(F(float(v)).view(np.uint32))
        return ld(m.group(1), const(w))
    m = re.fullmatch(r'(F\d+) = (F\d+) \* (F\d+)', code)
    if m:
        return mul(*m.groups())
    m = re.fullmatch(r'(F\d+) = (F\d+) ([+-]) (F\d+)', code)
    if m:
        return alu(m.group(1), m.group(2), m.group(3), m.group(4))
    if code.startswith('IF '):                     # a conditional compute: alone, after its flags
        d = regs(code.split('=')[0])
        op('solo', code, regs(code) + ['FL'], d)
        return
    if code.startswith('COMP('):
        op('alu', code, regs(code), ['FL'])
        return
    m = re.fullmatch(r'([RF]\d+) = (.*)', code)
    assert m, line
    op('solo' if 'SHIFT' in code else 'alu', code, regs(m.group(2)), [m.group(1), 'FL'])   # an immediate shift: alone


def to_f0():               # the chain's value back in F0 (after a flush)
    flush()
    if CUR[0] != 'F0':
        OUT(f'    F0 = PASS {CUR[0]};')
        CUR[0] = 'F0'


def bq(b, a, s1, s2):      # y = b0 x + s1; s1 = (b1 x - a0 y) + s2; s2 = b2 x - a1 y   (x F0 -> y F0; F1-F3, F8, F9)
    e(f'    F8 = {imm(b[0])};'); e('    F1 = F8 * F0;'); e(f'    F9 = DM(ST_{s1}, I3);'); e('    F1 = F1 + F9;')
    e(f'    F8 = {imm(b[1])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[0])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    F9 = DM(ST_{s2}, I3);'); e('    F2 = F2 + F9;'); e(f'    DM(ST_{s1}, I3) = F2;')
    e(f'    F8 = {imm(b[2])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[1])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    DM(ST_{s2}, I3) = F2;'); e('    F0 = PASS F1;')


def bqg(L, s1, s2):        # the same with coefficients read by L = (b0, b1, b2, a0, a1) operands (SIMD-safe)
    e(f'    F8 = {L[0]};'); e('    F1 = F8 * F0;'); e(f'    F9 = DM(ST_{s1}, I3);'); e('    F1 = F1 + F9;')
    e(f'    F8 = {L[1]};'); e('    F2 = F8 * F0;'); e(f'    F8 = {L[3]};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    F9 = DM(ST_{s2}, I3);'); e('    F2 = F2 + F9;'); e(f'    DM(ST_{s1}, I3) = F2;')
    e(f'    F8 = {L[2]};'); e('    F2 = F8 * F0;'); e(f'    F8 = {L[4]};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    DM(ST_{s2}, I3) = F2;'); e('    F0 = PASS F1;')


def bqd(c, s1, s2):        # the same with coefficients from the state: c = (b0, b1, b2, a0, a1) names
    b0, b1, b2, a0, a1 = c
    e(f'    F8 = DM(ST_{b0}, I3);'); e('    F1 = F8 * F0;'); e(f'    F9 = DM(ST_{s1}, I3);'); e('    F1 = F1 + F9;')
    e(f'    F8 = DM(ST_{b1}, I3);'); e('    F2 = F8 * F0;'); e(f'    F8 = DM(ST_{a0}, I3);'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    F9 = DM(ST_{s2}, I3);'); e('    F2 = F2 + F9;'); e(f'    DM(ST_{s1}, I3) = F2;')
    e(f'    F8 = DM(ST_{b2}, I3);'); e('    F2 = F8 * F0;'); e(f'    F8 = DM(ST_{a1}, I3);'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    DM(ST_{s2}, I3) = F2;'); e('    F0 = PASS F1;')


e('''
    // ---- 16 samples; R6 counts, F7 sums the clip output's size (for Sag); F5, F10 hold values across filters
k_done:
    I4 = VK + 32;
    R6 = 16;
k_done2:
    F7 = 0.0;
    F0 = DM(I1, 1);
    DM(ST_XP1, I3) = F0;
s_loop:                                 // (each later sample's two lines above run in the loop branch's delay slots)
    // channel 1''')
PACK[0] = True
for n, z in (('C1HP', 'Z0'), ('C1HS', 'Z1'), ('C1PK', 'Z2')):
    bqp([vk4(VKI[n] + j) for j in range(5)], st5(z + '0'), st5(z + '1'))
e('''    // SIMD: channel 1's bright shelf on PEx, channel 2's on PEy (x), each times its gain
    BIT SET MODE1 PEYEN;
    DM(ST_XP0, I3) = F0;                // (still one PE: PEYEN takes an instruction)
    F0 = DM(ST_XP0, I3);''')
bqp([st5(f'S1{n}') for n in ('B0', 'B1', 'B2', 'A0', 'A1')], st5('Z30'), st5('Z31'))
e('''    F8 = DM(ST_G1, I3);
    F0 = F0 * F8;
    DM(ST_XP0, I3) = F0;
    BIT CLR MODE1 PEYEN;
    F10 = DM(ST_XP1, I3);               // (still SIMD: S10 takes the next word)
    F0 = F0 + F10;''')
e('    // Tone: tt x + (1 - tt) notch(x)'); e('    F11 = PASS F0;')
bqp([vk4(VKI['TONE'] + j) for j in range(5)], st5('Z50'), st5('Z51'))
e('    F8 = DM(ST_OMT, I3);'); e('    F0 = F8 * F0;'); e('    F8 = DM(ST_TT, I3);'); e('    F1 = F8 * F11;'); e('    F0 = F1 + F0;')
e(f'''    // Cut (first order)
    F8 = DM(ST_CB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_CT, I3);
    F1 = F1 + F9;
    F8 = DM(ST_CB1, I3);
    F2 = F8 * F0;
    F8 = DM(ST_CA1, I3);
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_CT, I3) = F2;
    // clip: u = y gm gs + B (F2), f = anti(u) (F5), first-order ADAA
    F8 = DM(ST_GM, I3);
    F0 = F1 * F8;
    F8 = DM(ST_GS, I3);
    F0 = F0 * F8;
    // the bass shelf: w = sb0 u + sb1 sx - A1 sy
    F8 = DM(ST_SB0, I3);
    F3 = F8 * F0;
    F8 = DM(ST_SB1, I3);
    F9 = DM(ST_SX, I3);
    F4 = F8 * F9;
    F3 = F3 + F4;
    F8 = {imm(M['BS_A1'])};
    F9 = DM(ST_SY, I3);
    F4 = F8 * F9;
    F3 = F3 - F4;
    DM(ST_SX, I3) = F0;
    DM(ST_SY, I3) = F3;
    F0 = PASS F3;
    // supply sag: x ih (the ceiling's inverse)
    F8 = DM(ST_IH, I3);
    F0 = F0 * F8;
    // the soft stage: lo = B0 u + B1 lx + P ly; u = (u - lo) + lo / sqrt(1 + (lo IT)^2)
    F2 = PASS F0;
    F8 = {imm(M['LC_B0'])};
    F3 = F8 * F2;
    F8 = {imm(M['LC_B1'])};
    F9 = DM(ST_LX, I3);
    F4 = F8 * F9;
    F3 = F3 + F4;
    F8 = {imm(M['LC_P'])};
    F9 = DM(ST_LY, I3);
    F4 = F8 * F9;
    F3 = F3 + F4;
    DM(ST_LX, I3) = F2;
    DM(ST_LY, I3) = F3;
    F8 = {imm(M['LC_IT'])};
    F0 = F3 * F8;
    CALL g_rsq;
    F4 = F2 - F3;
    F0 = F3 * F0;
    F0 = F4 + F0;
    F8 = {imm(M['B'])};
    F2 = F0 + F8;
    F4 = ABS F2;
    F8 = 0.5;
    F5 = F8 * F2;
    F5 = F5 * F2;
    F12 = 1.0;
    F13 = F4 - F8;
    COMP(F4, F12);
    IF GT F5 = PASS F13;
    F9 = DM(ST_W1, I3);
    F10 = DM(ST_FA1, I3);
    DM(ST_W1, I3) = F2;
    DM(ST_FA1, I3) = F5;
    F0 = F2 - F9;
    F4 = ABS F0;
    F8 = {imm(M['EPS'])};
    COMP(F4, F8);
    IF LE JUMP s_mid;                   // (rare: s_mid is out of the loop, after the exit)
    F11 = F5 - F10;
    CALL g_rcp;
    F0 = F11 * F0;
s_clipped:
    F8 = {imm(M['B'])};
    F0 = F0 - F8;
    F1 = ABS F0;
    F7 = F7 + F1;
    // the ceiling: x h
    F8 = DM(ST_H, I3);
    F0 = F0 * F8;
    // the shelf's inverse: w = ib0 y + ib1 ix - ia1 iy
    F8 = DM(ST_IB0, I3);
    F1 = F8 * F0;
    F8 = DM(ST_IB1, I3);
    F9 = DM(ST_IX, I3);
    F2 = F8 * F9;
    F1 = F1 + F2;
    F8 = DM(ST_IA1, I3);
    F9 = DM(ST_IY, I3);
    F2 = F8 * F9;
    F1 = F1 - F2;
    DM(ST_IX, I3) = F0;
    DM(ST_IY, I3) = F1;
    F0 = PASS F1;
    // Presence''')
bqp([st5(n) for n in ('PB0', 'PB1', 'PB2', 'PB1', 'PA1')], st5('Z60'), st5('Z61'))
e('''    // SIMD: the voicing's first half (biquads 0-2) on this sample on PEx, its second half (3-5) on PEy on the
    // first half's output a sample ago (VD); then VD = this sample's, and VO the output
    BIT SET MODE1 PEYEN;
    DM(ST_VQ, I3) = F0;                 // (still one PE)
    F0 = DM(ST_VQ, I3);''')
for p_ in range(3):
    bqp([vk4(10 * p_ + 2 * j) for j in range(5)], st5(f'Z{7 + p_}0'), st5(f'Z{7 + p_}1'))
e('''    DM(ST_VD, I3) = F0;
    BIT CLR MODE1 PEYEN;
    F0 = DM(ST_VO, I3);                 // (still SIMD: S0 takes the next word)''')
b, a = FIX['P6']
to_f0()


def cdm(v):                # DM(off, I4) of a constant in the table
    i, off, _ = const(int(F(v).view(np.uint32)))
    return f'DM({off}, {i})'


OUT(f"""    // its lowpass (first order), x gc; the count's test with nothing computed right before; a delayed branch
    F8 = {cdm(b[0])};
    F1 = F8 * F0, F9 = {sdm('VLP')};
    F1 = F1 + F9, F8 = {cdm(b[1])};
    F9 = F8 * F0, F8 = {cdm(a[0])};
    F12 = F8 * F1, F4 = {sdm('GC')};
    F1 = F1 * F4, F9 = F9 - F12;
    {sdm('VLP')} = F9;
    R6 = R6 - 1;
    DM(I2, 1) = F1;
    IF NE JUMP s_loop (DB);
    F0 = DM(I1, 1);                     // (the next sample's first two lines; after the last, harmless: I1 comes back
    DM(ST_XP1, I3) = F0;                //  from SAVE and XP1 is scratch)""")
PACK[0] = False
e(f'''
    // ---- once per 16 samples: a = acc / 16; supply sag: eh += (a > eh ? HA : HR) (a - eh); ih = 1 + DH eh
    F8 = 0.0625;
    F12 = F7 * F8;
    F1 = DM(ST_EH, I3);
    F0 = F12 - F1;
    F8 = {imm(M['HR'])};
    F9 = {imm(M['HA'])};
    COMP(F12, F1);
    IF GT F8 = PASS F9;
    F0 = F8 * F0;
    F1 = F1 + F0;
    DM(ST_EH, I3) = F1;
    F8 = {imm(M['DH'])};
    F0 = F8 * F1;
    F8 = 1.0;
    F0 = F8 + F0;
    DM(ST_IH, I3) = F0;
    CALL g_rcp;
    DM(ST_H, I3) = F0;
    // Sag: env += ENV (a - env); gs = 1 / (1 + sag env)
    F8 = 0.0625;
    F0 = F7 * F8;
    F1 = DM(ST_ENV, I3);
    F0 = F0 - F1;
    F8 = {imm(M['ENV'])};
    F0 = F8 * F0;
    F1 = F1 + F0;
    DM(ST_ENV, I3) = F1;
    F8 = DM(ST_SAG, I3);
    F0 = F8 * F1;
    F8 = 1.0;
    F0 = F8 + F0;
    CALL g_rcp;
    DM(ST_GS, I3) = F0;
    JUMP k_exit;
''')
e('''
k_pass:                                 // no slot free: pass the input through
    R6 = 16;
k_pw:
    R7 = DM(I1, 1);
    DM(I2, 1) = R7;
    R6 = R6 - 1;
    IF NE JUMP k_pw;

k_exit:''')
for k, r in enumerate(SREGS):
    e(f'    S{r} = DM(SSAVE + {k});')
e(f'    ASTATY = DM(SSAVE + {len(SREGS)});')
e(f'    I5 = DM(SSAVE + {len(SREGS) + 1});')
for i in range(16):
    e(f'    R{i} = DM(SAVE + {i+1});')
e('''    I4 = DM(SAVE + 17);
    I3 = DM(SAVE + 18);
    I1 = DM(SAVE + 19);
    I2 = DM(SAVE + 20);
    MODE1 = DM(SAVE + 0);
    NOP;
    RTS (LR);

// ---- the clip's mid-point case (x1 and x2 within EPS), out of the loop: the usual case falls through
s_mid:
    F0 = F2 + F9;
    F8 = 0.5;
    F0 = F8 * F0;
    F8 = 1.0;
    F0 = MIN(F0, F8);
    F8 = -F8;
    F0 = MAX(F0, F8);
    JUMP s_clipped;

// ---- F0 clamped to 0..1 (fx_param_clamp). Uses F8.
g_cl:
    F8 = 0.0;
    F0 = MAX(F0, F8);
    F8 = 1.0;
    F0 = MIN(F0, F8);
    RTS;

// ---- F0 = geiger_exp(F0). Uses F2-F4.
g_exp:
    F2 = 0.0625;
    F2 = F0 * F2;
    F3 = 0.00138888892;
    F3 = F3 * F2;
    F4 = 0.00833333377;
    F3 = F3 + F4;
    F3 = F3 * F2;
    F4 = 0.0416666679;
    F3 = F3 + F4;
    F3 = F3 * F2;
    F4 = 0.166666672;
    F3 = F3 + F4;
    F3 = F3 * F2;
    F4 = 0.5;
    F3 = F3 + F4;
    F3 = F3 * F2;
    F4 = 1.0;
    F3 = F3 + F4;
    F3 = F3 * F2;
    F3 = F3 + F4;
    F3 = F3 * F3;
    F3 = F3 * F3;
    F3 = F3 * F3;
    F0 = F3 * F3;
    RTS;

// ---- F0 = cf_recip(F0): RECIPS, then three Newton steps r = r (2 - p), p = p (2 - p). Uses F12-F14.
g_rcp:
    F12 = RECIPS F0;
    F13 = F12 * F0;
    F14 = 2.0;
    F14 = F14 - F13;
    F12 = F12 * F14;
    F13 = F13 * F14;
    F14 = 2.0;
    F14 = F14 - F13;
    F12 = F12 * F14;
    F13 = F13 * F14;
    F14 = 2.0;
    F14 = F14 - F13;
    F0 = F12 * F14;
    RTS;

''')
to_f0()
o.insert(1, '// VK ' + ' '.join(f'{int(F(v).view(np.uint32)):#010x}' for v in VK) + '  (read by twofold_kernel.py)')
o.insert(2, '// ST ' + ' '.join(ST) + '  (read by twofold_kernel.py)')
o.insert(3, f'// NSSAVE {len(SREGS) + 2}')
open(os.path.join(HERE, 'twofold_kernel.asm'), 'w').write('\n'.join(o))
print(len(o), 'lines; state', len(ST))
print('state:', ' '.join(ST))
print('VK:', ', '.join(f'{float(v)!r}' for v in VK))
