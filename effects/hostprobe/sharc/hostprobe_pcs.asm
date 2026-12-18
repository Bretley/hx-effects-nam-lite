// hostprobe_pcs.asm - PC sampling for the Probe (HOSTPROBE_PCS=1 builds only; hostprobe_kernel.py appends this to
// hostprobe_kernel.asm and calls pcs_install from the Probe's entry while PCS_ON is 0).
//
// What it measures: where the DSP spends its time, by function. The core timer's high-priority interrupt (TMZHI,
// vector 0x8c010, IRPTL/IMASK bit 4), which the stock firmware leaves unused (its vector is a self-jump), samples
// the interrupted PC (the top of the PC stack) about 640 times a second and counts it in the bucket whose start is
// the highest one at or below it. The buckets (sorted starts) and the counters are in DDR2 below heap 3, sent there
// at start-up by tools/dspsend_patch.py --blob (pcs_blob.py makes the blob from the built image); the Probe's Mode
// Mem pages are the diagnostic words and the counters, so a recording (tools/dsp_mem.py) reads them.
//
// The timer: the stock firmware runs it as a 10 Hz tick (TPERIOD 45,000,000 cycles at 0x1754e8; its handler on
// the low-priority vector TMZLI, 0x8c080) but leaves TMZLI masked (no IMASK write sets an IRPTL bit 24..30). The
// install sets TPERIOD to 1/64 of that; every sample sets TCOUNT to the period plus a zero-mean jitter of up to
// +-65,536 cycles (about +-0.4 audio block), so samples do not lock to the 16-sample audio cycle. Should IMASK
// have bit 26 set (TMZLI live) at a sample, the ISR clears TMZLI's latch at 63 of every 64 expiries, which keeps
// that tick at its rate (counted in diag word 12).
//
// The ISR keeps everything it touches: status by PUSH STS / POP STS (ASTAT, MODE1), R0-R4, I4 and L4 in PCS_S
// (internal DM), in whatever register set is live (the stock dispatcher runs on the secondary set). SIMD and
// broadcast loads are off from the second instruction on. No hardware loop, no call.
//
// Diagnostic words (PCS_D + k): 0 installed (1), 1 IMASK, 2 MODE2, 3 TPERIOD, 4 TCOUNT, 5 LIRPTL, 6 MODE1 at the
// install; 7 samples; 8 / 9 IRPTL at entry, AND / OR of all samples; 10 / 11 MODE1 in the ISR, OR / AND; 12 TMZLI
// expiries seen live; 13..20 the first 8 sampled PCs; 21 the last; 22 the PC of the last sample in no bucket
// (below the first start); 23 buckets (N, from the table); 24 TCOUNT read at the ISR's start (last); 25 the
// highest bucket index counted.

pcs_install:
    R0 = DM(PCS_TAB);                   // the table's magic: no table, no sampling (try again next call)
    R1 = PCS_MAGIC;
    COMP(R0, R1);
    IF NE JUMP pcs_iret;
    R0 = IMASK;
    DM(PCS_D + 1) = R0;
    R0 = MODE2;
    DM(PCS_D + 2) = R0;
    R0 = TPERIOD;
    DM(PCS_D + 3) = R0;
    R0 = TCOUNT;
    DM(PCS_D + 4) = R0;
    R0 = LRPTL;
    DM(PCS_D + 5) = R0;
    R0 = MODE1;
    DM(PCS_D + 6) = R0;
    R0 = DM(PCS_TAB + 1);
    DM(PCS_D + 23) = R0;
    R0 = 1;
    DM(PCS_ON) = R0;
    PX = PM(pcs_vec);                   // the vector: as the stock firmware rewrites RSTI's (0x1728d2)
    PM(0x8c010) = PX;
    PX = PM(pcs_vec + 1);
    PM(0x8c011) = PX;
    PX = PM(pcs_vec + 2);
    PM(0x8c012) = PX;
    PX = PM(pcs_vec + 3);
    PM(0x8c013) = PX;
    R0 = PCS_PERIOD;
    TPERIOD = R0;
    TCOUNT = R0;
    BIT SET MODE2 0x20;                 // TIMEN (the stock tick has it on already)
    BIT CLR IRPTL 0x10;                 // TMZHI has latched at every expiry since boot
    BIT SET IMASK 0x10;
    R0 = 1;
    DM(PCS_D + 0) = R0;
pcs_iret:
    RTS;

pcs_vec:                                // copied to 0x8c010..0x8c013, never run here
    JUMP pcs_isr;
    NOP;
    NOP;
    NOP;

pcs_isr:
    PUSH STS;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(PCS_S + 0) = R0;
    DM(PCS_S + 1) = R1;
    DM(PCS_S + 2) = R2;
    DM(PCS_S + 3) = R3;
    DM(PCS_S + 4) = R4;
    R0 = I4;
    DM(PCS_S + 5) = R0;
    R0 = L4;
    DM(PCS_S + 6) = R0;
    L4 = 0;
    R0 = TCOUNT;
    DM(PCS_D + 24) = R0;

    // ---- the next period, jittered (xorshift32)
    R2 = DM(PCS_X);
    R3 = LSHIFT R2 BY 13;
    R2 = R2 XOR R3;
    R3 = LSHIFT R2 BY -17;
    R2 = R2 XOR R3;
    R3 = LSHIFT R2 BY 5;
    R2 = R2 XOR R3;
    DM(PCS_X) = R2;
    R3 = 0x1FFFF;
    R2 = R2 AND R3;
    R3 = PCS_PERIOD - 0x10000;
    R2 = R2 + R3;
    TCOUNT = R2;

    // ---- the stock tick, if live: keep it at one in 64 expiries
    BIT TST IMASK 0x4000000;
    IF NOT TF JUMP p_diag;
    R2 = DM(PCS_D + 12);
    R2 = R2 + 1;
    DM(PCS_D + 12) = R2;
    R3 = 63;
    R2 = R2 AND R3;
    IF EQ JUMP p_diag;
    BIT CLR IRPTL 0x4000000;

p_diag:
    R1 = IRPTL;
    R2 = DM(PCS_D + 8);
    R2 = R2 AND R1;
    DM(PCS_D + 8) = R2;
    R2 = DM(PCS_D + 9);
    R2 = R2 OR R1;
    DM(PCS_D + 9) = R2;
    R1 = MODE1;
    R2 = DM(PCS_D + 10);
    R2 = R2 OR R1;
    DM(PCS_D + 10) = R2;
    R2 = DM(PCS_D + 11);
    R2 = R2 AND R1;
    DM(PCS_D + 11) = R2;
    R0 = PCSTK;                         // the interrupted PC
    DM(PCS_D + 21) = R0;
    R2 = DM(PCS_D + 7);
    R2 = R2 + 1;
    DM(PCS_D + 7) = R2;
    R3 = 8;
    COMP(R2, R3);
    IF GT JUMP p_find;
    R3 = PCS_D + 12;
    R3 = R3 + R2;
    I4 = R3;
    DM(0, I4) = R0;

    // ---- the bucket: the highest start at or below the PC (binary search); below the first, bucket N
p_find:
    R3 = DM(PCS_TAB + 1);               // hi = N
    R1 = DM(PCS_STARTS);
    COMP(R1, R0);
    IF LE JUMP p_in;
    DM(PCS_D + 22) = R0;
    R2 = PASS R3;
    JUMP p_count;
p_in:
    R2 = 0;                             // lo
p_step:
    R4 = R3 - R2;
    R1 = 1;
    COMP(R4, R1);
    IF LE JUMP p_count;
    R4 = R2 + R3;
    R4 = LSHIFT R4 BY -1;
    R1 = PCS_STARTS;
    R1 = R1 + R4;
    I4 = R1;
    R1 = DM(0, I4);
    COMP(R1, R0);
    IF GT JUMP p_hi;
    R2 = PASS R4;
    JUMP p_step;
p_hi:
    R3 = PASS R4;
    JUMP p_step;

p_count:
    R1 = DM(PCS_D + 25);
    COMP(R2, R1);
    IF LE JUMP p_inc;
    DM(PCS_D + 25) = R2;
p_inc:
    R1 = PCS_CNT;
    R1 = R1 + R2;
    I4 = R1;
    R1 = DM(0, I4);
    R1 = R1 + 1;
    DM(0, I4) = R1;

    R0 = DM(PCS_S + 5);
    I4 = R0;
    R0 = DM(PCS_S + 6);
    L4 = R0;
    R0 = DM(PCS_S + 0);
    R1 = DM(PCS_S + 1);
    R2 = DM(PCS_S + 2);
    R3 = DM(PCS_S + 3);
    R4 = DM(PCS_S + 4);
    POP STS;
    RTI;
