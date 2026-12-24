// cleanface_kernel.asm - Cleanface (an efficient clean amp of our own) for the HX Effects SHARC. A port of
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
    BIT CLR MODE1 PEYEN | BDCST9;
    DM(SAVE + 1) = R0;
    DM(SAVE + 2) = R1;
    DM(SAVE + 3) = R2;
    DM(SAVE + 4) = R3;
    DM(SAVE + 5) = R4;
    DM(SAVE + 6) = R5;
    DM(SAVE + 7) = R6;
    DM(SAVE + 8) = R7;
    DM(SAVE + 9) = R8;
    DM(SAVE + 10) = R9;
    DM(SAVE + 11) = R10;
    DM(SAVE + 12) = R11;
    DM(SAVE + 13) = R12;
    DM(SAVE + 14) = R13;
    DM(SAVE + 15) = R14;
    DM(SAVE + 16) = R15;
    DM(SAVE + 17) = I4;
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
    IF NE JUMP c_zero;
    F0 = 0.0405958928;                 // reset(): u1 = the offset, f1 = its antiderivative, a flat sag shelf
    DM(ST_U1, I3) = F0;
    F1 = 0.5;
    F1 = F1 * F0;
    F1 = F1 * F0;
    DM(ST_F1, I3) = F1;
    F0 = 1.0;
    DM(ST_SB0, I3) = F0;
    F0 = -0.760383248;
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
    F8 = 1.19436359;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = 0.434507519;
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F10 = MIN(F0, F8);
    F0 = DM(6, I0);
    CALL g_cl;
    F8 = 3.54423928;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = 0.0297500845;
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F11 = MIN(F0, F8);
    F12 = F10 * F10;
    F13 = F11 * F10;
    F14 = F9 * F10;
    F15 = F9 * F11;
    F1 = 51.9649277;
    F8 = 0.766235769;
    F8 = F8 * F9;
    F1 = F1 + F8;
    F8 = 31.3552132;
    F8 = F8 * F10;
    F1 = F1 + F8;
    F8 = 2577.18994;
    F8 = F8 * F11;
    F1 = F1 + F8;
    F2 = 427.313629;
    F8 = 6004.65088;
    F8 = F8 * F9;
    F2 = F2 + F8;
    F8 = 1653.39697;
    F8 = F8 * F10;
    F2 = F2 + F8;
    F8 = 21192.5312;
    F8 = F8 * F11;
    F2 = F2 + F8;
    F8 = -1629.37146;
    F8 = F8 * F12;
    F2 = F2 + F8;
    F8 = 80808.3359;
    F8 = F8 * F13;
    F2 = F2 + F8;
    F3 = 0.0;
    F8 = 117382.195;
    F8 = F8 * F9;
    F3 = F3 + F8;
    F8 = 8823.02344;
    F8 = F8 * F10;
    F3 = F3 + F8;
    F8 = -8823.02344;
    F8 = F8 * F12;
    F3 = F3 + F8;
    F8 = 437576.031;
    F8 = F8 * F13;
    F3 = F3 + F8;
    F8 = -117382.195;
    F8 = F8 * F14;
    F3 = F3 + F8;
    F8 = 5821545.5;
    F8 = F8 * F15;
    F3 = F3 + F8;
    F4 = 7889.28955;
    F8 = 31.3552132;
    F8 = F8 * F10;
    F4 = F4 + F8;
    F8 = 2577.18994;
    F8 = F8 * F11;
    F4 = F4 + F8;
    F5 = 159625.281;
    F8 = -151539.922;
    F8 = F8 * F10;
    F5 = F5 + F8;
    F8 = 7618783.0;
    F8 = F8 * F11;
    F5 = F5 + F8;
    F8 = -1629.37146;
    F8 = F8 * F12;
    F5 = F5 + F8;
    F8 = 80808.3359;
    F8 = F8 * F13;
    F5 = F5 + F8;
    F6 = 117382.195;
    F8 = -108559.172;
    F8 = F8 * F10;
    F6 = F6 + F8;
    F8 = 5821545.5;
    F8 = F8 * F11;
    F6 = F6 + F8;
    F8 = -8823.02344;
    F8 = F8 * F12;
    F6 = F6 + F8;
    F8 = 437576.031;
    F8 = F8 * F13;
    F6 = F6 + F8;
    F0 = 1.0;                           // ra = 1 / (1 + a1 + a2 + a3) -> F7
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
    DM(ST_CA3, I3) = F8;

    // ---- the gains and shelves
    F0 = DM(5, I0);                     // Drive: exp(d0 + v (d1 + v d2))
    CALL g_cl;
    F1 = PASS F0;
    F8 = -2.39622402;
    F0 = F1 * F8;
    F8 = 7.22015524;
    F0 = F8 + F0;
    F0 = F1 * F0;
    F8 = -2.23350525;
    F0 = F8 + F0;
    CALL g_exp;
    DM(ST_GD, I3) = F0;
    F0 = DM(9, I0);                     // Presence: g = exp(11 dB x v), pb0 = (1 + g K) R, pb1 = (1 - g K) R
    CALL g_cl;
    F8 = 1.26642179;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 3.90745616;
    F0 = F0 * F8;
    F9 = 0.203771561;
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
    F8 = 4.375;
    F0 = F8 * F0;
    CALL g_exp;
    F1 = PASS F0;
    F0 = DM(10, I0);                    // gc = G ((v v) K_CHV) x master
    CALL g_cl;
    F0 = F0 * F0;
    F8 = 1.38408303;
    F0 = F0 * F8;
    F8 = 59.3124008;
    F0 = F8 * F0;
    F0 = F0 * F1;
    DM(ST_GC, I3) = F0;
    F0 = DM(13, I0);                    // Sag: sd = (-4.4 dB) (v - 0.5)
    CALL g_cl;
    F8 = 0.5;
    F0 = F0 - F8;
    F8 = -0.50656873;
    F0 = F8 * F0;
    DM(ST_SD, I3) = F0;

    // ---- 16 samples; R6 counts, R7 counts the samples clipped (F6, F7 are not used in the loop)
    R6 = 16;
    R7 = 0;
s_loop:
    F0 = DM(I1, 1);
    F8 = DM(ST_GD, I3);
    F0 = F0 * F8;
    // 20 Hz highpass
    F8 = 0.998692691;
    F1 = F8 * F0;
    F9 = DM(ST_HPX, I3);
    F1 = F1 + F9;
    F8 = -0.998692691;
    F2 = F8 * F0;
    F8 = -0.997385442;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_HPX, I3) = F2;
    F0 = PASS F1;
    // tone stack (TDF II, third order)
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
    F0 = PASS F1;
    // voicing peak and lowpass
    F8 = 1.02068794;
    F1 = F8 * F0;
    F9 = DM(ST_PK1, I3);
    F1 = F1 + F9;
    F8 = -1.83144581;
    F2 = F8 * F0;
    F8 = -1.83144581;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_PK2, I3);
    F2 = F2 + F9;
    DM(ST_PK1, I3) = F2;
    F8 = 0.81951344;
    F2 = F8 * F0;
    F8 = 0.840201378;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_PK2, I3) = F2;
    F0 = PASS F1;
    F8 = 0.32031247;
    F1 = F8 * F0;
    F9 = DM(ST_LP1, I3);
    F1 = F1 + F9;
    F8 = 0.64062494;
    F2 = F8 * F0;
    F8 = 0.6365363;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_LP2, I3);
    F2 = F2 + F9;
    DM(ST_LP1, I3) = F2;
    F8 = 0.32031247;
    F2 = F8 * F0;
    F8 = -0.355286419;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_LP2, I3) = F2;
    F0 = PASS F1;
    // presence: y = pb0 x + pr; pr = pb1 x + c y
    F8 = DM(ST_PB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_PR, I3);
    F1 = F1 + F9;
    F8 = DM(ST_PB1, I3);
    F2 = F8 * F0;
    F8 = 0.592456877;
    F3 = F8 * F1;
    F2 = F2 + F3;
    DM(ST_PR, I3) = F2;
    F8 = DM(ST_GC, I3);
    F0 = F1 * F8;
    // pre-emphasis
    F8 = 2.29695606;
    F1 = F8 * F0;
    F9 = DM(ST_IT, I3);
    F1 = F1 + F9;
    F8 = -1.78906536;
    F2 = F8 * F0;
    F8 = -0.492109329;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_IT, I3) = F2;
    F0 = PASS F1;
    // the clip: u (F2), f = anti(u) (F5), first-order ADAA
    F8 = 0.0405958928;
    F2 = F0 + F8;
    F4 = ABS F2;
    F8 = 0.5;
    F5 = F8 * F2;
    F5 = F5 * F2;
    F12 = 0.360852391;
    F13 = F12 * F4;
    F8 = 0.0651072264;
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
    F8 = 9.99999975e-06;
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
    F8 = 0.360852391;
    F0 = MIN(F0, F8);
    F8 = -F8;
    F0 = MAX(F0, F8);
s_clipped:
    F8 = 0.0405958928;
    F0 = F0 - F8;
    // de-emphasis
    F8 = 0.435358793;
    F1 = F8 * F0;
    F9 = DM(ST_TL, I3);
    F1 = F1 + F9;
    F8 = -0.214244112;
    F2 = F8 * F0;
    F8 = -0.778885305;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_TL, I3) = F2;
    F0 = PASS F1;
    // sag shelf: y = sb0 x + sg; sg = sb1 x + c y
    F8 = DM(ST_SB0, I3);
    F1 = F8 * F0;
    F9 = DM(ST_SG, I3);
    F1 = F1 + F9;
    F8 = DM(ST_SB1, I3);
    F2 = F8 * F0;
    F8 = 0.760383248;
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
    F8 = 0.0327839479;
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
    F8 = 7.34666157;
    F9 = 0.119808383;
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

k_exit:
    R0 = DM(SAVE + 1);
    R1 = DM(SAVE + 2);
    R2 = DM(SAVE + 3);
    R3 = DM(SAVE + 4);
    R4 = DM(SAVE + 5);
    R5 = DM(SAVE + 6);
    R6 = DM(SAVE + 7);
    R7 = DM(SAVE + 8);
    R8 = DM(SAVE + 9);
    R9 = DM(SAVE + 10);
    R10 = DM(SAVE + 11);
    R11 = DM(SAVE + 12);
    R12 = DM(SAVE + 13);
    R13 = DM(SAVE + 14);
    R14 = DM(SAVE + 15);
    R15 = DM(SAVE + 16);
    I4 = DM(SAVE + 17);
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
