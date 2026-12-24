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
SYNC, MAGIC, SDR_REQ, PAT_A, PAT_B = 0x9E3779B9, 0x50524233, 0x10000, 0xA5C3F00D, 0x5A3C0FF2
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
HB = os.environ.get('HOSTPROBE_HB') == '1'
HBC = dict(HB_PERIOD=45_000_000 // 64, HB_W=252, HB_SNAPW=236, CMD_RQ=208, CMD_ACK=248, CMD_KEY=0x434D4421,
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
    spec.extra_writes = ([(SDR_A, SDR_A + 1), (SDR_A + SDR_REQ - 1, SDR_A + SDR_REQ)] if block else []) + \
        [(a, a + 1) for a in waddrs]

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
