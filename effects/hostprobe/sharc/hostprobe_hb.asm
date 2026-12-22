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
//     op 3  the interrupted code's registers into REG_DUMP      result: REG_DUMP's address (read it with usb_read)
//           0 heartbeat count, 1..16 R0-R15, 17..32 I0-I15, 33..48 M0-M15, 49..64 L0-L15, 65..80 B0-B15,
//           81 MODE1, 82 ASTATX, 83 MODE2, 84 IMASK, 85 IRPTL, 86 STKYX, 87 LADDR, 88 CURLCNTR, 89 LCNTR,
//           90 PC stack depth, 91.. the PC stack top first (the first 3 are this code's own returns)
//     op 4  16 back-to-back reads (b = 0) or writes of b (b != 0) at a, a+1, ..: result the EMUCLK cycles they took
//           (with the two EMUCLK reads; time an internal address too for the baseline)
//     op 5  16 reads at a, a+b, a+2b, ..: result the EMUCLK cycles they took
//     op 6  b words (1..120) from the frame's words 72.. to DM(a), a, a+1, ..; frame word 71 must hold their 32-bit
//           sum plus the tag: result b, else 0 and nothing written (tools/hotpatch.py: code and data without a flash)
//     op 7  b pairs (1..60) {address, value} from words 72..: DM(address) = value, all in one run (hooks switched
//           together); word 71 = the sum of the 2b words: result b, else 0 and nothing written
//     other ops: result 0xffffffff
// PC sampling (silent, read over USB): when DDR2 holds a bucket table at HB_PTAB (tools/pcs_blob.py's layout: magic,
// N, N sorted starts; sent at start-up by dspsend_patch.py --blob), every run counts the interrupted PC (bit 25, the
// ISA flag, cleared) in the bucket with the highest start at or below it (below the first: counter N), at HB_PD + 26 +
// bucket; HB_PD + 7 counts samples, + 22 the last PC below the first start, + 23 N, + 25 the highest bucket counted.
// The timer then restarts with a jittered count (period +-0x10000, xorshift) so samples do not lock to the audio
// block. tools/pcs_usb.py reads the counters.
// Keeps status (PUSH/POP STS), R0, R1, I4, L4 here; mbox_serve, cmd_poll and hb_pcs keep what they use.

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
    DM(HB_E + 0) = R0;                  // the interrupted MODE1 and ASTATX, before this code changes them; in SIMD
    R0 = MODE1;                         // mode each store also writes the next word (S0), hence the 2-word slots,
    DM(HB_E + 2) = R0;                  // and the reload below brings S0 back too
    R0 = ASTATX;
    DM(HB_E + 4) = R0;
    R0 = DM(HB_E + 0);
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
    CALL hb_pcs;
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

hb_pcs:                                 // count the interrupted PC (HB_PC) in its bucket; uses R0-R4, I4 (L4 = 0)
    R0 = DM(HB_PTAB);
    R1 = HB_PMAGIC;
    COMP(R0, R1);
    IF NE RTS;
    DM(HB_PS + 0) = R2;
    DM(HB_PS + 1) = R3;
    DM(HB_PS + 2) = R4;
    R2 = DM(HB_PX);                     // the next period, jittered (xorshift32)
    R3 = LSHIFT R2 BY 13;
    R2 = R2 XOR R3;
    R3 = LSHIFT R2 BY -17;
    R2 = R2 XOR R3;
    R3 = LSHIFT R2 BY 5;
    R2 = R2 XOR R3;
    DM(HB_PX) = R2;
    R3 = 0x1FFFF;
    R2 = R2 AND R3;
    R3 = HB_PERIOD - 0x10000;
    R2 = R2 + R3;
    TCOUNT = R2;
    R2 = DM(HB_PD + 7);
    R2 = R2 + 1;
    DM(HB_PD + 7) = R2;
    R0 = DM(HB_PC);
    R0 = BCLR R0 BY 25;
    R3 = DM(HB_PTAB + 1);               // hi = N
    R1 = DM(HB_PTAB + 2);
    COMP(R1, R0);
    IF LE JUMP hp_in;
    DM(HB_PD + 22) = R0;
    R2 = PASS R3;
    JUMP hp_count;
hp_in:
    R2 = 0;                             // lo
hp_step:
    R4 = R3 - R2;
    R1 = 1;
    COMP(R4, R1);
    IF LE JUMP hp_count;
    R4 = R2 + R3;
    R4 = LSHIFT R4 BY -1;
    R1 = HB_PTAB + 2;
    R1 = R1 + R4;
    I4 = R1;
    R1 = DM(0, I4);
    COMP(R1, R0);
    IF GT JUMP hp_hi;
    R2 = PASS R4;
    JUMP hp_step;
hp_hi:
    R3 = PASS R4;
    JUMP hp_step;
hp_count:
    R1 = DM(HB_PD + 25);
    COMP(R2, R1);
    IF LE JUMP hp_inc;
    DM(HB_PD + 25) = R2;
hp_inc:
    R1 = HB_PD + 26;
    R1 = R1 + R2;
    I4 = R1;
    R1 = DM(0, I4);
    R1 = R1 + 1;
    DM(0, I4) = R1;
    R3 = DM(HB_PTAB + 1);
    DM(HB_PD + 23) = R3;
    R2 = DM(HB_PS + 0);
    R3 = DM(HB_PS + 1);
    R4 = DM(HB_PS + 2);
    RTS;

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
    IF NE JUMP c_op3;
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
c_op3:
    R4 = 3;
    COMP(R1, R4);
    IF NE JUMP c_op4;
    DM(CMD_T) = R0;
    CALL rd_run;
    R0 = DM(CMD_T);
    R1 = 3;
    R5 = REG_DUMP;                      // result: where the dump is
    JUMP c_ack;
c_op4:
    R4 = 4;
    COMP(R1, R4);
    IF NE JUMP c_op5;
    I4 = R2;                            // op 4: time 16 accesses at a
    R3 = PASS R3;
    IF NE JUMP c_op4w;
    R4 = EMUCLK;
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R2 = DM(I4, 1);
    R5 = EMUCLK;
    JUMP c_op4e;
c_op4w:
    R4 = EMUCLK;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    DM(I4, 1) = R3;
    R5 = EMUCLK;
c_op4e:
    R5 = R5 - R4;
    R1 = 4;
    JUMP c_ack;
c_op5:
    R4 = 5;
    COMP(R1, R4);
    IF NE JUMP c_op6;
    R4 = M4;                            // op 5: time 16 reads at stride b (M4 kept)
    DM(CMD_T) = R4;
    I4 = R2;
    M4 = R3;
    R4 = EMUCLK;
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R2 = DM(I4, M4);
    R5 = EMUCLK;
    R5 = R5 - R4;
    R4 = DM(CMD_T);
    M4 = R4;
    R1 = 5;
    JUMP c_ack;
c_op6:                                  // op 6: b words (1..120) from this RX frame's words 72.. to DM(a); frame
    R4 = 6;                             // word 71 = their 32-bit sum, or nothing is written (result 0)
    COMP(R1, R4);
    IF NE JUMP c_op7;
    R5 = 0;
    R4 = PASS R3;
    IF LE JUMP c_op6e;
    R4 = 120;
    COMP(R3, R4);
    IF GT JUMP c_op6e;
    DM(CMD_T + 1) = R0;                 // tag
    R4 = M4;
    DM(CMD_T) = R4;
    R4 = I4;                            // I4 = the frame + CMD_RQ
    R1 = CMD_RQ - 72;
    R4 = R4 - R1;
    I4 = R4;                            // the payload
    R1 = DM(-1, I4);                    // its sum
    R0 = 0;
    R4 = R3;
c6_sum:
    R5 = DM(I4, 1);
    R0 = R0 + R5;
    R4 = R4 - 1;
    IF NE JUMP c6_sum;
    R5 = DM(CMD_T + 1);                 // + the tag: a frame the ARM has since cleared (zeros) never passes
    R0 = R0 + R5;
    R5 = 0;
    COMP(R0, R1);
    IF NE JUMP c6_end;
    R4 = I4;
    R4 = R4 - R3;
    I4 = R4;                            // the payload again
    R2 = R2 - R4;
    R2 = R2 - 1;
    M4 = R2;                            // DM(M4, I4) after the post-increment = a + k
    R4 = R3;
c6_wr:
    R0 = DM(I4, 1);
    DM(M4, I4) = R0;
    R4 = R4 - 1;
    IF NE JUMP c6_wr;
    R5 = R3;                            // result: the count
c6_end:
    R4 = DM(CMD_T);
    M4 = R4;
    R0 = DM(CMD_T + 1);
c_op6e:
    R1 = 6;
    JUMP c_ack;
c_op7:                                  // op 7: b pairs (1..60) {address, value} from words 72..: DM(address) =
    R4 = 7;                             // value, all in this run; word 71 = the sum of the 2b words, or nothing
    COMP(R1, R4);                       // is written (result 0)
    IF NE JUMP c_bad;
    R5 = 0;
    R4 = PASS R3;
    IF LE JUMP c_op7e;
    R4 = 60;
    COMP(R3, R4);
    IF GT JUMP c_op7e;
    DM(CMD_T + 1) = R0;
    R4 = I4;
    R1 = CMD_RQ - 72;
    R4 = R4 - R1;
    I4 = R4;
    R1 = DM(-1, I4);
    R0 = 0;
    R4 = R3 + R3;
c7_sum:
    R5 = DM(I4, 1);
    R0 = R0 + R5;
    R4 = R4 - 1;
    IF NE JUMP c7_sum;
    R5 = DM(CMD_T + 1);
    R0 = R0 + R5;
    R5 = 0;
    COMP(R0, R1);
    IF NE JUMP c7_end;
    R4 = I4;
    R4 = R4 - R3;
    R4 = R4 - R3;
    R2 = R4;                            // the pairs
    R4 = R3;
c7_wr:
    I4 = R2;
    R0 = DM(0, I4);                     // address
    R1 = DM(1, I4);                     // value
    I4 = R0;
    DM(0, I4) = R1;
    R0 = 2;
    R2 = R2 + R0;
    R4 = R4 - 1;
    IF NE JUMP c7_wr;
    R5 = R3;
c7_end:
    R0 = DM(CMD_T + 1);
c_op7e:
    R1 = 7;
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

rd_run:                               // op 3: the interrupted code's registers into REG_DUMP (layout above)
    R2 = DM(HB_CNT);
    DM(REG_DUMP + 0) = R2;
    R2 = DM(HB_S + 0);
    DM(REG_DUMP + 1) = R2;
    R2 = DM(HB_S + 1);
    DM(REG_DUMP + 2) = R2;
    R2 = DM(CMD_S + 2);
    DM(REG_DUMP + 3) = R2;
    R2 = DM(CMD_S + 3);
    DM(REG_DUMP + 4) = R2;
    R2 = DM(CMD_S + 4);
    DM(REG_DUMP + 5) = R2;
    R2 = DM(CMD_S + 5);
    DM(REG_DUMP + 6) = R2;
    DM(REG_DUMP + 7) = R6;
    DM(REG_DUMP + 8) = R7;
    DM(REG_DUMP + 9) = R8;
    DM(REG_DUMP + 10) = R9;
    DM(REG_DUMP + 11) = R10;
    DM(REG_DUMP + 12) = R11;
    DM(REG_DUMP + 13) = R12;
    DM(REG_DUMP + 14) = R13;
    DM(REG_DUMP + 15) = R14;
    DM(REG_DUMP + 16) = R15;
    R2 = I0;
    DM(REG_DUMP + 17) = R2;
    R2 = I1;
    DM(REG_DUMP + 18) = R2;
    R2 = I2;
    DM(REG_DUMP + 19) = R2;
    R2 = I3;
    DM(REG_DUMP + 20) = R2;
    R2 = DM(HB_S + 2);
    DM(REG_DUMP + 21) = R2;
    R2 = I5;
    DM(REG_DUMP + 22) = R2;
    R2 = I6;
    DM(REG_DUMP + 23) = R2;
    R2 = I7;
    DM(REG_DUMP + 24) = R2;
    R2 = I8;
    DM(REG_DUMP + 25) = R2;
    R2 = I9;
    DM(REG_DUMP + 26) = R2;
    R2 = I10;
    DM(REG_DUMP + 27) = R2;
    R2 = I11;
    DM(REG_DUMP + 28) = R2;
    R2 = I12;
    DM(REG_DUMP + 29) = R2;
    R2 = I13;
    DM(REG_DUMP + 30) = R2;
    R2 = I14;
    DM(REG_DUMP + 31) = R2;
    R2 = I15;
    DM(REG_DUMP + 32) = R2;
    R2 = M0;
    DM(REG_DUMP + 33) = R2;
    R2 = M1;
    DM(REG_DUMP + 34) = R2;
    R2 = M2;
    DM(REG_DUMP + 35) = R2;
    R2 = M3;
    DM(REG_DUMP + 36) = R2;
    R2 = M4;
    DM(REG_DUMP + 37) = R2;
    R2 = M5;
    DM(REG_DUMP + 38) = R2;
    R2 = M6;
    DM(REG_DUMP + 39) = R2;
    R2 = M7;
    DM(REG_DUMP + 40) = R2;
    R2 = M8;
    DM(REG_DUMP + 41) = R2;
    R2 = M9;
    DM(REG_DUMP + 42) = R2;
    R2 = M10;
    DM(REG_DUMP + 43) = R2;
    R2 = M11;
    DM(REG_DUMP + 44) = R2;
    R2 = M12;
    DM(REG_DUMP + 45) = R2;
    R2 = M13;
    DM(REG_DUMP + 46) = R2;
    R2 = M14;
    DM(REG_DUMP + 47) = R2;
    R2 = M15;
    DM(REG_DUMP + 48) = R2;
    R2 = L0;
    DM(REG_DUMP + 49) = R2;
    R2 = L1;
    DM(REG_DUMP + 50) = R2;
    R2 = L2;
    DM(REG_DUMP + 51) = R2;
    R2 = L3;
    DM(REG_DUMP + 52) = R2;
    R2 = DM(HB_S + 3);
    DM(REG_DUMP + 53) = R2;
    R2 = L5;
    DM(REG_DUMP + 54) = R2;
    R2 = L6;
    DM(REG_DUMP + 55) = R2;
    R2 = L7;
    DM(REG_DUMP + 56) = R2;
    R2 = L8;
    DM(REG_DUMP + 57) = R2;
    R2 = L9;
    DM(REG_DUMP + 58) = R2;
    R2 = L10;
    DM(REG_DUMP + 59) = R2;
    R2 = L11;
    DM(REG_DUMP + 60) = R2;
    R2 = L12;
    DM(REG_DUMP + 61) = R2;
    R2 = L13;
    DM(REG_DUMP + 62) = R2;
    R2 = L14;
    DM(REG_DUMP + 63) = R2;
    R2 = L15;
    DM(REG_DUMP + 64) = R2;
    R2 = B0;
    DM(REG_DUMP + 65) = R2;
    R2 = B1;
    DM(REG_DUMP + 66) = R2;
    R2 = B2;
    DM(REG_DUMP + 67) = R2;
    R2 = B3;
    DM(REG_DUMP + 68) = R2;
    R2 = B4;
    DM(REG_DUMP + 69) = R2;
    R2 = B5;
    DM(REG_DUMP + 70) = R2;
    R2 = B6;
    DM(REG_DUMP + 71) = R2;
    R2 = B7;
    DM(REG_DUMP + 72) = R2;
    R2 = B8;
    DM(REG_DUMP + 73) = R2;
    R2 = B9;
    DM(REG_DUMP + 74) = R2;
    R2 = B10;
    DM(REG_DUMP + 75) = R2;
    R2 = B11;
    DM(REG_DUMP + 76) = R2;
    R2 = B12;
    DM(REG_DUMP + 77) = R2;
    R2 = B13;
    DM(REG_DUMP + 78) = R2;
    R2 = B14;
    DM(REG_DUMP + 79) = R2;
    R2 = B15;
    DM(REG_DUMP + 80) = R2;
    R2 = DM(HB_E + 2);
    DM(REG_DUMP + 81) = R2;
    R2 = DM(HB_E + 4);
    DM(REG_DUMP + 82) = R2;
    R2 = MODE2;
    DM(REG_DUMP + 83) = R2;
    R2 = IMASK;
    DM(REG_DUMP + 84) = R2;
    R2 = IRPTL;
    DM(REG_DUMP + 85) = R2;
    R2 = STKYX;
    DM(REG_DUMP + 86) = R2;
    R2 = LADDR;
    DM(REG_DUMP + 87) = R2;
    R2 = CURLCNTR;
    DM(REG_DUMP + 88) = R2;
    R2 = LCNTR;
    DM(REG_DUMP + 89) = R2;
    R3 = PCSTKP;                        // the PC stack, top first: this code's own 3 return addresses, the
    DM(REG_DUMP + 90) = R3;             // interrupted PC, then its callers (and active loops' top addresses)
    R2 = REG_DUMP + 91;
    I4 = R2;
    R4 = R3;
    R5 = 1;
rd_pop:
    R4 = PASS R4;
    IF EQ JUMP rd_push;
    R2 = PCSTK;
    DM(0, I4) = R2;
    POP PCSTK;
    NOP;
    R2 = I4;
    R2 = R2 + R5;
    I4 = R2;
    R4 = R4 - R5;
    JUMP rd_pop;
rd_push:                                // back in the same order: the stack is as it was
    R3 = PASS R3;
    IF EQ RTS;
    R2 = I4;
    R2 = R2 - R5;
    I4 = R2;
    R2 = DM(0, I4);
    PUSH PCSTK;
    NOP;
    PCSTK = R2;
    NOP;
    R3 = R3 - R5;
    JUMP rd_push;
