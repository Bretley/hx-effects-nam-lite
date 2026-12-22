// bassguy_kernel.asm - Bass Guy (an electric bass step sequencer) for the HX Effects SHARC. A port of
// effects/bassguy/bassguy.c; bassguy_kernel.py checks it bit for bit against that reference in ssim and puts the
// .equ block, constants and tables at "EQUS".
//
// Conventions as the other kernels (effects/README.md): once per 16-sample block, I0 = the instance's DM block,
// I1 = 16 inputs, I2 = 16 outputs, I3 = the host's call-list entry; R0-R15, I1-I4 and MODE1 come back unchanged;
// L1-L4 left 0; no hardware loops; DM(3, I0) never touched; only P_SLOT (12) written; state in one of NSLOTS claimed
// slots. T_PV (this call's patch, BG_NSET integers) and T_PF (the same as the floats the control update uses) are
// scratch in its data, rewritten every call.
//
// Once its slot is found, I3 points QB words into it, so that the 63 words the samples use (the state, and this
// call's coefficients, kept in the slot too) are in reach of a compute's parallel move (Q_* = slot word - QB).
//
// The string (BG_LINE words) is in the block's own SDRAM, which its graph member asks for: DM(2, I3) is the
// instance struct, whose words 6 and 7 give the block (the host probe's finding, HANDOVER 2026-11-27). A block of
// any other size, or none, passes the input through. A slot claimed (a new instance, or a block re-created) clears
// the line.
//
// Knob words: DM(5) Time s/beat, DM(6) Pattern (int 0..19), DM(7) Tone 0..1, DM(8) Drive 0..1, DM(9) Pluck 0..1,
//             DM(10) Humanise 0..1, DM(11) Transpose (int 0..20: -10..+10), DM(13) Level 0..1, DM(14) Patch (0..3).
//
// The note bank is read where it is, in User IR slot USER_SLOT of the IR store (IR_FLAG, USER_TOP: sample j at
// USER_TOP - j; bassguy.h has the format), as Synth Guy's; the built-in patches and every table are read from DDR2
// (T_BGT: inside Blob 0 on the unit). A slot that is not a valid bank passes the input through, as the reference.
//
// A call is the reference's control update (the clock, at most one step, a pluck, the string's length and loss, the
// amp's coefficients) and then 16 samples (the string, its stiffness, the pluck, the pickup, the amp, the tone stack).

.equ PEYEN,    0x200000
.equ BDCST9,   0x400000

// EQUS

.section pm 0x0c4ef8

BASSGUY_ENTRY:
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

    // ---- the block's SDRAM (the instance struct's words 6, 7): BG_LINE words (R1 its start), or the input passes
    R8 = DM(2, I3);
    I4 = R8;
    R1 = DM(6, I4);
    R9 = DM(7, I4);
    R9 = R9 - R1;
    R10 = BG_LINE;
    COMP(R9, R10);
    IF NE JUMP k_pass;

    // ---- this instance's slot (I3), as Click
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
c_claim:                                // the first slot free, or idle for STALE calls
    R11 = 1;
    R14 = NSLOTS;
    I4 = T_SLOTBASE;
c_free:
    R12 = DM(I4, 1);
    I3 = R12;
    R13 = DM(S_OWNER, I3);
    R13 = PASS R13, R12 = DM(S_LAST, I3);
    IF EQ JUMP c_take;
    R13 = R9 - R12;
    R15 = STALE;
    COMP(R13, R15);
    IF GT JUMP c_take;
    R11 = R11 + 1;
    R14 = R14 - 1;
    IF NE JUMP c_free;
    JUMP k_pass;
c_take:                                 // reset(): the state from T_INIT (DDR2); a silent string (the block's SDRAM
    DM(P_SLOT, I0) = R11;               // starts with anything in it)
    DM(S_OWNER, I3) = R10;
    I4 = MODIFY(I3, 2);
    I1 = T_BGT + T_INIT;
    R14 = NSTATE;
c_init:
    R13 = DM(I1, 1);
    R14 = R14 - 1, DM(I4, 1) = R13;
    IF NE JUMP c_init;
    I4 = R1;
    R13 = R13 - R13;
    R14 = BG_LINE / 4;
c_clr:
    DM(I4, 1) = R13;
    DM(I4, 1) = R13;
    DM(I4, 1) = R13;
    R14 = R14 - 1, DM(I4, 1) = R13;
    IF NE JUMP c_clr;
c_have:
    DM(S_LAST, I3) = R9;
    I3 = MODIFY(I3, QB);
    DM(Q_LINE, I3) = R1;

    // ---- Time 0.1..4 s -> BPM x 100 (click_bpm100) x 64: the clock's gain for a block (R0)
    F0 = DM(5, I0);
    R8 = K_TMIN;
    F0 = MAX(F0, F8);
    F8 = 4.0;
    F0 = MIN(F0, F8);
    F8 = 384000.0;
    F0 = F0 * F8;
    F8 = 0.5;
    F0 = F0 + F8;
    R9 = TRUNC F0;                      // p, eighth-samples
    R10 = LSHIFT R9 BY -1;              // (NUM + p/2) / p, unsigned shift-and-subtract (as Drum Chapel)
    R8 = BPM100_NUM;
    R8 = R8 + R10;
    R10 = LSHIFT R8 BY -16;
    R8 = LSHIFT R8 BY 16;
    R0 = 0;
    R11 = 16;
k_div:
    R10 = LSHIFT R10 BY 1;
    R12 = LSHIFT R8 BY -31;
    R10 = R10 OR R12;
    R8 = LSHIFT R8 BY 1;
    R0 = LSHIFT R0 BY 1;
    COMPU(R10, R9);
    IF LT JUMP k_divn;
    R10 = R10 - R9;
    R0 = R0 + 1;
k_divn:
    R11 = R11 - 1;
    IF NE JUMP k_div;
    R0 = LSHIFT R0 BY 6;

    // ---- Pattern 0..19 (R14) -> the slot's pattern: R7 its directory value (0: nothing plays), R11 its index
    R14 = DM(6, I0);
    R8 = 0;
    R14 = MAX(R14, R8);
    R8 = 19;
    R14 = MIN(R14, R8);
    CALL u_dir;
    R7 = PASS R7;
    IF EQ JUMP k_pass;

    // ---- the patch: the pattern's own (slot samples), or built-in Patch - 1 (DDR2), each clamped to 0..its maximum
    //      -> T_PV (from I1 = T_PF), and as the float the control update uses, (value + bias) x scale -> T_PF;
    //      maximum, bias and scale from T_SBM (I2)
    R12 = DM(14, I0);
    R8 = 0;
    R12 = MAX(R12, R8);
    R8 = 3;
    R12 = MIN(R12, R8);
    R15 = BG_NSET;
    R15 = R15 * R11 (UUI);
    R10 = USER_TOP - BG_PATCH0;
    R15 = R10 - R15;                    // the pattern's first patch sample, in the IR store (then down)
    R14 = BG_NSET;
    R14 = R14 * R12 (UUI);
    R10 = T_BGT + T_BUILT - BG_NSET;
    R14 = R14 + R10;                    // the built-in patch's first setting
    I1 = T_PF;
    I2 = T_BGT + T_SBM;
    R13 = 0;
pv_loop:
    R12 = PASS R12;
    IF EQ JUMP pv_user;
    R8 = R14 + R13;
    I4 = R8;
    R8 = DM(0, I4);                     // (DDR2)
    JUMP pv_clamp;
pv_user:
    R8 = R15 - R13;
    I4 = R8;
    F8 = DM(0, I4);                     // (DDR2) its sample
    CALL g_uval;
pv_clamp:
    R9 = 0;
    R8 = MAX(R8, R9), R9 = DM(I2, 1);   // (DDR2) its maximum
    R8 = MIN(R8, R9), F9 = DM(I2, 1);   // its bias
    F10 = FLOAT R8, DM(PVB, I1) = R8;
    F10 = F10 + F9, F9 = DM(I2, 1);     // its scale
    F10 = F10 * F9;
    R13 = R13 + 1, DM(I1, 1) = F10;
    R9 = BG_NSET;
    COMP(R13, R9);
    IF LT JUMP pv_loop;

    // ---- the knobs a note needs: Transpose - 10, Tone, Pluck; the humanise amount h (pattern's x Humanise x 2, <= 1)
    R8 = DM(11, I0);
    R9 = 10;
    R8 = R8 - R9;
    R8 = CLIP R8 BY R9;
    DM(Q_TR, I3) = R8;
    F15 = DM(7, I0);
    CALL g_cl;
    DM(Q_TONE, I3) = F15;
    F15 = DM(9, I0);
    CALL g_cl;
    DM(Q_PLK, I3) = F15;
    F15 = DM(10, I0);
    CALL g_cl;
    F8 = DM(T_PF + PV_HUMAN);
    F8 = F8 * F15;
    F8 = F8 + F8;
    F9 = 1.0;
    F8 = MIN(F8, F9);
    DM(Q_H, I3) = F8;

    // ---- the clock: the step due (fire), a pluck due (humanise's wait), a release due, then a block on
    R8 = DM(Q_PEND, I3);
    R8 = PASS R8;
    IF EQ JUMP c_dly;
    R8 = R8 - R8;
    DM(Q_PEND, I3) = R8;
    CALL f_fire;
c_dly:
    R8 = DM(Q_DELAY, I3);
    R8 = PASS R8;
    IF EQ JUMP c_rel;
    R8 = R8 - 1;
    DM(Q_DELAY, I3) = R8;
    IF EQ CALL p_pluck;
c_rel:
    R9 = DM(Q_ACC, I3);
    R10 = DM(Q_GTHR, I3);
    COMPU(R9, R10);
    IF LT JUMP c_adv;
    CALL g_damp;
    R8 = -1;
    DM(Q_GTHR, I3) = R8;
c_adv:
    R8 = DM(Q_ACC, I3);
    R8 = R8 + R0, R9 = DM(Q_STEP, I3);
    R12 = PERIOD;
    COMPU(R8, R12), R10 = DM(Q_LEN, I3);
    IF LT JUMP c_st;
    R8 = R8 - R12;
    R9 = R9 + 1;
    COMP(R9, R10);
    IF GE R9 = R9 - R9;
    DM(Q_STEP, I3) = R9;
    R9 = 1;
    DM(Q_PEND, I3) = R9;
c_st:
    DM(Q_ACC, I3) = R8;

    // ---- the string's length: a slide glides, else the pluck settles; vibrato -> F5 (pe)
    R8 = DM(Q_SETTLE, I3);
    R9 = DM(Q_SLIDING, I3);
    F10 = DM(Q_TPER, I3);
    F11 = DM(Q_PER, I3);
    R9 = PASS R9;
    IF NE JUMP s_sl;
    R8 = PASS R8;
    IF EQ JUMP s_vb;
    R8 = K_SETTLE;
    JUMP s_mv;
s_sl:
    R8 = DM(T_PV + PV_SLIDE);
    R9 = T_BGT + T_GLD;
    CALL g_tab;
s_mv:
    F10 = F10 - F11;
    F10 = F10 * F8;
    F11 = F11 + F10;
    DM(Q_PER, I3) = F11;
s_vb:
    F5 = DM(Q_PER, I3);
    R8 = DM(Q_ART, I3);
    R9 = 5;
    COMP(R8, R9);
    IF NE JUMP s_b;
    CALL g_live;
    IF EQ JUMP s_b;
    F8 = DM(Q_VPH, I3);
    R9 = K_VPH;
    F8 = F8 + F9;
    F9 = 1.0;
    COMP(F8, F9);
    IF GE F8 = F8 - F9;
    DM(Q_VPH, I3) = F8;
    F10 = 0.5;
    F8 = F8 - F10;
    F8 = ABS F8;
    F10 = 4.0;
    F8 = F8 * F10;
    F8 = F8 - F9;
    R10 = K_VIB;
    F8 = F10 * F8;
    F8 = F9 + F8;
    F5 = F5 * F8;

    // ---- the loop lowpass (R6 = the brightness, less a damped note's); the loss a pass (R13 = the fade's index, or
    //      -1: none) -> the loop gain, glided; the damped note's fade
s_b:
    CALL g_bright;
    R6 = PASS R8;
    R9 = DM(Q_DAMPED, I3);
    R9 = PASS R9;
    IF EQ JUMP s_lc;
    R8 = 8;
    R8 = R6 - R8;
    CALL g_c31;
    R6 = PASS R8;
s_lc:
    R8 = PASS R6;
    R9 = T_BGT + T_LC;
    CALL g_tab;
    DM(Q_LC, I3) = F8;
    R10 = DM(Q_ART, I3);
    R11 = 2;
    R9 = DM(Q_DAMPED, I3);
    R9 = PASS R9;
    IF EQ JUMP s_dmu;
    R8 = 12;                            // damped: a ghost's quick thud, or the patch's damping
    R13 = PASS R8;
    COMP(R10, R11);
    IF EQ JUMP s_dml;
    R8 = DM(T_PV + PV_DAMP);
    R13 = 3;
    R13 = R8 + R13;
    R9 = 31;
    R13 = MIN(R13, R9);
s_dml:
    R9 = T_BGT + T_LOSS;
    JUMP s_dmr;
s_dmu:
    R13 = -1;                           // ringing: muted, or the patch's sustain
    R8 = 20;
    R9 = T_BGT + T_LOSS;
    R11 = 1;
    COMP(R10, R11);
    IF EQ JUMP s_dmr;
    R8 = DM(T_PV + PV_SUSTAIN);
    R9 = T_BGT + T_SLOSS;
s_dmr:
    CALL g_tab;                         // dm
    F8 = F5 * F8;
    F9 = 0.25;
    F8 = F8 * F9;                       // e^-t ~ (1 - t/4)^4
    F10 = 1.0;
    COMP(F8, F10);
    IF GE F8 = PASS F10;
    F8 = F10 - F8;
    F8 = F8 * F8;
    F8 = F8 * F8;
    F11 = DM(Q_GP, I3);
    F8 = F8 - F11;
    F8 = F8 * F9;
    F11 = F11 + F8;
    DM(Q_GP, I3) = F11;
    F8 = PASS F10;
    R13 = PASS R13;
    IF LT JUMP s_od;
    R8 = PASS R13;
    R9 = T_BGT + T_ODEC;
    CALL g_tab;
s_od:
    DM(Q_ODEC, I3) = F8;

    // ---- the stiffness's coefficient; the delay: pe less the lowpass's and the stiffness's delays -> n0 and the
    //      tuning allpass's coefficient (interpolated from APC); the pickup's distance
    R12 = DM(Q_NOTE, I3);
    CALL g_nidx;
    F8 = DM(2, I4);                     // (DDR2)
    F12 = DM(3, I4);
    DM(Q_DS, I3) = F8;
    R8 = PASS R6;
    R9 = T_BGT + T_LD;
    CALL g_tab;
    F5 = F5 - F8;
    F5 = F5 - F12;
    F8 = 0.5;
    F8 = F5 - F8;
    R8 = TRUNC F8;
    DM(Q_N0, I3) = R8;
    F9 = FLOAT R8;
    F9 = F5 - F9;
    F10 = 0.5;
    F9 = F9 - F10;
    F10 = 64.0;
    F9 = F9 * F10;
    R8 = TRUNC F9;
    R10 = 0;
    R8 = MAX(R8, R10);
    R10 = 63;
    R8 = MIN(R8, R10);
    F11 = FLOAT R8;
    F11 = F9 - F11;
    R9 = T_BGT + T_APC;
    CALL g_tab;
    F10 = DM(1, I4);
    F10 = F10 - F8;
    F10 = F10 * F11;
    F8 = F8 + F10;
    DM(Q_A, I3) = F8;
    R8 = DM(T_PV + PV_PICKUP);
    R8 = LSHIFT R8 BY 2;
    R9 = T_BGT + T_PK + 3;
    CALL g_tab;
    F9 = DM(Q_PER, I3);
    F8 = F9 * F8;
    R8 = TRUNC F8;
    DM(Q_PKI, I3) = R8;

    // ---- the amp's coefficients: low shelf, mid band, top (with Tone), drive (with Drive), the clean lows, the
    //      patch's level, Level; the compressor's gain (by its amount, F3), glided
    F8 = DM(T_PF + PV_LOW);
    DM(Q_LSG, I3) = F8;
    F8 = DM(T_PF + PV_MID);
    DM(Q_MGAIN, I3) = F8;
    F8 = DM(T_PF + PV_CLEAN);
    DM(Q_CMIX, I3) = F8;
    F8 = DM(T_PF + PV_PLEVEL);
    DM(Q_GAIN, I3) = F8;
    R8 = DM(T_PV + PV_MIDF);
    R9 = T_BGT + T_MIDF;
    CALL g_tab;
    DM(Q_MF, I3) = F8;
    F8 = DM(Q_TONE, I3);
    F9 = 0.5;
    F8 = F8 - F9;
    F9 = 16.0;
    F8 = F8 * F9;
    R8 = TRUNC F8;
    R9 = DM(T_PV + PV_TOP);
    R8 = R8 + R9;
    CALL g_c31;
    R9 = T_BGT + T_TOPC;
    CALL g_tab;
    DM(Q_TC, I3) = F8;
    F15 = DM(8, I0);                    // Drive
    CALL g_cl;
    F9 = 0.5;
    F15 = F15 - F9;
    F15 = F15 + F15;
    F8 = DM(T_PF + PV_DRIVE);
    F15 = F8 + F15;
    CALL g_cl;
    F9 = 1.0;
    R10 = K_01;
    COMP(F15, F10);
    F10 = 10.0;
    IF LE F9 = F15 * F10;
    DM(Q_DMIX, I3) = F9;
    F9 = 30.0;
    F9 = F15 * F9;
    F10 = 1.0;
    F9 = F10 + F9;
    DM(Q_DGAIN, I3) = F9;
    F15 = DM(13, I0);                   // Level
    CALL g_cl;
    DM(Q_LVL, I3) = F15;
    F8 = DM(Q_CENV, I3);
    F9 = 32.0;
    F8 = F8 * F9;
    R9 = K_6399;
    F8 = MIN(F8, F9);
    R10 = TRUNC F8;
    F9 = FLOAT R10;
    F12 = F8 - F9;
    R8 = PASS R10;
    R9 = T_BGT + T_CGT;
    CALL g_tab;
    F10 = DM(1, I4);
    F10 = F10 - F8;
    F10 = F10 * F12;
    F8 = F8 + F10;
    F10 = 1.0;
    F8 = F8 - F10;
    F9 = DM(T_PF + PV_COMP);
    F8 = F8 * F9;
    F8 = F10 + F8;
    F9 = DM(Q_CG, I3);
    F8 = F8 - F9;
    R10 = K_03;
    F8 = F8 * F10;
    F9 = F9 + F8;
    DM(Q_CG, I3) = F9;

    // ---- the samples: R0 = the line, R1 = its write index, R2 = its mask, R3 = the count; I1, I2 the input, output
    R0 = DM(Q_LINE, I3);
    R1 = DM(Q_W, I3);
    R2 = BG_LINE - 1;
    I1 = DM(SAVE + 19);
    I2 = DM(SAVE + 20);
    R3 = 16;
s_loop:
    // the string: the line a period back, through the tuning allpass and the loop lowpass, x the loop gain
    R9 = DM(Q_N0, I3);
    R9 = R1 - R9, F12 = DM(Q_A, I3);
    R9 = R9 AND R2, F11 = DM(Q_APX, I3);
    R9 = R9 + R0, F13 = DM(Q_APY, I3);
    I4 = R9;
    F8 = DM(0, I4);                     // (SDRAM) v
    F10 = F12 * F8, DM(Q_APX, I3) = F8;
    F10 = F10 + F11, F11 = DM(Q_LF, I3);
    F13 = F12 * F13, F9 = DM(Q_LC, I3);
    F10 = F10 - F13, F12 = DM(Q_GP, I3);
    F8 = F10 - F11, DM(Q_APY, I3) = F10;
    F8 = F8 * F9, F13 = DM(Q_DS, I3);
    F11 = F11 + F8;
    F10 = F11 * F12, DM(Q_LF, I3) = F11;
    // the stiffness: four allpasses (F13 their coefficient; F14 the next one's x)
    F8 = F13 * F10, F14 = DM(Q_DX0, I3);
    F8 = F8 + F14, F9 = DM(Q_DY0, I3);
    F9 = F13 * F9, DM(Q_DX0, I3) = F10;
    F10 = F8 - F9, F14 = DM(Q_DX1, I3);
    F8 = F13 * F10, DM(Q_DY0, I3) = F10;
    F8 = F8 + F14, F9 = DM(Q_DY1, I3);
    F9 = F13 * F9, DM(Q_DX1, I3) = F10;
    F10 = F8 - F9, F14 = DM(Q_DX2, I3);
    F8 = F13 * F10, DM(Q_DY1, I3) = F10;
    F8 = F8 + F14, F9 = DM(Q_DY2, I3);
    F9 = F13 * F9, DM(Q_DX2, I3) = F10;
    F10 = F8 - F9, F14 = DM(Q_DX3, I3);
    F8 = F13 * F10, DM(Q_DY2, I3) = F10;
    F8 = F8 + F14, F9 = DM(Q_DY3, I3);
    F9 = F13 * F9, DM(Q_DX3, I3) = F10;
    F10 = F8 - F9, R8 = DM(Q_EXN, I3);
    R8 = PASS R8, DM(Q_DY3, I3) = F10;
    IF EQ JUMP s_line;
    // the pluck replaces the string over one period: the shape (triangle / pulse), the click, low-passed
    R8 = R8 - 1, F14 = DM(Q_EXU, I3);
    DM(Q_EXN, I3) = R8;
    F9 = DM(Q_EXBETA, I3);
    F13 = 1.0;
    COMP(F14, F9), F11 = DM(Q_EXIB1, I3);
    IF GE JUMP s_x2;
    F11 = F14 * F11;
    F12 = F13 - F9;
    JUMP s_x3;
s_x2:
    F11 = F13 - F14, F12 = DM(Q_EXIB2, I3);
    F11 = F11 * F12;
    F12 = -F9;
s_x3:
    F14 = 0.5;
    F11 = F11 - F14, F9 = DM(Q_EXPICK, I3);
    F14 = F13 - F9;
    F11 = F11 * F14;
    F12 = F12 * F9, F9 = DM(Q_EXAMP, I3);
    F11 = F11 + F12;
    F11 = F11 * F9;
    CALL g_rnd1;
    F9 = DM(Q_EXCLICK, I3);
    F8 = F9 * F8;
    F11 = F11 + F8;
    R8 = K_097;
    F9 = F9 * F8, F8 = DM(Q_EXF, I3);
    F11 = F11 - F8, DM(Q_EXCLICK, I3) = F9;
    F9 = DM(Q_EXC, I3);
    F11 = F11 * F9, F9 = DM(Q_EXU, I3);
    F10 = F8 + F11, F8 = DM(Q_EXINV, I3);
    F9 = F9 + F8, DM(Q_EXF, I3) = F10;
    DM(Q_EXU, I3) = F9;
s_line:
    // into the line; the pickup hears the string less the string a pickup's distance along; the damped note's fade;
    // the old note's crossfade
    R9 = R1 + R0;
    I4 = R9;
    DM(0, I4) = F10;                    // (SDRAM)
    R9 = DM(Q_PKI, I3);
    R9 = R1 - R9, F12 = DM(Q_OENV, I3);
    R9 = R9 AND R2, F14 = DM(Q_ODEC, I3);
    R9 = R9 + R0, F13 = DM(Q_XO, I3);
    I4 = R9;
    F8 = DM(0, I4);                     // (SDRAM)
    F10 = F10 - F8;
    F12 = F12 * F14;
    R1 = R1 + 1, DM(Q_OENV, I3) = F12;
    R1 = R1 AND R2;
    F10 = F10 * F12;
    F10 = F10 + F13;
    R9 = K_096;
    F13 = F13 * F9, DM(Q_LASTOUT, I3) = F10;
    // the amp: a DC block, the low cut (two poles), the compressor's envelope and gain, x 1.6
    F8 = DM(Q_DCX, I3);
    F9 = F10 - F8, DM(Q_XO, I3) = F13;
    R11 = K_9985;
    F8 = DM(Q_DCY, I3);
    F8 = F11 * F8, DM(Q_DCX, I3) = F10;
    F10 = F9 + F8, F12 = DM(Q_HP2, I3);
    R11 = K_LCUT;
    F9 = F10 - F12, DM(Q_DCY, I3) = F10;
    F9 = F9 * F11;
    F12 = F12 + F9, F8 = DM(Q_HP3, I3);
    F10 = F10 - F12, DM(Q_HP2, I3) = F12;
    F9 = F10 - F8;
    F9 = F9 * F11;
    F8 = F8 + F9;
    F10 = F10 - F8, DM(Q_HP3, I3) = F8;
    F9 = ABS F10, F8 = DM(Q_CENV, I3);
    R11 = K_002;
    F12 = F9 - F8;
    F12 = F12 * F11;
    F12 = F8 + F12;
    R11 = K_9997;
    COMP(F9, F8);
    IF LE F12 = F8 * F11;
    F8 = DM(Q_CG, I3);
    F10 = F10 * F8, DM(Q_CENV, I3) = F12;
    R11 = K_16;
    F10 = F10 * F11;
    // clean (F13): a gentle asymmetric soft clip
    R12 = K_06;
    F8 = F10 * F12;
    R12 = K_01;
    F8 = F8 + F12;
    CALL g_shape;
    R12 = K_SH01;
    F8 = F8 - F12;
    F13 = F8 * F11, F8 = DM(Q_HP, I3);
    // drive (F9): a light low cut, low-passed, the gain, a soft asymmetric clip, low-passed again
    F9 = F10 - F8;
    R11 = K_HPC;
    F9 = F9 * F11;
    F8 = F8 + F9;
    F14 = F10 - F8, DM(Q_HP, I3) = F8;
    F8 = DM(Q_DPRE, I3);
    F9 = F14 - F8;
    R12 = K_DLC;
    F9 = F9 * F12;
    F8 = F8 + F9, F9 = DM(Q_DGAIN, I3);
    F9 = F8 * F9, DM(Q_DPRE, I3) = F8;
    R11 = K_08;
    F8 = F9 * F11;
    R11 = K_012;
    F8 = F8 + F11;
    CALL g_shape;
    R11 = K_SH012;
    F8 = F8 - F11, F9 = DM(Q_DLP, I3);
    F8 = F8 - F9;
    F8 = F8 * F12;
    F9 = F9 + F8, F8 = DM(Q_CL, I3);
    // the clean lows kept under the drive; the blend
    F11 = F10 - F8, DM(Q_DLP, I3) = F9;
    R14 = K_CLC;
    F11 = F11 * F14;
    F8 = F8 + F11;
    R11 = K_07;
    F9 = F9 * F11, DM(Q_CL, I3) = F8;
    F11 = DM(Q_CMIX, I3);
    F8 = F8 * F11, F11 = DM(Q_DMIX, I3);
    F9 = F9 + F8;
    F9 = F9 - F13;
    F9 = F9 * F11, F8 = DM(Q_LSY, I3);
    F10 = F13 + F9;
    // the tone stack: low shelf, mid band (state variable), top (three one-poles)
    F9 = F10 - F8;
    R11 = K_LSC;
    F9 = F9 * F11;
    F8 = F8 + F9, F9 = DM(Q_LSG, I3);
    F9 = F8 * F9, DM(Q_LSY, I3) = F8;
    F10 = F10 + F9, F8 = DM(Q_MLOW, I3);
    F9 = DM(Q_MBAND, I3);
    F11 = DM(Q_MF, I3);
    F12 = F11 * F9;
    F8 = F8 + F12;
    F12 = F10 - F8, DM(Q_MLOW, I3) = F8;
    F12 = F12 - F9;
    F12 = F11 * F12, F11 = DM(Q_MGAIN, I3);
    F9 = F9 + F12;
    F12 = F11 * F9, DM(Q_MBAND, I3) = F9;
    F10 = F10 + F12, F11 = DM(Q_TC, I3);
    F8 = DM(Q_T1, I3);
    F9 = F10 - F8;
    F9 = F9 * F11;
    F8 = F8 + F9, F12 = DM(Q_T2, I3);
    F9 = F8 - F12, DM(Q_T1, I3) = F8;
    F9 = F9 * F11;
    F12 = F12 + F9, F8 = DM(Q_T3, I3);
    F9 = F12 - F8, DM(Q_T2, I3) = F12;
    F9 = F9 * F11;
    F8 = F8 + F9, F9 = DM(Q_GAIN, I3);
    // x the patch's level x Level; the input added (not finite -> 0)
    F12 = F8 * F9, DM(Q_T3, I3) = F8;
    F9 = DM(Q_LVL, I3);
    F12 = F12 * F9, R7 = DM(I1, 1);
    R9 = 0x7F800000;
    R10 = R7 AND R9;
    COMP(R10, R9);
    IF EQ R7 = R7 - R7;
    F7 = F7 + F12;
    R3 = R3 - 1, DM(I2, 1) = F7;
    IF NE JUMP s_loop;
    DM(Q_W, I3) = R1;
    JUMP k_exit;

k_pass:                                 // no block, no slot, or nothing to play: the input as it came
    I1 = DM(SAVE + 19);
    I2 = DM(SAVE + 20);
    R6 = 16;
k_pw:
    R7 = DM(I1, 1);
    R6 = R6 - 1, DM(I2, 1) = R7;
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

// ---- the step falls (R7 its pattern's directory value): its sample (R6), then the note it starts, holds, slides or
//      hammers to, or ends, as bassguy.c fire(). Uses R4-R6, R8-R13, I4.
f_fire:
    R10 = 511;
    R13 = R7 AND R10, R9 = DM(Q_STEP, I3);
    DM(Q_LEN, I3) = R13;
f_mod:                                  // the step mod the length (a pattern changed mid-play continues there)
    COMP(R9, R13);
    IF LT JUMP f_v;
    R9 = R9 - R13;
    JUMP f_mod;
f_v:
    DM(Q_STEP, I3) = R9;
    R11 = LSHIFT R7 BY -9;
    R11 = R11 + R9;
    R10 = USER_TOP - BG_STEPS;
    R10 = R10 - R11;
    I4 = R10;
    F8 = DM(0, I4);                     // (DDR2) its sample; not a value: a rest
    CALL g_uval;
    R9 = 0;
    R6 = MAX(R8, R9);
    R5 = DM(Q_HELD, I3);                // held from the step before (R5); a slide ends unless held
    DM(Q_HELD, I3) = R9;
    R5 = PASS R5;
    IF NE JUMP f_hk;
    DM(Q_SLIDING, I3) = R9;
f_hk:
    R10 = 127;
    R12 = R6 AND R10;
    IF NE JUMP f_note;
    CALL g_damp;                        // a rest: the note damped
    R8 = -1;
    DM(Q_GTHR, I3) = R8;
    RTS;
f_note:
    DM(Q_NOTE, I3) = R12;
    R8 = LSHIFT R6 BY -11;
    R10 = 3;
    R8 = R8 AND R10;
    DM(Q_VEL, I3) = R8;
    R4 = LSHIFT R6 BY -13;
    R10 = 7;
    R4 = R4 AND R10;
    DM(Q_ART, I3) = R4;
    R5 = PASS R5;
    IF EQ JUMP f_ham;
    CALL g_live;
    IF EQ JUMP f_ham;
    CALL g_nidx;                        // held and ringing: no new pluck; a slide glides, another note is fretted
    F8 = DM(0, I4);                     // (DDR2) its period
    R9 = DM(Q_GLIDEIN, I3);
    R9 = PASS R9;
    IF EQ JUMP f_hn;
    R9 = 1;
    DM(Q_SLIDING, I3) = R9;
    JUMP f_ht;
f_hn:
    F9 = DM(Q_TPER, I3);
    COMP(F8, F9);
    IF EQ JUMP f_ht;
    DM(Q_PER, I3) = F8;
    R9 = R9 - R9;
    DM(Q_SETTLE, I3) = R9;
f_ht:
    DM(Q_TPER, I3) = F8;
    JUMP f_tie;
f_ham:
    R9 = 4;                             // a hammer-on / pull-off on a ringing string: no new pluck
    COMP(R4, R9);
    IF NE JUMP f_new;
    CALL g_live;
    IF EQ JUMP f_new;
    CALL g_nidx;
    F8 = DM(0, I4);                     // (DDR2)
    DM(Q_TPER, I3) = F8;
    DM(Q_PER, I3) = F8;
    JUMP f_tie;
f_new:                                  // a pluck, after humanise's wait: up to h x 12 blocks, 1 = now
    F8 = DM(Q_H, I3);
    F9 = 12.0;
    F8 = F8 * F9;
    R8 = TRUNC F8;
    R10 = R8 + 1;
    R8 = PASS R8;
    IF EQ JUMP f_dst;
    CALL g_rnd;
    CALL g_umod;
f_dst:
    R8 = R8 + 1;
    DM(Q_DELAY, I3) = R8;
f_tie:
    R8 = 3;                             // a slide into the next step, or a tie: held; else the gate
    R9 = 0;
    COMP(R4, R8);
    IF EQ R9 = R9 + 1;
    DM(Q_GLIDEIN, I3) = R9;
    R8 = BG_TIE;
    R8 = R6 AND R8;
    R8 = R8 OR R9;
    IF EQ JUMP f_gate;
    R8 = 1;
    DM(Q_HELD, I3) = R8;
    R8 = -1;
    DM(Q_GTHR, I3) = R8;
    RTS;
f_gate:
    R9 = LSHIFT R6 BY -7;               // (g + 1) sixteenths of a step
    R10 = 15;
    R9 = R9 AND R10;
    R9 = R9 + 1;
    R10 = GATE_UNIT;
    R9 = R9 * R10 (UUI);
    DM(Q_GTHR, I3) = R9;
    RTS;

// ---- a pluck, as bassguy.c pluck(): the note's period (sharp, settling), the pluck's shape (position, velocity,
//      humanise, technique), the old note crossfaded out. Uses F2, F4, R5, R6, R8-R13, I4.
p_pluck:
    R12 = DM(Q_NOTE, I3);
    CALL g_nidx;
    R5 = PASS R8;                       // the note's four table words
    R8 = DM(Q_VEL, I3);
    R9 = T_BGT + T_VELA;
    CALL g_tab;
    F4 = PASS F8;                       // amp
    CALL g_bright;
    R6 = PASS R8;
    CALL g_rnd1;                        // the brightness, humanised
    F9 = DM(Q_H, I3);
    F10 = 3.0;
    F10 = F9 * F10;
    F10 = F10 * F8;
    R8 = TRUNC F10;
    R8 = R8 + R6;
    CALL g_c31;
    R6 = PASS R8;
    CALL g_rnd1;                        // the level, humanised; a ghost's quiet
    F9 = DM(Q_H, I3);
    R10 = K_015;
    F9 = F9 * F10;
    F9 = F9 * F8;
    F10 = 1.0;
    F9 = F10 + F9;
    F4 = F4 * F9;
    R8 = DM(Q_ART, I3);
    R9 = 2;
    COMP(R8, R9);
    R10 = K_035;
    IF EQ F4 = F4 * F10;
    F8 = DM(Q_PLK, I3);                 // the pluck's position: its shape
    F9 = 0.5;
    F8 = F8 - F9;
    F9 = 127.0;
    F8 = F8 * F9;
    R8 = TRUNC F8;
    R9 = DM(T_PV + PV_PLUCK);
    R8 = R8 + R9;
    R9 = 0;
    R8 = MAX(R8, R9);
    R9 = 127;
    R8 = MIN(R8, R9);
    R8 = LSHIFT R8 BY 2;
    R9 = T_BGT + T_PK;
    CALL g_tab;
    F2 = PASS F8, F10 = DM(1, I4);      // beta, 1 / beta
    F11 = DM(2, I4);                    // 1 / (1 - beta)
    DM(Q_EXBETA, I3) = F2;
    DM(Q_EXIB1, I3) = F10;
    DM(Q_EXIB2, I3) = F11;
    I4 = R5;
    F8 = DM(0, I4);                     // (DDR2) the period, ~20 cents sharp to start
    DM(Q_TPER, I3) = F8;
    R10 = K_9885;
    F10 = F8 * F10;
    DM(Q_PER, I3) = F10;
    R8 = TRUNC F10, DM(Q_EXAMP, I3) = F4;
    DM(Q_EXN, I3) = R8;
    R8 = 1;
    DM(Q_SETTLE, I3) = R8;
    DM(Q_SOUNDING, I3) = R8;
    F8 = DM(1, I4);                     // (DDR2) 1 / period
    R11 = K_10116;
    F8 = F8 * F11;
    DM(Q_EXINV, I3) = F8;
    R8 = DM(T_PV + PV_TECH);            // a pick: the pulse and the click
    R12 = 0;
    R13 = 0;
    R8 = PASS R8;
    IF EQ JUMP p_t;
    R12 = K_045;
    F13 = 0.25;
    F13 = F4 * F13;
p_t:
    DM(Q_EXPICK, I3) = F12;
    DM(Q_EXCLICK, I3) = F13;
    R8 = PASS R6;
    R9 = T_BGT + T_EC;
    CALL g_tab;
    DM(Q_EXC, I3) = F8;
    F11 = 1.0;                          // the shape's own start: (-0.5 (1 - pick) + (1 - beta) pick) x amp
    F8 = F11 - F12;
    F13 = 0.5;
    F8 = F8 * F13;
    F8 = -F8;
    F11 = F11 - F2;
    F11 = F11 * F12;
    F8 = F8 + F11;
    F8 = F8 * F4;
    DM(Q_EXF, I3) = F8;
    R9 = DM(Q_W, I3);                   // the old note fades out from its last output, outside the loop
    R11 = DM(Q_PKI, I3);
    R9 = R9 - R11;
    R11 = BG_LINE - 1;
    R9 = R9 AND R11;
    R11 = DM(Q_LINE, I3);
    R9 = R9 + R11;
    I4 = R9;
    F9 = DM(0, I4);                     // (SDRAM)
    F8 = F8 - F9, F9 = DM(Q_XO, I3);
    F11 = DM(Q_LASTOUT, I3);
    F9 = F9 + F11;
    F9 = F9 - F8;
    DM(Q_XO, I3) = F9;
    F8 = 1.0;
    DM(Q_OENV, I3) = F8;
    R8 = R8 - R8;
    DM(Q_EXU, I3) = R8;
    R8 = DM(Q_ART, I3);
    R9 = 2;
    R10 = 0;
    COMP(R8, R9);
    IF EQ R10 = R10 + 1;
    DM(Q_DAMPED, I3) = R10;
    RTS;

// ---- R8 = I4 = the note's four table words (period, 1 / period, stiffness, its delay) for note R12 + Transpose,
//      clamped to 23..96. Uses R8, R9.
g_nidx:
    R8 = DM(Q_TR, I3);
    R8 = R8 + R12;
    R9 = NOTE0;
    R8 = MAX(R8, R9);
    R9 = NOTE0 + NNOTE - 1;
    R8 = MIN(R8, R9);
    R8 = LSHIFT R8 BY 2;
    R9 = T_BGT + T_NOTE - 4 * NOTE0;
    R8 = R8 + R9;
    I4 = R8;
    RTS;

// ---- R8 = the brightness (0..31): the patch's, velocity's, Tone's, less a mute's or ghost's. Uses R9, R10, R13,
//      F9, F10, I4.
g_bright:
    F9 = DM(Q_TONE, I3);
    F10 = 0.5;
    F9 = F9 - F10;
    F10 = 20.0;
    F9 = F9 * F10;
    R13 = TRUNC F9;
    R8 = DM(Q_VEL, I3);
    R9 = T_BGT + T_VELB;
    CALL g_tab;
    R8 = R8 + R13;
    R9 = DM(T_PV + PV_BRIGHT);
    R8 = R8 + R9;
    R9 = DM(Q_ART, I3);
    R10 = 1;
    COMP(R9, R10);
    R10 = 8;
    IF EQ R8 = R8 - R10;
    R10 = 2;
    COMP(R9, R10);
    R10 = 10;
    IF EQ R8 = R8 - R10;
    // (falls into g_c31)

// ---- R8 clamped to 0..31. Uses R9.
g_c31:
    R9 = 0;
    R8 = MAX(R8, R9);
    R9 = 31;
    R8 = MIN(R8, R9);
    RTS;

// ---- F8 = the table word at R8 + R9 (I4 left there). Uses R8, I4.
g_tab:
    R8 = R8 + R9;
    I4 = R8;
    F8 = DM(0, I4);                     // (DDR2)
    RTS;

// ---- a ringing note is damped (bassguy.c damp). Uses R8.
g_damp:
    R8 = DM(Q_SOUNDING, I3);
    R8 = PASS R8;
    IF EQ RTS;
    R8 = DM(Q_DAMPED, I3);
    R8 = PASS R8;
    IF NE RTS;
    R8 = 1;
    DM(Q_DAMPED, I3) = R8;
    RTS;

// ---- R10 = 1 (flags NE) if a note rings and is not damped, else 0. Uses R10, R11.
g_live:
    R10 = DM(Q_SOUNDING, I3);
    R11 = DM(Q_DAMPED, I3);
    R11 = PASS R11;
    IF NE R10 = R10 - R10;
    R10 = PASS R10;
    RTS;

// ---- F8 = -1..1 from the next xorshift32 (bassguy.c rnd1). Uses R8, R9.
g_rnd1:
    CALL g_rnd;
    R8 = LSHIFT R8 BY -8;
    R9 = -23;
    F8 = FLOAT R8 BY R9;
    F9 = 1.0;
    F8 = F8 - F9;
    RTS;

// ---- R8 = the next xorshift32. Uses R8, R9.
g_rnd:
    R8 = DM(Q_RND, I3);
    R9 = LSHIFT R8 BY 13;
    R8 = R8 XOR R9;
    R9 = LSHIFT R8 BY -17;
    R8 = R8 XOR R9;
    R9 = LSHIFT R8 BY 5;
    R8 = R8 XOR R9;
    DM(Q_RND, I3) = R8;
    RTS;

// ---- R8 = R8 mod R10 (unsigned; R10 small), shift and subtract. Uses R11-R13.
g_umod:
    R11 = 0;
    R12 = 32;
gm_l:
    R11 = LSHIFT R11 BY 1;
    R13 = LSHIFT R8 BY -31;
    R11 = R11 OR R13;
    R8 = LSHIFT R8 BY 1;
    COMPU(R11, R10);
    IF GE R11 = R11 - R10;
    R12 = R12 - 1;
    IF NE JUMP gm_l;
    R8 = PASS R11;
    RTS;

// ---- R8 = the slot value in F8: v for v x 2^-21 with 0 <= v < 8, else -1 (bassguy.c uvalue). Uses F8, F9.
g_uval:
    R9 = 0;
    COMP(F8, F9);
    IF LT JUMP gu_bad;
    F9 = 8.0;
    COMP(F8, F9);
    IF GE JUMP gu_bad;
    F9 = 2097152.0;
    F8 = F8 * F9;
    R8 = TRUNC F8;
    RTS;
gu_bad:
    R8 = -1;
    RTS;

// ---- F8 = 1.5 u - 0.5 u^3 of u = F8 clamped to +-1 (bassguy.c shape). Uses F9, F15.
g_shape:
    F15 = 1.0;
    F8 = CLIP F8 BY F15;
    F9 = F8 * F8;
    F9 = F9 * F8;
    F15 = 0.5;
    F9 = F9 * F15;
    F15 = 1.5;
    F15 = F8 * F15;
    F8 = F15 - F9;
    RTS;

// ---- F15 clamped to 0..1. Uses F8.
g_cl:
    F8 = 0.0;
    F15 = MAX(F15, F8);
    F8 = 1.0;
    F15 = MIN(F15, F8);
    RTS;

// ---- R7 = the note bank's directory value for Pattern R14 (R11 = the pattern's index), or 0 (the slot empty or not
// a Bass Guy bank, or the value not a pattern inside the slot: nothing plays), as bassguy.c user_dir. Uses R3,
// R6-R8, R10-R13, I2 and I4; reads the slot's flag and at most seven samples (DDR2).
u_dir:
    R7 = 0;
    R8 = IR_FLAG + USER_SLOT - 1;
    I4 = R8;
    R8 = DM(0, I4);
    R8 = PASS R8;
    IF EQ RTS;
    I4 = USER_TOP;                      // the header: four words as T_HDR's
    I2 = T_BGT + T_HDR;
    R10 = 4;
u_hdr:
    R8 = DM(I4, -1);
    R11 = DM(I2, 1);
    COMP(R8, R11);
    IF NE RTS;
    R10 = R10 - 1;
    IF NE JUMP u_hdr;
    F8 = DM(0, I4);                    // the patterns: x 2, 1..20 (a NaN fails both compares), a whole number (R12)
    F8 = F8 + F8;
    F10 = 1.0;
    COMP(F8, F10);
    IF LT RTS;
    F10 = 20.0;
    COMP(F8, F10);
    IF GT RTS;
    R12 = TRUNC F8;
    F10 = FLOAT R12;
    COMP(F10, F8);
    IF NE RTS;
    R11 = PASS R14;                     // Pattern mod the patterns
u_mod:
    COMP(R11, R12);
    IF LT JUMP u_val;
    R11 = R11 - R12;
    JUMP u_mod;
u_val:
    R10 = USER_TOP - BG_DIR;
    R10 = R10 - R11;
    I4 = R10;
    F8 = DM(0, I4);                     // its directory value (not a value: -1, whose length 511 fails)
    CALL g_uval;
    R10 = 511;
    R3 = R8 AND R10;                    // its length: 4..384, a multiple of 4
    R10 = 4;
    COMP(R3, R10);
    IF LT RTS;
    R10 = 384;
    COMP(R3, R10);
    IF GT RTS;
    R10 = 3;
    R10 = R3 AND R10;
    IF NE RTS;
    R6 = LSHIFT R8 BY -9;               // and it ends inside the steps
    R6 = R6 + R3;
    R10 = BG_MAX_STEPS;
    COMP(R6, R10);
    IF GT RTS;
    R7 = PASS R8;
    RTS;
