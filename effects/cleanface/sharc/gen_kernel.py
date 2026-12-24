"""gen_kernel.py - generate cleanface_kernel.asm from cleanface.c's constants (run after changing the C; then check).
Its STATE list must match cleanface_kernel.py's."""
import re, numpy as np
F=np.float32
import os
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, '..', 'cleanface.c')
s=open(SRC).read()
def arr(name): return [F(float(v.strip().rstrip('f'))) for v in re.search(r'%s\[\d*\] = \{([^}]*)\}'%name,s).group(1).split(',')]
def mac(name): return F(float(re.search(r'#define %s +\(?([-\d.e+]+)f'%name,s).group(1)))
def imm(v):
    v=F(v); t=f'{v:.9g}'
    if '.' not in t and 'e' not in t: t+='.0'
    return t
HPB,HPA=arr('K_HP_B'),arr('K_HP_A'); PKB,PKA=arr('K_PK_B'),arr('K_PK_A'); LPB,LPA=arr('K_LP_B'),arr('K_LP_A')
TB,TA=arr('K_TILT_B'),arr('K_TILT_A'); IB,IA=arr('K_ITILT_B'),arr('K_ITILT_A')
POLY={n:arr('K_'+n) for n in ('B1','B2','B3','A1','A2','A3')}
G=mac('K_GAIN'); TM,TL=mac('K_TAP_M'),mac('K_TAP_L'); RM,RL=mac('K_RA_M'),mac('K_RA_L')
PK_,PR_,PDB=mac('K_PRES_K'),mac('K_PRES_R'),mac('K_PRES_DB'); SK,SR_=mac('K_SAG_K'),mac('K_SAG_R')
CL,AS=mac('K_CLIP'),mac('K_ASYM'); D0,D1,D2=mac('K_DRV0'),mac('K_DRV1'),mac('K_DRV2'); L1020=mac('K_LN10_20')
MS,CHV,SDB,ENV,EPS=mac('K_MASTER'),mac('K_CHV'),mac('K_SAG_DB'),mac('K_ENV'),mac('K_EPS')
C_PDB=F(PDB*L1020); C_SDB=F(SDB*L1020); C_OFF=F(AS*CL); C_H=F(F(F(0.5)*CL)*CL); C_PR=F(PR_*F(PK_-F(1))); C_SG=F(SR_*F(SK-F(1)))
ST=['HPX','T1','T2','T3','PK1','PK2','LP1','LP2','PR','IT','U1','F1','TL','SG','SB0','SB1','ENV',
    'CB0','CB1','CB2','CB3','CA1','CA2','CA3','PB0','PB1','GC','GD','SD']
o=[]
e=o.append
def poly(name,dst):     # dst = k0 + k1 t + k2 m + k3 l + k4 mm + k5 lm + k6 tm + k7 tl, zero terms skipped (exact)
    k=POLY[name]; regs=[None,'F9','F10','F11','F12','F13','F14','F15']   # t m l mm lm tm tl
    e(f'    F{dst} = {imm(k[0])};')
    for i in range(1,8):
        if k[i]==0: continue
        e(f'    F8 = {imm(k[i])};'); e(f'    F8 = F8 * {regs[i]};'); e(f'    F{dst} = F{dst} + F8;')
e(f'''// cleanface_kernel.asm - Cleanface (an efficient clean amp of our own) for the HX Effects SHARC. A port of
// effects/cleanface/cleanface.c, generated from its constants; cleanface_kernel.py checks it bit for bit against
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

CLEANFACE_ENTRY:
    DM(SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;''')
for i in range(16): e(f'    DM(SAVE + {i+1}) = R{i};')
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
e(f'''    F0 = {imm(C_OFF)};                 // reset(): u1 = the offset, f1 = its antiderivative, a flat sag shelf
    DM(ST_U1, I3) = F0;
    F1 = 0.5;
    F1 = F1 * F0;
    F1 = F1 * F0;
    DM(ST_F1, I3) = F1;
    F0 = {imm(F(F(1)+SK)*SR_)};
    DM(ST_SB0, I3) = F0;
    F0 = {imm(F(F(1)-SK)*SR_)};
    DM(ST_SB1, I3) = F0;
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
    F8 = {imm(TM)};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = {imm(RM)};
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F10 = MIN(F0, F8);
    F0 = DM(6, I0);
    CALL g_cl;
    F8 = {imm(TL)};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = {imm(RL)};
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F11 = MIN(F0, F8);
    F12 = F10 * F10;
    F13 = F11 * F10;
    F14 = F9 * F10;
    F15 = F9 * F11;''')
poly('B1',1); poly('B2',2); poly('B3',3); poly('A1',4); poly('A2',5); poly('A3',6)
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
    // ---- the gains and shelves
    F0 = DM(5, I0);                     // Drive: exp(d0 + v (d1 + v d2))
    CALL g_cl;
    F1 = PASS F0;
    F8 = {imm(D2)};
    F0 = F1 * F8;
    F8 = {imm(D1)};
    F0 = F8 + F0;
    F0 = F1 * F0;
    F8 = {imm(D0)};
    F0 = F8 + F0;
    CALL g_exp;
    DM(ST_GD, I3) = F0;
    F0 = DM(9, I0);                     // Presence: g = exp(11 dB x v), pb0 = (1 + g K) R, pb1 = (1 - g K) R
    CALL g_cl;
    F8 = {imm(C_PDB)};
    F0 = F8 * F0;
    CALL g_exp;
    F8 = {imm(PK_)};
    F0 = F0 * F8;
    F9 = {imm(PR_)};
    F8 = 1.0;
    F1 = F8 + F0;
    F1 = F1 * F9;
    DM(ST_PB0, I3) = F1;
    F1 = F8 - F0;
    F1 = F1 * F9;
    DM(ST_PB1, I3) = F1;
    F0 = DM(11, I0);                    // Master: exp(K (m - 1)) -> F1
    CALL g_cl;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = {imm(MS)};
    F0 = F8 * F0;
    CALL g_exp;
    F1 = PASS F0;
    F0 = DM(10, I0);                    // gc = G ((v v) K_CHV) x master
    CALL g_cl;
    F0 = F0 * F0;
    F8 = {imm(CHV)};
    F0 = F0 * F8;
    F8 = {imm(G)};
    F0 = F8 * F0;
    F0 = F0 * F1;
    DM(ST_GC, I3) = F0;
    F0 = DM(13, I0);                    // Sag: sd = (-4.4 dB) (v - 0.5)
    CALL g_cl;
    F8 = 0.5;
    F0 = F0 - F8;
    F8 = {imm(C_SDB)};
    F0 = F8 * F0;
    DM(ST_SD, I3) = F0;

    // ---- 16 samples; R6 counts, R7 counts the samples clipped (F6, F7 are not used in the loop)
    R6 = 16;
    R7 = 0;
s_loop:
    F0 = DM(I1, 1);
    F8 = DM(ST_GD, I3);
    F0 = F0 * F8;''')
def fo(b,a,st):         # y = b0 x + s; s = b1 x - a0 y  (x F0 -> y F0)
    e(f'    F8 = {imm(b[0])};'); e('    F1 = F8 * F0;'); e(f'    F9 = DM(ST_{st}, I3);'); e('    F1 = F1 + F9;')
    e(f'    F8 = {imm(b[1])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[0])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    DM(ST_{st}, I3) = F2;'); e('    F0 = PASS F1;')
def bq(b,a,s1,s2):      # y = b0 x + s1; s1 = (b1 x - a0 y) + s2; s2 = b2 x - a1 y
    e(f'    F8 = {imm(b[0])};'); e('    F1 = F8 * F0;'); e(f'    F9 = DM(ST_{s1}, I3);'); e('    F1 = F1 + F9;')
    e(f'    F8 = {imm(b[1])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[0])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    F9 = DM(ST_{s2}, I3);'); e('    F2 = F2 + F9;'); e(f'    DM(ST_{s1}, I3) = F2;')
    e(f'    F8 = {imm(b[2])};'); e('    F2 = F8 * F0;'); e(f'    F8 = {imm(a[1])};'); e('    F3 = F8 * F1;')
    e('    F2 = F2 - F3;'); e(f'    DM(ST_{s2}, I3) = F2;'); e('    F0 = PASS F1;')
e('    // 20 Hz highpass'); fo(HPB,HPA,'HPX')
e('''    // tone stack (TDF II, third order)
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
    F0 = PASS F1;''')
e('    // voicing peak and lowpass'); bq(PKB,PKA,'PK1','PK2'); bq(LPB,LPA,'LP1','LP2')
e(f'''    // presence: y = pb0 x + pr; pr = pb1 x + c y
    F8 = DM(ST_PB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_PR, I3);
    F1 = F1 + F9;
    F8 = DM(ST_PB1, I3);
    F2 = F8 * F0;
    F8 = {imm(C_PR)};
    F3 = F8 * F1;
    F2 = F2 + F3;
    DM(ST_PR, I3) = F2;
    F8 = DM(ST_GC, I3);
    F0 = F1 * F8;''')
e('    // pre-emphasis'); fo(IB,IA,'IT')
e(f'''    // the clip: u (F2), f = anti(u) (F5), first-order ADAA
    F8 = {imm(C_OFF)};
    F2 = F0 + F8;
    F4 = ABS F2;
    F8 = 0.5;
    F5 = F8 * F2;
    F5 = F5 * F2;
    F12 = {imm(CL)};
    F13 = F12 * F4;
    F8 = {imm(C_H)};
    F13 = F13 - F8;
    COMP(F4, F12);
    IF GT F5 = PASS F13;
    IF GT R7 = R7 + 1;
    F9 = DM(ST_U1, I3);
    F10 = DM(ST_F1, I3);
    DM(ST_U1, I3) = F2;
    DM(ST_F1, I3) = F5;
    F3 = F2 - F9;
    F4 = ABS F3;
    F8 = {imm(EPS)};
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
    F8 = {imm(CL)};
    F0 = MIN(F0, F8);
    F8 = -F8;
    F0 = MAX(F0, F8);
s_clipped:
    F8 = {imm(C_OFF)};
    F0 = F0 - F8;''')
e('    // de-emphasis'); fo(TB,TA,'TL')
e(f'''    // sag shelf: y = sb0 x + sg; sg = sb1 x + c y
    F8 = DM(ST_SB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_SG, I3);
    F1 = F1 + F9;
    F8 = DM(ST_SB1, I3);
    F2 = F8 * F0;
    F8 = {imm(C_SG)};
    F3 = F8 * F1;
    F2 = F2 + F3;
    DM(ST_SG, I3) = F2;
    DM(I2, 1) = F1;
    R6 = R6 - 1;
    IF NE JUMP s_loop;

    // ---- the envelope, and the sag shelf for the next call
    F0 = FLOAT R7;
    F8 = 0.0625;
    F0 = F0 * F8;
    F1 = DM(ST_ENV, I3);
    F0 = F0 - F1;
    F8 = {imm(ENV)};
    F0 = F8 * F0;
    F1 = F1 + F0;
    DM(ST_ENV, I3) = F1;
    F8 = 2.0;
    F0 = F1 * F8;
    F8 = 1.0;
    F0 = MIN(F0, F8);
    F8 = DM(ST_SD, I3);
    F0 = F8 * F0;
    CALL g_exp;
    F8 = {imm(SK)};
    F9 = {imm(SR_)};
    F1 = F0 + F8;
    F1 = F1 * F9;
    DM(ST_SB0, I3) = F1;
    F1 = F0 - F8;
    F1 = F1 * F9;
    DM(ST_SB1, I3) = F1;
    JUMP k_exit;

k_pass:                                 // no slot free: pass the input through
    R6 = 16;
k_pw:
    R7 = DM(I1, 1);
    DM(I2, 1) = R7;
    R6 = R6 - 1;
    IF NE JUMP k_pw;

k_exit:''')
for i in range(16): e(f'    R{i} = DM(SAVE + {i+1});')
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
''')
open(os.path.join(HERE, 'cleanface_kernel.asm'), 'w').write('\n'.join(o))
print(len(o),'lines; state',len(ST))
print('state:', ' '.join(ST))
