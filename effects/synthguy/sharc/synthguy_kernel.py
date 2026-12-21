#!/usr/bin/env python3
"""synthguy_kernel.py - build and check the Synth Guy kernel (synthguy_kernel.asm) for the HX Effects SHARC.

usage: synthguy_kernel.py [-o out.asm] [--check] [--seconds S] [--place b2]

  --check   run it in ssim against the C reference (effects/synthguy through effects/out/libfx.so), every output word
            identical, with the register contract, the memory it may write and a cycle budget; then a long run with
            Pattern, Patch and the knobs changed mid-play, and slots that are not valid banks.

An overlay kernel (as Drum Chapel): code and data travel to the shared internal region, so everything it keeps is in
its slots; T_PV and T_CO are per-call scratch in its data. The read-only tables (built-in patches packed four
settings a word, the note and interval ratios, the cutoff, envelope and glide tables, the LFO rates, the settings'
maxima) are synthguy_tables() from the C library, read by the kernel at T_SGT: on the unit inside Blob 0 in DDR2
(build_all.py places them and calls place_tables), in the check at TABLES_CHECK (spec.ext). The note bank is read
where it is in the IR store (User IR slot 120), as Drum Chapel reads its user grooves.
"""
import ctypes
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'common'))
sys.path.insert(0, os.path.join(HERE, '..'))
import kernel_rig as kr  # noqa: E402
from kernel_rig import f32, fw  # noqa: E402
import notes  # noqa: E402

NPAT, NSET, NBUILT, NTIMES, NCUT, NLFO = 20, 26, 11, 32, 56, 9
SEED, PERIOD, GATE_UNIT = 0x2545F491, 288000000, 18000000
USER_SLOT = 120                                 # = synthguy.h SYNTHGUY_USER_SLOT
SG_DIR, SG_PATCH0 = 8, 28
SG_STEPS = SG_PATCH0 + NPAT * NSET              # 548
SG_MAX_STEPS = 2048 - SG_STEPS                  # 1,500
IR_FLAG, IR_TOP = 0x2A912C, 0x2A99AB            # the unit's User IR store (tools/sharc/nam_multi.py): flags, slot 1's top
USER_TOP = IR_TOP + (USER_SLOT - 1) * 0x800     # sample j of the slot at USER_TOP - j
assert SG_MAX_STEPS == 1500 and '1500.0' in open(os.path.join(HERE, 'synthguy_kernel.asm')).read()
assert notes.STEPS == SG_STEPS and notes.NSET == NSET
BPACK = (NSET + 3) // 4
T = {}                                          # = synthguy.c's table layout
_o = 0
for _n, _w in (('BUILT', NBUILT * BPACK), ('SEMI', 12), ('R12', 12), ('CUTG', NCUT), ('ATT', NTIMES), ('DEC', NTIMES),
               ('GLD', NTIMES), ('CPS', NLFO), ('MAX', NSET)):
    T[_n] = _o
    _o += _w
T_WORDS = _o
PV = ['WAVE1', 'WAVE2', 'COARSE', 'FINE', 'PW', 'SYNC', 'SUB', 'NOISE', 'MIX', 'CUT', 'RES', 'DRIVE', 'ENVAMT', 'FATT',
      'FDEC', 'AATT', 'ADEC', 'ASUS', 'AREL', 'GLIDET', 'ACCENT', 'LFORATE', 'LFODEPTH', 'LFOTARGET', 'FUZZ', 'PLEVEL']
CO = ['INC1', 'INC2', 'INCS', 'PW', 'W1', 'W2', 'SYNC', 'M1', 'M2', 'MSUB', 'MN', 'DRV', 'K', 'G', 'AA', 'AD', 'SUS', 'AR',
      'GAIN', 'FUZZ', 'FGAIN', 'LVL']
STATE = ['ACC', 'STEP', 'PEND', 'LEN', 'GTHR', 'NOTE', 'TIED', 'ACCENT', 'GLIDE', 'JUMP', 'STAGE', 'FSTAGE', 'RND',
         'ENV', 'FENV', 'CUR', 'P1', 'P2', 'PS', 'Y1', 'Y2', 'Y3', 'Y4']
NSLOTS = 2
TABLES_CHECK = 0x3A0000                         # the tables' address in the check; the image build sets the unit's (DDR2)
CONSTANTS = {}                                  # none in memory: immediates, or .equ words below
assert len(PV) == NSET


def table_words():
    """synthguy_tables() from the C library (what the reference reads)."""
    lib = kr.lib()
    lib.synthguy_tables.restype = ctypes.POINTER(ctypes.c_uint32)
    n = ctypes.c_uint32()
    p = lib.synthguy_tables(ctypes.byref(n))
    assert n.value == T_WORDS, f'synthguy_tables has {n.value} words, the kernel expects {T_WORDS}'
    return [p[k] for k in range(n.value)]


def consts():
    lib = kr.lib()
    c = {n: ctypes.c_float.in_dll(lib, f'synthguy_{n}').value for n in
         ('k127', 'kinvp', 'kcut', 'kcent', 'kres', 'kdrv', 'kpw', 'kacc', 'kaccl', 'kvib', 'kfuz', 'off')}
    return dict(K_127=fw(c['k127']), K_INVP=fw(c['kinvp']), K_CUT=fw(c['kcut']), K_CENT=fw(c['kcent']),
                K_RES=fw(c['kres']), K_DRV=fw(c['kdrv']), K_PWK=fw(c['kpw']), K_ACC=fw(c['kacc']), K_ACCL=fw(c['kaccl']),
                K_VIB=fw(c['kvib']), K_FUZ=fw(c['kfuz']), K_OFF=fw(c['off']), K_TMIN=fw(f32(0.1)),
                K_P4=fw(f32(0.4)), K_P05=fw(f32(0.05)), K_P95=fw(f32(0.95)))


def place_tables(spec, addr):
    """The read-only tables at `addr`: the kernel's T_SGT, and the words the check loads there."""
    spec.extra_equ = [e for e in spec.extra_equ if not e.startswith('.equ T_SGT,')]
    spec.extra_equ.append(f'.equ T_SGT, {addr:#x}')
    spec.tables_addr = addr
    spec.ext = [(addr, table_words())] + user_ext(getattr(spec, 'user_words', None))


def user_ext(words):
    """The IR store as the kernel sees it: the slot's flag and its samples top-down (empty: flag 0)."""
    if words is None:
        return [(IR_FLAG + USER_SLOT - 1, [0])]
    return [(IR_FLAG + USER_SLOT - 1, [1]), (USER_TOP - 2047, list(reversed(words)))]


def set_user(spec, words):
    """The note bank (2,048 float bits, or None: empty) for the kernel (spec.ext) and the reference."""
    spec.user_words = words
    spec.ext = [e for e in spec.ext if not (IR_FLAG <= e[0] < IR_FLAG + 128 or USER_TOP - 2047 <= e[0] <= USER_TOP)]
    spec.ext += user_ext(words)
    keep = (ctypes.c_uint32 * 2048)(*words) if words is not None else None

    def ref_setup(lib, st, keep=keep):
        lib.synthguy_set_user_slot(st, keep)
    spec.ref_setup = ref_setup


def check_bank(seed=7):
    """A note bank for the check: patterns of random steps (notes, rests, gates, ties, accents) over every built-in
    patch and random custom ones (every wave, sync, each LFO target and rate, fuzz)."""
    r = random.Random(seed)

    def steps(n):
        return [notes.step(r.randint(1, 100), r.randint(1, 16), r.random() < 0.25, r.random() < 0.3)
                if r.random() < 0.8 else 0 for _ in range(n)]

    def custom():
        p = [r.randint(0, m) for m in (3, 4, 48, 100, 127, 1, 127, 127, 127, 127, 127, 127, 127, 31, 31, 31, 31, 127,
                                       31, 31, 127, 8, 127, 3, 127, 127)]
        return p

    pats = [(steps(16), b) for b in range(NBUILT)]
    pats += [(steps(r.choice((12, 20, 28, 64))), custom()) for _ in range(5)]
    pats += [(steps(116), custom()), ([notes.step(r.randint(20, 90), 16, True) for _ in range(8)], custom())]
    return notes.bank(pats)


def make_spec(tables_addr=TABLES_CHECK):
    equ = [f'.equ SEED, {SEED:#x}', f'.equ PERIOD, {PERIOD}', f'.equ GATE_UNIT, {GATE_UNIT}',
           '.equ BPM100_NUM, 2304000000', f'.equ USER_SLOT, {USER_SLOT}', f'.equ IR_FLAG, {IR_FLAG:#x}',
           f'.equ USER_TOP, {USER_TOP:#x}', f'.equ SG_DIR, {SG_DIR}', f'.equ SG_PATCH0, {SG_PATCH0}',
           f'.equ SG_STEPS, {SG_STEPS}', f'.equ SG_NSET, {NSET}', f'.equ SG_TIMES, {NTIMES}', f'.equ BPACK, {BPACK}']
    equ += [f'.equ T_{n}, {v}' for n, v in T.items()]
    equ += [f'.equ PV_{n}, {k}' for k, n in enumerate(PV)]
    equ += [f'.equ {n}, {v:#x}' for n, v in consts().items()]
    spec = kr.Spec('synthguy', os.path.join(HERE, 'synthguy_kernel.asm'), 'SYNTHGUY_ENTRY',
                   knobs=dict(time=5, pattern=6, cutoff=7, reso=8, decay=9, glide=10, transpose=11, level=13, patch=14),
                   int_knobs={'pattern', 'transpose', 'patch'},
                   order=['time', 'pattern', 'cutoff', 'reso', 'decay', 'glide', 'transpose', 'level', 'patch'],   # = SG_*
                   state=STATE, constants=CONSTANTS, nslots=NSLOTS,
                   tables=(('T_PV', [0] * NSET), ('T_CO', [0] * len(CO))), max_cycles=9000, extra_equ=equ)
    # T_CO's fields as absolute addresses: the layout puts T_CO after SAVE, G_CALLS and T_PV
    spec.co_fields = CO
    spec.extra_writes = [('T_PV', NSET), ('T_CO', len(CO))]
    spec.places['b2'] = (0xC4EF8, 0xC5554, 0xE4850)       # a Synth-Guy-only placement, for the check
    place_tables(spec, tables_addr)
    set_user(spec, check_bank())
    return spec


class SynthSpec(kr.Spec):
    pass


def _source_with_co(self, place, _orig=kr.Spec.source):
    """kr.Spec.source, plus .equ CO_<field> = T_CO + k (the coefficients' absolute addresses)."""
    src, data = _orig(self, place)
    code, _, data0 = self.places[place]
    tco = data0 + 21 + 1 + len(self.constants) + NSET
    extra = '\n'.join(f'.equ CO_{n}, {tco + k:#x}' for k, n in enumerate(CO))
    return src.replace('.section dm', extra + '\n.section dm', 1), data


SPEC = make_spec()
SPEC.source = _source_with_co.__get__(SPEC)

CASES = [
    dict(time=0.5, pattern=0, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=0.5, patch=0),    # the defaults
    dict(time=0.1, pattern=2, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=0),      # fastest: Acid
    dict(time=0.2, pattern=4, cutoff=0.8, reso=0.2, decay=0.3, glide=0.4, transpose=5, level=0.9, patch=0),   # Sync Lead
    dict(time=0.25, pattern=8, cutoff=0.3, reso=0.9, decay=0.9, glide=0, transpose=19, level=0.8, patch=0),   # Wobble
    dict(time=0.15, pattern=9, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=0),     # Chip
    dict(time=0.12, pattern=10, cutoff=0.6, reso=0.6, decay=0.6, glide=0, transpose=0, level=1, patch=0),     # Doom Synth
    dict(time=0.1, pattern=11, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=0),     # custom patches
    dict(time=0.1, pattern=13, cutoff=0.9, reso=1, decay=0.1, glide=1, transpose=24, level=1, patch=0),
    dict(time=0.11, pattern=15, cutoff=0.1, reso=0, decay=1, glide=0.7, transpose=3, level=1, patch=0),
    dict(time=0.1, pattern=16, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=0),     # 116 steps
    dict(time=0.1, pattern=17, cutoff=0.5, reso=0.7, decay=0.5, glide=0.5, transpose=12, level=1, patch=0),   # all tied
    dict(time=0.13, pattern=1, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=6),     # Patch knob
    dict(time=0.13, pattern=12, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=11),
    dict(time=0.3, pattern=3, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=0, patch=0),      # Level 0
    dict(time=99, pattern=99, cutoff=9, reso=9, decay=9, glide=9, transpose=99, level=9, patch=99),             # out of range
    dict(time=-9, pattern=-9, cutoff=-9, reso=-9, decay=-9, glide=-9, transpose=-9, level=-9, patch=-9),
] + [dict(time=0.1, pattern=p, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=0) for p in (5, 6, 7, 14, 18, 19)]


def rnd_knobs(r):
    return dict(time=r.uniform(0.1, 0.6), pattern=r.randint(0, NPAT - 1), cutoff=r.uniform(0, 1), reso=r.uniform(0, 1),
                decay=r.uniform(0, 1), glide=r.choice([0, r.uniform(0, 1)]), transpose=r.randint(0, 24),
                level=r.uniform(0, 1), patch=r.choice([0, 0, r.randint(0, NBUILT)]))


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
    for i, v, what in ((0, 0.25, 'sample 0'), (2, 5.0, 'a groove bank\'s 5.0'), (2, 7.0, 'a Bass Guy bank\'s 7.0'),
                       (3, 2.0, 'version 2'), (4, 0.0, 'no patterns'), (4, 10.5, '21 patterns'), (4, 0.75, '1.5 patterns'),
                       (5, 2.0, 'too many steps'), (4, float('nan'), 'NaN patterns'),
                       (SG_DIR, 6 * 2.0 ** -21, 'a 6-step pattern'), (SG_DIR, -1.0, 'a negative value'),
                       (SG_DIR, float('nan'), 'a NaN value'), (SG_STEPS + 1, 9.0, 'a step sample over 8'),
                       (SG_STEPS + 2, float('nan'), 'a NaN step sample'), (SG_PATCH0 + 1, 7.9, 'a patch value too big'),
                       (SG_PATCH0 + 9, float('nan'), 'a NaN patch value'), (SG_PATCH0 + 4, -2.0, 'a negative patch value')):
        w = list(good)
        w[i] = 0x7FC00000 if v != v else f2b(v)
        variants.append((what, w))
    cases = [dict(time=0.1, pattern=p, cutoff=0.5, reso=0.5, decay=0.5, glide=0, transpose=12, level=1, patch=0)
             for p in (0, 1)]
    for what, w in variants:
        set_user(SPEC, w)
        try:
            kr.check(SPEC, place, cases, rnd_knobs, seconds)
        except AssertionError as ex:
            raise AssertionError(f'note bank with {what}: {ex}')
        print(f'  ^ the note bank with {what}')
    set_user(SPEC, good)


if __name__ == '__main__':
    print(f'tables: {len(table_words())} words; note bank: {sum(1 for w in check_bank() if w)} non-zero samples')
    kr.main(SPEC, CASES, rnd_knobs, __doc__)
    if '--check' in sys.argv:
        place = sys.argv[sys.argv.index('--place') + 1] if '--place' in sys.argv else 'b2'
        try:
            check_long(SPEC, place)
        except AssertionError as ex:
            sys.exit(f'synthguy_kernel.py: LONG CHECK FAILED: {ex}')
        print('LONG CHECK OK')
        try:
            check_user_slots(place)
        except AssertionError as ex:
            sys.exit(f'synthguy_kernel.py: USER SLOT CHECK FAILED: {ex}')
        print('USER SLOT CHECK OK')
