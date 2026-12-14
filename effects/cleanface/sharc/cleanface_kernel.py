#!/usr/bin/env python3
"""cleanface_kernel.py - build and check the Cleanface kernel (cleanface_kernel.asm) for the HX Effects SHARC.

usage: cleanface_kernel.py [-o out.asm] [--check] [--seconds S] [--place b2] [--lib path]

  --check   run it in ssim against the C reference (effects/cleanface), every output word identical, with the
            register contract, the memory it may write and a cycle budget (effects/common/kernel_rig.py).
            RECIPS is the unit's (SSIM_RECIPS_HW=1): cf_recip in the C copies its seed table.
  --lib     the reference library to load instead of effects/out/libfx.so (a build with cleanface.c in it).

The .asm is generated from cleanface.c's constants by gen_kernel.py: edit the C, regenerate, check.
"""
import ctypes
import os
import sys

os.environ['SSIM_RECIPS_HW'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'common'))
import kernel_rig as kr  # noqa: E402

STATE = 'HPX T1 T2 T3 PK1 PK2 LP1 LP2 PR IT U1 F1 TL SG SB0 SB1 ENV CB0 CB1 CB2 CB3 CA1 CA2 CA3 PB0 PB1 GC GD SD'.split()
ORDER = ['drive', 'bass', 'mid', 'treble', 'presence', 'chvol', 'master', 'sag']     # = cleanface.h CF_*
SPEC = kr.Spec('cleanface', os.path.join(HERE, 'cleanface_kernel.asm'), 'CLEANFACE_ENTRY',
               knobs=dict(drive=5, bass=6, mid=7, treble=8, presence=9, chvol=10, master=11, sag=13),
               int_knobs=set(), order=ORDER, state=STATE, constants={}, nslots=2, max_cycles=6000)
SPEC.places['b2'] = (0xC4EF8, 0xC5A00, 0xE4850)        # a Cleanface-only placement, for the check

DEF = dict(drive=0.35, bass=0.44, mid=0.52, treble=0.57, presence=0.1, chvol=0.85, master=1.0, sag=0.5)
CASES = [
    DEF,
    dict(DEF, drive=1.0, sag=1.0),                                                   # pushed: clip, sag
    dict(drive=0, bass=0, mid=0, treble=0, presence=0, chvol=0, master=0, sag=0),
    dict(drive=1, bass=1, mid=1, treble=1, presence=1, chvol=1, master=1, sag=1),     # everything up (loud input)
    dict(DEF, bass=0.9, treble=0.2, presence=0.7, master=0.6),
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
