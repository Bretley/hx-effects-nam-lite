"""gen_kernel.py - generate friedegg_kernel.asm from friedegg.c's constants (run after changing the C; then check).
Its STATE list must match friedegg_kernel.py's."""
import os
import re

import numpy as np

F = np.float32
HERE = os.path.dirname(os.path.abspath(__file__))
s = open(os.path.join(HERE, '..', 'friedegg_consts.h')).read() + open(os.path.join(HERE, '..', 'friedegg.c')).read()


def arr(name): return [F(float(v.strip().rstrip('f'))) for v in re.search(r'%s\[\d*\] = \{([^}]*)\}' % name, s).group(1).split(',')]
def mac(name): return F(float(re.search(r'#define %s +\(?([-\d.e+]+)f' % name, s).group(1)))


def imm(v):
    v = F(v)
    t = f'{v:.9g}'
    if '.' not in t and 'e' not in t:
        t += '.0'
    return t


PRE = arr('K_PRE_B'), arr('K_PRE_A')
MID = arr('K_MID_B'), arr('K_MID_A')
VOI = [(arr(f'K_V{k}_B'), arr(f'K_V{k}_A')) for k in range(5)]
POLY = {n: arr('K_T_' + n) for n in ('B1', 'B2', 'B3', 'A1', 'A2', 'A3')}
M = {n: mac('K_' + n) for n in '''B1 B2 DRV0 DRVS DRVA DRVR OUT CHV_A CHV_B CHV_K MST_A MST_B MST_K PRS_K PRS_R PPK_C PPK_AL
     PRS_LO_S PRS_LO_P PRS_LO_G PRS_HI_S PRS_HI_P PRS_HI_G LS_K LS_R MLS SAG_HI_S SAG_HI_G SAG_LO_S SAG_LO_G
     TAP_M RA_M TAP_L RA_L ENV EPS'''.split()}
assert mac('K_TAP_T') == 0                      # treble is linear (as the C)
C_PR = F(M['PRS_R'] * F(M['PRS_K'] - F(1)))
C_LS = F(M['LS_R'] * F(M['LS_K'] - F(1)))
C_M2C = F(F(-2) * M['PPK_C'])
FA1_0 = F(F(F(0.5) * M['B2']) * M['B2'])         # anti2(K_B2), |K_B2| <= 1
assert abs(M['B2']) <= 1
LB0_0 = F(F(F(1) + M['LS_K']) * M['LS_R'])
LB1_0 = F(F(F(1) - M['LS_K']) * M['LS_R'])

ST = ('PR1 PR2 U1 Q1 C1 M1 M2 W1 FA1 V01 V02 V11 V12 V21 V22 V31 V32 V41 V42 T1 T2 T3 PS PK1 PK2 LS LB0 LB1 LG ENV '
      'CB0 CB1 CB2 CB3 CA1 CA2 CA3 GD SB0 SB1 KB0 KB1 KB2 KA2 GC MLS SGS SGG').split()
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


e('''// friedegg_kernel.asm - Fried Egg (an efficient high-gain amp of our own) for the HX Effects SHARC. A port of
// effects/friedegg/friedegg.c, generated from its constants; friedegg_kernel.py checks it bit for bit against
// that reference in ssim (with the unit's RECIPS) and puts the .equ block and the data at "EQUS".
//
// Conventions as the other kernels (effects/README.md): once per 16-sample block, I0 = the instance's DM block,
// I1 = 16 inputs, I2 = 16 outputs; R0-R15, I1-I4 and MODE1 come back unchanged; L1-L4 left 0; no hardware loops;
// DM(3, I0) never touched; only P_SLOT (12) written; state in one of NSLOTS claimed slots (I3).
// Knob words: DM(5) Drive, DM(6) Bass, DM(7) Mid, DM(8) Treble, DM(9) Presence, DM(10) Ch Vol, DM(11) Master,
//             DM(13) Sag (all 0..1).

.equ PEYEN,    0x200000
.equ BDCST9,   0x400000

// EQUS

.section pm 0x0c4ef8

FRIEDEGG_ENTRY:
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
e(f'''    F1 = {imm(M['B1'])};                 // reset(): u1, q1 = sqrt(1 + u1^2), c1 = (u1 + u1) / (q1 + q1)
    DM(ST_U1, I3) = F1;
    F0 = PASS F1;
    CALL g_sq1;
    DM(ST_Q1, I3) = F0;
    F0 = F0 + F0;
    CALL g_rcp;
    F2 = F1 + F1;
    F0 = F2 * F0;
    DM(ST_C1, I3) = F0;
    F0 = {imm(M['B2'])};                 // w1, f1 = anti2(w1); a flat low shelf, lg = 1
    DM(ST_W1, I3) = F0;
    F0 = {imm(FA1_0)};
    DM(ST_FA1, I3) = F0;
    F0 = {imm(LB0_0)};
    DM(ST_LB0, I3) = F0;
    F0 = {imm(LB1_0)};
    DM(ST_LB1, I3) = F0;
    F0 = 1.0;
    DM(ST_LG, I3) = F0;
c_have:
    DM(S_LAST, I3) = R9;

    // ---- the tone stack: t (F9), m (F10), l (F11); then mm lm tm tl (F12..F15)
    F0 = DM(8, I0);
    CALL g_cl;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F9 = MIN(F0, F8);
    F0 = DM(7, I0);
    CALL g_cl;
    F8 = {imm(M['TAP_M'])};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = {imm(M['RA_M'])};
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F10 = MIN(F0, F8);
    F0 = DM(6, I0);
    CALL g_cl;
    F8 = {imm(M['TAP_L'])};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = {imm(M['RA_L'])};
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F11 = MIN(F0, F8);
    F12 = F10 * F10;
    F13 = F11 * F10;
    F14 = F9 * F10;
    F15 = F9 * F11;''')
poly('B1', 1); poly('B2', 2); poly('B3', 3); poly('A1', 4); poly('A2', 5); poly('A3', 6)
e('''    F0 = 1.0;                           // ra = 1 / (1 + a1 + a2 + a3) -> F7
    F0 = F0 + F4;
    F0 = F0 + F5;
    F0 = F0 + F6;
    CALL g_rcp;
    F7 = PASS F0;
    F8 = F1 + F2;                       // B0 = (b1 + b2 + b3) ra
    F8 = F8 + F3;
    F8 = F8 * F7;
    DM(ST_CB0, I3) = F8;
    F8 = F1 - F2;                       // B1 = (b1 - b2 - 3 b3) ra
    F9 = 3.0;
    F10 = F9 * F3;
    F8 = F8 - F10;
    F8 = F8 * F7;
    DM(ST_CB1, I3) = F8;
    F8 = -F1;                           // B2 = (-b1 - b2 + 3 b3) ra
    F8 = F8 - F2;
    F8 = F8 + F10;
    F8 = F8 * F7;
    DM(ST_CB2, I3) = F8;
    F8 = -F1;                           // B3 = (-b1 + b2 - b3) ra
    F8 = F8 + F2;
    F8 = F8 - F3;
    F8 = F8 * F7;
    DM(ST_CB3, I3) = F8;
    F11 = F9 * F6;                      // 3 a3
    F8 = F9 + F4;                       // A1 = (3 + a1 - a2 - 3 a3) ra
    F8 = F8 - F5;
    F8 = F8 - F11;
    F8 = F8 * F7;
    DM(ST_CA1, I3) = F8;
    F8 = F9 - F4;                       // A2 = (3 - a1 - a2 + 3 a3) ra
    F8 = F8 - F5;
    F8 = F8 + F11;
    F8 = F8 * F7;
    DM(ST_CA2, I3) = F8;
    F8 = 1.0;                           // A3 = (1 - a1 + a2 - a3) ra
    F8 = F8 - F4;
    F8 = F8 + F5;
    F8 = F8 - F6;
    F8 = F8 * F7;
    DM(ST_CA3, I3) = F8;''')
e(f'''
    // ---- Drive: gd = exp(d0 + ds taper(v))
    F0 = DM(5, I0);
    CALL g_cl;
    F8 = {imm(M['DRVA'])};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = {imm(M['DRVR'])};
    F0 = F0 * F8;
    F8 = {imm(M['DRVS'])};
    F0 = F8 * F0;
    F8 = {imm(M['DRV0'])};
    F0 = F8 + F0;
    CALL g_exp;
    DM(ST_GD, I3) = F0;

    // ---- Presence: from the default each way; shelf ps (F9), peak pp (F10), level pg (F11)
    F0 = DM(9, I0);
    CALL g_cl;
    F8 = {imm(0.58)};
    COMP(F0, F8);
    IF GE JUMP p_hi;
    F0 = F8 - F0;
    F8 = {imm(1.72413793)};
    F0 = F0 * F8;
    F8 = {imm(M['PRS_LO_S'])};
    F9 = F8 * F0;
    F8 = {imm(M['PRS_LO_P'])};
    F10 = F8 * F0;
    F8 = {imm(M['PRS_LO_G'])};
    F11 = F8 * F0;
    JUMP p_set;
p_hi:
    F0 = F0 - F8;
    F8 = {imm(2.38095238)};
    F0 = F0 * F8;
    F8 = {imm(M['PRS_HI_S'])};
    F9 = F8 * F0;
    F8 = {imm(M['PRS_HI_P'])};
    F10 = F8 * F0;
    F8 = {imm(M['PRS_HI_G'])};
    F11 = F8 * F0;
p_set:
    F0 = PASS F9;                       // shelf: g = exp(ps); sb0 = (1 + g K) R, sb1 = (1 - g K) R
    CALL g_exp;
    F8 = {imm(M['PRS_K'])};
    F0 = F0 * F8;
    F9 = {imm(M['PRS_R'])};
    F8 = 1.0;
    F1 = F8 + F0;
    F1 = F1 * F9;
    DM(ST_SB0, I3) = F1;
    F1 = F8 - F0;
    F1 = F1 * F9;
    DM(ST_SB1, I3) = F1;
    F0 = PASS F10;                      // peak: A = exp(pp), al = AL A, bl = AL / A, r0 = 1 / (1 + bl)
    CALL g_exp;
    F5 = PASS F0;
    CALL g_rcp;
    F8 = {imm(M['PPK_AL'])};
    F6 = F8 * F5;
    F7 = F8 * F0;
    F8 = 1.0;
    F0 = F8 + F7;
    CALL g_rcp;
    F8 = 1.0;
    F1 = F8 + F6;
    F1 = F1 * F0;
    DM(ST_KB0, I3) = F1;
    F8 = {imm(C_M2C)};
    F1 = F8 * F0;
    DM(ST_KB1, I3) = F1;
    F8 = 1.0;
    F1 = F8 - F6;
    F1 = F1 * F0;
    DM(ST_KB2, I3) = F1;
    F1 = F8 - F7;
    F1 = F1 * F0;
    DM(ST_KA2, I3) = F1;

    // ---- gc = exp(out + pg + chv_a + chv_b (1 - exp(chv_k v)) + mst_a + mst_b (1 - exp(mst_k m)))
    F0 = DM(10, I0);
    CALL g_cl;
    F8 = {imm(M['CHV_K'])};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F8 - F0;
    F8 = {imm(M['CHV_B'])};
    F5 = F8 * F0;
    F0 = DM(11, I0);
    CALL g_cl;
    F7 = PASS F0;
    F8 = {imm(M['MST_K'])};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F8 - F0;
    F8 = {imm(M['MST_B'])};
    F6 = F8 * F0;
    F0 = {imm(M['OUT'])};
    F0 = F0 + F11;
    F8 = {imm(M['CHV_A'])};
    F0 = F0 + F8;
    F0 = F0 + F5;
    F8 = {imm(M['MST_A'])};
    F0 = F0 + F8;
    F0 = F0 + F6;
    CALL g_exp;
    DM(ST_GC, I3) = F0;
    F8 = {imm(0.52)};                   // Master's shelf above 0.52 (F7 = m)
    F0 = F7 - F8;
    F1 = {imm(M['MLS'])};
    F1 = F1 * F0;
    F9 = 0.0;
    COMP(F7, F8);
    IF LE F1 = PASS F9;
    DM(ST_MLS, I3) = F1;
    F0 = DM(13, I0);                    // Sag: shelf sgs and level sgg per unit of envelope
    CALL g_cl;
    F8 = 0.5;
    COMP(F0, F8);
    IF LE JUMP g_lo;
    F0 = F0 - F8;
    F8 = {imm(M['SAG_HI_S'])};
    F1 = F8 * F0;
    F8 = {imm(M['SAG_HI_G'])};
    F2 = F8 * F0;
    JUMP g_set;
g_lo:
    F0 = F8 - F0;
    F8 = {imm(M['SAG_LO_S'])};
    F1 = F8 * F0;
    F8 = {imm(M['SAG_LO_G'])};
    F2 = F8 * F0;
g_set:
    DM(ST_SGS, I3) = F1;
    DM(ST_SGG, I3) = F2;

    // ---- 16 samples; R6 counts, R7 counts the samples clip 2 clipped (F6, F7 are not used in the loop)
    R6 = 16;
    R7 = 0;
s_loop:
    F0 = DM(I1, 1);''')


def bq(b, a, s1, s2):      # y = b0 x + s1; s1 = (b1 x - a0 y) + s2; s2 = b2 x - a1 y   (x F0 -> y F0)
    e(f'    F8 = {imm(b[0])};'); e('    F1 = F8 * F0;'); e(f'    F9 = DM(ST_{s1}, I3);'); e('    F1 = F1 + F9;')
    e(f'    F8 = {imm(b[1])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[0])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    F9 = DM(ST_{s2}, I3);'); e('    F2 = F2 + F9;'); e(f'    DM(ST_{s1}, I3) = F2;')
    e(f'    F8 = {imm(b[2])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[1])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    DM(ST_{s2}, I3) = F2;'); e('    F0 = PASS F1;')


e('    // pre filter and gain'); bq(*PRE, 'PR1', 'PR2')
e(f'''    // clip 1: u (F2), q = sqrt(1 + u^2) (F3); y = (u + u1) / (q + q1) - c1
    F8 = {imm(M['B1'])};
    F2 = F0 + F8;
    F0 = PASS F2;
    CALL g_sq1;
    F3 = PASS F0;
    F9 = DM(ST_U1, I3);
    F10 = DM(ST_Q1, I3);
    DM(ST_U1, I3) = F2;
    DM(ST_Q1, I3) = F3;
    F0 = F3 + F10;
    CALL g_rcp;
    F4 = F2 + F9;
    F0 = F4 * F0;
    F8 = DM(ST_C1, I3);
    F0 = F0 - F8;
    F8 = DM(ST_GD, I3);
    F0 = F0 * F8;''')
e('    // interstage'); bq(*MID, 'M1', 'M2')
e(f'''    // clip 2: u (F2), f = anti2(u) (F5), first-order ADAA
    F8 = {imm(M['B2'])};
    F2 = F0 + F8;
    F4 = ABS F2;
    F8 = 0.5;
    F5 = F8 * F2;
    F5 = F5 * F2;
    F12 = 1.0;
    F13 = F4 - F8;
    COMP(F4, F12);
    IF GT F5 = PASS F13;
    IF GT R7 = R7 + 1;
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
    F8 = {imm(M['B2'])};
    F0 = F0 - F8;''')
for k, (b, a) in enumerate(VOI):
    e(f'    // voicing {k}'); bq(b, a, f'V{k}1', f'V{k}2')
e(f'''    // tone stack (TDF II, third order)
    F8 = DM(ST_CB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_T1, I3);
    F1 = F1 + F9;
    F8 = DM(ST_CB1, I3);
    F2 = F8 * F0;
    F8 = DM(ST_CA1, I3);
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_T2, I3);
    F2 = F2 + F9;
    DM(ST_T1, I3) = F2;
    F8 = DM(ST_CB2, I3);
    F2 = F8 * F0;
    F8 = DM(ST_CA2, I3);
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_T3, I3);
    F2 = F2 + F9;
    DM(ST_T2, I3) = F2;
    F8 = DM(ST_CB3, I3);
    F2 = F8 * F0;
    F8 = DM(ST_CA3, I3);
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_T3, I3) = F2;
    // presence shelf: y = sb0 x + ps; ps = sb1 x + c y
    F8 = DM(ST_SB0, I3);
    F0 = F8 * F1;
    F9 = DM(ST_PS, I3);
    F0 = F0 + F9;
    F8 = DM(ST_SB1, I3);
    F2 = F8 * F1;
    F8 = {imm(C_PR)};
    F3 = F8 * F0;
    F2 = F2 + F3;
    DM(ST_PS, I3) = F2;
    // presence peak (TDF II; a1 = b1)
    F8 = DM(ST_KB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_PK1, I3);
    F1 = F1 + F9;
    F8 = DM(ST_KB1, I3);
    F2 = F8 * F0;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_PK2, I3);
    F2 = F2 + F9;
    DM(ST_PK1, I3) = F2;
    F8 = DM(ST_KB2, I3);
    F2 = F8 * F0;
    F8 = DM(ST_KA2, I3);
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_PK2, I3) = F2;
    // x gc x lg, then the low shelf: y = lb0 x + ls; ls = lb1 x + c y
    F8 = DM(ST_GC, I3);
    F0 = F1 * F8;
    F8 = DM(ST_LG, I3);
    F0 = F0 * F8;
    F8 = DM(ST_LB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_LS, I3);
    F1 = F1 + F9;
    F8 = DM(ST_LB1, I3);
    F2 = F8 * F0;
    F8 = {imm(C_LS)};
    F3 = F8 * F1;
    F2 = F2 + F3;
    DM(ST_LS, I3) = F2;
    DM(I2, 1) = F1;
    R6 = R6 - 1;
    IF NE JUMP s_loop;

    // ---- the envelope; the low shelf and level for the next call
    F0 = FLOAT R7;
    F8 = 0.0625;
    F0 = F0 * F8;
    F1 = DM(ST_ENV, I3);
    F0 = F0 - F1;
    F8 = {imm(M['ENV'])};
    F0 = F8 * F0;
    F1 = F1 + F0;
    DM(ST_ENV, I3) = F1;
    F8 = 2.0;
    F0 = F1 * F8;
    F8 = 1.0;
    F9 = MIN(F0, F8);
    F8 = DM(ST_SGS, I3);
    F0 = F8 * F9;
    F8 = DM(ST_MLS, I3);
    F0 = F8 + F0;
    CALL g_exp;
    F8 = {imm(M['LS_K'])};
    F10 = {imm(M['LS_R'])};
    F1 = F0 + F8;
    F1 = F1 * F10;
    DM(ST_LB0, I3) = F1;
    F1 = F0 - F8;
    F1 = F1 * F10;
    DM(ST_LB1, I3) = F1;
    F8 = DM(ST_SGG, I3);
    F0 = F8 * F9;
    CALL g_exp;
    DM(ST_LG, I3) = F0;
    JUMP k_exit;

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
''')
open(os.path.join(HERE, 'friedegg_kernel.asm'), 'w').write('\n'.join(o))
print(len(o), 'lines; state', len(ST))
print('state:', ' '.join(ST))
