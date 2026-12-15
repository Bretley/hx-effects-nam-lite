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
ST = ([f'Z{k}{j}' for k in range(13) for j in (0, 1)] + 'VLP CT W1 FA1 ENV GS LX LY SX SY IX IY EH IH H'.split()
      + 'S1B0 S1B1 S1B2 S1A0 S1A1 S2B0 S2B1 S2B2 S2A0 S2A1 G1 G2 TT OMT CB0 CB1 CA1 PB0 PB1 PB2 PA1 GM GC SAG SB0 SB1 IB0 IB1 IA1'.split())
o = []
e = o.append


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
    DM(SAVE + 20) = I2;
    L1 = 0; L2 = 0; L3 = 0; L4 = 0;

    // ---- this instance's slot (I3), as Corrupt
    R9 = DM(G_CALLS);
    R9 = R9 + 1;
    DM(G_CALLS) = R9;
    R10 = I0;
    R11 = DM(P_SLOT, I0);
    R11 = PASS R11;
    IF EQ JUMP c_claim;
    R12 = T_SLOTBASE - 1;
    R12 = R12 + R11;
    I4 = R12;
    R12 = DM(0, I4);
    I3 = R12;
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
    DM(S_LAST, I3) = R9;''')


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


def bq(b, a, s1, s2):      # y = b0 x + s1; s1 = (b1 x - a0 y) + s2; s2 = b2 x - a1 y   (x F0 -> y F0; F1-F3, F8, F9)
    e(f'    F8 = {imm(b[0])};'); e('    F1 = F8 * F0;'); e(f'    F9 = DM(ST_{s1}, I3);'); e('    F1 = F1 + F9;')
    e(f'    F8 = {imm(b[1])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[0])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    F9 = DM(ST_{s2}, I3);'); e('    F2 = F2 + F9;'); e(f'    DM(ST_{s1}, I3) = F2;')
    e(f'    F8 = {imm(b[2])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[1])};'); e('    F3 = F8 * F1;')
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
    R6 = 16;
    F7 = 0.0;
s_loop:
    F0 = DM(I1, 1);
    F5 = PASS F0;
    // channel 1''')
bq(*FIX['C1HP'], 'Z00', 'Z01'); bq(*FIX['C1HS'], 'Z10', 'Z11'); bq(*FIX['C1PK'], 'Z20', 'Z21')
bqd(('S1B0', 'S1B1', 'S1B2', 'S1A0', 'S1A1'), 'Z30', 'Z31')
e('    F8 = DM(ST_G1, I3);'); e('    F10 = F0 * F8;'); e('    // channel 2'); e('    F0 = PASS F5;')
bqd(('S2B0', 'S2B1', 'S2B2', 'S2A0', 'S2A1'), 'Z40', 'Z41')
e('    F8 = DM(ST_G2, I3);'); e('    F0 = F0 * F8;'); e('    F0 = F10 + F0;')
e('    // Tone: tt x + (1 - tt) notch(x)'); e('    F5 = PASS F0;')
bq(*FIX['TONE'], 'Z50', 'Z51')
e('    F8 = DM(ST_OMT, I3);'); e('    F0 = F8 * F0;'); e('    F8 = DM(ST_TT, I3);'); e('    F1 = F8 * F5;'); e('    F0 = F1 + F0;')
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
    F3 = F2 - F9;
    F4 = ABS F3;
    F8 = {imm(M['EPS'])};
    COMP(F4, F8);
    IF LE JUMP s_mid;
    F11 = F5 - F10;
    F0 = PASS F3;
    CALL g_rcp;
    F0 = F11 * F0;
    JUMP s_clipped;
s_mid:
    F0 = F2 + F9;
    F8 = 0.5;
    F0 = F8 * F0;
    F8 = 1.0;
    F0 = MIN(F0, F8);
    F8 = -F8;
    F0 = MAX(F0, F8);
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
bqd(('PB0', 'PB1', 'PB2', 'PB1', 'PA1'), 'Z60', 'Z61')
for k in range(6):
    e(f'    // voicing {k}'); bq(*FIX[f'P{k}'], f'Z{7 + k}0', f'Z{7 + k}1')
b, a = FIX['P6']
e(f'''    // its lowpass (first order), x gc
    F8 = {imm(b[0])};
    F1 = F8 * F0;
    F9 = DM(ST_VLP, I3);
    F1 = F1 + F9;
    F8 = {imm(b[1])};
    F2 = F8 * F0;
    F8 = {imm(a[0])};
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_VLP, I3) = F2;
    F8 = DM(ST_GC, I3);
    F1 = F1 * F8;
    DM(I2, 1) = F1;
    R6 = R6 - 1;
    IF NE JUMP s_loop;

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
for i in range(16):
    e(f'    R{i} = DM(SAVE + {i+1});')
e('''    I4 = DM(SAVE + 17);
    I3 = DM(SAVE + 18);
    I1 = DM(SAVE + 19);
    I2 = DM(SAVE + 20);
    MODE1 = DM(SAVE + 0);
    NOP;
    RTS (LR);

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

// ---- F0 = sqrt(1 + F0^2) as the C: a = 1 + u u, a fe_rsqrt(a) (integer seed, two Newton steps). Uses F12-F15.
g_sq1:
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
    F0 = F12 * F14;
    RTS;

// ---- F0 = 1 / sqrt(1 + F0^2) as the C's tf_rsqrt(1 + w w). Uses F12-F15.
g_rsq:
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
''')
open(os.path.join(HERE, 'twofold_kernel.asm'), 'w').write('\n'.join(o))
print(len(o), 'lines; state', len(ST))
print('state:', ' '.join(ST))
