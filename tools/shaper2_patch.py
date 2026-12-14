#!/usr/bin/env python3
"""shaper2_patch.py - the amp shapers' divisions with two Newton steps instead of three (HX Effects 3.80.0).

The preamp and power-amp shapers (pieces 0x800 and 0x801, about 60% of an amp's DSP) share one loop, in two copies
(0x8de1a and 0x8e30c): two clip curves a sample, each a division done as RECIPS (a 7-bit seed) and Newton steps
r' = r(2 - p), p' = p(2 - p). The stock code runs three steps; after two the result already has more bits than a
float holds, and in the simulator the third never changes an output (0 of 96,000 over 1,500 varied states, while a
broken division changes 28%). Dropping it takes the loop from 18 instructions a pass to 15 (16.6% of the shaper).

Per copy: the loop body keeps its memory moves in order; the third steps' compute goes, the two loads they carried
move onto the instructions that remain; the loop end moves 3 up, and the RTS (DB) with its two delay-slot words
moves up behind it (the old words after it stay as they were). Edited in place in Block 0 (no new loader records).

Checks: each copy matches the stock loop word for word before it is changed; in the simulator, for both copies, the
patched loop's outputs, registers that matter and stores equal the stock loop's over many states, and the check is
shown to be sensitive (a deliberately broken division is caught).

usage: .venv/Scripts/python.exe tools/shaper2_patch.py BASE.hxf     writes build/<base>_Shaper2.hxf
"""
import math
import os
import random
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc')]
import l6ia                    # noqa: E402
import patch_amp as pa         # noqa: E402
import fxgate_patch as fg      # noqa: E402
import dsp_opt_port as dop     # noqa: E402
import dsp_opt_apply as doa    # noqa: E402
import dsp_opt_prove as P      # noqa: E402
import ssim                    # noqa: E402

LOOPS = (0x8de1a, 0x8e30c)
STOCK = [0x0d0600000012, 0x703e850c4600, 0x703f80d8c220, 0x703f858c4520, 0x683e11d9d094, 0x687e12130c0c,
         0x633e32596225, 0x013e00130d2d, 0x013e00595094, 0x013e00130c0c, 0x013e00596225, 0x013e00130d2d,
         0x633e4e595094, 0x633e26d96225, 0x633e18595b9d, 0x012400082105, 0x633e0a58bc48, 0x010200082af6,
         0x66fe1559c0ce, 0x0a3e04000000]          # the DO, the 18-instruction body, the RTS (DB)


def new_words(code, L):
    """{address: word} for one copy."""
    w = [code[L + 1 + k] for k in range(18)]
    mem = lambda x: x & ~0x7FFFFF                           # noqa: E731
    body = w[0:8] + [mem(w[11]) | (w[9] & 0x7FFFFF),       # F6=F0*F6, F2=F9-F13 ; R12=PM(9,I9)
                     mem(w[12]) | 0x130525,                 # F5=F2*F5            ; R13=PM(4,I9)
                     mem(w[13]) | 0x082BBD] + w[14:18]      # F11=F11-F13         ; R0=PM(3,I9)
    out = {L: (code[L] & ~0xFFFFFF) | len(body)}
    for k, v in enumerate(body):
        out[L + 1 + k] = v
    e = L + 1 + len(body)
    out[e], out[e + 1], out[e + 2] = code[L + 19], code[L + 20], code[L + 21]   # RTS (DB) and its delay slots
    return out


fb = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]            # noqa: E731
IN, OUT, CO = 0xB8000, 0xB9000, 0xBA000


def run(code, patch, L, seed, n=64):
    rnd = random.Random(seed)
    s = P.FSim(1)
    s.pm = dict(code)
    s.pm.update(patch)
    s.dm = {}
    amp, w = rnd.choice([0.01, 0.1, 0.5, 1, 3, 10, 40]), rnd.uniform(0.01, 3.0)
    for k in range(2 * n + 4):
        s.dm[IN + k] = fb(amp * math.sin(k * w))
    for k in range(12):
        s.dm[CO + k] = fb(rnd.uniform(0.05, 8) * rnd.choice([1, 1, -1]))
    s.dm[CO + 4] = fb(rnd.uniform(0.0, 0.8))
    s.dm[CO + 9] = fb(-rnd.uniform(0.0, 0.8))
    for r in range(16):
        s.u[r] = fb(rnd.uniform(-2, 2))
    s.u[4], s.u[8], s.u[9] = fb(rnd.uniform(0.1, 10)), fb(rnd.uniform(0.2, 4)), fb(2.0)
    s.u[6] = n
    for i in range(16):
        s.u[0x10 + i] = s.u[0x40 + i] = 0xBC000 + i * 0x100
        s.u[0x30 + i] = 0
        s.u[0x20 + i] = 0
    s.u[0x14] = s.u[0x44] = IN
    s.u[0x13] = s.u[0x43] = OUT
    s.u[0x19] = s.u[0x49] = CO
    s.u[ssim.U_MODE1] = 0
    s.pc, s.pcstk, s.loops, s.pending_branch = L, [0xDEAD], [], None
    c = 0
    while s.step() and s.pc != 0xDEAD and c < 100000:
        c += 1
    return s, c


def check(code, L, patch, seeds):
    """(outputs compared, outputs that differ, sensitivity: outputs a broken division changes, instructions a/b)."""
    bad = dict(patch)
    bad[L + 1 + 9] = (bad[L + 1 + 9] & ~0x7FFFFF) | 0x082555          # F5=F5-F5: chain B broken
    tot = diff = sens = 0
    ca = cb = 0
    for seed in range(seeds):
        a, na = run(code, {}, L, seed)
        b, nb = run(code, patch, L, seed)
        x, _ = run(code, bad, L, seed)
        ca, cb = ca + na, cb + nb
        keys = set(a.written) | set(b.written)
        tot += 64
        diff += sum(a.dm.get(OUT + 2 * k) != b.dm.get(OUT + 2 * k) for k in range(64))
        diff += sum(a.dm.get(k) != b.dm.get(k) for k in keys if not OUT <= k < OUT + 128)
        diff += sum(a.u[r] != b.u[r] for r in (1, 3, 4, 10, 11, 12, 13, 14, 15))
        diff += sum(a.u[r] != b.u[r] for r in range(0x10, 0x50))
        sens += sum(a.dm.get(OUT + 2 * k) != x.dm.get(OUT + 2 * k) for k in range(64))
    return tot, diff, sens, ca, cb


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        raise SystemExit(__doc__)
    src = sys.argv[1]
    img = dop.Image(src)
    code = img.code
    patch = {}
    for L in LOOPS:
        have = [code.get(L + k) for k in range(20)]
        if have != STOCK:
            raise SystemExit(f'shaper2_patch: the loop at {L:#x} is not the stock one')
        patch.update(new_words(code, L))
    ok = True

    def say(c, m):
        nonlocal ok
        ok &= c
        print(('  ok   ' if c else '  FAIL ') + m, flush=True)

    for L in LOOPS:
        tot, diff, sens, ca, cb = check(code, L, {a: v for a, v in patch.items() if L <= a < L + 22}, 300)
        say(diff == 0, f'{L:#x}: {tot} outputs over 300 states, all registers and stores: {diff} differ')
        say(sens > tot // 10, f'{L:#x}: the check is sensitive (a broken division changes {sens} of {tot})')
        print(f'         instructions {ca} -> {cb} ({100 * (1 - cb / ca):.1f}% fewer)')
    arc, _ = pa.load_l6ia_from_any(src)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    _, own = doa.owners(e2)
    for a, v in sorted(patch.items()):
        doa.set_pm(w, own, a, v)
    e2n = struct.pack('<%dI' % len(w), *w)
    new_arc, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    out = os.path.join(ROOT, 'build', os.path.basename(src).replace('.hxf', '_Shaper2.hxf'))
    pa.save_l6ia_to_any(bytes(new_arc), out, donor_hxf=fg.STOCK)
    b = dop.Image(out)
    chg = sorted(x for x in set(img.code) | set(b.code) if img.code.get(x) != b.code.get(x))
    say(all(b.code.get(a) == v for a, v in patch.items()), 'read back: every patched word in place')
    say(set(chg) <= set(patch), f'read back: only the {len(patch)} patched words changed ({len(chg)} differ)')
    say(img.data == b.data, 'read back: data as in the base')
    print(f'\n{out}')
    print('verified ALL OK' if ok else 'PROBLEMS')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
