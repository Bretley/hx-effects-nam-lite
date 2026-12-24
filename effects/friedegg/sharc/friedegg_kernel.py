#!/usr/bin/env python3
"""friedegg_kernel.py - build and check the Fried Egg kernel (friedegg_kernel.asm) for the HX Effects SHARC.

usage: friedegg_kernel.py [-o out.asm] [--check] [--seconds S] [--place b2] [--lib path]

  --check   run it in ssim against the C reference (effects/friedegg), every output word identical, with the
            register contract, the memory it may write and a cycle budget (effects/common/kernel_rig.py).
            RECIPS is the unit's (SSIM_RECIPS_HW=1): cf_recip in the C copies its seed table.
  --lib     the reference library to load instead of effects/out/libfx.so (a build with friedegg.c in it).

The .asm is generated from friedegg.c's constants by gen_kernel.py: edit the C, regenerate, check.
"""
import ctypes
import os
import sys

os.environ['SSIM_RECIPS_HW'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'common'))
import kernel_rig as kr  # noqa: E402

STATE = ('PR1 PR2 U1 Q1 C1 M1 M2 W1 FA1 V01 V02 V11 V12 V21 V22 V31 V32 V41 V42 T1 T2 T3 PS PK1 PK2 LS LB0 LB1 LG ENV '
         'CB0 CB1 CB2 CB3 CA1 CA2 CA3 GD SB0 SB1 KB0 KB1 KB2 KA2 GC MLS SGS SGG').split()
ORDER = ['drive', 'bass', 'mid', 'treble', 'presence', 'chvol', 'master', 'sag']     # = friedegg.h FE_*
SPEC = kr.Spec('friedegg', os.path.join(HERE, 'friedegg_kernel.asm'), 'FRIEDEGG_ENTRY',
               knobs=dict(drive=5, bass=6, mid=7, treble=8, presence=9, chvol=10, master=11, sag=13),
               int_knobs=set(), order=ORDER, state=STATE, constants={}, nslots=2, max_cycles=9000)
SPEC.places['b2'] = (0xC4EF8, 0xC5A00, 0xE4850)        # a Fried Egg-only placement, for the check

DEF = dict(drive=0.53, bass=0.48, mid=0.55, treble=0.61, presence=0.58, chvol=0.85, master=0.52, sag=0.5)
CASES = [
    DEF,
    dict(DEF, drive=1.0, sag=1.0, master=1.0),                                       # pushed: clip, sag, shelf
    dict(drive=0, bass=0, mid=0, treble=0, presence=0, chvol=0, master=0, sag=0),
    dict(drive=1, bass=1, mid=1, treble=1, presence=1, chvol=1, master=1, sag=1),     # everything up (loud input)
    dict(DEF, bass=0.9, treble=0.2, presence=0.9, master=0.3, sag=0.2),
    {k: 9 for k in ORDER},                                                           # out of range
    {k: -9 for k in ORDER},
]


def rnd_knobs(r):
    return {k: r.uniform(0, 1) for k in ORDER}


def check(seconds, place):
    """The bit-exact check at a placement (build_all.py's Kernel interface). ssim may already be loaded, its
    RECIPS_HW read from the environment before this module set it: switch it on here for this check only."""
    import ssim
    saved, ssim.RECIPS_HW = ssim.RECIPS_HW, True
    try:
        kr.check(SPEC, place, CASES, rnd_knobs, seconds)
    finally:
        ssim.RECIPS_HW = saved


if __name__ == '__main__':
    a = sys.argv[1:]
    if '--lib' in a:
        kr._LIB = ctypes.CDLL(os.path.abspath(a[a.index('--lib') + 1]))
    kr.main(SPEC, CASES, rnd_knobs, __doc__)
