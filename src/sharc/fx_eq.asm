// fx_eq.asm - a 10-band graphic EQ on what the FX Loop and Return blocks bring back, HX Effects 3.80.0
// (tools/fxeq_patch.py).
//
// The same wrapper idea as fx_gate.asm: the return reader (primitive 0x2618) enters ENTRY_EQ, which runs whatever the
// reader's record entered before (PREV: the gate's wrapper, or the stock reader), then filters the 16 samples at I2 in
// place, before the block's Return level and Mix. CTRL_EQ takes the reader's control calls: pids EQ_PID..EQ_PID+9
// (the ten band gains in dB, from tools/fxeq_patch.py's parameter-map writers) set that band's filter for the reader's
// jack; every other pid goes to PREV_CTRL with its arguments untouched.
//
// The bands are the stock 10 Band Graphic's (its model blob's start-up values): peaking filters at 31.25, 63.5, 125,
// 250, 500 Hz, 1, 2, 4, 8 kHz with Q 1.4, and a high shelf at 12 kHz with Q 0.707 (the knob named 16kHz), +-15 dB.
// Coefficients are the RBJ cookbook's (48 kHz), computed here from each band's cos w0 and alpha (E_K) and
// A = 10^(dB / 40) (EXP2, a polynomial within 4e-7). Filtering is direct form I, 16 samples a band.
//
// The table: one entry a jack (4..7 = Return 1..4; stereo blocks have a reader a side, so a jack each), E_JW words,
// 10 band records of 9 words {b0, b1, b2, -a1, -a2, x1, x2, y1, y2} (a0 = 1). A band whose b0 word is 0 is flat: it is
// skipped, so 0 dB (and a block whose knobs have not arrived) passes the samples bit for bit. Setting a band flat
// clears its record, so it starts from rest when it is set again.
//
// Registers: the process entry uses R0..R2, R4..R12, R14, R15 (F-registers of those), and I4/L4 (stock kernels change all of R0-R15, I4,
// L4); I0..I3, the M registers, MODE1 and the loop and PC stacks are left as found (one DO loop, no nesting). The
// control function is called as a C function (pid R4, a pointer to the value R8, the reader's state pointer as the
// first word at R12): it saves the C-preserved registers it uses (R3, R5..R7, R9..R11, R13, R14) in E_SAVE and restores
// them.

.equ PREV,      PREV_ENTRY              // what the reader's record entered before (gate wrapper or stock reader)
.equ PREV_CTRL, PREV_CTRL_FN            // and its control function
.equ EQ_PID,    EQ_PID_BASE             // the ten band gains: pids EQ_PID..EQ_PID+9
.equ NB,        10
.equ E_JW,      128                     // words a jack (10 x 9 used)
.equ L40,       0x3DAA152D              // log2(10) / 40: dB -> log2(A)
.equ ONE,       0x3F800000
.equ TWO,       0x40000000
.equ P6, 0x39244F6F                     // 2^f on [-1, 1]: c6 f^6 + ... + c0
.equ P5, 0x3AB24B6E
.equ P4, 0x3C1D8E5C
.equ P3, 0x3D634A1E
.equ P2, 0x3E75FE06
.equ P1, 0x3F317234
.equ P0, 0x3F800000

.section dm EQ_TAB_BASE
E_TAB:  .space 512                      // jacks 4..7: 4 entries of E_JW words (written by CTRL_EQ before use)

.section dm EQ_DM_BASE
E_K:    .word K_WORDS                   // per band {cos w0, alpha}, from tools/fxeq_patch.py
E_SAVE: .space 10

.section pm EQ_PM_BASE
ENTRY_EQ:
    CALL PREV;
    L4 = 0;
    R0 = DM(0, I0);                     // the jack
    R1 = 4;
    R0 = R0 - R1;
    IF LT JUMP e_out;                   // not a return jack: as before
    R1 = 3;
    COMP(R0, R1);
    IF GT JUMP e_out;
    R0 = LSHIFT R0 BY 7;
    R1 = E_TAB;
    R14 = R0 + R1;                      // this jack's first band
    R15 = NB;
e_band:
    I4 = R14;
    R0 = DM(0, I4);                     // b0: 0 = flat, skipped
    R0 = PASS R0;
    IF EQ JUMP e_next;
    F8 = DM(0, I4);
    F9 = DM(1, I4);
    F10 = DM(2, I4);
    F11 = DM(3, I4);
    F12 = DM(4, I4);
    F4 = DM(5, I4);                     // x1
    F5 = DM(6, I4);                     // x2
    F6 = DM(7, I4);                     // y1
    F7 = DM(8, I4);                     // y2
    I4 = I2;
    LCNTR = 16, DO e_s UNTIL LCE;
      F0 = DM(0, I4);
      F1 = F0 * F8;
      F2 = F4 * F9;
      F1 = F1 + F2;
      F2 = F5 * F10;
      F1 = F1 + F2;
      F2 = F6 * F11;
      F1 = F1 + F2;
      F2 = F7 * F12;
      F1 = F1 + F2;
      F5 = PASS F4;
      F4 = PASS F0;
      F7 = PASS F6;
      F6 = PASS F1;
e_s:  DM(I4, 1) = F1;
    I4 = R14;
    DM(5, I4) = F4;
    DM(6, I4) = F5;
    DM(7, I4) = F6;
    DM(8, I4) = F7;
e_next:
    R0 = 9;
    R14 = R14 + R0;
    R15 = R15 - 1;
    IF NE JUMP e_band;
e_out:
    RTS;

// 2^F0 -> F0, |F0| <= 2. Uses R1, R2, R3.
EXP2:
    R1 = FIX F0;                        // n (nearest or truncated: the polynomial covers [-1, 1])
    F2 = FLOAT R1;
    F0 = F0 - F2;                       // f
    R3 = P6;
    F3 = F3 * F0;
    R2 = P5;
    F3 = F3 + F2;
    F3 = F3 * F0;
    R2 = P4;
    F3 = F3 + F2;
    F3 = F3 * F0;
    R2 = P3;
    F3 = F3 + F2;
    F3 = F3 * F0;
    R2 = P2;
    F3 = F3 + F2;
    F3 = F3 * F0;
    R2 = P1;
    F3 = F3 + F2;
    F3 = F3 * F0;
    R2 = P0;
    F3 = F3 + F2;
    R1 = LSHIFT R1 BY 23;
    R0 = R3 + R1;                       // times 2^n: n added to the exponent
    RTS;

// 1 / F0 -> F0 (RECIPS and two Newton steps). Uses R1, R8, R14.
RECIP:
    F1 = RECIPS F0;
    R8 = TWO;
    F14 = F1 * F0;
    F14 = F8 - F14;
    F1 = F1 * F14;
    F14 = F1 * F0;
    F14 = F8 - F14;
    F0 = F1 * F14;
    RTS;

CTRL_EQ:
    R2 = EQ_PID;
    R2 = R4 - R2;                       // the band
    IF LT JUMP PREV_CTRL;
    R1 = 9;
    COMP(R2, R1);
    IF GT JUMP PREV_CTRL;
    I4 = R8;
    R8 = DM(0, I4);                     // the gain in dB (a float)
    I4 = R12;
    R0 = DM(0, I4);
    I4 = R0;
    R0 = DM(0, I4);                     // the reader's jack
    R1 = 4;
    R0 = R0 - R1;
    IF LT JUMP ec_ret;
    R1 = 3;
    COMP(R0, R1);
    IF GT JUMP ec_ret;
    R0 = LSHIFT R0 BY 7;
    R1 = E_TAB;
    R0 = R0 + R1;
    R1 = LSHIFT R2 BY 3;
    R1 = R1 + R2;                       // 9 x band
    R12 = R0 + R1;                      // the band's record
    I4 = E_SAVE;
    DM(0, I4) = R3;
    DM(1, I4) = R5;
    DM(2, I4) = R6;
    DM(3, I4) = R7;
    DM(4, I4) = R9;
    DM(5, I4) = R10;
    DM(6, I4) = R11;
    DM(7, I4) = R13;
    DM(8, I4) = R14;
    R13 = R2;                           // the band
    F8 = PASS F8;
    IF NE JUMP ec_set;
    I4 = R12;                           // 0 dB: flat, the record cleared
    R0 = 0;
    DM(0, I4) = R0;
    DM(1, I4) = R0;
    DM(2, I4) = R0;
    DM(3, I4) = R0;
    DM(4, I4) = R0;
    DM(5, I4) = R0;
    DM(6, I4) = R0;
    DM(7, I4) = R0;
    DM(8, I4) = R0;
    JUMP ec_rest;
ec_set:
    R0 = E_K;
    R1 = LSHIFT R13 BY 1;
    R0 = R0 + R1;
    I4 = R0;
    F9 = DM(0, I4);                     // cos w0
    F10 = DM(1, I4);                    // alpha
    R0 = L40;
    F11 = F8 * F0;                      // log2 A
    F0 = PASS F11;
    CALL EXP2;
    F5 = PASS F0;                       // A
    R0 = 9;
    COMP(R13, R0);
    IF EQ JUMP ec_shelf;
    F0 = -F11;
    CALL EXP2;                          // 1 / A
    F6 = F10 * F0;                      // alpha / A
    F7 = F10 * F5;                      // alpha A
    R0 = ONE;
    F1 = F0 + F6;                       // a0
    F0 = PASS F1;
    CALL RECIP;
    F3 = PASS F0;                       // 1 / a0
    R0 = ONE;
    F1 = F0 + F7;
    F1 = F1 * F3;                       // b0
    R0 = ONE;
    F2 = F0 - F7;
    F2 = F2 * F3;                       // b2
    R0 = ONE;
    F6 = F6 - F0;
    F6 = F6 * F3;                       // -a2 = (alpha / A - 1) / a0
    F9 = F9 + F9;
    F9 = F9 * F3;                       // -a1 = 2 cos w0 / a0
    F7 = -F9;                           // b1 = -2 cos w0 / a0
    JUMP ec_store;
ec_shelf:
    R0 = 0x3F000000;                    // 1/2
    F0 = F11 * F0;
    CALL EXP2;                          // sqrt A
    F0 = F0 * F10;
    F4 = F0 + F0;                       // t = 2 sqrt(A) alpha
    R0 = ONE;
    F6 = F5 + F0;                       // A + 1
    F7 = F5 - F0;                       // A - 1
    F1 = F7 * F9;
    F2 = F6 + F1;                       // p = (A + 1) + (A - 1) c
    F1 = F6 * F9;
    F3 = F7 + F1;                       // q = (A - 1) + (A + 1) c
    F10 = F7 - F1;                      // (A - 1) - (A + 1) c
    F1 = F7 * F9;
    F11 = F6 - F1;                      // u = (A + 1) - (A - 1) c
    F0 = F11 + F4;                      // a0 = u + t
    CALL RECIP;
    F13 = F0 * F5;                      // A / a0
    F1 = F2 + F4;
    F1 = F1 * F13;                      // b0 = A (p + t) / a0
    F2 = F2 - F4;
    F2 = F2 * F13;                      // b2 = A (p - t) / a0
    F3 = F3 + F3;
    F3 = F3 * F13;
    F7 = -F3;                           // b1 = -2 A q / a0
    F10 = F10 + F10;
    F9 = F10 * F0;
    F9 = -F9;                           // -a1 = -2 ((A - 1) - (A + 1) c) / a0
    F4 = F11 - F4;
    F4 = F4 * F0;
    F6 = -F4;                           // -a2 = -(u - t) / a0
ec_store:
    I4 = R12;
    R0 = 0;
    DM(1, I4) = F7;
    DM(2, I4) = F2;
    DM(3, I4) = F9;
    DM(4, I4) = F6;
    DM(0, I4) = F1;                     // b0 last: the process code skips the band while it is 0
ec_rest:
    I4 = E_SAVE;
    R3 = DM(0, I4);
    R5 = DM(1, I4);
    R6 = DM(2, I4);
    R7 = DM(3, I4);
    R9 = DM(4, I4);
    R10 = DM(5, I4);
    R11 = DM(6, I4);
    R13 = DM(7, I4);
    R14 = DM(8, I4);
ec_ret:
    R0 = 0;
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;
