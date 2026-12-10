// fx_gate.asm - a noise gate on what the FX Loop and Return blocks bring back, HX Effects 3.80.0 (tools/fxgate_patch.py).
//
// After HXtra's FX Loop Noise Gate (wisemandenny/hxtra, issue #69, PR #105, src/sharc/fx_gate.asm, GPL-3.0-or-later):
// the same idea, a wrapper around the blocks' return reader (primitive 0x2618), written again small enough for the
// ~157 Block 3 words this repo's builds still have (docs/fx-loop-gate-findings.md).
//
// ENTRY_2618 replaces the reader's process entry: it runs the stock reader (ORIG), which fills the 16 samples at I2
// from the jack its state word names (DM(0, I0): 4..7 = Return 1..4), then gates those 16 samples in place, before the
// block's Return level and Mix. Per block: the envelope falls by REL16 and takes the block's peak; the gain moves
// towards 1 (open, the envelope at or over the threshold) or down by the Decay coefficient (closed); the 16 samples
// get a straight ramp from the old gain to the new one, so the gain never jumps.
//
// CTRL_2618 replaces the reader's control function: pids GATE_PID..GATE_PID+2 (Gate, Threshold in dB, Decay in s,
// from tools/fxgate_patch.py's parameter-map writers) go to the jack's entry; every other pid goes to the stock
// function (ORIG_CTRL_2618). It is called as a C function (pid R4, a pointer to the value R8, the reader's state
// pointer as the first word at R12) and uses only the C scratch registers.
//
// The table: one entry a jack, ENT words: {threshold, decay coefficient, envelope, gain}. The threshold word is the
// linear threshold with its sign bit set while Gate is Off: the process code passes any entry whose threshold word
// is <= 0 as an integer (Off, never set, or both), so a block plays as stock until its knobs have arrived.
//
// Registers: the process entry uses R0..R8 and I4/L4, which stock kernels change freely (all of R0-R15, I4, L4:
// a sweep of 269 stock kernel runs in ssim, docs/fx-loop-gate-findings.md); I0..I3, the M registers, MODE1 and the
// loop and PC stacks are left as found.

.equ ORIG,    0x8d86f                   // the reader's stock process code (HX Effects 3.80.0)
.equ ORIG_CTRL_2618, 0x60f961           // its stock control function (compiled C)
.equ GATE_PID, 100                      // Gate, Threshold, Decay: past the reader's own pid 1
.equ ONE,     0x3F800000
.equ REL16,   0x3F7BC4C9                // the envelope's fall a block: 20 ms at 48 kHz (exp(-16 / 960))
.equ ATT16,   0x3E9122CF                // the open gain's rise towards 1 a block: 1 ms (1 - exp(-16 / 48))
.equ SIXTEENTH, 0x3D800000              // 1 / 16: the ramp's step
.equ EXPA,    0x49AA152D                // 2^23 / 6.0206: threshold dB -> float exponent bits
.equ EXPB,    0x4E7E0000                // 127 * 2^23: the float bias, as a float
.equ K960,    0x3B16E6F8                // 16 ln 1000 / 48000: Decay -> 1 - K960 / Decay a block (60 dB in Decay s)

.section dm GATE_DM_BASE
G_TAB:    .space 16                     // jacks 4..7: 4 entries of 4 words

.section pm GATE_PM_BASE
ENTRY_2618:
    CALL ORIG;
    L4 = 0;
    R0 = DM(0, I0);                     // the jack
    R0 = FDEP R0 BY 2:2;                // (jack & 3) * 4
    R1 = G_TAB;
    R8 = R0 + R1;                       // this jack's entry
    I4 = R8;
    R3 = DM(0, I4);                     // threshold
    R3 = PASS R3;
    IF LE JUMP g_out;                   // Gate Off, or no knobs yet: as stock
    F4 = DM(1, I4);                     // decay coefficient
    F5 = DM(2, I4);                     // envelope
    F6 = DM(3, I4);                     // gain
    R0 = REL16;
    F5 = F5 * F0;
    I4 = I2;
    LCNTR = 16, DO g_pk UNTIL LCE;      // the block's peak
      F0 = DM(I4, 1);
      F0 = ABS F0;
g_pk: F5 = MAX(F5, F0);
    F7 = F6 * F4;                       // closed: down by the decay coefficient
    R0 = ONE;
    F1 = F0 - F6;
    R0 = ATT16;
    F1 = F1 * F0;
    F1 = F6 + F1;                       // open: towards 1
    COMP(F5, F3);
    IF GE F7 = PASS F1;
    F2 = F7 - F6;
    R0 = SIXTEENTH;
    F2 = F2 * F0;                       // the ramp's step
    I4 = I2;
    LCNTR = 16, DO g_ap UNTIL LCE;
      F6 = F6 + F2;
      F0 = DM(0, I4);
      F0 = F0 * F6;
g_ap: DM(I4, 1) = F0;
    I4 = R8;
    DM(2, I4) = F5;
    DM(3, I4) = F7;
g_out:
    RTS;

CTRL_2618:
    R2 = GATE_PID;
    R2 = R4 - R2;                       // 0 Gate, 1 Threshold, 2 Decay
    IF LT JUMP ORIG_CTRL_2618;
    R1 = 2;
    COMP(R2, R1);
    IF GT JUMP ORIG_CTRL_2618;
    I4 = R8;
    R8 = DM(0, I4);                     // the value
    I4 = R12;
    R0 = DM(0, I4);
    I4 = R0;
    R0 = DM(0, I4);                     // the reader's jack
    R0 = FDEP R0 BY 2:2;
    R1 = G_TAB;
    R0 = R0 + R1;
    I4 = R0;
    R1 = DM(0, I4);                     // the threshold word now
    R2 = PASS R2;
    IF NE JUMP gc_thr;
    R1 = BCLR R1 BY 31;                 // Gate: On clears the sign, Off sets it
    R8 = PASS R8;                       // any non-zero word is On (int or float)
    IF EQ R1 = BSET R1 BY 31;
    JUMP gc_st;
gc_thr:
    R2 = R2 - 1;
    IF NE JUMP gc_dec;
    R0 = EXPA;                          // Threshold: 2^(dB / 6.0206), mantissa linear between octaves (within 0.5 dB)
    F12 = F8 * F0;
    R0 = EXPB;
    F12 = F12 + F0;
    R12 = FIX F12;
    R1 = PASS R1;
    IF LT R12 = BSET R12 BY 31;         // keep Gate Off
    R1 = R12;
gc_st:
    DM(0, I4) = R1;
    JUMP gc_ret;
gc_dec:
    F12 = RECIPS F8;                    // Decay: 1 - K960 / Decay (RECIPS: 1 / Decay within 0.4 %)
    R0 = K960;
    F12 = F12 * F0;
    R0 = ONE;
    F12 = F0 - F12;
    DM(1, I4) = F12;
gc_ret:
    R0 = 0;
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;
