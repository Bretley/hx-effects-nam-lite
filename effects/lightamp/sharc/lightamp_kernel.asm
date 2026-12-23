// lightamp_kernel.asm - the light amp engine (effects/lightamp) for the HX Effects SHARC: one engine, the amp a table.
// la_kernel.py lays out the model's table (LAMODEL: built from the C model through ctypes, the handlers' addresses
// filled in after a first assembly) and the data at "EQUS", and checks the kernel bit for bit against the C engine.
//
// Conventions as the other kernels (effects/README.md): once per 16-sample block, I0 = the instance's DM block,
// I1 = 16 inputs, I2 = 16 outputs; R0-R15, the DAG registers and MODE1 come back unchanged (L1-L5 and L8 left 0);
// DM(3, I0) never touched; only P_SLOT (12) written; state in one of NSLOTS claimed slots (I3): the model's instance
// words m[0 .. nwords-1] at DM(2 .. , I3). I6, I7, M5-M7 and M13-M15 (the C runtime's, which interrupts use) are
// never touched.
//
// The model table (LAMODEL, see la_kernel.py):
//   +0 nparams   +1 nwords   +2 .. +13 the knobs' DM words in I0   +14 reset   +15 knobs   +16 tick   +17 chain
//   +18 the output buffer   +19 the pool (absolute addresses)
// A program is 8-word records { handler, d, a, b, c, e, p, 0 } ending with handler 0; a chain 12-word records
// { handler, src, src2, dst, st, o0 .. o4, 0, 0 } (buffers as addresses) ending with handler 0. An operand >= 0 is
// the word m[i], one < 0 the pool's constant -1 - i (g_opv). p: a constant array's index in the pool.
//
// Registers while running: I3 the slot, R4 = I3 + 2 (m[0]'s address), R5 = the pool's address - 1 (handlers and
// helpers never touch R4/F4 or R5/F5), I5 the record,
// M8 = 0 (handlers are called through (M8, I8)), I1/I2 a stage's input and output buffers, I4 scratch (g_opv).

.equ PEYEN,    0x200000
.equ IRPTEN,   0x1000                  // MODE1: interrupts enabled
.equ BDCST9,   0x400000

// EQUS

.section pm 0x0c4ef8

// ENTRIES (la_kernel.py: one stub per model: MODE1 saved, SIMD off, I9 = the model's table, then la_go)
la_go:
    DM(SAVE + 17) = I4;                 // R0-R15 and S0-S15 saved 4 a cycle: SIMD (R and S as a pair) on both
    DM(XSAVE + 20) = M4;                // buses (DM: pairs 0, 2, ..; PM: pairs 1, 3, ..), at RSAVE
    DM(XSAVE + 1) = I8;
    DM(XSAVE + 2) = M8;
    L1 = 0; L2 = 0; L3 = 0; L4 = 0; L5 = 0; L8 = 0;
    I4 = RSAVE;
    I8 = RSAVE + 2;
    M4 = 4;
    M8 = 4;
    BIT CLR MODE1 IRPTEN;               // no interrupt while SIMD is on (one corrupted PEy's registers, 2026-12-17)
    BIT SET MODE1 PEYEN;
    DM(SAVE + 18) = I3;                 // (still one PE: PEYEN takes an instruction)
    DM(I4, M4) = R0, PM(I8, M8) = R1;
    DM(I4, M4) = R2, PM(I8, M8) = R3;
    DM(I4, M4) = R4, PM(I8, M8) = R5;
    DM(I4, M4) = R6, PM(I8, M8) = R7;
    DM(I4, M4) = R8, PM(I8, M8) = R9;
    DM(I4, M4) = R10, PM(I8, M8) = R11;
    DM(I4, M4) = R12, PM(I8, M8) = R13;
    DM(I4, M4) = R14, PM(I8, M8) = R15;
    BIT CLR MODE1 PEYEN;
    DM(SAVE + 19) = I1;                 // (still both PEs)
    BIT SET MODE1 IRPTEN;
    DM(SAVE + 20) = I2;
    DM(XSAVE + 0) = I5;
    DM(XSAVE + 19) = M1;
    DM(XSAVE + 21) = M0;                // (M4, M0, M2, M3: operand offsets, fetched as DM(Mn, I3))
    DM(XSAVE + 22) = M2;
    DM(XSAVE + 23) = M3;
    M1 = 1;
    M8 = 0;

    // ---- this instance's slot (I3), as Corrupt
    R9 = PM(25, I9);                    // the model's call count
    R9 = R9 + 1;
    PM(25, I9) = R9;
    R10 = I0;
    R11 = DM(P_SLOT, I0);
    R11 = PASS R11;
    IF EQ JUMP c_claim;
    R12 = PM(22, I9);                   // the model's slot table
    R12 = R12 + R11;
    R12 = R12 - 1;
    I4 = R12;
    R12 = DM(0, I4);
    I3 = R12;
    R13 = DM(S_OWNER, I3);
    COMP(R13, R10);
    IF EQ JUMP c_have;
c_claim:                                // the first slot free or idle for STALE calls; else pass through
    // DBG_CLAIM
    R11 = 1;
    R14 = NSLOTS;
    I4 = PM(22, I9);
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
    R14 = PM(28, I9);                   // the model's table body: sent by the ARM at start-up (tools/dspsend_patch.py),
    R14 = PASS R14;                     // this word last; until then pass through
    IF EQ JUMP k_pass;
    DM(P_SLOT, I0) = R11;
    DM(S_OWNER, I3) = R10;
    // DBG_TAKE
    R13 = 0;
    I4 = MODIFY(I3, 2);
    R14 = PM(23, I9);
c_zero:
    DM(I4, 1) = R13;
    R14 = R14 - 1;
    IF NE JUMP c_zero;
    R14 = PM(20, I9);             // the model's constants into the slot (the operands fetch them there)
    R14 = PASS R14;
    IF EQ JUMP c_noc;
    R13 = PM(24, I9);                   // C_BASE
    R12 = I3;
    R12 = R12 + R13;
    I4 = R12;
    R12 = PM(21, I9);             // (I1 holds the input: the source goes by R12)
c_cpy:
    I5 = R12;
    R13 = DM(0, I5);
    DM(I4, 1) = R13;
    R12 = R12 + 1;
    R14 = R14 - 1;
    IF NE JUMP c_cpy;
c_noc:
    I4 = MODIFY(I3, 2);                 // the reset program
    R4 = I4;
    R5 = PM(19, I9);
    R5 = R5 - 1;
    R0 = PM(14, I9);
    I5 = R0;
    CALL g_run;
c_have:
    R9 = PM(25, I9);                    // (the reset program may have used R9, R10)
    R10 = I0;
    DM(S_LAST, I3) = R9;
    I4 = MODIFY(I3, 2);
    R4 = I4;
    R5 = PM(19, I9);
    R5 = R5 - 1;
    // DBG_HAVE

    // ---- the knobs: when a knob word changed (or the slot is new), cache the words, clamp them to 0..1 into
    // m[0 ..] and run the knob program; otherwise its results from last time stand (nothing else writes them)
    // the cache test: la_kernel.py writes it out per model (each knob word XOR its cached copy, ORed)
    // KNOB_CMP
k_calc:
    R12 = PM(1, I9);
    R13 = R4 + R12;                     // KV's address
    R0 = 1;
    I4 = R13;
    DM(0, I4) = R0;
    R6 = PM(0, I9);
    R7 = I9;
    R0 = 2;
    R7 = R7 + R0;
    R11 = R4;
k_knob:
    R13 = R13 + 1;
    I4 = R7;
    R2 = DM(0, I4);
    R1 = R2 + R10;                      // I0 + its word
    I4 = R1;
    F0 = DM(0, I4);
    I4 = R13;
    DM(0, I4) = F0;                     // cached
    CALL g_cl;                          // (uses F8)
    I4 = R11;
    DM(0, I4) = F0;
    R7 = R7 + 1;
    R11 = R11 + 1;
    R6 = R6 - 1;
    IF NE JUMP k_knob;
    R0 = PM(15, I9);
    I5 = R0;
    CALL g_run;
k_done:

    // ---- the chain: the input into buffer 0, every stage over the 16 samples, the output from its buffer
    I4 = LABUF + 1;                     // (buffer 0, after its guard word)
    LCNTR = 16, DO k_in UNTIL LCE;
    R0 = DM(I1, 1);
k_in:
    DM(I4, 1) = R0;
    I5 = PM(17, I9);
    NOP;
    NOP;
    I8 = DM(0, I5);
k_stage:                                // (the next record's handler loads in the jump's delay slot; the chain's
    I1 = DM(1, I5);                     // last record calls k_end)
    I2 = DM(3, I5);
    CALL (M8, I8);
    JUMP k_stage (DB);
    I8 = DM(12, I5);
    MODIFY(I5, 12);
k_end:
    POP PCSTK;
k_out:
    I2 = DM(SAVE + 20);
    R0 = PM(18, I9);
    I4 = R0;
    LCNTR = 16, DO k_o UNTIL LCE;
    R0 = DM(I4, 1);
k_o:
    DM(I2, 1) = R0;
    R0 = PM(16, I9);              // the tick (16 samples a call: every call)
    I5 = R0;
    CALL g_run;
    JUMP k_exit;

k_pass:                                 // no slot free: pass the input through
    // DBG_PASS
    R6 = 16;
k_pw:
    R7 = DM(I1, 1);
    DM(I2, 1) = R7;
    R6 = R6 - 1;
    IF NE JUMP k_pw;

k_exit:
    I4 = RSAVE;
    I8 = RSAVE + 2;
    M4 = 4;
    M8 = 4;
    BIT CLR MODE1 IRPTEN;
    BIT SET MODE1 PEYEN;
    I3 = DM(SAVE + 18);                 // (still one PE)
    R0 = DM(I4, M4), R1 = PM(I8, M8);
    R2 = DM(I4, M4), R3 = PM(I8, M8);
    R4 = DM(I4, M4), R5 = PM(I8, M8);
    R6 = DM(I4, M4), R7 = PM(I8, M8);
    R8 = DM(I4, M4), R9 = PM(I8, M8);
    R10 = DM(I4, M4), R11 = PM(I8, M8);
    R12 = DM(I4, M4), R13 = PM(I8, M8);
    R14 = DM(I4, M4), R15 = PM(I8, M8);
    BIT CLR MODE1 PEYEN;
    NOP;                                // (still both PEs)
    I4 = DM(SAVE + 17);
    I1 = DM(SAVE + 19);
    I2 = DM(SAVE + 20);
    I5 = DM(XSAVE + 0);
    I8 = DM(XSAVE + 1);
    M8 = DM(XSAVE + 2);
    M1 = DM(XSAVE + 19);
    M4 = DM(XSAVE + 20);
    M0 = DM(XSAVE + 21);
    M2 = DM(XSAVE + 22);
    M3 = DM(XSAVE + 23);
    I9 = DM(XSAVE + 24);
    MODE1 = DM(SAVE + 0);
    NOP;
    RTS (LR);

// ================================================================ the programs

// ---- run the program at I5: each record's handler, until a 0
g_run:                                  // (each next handler loads in the jump's delay slot; a program's last
    I8 = DM(0, I5);                     // record calls g_end, which returns to g_run's caller)
    NOP;
    NOP;
g_r1:
    CALL (M8, I8);
    JUMP g_r1 (DB);
    I8 = DM(8, I5);
    MODIFY(I5, 8);
g_end:
    POP PCSTK;
    RTS;

// ---- F0 = the operand R2 (>= 0: m[R2]; < 0: the pool's -1 - R2); I4 its address. Uses R1.
g_opv:
    R1 = R2 + R4;
    R2 = PASS R2;
    IF LT R1 = R5 - R2;
    I4 = R1;
    RTS (DB);
    F0 = DM(0, I4);
    NOP;

// ---- m[d] = F0 (d: the record's word 1). Uses R1, R2, I4.
g_std:
    R2 = DM(1, I5);
    R1 = R2 + R4;
    I4 = R1;
    RTS (DB);
    DM(0, I4) = F0;
    NOP;

// ---- F8 = a, F0 = b (the record's words 2, 3)
g_ab:
    R2 = DM(2, I5);
    CALL g_opv;
    F8 = PASS F0;
    R2 = DM(3, I5);
    CALL g_opv;
    RTS;

h_mov:
    M4 = DM(2, I5);
    M3 = DM(1, I5);
    NOP;
    F0 = DM(M4, I3);
    RTS (DB);
    DM(M3, I3) = F0;
    NOP;

h_add:                                  // (d resolved too: m[d] = DM(M3, I3))
    M4 = DM(2, I5);
    M2 = DM(3, I5);
    M3 = DM(1, I5);
    F8 = DM(M4, I3);
    F0 = DM(M2, I3);
    RTS (DB);
    F0 = F8 + F0;
    DM(M3, I3) = F0;

h_sub:                                  // (d resolved too: m[d] = DM(M3, I3))
    M4 = DM(2, I5);
    M2 = DM(3, I5);
    M3 = DM(1, I5);
    F8 = DM(M4, I3);
    F0 = DM(M2, I3);
    RTS (DB);
    F0 = F8 - F0;
    DM(M3, I3) = F0;

h_mul:                                  // (d resolved too: m[d] = DM(M3, I3))
    M4 = DM(2, I5);
    M2 = DM(3, I5);
    M3 = DM(1, I5);
    F8 = DM(M4, I3);
    F0 = DM(M2, I3);
    RTS (DB);
    F0 = F8 * F0;
    DM(M3, I3) = F0;

h_exp:
    R2 = DM(2, I5);
    CALL g_opv;
    CALL g_exp;
    JUMP g_std;

h_rcp:
    R2 = DM(2, I5);
    CALL g_opv;
    CALL g_rcp;
    JUMP g_std;

h_cl01:                                 // a < 0.0001 ? 0.0001 : a > 0.9999 ? 0.9999 : a
    R2 = DM(2, I5);
    CALL g_opv;
    F8 = 0.0001;
    F0 = MAX(F0, F8);
    F8 = 0.9999;
    F0 = MIN(F0, F8);
    JUMP g_std;

h_minc:                                 // a > b ? b : a
    CALL g_ab;
    F0 = MIN(F8, F0);
    JUMP g_std;

h_anti:                                 // |u| <= k ? 0.5 u u : k |u| - h  (u = a, k = b, h = c)
    R2 = DM(2, I5);
    CALL g_opv;
    F9 = PASS F0;
    R2 = DM(3, I5);
    CALL g_opv;
    F10 = PASS F0;
    R2 = DM(4, I5);
    CALL g_opv;
    F11 = PASS F0;
    F1 = ABS F9;
    F8 = 0.5;
    F0 = F8 * F9;
    F0 = F0 * F9;
    F2 = F10 * F1;
    F2 = F2 - F11;
    COMP(F1, F10);
    IF GT F0 = PASS F2;
    JUMP g_std;

h_poly8:                                // p0 + p1 t + p2 m + p3 l + p4 m m + p5 l m + p6 t m + p7 t l
    R2 = DM(2, I5);
    CALL g_opv;
    F9 = PASS F0;                       // t
    R2 = DM(3, I5);
    CALL g_opv;
    F10 = PASS F0;                      // m
    R2 = DM(4, I5);
    CALL g_opv;
    F11 = PASS F0;                      // l
    R2 = DM(6, I5);
    R1 = R5 + 1;
    R1 = R1 + R2;
    I4 = R1;
    F0 = DM(0, I4);
    F1 = DM(1, I4);
    F1 = F1 * F9;
    F0 = F0 + F1;
    F1 = DM(2, I4);
    F1 = F1 * F10;
    F0 = F0 + F1;
    F1 = DM(3, I4);
    F1 = F1 * F11;
    F0 = F0 + F1;
    F2 = F10 * F10;
    F1 = DM(4, I4);
    F1 = F1 * F2;
    F0 = F0 + F1;
    F2 = F11 * F10;
    F1 = DM(5, I4);
    F1 = F1 * F2;
    F0 = F0 + F1;
    F2 = F9 * F10;
    F1 = DM(6, I4);
    F1 = F1 * F2;
    F0 = F0 + F1;
    F2 = F9 * F11;
    F1 = DM(7, I4);
    F1 = F1 * F2;
    F0 = F0 + F1;
    JUMP g_std;

h_tone3:                                // d .. d+6 = B0 B1 B2 B3 A1 A2 A3 from b1 b2 b3 a1 a2 a3 at words a ..
    R2 = DM(2, I5);
    R1 = R2 + R4;
    I4 = R1;
    F8 = DM(0, I4);                     // b1
    F9 = DM(1, I4);                     // b2
    F10 = DM(2, I4);                    // b3
    F11 = DM(3, I4);                    // a1
    F6 = DM(4, I4);                     // a2 (not F2: R2 is used below)
    F3 = DM(5, I4);                     // a3
    F0 = 1.0;
    F0 = F0 + F11;
    F0 = F0 + F6;
    F0 = F0 + F3;
    CALL g_rcp;
    F7 = PASS F0;                       // ra
    F15 = 3.0;
    R2 = DM(1, I5);
    R1 = R2 + R4;
    I4 = R1;
    F0 = F8 + F9;                       // B0 = (b1 + b2 + b3) ra
    F0 = F0 + F10;
    F0 = F0 * F7;
    DM(0, I4) = F0;
    F1 = F15 * F10;                     // B1 = (b1 - b2 - 3 b3) ra
    F0 = F8 - F9;
    F0 = F0 - F1;
    F0 = F0 * F7;
    DM(1, I4) = F0;
    F0 = -F8;                           // B2 = (-b1 - b2 + 3 b3) ra
    F0 = F0 - F9;
    F0 = F0 + F1;
    F0 = F0 * F7;
    DM(2, I4) = F0;
    F0 = -F8;                           // B3 = (-b1 + b2 - b3) ra
    F0 = F0 + F9;
    F0 = F0 - F10;
    F0 = F0 * F7;
    DM(3, I4) = F0;
    F1 = F15 * F3;                      // A1 = (3 + a1 - a2 - 3 a3) ra
    F0 = F15 + F11;
    F0 = F0 - F6;
    F0 = F0 - F1;
    F0 = F0 * F7;
    DM(4, I4) = F0;
    F0 = F15 - F11;                     // A2 = (3 - a1 - a2 + 3 a3) ra
    F0 = F0 - F6;
    F0 = F0 + F1;
    F0 = F0 * F7;
    DM(5, I4) = F0;
    F0 = 1.0;                           // A3 = (1 - a1 + a2 - a3) ra
    F0 = F0 - F11;
    F0 = F0 + F6;
    F0 = F0 - F3;
    F0 = F0 * F7;
    RTS (DB);
    DM(6, I4) = F0;
    NOP;


h_rsq:
    R2 = DM(2, I5);
    CALL g_opv;
    CALL g_rsq;
    JUMP g_std;

h_sgt:                                  // a > b ? c : e
    M4 = DM(2, I5);
    M2 = DM(3, I5);
    M3 = DM(4, I5);
    M0 = DM(5, I5);
    F8 = DM(M4, I3);                    // a
    F9 = DM(M2, I3);                    // b
    M4 = DM(1, I5);
    F10 = DM(M3, I3);                   // c
    F0 = DM(M0, I3);                    // e
    COMP(F8, F9);
    IF GT R0 = R10;
    RTS (DB);
    DM(M4, I3) = F0;
    NOP;

h_slt:                                  // a < b ? c : e
    CALL g_ab;
    F9 = PASS F0;
    R2 = DM(4, I5);
    CALL g_opv;
    F10 = PASS F0;
    R2 = DM(5, I5);
    CALL g_opv;
    COMP(F8, F9);
    IF LT F0 = PASS F10;
    JUMP g_std;

h_pw7:                                  // p0 + a (p1 + a (p2 + a (p3 + a (p4 + a (p5 + a p6)))))
    R2 = DM(2, I5);
    CALL g_opv;
    F9 = PASS F0;
    R2 = DM(6, I5);
    R1 = R5 + 1;
    R1 = R1 + R2;
    I4 = R1;
    F0 = DM(6, I4);
    F0 = F9 * F0;
    F1 = DM(5, I4);
    F0 = F1 + F0;
    F0 = F9 * F0;
    F1 = DM(4, I4);
    F0 = F1 + F0;
    F0 = F9 * F0;
    F1 = DM(3, I4);
    F0 = F1 + F0;
    F0 = F9 * F0;
    F1 = DM(2, I4);
    F0 = F1 + F0;
    F0 = F9 * F0;
    F1 = DM(1, I4);
    F0 = F1 + F0;
    F0 = F9 * F0;
    F1 = DM(0, I4);
    F0 = F1 + F0;
    JUMP g_std;

h_shelf:                                // d .. d+4 = b0 b1 b2 a1 a2: high shelf, gain e^a, cos b, sin-term c
    R2 = DM(2, I5);
    CALL g_opv;
    F9 = PASS F0;                       // g
    R2 = DM(3, I5);
    CALL g_opv;
    F10 = PASS F0;                      // c
    R2 = DM(4, I5);
    CALL g_opv;
    F11 = PASS F0;                      // s
    R2 = DM(1, I5);
    R1 = R2 + R4;
    I4 = R1;                            // the outputs
    F0 = PASS F9;
    CALL g_exp;
    F15 = PASS F0;                      // A
    F0 = 0.5;
    F0 = F0 * F9;
    CALL g_exp;
    F7 = F0 * F11;                      // sq
    F6 = 1.0;
    F8 = F15 + F6;                      // p = A + 1
    F9 = F15 - F6;                      // m = A - 1
    F1 = F9 * F10;                      // m c
    F2 = F8 * F10;                      // p c
    F0 = F8 - F1;
    F0 = F0 + F7;
    CALL g_rcp;
    F11 = PASS F0;                      // r
    F3 = F8 + F1;                       // b0 = A (p + m c + sq) r
    F3 = F3 + F7;
    F3 = F15 * F3;
    F3 = F3 * F11;
    DM(0, I4) = F3;
    F12 = -2.0;                         // b1 = -2 A (m + p c) r
    F12 = F12 * F15;
    F3 = F9 + F2;
    F3 = F12 * F3;
    F3 = F3 * F11;
    DM(1, I4) = F3;
    F3 = F8 + F1;                       // b2 = A (p + m c - sq) r
    F3 = F3 - F7;
    F3 = F15 * F3;
    F3 = F3 * F11;
    DM(2, I4) = F3;
    F3 = F9 - F2;                       // a1 = 2 (m - p c) r
    F12 = 2.0;
    F3 = F12 * F3;
    F3 = F3 * F11;
    DM(3, I4) = F3;
    F3 = F8 - F1;                       // a2 = (p - m c - sq) r
    F3 = F3 - F7;
    F3 = F3 * F11;
    RTS (DB);
    DM(4, I4) = F3;
    NOP;

h_peak:                                 // d .. d+4 = b0 b1 b2 a1 a2: peak, A = a, alpha b, c = -2 cos
    R2 = DM(2, I5);
    CALL g_opv;
    F9 = PASS F0;                       // A
    R2 = DM(3, I5);
    CALL g_opv;
    F10 = PASS F0;                      // alpha
    R2 = DM(4, I5);
    CALL g_opv;
    F11 = PASS F0;                      // -2 cos
    R2 = DM(1, I5);
    R1 = R2 + R4;
    I4 = R1;
    F0 = PASS F9;
    CALL g_rcp;                         // 1 / A
    F1 = F10 * F0;                      // bl = alpha / A
    F2 = F10 * F9;                      // al = alpha A
    F6 = 1.0;
    F0 = F6 + F1;
    CALL g_rcp;
    F7 = PASS F0;                       // r0
    F3 = F6 + F2;
    F3 = F3 * F7;
    DM(0, I4) = F3;
    F3 = F11 * F7;
    DM(1, I4) = F3;
    DM(3, I4) = F3;
    F3 = F6 - F2;
    F3 = F3 * F7;
    DM(2, I4) = F3;
    F3 = F6 - F1;
    F3 = F3 * F7;
    RTS (DB);
    DM(4, I4) = F3;
    NOP;

// ================================================================ the stages (I1 in, I2 out, I5 the record)

// ---- the stage's state address into I4 (the record's word 4: st)
g_st:
    R2 = DM(4, I5);
    R1 = R2 + R4;
    RTS (DB);
    I4 = R1;
    NOP;

s_gain:                                 // y = x g: SIMD, a pair of samples a cycle (load on DM, store on PM)
    R2 = DM(5, I5);
    CALL g_opv;
    F8 = PASS F0, S8 = R0;              // g in both PEs
    I8 = I2;                            // (I8 is free in a stage: k_stage loads it again; M8 back to 0 at the end)
    M4 = 2;
    BIT CLR MODE1 IRPTEN;               // no interrupt while SIMD is on
    BIT SET MODE1 PEYEN;
    M8 = 2;                             // (still one PE)
    F0 = DM(I1, M4);                    // x0 x1
    F1 = F0 * F8, F0 = DM(I1, M4);
    LCNTR = 7, DO sg_e UNTIL LCE;
sg_e:
    F1 = F0 * F8, F0 = DM(I1, M4), PM(I8, M8) = F1;
    PM(I8, M8) = F1;
    BIT CLR MODE1 PEYEN;
    RTS (DB);
    M8 = 0;                             // (still both PEs)
    BIT SET MODE1 IRPTEN;

s_add:                                  // y = x + x2: SIMD, x on DM and x2 on PM, a pair every two cycles
    R2 = DM(2, I5);
    I8 = R2;
    M4 = 2;
    BIT CLR MODE1 IRPTEN;
    BIT SET MODE1 PEYEN;
    M8 = 2;                             // (still one PE)
    F0 = DM(I1, M4), F1 = PM(I8, M8);
    LCNTR = 8, DO sa_e UNTIL LCE;
    F2 = F0 + F1, F0 = DM(I1, M4), F1 = PM(I8, M8);
sa_e:
    DM(I2, M4) = F2;
    BIT CLR MODE1 PEYEN;
    RTS (DB);
    M8 = 0;                             // (still both PEs)
    BIT SET MODE1 IRPTEN;

// Multiply-and-add in one instruction takes its multiplier's inputs from F0-F3 and F4-F7, its adder's from
// F8-F11 and F12-F15: the loops below keep the coefficients there, with R4, R5 (the bases) parked in S4, S5.

s_tdf1:                                 // y = b0 x + s; s = b1 x - a1 y  (3 a sample: each pass finishes the last
    M4 = DM(7, I5);                     // sample's s while it starts this one)
    M2 = DM(6, I5);
    M3 = DM(5, I5);
    CALL g_st;                          // (uses R1, R2: before b1)
    F6 = DM(M4, I3);                    // a1
    F1 = DM(M2, I3);                    // b1
    F0 = DM(M3, I3);                    // b0
    F9 = DM(0, I4);                     // s, as "b1 x" of the sample before
    R13 = 0;                            // and "a1 y" 0 (s - 0 = s exactly)
    S4 = R4;
    F4 = DM(I1, 1);
    LCNTR = 16, DO st1_e UNTIL LCE;
    F12 = F0 * F4, F8 = F9 - F13;       // b0 x; s (the sample before's)
    F9 = F1 * F4, F3 = F8 + F12, F4 = DM(I1, 1);   // b1 x; y
st1_e:
    F13 = F3 * F6, DM(I2, 1) = F3;      // a1 y
    F8 = F9 - F13;                      // s
    R4 = S4;
    RTS (DB);
    DM(0, I4) = F8;
    NOP;

s_bq:                                   // y = k0 x + s0; s0 = k1 x - k3 y + s1; s1 = k2 x - k4 y  (5 a sample: each
    M4 = DM(9, I5);                     // pass finishes the sample before's s0, s1 while it starts this one)
    M2 = DM(8, I5);
    M3 = DM(7, I5);
    M0 = DM(6, I5);
    CALL g_st;                          // (uses R1, R2: before k1, k2)
    F7 = DM(M4, I3);                    // k4
    F6 = DM(M2, I3);                    // k3
    F2 = DM(M3, I3);                    // k2
    F1 = DM(M0, I3);                    // k1
    M4 = DM(5, I5);
    F10 = DM(0, I4);                    // s0, as "k1 x - k3 y" of the sample before
    F11 = DM(1, I4);                    // s1, as "k2 x" of the sample before
    F0 = DM(M4, I3);                    // k0
    R15 = 0x80000000;                   // -0 and 0: s0 + -0 = s0, s1 - 0 = s1 exactly
    R14 = 0;
    S4 = R4;
    F4 = DM(I1, 1);
    LCNTR = 16, DO sbq_e UNTIL LCE;
    F12 = F0 * F4, F8 = F10 + F15;      // k0 x; s0
    F9 = F1 * F4, F3 = F8 + F12;        // k1 x; y
    F13 = F3 * F6, F15 = F11 - F14, DM(I2, 1) = F3;   // k3 y; s1 (the sample before's)
    F11 = F2 * F4;                      // k2 x
sbq_e:
    F14 = F3 * F7, F10 = F9 - F13, F4 = DM(I1, 1);   // k4 y; k1 x - k3 y
    F8 = F10 + F15;                     // s0
    F15 = F11 - F14;                    // s1
    R4 = S4;
    DM(0, I4) = F8;
    RTS (DB);
    DM(1, I4) = F15;
    NOP;

s_bq2:                                  // two biquads in place on one buffer: this record's (A, on PEx) and the
                                        // next record's (B, on PEy, a sample behind A): one load and one store
    M4 = DM(21, I5);                    // serve both (SIMD: an S register named takes the word, its R the next)
    M2 = DM(20, I5);
    M3 = DM(19, I5);
    M0 = DM(18, I5);
    R2 = DM(16, I5);
    R1 = R2 + R4;
    S7 = DM(M4, I3);                    // B's k4
    S6 = DM(M2, I3);                    // k3
    S2 = DM(M3, I3);                    // k2
    S1 = DM(M0, I3);                    // k1
    M4 = DM(17, I5);
    I4 = R1;
    M2 = DM(9, I5);
    S0 = DM(M4, I3);                    // k0
    S8 = DM(0, I4);                     // B's s0
    S15 = DM(1, I4);                    // s1
    M3 = DM(8, I5);
    M0 = DM(7, I5);
    M4 = DM(6, I5);
    F7 = DM(M2, I3);                    // A's k4
    M2 = DM(5, I5);
    F6 = DM(M3, I3);                    // k3
    CALL g_st;                          // (uses R1, R2)
    F2 = DM(M0, I3);                    // k2
    F1 = DM(M4, I3);                    // k1
    F0 = DM(M2, I3);                    // k0
    F8 = DM(0, I4);                     // A's s0
    F15 = DM(1, I4);                    // s1
    F4 = DM(0, I1);                     // A alone on sample 0
    F12 = F0 * F4;
    F9 = F1 * F4, F3 = F8 + F12;
    F13 = F3 * F6;
    DM(0, I1) = F3;
    F10 = F2 * F4, F11 = F9 - F13;
    F14 = F3 * F7, F8 = F11 + F15;
    BIT CLR MODE1 IRPTEN;               // no interrupt while SIMD is on: on the unit one taken in the loop below
                                        // (2026-12-17) corrupted PEy's registers now and then: an audible pop
    BIT SET MODE1 PEYEN;
    F15 = F10 - F14;                    // (still one PE: PEYEN takes an instruction)
    S4 = DM(I1, M1);                    // S4 = A's y at 0, R4 = x at 1
    F10 = PASS F8;                      // (both PEs) s0, s1 as the pipelined loop's "sample before" (as s_bq)
    F11 = PASS F15;
    R15 = 0x80000000;
    R14 = 0;
    LCNTR = 15, DO sb2_e UNTIL LCE;     // samples 1-15: A on n (PEx), B on n - 1 (PEy); M1 = 1
    F12 = F0 * F4, F8 = F10 + F15;
    F9 = F1 * F4, F3 = F8 + F12;
    F13 = F3 * F6, F15 = F11 - F14, DM(I2, M1) = S3;  // B's y at n - 1, A's at n
    F11 = F2 * F4;
sb2_e:
    F14 = F3 * F7, F10 = F9 - F13, S4 = DM(I1, M1);
    F8 = F10 + F15;                     // s0, s1 (both PEs)
    F15 = F11 - F14;
    BIT CLR MODE1 PEYEN;
    NOP;                                // (still SIMD)
    R9 = DM(SAVE + 0);                  // interrupts back on if they were on at the call (the caller's MODE1)
    BTST R9 BY 12;
    IF SZ JUMP sb2_ion;
    BIT SET MODE1 IRPTEN;
sb2_ion:
    DM(0, I4) = F8;                     // A's state
    DM(1, I4) = F15;
    R0 = S0;                            // B alone on sample 15, in PEx's registers
    R1 = S1;
    R2 = S2;
    R6 = S6;
    R7 = S7;
    R8 = S8;
    R15 = S15;
    F4 = DM(-1, I1);                    // (I1 is at 16: A's y at 15)
    F12 = F0 * F4;
    F9 = F1 * F4, F3 = F8 + F12;
    F13 = F3 * F6;
    DM(-1, I1) = F3;
    F10 = F2 * F4, F11 = F9 - F13;
    F14 = F3 * F7, F8 = F11 + F15;
    F15 = F10 - F14;
    I4 = MODIFY(I3, 2);                 // R4 again (the loads took it)
    R4 = I4;
    R2 = DM(16, I5);
    R1 = R2 + R4;
    I4 = R1;
    DM(0, I4) = F8;                     // B's state
    DM(1, I4) = F15;
    RTS (DB);
    MODIFY(I5, 12);                     // (B's record done too)
    NOP;

s_gain2:                                // two gains in place: y = (x g1) g2  (2 a sample: each store is a sample
    M4 = DM(5, I5);                     // behind, the first into the buffer's guard word)
    M2 = DM(17, I5);
    MODIFY(I2, -1);
    F8 = DM(M4, I3);
    F9 = DM(M2, I3);
    F0 = DM(I1, 1);
    LCNTR = 16, DO sg2_e UNTIL LCE;
    F1 = F0 * F8, F0 = DM(I1, 1);
sg2_e:
    F2 = F1 * F9, DM(I2, 1) = F2;
    RTS (DB);
    DM(I2, 1) = F2;
    MODIFY(I5, 12);                     // (the second gain's record done too)

s_bqg:                                  // a biquad, then the next record's gain on its output (in place)
    M4 = DM(9, I5);                     // (7 a sample)
    M2 = DM(8, I5);
    M3 = DM(7, I5);
    M0 = DM(6, I5);
    CALL g_st;                          // (uses R1, R2: before k1, k2)
    F7 = DM(M4, I3);                    // k4
    F6 = DM(M2, I3);                    // k3
    F2 = DM(M3, I3);                    // k2
    F1 = DM(M0, I3);                    // k1
    M4 = DM(5, I5);
    M2 = DM(17, I5);
    F8 = DM(0, I4);                     // s0
    F15 = DM(1, I4);                    // s1
    F0 = DM(M4, I3);                    // k0
    S4 = R4;
    S5 = R5;
    F5 = DM(M2, I3);                    // the gain
    F4 = DM(I1, 1);
    LCNTR = 16, DO sbg_e UNTIL LCE;
    F12 = F0 * F4;                      // k0 x
    F9 = F1 * F4, F3 = F8 + F12;        // k1 x; v
    F13 = F3 * F6;                      // k3 v
    F14 = F3 * F7, F11 = F9 - F13;      // k4 v; k1 x - k3 v
    F10 = F2 * F4, F8 = F11 + F15;      // k2 x; s0
    F12 = F3 * F5, F15 = F10 - F14, F4 = DM(I1, 1);   // v g; s1
sbg_e:
    DM(I2, 1) = F12;
    R4 = S4;
    R5 = S5;
    DM(0, I4) = F8;
    DM(1, I4) = F15;
    RTS (DB);
    MODIFY(I5, 12);                     // (the gain's record done too)
    NOP;

s_tdf3:                                 // third order, coefficients B0..B3 A1..A3 at words o0 ..  (10 a sample)
    CALL g_st;
    F8 = DM(0, I4);                     // s0
    F14 = DM(1, I4);                    // s1
    F15 = DM(2, I4);                    // s2
    R2 = DM(5, I5);
    R1 = R2 + R4;
    I4 = R1;
    S4 = R4;
    S5 = R5;
    F0 = DM(0, I4);                     // B0
    F1 = DM(1, I4);                     // B1
    F2 = DM(2, I4);                     // B2
    F3 = DM(3, I4);                     // B3
    F5 = DM(4, I4);                     // A1
    F6 = DM(5, I4);                     // A2
    F7 = DM(6, I4);                     // A3
    F4 = DM(I1, 1);
    LCNTR = 16, DO st3_e UNTIL LCE;
    F12 = F0 * F4;                      // B0 x
    F10 = F1 * F4, F9 = F8 + F12;       // B1 x; y
    F13 = F9 * F5, DM(I2, 1) = F9;      // A1 y
    F10 = F2 * F4, F11 = F10 - F13;     // B2 x; B1 x - A1 y
    F13 = F9 * F6;                      // A2 y
    F12 = F3 * F4, F8 = F11 + F14;      // B3 x; s0
    F11 = F10 - F13;                    // B2 x - A2 y
    F13 = F9 * F7;                      // A3 y
    F14 = F11 + F15;                    // s1
st3_e:
    F15 = F12 - F13, F4 = DM(I1, 1);    // s2
    R4 = S4;
    R5 = S5;
    CALL g_st;
    DM(0, I4) = F8;
    DM(1, I4) = F14;
    RTS (DB);
    DM(2, I4) = F15;
    NOP;

s_hclip:                                // hard clip at +-K with an offset, first-order antiderivative anti-aliasing
    M4 = DM(5, I5);                     // o: K, 0.5 K K, offset, count word, sum word; st: u1 f1
    M2 = DM(6, I5);                     // (24 instructions a sample, no branch: both results made, one kept)
    M3 = DM(7, I5);
    R2 = DM(9, I5);
    R1 = R2 + R4;
    I4 = R1;
    S4 = R4;
    S5 = R5;
    F15 = DM(0, I4);                    // the sum
    CALL g_st;                          // (uses R4: before K)
    F12 = DM(0, I4);                    // u1
    F13 = DM(1, I4);                    // f1
    F4 = DM(M4, I3);                    // K
    F14 = DM(M3, I3);                   // offset (H loads into F14 each sample, then the offset again)
    F5 = 0.5;
    F10 = 1.0e-5;                       // LA_EPS
    F11 = 2.0;
    I4 = 0;                             // samples outside +-K (I4 counts them: MODIFY needs no data register)
    F8 = DM(I1, M1);
    // Multiply-and-add pairs: the multiplier's inputs F0-F3 x F4-F7, the adder's F8-F11 and F12-F15. |d| <= eps
    // is decided once, into SZ (BTST of eps - |d|'s sign bit: the float steps between leave the shifter's flag
    // alone): it picks the divisor (2 for a small |d|: no inf or NaN) and the result.
    LCNTR = 16, DO hc_e UNTIL LCE;
    F8 = F8 + F14, F14 = DM(M2, I3);    // u; H
    F0 = ABS F8, R1 = R8;               // |u|; u for the multiplier
    F6 = F1 * F5, F3 = F8 + F12, F9 = F8 - F12;    // 0.5 u; u + u1; d
    F8 = F1 * F6, F12 = ABS F9;         // 0.5 u u; |d|
    F7 = F0 * F4, F2 = F10 - F12;       // K |u|; eps - |d|
    BTST R2 BY 31;                      // SZ: |d| <= eps
    F7 = F7 - F14, F14 = DM(M3, I3);    // K |u| - H; the offset
    COMP(F0, F4), S12 = R1;             // u kept for u1
    IF GT F8 = PASS F7, MODIFY(I4, M1); // f; a sample outside +-K
    IF SZ F9 = PASS F11;
    F0 = RECIPS F9, R7 = R9;            // cf_recip(d): RECIPS and three Newton steps
    F12 = F0 * F7, F2 = F8 - F13, R13 = R8;        // f - f1; f1 = f
    F3 = F3 * F5, F6 = F11 - F12, R1 = R12;        // the limit 0.5 (u + u1)
    F12 = F1 * F6;
    F0 = F0 * F6, F6 = F11 - F12, R1 = R12;
    F12 = F1 * F6;
    F0 = F0 * F6, F6 = F11 - F12;
    F7 = F0 * F6;
    F9 = F2 * F7;                       // (f - f1) / d
    F3 = CLIP F3 BY F4;                 // the limit clamped to +-K
    IF SZ F9 = PASS F3;                 // |d| small: the limit
    F9 = F9 - F14, R12 = S12;           // y; u1 = u
    F9 = ABS F9, DM(I2, M1) = F9;
hc_e:
    F15 = F9 + F15, F8 = DM(I1, M1);
    R4 = S4;
    R5 = S5;
    R11 = I4;
    CALL g_st;
    DM(0, I4) = F12;
    DM(1, I4) = F13;
    R2 = DM(9, I5);
    R1 = R2 + R4;
    I4 = R1;
    DM(0, I4) = F15;
    R2 = DM(8, I5);
    R1 = R2 + R4;
    I4 = R1;
    F0 = DM(0, I4);
    F1 = FLOAT R11;
    F0 = F0 + F1;
    RTS (DB);
    DM(0, I4) = F0;
    NOP;

s_df1:                                  // y = b0 x + b1 x1 - a1 y1  (direct form; st: x1 y1)  (5 a sample)
    M4 = DM(5, I5);
    M2 = DM(6, I5);
    M3 = DM(7, I5);
    CALL g_st;
    S4 = R4;
    S5 = R5;
    F4 = DM(M4, I3);                    // b0
    F5 = DM(M2, I3);                    // b1
    F6 = DM(M3, I3);                    // a1
    F1 = DM(0, I4);                     // x1
    F2 = DM(1, I4);                     // y1
    F0 = DM(I1, 1);
    LCNTR = 16, DO sd1_e UNTIL LCE;
    F8 = F0 * F4;                       // b0 x
    F12 = F1 * F5, R1 = R0;             // b1 x1; x1 = x
    F13 = F2 * F6, F9 = F8 + F12;       // a1 y1
    F2 = F9 - F13, F0 = DM(I1, 1);      // y (y1)
sd1_e:
    DM(I2, 1) = F2;
    R4 = S4;
    R5 = S5;
    DM(0, I4) = F1;
    RTS (DB);
    DM(1, I4) = F2;
    NOP;

s_blendbq:                              // y = ga x + gb bq(x)  (o: ga gb k0..k4)  (10 a sample)
    CALL g_st;                          // (first: it uses R1, R2)
    M4 = DM(11, I5);
    M2 = DM(10, I5);
    M3 = DM(9, I5);
    M0 = DM(8, I5);
    F7 = DM(M4, I3);                    // k4
    F6 = DM(M2, I3);                    // k3
    F2 = DM(M3, I3);                    // k2
    F1 = DM(M0, I3);                    // k1
    M0 = DM(7, I5);
    NOP;
    NOP;
    F0 = DM(M0, I3);                    // k0
    S4 = R4;
    S5 = R5;
    M4 = DM(5, I5);                     // ga, gb: their offsets, read each sample (no register left)
    M2 = DM(6, I5);
    F8 = DM(0, I4);                     // s0
    F15 = DM(1, I4);                    // s1
    F4 = DM(I1, 1);
    LCNTR = 16, DO sbb_e UNTIL LCE;
    F12 = F0 * F4, F5 = DM(M4, I3);     // k0 x; ga
    F9 = F1 * F4, F3 = F8 + F12;        // k1 x; v
    F12 = F4 * F5;                      // ga x
    F13 = F3 * F6, F5 = DM(M2, I3);     // k3 v; gb
    F10 = F2 * F4, F11 = F9 - F13;      // k2 x
    F14 = F3 * F7, F8 = F11 + F15;      // k4 v; s0
    F15 = F10 - F14;                    // s1
    F13 = F3 * F5;                      // gb v
    F12 = F12 + F13, F4 = DM(I1, 1);    // y
sbb_e:
    DM(I2, 1) = F12;
    R4 = S4;
    R5 = S5;
    DM(0, I4) = F8;
    RTS (DB);
    DM(1, I4) = F15;
    NOP;

s_softq:                                // soft clip: y = (u + u1) / (sqrt(1 + u^2) + q1) - c1, u = x + offset
    R2 = DM(5, I5);                     // st: u1 q1 c1  (27 instructions a sample: constants in registers,
    CALL g_opv;                         // multiplies paired with adds where the register quarters allow)
    F15 = PASS F0;                      // offset
    CALL g_st;
    F14 = DM(0, I4);                    // u1
    F13 = DM(1, I4);                    // q1 (c1 loads each sample)
    S4 = R4;
    S5 = R5;
    F7 = 0.5;
    R6 = 0x5F3759DF;
    F9 = 1.5;
    F10 = 2.0;
    F11 = 1.0;
    F8 = DM(I1, M1);
    LCNTR = 16, DO ssq_e UNTIL LCE;
    F8 = F8 + F15;                      // u
    F12 = F8 * F8;
    F0 = F11 + F12;                     // a = 1 + u u
    F4 = F0 * F7, F3 = F8 + F14;        // 0.5 a; u + u1
    R1 = LSHIFT R0 BY -1;               // la_rsqrt(a), inline
    R1 = R6 - R1, R14 = R8;             // u1 = u
    F2 = F1 * F1;
    F12 = F2 * F4;
    F5 = F9 - F12;
    F1 = F1 * F5;
    F2 = F1 * F1;
    F12 = F2 * F4;
    F5 = F9 - F12;
    F1 = F1 * F5;
    F2 = F0 * F1;                       // q = a rsqrt(a)
    F4 = F2 + F13, R13 = R2;            // q + q1; q1 = q
    F1 = RECIPS F4;                     // cf_recip, inline
    F12 = F1 * F4;
    F5 = F10 - F12, R2 = R12;
    F12 = F2 * F5;
    F1 = F1 * F5, F5 = F10 - F12, R2 = R12;
    F12 = F2 * F5;
    F1 = F1 * F5, F5 = F10 - F12;
    F5 = F1 * F5;
    F3 = F3 * F5, F2 = DM(2, I4);       // (u + u1) / (q + q1); c1
    F3 = F3 - F2, F8 = DM(I1, M1);
ssq_e:
    DM(I2, M1) = F3;
    R4 = S4;
    R5 = S5;
    DM(0, I4) = F14;
    RTS (DB);
    DM(1, I4) = F13;
    NOP;

s_softlo:                               // lo = b0 u + b1 lx + p ly; y = (u - lo) + lo / sqrt(1 + (lo it)^2)
    M4 = DM(5, I5);                     // o: b0 b1 p it; st: lx ly  (20 instructions a sample: the next sample's
    M2 = DM(6, I5);                     // b1 lx and p ly made in this one's free multiplier slots)
    M3 = DM(7, I5);
    M0 = DM(8, I5);
    CALL g_st;
    S4 = R4;
    S5 = R5;
    F5 = DM(M2, I3);                    // b1
    F6 = DM(M3, I3);                    // p
    F4 = DM(M4, I3);                    // b0 (loads again each sample: F4 holds 0.5 a in between)
    F2 = DM(0, I4);                     // lx
    F14 = F2 * F5;                      // b1 lx
    F2 = DM(1, I4);                     // ly
    F15 = F2 * F6;                      // p ly
    F3 = 0.5;
    F9 = 1.5;
    F10 = 1.0;
    R11 = 0x5F3759DF;
    F0 = DM(I1, M1);                    // u
    LCNTR = 16, DO ssl_e UNTIL LCE;
    F12 = F0 * F4, R8 = R0;             // b0 u
    F12 = F12 + F14, F7 = DM(M0, I3);   // it
    F13 = F12 + F15, S6 = R0;           // lo; lx = u
    F12 = F13 * F7, R2 = R13;           // w
    F12 = F12 * F12;
    F7 = F10 + F12;                     // 1 + w w
    R1 = LSHIFT R7 BY -1;               // la_rsqrt, inline
    R1 = R11 - R1;
    F4 = F3 * F7, F8 = F8 - F13;        // 0.5 a; u - lo
    F7 = F1 * F1;
    F12 = F4 * F7;
    F14 = F0 * F5, F7 = F9 - F12;       // the next sample's b1 lx
    F1 = F1 * F7;
    F7 = F1 * F1;
    F12 = F4 * F7;
    F15 = F2 * F6, F7 = F9 - F12;       // the next sample's p ly
    F1 = F1 * F7;
    F12 = F13 * F1, F4 = DM(M4, I3);    // lo rsqrt; b0
    F8 = F8 + F12, F0 = DM(I1, M1);
ssl_e:
    DM(I2, M1) = F8;
    R4 = S4;
    R5 = S5;
    R2 = S6;
    DM(0, I4) = F2;
    RTS (DB);
    DM(1, I4) = F13;
    NOP;

s_delay1:                               // y = the last sample's x
    CALL g_st;
    F1 = DM(0, I4);
    LCNTR = 16, DO sdl_e UNTIL LCE;
    F0 = DM(I1, 1);
    DM(I2, 1) = F1;
sdl_e:
    F1 = PASS F0;
    RTS (DB);
    DM(0, I4) = F1;
    NOP;

// ================================================================ helpers

// ---- F0 clamped to 0..1 (fx_param_clamp). Uses F8.
g_cl:
    F8 = 0.0;
    F0 = MAX(F0, F8);
    F8 = 1.0;
    F0 = MIN(F0, F8);
    RTS;

// ---- F0 = geiger_exp(F0). Uses F2, F3, F14.
g_exp:
    F2 = 0.0625;
    F2 = F0 * F2;
    F3 = 0.00138888892;
    F3 = F3 * F2;
    F14 = 0.00833333377;
    F3 = F3 + F14;
    F3 = F3 * F2;
    F14 = 0.0416666679;
    F3 = F3 + F14;
    F3 = F3 * F2;
    F14 = 0.166666672;
    F3 = F3 + F14;
    F3 = F3 * F2;
    F14 = 0.5;
    F3 = F3 + F14;
    F3 = F3 * F2;
    F14 = 1.0;
    F3 = F3 + F14;
    F3 = F3 * F2;
    F3 = F3 + F14;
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

// ---- F0 = la_rsqrt(F0): an integer seed, two Newton steps r = r (1.5 - h r r), h = 0.5 a. Uses F12-F14.
g_rsq:
    F14 = 0.5;
    F14 = F14 * F0;
    R12 = LSHIFT R0 BY -1;
    R13 = 0x5F3759DF;
    R12 = R13 - R12;
    F13 = F12 * F12;
    F13 = F14 * F13;
    F0 = 1.5;
    F0 = F0 - F13;
    F12 = F12 * F0;
    F13 = F12 * F12;
    F13 = F14 * F13;
    F0 = 1.5;
    F0 = F0 - F13;
    F0 = F12 * F0;
    RTS;
