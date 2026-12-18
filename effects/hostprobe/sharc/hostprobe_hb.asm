// hostprobe_hb.asm - heartbeat, USB memory reads and rescue commands from a timer interrupt (HOSTPROBE_HB=1 builds;
// needs HOSTPROBE_MBOX=1, not with HOSTPROBE_PCS: same vector). hostprobe_kernel.py appends this and calls
// hb_install from the Probe's entry while HB_ON is 0; from then on the interrupt runs whatever the preset.
//
// The core timer's high-priority interrupt (TMZHI, vector 0x8c010, unused by the stock firmware; see
// hostprobe_pcs.asm) runs hb_isr about 640 times a second, also while other DSP code is stuck (unless it masks
// interrupts). Each run, when the frames are 256 words:
//   TX frames (both), read by the ARM's memory window from its RX frames:
//     HB_W + 0..2      counter, interrupted PC (top of the PC stack), MB_POLLS (the Probe's call count)
//     HB_SNAPW + 0..7  the interrupted code's I0, I1, I2, I3, I8, R0, CURLCNTR, LCNTR
//     CMD_ACK + 0..2   the last command's tag, op and result
//   then serves one memory read (hostprobe_mbox.asm, mbox_serve) and one command:
//   RX frame words CMD_RQ + 0..4: tag (above the last one, as a signed number), op, a, b, tag ^ op ^ a ^ b ^ CMD_KEY
//     op 1  DM(a) = b                                          result 1
//     op 2  if a <= interrupted PC (24 bits) <= b: CURLCNTR = 1  result 1, else 0 (ends the interrupted
//           hardware loop on its next pass)
//     other ops: result 0xffffffff
// Keeps status (PUSH/POP STS), R0, R1, I4, L4 here; mbox_serve and cmd_poll keep what they use.

hb_install:
    R0 = 1;
    DM(HB_ON) = R0;
    PX = PM(hb_vec);
    PM(0x8c010) = PX;
    PX = PM(hb_vec + 1);
    PM(0x8c011) = PX;
    PX = PM(hb_vec + 2);
    PM(0x8c012) = PX;
    PX = PM(hb_vec + 3);
    PM(0x8c013) = PX;
    R0 = HB_PERIOD;
    TPERIOD = R0;
    TCOUNT = R0;
    BIT SET MODE2 0x20;
    BIT CLR IRPTL 0x10;
    BIT SET IMASK 0x10;
    RTS;

hb_vec:
    JUMP hb_isr;
    NOP;
    NOP;
    NOP;

hb_isr:
    PUSH STS;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(HB_S + 0) = R0;
    DM(HB_S + 1) = R1;
    R0 = I4;
    DM(HB_S + 2) = R0;
    R0 = L4;
    DM(HB_S + 3) = R0;
    L4 = 0;

    BIT TST IMASK 0x4000000;            // the stock tick, if live: keep it at one in 64 expiries
    IF NOT TF JUMP h_go;
    R0 = DM(HB_CNT);
    R1 = 63;
    R0 = R0 AND R1;
    IF EQ JUMP h_go;
    BIT CLR IRPTL 0x4000000;

h_go:
    R0 = PCSTK;                         // the interrupted PC, before any CALL here pushes its own
    DM(HB_PC) = R0;
    R0 = I0;                            // the interrupted code's registers
    DM(HB_SNAP + 0) = R0;
    R0 = I1;
    DM(HB_SNAP + 1) = R0;
    R0 = I2;
    DM(HB_SNAP + 2) = R0;
    R0 = I3;
    DM(HB_SNAP + 3) = R0;
    R0 = I8;
    DM(HB_SNAP + 4) = R0;
    R0 = DM(HB_S + 0);
    DM(HB_SNAP + 5) = R0;
    R0 = CURLCNTR;
    DM(HB_SNAP + 6) = R0;
    R0 = LCNTR;
    DM(HB_SNAP + 7) = R0;
    R0 = DM(HB_CNT);
    R0 = R0 + 1;
    DM(HB_CNT) = R0;
    R0 = DM(MB_TXLEN);
    R1 = 256;
    COMP(R0, R1);
    IF NE JUMP h_out;
    R0 = DM(MB_RXLEN);
    COMP(R0, R1);
    IF NE JUMP h_out;
    CALL cmd_poll;
    R0 = DM(MB_TXA);
    CALL h_put;
    R0 = DM(MB_TXB);
    CALL h_put;
    CALL mbox_serve;

h_out:
    R0 = DM(HB_S + 2);
    I4 = R0;
    R0 = DM(HB_S + 3);
    L4 = R0;
    R0 = DM(HB_S + 0);
    R1 = DM(HB_S + 1);
    POP STS;
    RTI;

h_put:                                  // R0 = a TX frame: heartbeat and snapshot words
    R1 = HB_W;
    R1 = R0 + R1;
    I4 = R1;
    R1 = DM(HB_CNT);
    DM(0, I4) = R1;
    R1 = DM(HB_PC);
    DM(1, I4) = R1;
    R1 = DM(MB_POLLS);
    DM(2, I4) = R1;
    R1 = HB_SNAPW;
    R1 = R0 + R1;
    I4 = R1;
    R1 = DM(HB_SNAP + 0);
    DM(0, I4) = R1;
    R1 = DM(HB_SNAP + 1);
    DM(1, I4) = R1;
    R1 = DM(HB_SNAP + 2);
    DM(2, I4) = R1;
    R1 = DM(HB_SNAP + 3);
    DM(3, I4) = R1;
    R1 = DM(HB_SNAP + 4);
    DM(4, I4) = R1;
    R1 = DM(HB_SNAP + 5);
    DM(5, I4) = R1;
    R1 = DM(HB_SNAP + 6);
    DM(6, I4) = R1;
    R1 = DM(HB_SNAP + 7);
    DM(7, I4) = R1;
    RTS;

cmd_poll:                               // one command from either RX frame
    DM(CMD_S + 0) = R0;
    DM(CMD_S + 1) = R1;
    DM(CMD_S + 2) = R2;
    DM(CMD_S + 3) = R3;
    DM(CMD_S + 4) = R4;
    DM(CMD_S + 5) = R5;
    R0 = DM(MB_RXA);
    CALL c_try;
    R0 = DM(MB_RXB);
    CALL c_try;
    R0 = DM(CMD_S + 0);
    R1 = DM(CMD_S + 1);
    R2 = DM(CMD_S + 2);
    R3 = DM(CMD_S + 3);
    R4 = DM(CMD_S + 4);
    R5 = DM(CMD_S + 5);
    RTS;

c_try:                                  // R0 = an RX frame
    R1 = CMD_RQ;
    R0 = R0 + R1;
    I4 = R0;
    R0 = DM(0, I4);                     // tag
    R0 = PASS R0;
    IF EQ RTS;
    R1 = DM(CMD_LAST);
    COMP(R0, R1);
    IF LE RTS;                          // tags only go up (signed): a stale command in the other frame never reruns
    R1 = DM(1, I4);                     // op
    R2 = DM(2, I4);                     // a
    R3 = DM(3, I4);                     // b
    R4 = R0 XOR R1;
    R4 = R4 XOR R2;
    R4 = R4 XOR R3;
    R5 = CMD_KEY;
    R4 = R4 XOR R5;
    R5 = DM(4, I4);
    COMP(R4, R5);
    IF NE RTS;
    DM(CMD_LAST) = R0;
    R4 = 1;
    COMP(R1, R4);
    IF NE JUMP c_op2;
    I4 = R2;                            // op 1: DM(a) = b
    DM(0, I4) = R3;
    R5 = 1;
    JUMP c_ack;
c_op2:
    R4 = 2;
    COMP(R1, R4);
    IF NE JUMP c_bad;
    R5 = 0;                             // op 2: a <= PC <= b: end the interrupted loop
    R4 = DM(HB_PC);
    R1 = 0xFFFFFF;
    R4 = R4 AND R1;
    COMP(R4, R2);
    IF LT JUMP c_ack2;
    COMP(R4, R3);
    IF GT JUMP c_ack2;
    R4 = 1;
    CURLCNTR = R4;
    R5 = 1;
c_ack2:
    R1 = 2;
    JUMP c_ack;
c_bad:
    R5 = 0xFFFFFFFF;
c_ack:                                  // R0 tag, R1 op, R5 result, into both TX frames
    R2 = DM(MB_TXA);
    R3 = CMD_ACK;
    R2 = R2 + R3;
    I4 = R2;
    DM(1, I4) = R1;
    DM(2, I4) = R5;
    DM(0, I4) = R0;
    R2 = DM(MB_TXB);
    R2 = R2 + R3;
    I4 = R2;
    DM(1, I4) = R1;
    DM(2, I4) = R5;
    DM(0, I4) = R0;
    RTS;
