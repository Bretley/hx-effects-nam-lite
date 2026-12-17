// dsp_write.asm - a DSP command that writes the message's words at an address (tools/dspwrite_patch.py).
//
// The ARM's commands reach the DSP's dispatcher (VISA 0x175a26), which reads each message's two header words
// (`cmd << 24 | body words`, target), then jumps through the table at DM 0xc53f5 (cmd 1..0x28) with:
//   R4 = the message stream (0xc64d0), R7 = R8 = body words, R9 = body words - 1, I4 = I6 - 0x60 (a local buffer
//   in the dispatcher's frame, which the stock handlers use for their own header words).
// A handler ends by jumping to 0x175a7e with R15 = 0 (done), or to 0x175a7d with R0 < 0 (an error; the dispatcher
// replies with it). R13, R10 and I6 are the dispatcher's own and are left alone (the calls preserve them).
//
// This command's body: the DM address, then the words to write there (normal-word addresses: internal memory
// or DDR2). It reads the address with the stream's read method (vtable word 0: R4 stream, R8 destination,
// R12 words; R0 < 0 on an error), then reads the rest straight to the address.
//
// The calls follow the compiled C's: R2 = I6, I6 = I7, push the old I6 and the return address - 1; the callee
// returns with JUMP (M14,I12) (M14 = 1) and restores I6 and I7. Written without delay slots.

.equ DW_STREAM, 0xC64D0
.equ DW_EXIT_OK, DW_OK_ADDR
.equ DW_EXIT_ERR, DW_ERR_ADDR

.section pm DW_PM_BASE
DW_HANDLER:
    R7 = PASS R7;                       // at least the address word
    IF EQ JUMP dw_bad;
    R12 = R7 - 1;
    DM(-0x5F, I6) = R12;                // the data words, kept across the call (the dispatcher's frame)
    R8 = I4;                            // the address word -> DM(-0x60, I6)
    R12 = 1;
    R4 = DW_STREAM;
    I4 = DM(DW_STREAM);
    I12 = DM(0, I4);
    R2 = I6;
    I6 = I7;
    DM(I7, M7) = R2;
    R2 = dw_a - 1;
    DM(I7, M7) = R2;
    JUMP (M13, I12);
dw_a:
    R0 = PASS R0;
    IF LT JUMP DW_EXIT_ERR;
    R12 = DM(-0x5F, I6);
    R12 = PASS R12;
    IF EQ JUMP dw_ok;
    R8 = DM(-0x60, I6);                 // the data, straight to the address
    R4 = DW_STREAM;
    I4 = DM(DW_STREAM);
    I12 = DM(0, I4);
    R2 = I6;
    I6 = I7;
    DM(I7, M7) = R2;
    R2 = dw_b - 1;
    DM(I7, M7) = R2;
    JUMP (M13, I12);
dw_b:
    R0 = PASS R0;
    IF LT JUMP DW_EXIT_ERR;
dw_ok:
    R15 = 0;
    JUMP DW_EXIT_OK;
dw_bad:
    R0 = -0x21;                         // as the stock handlers' "bad message"
    JUMP DW_EXIT_ERR;
