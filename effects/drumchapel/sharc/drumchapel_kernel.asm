// drumchapel_kernel.asm - Drum Chapel (a basic drum machine block) for the HX Effects SHARC. A port of
// effects/drumchapel/drumchapel.c; drumchapel_kernel.py checks it bit for bit against that reference in ssim
// and puts the .equ block, constants and tables at "EQUS".
//
// Conventions as the other kernels (effects/README.md): once per 16-sample block, I0 = the instance's
// DM block, I1 = 16 inputs, I2 = 16 outputs; R0-R15, I1-I4 and MODE1 come back unchanged; L1-L4 left
// 0; no hardware loops; DM(3, I0) never touched; only P_SLOT (12) written; state in one of NSLOTS
// claimed slots (no buffer anywhere else but T_KIT, this call's copy of its kit). Each voice's state: VW words from
// ST_V0, fields VS_*; the kit's words at T_KIT (copied each call from T_DKIT + kit x DK_WORDS, in DDR2), fields DK_*
// and, per definition, DV_* (VS_DEF: the offset of the one a voice plays, from the kit's first word).
//
// Knob words: DM(5) Time s/beat, DM(6) Pattern (int 0..19), DM(7) Kit (int 0..6), DM(8) Kick 0..1,
//             DM(9) Snare 0..1, DM(10) Hat 0..1, DM(11) Swing 0..1, DM(13) Level 0..1, DM(14) Groove (int 0..12).
//
// Groove 12, User: the user's bank in User IR slot USER_SLOT, read where it is in the IR store (drumchapel.h, "The
// user groove bank"; IR_FLAG, USER_TOP: sample j at USER_TOP - j). Each call with Groove on User checks the slot's
// flag and header and the pattern's directory value (u_dir), keeping a valid one in the slot (ST_UDIR) for the step
// to read as it reads the bank's; a step then reads its byte from the slot's sample (one read). Anything not valid
// plays Classic, as the reference does.
//
// The grooves are a read-only bank in DDR2 (inside Blob 0, at T_DIR; drumchapel.h): a directory word per
// Groove x Pattern, (first step << 9) | length, then the steps, four bytes to a word from T_STEPS. Read only
// when a step falls: the directory word and the step's word, two reads a sixteenth.
//
// The Acoustic kit's samples are a read-only table in DDR2 too, right after the bank (T_SAMP): 8-bit mu-law at
// 24 kHz, four to a word. A definition whose PD word is 0 is a sample (INC its first index, SWEEP its length, TLEV its
// gain); a voice playing one keeps a 16.16 position (VS_AGE) and step (VS_INC: 0x8000, or the tom's T_TSTEP) and
// plays samples i and i + 1 interpolated (two word reads, two decodes: g_at, g_mu), four while the hit before it
// fades out (VS_POS2, VS_INC2, VS_DEF2: the closed hat's choke of the open one), and stops at the sample's end.
//
// A call: the knobs; the tempo for the 16 samples (at most one step falls in a call: a sixteenth is at
// least 1,200 samples, swing delays one by at most a third), and that step's byte from the bank; then each
// sample: the step's hits, the noise, the four voices, the kit's drive and clip, Level, and the input added.

.equ PEYEN,    0x200000
.equ BDCST9,   0x400000

// EQUS

.section pm 0x0c4ef8

DRUMCHAPEL_ENTRY:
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
    R13 = SEED;                         // reset(): the noise's seed; step 0 due on the first sample
    DM(ST_RND, I3) = R13;
    R13 = 1;
    DM(ST_PEND, I3) = R13;
    R13 = 16;                           // a Classic bar until the first step reads its groove
    DM(ST_LEN, I3) = R13;
    R13 = DK_V0;                        // DEF2 holds an offset: the C's def2 = 0 (the kick) is DK_V0, which a
    DM(ST_V0 + VS_DEF2, I3) = R13;      // ringing synthesised hit fades as a sample if Kit turns sampled mid-hit
    DM(ST_V0 + VW + VS_DEF2, I3) = R13;
    DM(ST_V0 + 2 * VW + VS_DEF2, I3) = R13;
    DM(ST_V0 + 3 * VW + VS_DEF2, I3) = R13;
    R13 = NOCACHE;                      // and that fading hit's decoded samples: none yet (0 would claim sample 0)
    DM(ST_V0 + VS_CI2, I3) = R13;
    DM(ST_V0 + VW + VS_CI2, I3) = R13;
    DM(ST_V0 + 2 * VW + VS_CI2, I3) = R13;
    DM(ST_V0 + 3 * VW + VS_CI2, I3) = R13;
c_have:
    DM(S_LAST, I3) = R9;

    // ---- knobs (clamped as fx_param_clamp does, finite values)
    F0 = DM(5, I0);                     // Time 0.1..4 s -> BPM x 100 (click_bpm100) x 4 = inc (R0)
    R8 = K_TMIN;
    F0 = MAX(F0, F8);
    F8 = 4.0;
    F0 = MIN(F0, F8);
    F8 = 384000.0;
    F0 = F0 * F8;
    F8 = 0.5;
    F0 = F0 + F8;
    R9 = TRUNC F0;                      // p, eighth-samples
    R10 = LSHIFT R9 BY -1;              // (NUM + p/2) / p, unsigned shift-and-subtract; the quotient
    R8 = BPM100_NUM;                    // (at most 60,000) has 16 bits, so the top 16 bits of the
    R8 = R8 + R10;                      // dividend start as the remainder (under p: p >= 38,400)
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
    R0 = LSHIFT R0 BY 2;

    F15 = DM(11, I0);                   // Swing -> the odd steps' threshold (R1)
    CALL g_cl;
    F8 = 96000000.0;
    F15 = F15 * F8;
    R1 = TRUNC F15;

    R5 = DM(7, I0);                     // Kit 0..6 -> its words (R5)
    R8 = 0;
    R5 = MAX(R5, R8);
    R8 = KITMAX;
    R5 = MIN(R5, R8);
    R8 = DK_WORDS;
    R5 = R5 * R8 (UUI);
    R8 = T_DKIT;
    R5 = R5 + R8;
    I4 = R5;                            // (DDR2) its words -> T_KIT, this call's copy (the seven kits stay out of
    R12 = I3;                           // the overlay data swapped in on every call)
    I3 = T_KIT;
    R8 = DK_WORDS;
k_copy:
    R9 = DM(I4, 1);
    DM(I3, 1) = R9;
    R8 = R8 - 1;
    IF NE JUMP k_copy;
    I3 = R12;
    R5 = T_KIT;

    F15 = DM(13, I0);                   // Level (F4)
    CALL g_cl;
    F4 = PASS F15;

    R14 = DM(6, I0);                    // Pattern 0..19, Groove 0..12 -> their directory word's address (R14)
    R8 = 0;
    R14 = MAX(R14, R8);
    R8 = 19;
    R14 = MIN(R14, R8);
    R9 = DM(14, I0);
    R8 = 0;
    R9 = MAX(R9, R8);
    R8 = USER_GROOVE;
    R9 = MIN(R9, R8);
    R15 = 0;                            // 1: the steps are the user's (in the IR slot)
    COMP(R9, R8);
    IF NE JUMP g_bank;
    CALL u_dir;                         // User: R7 its directory value for this pattern, 0 to play Classic
    R9 = 0;
    R7 = PASS R7;
    IF EQ JUMP g_bank;
    DM(ST_UDIR, I3) = R7;
    R14 = ST_UDIR;
    R8 = I3;
    R14 = R14 + R8;                     // the directory word is the slot's copy
    R15 = 1;
    JUMP g_done;
g_bank:
    R8 = 20;
    R9 = R9 * R8 (UUI);
    R14 = R14 + R9;
    R8 = T_DIR;
    R14 = R14 + R8;
g_done:

    // ---- the tempo for this call: which sample (if any) a step fires on, and its byte -> R2 = count << 8 | byte
    R8 = DM(ST_ACC, I3);
    R9 = DM(ST_STEP, I3);
    R10 = DM(ST_PEND, I3);
    R13 = DM(ST_LEN, I3);
    R2 = 0;
    R12 = PERIOD;
    R6 = 16;
p_loop:
    R10 = PASS R10;
    IF EQ JUMP p_adv;
    R11 = 1;
    R11 = R11 AND R9;
    IF NE R11 = PASS R1;                // odd steps wait for the swing
    COMPU(R8, R11);
    IF LT JUMP p_adv;
    I4 = R14;                           // the step falls: its groove's length (R13) and first step,
    R11 = DM(0, I4);                    // (DDR2) the directory word
    R10 = 511;
    R13 = R11 AND R10;
    R11 = LSHIFT R11 BY -9;
p_mod:                                  // the step mod the length (a groove changed mid-play continues there)
    COMP(R9, R13);
    IF LT JUMP p_byte;
    R9 = R9 - R13;
    JUMP p_mod;
p_byte:
    R11 = R11 + R9;                     // its byte: the step's index in the bank -> word, byte in it
    R15 = PASS R15;
    IF NE JUMP p_user;
    R3 = LSHIFT R11 BY -2;
    R10 = T_STEPS;
    R3 = R3 + R10;
    I4 = R3;
    R3 = DM(0, I4);                     // (DDR2) four steps
    R10 = 3;
    R11 = R11 AND R10;
    R11 = LSHIFT R11 BY 3;
    R11 = -R11;
    R3 = LSHIFT R3 BY R11;
    R10 = 255;
    R3 = R3 AND R10;
p_tail:
    R2 = LSHIFT R6 BY 8;
    R2 = R2 OR R3;
    R10 = 0;
p_adv:
    R8 = R8 + R0;
    COMP(R8, R12);
    IF LT JUMP p_next;
    R8 = R8 - R12;
    R9 = R9 + 1;                        // the next step, wrapping at the groove's length
    COMP(R9, R13);
    IF GE R9 = R9 - R9;
    R10 = 1;
p_next:
    R6 = R6 - 1;
    IF NE JUMP p_loop;
    DM(ST_ACC, I3) = R8;
    DM(ST_STEP, I3) = R9;
    DM(ST_PEND, I3) = R10;
    DM(ST_LEN, I3) = R13;

    // ---- the samples
    R0 = R2;
    R6 = 16;
s_loop:
    R8 = LSHIFT R0 BY -8;
    COMP(R8, R6);
    IF NE JUMP s_noise;

    // ---- the step's hits (R11 = its byte: bit v = voice v; the hat open; the tom's pitch in bits 5-6)
    F15 = DM(8, I0);                    // the voices' knobs: F7 kick, F1 snare, F12 hat; the tom the kick's
    CALL g_cl;
    F7 = PASS F15;
    F15 = DM(9, I0);
    CALL g_cl;
    F1 = PASS F15;
    F15 = DM(10, I0);
    CALL g_cl;
    F12 = PASS F15;
    R11 = 255;
    R11 = R0 AND R11;
    R14 = DO_HAT;                       // the hat's definition (R14): closed, or open
    R9 = B_OPEN;
    R9 = R11 AND R9;
    IF EQ JUMP h_closed;
    R14 = DO_OPEN;
h_closed:
    R9 = LSHIFT R11 BY -5;              // (B_PITCH) the tom's rate x (F15), from its pitch
    R10 = 3;
    R9 = R9 AND R10;
    R10 = T_TUNE;
    R9 = R9 + R10;
    I4 = R9;
    F15 = DM(0, I4);
    MODIFY(I3, ST_V0);
    R13 = 0;
h_loop:
    R8 = 1;
    R8 = R8 AND R11;
    IF EQ JUMP h_next;
    R9 = DV_WORDS;                      // its definition: DK_V0 + voice x DV_WORDS, the hat's R14
    R9 = R9 * R13 (UUI);
    R10 = DK_V0;
    R9 = R9 + R10;
    R10 = 2;
    COMP(R13, R10);
    IF EQ R9 = PASS R14;
    F2 = 1.0;                           // its rate x: 1, the tom's F15
    R10 = 3;
    COMP(R13, R10);
    IF EQ F2 = PASS F15;
    R10 = R9 + R5;
    I4 = R10;
    R10 = DM(DV_PD, I4);                // PD 0: a sample
    R10 = PASS R10;
    IF EQ JUMP h_samp;
    DM(VS_DEF, I3) = R9;
    DM(VS_TUNE, I3) = F2;
    R8 = NOCACHE;
    DM(VS_CI, I3) = R8;
    F8 = DM(DV_TLEV, I4);
    F8 = F8 * F7, F9 = DM(DV_NLEV, I4);
    F9 = F9 * F7, DM(VS_TE, I3) = F8;
    R8 = R8 - R8, DM(VS_NE, I3) = F9;
    DM(VS_PH, I3) = R8;
    DM(VS_PH2, I3) = R8;
    DM(VS_AGE, I3) = R8;
    DM(VS_LP, I3) = R8;
    F8 = 1.0;
    DM(VS_PE, I3) = F8;
h_next:
    R11 = LSHIFT R11 BY -1;
    F8 = PASS F7;                       // the levels turn: kick, snare, hat, then the kick's for the tom
    F7 = PASS F1;
    F1 = PASS F12;
    F12 = PASS F8;
    MODIFY(I3, VW);
    R13 = R13 + 1;
    R10 = 4;
    COMP(R13, R10);
    IF LT JUMP h_loop;
    MODIFY(I3, -VEND);

    // ---- the noise (F2), held for HOLD samples
s_noise:
    I4 = R5;
    R8 = DM(ST_HCNT, I3);
    R8 = PASS R8, R9 = DM(ST_RND, I3);
    IF NE JUMP n_hold;
    R10 = LSHIFT R9 BY 13;              // xorshift32
    R9 = R9 XOR R10;
    R10 = LSHIFT R9 BY -17;
    R9 = R9 XOR R10;
    R10 = LSHIFT R9 BY 5;
    R9 = R9 XOR R10;
    DM(ST_RND, I3) = R9;
n_hold:
    R8 = R8 + 1;
    R10 = DM(DK_HOLD, I4);
    COMP(R8, R10);
    IF GE R8 = R8 - R8;
    DM(ST_HCNT, I3) = R8;
    R9 = LSHIFT R9 BY -8;
    R10 = -23;
    F2 = FLOAT R9 BY R10;
    F8 = 1.0;
    F2 = F2 - F8;

    // ---- the voices: F3 = their sum; R13 = the voice, I3 its state, I4 its definition's words
    F14 = DM(DK_TDRIVE, I4);
    R15 = DM(DK_GATE, I4);
    MODIFY(I3, ST_V0);
    R3 = 0;
    R13 = 0;
    R7 = K_SILENT;
v_loop:
    F8 = DM(VS_TE, I3);
    F9 = DM(VS_NE, I3);
    F10 = MAX(F8, F9);
    COMP(F10, F7);
    IF LT JUMP v_next;                  // silent: the voice has stopped
    R10 = DM(VS_DEF, I3);
    R10 = R10 + R5;
    I4 = R10;
    R10 = DM(DV_PD, I4);                // PD 0: a sample
    R10 = PASS R10;
    IF EQ JUMP v_samp;
    F12 = F2 * F9;                      // u, the filter's input
    R10 = 2;
    COMP(R13, R10);
    IF EQ JUMP v_metal;
    F8 = DM(VS_PE, I3);                 // kick, snare: the pitch envelope, the rate (F8), the phase
    F9 = DM(DV_PD, I4);
    F8 = F8 * F9, F9 = DM(DV_SWEEP, I4);
    F8 = F9 * F8, DM(VS_PE, I3) = F8;
    F9 = DM(DV_INC, I4);
    F8 = F9 + F8, F9 = DM(VS_TUNE, I3);
    F8 = F8 * F9, F9 = DM(VS_PH, I3);   // x tune: x 1 (exactly the same) but for the tom
    F9 = F9 + F8;
    F10 = 1.0;
    COMP(F9, F10);
    IF GE F9 = F9 - F10;
    DM(VS_PH, I3) = F9;
    CALL g_sin;
    R10 = 1;
    COMP(R13, R10);
    IF NE JUMP v_shape;
    F1 = PASS F9;                       // snare: the second mode
    R10 = K_R2;
    F8 = F8 * F10, F9 = DM(VS_PH2, I3);
    F9 = F9 + F8;
    F10 = 1.0;
    COMP(F9, F10);
    IF GE F9 = F9 - F10;
    DM(VS_PH2, I3) = F9;
    CALL g_sin;
    F10 = DM(DK_M2 - DK_V0 - DV_WORDS, I4);
    F9 = F10 * F9;
    F9 = F1 + F9;
    JUMP v_shape;
v_metal:
    F8 = PASS F8;                       // hat: no metal (TLEV 0), nothing to add
    IF EQ JUMP v_filt;
    R8 = DM(VS_AGE, I3);                // six squares, phase = age x increment
    R1 = I4;
    I4 = T_METAL;
    R9 = 0;
    R10 = DMETAL;
v_m:
    R11 = DM(I4, 1);
    R11 = R11 * R8 (UUI);
    R11 = LSHIFT R11 BY -31;
    R9 = R9 + R11;
    R10 = R10 - 1;
    IF NE JUMP v_m;
    I4 = R1;
    F9 = FLOAT R9;
    R10 = K_THIRD;
    F9 = F9 * F10;
    F10 = 1.0;
    F9 = F9 - F10;
v_shape:
    F9 = F9 * F14;                      // x TDRIVE, clipped, x the tone envelope
    F10 = 1.0;
    F9 = CLIP F9 BY F10, F10 = DM(VS_TE, I3);
    F9 = F9 * F10;
    R10 = 2;
    COMP(R13, R10);
    IF NE JUMP v_tone;
    F12 = F12 + F9;                     // the metal goes through the filter
    JUMP v_filt;
v_tone:
    F3 = F3 + F9;
v_filt:
    F8 = DM(DV_NF, I4);                 // the one-pole: its lowpass (NF > 0) or highpass (NF < 0)
    F9 = DM(VS_LP, I3);
    F10 = F12 - F9;
    F11 = ABS F8;
    F10 = F11 * F10;
    F9 = F9 + F10;
    F8 = PASS F8, DM(VS_LP, I3) = F9;
    IF LT F9 = F12 - F9;
    F3 = F3 + F9, F8 = DM(VS_TE, I3);   // the envelopes; after GATE samples the noise's release
    F9 = DM(DV_TD, I4);
    F8 = F8 * F9, R10 = DM(VS_AGE, I3);
    R10 = R10 + 1, DM(VS_TE, I3) = F8;
    COMP(R10, R15), DM(VS_AGE, I3) = R10;
    F9 = DM(DV_ND, I4);
    R11 = K_GATE;
    IF GT F9 = PASS F11;
    F10 = DM(VS_NE, I3);
    F10 = F10 * F9;
    DM(VS_NE, I3) = F10;
v_next:
    MODIFY(I3, VW);
    R13 = R13 + 1;
    R10 = 4;
    COMP(R13, R10);
    IF LT JUMP v_loop;
    MODIFY(I3, -VEND);

    // ---- the kit's drive, clip and level, Level, the input added
    I4 = R5;
    F8 = DM(DK_DRIVE, I4);
    F3 = F3 * F8;
    F8 = 1.0;
    F3 = CLIP F3 BY F8;
    F8 = 1.5;
    F8 = F8 * F3;
    F9 = 0.5;
    F9 = F9 * F3;
    F9 = F9 * F3;
    F9 = F9 * F3;
    F3 = F8 - F9, F8 = DM(DK_COMP, I4);
    F3 = F3 * F8, R7 = DM(I1, 1);       // x; not finite -> 0
    F3 = F3 * F4;
    R8 = 0x7F800000;
    R9 = R7 AND R8;
    COMP(R9, R8);
    IF EQ R7 = R7 - R7;
    F7 = F7 + F3;
    DM(I2, 1) = F7;
    R6 = R6 - 1;
    IF NE JUMP s_loop;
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

// ---- a sampled voice's hit (from h_loop; R9 its definition's offset, I4 its words, F7 its knob's level): the
//      sounding hit becomes the fading one, from where it is (NE its level, falling by PE = NE / 64 a sample; POS2,
//      INC2, DEF2 its place, step and definition); the new one from 0 at TLEV x F7, its step 0x8000 or the tom's
h_samp:
    R10 = DM(VS_DEF, I3);
    DM(VS_DEF2, I3) = R10;
    DM(VS_DEF, I3) = R9;
    DM(VS_TUNE, I3) = F2;
    F8 = DM(VS_TE, I3);
    R10 = DM(VS_AGE, I3);
    DM(VS_NE, I3) = F8;
    DM(VS_POS2, I3) = R10;
    R10 = DM(VS_INC, I3);
    DM(VS_INC2, I3) = R10;
    R10 = DM(VS_CI, I3);                // its decoded samples go with it
    DM(VS_CI2, I3) = R10;
    R10 = DM(VS_CA, I3);
    DM(VS_CA2, I3) = R10;
    R10 = DM(VS_CB, I3);
    DM(VS_CB2, I3) = R10;
    R10 = NOCACHE;
    DM(VS_CI, I3) = R10;
    R10 = K_XF;
    F8 = F8 * F10;
    DM(VS_PE, I3) = F8;
    F8 = DM(DV_TLEV, I4);
    F8 = F8 * F7;
    DM(VS_TE, I3) = F8;
    R8 = 0;
    DM(VS_AGE, I3) = R8;
    R8 = 0x8000;
    R10 = 3;
    COMP(R13, R10);
    IF NE JUMP h_sinc;
    R10 = LSHIFT R0 BY -5;              // the tom: its pitch (the byte's bits 5-6) -> its step
    R8 = 3;
    R10 = R10 AND R8;
    R8 = T_TSTEP;
    R10 = R10 + R8;
    I4 = R10;
    R8 = DM(0, I4);
h_sinc:
    DM(VS_INC, I3) = R8;
    JUMP h_next;

// ---- a sampled voice (from v_loop; I4 its definition: INC its first index, SWEEP its length): the hit at its
//      position x TE while the position is inside it (then TE = 0: the voice stops); the hit before it at POS2 x NE
//      while NE > 0, its definition DEF2 a sample and POS2 inside it, NE falling by PE
v_samp:
    R8 = DM(VS_AGE, I3);
    R11 = DM(DV_INC, I4);
    R12 = DM(DV_SWEEP, I4);
    R9 = LSHIFT R8 BY -16;
    COMPU(R9, R12);
    IF GE JUMP vs_end;
    R10 = DM(VS_INC, I3);
    R10 = R8 + R10;
    DM(VS_AGE, I3) = R10;
    CALL g_at;
    F10 = DM(VS_TE, I3);
    F9 = F9 * F10;
    F3 = F3 + F9;
    JUMP vs_old;
vs_end:
    R8 = 0;
    DM(VS_TE, I3) = R8;
vs_old:
    F8 = DM(VS_NE, I3);
    F8 = PASS F8;
    IF LE JUMP vs_off;
    R10 = DM(VS_DEF2, I3);
    R10 = R10 + R5;
    I4 = R10;
    R10 = DM(DV_PD, I4);
    R10 = PASS R10;
    IF NE JUMP vs_off;
    R11 = DM(DV_INC, I4);
    R12 = DM(DV_SWEEP, I4);
    R8 = DM(VS_POS2, I3);
    R9 = LSHIFT R8 BY -16;
    COMPU(R9, R12);
    IF GE JUMP vs_off;
    R10 = DM(VS_INC2, I3);
    R10 = R8 + R10;
    DM(VS_POS2, I3) = R10;
    MODIFY(I3, VS_CI2 - VS_CI);         // its own decoded samples
    CALL g_at;
    MODIFY(I3, VS_CI - VS_CI2);
    F10 = DM(VS_NE, I3);
    F9 = F9 * F10;
    F3 = F3 + F9;
    F8 = DM(VS_PE, I3);
    F10 = F10 - F8;
    DM(VS_NE, I3) = F10;
    JUMP v_next;
vs_off:
    R8 = 0;
    DM(VS_NE, I3) = R8;
    JUMP v_next;

// ---- F9 = a sampled hit at 16.16 position R8 (R9 = R8 >> 16, inside it; R11 its first index, R12 its length):
//      a + (b - a) x f, a = sample i, b = sample i + 1 (0 past the hit's end), f = (R8 & 0xFFFF) / 65536, as
//      drumchapel_sample_at. a and b are kept decoded (VS_CI = i, VS_CA, VS_CB: a step under one sample uses each i
//      at least twice, so one decode a 24 kHz sample, none in between); a hit sets VS_CI to NOCACHE. Uses R1,
//      R8-R12, I4.
g_at:
    R8 = LSHIFT R8 BY 16;
    R8 = LSHIFT R8 BY -16;
    R1 = -16;
    F8 = FLOAT R8 BY R1;                // f
    R10 = DM(VS_CI, I3);
    COMP(R9, R10);
    IF EQ JUMP g_mix;                   // the same i: a and b kept
    R12 = R11 + R12;                    // the hit's end, in the table
    R11 = R11 + R9;                     // sample i, in the table
    R10 = R10 + 1;
    COMP(R9, R10);
    DM(VS_CI, I3) = R9;
    IF NE JUMP g_two;
    F10 = DM(VS_CB, I3);                // the next i: a is the old b
    JUMP g_newb;
g_two:
    R10 = PASS R11;
    CALL g_mu;
g_newb:
    DM(VS_CA, I3) = F10;
    R10 = R11 + 1;
    COMPU(R10, R12);
    IF GE JUMP g_b0;
    CALL g_mu;
    JUMP g_bs;
g_b0:
    R10 = 0;
g_bs:
    DM(VS_CB, I3) = F10;
g_mix:
    F10 = DM(VS_CA, I3);
    F12 = DM(VS_CB, I3);
    F12 = F12 - F10;
    F12 = F12 * F8;
    F9 = F10 + F12;
    RTS;

// ---- F10 = sample R10 of the table (DDR2): byte R10 % 4 of word T_SAMP + R10 / 4, a mu-law code decoded as
//      drumchapel_ulaw (v = its bits inverted; t = ((v & 15) << 3 | 0x84) << (v >> 4 & 7); +-(t - 0x84) / 32768,
//      negative when v & 0x80). Uses R1, R9, R10, I4.
g_mu:
    R1 = LSHIFT R10 BY -2;
    R9 = T_SAMP;
    R1 = R1 + R9;
    I4 = R1;
    R1 = DM(0, I4);                     // (DDR2) four samples
    R10 = LSHIFT R10 BY 30;
    R10 = LSHIFT R10 BY -27;            // 8 x (R10 % 4)
    R10 = -R10;
    R1 = LSHIFT R1 BY R10;
    R1 = NOT R1;
    R1 = LSHIFT R1 BY 24;               // v at the top: its sign bit 31, exponent 28-30, mantissa 24-27
    R10 = LSHIFT R1 BY 4;
    R10 = LSHIFT R10 BY -25;            // mantissa << 3
    R9 = 0x84;
    R10 = R10 + R9;
    R9 = LSHIFT R1 BY 1;
    R9 = LSHIFT R9 BY -29;            // exponent
    R10 = LSHIFT R10 BY R9;
    R9 = 0x84;
    R10 = R10 - R9;
    R1 = PASS R1;
    IF LT R10 = -R10;
    R9 = -15;
    F10 = FLOAT R10 BY R9;
    RTS;

// ---- F9 = the parabolic sine of the phase F9 (sine_p). Uses F10, F11.
g_sin:
    F10 = 0.5;
    F9 = F9 - F10;
    F10 = ABS F9;
    F11 = 16.0;
    F10 = F10 * F11;
    F11 = 8.0;
    F10 = F11 - F10;
    F9 = F9 * F10;
    RTS;

// ---- F15 clamped to 0..1. Uses F8.
g_cl:
    F8 = 0.0;
    F15 = MAX(F15, F8);
    F8 = 1.0;
    F15 = MIN(F15, F8);
    RTS;

// ---- the user bank's step i (R11): byte i - 3q of sample DCU_STEPS + q, q = i / 3 = i x 43691 >> 17; 0 when the
// sample is not a value 0 <= v < 8 (drumchapel.c user_step). Back to p_tail with the byte in R3. Uses R3, R10, R11.
p_user:
    R3 = 43691;
    R3 = R3 * R11 (UUI);
    R3 = LSHIFT R3 BY -17;
    R10 = R3 + R3;
    R10 = R10 + R3;
    R11 = R11 - R10;
    R10 = USER_TOP - DCU_STEPS;
    R10 = R10 - R3;
    I4 = R10;
    F3 = DM(0, I4);                     // (DDR2) three steps
    F10 = 0.0;
    COMP(F3, F10);
    IF LT JUMP p_ubad;
    F10 = 8.0;
    COMP(F3, F10);
    IF GE JUMP p_ubad;
    F10 = 2097152.0;
    F3 = F3 * F10;
    R3 = TRUNC F3;
    R11 = LSHIFT R11 BY 3;
    R11 = -R11;
    R3 = LSHIFT R3 BY R11;
    R10 = 255;
    R3 = R3 AND R10;
    JUMP p_tail;
p_ubad:
    R3 = 0;
    JUMP p_tail;

// ---- Groove = User: R7 = the user bank's directory value for Pattern R14, or 0 (the slot empty or not a groove
// bank, or the value not a groove inside its steps: play Classic), as drumchapel.c user_dir. Uses R2, R3, R6, R7,
// R8, R10-R13 and I4; reads the slot's flag and at most seven samples (DDR2).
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
    F10 = 5.0;
    COMP(F8, F10);
    IF NE RTS;
    F8 = DM(-3, I4);
    F10 = 1.0;
    COMP(F8, F10);
    IF NE RTS;
    F8 = DM(-4, I4);                    // the loops: x 2, 1..20 (a NaN fails both compares), a whole number (R12)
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
    F8 = DM(-5, I4);                    // the steps: x 1024, 4..DCU_MAX_STEPS, a whole number (R13)
    F10 = 1024.0;
    F8 = F8 * F10;
    F10 = 4.0;
    COMP(F8, F10);
    IF LT RTS;
    F10 = 6057.0;                       // DCU_MAX_STEPS (asserted by drumchapel_kernel.py)
    COMP(F8, F10);
    IF GT RTS;
    R13 = TRUNC F8;
    F10 = FLOAT R13;
    COMP(F10, F8);
    IF NE RTS;
    R11 = PASS R14;                     // Pattern mod the loops
u_mod:
    COMP(R11, R12);
    IF LT JUMP u_val;
    R11 = R11 - R12;
    JUMP u_mod;
u_val:
    R10 = USER_TOP - DCU_DIR;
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
    R3 = R2 AND R10;                    // its length: 4..DRUMCHAPEL_MAX_STEPS, a multiple of 4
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
