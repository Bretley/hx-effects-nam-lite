#!/usr/bin/env python3
"""ownercnt_patch.py - owner counters for the Poly / Feedbacker space (docs/borrow-design.md).

Each primitive's registry record (image DM 0x200000 + 8n) holds, in word 5, an ISA thunk in Block 0:
`CALL 0x8cbf6; CJUMP <fn> (DB); DM(I7,M7) = R2; DM(I7,M7) = PC; CALL 0x8cc05; RTS (LR)`. For the two owners:
  0x9c4e (every Poly model)  thunk 0x8EA2E -> VISA 0x17A2FF
  0x9c78 (Feedbacker)        thunk 0x8E9E6 -> VISA 0x179F3F
This points each thunk's CJUMP at a VISA stub in free Block 3 that adds 1 to its counter, then jumps on to the original
function with every register as it was (ASTAT aside: dead at a C function's entry). If a counter rises at the frame rate
with its block loaded and stands still without it, word 5 is the per-frame entry, and the counter is the owner signal.

Data (normal words, D = 0xE7400): D+0 Poly count, D+1 Feedbacker count, D+2 save.
usage: python tools/ownercnt_patch.py IMAGE.hxf [--check]   -> build/<image>_OwnerCnt.hxf
       python tools/ownercnt_patch.py --read [seconds]         (over USB: both counts, and their rate)
"""
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

STUB = int(os.environ.get('OC_STUB', '0x1CD000'), 0)      # short-word address (normal 0xE6800, free Block 3)
D = int(os.environ.get('OC_DATA', '0xE7400'), 0)
SAVE = D + 2
THUNKS = [(0x8EA2F, 0x17A2FF, D), (0x8E9E7, 0x179F3F, D + 1)]     # CJUMP site, its target, counter


def stub_src(target, cnt):
    return [f'DM({SAVE:#x}) = R0', f'R0 = DM({cnt:#x})', 'R0 = R0 + 1', f'DM({cnt:#x}) = R0', f'R0 = DM({SAVE:#x})',
            f'JUMP {target:#x}']


def stubs():
    import ddrmove_patch as dm
    out, at = [], []
    a = STUB
    for site, target, cnt in THUNKS:
        at.append(a)
        for t in stub_src(target, cnt):
            p = dm.as_visa(t, a)
            out += p
            a += len(p)
    return out, at


def build(base):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw
    img = dop.Image(base)
    for site, target, cnt in THUNKS:
        got = vd.disasm_pm({site: img.code[site]}, site, site + 1)[0].text
        if got.replace(' ', '') != f'CJUMP{target:#x}(DB)':
            raise SystemExit(f'ownercnt_patch: {site:#x} holds "{got}"')
    ps, at = stubs()
    lo_n, hi_n = STUB // 2, (STUB + len(ps)) // 2 + 1
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, n, addr in fg.ldr_records(e2):
        if tag in (5, 2):
            lo, hi = dop.pm_parcel(addr) // 2, dop.pm_parcel(addr + n) // 2 + 1
        elif tag == 3 or (tag == 1 and addr >= 0x100000):
            lo, hi = addr // 2, (addr + n) // 2 + 1
        elif tag == 10:
            continue
        else:
            lo, hi = addr, addr + n
        for a0, a1 in ((lo_n, hi_n), (D, D + 3)):
            if lo < a1 and a0 < hi:
                raise SystemExit(f'ownercnt_patch: loader record {i} (tag {tag}, {addr:#x}+{n}) meets {a0:#x}..{a1:#x}')
    pp = ps + [0] * (len(ps) & 1)
    rec3 = [3, len(pp), STUB] + [pp[2 * k] << 16 | pp[2 * k + 1] for k in range(len(pp) // 2)]
    e2n = pa.inject_sharc_ldr_blocks(e2, rec3 + pa.pack_init_l32(D, [0, 0, 0]))
    _, own = doa.owners(e2n)
    w = list(struct.unpack('<%dI' % (len(e2n) // 4), e2n))
    for (site, target, cnt), a in zip(THUNKS, at):
        doa.set_pm(w, own, site, tw.one(f'.section pm {site:#x}\n    CJUMP {a:#x} (DB);\n')[0][0])
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(struct.pack('<%dI' % len(w), *w))})
    stem = os.path.splitext(os.path.basename(base))[0] + '_OwnerCnt'
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    back, bimg = vd.load(out), dop.Image(out)
    ok = all(back.sw.get(STUB + k) == v for k, v in enumerate(ps))
    for (site, target, cnt), a in zip(THUNKS, at):
        t = vd.disasm_pm({site: bimg.code[site]}, site, site + 1)[0].text.replace(' ', '')
        ok &= t == f'CJUMP{a:#x}(DB)'
        ok &= vd.disasm(back.sw, a + 3 * 5, a + 3 * 6)[0].text.replace(' ', '') == f'JUMP{target:#x}'
    print(f'ownercnt: stubs at short {", ".join(hex(a) for a in at)}, counters {D:#x} (Poly) {D + 1:#x} (Feedbacker)')
    print(('  ok   ' if ok else '  FAIL ') + 'read back: thunk CJUMPs and stubs as built')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, ok and 'ALL OK' in r.stdout


def check():
    """The stub lines, assembled as ISA (ssim has no VISA decoder), the jump aimed at an end mark: registers as they
    were (ASTAT aside), the counter +1, the other counter untouched."""
    import sasm, dsp_opt_prove as P
    AT, END = 0x8F000, 0x8F100
    ok = True
    for k, (site, target, cnt) in enumerate(THUNKS):
        body = stub_src(END, cnt)
        secs, _ = sasm.assemble(f'.section pm {AT:#x}\n' + ''.join(f'    {t};\n' for t in body) +
                                f'.section pm {END:#x}\n    NOP;\n', 'oc')
        s = P.FSim(0)
        s.pm = {sec.addr + i: w for sec in secs if sec.kind == 'pm' for i, w in enumerate(sec.words)}
        s.dm = {D: 41, D + 1: 7, SAVE: 0}
        for r in range(16):
            s.u[r] = 0x1000 + r
        before = list(s.u)
        s.pc, steps = AT, 0
        while s.pc != END and steps < 50:
            s.step(); steps += 1
        regs = [hex(r) for r in range(0x50) if s.u[r] != before[r]]
        want = {D: 42, D + 1: 7} if k == 0 else {D: 41, D + 1: 8}
        good = s.pc == END and s.dm[D] == want[D] and s.dm[D + 1] == want[D + 1] and \
            all(int(r, 16) >= 0x30 for r in regs)                  # only status registers may differ
        ok &= good
        print(('  ok   ' if good else '  FAIL ') + f'ssim stub {k}: {steps} steps, counts {s.dm[D]} {s.dm[D + 1]}, '
              f'changed {regs}')
    return ok


def read(sec=2.0):
    import hotpatch as hp
    d = hp.Dsp(); a = d.read(D, 2); t0 = time.time(); time.sleep(sec); b = d.read(D, 2); dt = time.time() - t0
    d.u.close()
    print(f'Poly {b[0]} ({(b[0] - a[0]) / dt:.0f}/s)   Feedbacker {b[1]} ({(b[1] - a[1]) / dt:.0f}/s)')
    return [(b[0] - a[0]) / dt, (b[1] - a[1]) / dt]


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read(float(a[1]) if len(a) > 1 else 2.0)
    out, ok = build(os.path.abspath(a[0]))
    if '--check' in a:
        ok &= check()
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
