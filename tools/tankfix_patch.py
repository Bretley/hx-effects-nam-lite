#!/usr/bin/env python3
"""tankfix_patch.py - the reverb tank (primitive 0x43f, process routine 0x8e721) without its Block 0 stalls.

The tank's code is in Block 0 (ISA at A is stored at normal word 0x92000 + 1.5 (A - 0x8C000)), and so are its scratch
(0x9b576, shared by many kernels) and the audio buffers the dispatcher hands it: every data access into the code's
own block costs the core a cycle. This moves the tank's scratch to SCR (default 0xC7400, Block 2's never-written gap,
docs/dsp-heaps-findings.md): the two instructions that set it (0x8e72e B4 = 0x9b576, 0x8e78a I4 = 0x9b576) get the
new address. The tank writes its scratch before it reads it, every call, so outputs and state are bit for bit the
stock ones (checked in ssim: --check); the shared 0x9b576 is simply no longer written by the tank.

usage: python tools/tankfix_patch.py IMAGE.hxf [--check]   -> build/<image>_TankFix.hxf     (env TANK_SCR: the scratch)
"""
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

ENTRY = 0x8e721
OLD = 0x9b576
SCR = int(os.environ.get('TANK_SCR', '0xC7620'), 0)     # above tankdma's code and data (0xC7332..0xC7620)
SITES = {0x8e72e: 'B4 = {:#x}', 0x8e78a: 'I4 = {:#x}'}


def build(base):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw
    img = dop.Image(base)
    for a, t in SITES.items():
        got = vd.disasm_pm({a: img.code[a]}, a, a + 1)[0].text.replace(' ', '')
        if got != t.format(OLD).replace(' ', ''):
            raise SystemExit(f'tankfix_patch: {a:#x} holds "{got}", not "{t.format(OLD)}"')
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag != 5 and addr < SCR + 0x40 and SCR < addr + cnt:
            raise SystemExit(f'tankfix_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) writes into {SCR:#x}')
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, t in SITES.items():
        doa.set_pm(w, own, a, tw.one(f'.section pm {a:#x}\n    {t.format(SCR)};\n')[0][0])
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(struct.pack('<%dI' % len(w), *w))})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_TankFix.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}_TankFix.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    print(f'tankfix: scratch {OLD:#x} -> {SCR:#x} at {", ".join(hex(a) for a in SITES)}')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, 'ALL OK' in r.stdout


def check(base, out):
    """ssim, same states: every memory word but the two scratches, and every register, as stock."""
    import dsp_opt_prove as P, dsp_opt_port as dop
    f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
    i0, i1 = dop.Image(base), dop.Image(out)
    bad, runs, cmp = [], 0, 0
    skip = set(range(OLD, OLD + 0x40)) | set(range(SCR, SCR + 0x40)) | set(range(0xC7C00, 0xC7C20))  # + tankclk's data
    for seed in range(6):
        for pos in (0x1234, 0x13000 - 3):
            h = {7: 0x400000, 8: 0x400000 + pos, 9: 0x100 + seed, 3: f2u(0.5), 4: f2u(0.8), 5: 0, 6: 0,
                 0xa: f2u(0.3), 2: f2u(0.2)}
            for k in range(8):
                r = 0xb + 5 * k
                h.update({r: f2u(0.3), r + 1: f2u(0.1 * seed), r + 2: f2u(0.7), r + 3: f2u(0.2),
                          r + 4: 0x400 + 0x123 * k + seed})
            s0, s1 = P.make_sim(i0, {}, seed, ENTRY, h), P.make_sim(i1, {}, seed, ENTRY, h)
            r0, r1 = P.run(s0, ENTRY, 400000), P.run(s1, ENTRY, 400000)
            runs += 1
            if r0[0] != 'ok' or r1[0] != 'ok':
                bad.append((seed, pos, r0[0], r1[0]))
                continue
            keys = (set(s0.dm) | set(s1.dm)) - skip
            diff = [k for k in keys if s0.rd(k) != s1.rd(k)]
            regs = [n for n in range(0x50) if s0.u[n] != s1.u[n] and n not in (0x14, 0x44)]   # I4, B4: the scratch
            cmp += len(keys)
            if diff or regs:
                bad.append((seed, pos, [hex(k) for k in diff[:4]], [hex(n) for n in regs]))
    print(('  ok   ' if not bad else '  FAIL ') + f'ssim, {runs} runs: every memory word but the scratches and every '
          f'register but I4/B4 as stock ({cmp} words compared)')
    for b in bad[:4]:
        print('        ', b)
    return not bad


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    base = os.path.abspath(a[0])
    out, ok = build(base)
    if '--check' in a:
        ok &= check(base, out)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
