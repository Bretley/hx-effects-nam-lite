// friedegg_kernel.asm - Fried Egg (an efficient high-gain amp of our own) for the HX Effects SHARC. A port of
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
    F1 = 0.275000006;                 // reset(): u1, q1 = sqrt(1 + u1^2), c1 = (u1 + u1) / (q1 + q1)
    DM(ST_U1, I3) = F1;
    F0 = PASS F1;
    CALL g_sq1;
    DM(ST_Q1, I3) = F0;
    F0 = F0 + F0;
    CALL g_rcp;
    F2 = F1 + F1;
    F0 = F2 * F0;
    DM(ST_C1, I3) = F0;
    F0 = 0.360937506;                 // w1, f1 = anti2(w1); a flat low shelf, lg = 1
    DM(ST_W1, I3) = F0;
    F0 = 0.0651379451;
    DM(ST_FA1, I3) = F0;
    F0 = 1.0;
    DM(ST_LB0, I3) = F0;
    F0 = -0.831691206;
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
    F8 = -0.396488845;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = -3.05509377;
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F10 = MIN(F0, F8);
    F0 = DM(6, I0);
    CALL g_cl;
    F8 = 8.0;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = 0.000335575198;
    F0 = F0 * F8;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F11 = MIN(F0, F8);
    F12 = F10 * F10;
    F13 = F11 * F10;
    F14 = F9 * F10;
    F15 = F9 * F11;
    F1 = 76.4945984;
    F8 = 10.4893179;
    F8 = F8 * F9;
    F1 = F1 + F8;
    F8 = 50.1321449;
    F8 = F8 * F10;
    F1 = F1 + F8;
    F8 = 18252.4629;
    F8 = F8 * F11;
    F1 = F1 + F8;
    F2 = 1078.1355;
    F8 = 2039.23254;
    F8 = F8 * F9;
    F2 = F2 + F8;
    F8 = 4360.69043;
    F8 = F8 * F10;
    F2 = F2 + F8;
    F8 = 257255.141;
    F8 = F8 * F11;
    F2 = F2 + F8;
    F8 = -3834.83813;
    F8 = F8 * F12;
    F2 = F2 + F8;
    F8 = 915035.125;
    F8 = F8 * F13;
    F2 = F2 + F8;
    F3 = 0.0;
    F8 = 61272.332;
    F8 = F8 * F9;
    F3 = F3 + F8;
    F8 = 48194.6289;
    F8 = F8 * F10;
    F3 = F3 + F8;
    F8 = -48194.6289;
    F8 = F8 * F12;
    F3 = F3 + F8;
    F8 = 11499776.0;
    F8 = F8 * F13;
    F3 = F3 + F8;
    F8 = -61272.332;
    F8 = F8 * F14;
    F3 = F3 + F8;
    F8 = 14620261.0;
    F8 = F8 * F15;
    F3 = F3 + F8;
    F4 = 281.394318;
    F8 = 50.1321449;
    F8 = F8 * F10;
    F4 = F4 + F8;
    F8 = 18252.4629;
    F8 = F8 * F11;
    F4 = F4 + F8;
    F5 = 8958.77148;
    F8 = -1480.71277;
    F8 = F8 * F10;
    F5 = F5 + F8;
    F8 = 1651079.0;
    F8 = F8 * F11;
    F5 = F5 + F8;
    F8 = -3834.83813;
    F8 = F8 * F12;
    F5 = F5 + F8;
    F8 = 915035.125;
    F8 = F8 * F13;
    F5 = F5 + F8;
    F6 = 61272.332;
    F8 = -13077.7031;
    F8 = F8 * F10;
    F6 = F6 + F8;
    F8 = 14620261.0;
    F8 = F8 * F11;
    F6 = F6 + F8;
    F8 = -48194.6289;
    F8 = F8 * F12;
    F6 = F6 + F8;
    F8 = 11499776.0;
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

    // ---- Drive: gd = exp(d0 + ds taper(v))
    F0 = DM(5, I0);
    CALL g_cl;
    F8 = -3.0;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = -1.0523957;
    F0 = F0 * F8;
    F8 = 5.2815547;
    F0 = F8 * F0;
    F8 = -0.618819773;
    F0 = F8 + F0;
    CALL g_exp;
    DM(ST_GD, I3) = F0;

    // ---- Presence: from the default each way; shelf ps (F9), peak pp (F10), level pg (F11)
    F0 = DM(9, I0);
    CALL g_cl;
    F8 = 0.579999983;
    COMP(F0, F8);
    IF GE JUMP p_hi;
    F0 = F8 - F0;
    F8 = 1.7241379;
    F0 = F0 * F8;
    F8 = -0.575646281;
    F9 = F8 * F0;
    F8 = 0.0863469392;
    F10 = F8 * F0;
    F8 = -0.0878718793;
    F11 = F8 * F0;
    JUMP p_set;
p_hi:
    F0 = F0 - F8;
    F8 = 2.38095236;
    F0 = F0 * F8;
    F8 = 0.518081665;
    F9 = F8 * F0;
    F8 = 0.23025851;
    F10 = F8 * F0;
    F8 = -0.241062343;
    F11 = F8 * F0;
p_set:
    F0 = PASS F9;                       // shelf: g = exp(ps); sb0 = (1 + g K) R, sb1 = (1 - g K) R
    CALL g_exp;
    F8 = 5.467206;
    F0 = F0 * F8;
    F9 = 0.15462628;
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
    F8 = 0.0342986956;
    F6 = F8 * F5;
    F7 = F8 * F0;
    F8 = 1.0;
    F0 = F8 + F7;
    CALL g_rcp;
    F8 = 1.0;
    F1 = F8 + F6;
    F1 = F1 * F0;
    DM(ST_KB0, I3) = F1;
    F8 = -1.99882329;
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
    F8 = -2.17286754;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F8 - F0;
    F8 = 7.87320232;
    F5 = F8 * F0;
    F0 = DM(11, I0);
    CALL g_cl;
    F7 = PASS F0;
    F8 = -5.91935158;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F8 - F0;
    F8 = 3.45163918;
    F6 = F8 * F0;
    F0 = -0.745159447;
    F0 = F0 + F11;
    F8 = -6.63144493;
    F0 = F0 + F8;
    F0 = F0 + F5;
    F8 = -3.29269671;
    F0 = F0 + F8;
    F0 = F0 + F6;
    CALL g_exp;
    DM(ST_GC, I3) = F0;
    F8 = 0.519999981;                   // Master's shelf above 0.52 (F7 = m)
    F0 = F7 - F8;
    F1 = 1.00738096;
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
    F8 = -0.460517019;
    F1 = F8 * F0;
    F8 = -0.322361916;
    F2 = F8 * F0;
    JUMP g_set;
g_lo:
    F0 = F8 - F0;
    F8 = 0.184206814;
    F1 = F8 * F0;
    F8 = 0.0460517034;
    F2 = F8 * F0;
g_set:
    DM(ST_SGS, I3) = F1;
    DM(ST_SGG, I3) = F2;

    // ---- 16 samples; R6 counts, R7 counts the samples clip 2 clipped (F6, F7 are not used in the loop)
    R6 = 16;
    R7 = 0;
s_loop:
    F0 = DM(I1, 1);
    // pre filter and gain
    F8 = 45.0025063;
    F1 = F8 * F0;
    F9 = DM(ST_PR1, I3);
    F1 = F1 + F9;
    F8 = -85.8810654;
    F2 = F8 * F0;
    F8 = -1.61531949;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_PR2, I3);
    F2 = F2 + F9;
    DM(ST_PR1, I3) = F2;
    F8 = 40.8785591;
    F2 = F8 * F0;
    F8 = 0.631737649;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_PR2, I3) = F2;
    F0 = PASS F1;
    // clip 1: u (F2), q = sqrt(1 + u^2) (F3); y = (u + u1) / (q + q1) - c1
    F8 = 0.275000006;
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
    F0 = F0 * F8;
    // interstage
    F8 = 0.337317437;
    F1 = F8 * F0;
    F9 = DM(ST_M1, I3);
    F1 = F1 + F9;
    F8 = 0.0;
    F2 = F8 * F0;
    F8 = -1.31292713;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_M2, I3);
    F2 = F2 + F9;
    DM(ST_M1, I3) = F2;
    F8 = -0.337317437;
    F2 = F8 * F0;
    F8 = 0.319223613;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_M2, I3) = F2;
    F0 = PASS F1;
    // clip 2: u (F2), f = anti2(u) (F5), first-order ADAA
    F8 = 0.360937506;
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
    F8 = 1.0;
    F0 = MIN(F0, F8);
    F8 = -F8;
    F0 = MAX(F0, F8);
s_clipped:
    F8 = 0.360937506;
    F0 = F0 - F8;
    // voicing 0
    F8 = 0.99594152;
    F1 = F8 * F0;
    F9 = DM(ST_V01, I3);
    F1 = F1 + F9;
    F8 = -1.99188304;
    F2 = F8 * F0;
    F8 = -1.99184;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_V02, I3);
    F2 = F2 + F9;
    DM(ST_V01, I3) = F2;
    F8 = 0.99594152;
    F2 = F8 * F0;
    F8 = 0.991926134;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_V02, I3) = F2;
    F0 = PASS F1;
    // voicing 1
    F8 = 0.497309059;
    F1 = F8 * F0;
    F9 = DM(ST_V11, I3);
    F1 = F1 + F9;
    F8 = -0.673032939;
    F2 = F8 * F0;
    F8 = -0.673032939;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_V12, I3);
    F2 = F2 + F9;
    DM(ST_V11, I3) = F2;
    F8 = 0.187714815;
    F2 = F8 * F0;
    F8 = -0.314976126;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_V12, I3) = F2;
    F0 = PASS F1;
    // voicing 2
    F8 = 1.14445138;
    F1 = F8 * F0;
    F9 = DM(ST_V21, I3);
    F1 = F1 + F9;
    F8 = -1.68378448;
    F2 = F8 * F0;
    F8 = -1.68378448;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_V22, I3);
    F2 = F2 + F9;
    DM(ST_V21, I3) = F2;
    F8 = 0.569413066;
    F2 = F8 * F0;
    F8 = 0.713864446;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_V22, I3) = F2;
    F0 = PASS F1;
    // voicing 3
    F8 = 0.871306539;
    F1 = F8 * F0;
    F9 = DM(ST_V31, I3);
    F1 = F1 + F9;
    F8 = -0.777491152;
    F2 = F8 * F0;
    F8 = -0.997281253;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_V32, I3);
    F2 = F2 + F9;
    DM(ST_V31, I3) = F2;
    F8 = 0.487888962;
    F2 = F8 * F0;
    F8 = 0.578985572;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_V32, I3) = F2;
    F0 = PASS F1;
    // voicing 4
    F8 = 0.755012333;
    F1 = F8 * F0;
    F9 = DM(ST_V41, I3);
    F1 = F1 + F9;
    F8 = 1.51002467;
    F2 = F8 * F0;
    F8 = 1.34889376;
    F3 = F8 * F1;
    F2 = F2 - F3;
    F9 = DM(ST_V42, I3);
    F2 = F2 + F9;
    DM(ST_V41, I3) = F2;
    F8 = 0.755012333;
    F2 = F8 * F0;
    F8 = 0.671155691;
    F3 = F8 * F1;
    F2 = F2 - F3;
    DM(ST_V42, I3) = F2;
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
    // presence shelf: y = sb0 x + ps; ps = sb1 x + c y
    F8 = DM(ST_SB0, I3);
    F0 = F8 * F1;
    F9 = DM(ST_PS, I3);
    F0 = F0 + F9;
    F8 = DM(ST_SB1, I3);
    F2 = F8 * F1;
    F8 = 0.69074744;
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
    F8 = 0.831691206;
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
    F8 = 0.0327839479;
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
    F8 = 10.8829212;
    F10 = 0.0841543898;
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
