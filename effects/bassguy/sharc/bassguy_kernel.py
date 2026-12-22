#!/usr/bin/env python3
"""bassguy_kernel.py - build and check the Bass Guy kernel (bassguy_kernel.asm) for the HX Effects SHARC.

usage: bassguy_kernel.py [-o out.asm] [--check] [--seconds S] [--place b2]

  --check   run it in ssim against the C reference (effects/bassguy through effects/out/libfx.so), every output word
            identical, with the register contract, the memory it may write and a cycle budget; each instance with
            its own call-list entry, instance struct and SDRAM block (filled with garbage first: a claimed slot must
            clear its line); then a long run with Pattern, Patch and the knobs changed mid-play, slots that are not
            valid banks, and a block whose SDRAM is missing or the wrong size (the input passes through).

An overlay kernel (as Synth Guy): code and data travel to the shared internal region, so everything it keeps is in
its slots; T_PV and T_CO are per-call scratch in its data. The string's delay line (BG_LINE words) is in the block's
own SDRAM, which its graph member asks for (build_all.py's sdram=), found through the instance struct (words 6, 7).
The read-only tables (built-in patches, the header, the settings' maxima, per-note period / 1/period / stiffness,
per-position pluck shape and pickup, the loss, decay, glide, filter and compressor tables) are bassguy_tables() from
the C library, read by the kernel at T_BGT: on the unit inside Blob 0 in DDR2 (build_all.py places them and calls
place_tables), in the check at TABLES_CHECK. The note bank is read where it is in the IR store (User IR slot 119).
"""
import ctypes
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'common'))
import kernel_rig as kr  # noqa: E402
from kernel_rig import f32, fw  # noqa: E402

NPAT, NSET, NBUILT, NTIMES = 20, 16, 3, 32
SEED, PERIOD, GATE_UNIT = 0x7A3D19C5, 288000000, 18000000
USER_SLOT = 119                                 # = bassguy.h BASSGUY_USER_SLOT
BG_LINE = 2048                                  # = BASSGUY_LINE: the SDRAM the member asks for
BG_DIR, BG_PATCH0 = 8, 28
BG_STEPS = BG_PATCH0 + NPAT * NSET              # 348
BG_MAX_STEPS = 2048 - BG_STEPS                  # 1,700
IR_FLAG, IR_TOP = 0x2A912C, 0x2A99AB            # the unit's User IR store (tools/sharc/nam_multi.py): flags, slot 1's top
USER_TOP = IR_TOP + (USER_SLOT - 1) * 0x800     # sample j of the slot at USER_TOP - j
NOTE0, NNOTE, NAPC = 23, 74, 64
TIE = 1 << 16
assert BG_STEPS == 348 and BG_MAX_STEPS == 1700
T = {}                                          # = bassguy.c's BT_* layout, then T_SBM and T_INIT (made here)
_o = 0
for _n, _w in (('BUILT', NBUILT * NSET), ('HDR', 4), ('SMAX', NSET), ('NOTE', 4 * NNOTE), ('PK', 4 * 128), ('LOSS', NTIMES),
               ('SLOSS', NTIMES), ('ODEC', NTIMES), ('GLD', NTIMES), ('LC', 32), ('LD', 32), ('EC', 32), ('MIDF', 32),
               ('TOPC', 32), ('APC', NAPC + 1), ('CGT', 65), ('VELB', 4), ('VELA', 4)):
    T[_n] = _o
    _o += _w
C_WORDS = _o
PV = ['TECH', 'PLUCK', 'BRIGHT', 'SUSTAIN', 'DAMP', 'HUMAN', 'SLIDE', 'COMP', 'LOW', 'MID', 'MIDF', 'TOP', 'DRIVE',
      'CLEAN', 'PLEVEL', 'PICKUP']
SET_MAX = [1, 127, 31, 31, 31, 127, 31, 127, 127, 127, 31, 31, 127, 127, 127, 127]
# The slot's state: the 63 words the samples use first (and LEN, STEP, ACC), in reach of a parallel move from I3 =
# the slot + QB (Q_* = slot word - QB = -31..31), then the rest. This call's coefficients are kept here too.
STATE = ['W', 'N0', 'LINE', 'A', 'APX', 'APY', 'LC', 'LF', 'GP', 'DS', 'DX0', 'DY0', 'DX1', 'DY1', 'DX2', 'DY2', 'DX3',
         'DY3', 'EXN', 'EXU', 'EXBETA', 'EXIB1', 'EXIB2', 'EXPICK', 'EXAMP', 'RND', 'EXCLICK', 'EXF', 'EXC', 'EXINV',
         'PKI', 'ODEC', 'OENV', 'XO', 'LASTOUT', 'DCX', 'DCY', 'HP2', 'HP3', 'CENV', 'CG', 'HP', 'DPRE', 'DGAIN', 'DLP',
         'CL', 'CMIX', 'DMIX', 'LSY', 'LSG', 'MLOW', 'MBAND', 'MF', 'MGAIN', 'TC', 'T1', 'T2', 'T3', 'GAIN', 'LVL',
         'ACC', 'STEP', 'LEN',
         'PEND', 'GTHR', 'NOTE', 'ART', 'VEL', 'SLIDING', 'HELD', 'GLIDEIN', 'SOUNDING', 'DAMPED', 'DELAY', 'SETTLE',
         'PER', 'TPER', 'VPH', 'TR', 'TONE', 'PLK', 'H']
QB = 33
assert STATE.index('LEN') == 62 and len(set(STATE)) == len(STATE)
T['SBM'] = C_WORDS                              # each setting's maximum, bias and scale (the patch loop's floats)
T['INIT'] = C_WORDS + 3 * NSET                  # the state after reset(), in STATE's order
T_WORDS = T['INIT'] + len(STATE)
KNAMES = ['K_127', 'K_SETTLE', 'K_VPH', 'K_VIB', 'K_9885', 'K_10116', 'K_015', 'K_035', 'K_045', 'K_097', 'K_096',
          'K_9985', 'K_LCUT', 'K_002', 'K_9997', 'K_16', 'K_06', 'K_01', 'K_SH01', 'K_012', 'K_SH012', 'K_07', 'K_6399',
          'K_03', 'K_HPC', 'K_DLC', 'K_CLC', 'K_LSC', 'K_08']   # = bassguy_consts()'s order
NSLOTS = 2
TABLES_CHECK = 0x3C0000                         # the tables' address in the check; the image build sets the unit's (DDR2)
# The host in the check: instance k's call-list entry, instance struct and SDRAM block (the rig's inst(k) is at
# 0xB3000 + 0x400 k)
ENTRY0, SDR0 = 0xB7000, 0x380000


def entry_of(k):
    return ENTRY0 + 0x20 * k


def sdram_of(k):
    return SDR0 + 0x1000 * k


def table_words():
    """bassguy_tables() from the C library (what the reference reads), then T_SBM and T_INIT."""
    lib = kr.lib()
    lib.bassguy_tables.restype = ctypes.POINTER(ctypes.c_uint32)
    n = ctypes.c_uint32()
    p = lib.bassguy_tables(ctypes.byref(n))
    assert n.value == C_WORDS, f'bassguy_tables has {n.value} words, the kernel expects {C_WORDS}'
    w = [p[k] for k in range(n.value)]
    k127 = consts()['K_127']
    bias = {'LOW': fw(-64.0), 'MID': fw(-64.0)}
    scale = {'HUMAN': k127, 'COMP': k127, 'DRIVE': k127, 'CLEAN': k127, 'PLEVEL': k127, 'LOW': fw(0.015625),
             'MID': fw(0.0234375)}
    for k, name in enumerate(PV):
        w += [SET_MAX[k], bias.get(name, 0), scale.get(name, 0)]
    init = dict(RND=SEED, PEND=1, LEN=16, GTHR=0xFFFFFFFF, PER=w[T['NOTE'] + 4 * (40 - NOTE0)],
                TPER=w[T['NOTE'] + 4 * (40 - NOTE0)], CG=fw(1.0))
    w += [init.get(name, 0) for name in STATE]
    assert len(w) == T_WORDS
    return w


def consts():
    lib = kr.lib()
    lib.bassguy_consts.restype = ctypes.POINTER(ctypes.c_float)
    n = ctypes.c_uint32()
    p = lib.bassguy_consts(ctypes.byref(n))
    assert n.value == len(KNAMES)
    c = {k: fw(p[i]) for i, k in enumerate(KNAMES)}
    c['K_TMIN'] = fw(f32(0.1))
    return c


# ------------------------------------------------------------------ a note bank (as the editor's bassguy-core.js)

def step(note, gate=4, vel=0, art=0, tie=False):
    return note | (gate - 1) << 7 | vel << 11 | art << 13 | (TIE if tie else 0)


def bank(pats):
    """pats: [(steps, patch)], patch a list of NSET values (or a built-in's index); 2,048 float bit patterns."""
    v = [0.0] * 2048
    v[0:4] = [0.5, -0.5, 7.0, 1.0]
    v[4] = len(pats) / 2
    first = 0
    for p, (steps, patch) in enumerate(pats):
        assert len(steps) % 4 == 0 and 4 <= len(steps) <= 384
        v[BG_DIR + p] = (first << 9 | len(steps)) * 2.0 ** -21
        for k, x in enumerate(patch):
            v[BG_PATCH0 + p * NSET + k] = x * 2.0 ** -21
        for k, s in enumerate(steps):
            v[BG_STEPS + first + k] = s * 2.0 ** -21
        first += len(steps)
    v[5] = first / 1024
    return [fw(f32(x)) for x in v]


def builtin(p):
    tw = table_words()
    return tw[T['BUILT'] + NSET * p:T['BUILT'] + NSET * (p + 1)]


def check_bank(seed=7):
    """A bank for the check: random lines (notes over the whole range, rests, gates, ties, every velocity and
    articulation, and the unused articulations 6 and 7) over the three built-ins and random custom patches (some
    values past their maximum: clamped)."""
    r = random.Random(seed)

    def steps(n, tie=0.3):
        out = []
        for _ in range(n):
            if r.random() < 0.2:
                out.append(0)
            else:
                out.append(step(r.randint(20, 70), r.randint(1, 16), r.randint(0, 3),
                                r.choice([0, 0, 0, 1, 2, 3, 4, 5, 6, 7]), r.random() < tie))
        return out

    def custom():
        return [r.randint(0, m + (m // 4 if r.random() < 0.1 else 0)) for m in SET_MAX]

    pats = [(steps(16), builtin(b)) for b in range(NBUILT)]
    pats += [(steps(r.choice((12, 20, 28, 64))), custom()) for _ in range(12)]
    pats += [(steps(124), custom()), ([step(r.randint(23, 60), 16, 0, 0, True) for _ in range(8)], custom()),
             ([step(28 + 5 * (k % 4), 8, k % 4, 3 if k % 2 else 4, k % 3 == 0) for k in range(16)], custom())]
    s = [step(r.randint(23, 60), 16, 3, 5, True) for _ in range(4)]                 # vibrato held
    pats.append((s, builtin(0)))
    pats.append(([step(40, 2, 1, 2) for _ in range(8)], builtin(2)))                 # ghosts
    assert len(pats) == NPAT
    return bank(pats)


# ------------------------------------------------------------------ the spec

def place_tables(spec, addr):
    """The read-only tables at `addr`: the kernel's T_BGT, and the words the check loads there."""
    spec.extra_equ = [e for e in spec.extra_equ if not e.startswith('.equ T_BGT,')]
    spec.extra_equ.append(f'.equ T_BGT, {addr:#x}')
    spec.tables_addr = addr
    rebuild_ext(spec)


def user_ext(words):
    """The IR store as the kernel sees it: the slot's flag and its samples top-down (empty: flag 0)."""
    if words is None:
        return [(IR_FLAG + USER_SLOT - 1, [0])]
    return [(IR_FLAG + USER_SLOT - 1, [1]), (USER_TOP - 2047, list(reversed(words)))]


NINST_CHECK = 12                 # instances the checks may use (the stub's interleaved check: one per overlay)


def host_ext(spec):
    """Each instance's call-list entry and struct: words 6 and 7 its SDRAM block (spec.sdram_size words)."""
    out = []
    for k in range(NINST_CHECK):
        e, st = entry_of(k), entry_of(k) + 0x10
        inst = [0x10000 + j for j in range(16)]
        if spec.sdram_size is None:
            inst[6], inst[7] = 0, 0
        else:
            inst[6], inst[7] = sdram_of(k), sdram_of(k) + spec.sdram_size
        out += [(e, [0x00C0FFEE, 0x1234, st, 0x5678]), (st, inst)]
    return out


def rebuild_ext(spec):
    spec.ext = [(spec.tables_addr, table_words())] + user_ext(getattr(spec, 'user_words', None)) + host_ext(spec)


def set_user(spec, words):
    """The note bank (2,048 float bits, or None: empty) for the kernel (spec.ext) and the reference."""
    spec.user_words = words
    rebuild_ext(spec)
    keep = (ctypes.c_uint32 * 2048)(*words) if words is not None else None

    def ref_setup(lib, st, keep=keep):
        lib.bassguy_set_user_slot(st, keep)
    spec.ref_setup = ref_setup


def make_spec(tables_addr=TABLES_CHECK, sdram_size=BG_LINE):
    equ = [f'.equ SEED, {SEED:#x}', f'.equ PERIOD, {PERIOD}', f'.equ GATE_UNIT, {GATE_UNIT}',
           '.equ BPM100_NUM, 2304000000', f'.equ USER_SLOT, {USER_SLOT}', f'.equ IR_FLAG, {IR_FLAG:#x}',
           f'.equ USER_TOP, {USER_TOP:#x}', f'.equ BG_DIR, {BG_DIR}', f'.equ BG_PATCH0, {BG_PATCH0}',
           f'.equ BG_STEPS, {BG_STEPS}', f'.equ BG_MAX_STEPS, {BG_MAX_STEPS}', f'.equ BG_NSET, {NSET}',
           f'.equ BG_LINE, {BG_LINE}', f'.equ BG_TIE, {TIE:#x}', f'.equ NOTE0, {NOTE0}', f'.equ NNOTE, {NNOTE}']
    equ += [f'.equ T_{n}, {v}' for n, v in T.items()]
    equ += [f'.equ PV_{n}, {k}' for k, n in enumerate(PV)] + [f'.equ PVB, {-NSET}', f'.equ QB, {QB}']
    equ += [f'.equ Q_{n}, {2 + k - QB}' for k, n in enumerate(STATE)]
    equ += [f'.equ {n}, {v:#x}' for n, v in consts().items()]
    spec = kr.Spec('bassguy', os.path.join(HERE, 'bassguy_kernel.asm'), 'BASSGUY_ENTRY',
                   knobs=dict(time=5, pattern=6, tone=7, drive=8, pluck=9, humanise=10, transpose=11, level=13, patch=14),
                   int_knobs={'pattern', 'transpose', 'patch'},
                   order=['time', 'pattern', 'tone', 'drive', 'pluck', 'humanise', 'transpose', 'level', 'patch'],   # = BG_*
                   state=STATE, constants={}, nslots=NSLOTS,
                   tables=(('T_PV', [0] * NSET), ('T_PF', [0] * NSET)), max_cycles=12000,
                   extra_equ=equ)
    spec.sdram_size = sdram_size
    spec.extra_writes = [('T_PV', NSET), ('T_PF', NSET)]
    if sdram_size == BG_LINE:
        spec.extra_writes += [(sdram_of(k), sdram_of(k) + BG_LINE) for k in range(NINST_CHECK)]
    spec.garbage = [(sdram_of(k), sdram_of(k) + BG_LINE) for k in range(NINST_CHECK)]   # the SDRAM starts with anything in it
    spec.i3_of = lambda i0: entry_of((i0 - 0xB3000) // 0x400)
    spec.places['b2'] = (0xC4EF8, 0xC5554, 0xE4850)       # a Bass-Guy-only placement, for the check
    spec.tables_addr = tables_addr
    place_tables(spec, tables_addr)
    set_user(spec, check_bank())
    return spec


SPEC = make_spec()

D = dict(time=0.5, pattern=0, tone=0.5, drive=0.5, pluck=0.5, humanise=0.5, transpose=10, level=0.5, patch=0)


def K(**kw):
    d = dict(D)
    d.update(kw)
    return d


CASES = [
    D,                                                                           # the defaults: Finger
    K(time=0.1, pattern=1, level=1),                                             # fastest: Pick
    K(time=0.15, pattern=2, level=1),                                            # Driven
    K(time=0.12, pattern=3, tone=0.9, drive=0.9, pluck=0.1, humanise=1, transpose=0, level=1),     # custom patches
    K(time=0.1, pattern=5, tone=0.1, drive=0, pluck=0.9, humanise=0, transpose=20, level=1),
    K(time=0.11, pattern=8, tone=0.3, drive=0.7, pluck=0.3, humanise=0.8, transpose=3, level=1),
    K(time=0.1, pattern=15, level=1),                                            # 124 steps
    K(time=0.2, pattern=16, level=1),                                            # all tied
    K(time=0.1, pattern=17, humanise=1, level=1),                                # slides and hammers
    K(time=0.3, pattern=18, level=1),                                            # vibrato held
    K(time=0.1, pattern=19, level=1),                                            # ghosts
    K(time=0.13, pattern=4, patch=1, level=1),                                   # the Patch knob
    K(time=0.13, pattern=6, patch=3, drive=1, level=1),
    K(time=0.3, pattern=7, level=0),                                             # Level 0
    dict(time=99, pattern=99, tone=9, drive=9, pluck=9, humanise=9, transpose=99, level=9, patch=99),   # out of range
    dict(time=-9, pattern=-9, tone=-9, drive=-9, pluck=-9, humanise=-9, transpose=-9, level=-9, patch=-9),
] + [K(time=0.1, pattern=p, level=1) for p in (9, 10, 11, 12, 13, 14)]


def rnd_knobs(r):
    return dict(time=r.uniform(0.1, 0.6), pattern=r.randint(0, NPAT - 1), tone=r.uniform(0, 1), drive=r.uniform(0, 1),
                pluck=r.uniform(0, 1), humanise=r.uniform(0, 1), transpose=r.randint(0, 20), level=r.uniform(0, 1),
                patch=r.choice([0, 0, r.randint(0, NBUILT)]))


def check(seconds=1.0, place='b2'):
    return kr.check(SPEC, place, CASES, rnd_knobs, seconds)


def check_long(spec, place, seconds=6.0):
    """A long run in ssim: Pattern, Patch and the knobs changed at odd moments, against the reference word for word."""
    src, secs, syms, end, data = spec.assemble(place)
    ref, rig = kr.Reference(spec), kr.Rig(spec, secs, syms, seed=3)
    nblk = int(seconds * 48000) // 16
    r = random.Random(9)
    sched = set(r.sample(range(nblk), 24))
    kn = dict(CASES[1])
    i0 = rig.inst(0)
    rig.knobs(i0, kn)
    st = ref.new()
    x = kr.signal(nblk * 16, 41)
    for blk in range(nblk):
        if blk in sched:
            kn = rnd_knobs(r)
            rig.knobs(i0, kn)
        w = x[16 * blk:16 * blk + 16]
        if rig.call(i0, w, f'long block {blk}') != ref.process(st, kn, [kr.ssim.b2f(v) for v in w]):
            raise AssertionError(f'long run: block {blk} ({kn}) differs')
    print(f'  {seconds:g} s with {len(sched)} knob changes mid-play: {nblk * 16} samples identical; worst {max(rig.cycles)} cycles')
    assert max(rig.cycles) <= spec.max_cycles


def check_user_slots(place='b2', seconds=0.1):
    """Slots that are not a valid bank, each against the reference (which plays nothing, or rests where only a step
    sample is bad, or clamps a bad patch value): empty, wrong header words, NaN, bad directory values, bad steps."""
    good = check_bank()
    f2b = lambda v: fw(f32(v))
    variants = [('empty', None)]
    for i, v, what in ((0, 0.25, 'sample 0'), (2, 6.0, 'a Synth Guy bank\'s 6.0'), (2, 5.0, 'a groove bank\'s 5.0'),
                       (3, 2.0, 'version 2'), (4, 0.0, 'no patterns'), (4, 10.5, '21 patterns'), (4, 0.75, '1.5 patterns'),
                       (BG_DIR, (1690 << 9 | 16) * 2.0 ** -21, 'a pattern past the slot'), (4, float('nan'), 'NaN patterns'),
                       (BG_DIR, 6 * 2.0 ** -21, 'a 6-step pattern'), (BG_DIR, -1.0, 'a negative value'),
                       (BG_DIR, float('nan'), 'a NaN value'), (BG_STEPS + 1, 9.0, 'a step sample over 8'),
                       (BG_STEPS + 2, float('nan'), 'a NaN step sample'), (BG_PATCH0 + 1, 7.9, 'a patch value too big'),
                       (BG_PATCH0 + 9, float('nan'), 'a NaN patch value'), (BG_PATCH0 + 4, -2.0, 'a negative patch value')):
        w = list(good)
        w[i] = 0x7FC00000 if v != v else f2b(v)
        variants.append((what, w))
    cases = [K(time=0.1, pattern=p, level=1) for p in (0, 1)]
    for what, w in variants:
        set_user(SPEC, w)
        try:
            kr.check(SPEC, place, cases, rnd_knobs, seconds)
        except AssertionError as ex:
            raise AssertionError(f'note bank with {what}: {ex}')
        print(f'  ^ the note bank with {what}')
    set_user(SPEC, good)


def check_no_sdram(place='b2', blocks=200):
    """A block whose SDRAM is missing, or not BG_LINE words: the input as it came, and nothing written outside the
    outputs (not even a slot)."""
    for size, what in ((None, 'no SDRAM block'), (BG_LINE // 2, 'a block of 1,024 words'), (0x10000, 'a block of 65,536 words')):
        spec = make_spec(sdram_size=size)
        src, secs, syms, end, data = spec.assemble(place)
        spec.extra_writes = []
        rig = kr.Rig(spec, secs, syms, seed=4)
        i0 = rig.inst(0)
        rig.knobs(i0, CASES[1])
        x = kr.signal(blocks * 16, 7)
        x[5] = 0x7F800000                                  # an infinity passes too, as it came
        for b in range(blocks):
            w = x[16 * b:16 * b + 16]
            if rig.call(i0, w, f'{what} block {b}') != w:
                raise AssertionError(f'{what}: block {b} is not the input')
        assert rig.sim.rd(i0 + kr.P_SLOT) == 0, f'{what}: it claimed a slot'
        print(f'  {what}: the input passes through ({blocks * 16} samples), no slot claimed')


if __name__ == '__main__':
    print(f'tables: {len(table_words())} words; note bank: {sum(1 for w in check_bank() if w)} non-zero samples')
    a = sys.argv[1:]
    place = a[a.index('--place') + 1] if '--place' in a else 'b2'
    if '-o' in a:
        open(a[a.index('-o') + 1], 'w').write(SPEC.assemble(place)[0])
    if '--check' in a:
        secs = float(a[a.index('--seconds') + 1]) if '--seconds' in a else 1.0
        _, _, _, end, _ = SPEC.assemble(place)
        print(f'[bassguy] {end - SPEC.places[place][0]} instructions, {SPEC.data_size()} data words, '
              f'tables {T_WORDS} words')
        try:
            kr.check(SPEC, place, CASES, rnd_knobs, secs)
        except AssertionError as ex:
            sys.exit(f'bassguy_kernel.py: CHECK FAILED: {ex}')
        print('CHECK OK')
        for name, fn in (('LONG', lambda: check_long(SPEC, place)), ('USER SLOT', lambda: check_user_slots(place)),
                         ('SDRAM', lambda: check_no_sdram(place))):
            try:
                fn()
            except AssertionError as ex:
                sys.exit(f'bassguy_kernel.py: {name} CHECK FAILED: {ex}')
            print(f'{name} CHECK OK')
    if not a:
        sys.exit(__doc__)
