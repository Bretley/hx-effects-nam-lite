// piece_clk.asm - a timing hook for the DSP's piece dispatcher, HX Effects 3.80.0 (tools/piececlk_patch.py).
// A MEASURING image only: every piece call in the unit goes through it.
//
// The dispatcher calls each piece with "CALL (M15,I15);" at 0x8cb3d (I15 the piece's process entry, M15 = 0).
// The patch makes that instruction "CALL PC_HOOK;". PC_HOOK stamps EMUCLK, calls the piece the same way, stamps
// again, and adds the call to its entry in PC_TAB, when it has one:
//   PC_TAB: 64 slots of 3 words, {process entry, calls (mod 2^32), S}, the slot (entry >> PC_SHIFT) & 63 (the patch
//   picks PC_SHIFT so its entries don't collide). A piece whose slot holds another entry is not timed: it costs the
//   hook ~16 instructions (the first version searched a list on every call: with an amp's oversampled pieces, some
//   550 calls a block, that overloaded the DSP). S = S - S/32 + cycles: S/32 is a running
//   mean of the call's cycles (the EMUCLK difference; an interrupt during the piece is included in it).
// The table is read by the Probe's Mode Mem pages (tools/dsp_mem.py).
//
// The dispatcher also runs from an interrupt (the save-everything routine at 0x8cb20 calls it), so the hook can be
// entered while a timed piece is running. Rules that keep that safe, with no change to I7 or the stack:
// - MODE1 and ASTAT go on the hardware status stack (PUSH STS / POP STS), and the hook's own bookkeeping runs with
//   interrupts off (IRPTEN cleared after the push, so POP STS gives back exactly what the caller had);
// - PC_BUSY is set while a timed piece runs: a hook entered meanwhile (the interrupt's pieces) jumps straight to its
//   piece, untimed, and touches nothing of the timed call's (PC_T0, PC_ENT);
// - PC_SV is only used with interrupts off.
// The piece gets every register as the dispatcher left it; after it, R0..R3, I4, L4, MODE1 and ASTAT are as the
// piece left them. (This version: R0, R1, R3, I4, MODE1, ASTAT.)

.equ PEYEN,    0x200000
.equ BDCST9,   0x400000
.equ IRPTEN,   0x1000

.section dm PC_DM_BASE
PC_SV:   .space 4                       // R0, R1, R3, I4 (interrupts off only)
PC_BUSY: .space 1
PC_T0:   .space 1
PC_SLOT: .space 1
PC_BUSY2: .space 1                      // the inner timer (PC_HOOK2)
PC_T02:  .space 1
PC_TAB:  .space PC_TABWORDS             // 2^bits x {entry, calls, S}: entries filled in by the patch

.section pm PC_PM_BASE
PC_HOOK:
    PUSH STS;
    BIT CLR MODE1 IRPTEN | PEYEN | BDCST9;
    NOP;
    DM(PC_SV + 0) = R0;
    DM(PC_SV + 1) = R1;
    DM(PC_SV + 3) = I4;
    R0 = I15;
    R0 = FEXT R0 BY PC_SHIFT:6;         // the slot
    R1 = LSHIFT R0 BY 1;
    R0 = R0 + R1;
    R1 = PC_TAB;
    R0 = R0 + R1;
    I4 = R0;
    R1 = DM(0, I4);
    R0 = I15;
    COMP(R0, R1);
    IF NE JUMP pc_plain;                // not a timed piece
    R1 = DM(PC_BUSY);
    R1 = PASS R1;
    IF NE JUMP pc_plain;                // a timed piece is running (an interrupt's pieces): untimed
    R1 = 1;
    DM(PC_BUSY) = R1;
    DM(PC_SLOT) = I4;
    R0 = EMUCLK;
    DM(PC_T0) = R0;
    R0 = DM(PC_SV + 0);
    R1 = DM(PC_SV + 1);
    I4 = DM(PC_SV + 3);
    POP STS;
    NOP;
    CALL (M15, I15);
    PUSH STS;
    BIT CLR MODE1 IRPTEN | PEYEN | BDCST9;
    NOP;
    DM(PC_SV + 0) = R0;
    R0 = EMUCLK;
    DM(PC_SV + 1) = R1;
    DM(PC_SV + 2) = R3;
    DM(PC_SV + 3) = I4;
    R1 = DM(PC_T0);
    R0 = R0 - R1;                       // the call's cycles
    I4 = DM(PC_SLOT);
    R3 = DM(1, I4);
    R1 = 1;
    R3 = R3 + R1;
    DM(1, I4) = R3;
    R3 = DM(2, I4);
    R1 = LSHIFT R3 BY -5;
    R3 = R3 - R1;
    R3 = R3 + R0;
    DM(2, I4) = R3;
    R0 = 0;
    DM(PC_BUSY) = R0;
    R0 = DM(PC_SV + 0);
    R1 = DM(PC_SV + 1);
    R3 = DM(PC_SV + 2);
    I4 = DM(PC_SV + 3);
    POP STS;
    NOP;
    RTS;
pc_plain:
    R0 = DM(PC_SV + 0);
    R1 = DM(PC_SV + 1);
    I4 = DM(PC_SV + 3);
    POP STS;
    NOP;
    JUMP (M15, I15);

// PC_HOOK2: one call inside a piece ("CALL (M12,I15) (DB);" at PC_INNER_AT, the patch makes it "CALL PC_HOOK2 (DB);"),
// timed the same way into the table's slot PC_INSLOT (its entry word: a marker the patch sets). Own busy flag: it runs
// inside a timed piece. Registers as PC_HOOK.
PC_HOOK2:
    PUSH STS;
    BIT CLR MODE1 IRPTEN | PEYEN | BDCST9;
    NOP;
    DM(PC_SV + 0) = R0;
    DM(PC_SV + 1) = R1;
    R1 = DM(PC_BUSY2);
    R1 = PASS R1;
    IF NE JUMP pc2_plain;
    R1 = 1;
    DM(PC_BUSY2) = R1;
    R0 = EMUCLK;
    DM(PC_T02) = R0;
    R0 = DM(PC_SV + 0);
    R1 = DM(PC_SV + 1);
    POP STS;
    NOP;
    CALL (M12, I15);
    PUSH STS;
    BIT CLR MODE1 IRPTEN | PEYEN | BDCST9;
    NOP;
    DM(PC_SV + 0) = R0;
    R0 = EMUCLK;
    DM(PC_SV + 1) = R1;
    DM(PC_SV + 2) = R3;
    DM(PC_SV + 3) = I4;
    R1 = DM(PC_T02);
    R0 = R0 - R1;
    I4 = PC_TAB + 3 * PC_INSLOT;
    R3 = DM(1, I4);
    R1 = 1;
    R3 = R3 + R1;
    DM(1, I4) = R3;
    R3 = DM(2, I4);
    R1 = LSHIFT R3 BY -5;
    R3 = R3 - R1;
    R3 = R3 + R0;
    DM(2, I4) = R3;
    R0 = 0;
    DM(PC_BUSY2) = R0;
    R0 = DM(PC_SV + 0);
    R1 = DM(PC_SV + 1);
    R3 = DM(PC_SV + 2);
    I4 = DM(PC_SV + 3);
    POP STS;
    NOP;
    RTS;
pc2_plain:
    R0 = DM(PC_SV + 0);
    R1 = DM(PC_SV + 1);
    POP STS;
    NOP;
    JUMP (M12, I15);
