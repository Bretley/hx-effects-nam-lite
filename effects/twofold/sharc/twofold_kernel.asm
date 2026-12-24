// twofold_kernel.asm - Twofold (an efficient two-channel amp of our own) for the HX Effects SHARC. A port of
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
    BIT CLR MODE1 PEYEN | BDCST9;
// VK 0x4056883b 0x3f85e439 0xc056883b 0xbff2366c 0x00000000 0x3f5a4e2a 0xbf7b04f5 0xbff2366c 0x00000000 0x3f66169c 0x3f824f93 0x3fb26dce 0xbffd8e13 0xbfc8af34 0x3f76dc8d 0x3e89457a 0xbffda332 0xbfc8af34 0x3f7b5173 0x3f297e59 0x3f7eee0f 0x4042e9ca 0xbffddaa8 0xc09585d1 0x3f7cdddf 0x3ff331a9 0xbffddaa8 0xbf91999b 0x3f7bcbee 0x3ed21e4d 0x3f79d82d 0xbf79d82d 0x00000000 0xbf73b05a 0x00000000 0x3f594718 0xbf7f507c 0x3eb9a5ce 0xbfcecd1a 0x3f2dad0a 0x3f41400d 0xbfb5af7e 0x3f2b4b0d 0xbfb5af7e 0x3ed91634 0x3f4d2d8c 0xbf9c922c 0x3eeaf024 0xbf9c922c 0x3e854b3c 0xbf422db3 0x3e45ca2e 0x3d2ec6f7 0x3f43a105 0x3e712057 0x3f800000 0x3f000000 0x5f3759df 0x3fc00000 0xbbbe9b34 0x3727c5ac 0x40000000 0x3f3cba88 0x3ef2ea1f  (read by twofold_kernel.py)
// ST Z00 Z01 Z10 Z11 Z20 Z21 Z50 Z51 Z60 Z61 Z30 Z40 Z31 Z41 Z70 Z100 Z71 Z101 Z80 Z110 Z81 Z111 Z90 Z120 Z91 Z121 S1B0 S2B0 S1B1 S2B1 S1B2 S2B2 S1A0 S2A0 S1A1 S2A1 PB0 PB1 PB2 PA1 VLP CT W1 FA1 ENV GS LX LY SX SY IX IY EH IH H G1 G2 XP0 XP1 VQ VD VO TT OMT CB0 CB1 CA1 GM GC SAG SB0 SB1 IB0 IB1 IA1 KV K5 K6 K7 K8 K9 K10 K11 K13  (read by twofold_kernel.py)
// NSSAVE 13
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
    DM(SSAVE + 0) = S0;
    DM(SSAVE + 1) = S1;
    DM(SSAVE + 2) = S2;
    DM(SSAVE + 3) = S3;
    DM(SSAVE + 4) = S4;
    DM(SSAVE + 5) = S5;
    DM(SSAVE + 6) = S8;
    DM(SSAVE + 7) = S9;
    DM(SSAVE + 8) = S10;
    DM(SSAVE + 9) = S12;
    DM(SSAVE + 10) = S13;
    DM(SSAVE + 11) = ASTATY;
    DM(SSAVE + 12) = I5;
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
    IF NE JUMP c_zero;
    F0 = -0.0058168415;                  // reset(): w1 = K_B, f1 = anti(K_B), gs = 1
    DM(ST_W1, I3) = F0;
    F0 = 1.6917822e-05;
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
    MODIFY(I4, 77);         // (I4 at the knob cache for its test)
    // ---- the knob maths only when a knob changed (or the slot is new): the coefficients are the same otherwise
    // R4 = (KV - 1) | OR of (knob XOR cached knob): zero when nothing changed
    R4 = DM(0, I4);
    R1 = DM(5, I0);
    R4 = R4 - 1, R2 = DM(1, I4);
    R3 = R1 XOR R2, R12 = DM(6, I0);
    R4 = R4 OR R3, R13 = DM(2, I4);
    R14 = R12 XOR R13, R1 = DM(7, I0);
    R4 = R4 OR R14, R2 = DM(3, I4);
    R3 = R1 XOR R2, R12 = DM(8, I0);
    R4 = R4 OR R3, R13 = DM(4, I4);
    R14 = R12 XOR R13, R1 = DM(9, I0);
    R4 = R4 OR R14, R2 = DM(5, I4);
    R3 = R1 XOR R2, R12 = DM(10, I0);
    R4 = R4 OR R3, R13 = DM(6, I4);
    R14 = R12 XOR R13, R1 = DM(11, I0);
    R4 = R4 OR R14, R2 = DM(7, I4);
    R3 = R1 XOR R2, R12 = DM(13, I0);
    R4 = R4 OR R3, R13 = DM(8, I4);
    R14 = R12 XOR R13;
    R4 = R4 OR R14;
    IF NE JUMP k_calc;
    JUMP k_done2 (DB);
    I4 = VK + 32;
    R6 = 16;
k_calc:
    R1 = DM(5, I0);
    DM(ST_K5, I3) = R1;
    R1 = DM(6, I0);
    DM(ST_K6, I3) = R1;
    R1 = DM(7, I0);
    DM(ST_K7, I3) = R1;
    R1 = DM(8, I0);
    DM(ST_K8, I3) = R1;
    R1 = DM(9, I0);
    DM(ST_K9, I3) = R1;
    R1 = DM(10, I0);
    DM(ST_K10, I3) = R1;
    R1 = DM(11, I0);
    DM(ST_K11, I3) = R1;
    R1 = DM(13, I0);
    DM(ST_K13, I3) = R1;
    R1 = 1;
    DM(ST_KV, I3) = R1;

    // ---- S1: g = DB pw(d); A = e^g, sq = e^(g/2) S, p = A + 1, m = A - 1, r = 1 / (p - m c + sq)
    F0 = DM(5, I0);
    CALL g_cl;
    F1 = PASS F0;
    F8 = -5.46736813;
    F5 = F1 * F8;
    F8 = 14.1779156;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = -14.0847778;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = 6.46826267;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = -1.51881695;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = -0.548051715;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = 0.997588694;
    F5 = F8 + F5;
    F8 = 1.76720703;
    F0 = F8 * F5;
    F6 = PASS F0;
    CALL g_exp;
    F7 = PASS F0;
    F8 = 0.5;
    F0 = F8 * F6;
    CALL g_exp;
    F8 = 0.597181201;
    F0 = F0 * F8;
    F5 = PASS F0;
    F8 = 1.0;
    F10 = F7 + F8;
    F11 = F7 - F8;
    F8 = 0.906469703;
    F1 = F11 * F8;
    F9 = F10 * F8;
    F0 = F10 - F1;
    F0 = F0 + F5;
    CALL g_rcp;
    F6 = PASS F0;
    F2 = F10 + F1;
    F2 = F2 + F5;
    F2 = F7 * F2;
    F2 = F2 * F6;
    DM(ST_S1B0, I3) = F2;
    F8 = -2.0;
    F3 = F8 * F7;
    F4 = F11 + F9;
    F3 = F3 * F4;
    F3 = F3 * F6;
    DM(ST_S1B1, I3) = F3;
    F2 = F10 + F1;
    F2 = F2 - F5;
    F2 = F7 * F2;
    F2 = F2 * F6;
    DM(ST_S1B2, I3) = F2;
    F4 = F11 - F9;
    F8 = 2.0;
    F4 = F8 * F4;
    F4 = F4 * F6;
    DM(ST_S1A0, I3) = F4;
    F2 = F10 - F1;
    F2 = F2 - F5;
    F2 = F2 * F6;
    DM(ST_S1A1, I3) = F2;

    // ---- S2: g = DB pw(d); A = e^g, sq = e^(g/2) S, p = A + 1, m = A - 1, r = 1 / (p - m c + sq)
    F0 = DM(6, I0);
    CALL g_cl;
    F1 = PASS F0;
    F8 = -6.1452198;
    F5 = F1 * F8;
    F8 = 15.9570055;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = -15.8627958;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = 7.29454613;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = -1.70246124;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = -0.50942868;
    F5 = F8 + F5;
    F5 = F1 * F5;
    F8 = 0.997277617;
    F5 = F8 + F5;
    F8 = 0.857225597;
    F0 = F8 * F5;
    F6 = PASS F0;
    CALL g_exp;
    F7 = PASS F0;
    F8 = 0.5;
    F0 = F8 * F6;
    CALL g_exp;
    F8 = 0.187769338;
    F0 = F0 * F8;
    F5 = PASS F0;
    F8 = 1.0;
    F10 = F7 + F8;
    F11 = F7 - F8;
    F8 = 0.991146505;
    F1 = F11 * F8;
    F9 = F10 * F8;
    F0 = F10 - F1;
    F0 = F0 + F5;
    CALL g_rcp;
    F6 = PASS F0;
    F2 = F10 + F1;
    F2 = F2 + F5;
    F2 = F7 * F2;
    F2 = F2 * F6;
    DM(ST_S2B0, I3) = F2;
    F8 = -2.0;
    F3 = F8 * F7;
    F4 = F11 + F9;
    F3 = F3 * F4;
    F3 = F3 * F6;
    DM(ST_S2B1, I3) = F3;
    F2 = F10 + F1;
    F2 = F2 - F5;
    F2 = F7 * F2;
    F2 = F2 * F6;
    DM(ST_S2B2, I3) = F2;
    F4 = F11 - F9;
    F8 = 2.0;
    F4 = F8 * F4;
    F4 = F4 * F6;
    DM(ST_S2A0, I3) = F4;
    F2 = F10 - F1;
    F2 = F2 - F5;
    F2 = F2 * F6;
    DM(ST_S2A1, I3) = F2;

    // ---- the channel gains, Tone
    F0 = DM(5, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = 4.29312611;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = 0.0138513865;
    F0 = F0 * F8;
    F8 = 0.998368025;
    F0 = F8 * F0;
    F8 = 0.00163197215;
    F0 = F8 + F0;
    DM(ST_G1, I3) = F0;
    F0 = DM(6, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = 2.73214555;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = 0.0696096644;
    F0 = F0 * F8;
    F8 = 0.997768641;
    F0 = F8 * F0;
    F8 = 0.00223138416;
    F0 = F8 + F0;
    DM(ST_G2, I3) = F0;
    F0 = DM(7, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = -2.40201116;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = -1.09954834;
    F0 = F0 * F8;
    DM(ST_TT, I3) = F0;
    F8 = 1.0;
    F0 = F8 - F0;
    DM(ST_OMT, I3) = F0;

    // ---- Cut: rr = K (1 - taper), kz = KC rr, kp = KC (1 + rr), r = 1 / (1 + kp)
    F0 = DM(8, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = -0.165737301;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = -6.54745007;
    F0 = F0 * F8;
    F8 = 1.0;
    F0 = F8 - F0;
    F8 = 1.96428001;
    F1 = F8 * F0;
    F8 = 25.7405529;
    F2 = F8 * F1;
    F8 = 1.0;
    F3 = F8 + F1;
    F8 = 25.7405529;
    F3 = F8 * F3;
    F8 = 1.0;
    F0 = F8 + F3;
    CALL g_rcp;
    F8 = 1.0;
    F4 = F8 + F2;
    F4 = F4 * F0;
    DM(ST_CB0, I3) = F4;
    F4 = F8 - F2;
    F4 = F4 * F0;
    DM(ST_CB1, I3) = F4;
    F4 = F8 - F3;
    F4 = F4 * F0;
    DM(ST_CA1, I3) = F4;

    // ---- Presence: A = exp(G0 + G1 taper), al = AL A, bl = AL / A, r0 = 1 / (1 + bl)
    F0 = DM(9, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = 2.00182891;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = 0.156186953;
    F0 = F0 * F8;
    F8 = 0.213014841;
    F0 = F8 * F0;
    F8 = -0.147878274;
    F0 = F8 + F0;
    CALL g_exp;
    F5 = PASS F0;
    CALL g_rcp;
    F8 = 3.09438181;
    F6 = F8 * F5;
    F7 = F8 * F0;
    F8 = 1.0;
    F0 = F8 + F7;
    CALL g_rcp;
    F8 = 1.0;
    F1 = F8 + F6;
    F1 = F1 * F0;
    DM(ST_PB0, I3) = F1;
    F8 = -1.66319156;
    F1 = F8 * F0;
    DM(ST_PB1, I3) = F1;
    F8 = 1.0;
    F1 = F8 - F6;
    F1 = F1 * F0;
    DM(ST_PB2, I3) = F1;
    F1 = F8 - F7;
    F1 = F1 * F0;
    DM(ST_PA1, I3) = F1;

    // ---- Master (x 44.3 dB), Ch Vol (x -1 / 44.3 dB), Sag
    F0 = DM(11, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = -0.649612308;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = -2.09313726;
    F0 = F0 * F8;
    F8 = 0.987370431;
    F0 = F8 * F0;
    F8 = 0.0126295537;
    F0 = F8 + F0;
    F8 = 2.15188622;
    F0 = F0 * F8;
    F8 = 178.954193;
    F0 = F0 * F8;
    DM(ST_GM, I3) = F0;
    F0 = DM(10, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = 2.16575766;
    F0 = F8 * F0;
    CALL g_exp;
    F8 = 1.0;
    F0 = F0 - F8;
    F8 = 0.129513413;
    F0 = F0 * F8;
    F8 = 0.999092579;
    F0 = F8 * F0;
    F8 = 0.000907422102;
    F0 = F8 + F0;
    F8 = 3.06815362;
    F0 = F0 * F8;
    F8 = -0.00602224097;
    F0 = F0 * F8;
    DM(ST_GC, I3) = F0;
    F0 = DM(13, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = 33.3771439;
    F0 = F8 * F0;
    DM(ST_SAG, I3) = F0;

    // ---- the bass shelf: at = exp(DLO + (DHI - DLO) d2) T; pre (at+1, at-1) R1; inverse r2 = 1 / (at + 1)
    F0 = DM(6, I0);
    CALL g_cl;
    F0 = PASS F0;
    F8 = -1.040115;
    F0 = F8 * F0;
    F8 = -0.104169831;
    F0 = F8 + F0;
    CALL g_exp;
    F8 = 0.137326613;
    F5 = F0 * F8;
    F8 = 1.0;
    F6 = F5 + F8;
    F10 = F5 - F8;
    F8 = 0.879254878;
    F1 = F6 * F8;
    DM(ST_SB0, I3) = F1;
    F1 = F10 * F8;
    DM(ST_SB1, I3) = F1;
    F0 = PASS F6;
    CALL g_rcp;
    F8 = 1.1373266;
    F1 = F8 * F0;
    DM(ST_IB0, I3) = F1;
    F8 = -0.862673402;
    F1 = F8 * F0;
    DM(ST_IB1, I3) = F1;
    F1 = F10 * F0;
    DM(ST_IA1, I3) = F1;

    // ---- 16 samples; R6 counts, F7 sums the clip output's size (for Sag); F5, F10 hold values across filters
k_done:
    I4 = VK + 32;
    R6 = 16;
k_done2:
    F7 = 0.0;
    F0 = DM(I1, 1);
    DM(ST_XP1, I3) = F0;
s_loop:                                 // (each later sample's two lines above run in the loop branch's delay slots)
    // channel 1
    F4 = DM(-2, I4);
    F12 = F0 * F4, F9 = DM(2, I3);
    F1 = F9 + F12, F5 = DM(-1, I4);
    F8 = F0 * F5, F4 = DM(1, I4);
    F12 = F1 * F4, F13 = DM(3, I3);
    F8 = F8 - F12, F5 = DM(0, I4);
    F9 = F0 * F5, F8 = F8 + F13, F4 = DM(2, I4);
    F12 = F1 * F4, DM(2, I3) = F8;
    F9 = F9 - F12, F4 = DM(3, I4);
    F12 = F1 * F4, DM(3, I3) = F9;
    F9 = DM(4, I3);
    F2 = F9 + F12, F5 = DM(4, I4);
    F8 = F1 * F5, F4 = DM(6, I4);
    F12 = F2 * F4, F13 = DM(5, I3);
    F8 = F8 - F12, F5 = DM(5, I4);
    F9 = F1 * F5, F8 = F8 + F13, F4 = DM(7, I4);
    F12 = F2 * F4, DM(4, I3) = F8;
    F9 = F9 - F12, F4 = DM(8, I4);
    F12 = F2 * F4, DM(5, I3) = F9;
    F9 = DM(6, I3);
    F3 = F9 + F12, F5 = DM(9, I4);
    F8 = F2 * F5, F4 = DM(11, I4);
    F12 = F3 * F4, F13 = DM(7, I3);
    F8 = F8 - F12, F5 = DM(10, I4);
    F9 = F2 * F5, F8 = F8 + F13, F4 = DM(12, I4);
    F12 = F3 * F4, DM(6, I3) = F8;
    F9 = F9 - F12;
    DM(7, I3) = F9;
    F0 = PASS F3;
    // SIMD: channel 1's bright shelf on PEx, channel 2's on PEy (x), each times its gain
    BIT SET MODE1 PEYEN;
    DM(ST_XP0, I3) = F0;                // (still one PE: PEYEN takes an instruction)
    F0 = DM(ST_XP0, I3);
    F4 = DM(28, I3);
    F12 = F0 * F4, F9 = DM(12, I3);
    F1 = F9 + F12, F5 = DM(30, I3);
    F8 = F0 * F5, F4 = DM(-14, I5);
    F12 = F1 * F4, F13 = DM(14, I3);
    F8 = F8 - F12, F5 = DM(-16, I5);
    F9 = F0 * F5, F8 = F8 + F13, F4 = DM(-12, I5);
    F12 = F1 * F4, DM(12, I3) = F8;
    F9 = F9 - F12;
    DM(14, I3) = F9;
    F0 = PASS F1;
    F8 = DM(ST_G1, I3);
    F0 = F0 * F8;
    DM(ST_XP0, I3) = F0;
    BIT CLR MODE1 PEYEN;
    F10 = DM(ST_XP1, I3);               // (still SIMD: S10 takes the next word)
    F0 = F0 + F10;
    // Tone: tt x + (1 - tt) notch(x)
    // Cut (first order)
    // clip: u = y gm gs + B (F2), f = anti(u) (F5), first-order ADAA
    // the bass shelf: w = sb0 u + sb1 sx - A1 sy
    // supply sag: x ih (the ceiling's inverse)
    // the soft stage: lo = B0 u + B1 lx + P ly; u = (u - lo) + lo / sqrt(1 + (lo IT)^2)
    F11 = PASS F0, F4 = DM(13, I4);
    F12 = F0 * F4, F9 = DM(8, I3);
    F2 = F9 + F12, F5 = DM(14, I4);
    F8 = F0 * F5, F4 = DM(16, I4);
    F12 = F2 * F4, F13 = DM(9, I3);
    F8 = F8 - F12, F5 = DM(15, I4);
    F9 = F0 * F5, F8 = F8 + F13, F4 = DM(17, I4);
    F12 = F2 * F4, DM(8, I3) = F8;
    F9 = F9 - F12, F8 = DM(17, I5);
    F0 = PASS F2, DM(9, I3) = F9;
    F0 = F8 * F0, F8 = DM(16, I5);
    F1 = F8 * F11, F8 = DM(18, I5);
    F0 = F1 + F0, F9 = DM(-5, I5);
    F1 = F8 * F0, F8 = DM(19, I5);
    F1 = F1 + F9, F9 = DM(2, I5);
    F2 = F8 * F0, F8 = DM(20, I5);
    F3 = F8 * F1, F8 = DM(21, I5);
    F2 = F2 - F3, F13 = DM(23, I4);
    F0 = F1 * F8, DM(-5, I5) = F2;
    F8 = DM(-1, I5);
    F0 = F0 * F8, F8 = DM(24, I5);
    F3 = F8 * F0, F8 = DM(25, I5);
    F4 = F8 * F9, F8 = DM(18, I4);
    F3 = F3 + F4, F9 = DM(3, I5);
    F4 = F8 * F9, DM(2, I5) = F0;
    F3 = F3 - F4, F8 = DM(7, I5);
    F0 = PASS F3, DM(3, I5) = F3;
    F0 = F0 * F8, F8 = DM(19, I4);
    F2 = PASS F0, F9 = DM(0, I5);
    F3 = F8 * F2, F8 = DM(20, I4);
    F4 = F8 * F9, F8 = DM(21, I4);
    F3 = F3 + F4, F9 = DM(1, I5);
    F4 = F8 * F9, DM(0, I5) = F2;
    F3 = F3 + F4, F8 = DM(22, I4);
    F0 = F3 * F8, DM(1, I5) = F3;
    R15 = DM(25, I4);
    F12 = F0 * F0, F8 = DM(27, I4);
    F12 = F13 + F12, F13 = DM(24, I4);
    F13 = F13 * F12, F9 = DM(-4, I5);
    F10 = DM(-3, I5);
    R14 = LSHIFT R12 BY -1;
    R14 = R15 - R14, F15 = DM(26, I4);
    F12 = DM(23, I4);
    F0 = F14 * F14;
    F0 = F13 * F0;
    F0 = F15 - F0;
    F14 = F14 * F0;
    ;
    F0 = F14 * F14;
    F0 = F13 * F0;
    F0 = F15 - F0;
    F14 = F14 * F0;
    F0 = PASS F14;
    F4 = F2 - F3;
    F0 = F3 * F0;
    F0 = F4 + F0;
    F2 = F0 + F8, F8 = DM(24, I4);
    F4 = ABS F2, DM(-4, I5) = F2;
    F5 = F8 * F2;
    F5 = F5 * F2;
    F13 = F4 - F8, F8 = DM(28, I4);
    COMP(F4, F12);
    IF GT F5 = PASS F13;
    F0 = F2 - F9, DM(-3, I5) = F5;
    F4 = ABS F0;
    COMP(F4, F8);
    IF LE JUMP s_mid;                   // (rare: s_mid is out of the loop, after the exit)
    F11 = F5 - F10, F14 = DM(29, I4);
    F12 = RECIPS F0;
    F13 = F12 * F0;
    F14 = F14 - F13;
    F12 = F12 * F14;
    F13 = F13 * F14, F14 = DM(29, I4);
    F14 = F14 - F13;
    F12 = F12 * F14;
    F13 = F13 * F14, F14 = DM(29, I4);
    F14 = F14 - F13;
    F0 = F12 * F14;
    F0 = F11 * F0;
s_clipped:
    // the ceiling: x h
    // the shelf's inverse: w = ib0 y + ib1 ix - ia1 iy
    // Presence
    F8 = DM(27, I4);
    F0 = F0 - F8, F8 = DM(8, I5);
    F1 = ABS F0, F9 = DM(4, I5);
    F7 = F7 + F1, F4 = DM(-10, I5);
    F0 = F0 * F8, F8 = DM(26, I5);
    F1 = F8 * F0, F8 = DM(27, I5);
    F2 = F8 * F9, F8 = DM(28, I5);
    F1 = F1 + F2, F9 = DM(5, I5);
    F2 = F8 * F9, DM(4, I5) = F0;
    F1 = F1 - F2, F9 = DM(10, I3);
    F0 = PASS F1, DM(5, I5) = F1;
    F12 = F0 * F4, F5 = DM(-9, I5);
    F8 = F0 * F5, F3 = F9 + F12, F4 = DM(-9, I5);
    F12 = F3 * F4, F13 = DM(11, I3);
    F8 = F8 - F12, F5 = DM(-8, I5);
    F9 = F0 * F5, F8 = F8 + F13, F4 = DM(-7, I5);
    F12 = F3 * F4, DM(10, I3) = F8;
    F9 = F9 - F12;
    DM(11, I3) = F9;
    F0 = PASS F3;
    // SIMD: the voicing's first half (biquads 0-2) on this sample on PEx, its second half (3-5) on PEy on the
    // first half's output a sample ago (VD); then VD = this sample's, and VO the output
    BIT SET MODE1 PEYEN;
    DM(ST_VQ, I3) = F0;                 // (still one PE)
    F0 = DM(ST_VQ, I3);
    F4 = DM(-32, I4);
    F12 = F0 * F4, F9 = DM(16, I3);
    F1 = F9 + F12, F5 = DM(-30, I4);
    F8 = F0 * F5, F4 = DM(-26, I4);
    F12 = F1 * F4, F13 = DM(18, I3);
    F8 = F8 - F12, F5 = DM(-28, I4);
    F9 = F0 * F5, F8 = F8 + F13, F4 = DM(-24, I4);
    F12 = F1 * F4, DM(16, I3) = F8;
    F9 = F9 - F12, F4 = DM(-22, I4);
    F12 = F1 * F4, DM(18, I3) = F9;
    F9 = DM(20, I3);
    F2 = F9 + F12, F5 = DM(-20, I4);
    F8 = F1 * F5, F4 = DM(-16, I4);
    F12 = F2 * F4, F13 = DM(22, I3);
    F8 = F8 - F12, F5 = DM(-18, I4);
    F9 = F1 * F5, F8 = F8 + F13, F4 = DM(-14, I4);
    F12 = F2 * F4, DM(20, I3) = F8;
    F9 = F9 - F12, F4 = DM(-12, I4);
    F12 = F2 * F4, DM(22, I3) = F9;
    F9 = DM(24, I3);
    F3 = F9 + F12, F5 = DM(-10, I4);
    F8 = F2 * F5, F4 = DM(-6, I4);
    F12 = F3 * F4, F13 = DM(26, I3);
    F8 = F8 - F12, F5 = DM(-8, I4);
    F9 = F2 * F5, F8 = F8 + F13, F4 = DM(-4, I4);
    F12 = F3 * F4, DM(24, I3) = F8;
    F9 = F9 - F12;
    DM(26, I3) = F9;
    F0 = PASS F3;
    DM(ST_VD, I3) = F0;
    BIT CLR MODE1 PEYEN;
    F0 = DM(ST_VO, I3);                 // (still SIMD: S0 takes the next word)
    // its lowpass (first order), x gc; the count's test with nothing computed right before; a delayed branch
    F8 = DM(30, I4);
    F1 = F8 * F0, F9 = DM(-6, I5);
    F1 = F1 + F9, F8 = DM(30, I4);
    F9 = F8 * F0, F8 = DM(31, I4);
    F12 = F8 * F1, F4 = DM(22, I5);
    F1 = F1 * F4, F9 = F9 - F12;
    DM(-6, I5) = F9;
    R6 = R6 - 1;
    DM(I2, 1) = F1;
    IF NE JUMP s_loop (DB);
    F0 = DM(I1, 1);                     // (the next sample's first two lines; after the last, harmless: I1 comes back
    DM(ST_XP1, I3) = F0;                //  from SAVE and XP1 is scratch)

    // ---- once per 16 samples: a = acc / 16; supply sag: eh += (a > eh ? HA : HR) (a - eh); ih = 1 + DH eh
    F8 = 0.0625;
    F12 = F7 * F8;
    F1 = DM(ST_EH, I3);
    F0 = F12 - F1;
    F8 = 0.0446830615;
    F9 = 0.000217662935;
    COMP(F12, F1);
    IF GT F8 = PASS F9;
    F0 = F8 * F0;
    F1 = F1 + F0;
    DM(ST_EH, I3) = F1;
    F8 = 0.581749856;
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
    F8 = 0.00200000009;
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


k_pass:                                 // no slot free: pass the input through
    R6 = 16;
k_pw:
    R7 = DM(I1, 1);
    DM(I2, 1) = R7;
    R6 = R6 - 1;
    IF NE JUMP k_pw;

k_exit:
    S0 = DM(SSAVE + 0);
    S1 = DM(SSAVE + 1);
    S2 = DM(SSAVE + 2);
    S3 = DM(SSAVE + 3);
    S4 = DM(SSAVE + 4);
    S5 = DM(SSAVE + 5);
    S8 = DM(SSAVE + 6);
    S9 = DM(SSAVE + 7);
    S10 = DM(SSAVE + 8);
    S12 = DM(SSAVE + 9);
    S13 = DM(SSAVE + 10);
    ASTATY = DM(SSAVE + 11);
    I5 = DM(SSAVE + 12);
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

