// synthguy_kernel.asm - Synth Guy (a synth step sequencer) for the HX Effects SHARC. A port of
// effects/synthguy/synthguy.c; synthguy_kernel.py checks it bit for bit against that reference in ssim and puts the
// .equ block, constants and tables at "EQUS".
//
// Conventions as the other kernels (effects/README.md): once per 16-sample block, I0 = the instance's DM block,
// I1 = 16 inputs, I2 = 16 outputs; R0-R15, I1-I4 and MODE1 come back unchanged; L1-L4 left 0; no hardware loops;
// DM(3, I0) never touched; only P_SLOT (12) written; state in one of NSLOTS claimed slots. T_PV (this call's patch,
// SG_NSET integers) and T_CO (this call's coefficients, CO_*) are scratch in its data, rewritten every call.
//
// Knob words: DM(5) Time s/beat, DM(6) Pattern (int 0..19), DM(7) Cutoff 0..1, DM(8) Reso 0..1, DM(9) Decay 0..1,
//             DM(10) Glide 0..1, DM(11) Transpose (int 0..24), DM(13) Level 0..1, DM(14) Patch (int 0..11).
//
// The note bank is read where it is, in User IR slot USER_SLOT of the IR store (IR_FLAG, USER_TOP: sample j at
// USER_TOP - j; synthguy.h has the format): each call checks the slot's flag and header and the pattern's directory
// value (u_dir) and reads the pattern's patch (SG_NSET samples), or a built-in patch from the read-only tables in
// DDR2 (T_SGT: inside Blob 0 on the unit, BANK_CHECK in the check); a step reads its sample when it falls. A slot
// that is not a valid bank passes the input through, as the reference does.
//
// A call is the reference's control update (the clock, at most one step, a release, the coefficients) and then 16
// samples of the voice (two oscillators, sync, sub, noise, the ladder with its soft clip, the amp envelope, the
// fuzz, Level).

.equ PEYEN,    0x200000
.equ BDCST9,   0x400000

// EQUS

.section pm 0x0c4ef8

SYNTHGUY_ENTRY:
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
c_claim:
    R11 = 1;
    R14 = NSLOTS;
    I4 = T_SLOTBASE;
c_free:
    R12 = DM(I4, 1);
    I3 = R12;
    R13 = DM(S_OWNER, I3);
    R13 = PASS R13;
    IF EQ JUMP c_take;
    R11 = R11 + 1;
    R14 = R14 - 1;
    IF NE JUMP c_free;
    R11 = 1;
    R14 = NSLOTS;
    I4 = T_SLOTBASE;
c_stale:
    R12 = DM(I4, 1);
    I3 = R12;
    R13 = DM(S_LAST, I3);
    R13 = R9 - R13;
    R15 = STALE;
    COMP(R13, R15);
    IF GT JUMP c_take;
    R11 = R11 + 1;
    R14 = R14 - 1;
    IF NE JUMP c_stale;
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
    R13 = SEED;                         // reset(): the noise's seed; step 0 due on the first block; a bar of 16;
    DM(ST_RND, I3) = R13;               // no release due
    R13 = 1;
    DM(ST_PEND, I3) = R13;
    R13 = 16;
    DM(ST_LEN, I3) = R13;
    R13 = -1;
    DM(ST_GTHR, I3) = R13;
c_have:
    DM(S_LAST, I3) = R9;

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

    // ---- the patch -> T_PV: the pattern's own (slot samples), or built-in Patch - 1 (packed bytes in DDR2),
    //      each clamped to 0..its maximum (T_SGT + T_MAX)
    R12 = DM(14, I0);
    R8 = 0;
    R12 = MAX(R12, R8);
    R8 = 11;
    R12 = MIN(R12, R8);
    R15 = SG_NSET;
    R15 = R15 * R11 (UUI);
    R10 = USER_TOP - SG_PATCH0;
    R15 = R10 - R15;                    // the pattern's first patch sample, in the IR store (then down)
    R14 = R12 - 1;
    R10 = BPACK;
    R14 = R14 * R10 (UUI);
    R10 = T_SGT + T_BUILT;
    R14 = R14 + R10;                    // the built-in patch's packed words
    R13 = 0;
pv_loop:
    R12 = PASS R12;
    IF EQ JUMP pv_user;
    R8 = LSHIFT R13 BY -2;
    R8 = R8 + R14;
    I4 = R8;
    R8 = DM(0, I4);                     // (DDR2) four settings
    R9 = 3;
    R9 = R13 AND R9;
    R9 = LSHIFT R9 BY 3;
    R9 = -R9;
    R8 = LSHIFT R8 BY R9;
    R9 = 255;
    R8 = R8 AND R9;
    JUMP pv_clamp;
pv_user:
    R8 = R15 - R13;
    I4 = R8;
    F8 = DM(0, I4);                     // (DDR2) its sample: v x 2^-21, 0 <= v < 8, else -1
    F9 = 0.0;
    COMP(F8, F9);
    IF LT JUMP pv_bad;
    F9 = 8.0;
    COMP(F8, F9);
    IF GE JUMP pv_bad;
    F9 = 2097152.0;
    F8 = F8 * F9;
    R8 = TRUNC F8;
    JUMP pv_clamp;
pv_bad:
    R8 = -1;
pv_clamp:
    R9 = 0;
    R8 = MAX(R8, R9);
    R9 = T_SGT + T_MAX;
    R9 = R9 + R13;
    I4 = R9;
    R9 = DM(0, I4);                     // (DDR2) its maximum
    R8 = MIN(R8, R9);
    R9 = T_PV;
    R9 = R9 + R13;
    I4 = R9;
    DM(0, I4) = R8;
    R13 = R13 + 1;
    R9 = SG_NSET;
    COMP(R13, R9);
    IF LT JUMP pv_loop;

    // ---- the clock: the step due (fire), a release due, then a block on
    R8 = DM(ST_PEND, I3);
    R8 = PASS R8;
    IF EQ JUMP c_rel;
    R8 = 0;
    DM(ST_PEND, I3) = R8;
    CALL f_fire;
c_rel:
    R8 = DM(ST_STAGE, I3);
    R9 = 1;
    COMP(R8, R9);
    IF LT JUMP c_adv;
    R9 = 2;
    COMP(R8, R9);
    IF GT JUMP c_adv;
    R8 = DM(ST_ACC, I3);
    R9 = DM(ST_GTHR, I3);
    COMPU(R8, R9);
    IF LT JUMP c_adv;
    R8 = 3;
    DM(ST_STAGE, I3) = R8;
    R8 = -1;
    DM(ST_GTHR, I3) = R8;
c_adv:
    R8 = DM(ST_ACC, I3);
    R8 = R8 + R0;
    R12 = PERIOD;
    COMPU(R8, R12);
    IF LT JUMP c_st;
    R8 = R8 - R12;
    R9 = DM(ST_STEP, I3);
    R9 = R9 + 1;
    R10 = DM(ST_LEN, I3);
    COMP(R9, R10);
    IF GE R9 = R9 - R9;
    DM(ST_STEP, I3) = R9;
    R9 = 1;
    DM(ST_PEND, I3) = R9;
c_st:
    DM(ST_ACC, I3) = R8;

    // ---- the knobs' offsets: R4 = Decay's time steps, R5 = the glide setting (Glide's, or the patch's)
    F15 = DM(9, I0);
    CALL g_cl;
    F8 = 0.5;
    F15 = F15 - F8;
    F8 = 32.0;
    F15 = F15 * F8;
    R4 = TRUNC F15;
    F15 = DM(10, I0);
    CALL g_cl;
    F8 = 0.0;
    COMP(F15, F8);
    IF LE JUMP gl_patch;
    F8 = 31.0;
    F15 = F15 * F8;
    R5 = TRUNC F15;
    JUMP gl_done;
gl_patch:
    R5 = DM(T_PV + PV_GLIDET);
gl_done:

    // ---- the filter envelope, a block
    R8 = DM(ST_FSTAGE, I3);
    R9 = 1;
    COMP(R8, R9);
    IF NE JUMP fe_dec;
    R9 = DM(T_PV + PV_FATT);
    R10 = T_SGT + T_ATT;
    R9 = R9 + R10;
    I4 = R9;
    F9 = DM(0, I4);                     // (DDR2)
    F10 = 16.0;
    F9 = F9 * F10;
    F8 = DM(ST_FENV, I3);
    F8 = F8 + F9;
    F10 = 1.0;
    COMP(F8, F10);
    IF LT JUMP fe_st;
    F8 = PASS F10;
    R9 = 2;
    DM(ST_FSTAGE, I3) = R9;
fe_st:
    DM(ST_FENV, I3) = F8;
    JUMP fe_done;
fe_dec:
    R9 = 2;
    COMP(R8, R9);
    IF NE JUMP fe_done;
    R9 = DM(T_PV + PV_FDEC);
    CALL g_tdec;                        // F9 = DEC[setting + R4, clamped]
    F9 = F9 * F9;
    F9 = F9 * F9;
    F9 = F9 * F9;
    F9 = F9 * F9;
    F8 = DM(ST_FENV, I3);
    F8 = F8 * F9;
    DM(ST_FENV, I3) = F8;
fe_done:

    // ---- the pitch: a new note jumps, a tied one glides (R5's coefficient)
    R8 = DM(ST_NOTE, I3);
    R9 = DM(11, I0);
    R10 = 0;
    R9 = MAX(R9, R10);
    R10 = 24;
    R9 = MIN(R9, R10);
    R8 = R8 + R9;
    R9 = 12;
    R8 = R8 - R9;
    R9 = 0;
    R8 = MAX(R8, R9);
    R9 = 127;
    R8 = MIN(R8, R9);
    CALL g_inc;                         // F9 = its increment
    R10 = DM(ST_JUMP, I3);
    R10 = PASS R10;
    IF NE JUMP p_jump;
    R10 = DM(ST_GLIDE, I3);
    R10 = PASS R10;
    IF EQ JUMP p_jump;
    F10 = DM(ST_CUR, I3);
    F9 = F9 - F10;
    R11 = T_SGT + T_GLD;
    R11 = R11 + R5;
    I4 = R11;
    F11 = DM(0, I4);                    // (DDR2)
    F9 = F9 * F11;
    F9 = F10 + F9;
    JUMP p_st;
p_jump:
    R10 = 0;
    DM(ST_JUMP, I3) = R10;
p_st:
    DM(ST_CUR, I3) = F9;

    // ---- the LFO, a triangle locked to the clock: F1 = lfo, F2 = depth x lfo; R3 = its target
    R8 = DM(ST_ACC, I3);
    F8 = FLOAT R8;
    R9 = K_INVP;
    F8 = F8 * F9;
    R10 = DM(ST_STEP, I3);
    F10 = FLOAT R10;
    F8 = F10 + F8;
    R9 = DM(T_PV + PV_LFORATE);
    R10 = T_SGT + T_CPS;
    R9 = R9 + R10;
    I4 = R9;
    F9 = DM(0, I4);                     // (DDR2)
    F8 = F8 * F9;
    R9 = TRUNC F8;
    F9 = FLOAT R9;
    F8 = F8 - F9;
    F9 = 0.5;
    F8 = F8 - F9;
    F8 = ABS F8;
    F9 = 4.0;
    F8 = F8 * F9;
    F9 = 1.0;
    F1 = F9 - F8;
    R9 = DM(T_PV + PV_LFODEPTH);
    F9 = FLOAT R9;
    R10 = K_127;
    F9 = F9 * F10;
    F2 = F9 * F1;
    R3 = DM(T_PV + PV_LFOTARGET);

    // ---- the oscillators' increments (F12 osc 1's, F13 osc 2's ratio)
    F12 = DM(ST_CUR, I3);
    R8 = 1;
    COMP(R3, R8);
    IF NE JUMP o_r;
    R8 = K_VIB;
    F8 = F2 * F8;
    F9 = 1.0;
    F8 = F8 + F9;
    F12 = F12 * F8;
o_r:
    DM(CO_INC1) = F12;
    R8 = DM(T_PV + PV_COARSE);
    R9 = 2731;
    R9 = R9 * R8 (UUI);
    R9 = LSHIFT R9 BY -15;
    R10 = 12;
    R10 = R10 * R9 (UUI);
    R10 = R8 - R10;
    R11 = T_SGT + T_R12;
    R10 = R10 + R11;
    I4 = R10;
    F10 = DM(0, I4);                    // (DDR2) 2^(r/12)
    R11 = 1;
    R11 = LSHIFT R11 BY R9;
    F11 = FLOAT R11;
    F13 = F10 * F11;
    F8 = 0.25;
    F13 = F13 * F8;
    R8 = DM(T_PV + PV_FINE);
    R9 = 50;
    R8 = R8 - R9;
    F8 = FLOAT R8;
    R9 = K_CENT;
    F8 = F8 * F9;
    F9 = 1.0;
    F8 = F8 + F9;
    F13 = F13 * F8;
    R8 = 3;
    COMP(R3, R8);
    IF NE JUMP o_2;
    F8 = 1.0;
    F8 = F1 + F8;
    R9 = DM(T_PV + PV_LFODEPTH);
    F9 = FLOAT R9;
    F8 = F8 * F9;
    R9 = K_127;
    F8 = F8 * F9;
    F9 = 1.0;
    F8 = F8 + F9;
    F13 = F13 * F8;
o_2:
    F13 = F12 * F13;
    F8 = 0.5;
    F13 = MIN(F13, F8);
    DM(CO_INC2) = F13;
    F8 = 0.5;
    F8 = F12 * F8;
    DM(CO_INCS) = F8;

    // ---- the pulse width, the waves, sync
    R8 = DM(T_PV + PV_PW);
    F8 = FLOAT R8;
    R9 = K_PWK;
    F8 = F8 * F9;
    F9 = 0.5;
    F8 = F9 - F8;
    R9 = 2;
    COMP(R3, R9);
    IF NE JUMP o_pw;
    R9 = K_P4;
    F9 = F2 * F9;
    F8 = F8 + F9;
o_pw:
    R9 = K_P05;
    F8 = MAX(F8, F9);
    R9 = K_P95;
    F8 = MIN(F8, F9);
    DM(CO_PW) = F8;
    R8 = DM(T_PV + PV_WAVE1);
    DM(CO_W1) = R8;
    R8 = DM(T_PV + PV_WAVE2);
    DM(CO_W2) = R8;
    R8 = DM(T_PV + PV_SYNC);
    DM(CO_SYNC) = R8;

    // ---- the mixer
    R10 = K_127;
    R8 = DM(T_PV + PV_MIX);
    F8 = FLOAT R8;
    F8 = F8 * F10;
    DM(CO_M2) = F8;
    F9 = 1.0;
    F9 = F9 - F8;
    DM(CO_M1) = F9;
    R8 = DM(T_PV + PV_SUB);
    F8 = FLOAT R8;
    F8 = F8 * F10;
    DM(CO_MSUB) = F8;
    R8 = DM(T_PV + PV_NOISE);
    F8 = FLOAT R8;
    F8 = F8 * F10;
    DM(CO_MN) = F8;

    // ---- the filter: drive, resonance (k), cutoff -> g
    R8 = DM(T_PV + PV_DRIVE);
    F8 = FLOAT R8;
    R9 = K_DRV;
    F8 = F8 * F9;
    F9 = 0.25;
    F8 = F9 + F8;
    DM(CO_DRV) = F8;
    F15 = DM(8, I0);                    // Reso
    CALL g_cl;
    F8 = 0.5;
    F15 = F15 - F8;
    F8 = 4.0;
    F15 = F15 * F8;
    R8 = DM(T_PV + PV_RES);
    F8 = FLOAT R8;
    R9 = K_RES;
    F8 = F8 * F9;
    F8 = F8 + F15;
    F9 = 0.0;
    F8 = MAX(F8, F9);
    F9 = 4.0;
    F8 = MIN(F8, F9);
    DM(CO_K) = F8;
    F15 = DM(7, I0);                    // Cutoff
    CALL g_cl;
    F8 = 0.5;
    F15 = F15 - F8;
    F8 = 108.0;
    F15 = F15 * F8;
    R8 = DM(T_PV + PV_CUT);
    F8 = FLOAT R8;
    R9 = K_CUT;
    F8 = F8 * F9;
    F8 = F8 + F15;
    R9 = DM(T_PV + PV_ENVAMT);
    R10 = 64;
    R9 = R9 - R10;
    F9 = FLOAT R9;
    F10 = DM(ST_FENV, I3);
    F9 = F9 * F10;
    F8 = F8 + F9;
    R9 = DM(ST_ACCENT, I3);
    R9 = PASS R9;
    IF EQ JUMP cu_l;
    R9 = DM(T_PV + PV_ACCENT);
    F9 = FLOAT R9;
    R10 = K_ACC;
    F9 = F9 * F10;
    F8 = F8 + F9;
cu_l:
    R9 = PASS R3;
    IF NE JUMP cu_c;
    F9 = 48.0;
    F9 = F2 * F9;
    F8 = F8 + F9;
cu_c:
    F9 = 0.0;
    F8 = MAX(F8, F9);
    F9 = 108.0;
    F8 = MIN(F8, F9);
    F9 = 0.5;
    F8 = F8 * F9;
    R9 = TRUNC F8;
    F10 = FLOAT R9;
    F8 = F8 - F10;
    R10 = T_SGT + T_CUTG;
    R9 = R9 + R10;
    I4 = R9;
    F10 = DM(0, I4);                    // (DDR2) its two table entries
    F11 = DM(1, I4);
    F11 = F11 - F10;
    F11 = F11 * F8;
    F10 = F10 + F11;
    DM(CO_G) = F10;

    // ---- the amp envelope, the level, the fuzz
    R9 = DM(T_PV + PV_AATT);
    R10 = T_SGT + T_ATT;
    R9 = R9 + R10;
    I4 = R9;
    F9 = DM(0, I4);                     // (DDR2)
    DM(CO_AA) = F9;
    R9 = DM(T_PV + PV_ADEC);
    CALL g_tdec;
    DM(CO_AD) = F9;
    R9 = DM(T_PV + PV_ASUS);
    F9 = FLOAT R9;
    R10 = K_127;
    F9 = F9 * F10;
    DM(CO_SUS) = F9;
    R9 = DM(T_PV + PV_AREL);
    CALL g_tdec;
    DM(CO_AR) = F9;
    R9 = DM(T_PV + PV_PLEVEL);
    F9 = FLOAT R9;
    R10 = K_127;
    F9 = F9 * F10;
    R10 = DM(ST_ACCENT, I3);
    R10 = PASS R10;
    IF EQ JUMP a_g;
    R10 = DM(T_PV + PV_ACCENT);
    F10 = FLOAT R10;
    R11 = K_ACCL;
    F10 = F10 * F11;
    F11 = 1.0;
    F10 = F10 + F11;
    F9 = F9 * F10;
a_g:
    DM(CO_GAIN) = F9;
    R9 = DM(T_PV + PV_FUZZ);
    DM(CO_FUZZ) = R9;
    F9 = FLOAT R9;
    R10 = K_FUZ;
    F9 = F9 * F10;
    F10 = 1.0;
    F9 = F10 + F9;
    DM(CO_FGAIN) = F9;
    F15 = DM(13, I0);                   // Level
    CALL g_cl;
    DM(CO_LVL) = F15;

    // ---- the samples
    R6 = 16;
s_loop:
    // the oscillators' phases: F0 osc 1, F1 osc 2, F2 the sub (R5 = osc 1 wrapped)
    R5 = 0;
    F0 = DM(ST_P1, I3);
    F8 = DM(CO_INC1);
    F0 = F0 + F8;
    F8 = 1.0;
    COMP(F0, F8);
    IF LT JUMP s_p2;
    F0 = F0 - F8;
    R5 = 1;
s_p2:
    DM(ST_P1, I3) = F0;
    F1 = DM(ST_P2, I3);
    F8 = DM(CO_INC2);
    F1 = F1 + F8;
    F8 = 1.0;
    COMP(F1, F8);
    IF GE F1 = F1 - F8;
    R5 = PASS R5;
    IF EQ JUMP s_ps;
    R8 = DM(CO_SYNC);
    R8 = PASS R8;
    IF NE F1 = F1 - F1;                 // hard sync: osc 2 restarts
s_ps:
    DM(ST_P2, I3) = F1;
    F2 = DM(ST_PS, I3);
    F8 = DM(CO_INCS);
    F2 = F2 + F8;
    F8 = 1.0;
    COMP(F2, F8);
    IF GE F2 = F2 - F8;
    DM(ST_PS, I3) = F2;
    // the waves: F3 osc 1, F4 osc 2, F5 the sub
    F9 = PASS F0;
    R12 = DM(CO_W1);
    CALL g_wave;
    F3 = PASS F9;
    F9 = PASS F1;
    R12 = DM(CO_W2);
    CALL g_wave;
    F4 = PASS F9;
    F10 = 0.5;
    F5 = 1.0;
    COMP(F2, F10);
    IF GE F5 = -F5;
    // the noise (F7): xorshift32
    R8 = DM(ST_RND, I3);
    R9 = LSHIFT R8 BY 13;
    R8 = R8 XOR R9;
    R9 = LSHIFT R8 BY -17;
    R8 = R8 XOR R9;
    R9 = LSHIFT R8 BY 5;
    R8 = R8 XOR R9;
    DM(ST_RND, I3) = R8;
    R8 = LSHIFT R8 BY -8;
    R9 = -23;
    F7 = FLOAT R8 BY R9;
    F9 = 1.0;
    F7 = F7 - F9;
    // the mixer (F8)
    F8 = DM(CO_M1);
    F8 = F3 * F8;
    F9 = DM(CO_M2);
    F9 = F4 * F9;
    F8 = F8 + F9;
    F9 = DM(CO_MSUB);
    F9 = F5 * F9;
    F8 = F8 + F9;
    F9 = DM(CO_MN);
    F9 = F7 * F9;
    F8 = F8 + F9;
    // the ladder: u = shape(y x drive - y4 x k), four one-poles (g)
    F9 = DM(CO_DRV);
    F8 = F8 * F9;
    F10 = DM(ST_Y4, I3);
    F11 = DM(CO_K);
    F11 = F10 * F11;
    F8 = F8 - F11;
    CALL g_shape;
    F12 = DM(CO_G);
    F10 = DM(ST_Y1, I3);
    F9 = F8 - F10;
    F9 = F9 * F12;
    F10 = F10 + F9;
    DM(ST_Y1, I3) = F10;
    F11 = DM(ST_Y2, I3);
    F9 = F10 - F11;
    F9 = F9 * F12;
    F11 = F11 + F9;
    DM(ST_Y2, I3) = F11;
    F10 = DM(ST_Y3, I3);
    F9 = F11 - F10;
    F9 = F9 * F12;
    F10 = F10 + F9;
    DM(ST_Y3, I3) = F10;
    F11 = DM(ST_Y4, I3);
    F9 = F10 - F11;
    F9 = F9 * F12;
    F11 = F11 + F9;
    DM(ST_Y4, I3) = F11;
    // the amp envelope (F13)
    R8 = DM(ST_STAGE, I3);
    F13 = DM(ST_ENV, I3);
    R9 = 1;
    COMP(R8, R9);
    IF NE JUMP e2;
    F9 = DM(CO_AA);
    F13 = F13 + F9;
    F9 = 1.0;
    COMP(F13, F9);
    IF LT JUMP e_st;
    F13 = PASS F9;
    R8 = 2;
    DM(ST_STAGE, I3) = R8;
    JUMP e_st;
e2:
    R9 = 2;
    COMP(R8, R9);
    IF NE JUMP e3;
    F9 = DM(CO_SUS);
    F10 = F13 - F9;
    F14 = DM(CO_AD);
    F10 = F10 * F14;
    F13 = F9 + F10;
    JUMP e_st;
e3:
    R9 = 3;
    COMP(R8, R9);
    IF NE JUMP e_st;
    F9 = DM(CO_AR);
    F13 = F13 * F9;
    R9 = K_OFF;
    COMP(F13, F9);
    IF GE JUMP e_st;
    R13 = 0;
    R8 = 0;
    DM(ST_STAGE, I3) = R8;
e_st:
    DM(ST_ENV, I3) = F13;
    // y4 x env x gain, the fuzz, Level; the input added (not finite -> 0)
    F11 = F11 * F13;
    F9 = DM(CO_GAIN);
    F11 = F11 * F9;
    R8 = DM(CO_FUZZ);
    R8 = PASS R8;
    IF EQ JUMP s_lv;
    F9 = DM(CO_FGAIN);
    F8 = F11 * F9;
    CALL g_shape;
    F9 = 0.5;
    F11 = F8 * F9;
s_lv:
    F9 = DM(CO_LVL);
    F11 = F11 * F9;
    R7 = DM(I1, 1);
    R8 = 0x7F800000;
    R9 = R7 AND R8;
    COMP(R9, R8);
    IF EQ R7 = R7 - R7;
    F7 = F7 + F11;
    DM(I2, 1) = F7;
    R6 = R6 - 1;
    IF NE JUMP s_loop;
    JUMP k_exit;

k_pass:                                 // no slot, or nothing to play: the input (not finite -> 0)
    R6 = 16;
k_pw:
    R7 = DM(I1, 1);
    R8 = 0x7F800000;
    R9 = R7 AND R8;
    COMP(R9, R8);
    IF EQ R7 = R7 - R7;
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

// ---- the step falls (R7 its pattern's directory value): its sample, then the note it starts, slides to or ends,
//      as synthguy.c fire(). Uses R8-R13, I4.
f_fire:
    R10 = 511;
    R13 = R7 AND R10;
    DM(ST_LEN, I3) = R13;
    R9 = DM(ST_STEP, I3);
f_mod:                                  // the step mod the length (a pattern changed mid-play continues there)
    COMP(R9, R13);
    IF LT JUMP f_v;
    R9 = R9 - R13;
    JUMP f_mod;
f_v:
    DM(ST_STEP, I3) = R9;
    R11 = LSHIFT R7 BY -9;
    R11 = R11 + R9;
    R10 = USER_TOP - SG_STEPS;
    R10 = R10 - R11;
    I4 = R10;
    F8 = DM(0, I4);                     // (DDR2) its sample: v x 2^-21, else a rest
    F9 = 0.0;
    COMP(F8, F9);
    IF LT JUMP f_bad;
    F9 = 8.0;
    COMP(F8, F9);
    IF GE JUMP f_bad;
    F9 = 2097152.0;
    F8 = F8 * F9;
    R8 = TRUNC F8;
    R9 = 0;
    R8 = MAX(R8, R9);
    JUMP f_have;
f_bad:
    R8 = 0;
f_have:
    R10 = 127;
    R12 = R8 AND R10;                   // the note
    R12 = PASS R12;
    IF NE JUMP f_note;
    R9 = DM(ST_STAGE, I3);              // a rest: a sounding note releases
    R10 = 1;
    COMP(R9, R10);
    IF LT JUMP f_r2;
    R10 = 2;
    COMP(R9, R10);
    IF GT JUMP f_r2;
    R9 = 3;
    DM(ST_STAGE, I3) = R9;
f_r2:
    R9 = 0;
    DM(ST_TIED, I3) = R9;
    R9 = -1;
    DM(ST_GTHR, I3) = R9;
    RTS;
f_note:
    R9 = DM(ST_TIED, I3);               // tied from the step before, still sounding: slide
    R9 = PASS R9;
    IF EQ JUMP f_new;
    R9 = DM(ST_STAGE, I3);
    R10 = 1;
    COMP(R9, R10);
    IF LT JUMP f_new;
    R10 = 2;
    COMP(R9, R10);
    IF GT JUMP f_new;
    R9 = 1;
    DM(ST_GLIDE, I3) = R9;
    JUMP f_set;
f_new:                                  // a new note: the envelopes start from where they are
    R9 = 0;
    DM(ST_GLIDE, I3) = R9;
    R9 = 1;
    DM(ST_JUMP, I3) = R9;
    DM(ST_STAGE, I3) = R9;
    DM(ST_FSTAGE, I3) = R9;
f_set:
    DM(ST_NOTE, I3) = R12;
    R10 = 1;
    R9 = LSHIFT R8 BY -12;              // accent
    R9 = R9 AND R10;
    DM(ST_ACCENT, I3) = R9;
    R9 = LSHIFT R8 BY -11;              // tie: held into the next step
    R9 = R9 AND R10;
    DM(ST_TIED, I3) = R9;
    R9 = PASS R9;
    IF NE JUMP f_hold;
    R9 = LSHIFT R8 BY -7;               // the gate: (g + 1) sixteenths of a step
    R10 = 15;
    R9 = R9 AND R10;
    R9 = R9 + 1;
    R10 = GATE_UNIT;
    R9 = R9 * R10 (UUI);
    DM(ST_GTHR, I3) = R9;
    RTS;
f_hold:
    R9 = -1;
    DM(ST_GTHR, I3) = R9;
    RTS;

// ---- F9 = note R8's increment (0..127): SEMI[n - 12q] x 2^q, q = n x 2731 >> 15 (synthguy_inc). Uses R9-R11, I4.
g_inc:
    R9 = 2731;
    R9 = R9 * R8 (UUI);
    R9 = LSHIFT R9 BY -15;
    R10 = 12;
    R10 = R10 * R9 (UUI);
    R10 = R8 - R10;
    R11 = T_SGT + T_SEMI;
    R10 = R10 + R11;
    I4 = R10;
    F10 = DM(0, I4);                    // (DDR2)
    R11 = 1;
    R11 = LSHIFT R11 BY R9;
    F11 = FLOAT R11;
    F9 = F10 * F11;
    RTS;

// ---- F9 = DEC[R9 + R4, clamped to 0..SG_TIMES - 1] (a decay time with Decay's offset). Uses R9, R10, I4.
g_tdec:
    R9 = R9 + R4;
    R10 = 0;
    R9 = MAX(R9, R10);
    R10 = SG_TIMES - 1;
    R9 = MIN(R9, R10);
    R10 = T_SGT + T_DEC;
    R9 = R9 + R10;
    I4 = R9;
    F9 = DM(0, I4);                     // (DDR2)
    RTS;

// ---- F9 = wave R12 at phase F9 (0 saw, 1 square, 2 pulse at CO_PW, 3 triangle, else 0), as synthguy.c wave().
//      Uses F10, F11.
g_wave:
    R12 = PASS R12;
    IF NE JUMP gw1;
    F9 = F9 + F9;
    F10 = 1.0;
    F9 = F9 - F10;
    RTS;
gw1:
    R10 = 1;
    COMP(R12, R10);
    IF NE JUMP gw2;
    F10 = 0.5;
    F11 = 1.0;
    COMP(F9, F10);
    IF GE F11 = -F11;
    F9 = PASS F11;
    RTS;
gw2:
    R10 = 2;
    COMP(R12, R10);
    IF NE JUMP gw3;
    F10 = DM(CO_PW);
    F11 = 1.0;
    COMP(F9, F10);
    IF GE F11 = -F11;
    F9 = PASS F11;
    RTS;
gw3:
    R10 = 3;
    COMP(R12, R10);
    IF NE JUMP gw4;
    F10 = 0.5;
    F9 = F9 - F10;
    F9 = ABS F9;
    F10 = 4.0;
    F9 = F9 * F10;
    F10 = 1.0;
    F9 = F10 - F9;
    RTS;
gw4:
    R9 = 0;
    RTS;

// ---- F8 = 1.5 u - 0.5 u^3 of u = F8 clamped to +-1 (synthguy.c shape). Uses F9, F10.
g_shape:
    F9 = 1.0;
    F8 = CLIP F8 BY F9;
    F9 = F8 * F8;
    F9 = F9 * F8;
    F10 = 0.5;
    F9 = F9 * F10;
    F10 = 1.5;
    F10 = F8 * F10;
    F8 = F10 - F9;
    RTS;

// ---- F15 clamped to 0..1. Uses F8.
g_cl:
    F8 = 0.0;
    F15 = MAX(F15, F8);
    F8 = 1.0;
    F15 = MIN(F15, F8);
    RTS;

// ---- R7 = the note bank's directory value for Pattern R14 (R11 = the pattern's index), or 0 (the slot empty or not
// a note bank, or the value not a pattern inside its steps: nothing plays), as synthguy.c user_dir. Uses R2, R3,
// R6-R8, R10-R13 and I4; reads the slot's flag and at most seven samples (DDR2).
u_dir:
    R7 = 0;
    R8 = IR_FLAG + USER_SLOT - 1;
    I4 = R8;
    R8 = DM(0, I4);
    R8 = PASS R8;
    IF EQ RTS;
    I4 = USER_TOP;
    F8 = DM(0, I4);
    F10 = 0.5;
    COMP(F8, F10);
    IF NE RTS;
    F8 = DM(-1, I4);
    F10 = -0.5;
    COMP(F8, F10);
    IF NE RTS;
    F8 = DM(-2, I4);
    F10 = 6.0;
    COMP(F8, F10);
    IF NE RTS;
    F8 = DM(-3, I4);
    F10 = 1.0;
    COMP(F8, F10);
    IF NE RTS;
    F8 = DM(-4, I4);                    // the patterns: x 2, 1..20 (a NaN fails both compares), a whole number (R12)
    F10 = 2.0;
    F8 = F8 * F10;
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
    F8 = DM(-5, I4);                    // the steps: x 1024, 4..SG_MAX_STEPS, a whole number (R13)
    F10 = 1024.0;
    F8 = F8 * F10;
    F10 = 4.0;
    COMP(F8, F10);
    IF LT RTS;
    F10 = 1500.0;                       // SG_MAX_STEPS (asserted by synthguy_kernel.py)
    COMP(F8, F10);
    IF GT RTS;
    R13 = TRUNC F8;
    F10 = FLOAT R13;
    COMP(F10, F8);
    IF NE RTS;
    R11 = PASS R14;                     // Pattern mod the patterns
u_mod:
    COMP(R11, R12);
    IF LT JUMP u_val;
    R11 = R11 - R12;
    JUMP u_mod;
u_val:
    R10 = USER_TOP - SG_DIR;
    R10 = R10 - R11;
    I4 = R10;
    F8 = DM(0, I4);                     // its directory value, x 2^-21
    F10 = 0.0;
    COMP(F8, F10);
    IF LT RTS;
    F10 = 8.0;
    COMP(F8, F10);
    IF GE RTS;
    F10 = 2097152.0;
    F8 = F8 * F10;
    R2 = TRUNC F8;
    R10 = 511;
    R3 = R2 AND R10;                    // its length: 4..384, a multiple of 4
    R10 = 4;
    COMP(R3, R10);
    IF LT RTS;
    R10 = 384;
    COMP(R3, R10);
    IF GT RTS;
    R10 = 3;
    R10 = R3 AND R10;
    IF NE RTS;
    R6 = LSHIFT R2 BY -9;               // and it ends inside the steps
    R6 = R6 + R3;
    COMP(R6, R13);
    IF GT RTS;
    R7 = PASS R2;
    RTS;
