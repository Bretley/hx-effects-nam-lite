#!/usr/bin/env python3
"""twofold_kernel.py - build and check the Twofold kernel (twofold_kernel.asm) for the HX Effects SHARC.

usage: twofold_kernel.py [-o out.asm] [--check] [--seconds S] [--place b2] [--lib path]

  --check   run it in ssim against the C reference (effects/twofold), every output word identical, with the
            register contract, the memory it may write and a cycle budget (effects/common/kernel_rig.py).
            RECIPS is the unit's (SSIM_RECIPS_HW=1): cf_recip in the C copies its seed table.
  --lib     the reference library to load instead of effects/out/libfx.so (a build with twofold.c in it).

The .asm is generated from twofold.c's constants by gen_kernel.py: edit the C, regenerate, check.
"""
import ctypes
import os
import sys

os.environ['SSIM_RECIPS_HW'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'common'))
import kernel_rig as kr  # noqa: E402

_lay = {ln.split()[1]: ln.split()[2:] for ln in open(os.path.join(HERE, 'twofold_kernel.asm')) if ln[:6] in ('// VK ', '// ST ', '// NSS')}
STATE = [n for n in _lay['ST'] if n != '(read']                # = gen_kernel.py's ST
STATE = STATE[:STATE.index('by')] if 'by' in STATE else STATE
VK = [int(w, 16) for w in _lay['VK'] if w.startswith('0x')]     # the coefficient table (voicing SIMD pairs, fixed biquads)
NSSAVE = int(_lay['NSSAVE'][0])                                 # S registers, ASTATY, I5                                                     # S0-S3, S8-S10, ASTATY
ORDER = ['drive1', 'drive2', 'tone', 'cut', 'presence', 'chvol', 'master', 'sag']     # = twofold.h TF_*
SPEC = kr.Spec('twofold', os.path.join(HERE, 'twofold_kernel.asm'), 'TWOFOLD_ENTRY',
               knobs=dict(drive1=5, drive2=6, tone=7, cut=8, presence=9, chvol=10, master=11, sag=13),
               int_knobs=set(), order=ORDER, state=STATE, constants={}, nslots=2, max_cycles=8500,
               tables=[('VK', VK), ('SSAVE', [0] * NSSAVE)])
SPEC.extra_writes = [('SSAVE', NSSAVE)]
SPEC.places['b2'] = (0xC4EF8, 0xC5A00, 0xE4850)        # a Twofold-only placement, for the check

DEF = dict(drive1=0.42, drive2=0.65, tone=0.62, cut=0.70, presence=0.50, chvol=0.58, master=0.38, sag=0.0)
CASES = [
    DEF,
    dict(DEF, drive1=1.0, drive2=1.0, sag=1.0, master=1.0),                          # pushed: clip, sag
    dict(drive1=0, drive2=0, tone=0, cut=0, presence=0, chvol=0, master=0, sag=0),
    dict(drive1=1, drive2=1, tone=1, cut=1, presence=1, chvol=1, master=1, sag=1),    # everything up (loud input)
    dict(DEF, tone=0.1, cut=0.0, presence=0.9, master=0.8, sag=0.6),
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
