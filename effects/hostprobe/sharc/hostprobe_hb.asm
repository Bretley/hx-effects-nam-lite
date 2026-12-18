// hostprobe_hb.asm - a heartbeat in the SPI frames' tails (HOSTPROBE_HB=1 builds only; hostprobe_kernel.py appends
// this and calls hb_install from the Probe's entry while HB_ON is 0). Not with HOSTPROBE_PCS (same vector).
//
// The core timer's high-priority interrupt (TMZHI, vector 0x8c010, unused by the stock firmware; see
// hostprobe_pcs.asm) runs hb_isr about 640 times a second. Each run writes into both TX frames (DM(0xc45b3),
// DM(0xc45b7), when their length is 256):
//     word HB_W + 0   a counter, +1 per run
//     word HB_W + 1   the interrupted PC (top of the PC stack)
//     word HB_W + 2   MB_POLLS: the Probe's call count (moves only while the audio path runs)
// The ARM's USB memory window reads them from its RX frames, also while the DSP is stuck, if the SPI keeps going.
// Keeps status (PUSH/POP STS), R0, R1, I4, L4. No loop; the PC is taken before the one call (h_put).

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
    R0 = PCSTK;                         // the interrupted PC, before CALL h_put pushes its own
    DM(HB_PC) = R0;
    R0 = DM(HB_CNT);
    R0 = R0 + 1;
    DM(HB_CNT) = R0;
    R0 = DM(MB_TXLEN);
    R1 = 256;
    COMP(R0, R1);
    IF NE JUMP h_out;
    R0 = DM(MB_TXA);
    CALL h_put;
    R0 = DM(MB_TXB);
    CALL h_put;

h_out:
    R0 = DM(HB_S + 2);
    I4 = R0;
    R0 = DM(HB_S + 3);
    L4 = R0;
    R0 = DM(HB_S + 0);
    R1 = DM(HB_S + 1);
    POP STS;
    RTI;

h_put:                                  // R0 = a TX frame
    R1 = HB_W;
    R0 = R0 + R1;
    I4 = R0;
    R0 = DM(HB_CNT);
    DM(0, I4) = R0;
    R0 = DM(HB_PC);
    DM(1, I4) = R0;
    R0 = DM(MB_POLLS);
    DM(2, I4) = R0;
    RTS;
