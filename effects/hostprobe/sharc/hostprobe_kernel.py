#!/usr/bin/env python3
"""hostprobe_kernel.py - build and check the host probe (hostprobe_kernel.asm) for the HX Effects SHARC.

usage: hostprobe_kernel.py [-o out.asm] [--check] [--seconds S] [--place b2]

  --check   run it in ssim against the C reference (effects/hostprobe through effects/out/libfx.so), every output
            word identical, with the register contract, the memory it may write and a cycle budget; with a host
            call-list entry and instance struct in simulated memory whose words 6 and 7 give the block the graph asks
            for (then the memory test writes and checks its two words), and again with an empty one (it writes
            nothing there); then a long run through three whole frames (9 s) with the meter's windows in them.

The probe image (build_all.py --hostprobe) puts it on Drum Chapel's host in Drum Chapel's place, its graph member
asking for SDR_REQ SDRAM words. tools/input_level.py decodes its frames from a recording of the unit's output.
"""
import ctypes
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'common'))
import kernel_rig as kr  # noqa: E402
import ssim  # noqa: E402

# = hostprobe.h
WIN_CALLS, SYM, NPILOT, NWORDS, NGAP, NSIN = 3000, 120, 80, 34, 40, 48
NBITS = 32 * NWORDS
NSYM = NPILOT + NBITS + NGAP
SYNC, MAGIC, SDR_REQ, PAT_A, PAT_B = 0x9E3779B9, 0x50524233, 0x60000, 0xA5C3F00D, 0x5A3C0FF2
IDLE_ADDR, IDLE_TEST = 0xC28C9, 0x42500000      # the DSP's idle word (hostprobe.h); a value for the check
LSYM, LPILOT, LNWORDS, LNGAP, MAGIC_L = 480, 20, 6, 10, 0x5052424C   # Mode Load (hostprobe.h)
SEED = 0x2545F491                               # Mode Noise's xorshift32 seed (hostprobe.h HOSTPROBE_SEED)
MAGIC_M, MSAMPLES = 0x5052424D, 26              # Mode Mem (hostprobe.h)
# Mode Mem's pages on the unit (start, stride; 26 words each), docs/dsp-heaps-findings.md. Read only. Since
# 2026-12-12 aimed at Block 2's gap 0xC6F00..0xC7674, where a NAM build puts the FX Loop EQ (tools/fxeq_patch.py):
# the EQ's words, the rest of the gap (which must stay as it was), and both edges. Earlier pages (Block 0's and Block
# 1's holes, heap 6's stock place) are dropped: settled.
PAGES = [
    (0x9D31A, 1), (0x9D334, 1),                 # the heap descriptors (0x9D31A..0x9D34D)
    (0x965DE, 1),                               # the top-level audio buffers' pointer table (from 0x965EA)
    (0x96A5A, 769),                             # heap 1, Block 0 (19,228 words: the program's DM)
    (0x9B676, 98), (0x9C016, 97), (0x9C998, 97),   # heaps 4, 8, 9 (Block 0)
    (0xB2000, 778),                             # heap 5, Block 1 (19,472 words)
    (0xE19F4, 353),                             # heap 2, Block 3 (the program's PM)
    (0x328000, 0x1000),                         # heap 3, DDR2 (a block's SDRAM came from 0x328c00)
    (0x30D100, 3602),                           # heap 6, moved place (DDR2)
    (0xC6EE8, 1),                               # Block 2: the stock data's end (0xC6F00) and the gap's first words
    (0xC6F00, 34),                              # Block 2's gap: where the EQ's code and data go (0xC6F00..0xC7272)
    (0xC7272, 40),                              # Block 2's gap above the EQ, up to NAM's code (0xC7674)
    (0xC765A, 1),                               # the gap's last 26 words, below NAM's code
    (0xC7FE6, 1),                               # Block 2's last 26 words (NAM's staging ends at 0xC7FF8)
]
if os.environ.get('HOSTPROBE_PAGES'):          # another page list for a build: "start,stride;start,stride..."
    PAGES = [tuple(int(v, 0) for v in p.split(',')) for p in os.environ['HOSTPROBE_PAGES'].split(';')]
# HOSTPROBE_PCS=1: PC sampling (hostprobe_pcs.asm): the bucket table at PCS_TAB (magic, N, N sorted starts) and the
# diagnostic words and N + 1 counters from PCS_D, in DDR2 below heap 3 (0x328000) and above the NAM table's place
# (0x324CE5), sent at start-up (tools/pcs_blob.py, tools/dspsend_patch.py --blob); Mode Mem's pages are PCS_D's.
PCS = os.environ.get('HOSTPROBE_PCS') == '1'
PCS_TAB, PCS_D, PCS_NPAGES = 0x325000, 0x325800, 31
PCS_CNT, PCS_MAXN = PCS_D + 26, 26 * (PCS_NPAGES - 1) - 1
PCS_MAGIC, PCS_PERIOD, PCS_SEED = 0x50435354, 45_000_000 // 64, 0x9E3779B9
if PCS:
    PAGES = [(PCS_D + 26 * k, 1) for k in range(PCS_NPAGES)]
TEST_PAGES = [(0x500000, 1), (0x510000, 7), (0x520000, 1146)]   # the check's: patterned words in simulated DDR2
MAGIC_W, WSTEP = 0x50524257, 0x9E3779B9         # Mode Write (hostprobe.h)
WTEST = (0xAC000, 983)                          # Mode Write's words on the unit: across Block 1's bottom, as page 16
if os.environ.get('HOSTPROBE_WTEST'):            # another region for a build: "start,stride" (26 words)
    WTEST = tuple(int(v, 0) for v in os.environ['HOSTPROBE_WTEST'].split(','))
TEST_WTEST = (0x530000, 5)                      # the check's
WMEM = {}                                       # the check's memory at Mode Write's words (the reference's and,
                                                # copied in when a rig starts, the simulator's)


class LiveExt:
    """spec.ext whose Mode Write words are WMEM as it is when a rig starts, so the simulator and the reference agree."""
    def __init__(self, fixed, waddrs):
        self.fixed, self.waddrs = fixed, waddrs

    def __iter__(self):
        return iter(self.fixed + [(a, [WMEM.get(a, 0)]) for a in self.waddrs])


def peek_word(a):
    return WMEM[a] if a in WMEM else mem_word(a)


def poke_word(a, v):
    WMEM[a] = v


def mem_word(a):
    """The check's memory: a pattern of the address."""
    return (a * 2654435761 + 0x1234567) & 0xFFFFFFFF
LNBITS = 32 * LNWORDS
LNSYM = LPILOT + LNBITS + LNGAP
FRAME_SAMPLES = NSYM * SYM
NSLOTS = 2
MAX_CODE, MAX_DATA = 600, 452                  # build_all.py sizes the overlay region to the largest overlay
# HOSTPROBE_MBOX=1: the USB memory read (hostprobe_mbox.asm): requests and replies in the SPI frames' unused tails.
MBOX = os.environ.get('HOSTPROBE_MBOX') == '1'
MB = dict(MB_RXA=0xC45A7, MB_RXB=0xC45AB, MB_RXLEN=0xC45BA, MB_TXA=0xC45B3, MB_TXB=0xC45B7, MB_TXLEN=0xC45BB,
          MB_FRAME=256, MB_RQ=200, MB_RP=128, MB_MAXN=100, MB_RP_SUM=103, MB_KEY=0x4D424F58)
# HOSTPROBE_CAP=1: capture. In Pass, every input sample also goes into a ring in the block's SDRAM (its start + 0x400
# to its end - 0x400, clear of the memory test's two words), with running stats, in CAPH (internal DM):
#   0 magic 'CAPT', 1 ring start (0 = off), 2 ring words, 3 next write index, 4 samples in all,
#   5 peak |x|, 6 sum of x^2, 7 biggest |x[n] - x[n-1]| (floats), 8 samples at |x| >= 0.999, 9 the last sample,
#   10 samples since the stats were cleared (the PC clears 5..10), 11 (the ring start before this frame's check),
#   12 hold: the PC sets it nonzero to freeze ring and stats while it reads, then clears it
#   13 listen (HOSTPROBE_HB builds): the PC sets it nonzero (command op 1) and the heartbeat interrupt stops answering
#      memory reads and instead pushes the ring's new samples into the reply area about CAP_PPS times a second:
#      tag = a rising sequence number, then CAP_SMAGIC, n (1..CAP_N), the first sample's number (CAPH word 4's count),
#      the n samples, and at MB_RP_SUM the sum of the four header words and the samples; zero gives the reads back.
#   14 the next sample number to push, 15 the sequence number, 16 EMUCLK at the last push, 17 pushing (DSP's view),
#   18..20 scratch, 21 busy (the Probe between writing words 3 and 4: readers of the pair skip or read again)
#   22 listen format: 0 floats; 1 16-bit block float: magic CAP_SMAGIC2, n (1..CAP_N2), first, then e (|x| < 2^(e+1)
#      for every sample of the chunk), then (n + 1) / 2 words, sample 2k in bits 0..15 and 2k + 1 in bits 16..31, each
#      round(x * 2^(14 - e)) clipped to +-32767; the sum (MB_RP_SUM) covers the five header words and the packed words
#   23..26 scratch
# CAPH's address goes to CAP_PTR (DDR2, below heap 3) at each frame's check, for tools/capture_usb.py. Only a Probe in
# Pass claims the ring (at its frame start), so another Probe in another mode can feed it; two in Pass would fight.
CAP = os.environ.get('HOSTPROBE_CAP') == '1'
CAP_PTR, CAP_MAGIC, CAP_EDGE = 0x327F00, 0x43415054, 0x400
CAP_SMAGIC, CAP_N, CAP_PPS = 0x5354524D, 96, 900       # listen: chunk magic, samples a chunk at most, pushes/s at most
CAP_SMAGIC2, CAP_N2 = 0x53545232, 192                   # listen packed (word 22 = 1): 16-bit block float
CAP_PUT = '''
// ---- capture (HOSTPROBE_CAP): F6 into the ring, the stats. Uses R0-R3, I4.
cap_put:
    R0 = DM(CAPH + 12);
    R0 = PASS R0;
    IF NE RTS;
    R0 = DM(CAPH + 1);
    R0 = PASS R0;
    IF EQ RTS;
    R1 = DM(CAPH + 3);
    R2 = R0 + R1;
    I4 = R2;
    DM(0, I4) = F6;
    R1 = R1 + 1;
    R2 = DM(CAPH + 2);
    COMP(R1, R2);
    IF GE R1 = R1 - R2;
    R3 = 1;
    DM(CAPH + 21) = R3;                 // busy: words 3 and 4 disagree until both are written
    DM(CAPH + 3) = R1;
    R1 = DM(CAPH + 4);
    R1 = R1 + 1;
    DM(CAPH + 4) = R1;
    R3 = 0;
    DM(CAPH + 21) = R3;
    F0 = ABS F6;
    F1 = DM(CAPH + 5);
    F1 = MAX(F0, F1);
    DM(CAPH + 5) = F1;
    F1 = F6 * F6;
    F2 = DM(CAPH + 6);
    F2 = F2 + F1;
    DM(CAPH + 6) = F2;
    F1 = DM(CAPH + 9);
    F2 = F6 - F1;
    F2 = ABS F2;
    F3 = DM(CAPH + 7);
    F3 = MAX(F2, F3);
    DM(CAPH + 7) = F3;
    DM(CAPH + 9) = F6;
    R1 = DM(CAPH + 10);
    R1 = R1 + 1;
    DM(CAPH + 10) = R1;
    F1 = 0.999;
    COMP(F0, F1);
    IF LT RTS;
    R1 = DM(CAPH + 8);
    R1 = R1 + 1;
    DM(CAPH + 8) = R1;
    RTS;
'''
CAP_PUSH = '''
// ---- listen (HOSTPROBE_CAP + HB): from the heartbeat interrupt, in place of mbox_serve while CAPH + 13 is set.
// At most one chunk every CAP_GAP cycles (fewer than the SPI frames swap, so each chunk is carried at least once);
// keeps R0-R7 and I4 in MB_S (mbox_serve's, not called in the same run).
cap_push:
    DM(MB_S + 0) = R0;
    DM(MB_S + 1) = R1;
    DM(MB_S + 2) = R2;
    DM(MB_S + 3) = R3;
    DM(MB_S + 4) = R4;
    DM(MB_S + 5) = R5;
    DM(MB_S + 6) = R6;
    DM(MB_S + 7) = R7;
    DM(MB_S + 8) = I4;
    R0 = EMUCLK;
    R1 = DM(CAPH + 16);
    R2 = R0 - R1;
    R3 = CAP_GAP;
    COMPU(R2, R3);
    IF LT JUMP cp_out;
    R4 = DM(CAPH + 21);                 // interrupted between the ring index and the count: next run
    R4 = PASS R4;
    IF NE JUMP cp_out;
    R4 = DM(CAPH + 1);                  // the ring's start (0: no ring yet)
    R4 = PASS R4;
    IF EQ JUMP cp_out;
    DM(CAPH + 16) = R0;
    R0 = DM(CAPH + 4);                  // samples written in all
    R1 = DM(CAPH + 17);
    R1 = PASS R1;
    IF NE JUMP cp_on;
    DM(CAPH + 14) = R0;                 // just turned on: from now
    R1 = 1;
    DM(CAPH + 17) = R1;
cp_on:
    R1 = DM(CAPH + 14);                 // the next sample to push
    R3 = DM(CAPH + 2);                  // the ring's size
    R2 = R0 - R1;                       // behind by
    COMPU(R2, R3);
    IF LT JUMP cp_fit;
    R1 = R0;                            // lapped: skip to now (the PC sees the gap)
    R2 = 0;
    DM(CAPH + 14) = R0;
cp_fit:
    R5 = CAP_N;
    R6 = DM(CAPH + 22);
    R6 = PASS R6;
    IF EQ JUMP cp_lim;
    R5 = CAP_N2;
cp_lim:
    COMPU(R2, R5);
    IF LE JUMP cp_n;
    R2 = R5;
cp_n:
    R2 = PASS R2;
    IF EQ JUMP cp_out;                  // nothing new: the last chunk stays
    DM(CAPH + 18) = R1;                 // first sample's number
    DM(CAPH + 19) = R2;                 // n
    R6 = R0 - R1;                       // behind by
    R7 = DM(CAPH + 3);                  // the next write index
    R7 = R7 - R6;                       // the first sample's index
    IF LT R7 = R7 + R3;
    R5 = DM(MB_TXA);
    R6 = DM(MB_TXB);
    R0 = MB_RP;
    R5 = R5 + R0;
    R6 = R6 + R0;
    R0 = 0;
    I4 = R5;
    DM(MB_RP_SUM, I4) = R0;             // sums and tags cleared first: a torn read never checks
    DM(0, I4) = R0;
    I4 = R6;
    DM(MB_RP_SUM, I4) = R0;
    DM(0, I4) = R0;
    R0 = DM(CAPH + 22);
    R0 = PASS R0;
    IF NE JUMP cpb;
    R0 = CAP_SMAGIC;
    R1 = R1 + R0;
    R1 = R1 + R2;                       // the sum so far: magic + n + first
    R0 = 4;
    R5 = R5 + R0;
    R6 = R6 + R0;
cp_l:
    R0 = R4 + R7;
    I4 = R0;
    R0 = DM(0, I4);
    R1 = R1 + R0;
    I4 = R5;
    DM(0, I4) = R0;
    I4 = R6;
    DM(0, I4) = R0;
    R5 = R5 + 1;
    R6 = R6 + 1;
    R7 = R7 + 1;
    COMP(R7, R3);
    IF GE R7 = R7 - R3;
    R2 = R2 - 1;
    IF NE JUMP cp_l;
    R0 = DM(CAPH + 15);
    R0 = R0 + 1;
    DM(CAPH + 15) = R0;
    R1 = R1 + R0;                       // + the tag
    R2 = DM(CAPH + 19);
    R3 = DM(CAPH + 18);
    R4 = R3 + R2;
    DM(CAPH + 14) = R4;
    R4 = CAP_SMAGIC;
    R5 = DM(MB_TXA);
    R6 = MB_RP;
    R5 = R5 + R6;
    I4 = R5;
    DM(MB_RP_SUM, I4) = R1;
    DM(1, I4) = R4;
    DM(2, I4) = R2;
    DM(3, I4) = R3;
    DM(0, I4) = R0;                     // the tag last
    R5 = DM(MB_TXB);
    R5 = R5 + R6;
    I4 = R5;
    DM(MB_RP_SUM, I4) = R1;
    DM(1, I4) = R4;
    DM(2, I4) = R2;
    DM(3, I4) = R3;
    DM(0, I4) = R0;
    JUMP cp_out;

// packed: R1 first, R2 n, R3 ring size, R4 ring start, R5/R6 the reply in TX A/B, R7 the first sample's index
cpb:
    DM(CAPH + 23) = R5;
    DM(CAPH + 24) = R6;
    DM(CAPH + 20) = R7;
    R0 = 0;                             // the chunk's largest |x|
    R1 = R2;
cpb_m:
    R5 = R4 + R7;
    I4 = R5;
    F5 = DM(0, I4);
    F5 = ABS F5;
    F0 = MAX(F0, F5);
    R7 = R7 + 1;
    COMP(R7, R3);
    IF GE R7 = R7 - R3;
    R1 = R1 - 1;
    IF NE JUMP cpb_m;
    R6 = -100;                          // silence: any exponent, all zeros
    F0 = PASS F0;
    IF EQ JUMP cpb_e;
    R6 = LOGB F0;
cpb_e:
    DM(CAPH + 25) = R6;                 // e: every |x| < 2^(e + 1)
    R0 = 14;
    R6 = R0 - R6;                       // x 2^(14 - e): |q| < 2^15
    BIT CLR MODE1 0x8000;               // FIX rounds to nearest (TRUNC off; the interrupt's POP STS restores MODE1)
    R7 = DM(CAPH + 20);
    R0 = 5;
    R5 = DM(CAPH + 23);
    R5 = R5 + R0;
    DM(CAPH + 23) = R5;
    R5 = DM(CAPH + 24);
    R5 = R5 + R0;
    DM(CAPH + 24) = R5;
    R1 = 32767;
    R2 = DM(CAPH + 19);
cpb_p:
    R5 = R4 + R7;
    I4 = R5;
    F5 = DM(0, I4);
    R5 = FIX F5 BY R6;
    R5 = CLIP R5 BY R1;
    R0 = FEXT R5 BY 0:16;
    R7 = R7 + 1;
    COMP(R7, R3);
    IF GE R7 = R7 - R3;
    R2 = R2 - 1;
    IF EQ JUMP cpb_w;                   // an odd count: the last word's high half stays 0
    R5 = R4 + R7;
    I4 = R5;
    F5 = DM(0, I4);
    R5 = FIX F5 BY R6;
    R5 = CLIP R5 BY R1;
    R0 = R0 OR FDEP R5 BY 16:16;
    R7 = R7 + 1;
    COMP(R7, R3);
    IF GE R7 = R7 - R3;
    R2 = R2 - 1;
cpb_w:
    R5 = DM(CAPH + 23);
    I4 = R5;
    DM(0, I4) = R0;
    R5 = R5 + 1;
    DM(CAPH + 23) = R5;
    R5 = DM(CAPH + 24);
    I4 = R5;
    DM(0, I4) = R0;
    R5 = R5 + 1;
    DM(CAPH + 24) = R5;
    R2 = PASS R2;
    IF NE JUMP cpb_p;
    R5 = DM(MB_TXA);                    // the sum, over frame A's packed words
    R0 = MB_RP + 5;
    R5 = R5 + R0;
    R2 = DM(CAPH + 19);
    R2 = R2 + 1;
    R2 = LSHIFT R2 BY -1;
    R1 = DM(CAPH + 25);
    R0 = DM(CAPH + 18);
    R1 = R1 + R0;
    R0 = DM(CAPH + 19);
    R1 = R1 + R0;
    R0 = CAP_SMAGIC2;
    R1 = R1 + R0;
cpb_s:
    I4 = R5;
    R0 = DM(0, I4);
    R1 = R1 + R0;
    R5 = R5 + 1;
    R2 = R2 - 1;
    IF NE JUMP cpb_s;
    R0 = DM(CAPH + 15);
    R0 = R0 + 1;
    DM(CAPH + 15) = R0;
    R1 = R1 + R0;                       // + the tag
    R2 = DM(CAPH + 19);
    R3 = DM(CAPH + 18);
    R4 = R3 + R2;
    DM(CAPH + 14) = R4;
    R4 = CAP_SMAGIC2;
    R6 = DM(CAPH + 25);
    R7 = MB_RP;
    R5 = DM(MB_TXA);
    R5 = R5 + R7;
    I4 = R5;
    DM(MB_RP_SUM, I4) = R1;
    DM(1, I4) = R4;
    DM(2, I4) = R2;
    DM(3, I4) = R3;
    DM(4, I4) = R6;
    DM(0, I4) = R0;                     // the tag last
    R5 = DM(MB_TXB);
    R5 = R5 + R7;
    I4 = R5;
    DM(MB_RP_SUM, I4) = R1;
    DM(1, I4) = R4;
    DM(2, I4) = R2;
    DM(3, I4) = R3;
    DM(4, I4) = R6;
    DM(0, I4) = R0;
cp_out:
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
'''
HB = os.environ.get('HOSTPROBE_HB') == '1'
HB_DIV = int(os.environ.get('HOSTPROBE_HBDIV', '64'))   # interrupts ~ 450 MHz / (45M / HB_DIV): 64 = 640/s, 256 = 2560/s
assert 16 <= HB_DIV <= 1024
HBC = dict(HB_PERIOD=45_000_000 // HB_DIV, HB_W=252, HB_SNAPW=236, CMD_RQ=208, CMD_ACK=248, CMD_KEY=0x434D4421,
           HB_PTAB=0x325000, HB_PD=0x325800, HB_PMAGIC=0x50435354)          # needs MBOX (its frame addresses, MB_POLLS); not with PCS
assert not (HB and (PCS or not MBOX)), 'HOSTPROBE_HB=1 needs HOSTPROBE_MBOX=1 and not HOSTPROBE_PCS=1'
if PCS or MBOX:
    MAX_CODE = 760                              # resident only (build_all.py --dsprig): its vector points into it

STATE = ['PEAK', 'SQ', 'SUM', 'WCALLS', 'WIN', 'LPEAK', 'LSQ', 'LSUM', 'LWIN', 'SPOS', 'SIDX', 'PH', 'STEP', 'FRAMES',
         'CALLS', 'MSTAT', 'MBAD', 'MODE', 'IDLEMIN', 'FSYM', 'FPIL', 'FPB', 'FNSYM', 'RND', 'PAGE', 'WGEN', 'WKEY',
         'WBAD'] + [f'FR{k}' for k in range(NWORDS)]

# The host in the check: a call-list entry whose word 2 points at an instance struct
ENTRY, STRUCT = 0xB7000, 0xB7010
SDR_A = 0x380000


def host_words(block):
    entry = [0x00C0FFEE, 0x1234, STRUCT, 0x5678]
    inst = [0x10000 + k for k in range(16)]
    inst[6], inst[7] = (SDR_A, SDR_A + SDR_REQ) if block else (0, 0)
    return entry, inst


_keep = []                                      # ctypes objects the reference holds pointers to


def make_spec(block=True, pages=PAGES, wtest=WTEST):
    lib = kr.lib()
    lib.hostprobe_sin.restype = ctypes.c_float
    lib.hostprobe_sin.argtypes = [ctypes.c_int]
    sin = [kr.fw(lib.hostprobe_sin(k)) for k in range(NSIN)]
    spec = kr.Spec('hostprobe', os.path.join(HERE, 'hostprobe_kernel.asm'), 'HOSTPROBE_ENTRY',
                   knobs=dict(time=5, mode=6, level=13), int_knobs={'mode'}, order=['time', 'mode', 'level'],
                   state=STATE, constants={}, nslots=NSLOTS, tables=(('T_SIN', sin), ('T_PAGES', [v for p in pages for v in p])),
                   max_cycles=1500,
                   extra_equ=[f'.equ {k}, {v:#x}' for k, v in dict(
                       WIN_CALLS=WIN_CALLS, WIN_SAMPLES=16 * WIN_CALLS, SYM=SYM, NPILOT=NPILOT, NBITS=NBITS, NSYM=NSYM,
                       NSIN=NSIN, SYNC=SYNC, MAGIC=MAGIC, SDR_REQ=SDR_REQ, PAT_A=PAT_A, PAT_B=PAT_B, IDLE_ADDR=IDLE_ADDR,
                       LSYM=LSYM, LPILOT=LPILOT, LNBITS=LNBITS, LNSYM=LNSYM, MAGIC_L=MAGIC_L, SEED=SEED,
                       MAGIC_M=MAGIC_M, MSAMPLES=MSAMPLES, NPAGES=len(pages), MAGIC_W=MAGIC_W, WSTEP=WSTEP,
                       WSTART=wtest[0], WSTRIDE=wtest[1]).items()])
    spec.places['b2'] = (0xC4EF8, 0xC5554, 0xE4850)       # a probe-only placement, for the check
    entry, inst = host_words(block)
    spec.i3 = ENTRY
    spec.ext = [(ENTRY, entry), (STRUCT, inst), (SDR_A, [0]), (SDR_A + SDR_REQ - 1, [0]), (IDLE_ADDR, [IDLE_TEST])]
    if pages is TEST_PAGES:
        spec.ext += [(a + k * st, [mem_word(a + k * st)]) for a, st in pages for k in range(MSAMPLES)]
    waddrs = [wtest[0] + k * wtest[1] for k in range(MSAMPLES)]
    spec.ext = LiveExt(spec.ext, waddrs)
    ptab = (ctypes.c_uint32 * (2 * len(pages)))(*[v for p in pages for v in p])
    peek = ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.c_uint32)(peek_word)
    poke = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_uint32)(poke_word)
    _keep.extend([ptab, peek, poke])
    lib.hostprobe_set_mem.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    lib.hostprobe_set_wtest.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    spec.block = block
    if PCS:
        spec.tables = tuple(spec.tables) + (('PCS_S', [0] * 7), ('PCS_ON', [0]), ('PCS_X', [PCS_SEED]))
        spec.extra_equ += [f'.equ {k}, {v:#x}' for k, v in dict(
            PCS_TAB=PCS_TAB, PCS_STARTS=PCS_TAB + 2, PCS_D=PCS_D, PCS_CNT=PCS_CNT, PCS_MAGIC=PCS_MAGIC,
            PCS_PERIOD=PCS_PERIOD).items()]
        asm = open(spec.asm).read()
        hook = '    L1 = 0; L2 = 0; L3 = 0; L4 = 0;\n'
        assert asm.count(hook) == 1
        asm = asm.replace(hook, hook + '    R0 = DM(PCS_ON);\n    R0 = PASS R0;\n    IF EQ CALL pcs_install;\n', 1)
        spec.asm_text = asm.rstrip() + '\n\n' + open(os.path.join(HERE, 'hostprobe_pcs.asm')).read()
    if MBOX:
        spec.tables = tuple(spec.tables) + (('MB_S', [0] * 9), ('MB_LAST', [0]), ('MB_POLLS', [0]), ('MB_DONE', [0]))
        spec.extra_equ += [f'.equ {k}, {v:#x}' for k, v in MB.items()]
        asm = getattr(spec, 'asm_text', None) or open(spec.asm).read()
        hook = '    L1 = 0; L2 = 0; L3 = 0; L4 = 0;\n'
        assert asm.count(hook) == 1
        asm = asm.replace(hook, hook + '    CALL mbox_poll;\n', 1)
        spec.asm_text = asm.rstrip() + '\n\n' + open(os.path.join(HERE, 'hostprobe_mbox.asm')).read()
    if HB:
        spec.tables = tuple(spec.tables) + (('HB_S', [0] * 4), ('HB_ON', [0]), ('HB_CNT', [0]), ('HB_PC', [0]),
                                            ('HB_SNAP', [0] * 8), ('CMD_S', [0] * 6), ('CMD_LAST', [0]),
                                            ('HB_E', [0] * 6), ('CMD_T', [0] * 2), ('REG_DUMP', [0] * 121),
                                            ('HB_PS', [0] * 3), ('HB_PX', [0x9E3779B9]))
        spec.extra_equ += [f'.equ {k}, {v:#x}' for k, v in HBC.items()]
        hook = '    CALL mbox_poll;\n'                # the interrupt serves requests; the Probe only counts its calls
        spec.asm_text = spec.asm_text.replace(hook, '    R0 = DM(MB_POLLS);\n    R0 = R0 + 1;\n    DM(MB_POLLS) = R0;\n'
                                              '    R0 = DM(HB_ON);\n    R0 = PASS R0;\n    IF EQ CALL hb_install;\n', 1)
        spec.asm_text = spec.asm_text.rstrip() + '\n\n' + open(os.path.join(HERE, 'hostprobe_hb.asm')).read()
    if CAP:
        spec.tables = tuple(spec.tables) + (('CAPH', [CAP_MAGIC] + [0] * 26),)
        spec.extra_equ += [f'.equ {k}, {v:#x}' for k, v in dict(CAP_PTR=CAP_PTR, CAP_MAGIC=CAP_MAGIC, CAP_EDGE=CAP_EDGE,
                                                                CAP_EDGE2=2 * CAP_EDGE, CAP_SMAGIC=CAP_SMAGIC, CAP_N=CAP_N, CAP_SMAGIC2=CAP_SMAGIC2, CAP_N2=CAP_N2,
                                                                CAP_GAP=450_000_000 // CAP_PPS).items()]
        asm = getattr(spec, 'asm_text', None) or open(spec.asm).read()
        for old, new in (('    F7 = F6;\n    JUMP t_w;\n', '    F7 = F6;\n    CALL cap_put;\n    JUMP t_w;\n'),
                         ('latch:\n    R0 = DM(SAVE + 18);', 'latch:\n    R6 = DM(ST_MODE, I3);\n    R7 = 1;\n    COMP(R6, R7);\n'
                          '    IF NE JUMP cap_keep;\n    R6 = DM(CAPH + 1);\n    DM(CAPH + 11) = R6;\n'
                          '    R6 = 0;\n    DM(CAPH + 1) = R6;\ncap_keep:\n    R0 = DM(SAVE + 18);'),
                         ("    R3 = R3 - 1;                        // the block's last word\n",
                          '    R6 = DM(ST_MODE, I3);\n    R7 = 1;\n    COMP(R6, R7);\n    IF NE JUMP cap_none;\n'
                          '    R6 = CAP_EDGE;\n    R6 = R2 + R6;\n    DM(CAPH + 1) = R6;\n    R7 = DM(CAPH + 11);\n'
                          '    COMP(R6, R7);\n    IF EQ JUMP cap_same;\n    R7 = 0;\n    DM(CAPH + 3) = R7;\n'
                          'cap_same:\n    R7 = CAP_EDGE2;\n    R6 = R4 - R7;\n    DM(CAPH + 2) = R6;\n    R6 = CAPH;\n'
                          '    DM(CAP_PTR) = R6;\ncap_none:\n'
                          "    R3 = R3 - 1;                        // the block's last word\n")):
            assert asm.count(old) == 1, old
            asm = asm.replace(old, new, 1)
        if HB:
            old = '    CALL mbox_serve;\n\nh_out:'
            assert asm.count(old) == 1
            asm = asm.replace(old, '    R0 = DM(CAPH + 13);\n    R0 = PASS R0;\n    IF NE JUMP h_listen;\n'
                              '    DM(CAPH + 17) = R0;\n    CALL mbox_serve;\n    JUMP h_out;\nh_listen:\n'
                              '    CALL cap_push;\n\nh_out:', 1)
        spec.asm_text = asm.rstrip() + '\n' + CAP_PUT + (CAP_PUSH if HB else '')
    spec.extra_writes = ([(SDR_A, SDR_A + 1), (SDR_A + SDR_REQ - 1, SDR_A + SDR_REQ)] if block else []) + \
        [(a, a + 1) for a in waddrs] + \
        ([(SDR_A + CAP_EDGE, SDR_A + SDR_REQ - CAP_EDGE), (CAP_PTR, CAP_PTR + 1)] if CAP and block else []) + \
        ([('CAPH', 27)] if CAP else [])

    def ref_setup(lib_, st):
        e = (ctypes.c_uint32 * 4)(*entry)
        i = (ctypes.c_uint32 * 16)(*inst)
        lib_.hostprobe_set_host(st, e, i)
        lib_.hostprobe_set_idle(st, ctypes.c_uint32(IDLE_TEST))
        lib_.hostprobe_set_mem(st, ctypes.cast(ptab, ctypes.c_void_p), len(pages), ctypes.cast(peek, ctypes.c_void_p))
        lib_.hostprobe_set_wtest(st, wtest[0], wtest[1], ctypes.cast(poke, ctypes.c_void_p))
    spec.ref_setup = ref_setup
    return spec


SPEC = make_spec()                              # the build's (the unit's pages)
CHECK_SPEC = make_spec(pages=TEST_PAGES, wtest=TEST_WTEST)   # the check's

CASES = [
    dict(time=0.5, mode=0, level=0.25),          # the defaults: the report
    dict(time=0.5, mode=0, level=1.0),
    dict(time=0.5, mode=1, level=0.25),          # Pass
    dict(time=0.5, mode=2, level=1.0),           # Load
    dict(time=0.5, mode=3, level=0.25),          # Noise
    dict(time=0.5, mode=3, level=1.0),
    dict(time=0.5, mode=4, level=0.25),          # Mem
    dict(time=0.5, mode=5, level=0.25),          # Write
    dict(time=9.0, mode=7, level=9.0),           # out of range
    dict(time=-1, mode=-3, level=-1),
]


def rnd_knobs(r):
    return dict(time=r.uniform(0.1, 4), mode=r.randint(0, 5), level=r.uniform(0, 1))


def sizes(place='b2'):
    """(code instructions, data words) as kernel_rig lays them out."""
    _, _, _, end, _ = SPEC.assemble(place)
    return end - SPEC.places[place][0], SPEC.data_size()


def long_check(spec, place, frames=3.1, mode=0):
    """One instance through whole frames, every word against the reference, and the memory test's words at the end."""
    src, secs, syms, end, data = spec.assemble(place)
    ref = kr.Reference(spec)
    rig = kr.Rig(spec, secs, syms, seed=9)
    kn = dict(time=0.5, mode=mode, level=0.5)
    i0 = rig.inst(0)
    rig.knobs(i0, kn)
    st = ref.new()
    nblk = int(frames * (LNSYM * LSYM if mode == 2 else FRAME_SAMPLES)) // 16
    x = kr.signal(nblk * 16, 41, amp=0.4)
    for b in range(nblk):
        blk = x[16 * b:16 * b + 16]
        if rig.call(i0, blk, f'long block {b}') != ref.process(st, kn, [ssim.b2f(v) for v in blk]):
            raise AssertionError(f'long run: block {b} differs')
    got = (rig.sim.rd(SDR_A), rig.sim.rd(SDR_A + SDR_REQ - 1))
    want = (PAT_A, PAT_B) if spec.block else (0, 0)
    assert got == want, f'the memory test left {got[0]:#x}, {got[1]:#x}, not {want[0]:#x}, {want[1]:#x}'
    print(f'  long run{" (Load)" if mode == 2 else " (Noise)" if mode == 3 else " (Mem)" if mode == 4 else " (Write)" if mode == 5 else ""}: {nblk * 16} samples ({frames:.1f} frames) identical; the block\'s words '
          f'{"hold the test pattern" if spec.block else "untouched"}')


def wtest_bad_check(spec, place):
    """Mode Write with a tested word changed behind its back between two frames: kernel and reference agree."""
    src, secs, syms, end, data = spec.assemble(place)
    ref = kr.Reference(spec)
    rig = kr.Rig(spec, secs, syms, seed=11)
    kn = dict(time=0.5, mode=5, level=0.5)
    i0 = rig.inst(0)
    rig.knobs(i0, kn)
    st = ref.new()
    x = kr.signal(int(2.6 * FRAME_SAMPLES) // 16 * 16, 43, amp=0.4)
    a = TEST_WTEST[0] + 3 * TEST_WTEST[1]
    for b in range(len(x) // 16):
        if b == int(1.5 * FRAME_SAMPLES) // 16:           # between the second and third frames' tests
            WMEM[a] = 0x12345678
            rig.sim.dm[a] = 0x12345678
        blk = x[16 * b:16 * b + 16]
        if rig.call(i0, blk, f'write test block {b}') != ref.process(st, kn, [ssim.b2f(v) for v in blk]):
            raise AssertionError(f'write test: block {b} differs')
    print(f'  write test with a word changed behind its back: {len(x)} samples identical')


def check(seconds=0.25, place='b2'):
    code, data = sizes(place)
    print(f'[hostprobe] {code} instructions (limit {MAX_CODE}), {data} data words (limit {MAX_DATA})')
    assert code <= MAX_CODE, f'{code} instructions, over the overlay limit {MAX_CODE}'
    assert data <= MAX_DATA, f'{data} data words, over the overlay limit {MAX_DATA}'
    CHECK_SPEC.places.setdefault(place, SPEC.places[place])   # a place the build set (the rig's 'b3') on SPEC only
    return kr.check(CHECK_SPEC, place, CASES, rnd_knobs, seconds)


if __name__ == '__main__':
    a = sys.argv[1:]
    place = a[a.index('--place') + 1] if '--place' in a else 'b2'
    if '--check' in a:
        secs = float(a[a.index('--seconds') + 1]) if '--seconds' in a else 1.0
        try:
            check(secs, place)
            print('  with no SDRAM block in the instance struct:')
            empty = make_spec(block=False, pages=TEST_PAGES, wtest=TEST_WTEST)
            kr.check(empty, place, CASES[:1], rnd_knobs, secs)
            long_check(CHECK_SPEC, place)
            long_check(empty, place, frames=1.05)
            long_check(CHECK_SPEC, place, frames=3.2, mode=2)
            long_check(CHECK_SPEC, place, frames=1.05, mode=3)
            long_check(CHECK_SPEC, place, frames=4.1, mode=4)     # past the end of the page table
            long_check(CHECK_SPEC, place, frames=3.1, mode=5)
            wtest_bad_check(CHECK_SPEC, place)
        except AssertionError as ex:
            sys.exit(f'hostprobe_kernel.py: CHECK FAILED: {ex}')
        print('CHECK OK')
        a.remove('--check')
    if '-o' in a:
        open(a[a.index('-o') + 1], 'w').write(SPEC.assemble(place)[0])
    if not sys.argv[1:]:
        sys.exit(__doc__)
