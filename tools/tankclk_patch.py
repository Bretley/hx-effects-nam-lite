#!/usr/bin/env python3
"""tankclk_patch.py - a MEASURING image: EMUCLK stamps at section boundaries inside one DSP routine (default: the
reverb tank 0x8e721), summed per section in DSP memory, read over USB (usb_read.py).

At each point P (an instruction outside any hardware loop, not PC-relative) the instruction becomes JUMP to a
trampoline: save I4, I4 = the section's sum, CALL TC_STAMP, restore I4, the stock instruction, JUMP P + 1. The end
point is the routine's RTS (DB, LR): it becomes JUMP (DB) to a trampoline that stamps and returns (RTS (LR)).
TC_STAMP: sum[k] += EMUCLK - last; last = EMUCLK (status, R0, R1 kept). sum[0] is the time between calls (from the
end of one call to the start of the next): ignore it. Stamps cost ~20 cycles each, in every section alike.

usage: python tools/tankclk_patch.py IMAGE.hxf [--check]    -> build/<image>_TankClk.hxf ; data at TC_DM (0xC7C00)
       python tools/tankclk_patch.py --read                    the sections' cycles per call, from two reads
"""
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

ENTRY = 0x8e721
POINTS = [0x8e721, 0x8e738, 0x8e751, 0x8e774, 0x8e782, 0x8e788]   # entry, then section starts
END = 0x8e7a6                                                      # RTS (DB, LR)
NAMES = ['between calls', 'input copy', 'setup', 'per-line loop (8 lines x 8 samples)', 'output loop', 'pointers',
         'mixing + delay writes']
DM0 = int(os.environ.get('TC_DM', '0xC7C00'), 0)                   # SV 0..2, LAST 3, SUM 4..


def source(pm, stock_text):
    s = [f'.section pm {pm:#x}', 'TC_STAMP:', '    PUSH STS;', f'    DM({DM0:#x}) = R0;', f'    DM({DM0 + 1:#x}) = R1;',
         '    R0 = EMUCLK;', f'    R1 = DM({DM0 + 3:#x});', f'    DM({DM0 + 3:#x}) = R0;', '    R0 = R0 - R1;',
         '    R1 = DM(0, I4);', '    R1 = R1 + R0;', '    DM(0, I4) = R1;', f'    R0 = DM({DM0:#x});',
         f'    R1 = DM({DM0 + 1:#x});', '    POP STS;', '    RTS;']
    for k, p in enumerate(POINTS):
        s += [f'TC_P{k}:', f'    DM({DM0 + 2:#x}) = I4;', f'    I4 = {DM0 + 4 + k:#x};', '    CALL TC_STAMP;',
              f'    I4 = DM({DM0 + 2:#x});', f'    {stock_text[p]};', f'    JUMP {p + 1:#x};']
    s += ['TC_END:', f'    DM({DM0 + 2:#x}) = I4;', f'    I4 = {DM0 + 4 + len(POINTS):#x};', '    CALL TC_STAMP;',
          f'    I4 = DM({DM0 + 2:#x});', '    RTS (LR);']
    return '\n'.join(s) + '\n'


def build(base):
    import patch_amp as pa, l6ia, sasm, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw
    arc, _ = pa.load_l6ia_from_any(base)
    img = dop.Image(base)
    text = {p: vd.disasm_pm({p: img.code[p]}, p, p + 1)[0].text for p in POINTS + [END]}
    for p in POINTS:
        t = text[p]
        if any(x in t for x in ('PC,', 'DO ', 'JUMP', 'CALL', 'RTS', '(DB)')):
            raise SystemExit(f'tankclk_patch: {p:#x} "{t}" can\'t move')
    if text[END].replace(' ', '') != 'RTS(DB,LR)':
        raise SystemExit(f'tankclk_patch: {END:#x} is "{text[END]}", not RTS (DB, LR)')
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag != 5 and addr < DM0 + 0x20 and DM0 < addr + cnt:
            raise SystemExit(f'tankclk_patch: loader record {i} writes into {DM0:#x}')
    pm = tw.code_room(e2)
    secs, syms = sasm.assemble(source(pm, text), 'tankclk')
    words = [x for x in secs if x.kind == 'pm'][0].words
    if pm + len(words) > fg.B3_END48:
        raise SystemExit(f'tankclk_patch: {len(words)} instructions at {pm:#x} run past Block 3')
    edits = {p: tw.one(f'.section pm {p:#x}\n    JUMP {syms[f"TC_P{k}"]:#x};\n')[0][0] for k, p in enumerate(POINTS)}
    edits[END] = tw.one(f'.section pm {END:#x}\n    JUMP {syms["TC_END"]:#x} (DB);\n')[0][0]
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, v in edits.items():
        doa.set_pm(w, own, a, v)
    e2b = struct.pack('<%dI' % len(w), *w)
    e2n = pa.inject_sharc_ldr_blocks(e2b, pa.pack_init_l48(pm, words) + pa.pack_init_l32(DM0, [0] * 0x20))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_TankClk.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}_TankClk.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    print(f'tankclk: {len(words)} instructions at {pm:#x}, data at {DM0:#x}; {len(edits)} points')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, 'ALL OK' in r.stdout


def check(base, out):
    """ssim: the routine with and without stamps, same states: every memory word but the stamp data, same registers."""
    import dsp_opt_prove as P, dsp_opt_port as dop
    f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
    i0, i1 = dop.Image(base), dop.Image(out)
    bad, sums = [], None
    for seed in range(4):
        h = {7: 0x400000, 8: 0x400000 + 0x1234, 9: 0x100, 3: f2u(0.5), 4: f2u(0.8), 5: 0, 6: 0, 0xa: f2u(0.3),
             2: f2u(0.2)}
        for k in range(8):
            r = 0xb + 5 * k
            h.update({r: f2u(0.3), r + 1: f2u(0.1), r + 2: f2u(0.7), r + 3: f2u(0.2), r + 4: 0x400 + 0x123 * k})
        s0, s1 = P.make_sim(i0, {}, seed, ENTRY, h), P.make_sim(i1, {}, seed, ENTRY, h)
        for s in (s0, s1):
            for a in range(DM0, DM0 + 0x20):
                s.dm[a] = 0
        r0, r1 = P.run(s0, ENTRY, 400000), P.run(s1, ENTRY, 400000)
        if r0[0] != 'ok' or r1[0] != 'ok':
            bad.append((seed, r0, r1))
            continue
        keys = (set(s0.dm) | set(s1.dm)) - set(range(DM0, DM0 + 0x20))
        diff = [k for k in keys if s0.rd(k) != s1.rd(k)]
        regs = [n for n in range(0x50) if s0.u[n] != s1.u[n]]
        if diff or regs or s0.u[0x70 if False else 0] is None:
            bad.append((seed, [hex(k) for k in diff[:4]], [hex(n) for n in regs]))
        sums = [s1.dm[DM0 + 4 + k] for k in range(len(POINTS) + 1)], r0[1], r1[1]
    print(('  ok   ' if not bad else '  FAIL ') + f'ssim, 4 seeds: with stamps, every memory word and register as without '
          f'(sim instr/section {sums[0][1:] if sums else None}; total {sums[1] if sums else None} -> {sums[2] if sums else None})')
    for b in bad[:3]:
        print('        ', b)
    return not bad


def read():
    import usb_read as ur
    r = ur.Reader()
    n = len(POINTS) + 1
    def snap():
        return r.read(DM0 + 4, n), time.time()
    (a, t0) = snap()
    time.sleep(3)
    (b, t1) = snap()
    d = [(y - x) & 0xFFFFFFFF for x, y in zip(a, b)]
    calls = (t1 - t0) * 48000 / 16                  # one call a 16-sample block
    tot = sum(d[1:])
    for k in range(1, n):
        print(f'{NAMES[k]:<40} {d[k] / calls:8.0f} cyc/call  {100 * d[k] / tot:5.1f}%')
    print(f'{"all sections (incl. ~20/stamp)":<40} {tot / calls:8.0f} cyc/call (calls estimated from time)')


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read()
    base = os.path.abspath(a[0])
    out, ok = build(base)
    if '--check' in a:
        ok &= check(base, out)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
