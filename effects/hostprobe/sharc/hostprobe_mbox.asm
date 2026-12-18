// hostprobe_mbox.asm - a USB memory read through the SPI frame tails (HOSTPROBE_MBOX=1 builds only;
// hostprobe_kernel.py appends this to hostprobe_kernel.asm and calls mbox_poll from the Probe's entry).
//
// The DSP and the ARM swap fixed 256-word SPI frames all the time (the DSP's driver, VISA 0x175096 / 0x1750ae:
// TX frames at DM(0xc45b3) and DM(0xc45b7), RX frames at DM(0xc45a7) and DM(0xc45ab), lengths DM(0xc45bb) /
// DM(0xc45ba); header 0xfacef00d in word 0, trailer 0xd00fecaf in the last word). Real packets use the first
// ~70 words; the rest of each frame is carried every time and read by nobody. The ARM's USB memory window
// (tools/memwin_patch.py) can poke the ARM's TX frames and peek its RX frames, so the tails make a mailbox:
//
//   request, RX frame words MB_RQ..+3:  tag (above the last one, signed), address, count (1..MB_MAXN, 100), tag ^ address ^ count ^ MB_KEY
//   reply,   TX frame words MB_RP..:    tag, address, count, then the words, and at MB_RP + 3 + MB_MAXN the sum
//                                       of tag, address, count and the words. Written into both TX frames; the
//                                       tag last.
//
// Called once per Probe call (each audio block): reads both RX frames, answers a request whose tag is new and
// whose check holds. Keeps R0-R7 and I4 in MB_S; uses no loop hardware.

mbox_poll:                              // the Probe's call: count it, then serve
    DM(MB_S + 0) = R0;
    R0 = DM(MB_POLLS);
    R0 = R0 + 1;
    DM(MB_POLLS) = R0;
    R0 = DM(MB_S + 0);
mbox_serve:                             // also called from the heartbeat interrupt (HOSTPROBE_HB=1)
    DM(MB_S + 0) = R0;
    DM(MB_S + 1) = R1;
    DM(MB_S + 2) = R2;
    DM(MB_S + 3) = R3;
    DM(MB_S + 4) = R4;
    DM(MB_S + 5) = R5;
    DM(MB_S + 6) = R6;
    DM(MB_S + 7) = R7;
    DM(MB_S + 8) = I4;
    R0 = DM(MB_RXA);
    CALL mb_try;
    R0 = DM(MB_RXB);
    CALL mb_try;
    R0 = DM(MB_S + 0);
    R1 = DM(MB_S + 1);
    R2 = DM(MB_S + 2);
    R3 = DM(MB_S + 3);
    R4 = DM(MB_S + 4);
    R5 = DM(MB_S + 5);
    R6 = DM(MB_S + 6);
    R7 = DM(MB_S + 7);
    I4 = DM(MB_S + 8);
    RTS;

mb_try:                                 // R0 = an RX frame
    R1 = DM(MB_RXLEN);
    R2 = MB_FRAME;
    COMP(R1, R2);
    IF NE RTS;                          // not the frame size this was written for: do nothing
    R1 = MB_RQ;
    R0 = R0 + R1;
    I4 = R0;
    R0 = DM(0, I4);                     // tag
    R1 = DM(1, I4);                     // address
    R2 = DM(2, I4);                     // count
    R3 = DM(3, I4);                     // check
    R0 = PASS R0;
    IF EQ RTS;
    R4 = DM(MB_LAST);
    COMP(R0, R4);
    IF LE RTS;                          // answered already, or older (tags only go up, as signed numbers)
    R4 = R0 XOR R1;
    R4 = R4 XOR R2;
    R5 = MB_KEY;
    R4 = R4 XOR R5;
    COMP(R3, R4);
    IF NE RTS;                          // stale words, not a request
    R2 = PASS R2;
    IF LE RTS;
    R5 = MB_MAXN;
    COMP(R2, R5);
    IF GT RTS;
    DM(MB_LAST) = R0;
    R6 = DM(MB_TXA);
    CALL mb_put;
    R6 = DM(MB_TXB);
    CALL mb_put;
    R4 = DM(MB_DONE);
    R4 = R4 + 1;
    DM(MB_DONE) = R4;
    RTS;

mb_put:                                 // R6 = a TX frame; R0 tag, R1 address, R2 count
    R3 = DM(MB_TXLEN);
    R4 = MB_FRAME;
    COMP(R3, R4);
    IF NE RTS;
    R3 = MB_RP;
    R6 = R6 + R3;                       // the reply's first word
    R7 = MB_RP_SUM;
    R7 = R6 + R7;
    I4 = R7;
    R7 = 0;
    DM(0, I4) = R7;                     // the sum's word cleared first, so a torn read never checks
    I4 = R6;
    DM(0, I4) = R7;                     // and the tag
    R5 = R0 + R1;                       // the sum
    R5 = R5 + R2;
    R3 = R1;                            // from
    R4 = R2;                            // count
    R7 = 3;
    R6 = R6 + R7;                       // to
mp_l:
    I4 = R3;
    R7 = DM(0, I4);
    R5 = R5 + R7;
    I4 = R6;
    DM(0, I4) = R7;
    R3 = R3 + 1;
    R6 = R6 + 1;
    R4 = R4 - 1;
    IF NE JUMP mp_l;
    R6 = R6 - R2;
    R7 = 3;
    R6 = R6 - R7;                       // the reply's first word again
    I4 = R6;
    DM(MB_RP_SUM, I4) = R5;
    DM(1, I4) = R1;
    DM(2, I4) = R2;
    DM(0, I4) = R0;                     // the tag last
    RTS;
