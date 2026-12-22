#!/usr/bin/env python3
"""secclk_patch.py - a MEASURING image: EMUCLK stamps at section boundaries inside DSP routines, summed per section in
DSP memory, read over USB. The general form of tankclk_patch.py: several routines, and a count per section.

At each point P (outside hardware loops, not PC-relative, not a loop's last instruction) the instruction becomes JUMP
to a trampoline: save I4, I4 = the section's slot, CALL SC_STAMP, restore I4, the stock instruction, JUMP P + 1. The
end point is the routine's RTS (DB, LR) (or a patch's JUMP X (DB) there): it becomes JUMP (DB) to a trampoline that stamps and returns (or JUMPs to X).
SC_STAMP: slot = {sum, count}: sum += EMUCLK - last; count += 1; last = EMUCLK (status, R0, R1 kept). A routine's first
section is the time since the previous stamp of any routine: ignore it. Stamps cost ~20 cycles each.

usage: python tools/secclk_patch.py IMAGE.hxf ROUTINES [--check]   ROUTINES: comma list of names in SETS (diff,split,tank)
       python tools/secclk_patch.py --read ROUTINES                 cycles per call of each section
"""
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

# name: (entry, [(point, section name) ...], end RTS (DB, LR), ssim hints {DM(k,I0): value})
SETS = {
    'diff': (0x8e502, [(0x8e502, 'setup + min'), (0x8e525, 'input copy + line loop'), (0x8e542, 'tail')], 0x8e54a,
             {6: 0x400000, 7: 4, 1: 0x123, 2: 0x345, 3: 0x567, 4: 0x789, 0: 0x3f000000}),
    # inside each line: 0x8e52c (line start) gets the input copy once and lines 2..n's write loops; 0x8e542 the last
    # line's write loop (0x8e540 is in the loop's last three: no stamp)
    'diffw': (0x8e502, [(0x8e502, 'setup'), (0x8e525, 'copy | writes'), (0x8e52c, 'line setup + 8 reads'),
                        (0x8e537, 'read tail'), (0x8e53a, 'writes (last line)'), (0x8e542, 'tail')], 0x8e54a,
              {6: 0x400000, 7: 5, 1: 0x123, 2: 0x345, 3: 0x567, 4: 0x789, 5: 0x9ab, 0: 0x3f000000}),
    'split': (0x8e5d7, [(0x8e5d7, 'ring setup'), (0x8e5f4, 'min + setup'), (0x8e601, 'input copy'),
                        (0x8e60d, '8 taps x 8 reads'), (0x8e627, 'tail')], 0x8e62a,
              {9: 0x1000, 0xa: 0, 8: 0x3f000000, **{k: 0x100 + 0x80 * k for k in range(8)}}),
    'tank': (0x8e721, [(0x8e721, 'input copy'), (0x8e738, 'setup'), (0x8e751, 'per-line loop'),
                       (0x8e774, 'output loop'), (0x8e782, 'pointers'), (0x8e788, 'mixing + delay writes')], 0x8e7a6,
             {7: 0x400000, 8: 0x401234, 9: 0x100}),
}
DM0 = int(os.environ.get('SC_DM', '0xC7C00'), 0)          # SV 0..2, LAST 3, slots {sum, count} from 4
NDM = 0x40


def layout(names):
    slots, k = [], 0
    for n in names:
        e, pts, end, _ = SETS[n]
        slots.append([(p, nm, DM0 + 4 + 2 * (k + j)) for j, (p, nm) in enumerate(pts)] +
                     [(end, 'END', DM0 + 4 + 2 * (k + len(pts)))])
        k += len(pts) + 1
    if DM0 + 4 + 2 * k > DM0 + NDM:
        raise SystemExit('secclk_patch: too many sections')
    return slots


def source(pm, names, text):
    s = [f'.section pm {pm:#x}', 'SC_STAMP:', '    PUSH STS;', f'    DM({DM0:#x}) = R0;', f'    DM({DM0 + 1:#x}) = R1;',
         '    R0 = EMUCLK;', f'    R1 = DM({DM0 + 3:#x});', f'    DM({DM0 + 3:#x}) = R0;', '    R0 = R0 - R1;',
         '    R1 = DM(0, I4);', '    R1 = R1 + R0;', '    DM(0, I4) = R1;', '    R1 = DM(1, I4);', '    R1 = R1 + 1;',
         '    DM(1, I4) = R1;', f'    R0 = DM({DM0:#x});', f'    R1 = DM({DM0 + 1:#x});', '    POP STS;', '    RTS;']
    for r, sl in enumerate(layout(names)):
        for j, (p, nm, slot) in enumerate(sl):
            s += [f'SC_{r}_{j}:', f'    DM({DM0 + 2:#x}) = I4;', f'    I4 = {slot:#x};', '    CALL SC_STAMP;',
                  f'    I4 = DM({DM0 + 2:#x});']
            s += ([f'    JUMP {text[p].split()[1]};'] if text[p].startswith('JUMP') else ['    RTS (LR);']) if nm == 'END' else [f'    {text[p]};', f'    JUMP {p + 1:#x};']
    return '\n'.join(s) + '\n'


def build(base, names):
    import patch_amp as pa, l6ia, sasm, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw
    arc, _ = pa.load_l6ia_from_any(base)
    img = dop.Image(base)
    sl = layout(names)
    text = {p: vd.disasm_pm({p: img.code[p]}, p, p + 1)[0].text for x in sl for p, _, _ in x}
    ends = set()
    for i in vd.disasm_pm(img.code, 0x8e400, 0x8e800):
        if ' DO ' in i.text or i.text.startswith('DO '):
            ends.add(int(i.text.split(' DO ')[-1].split()[0], 0) if ' DO ' in i.text else 0)
    for x in sl:
        for p, nm, _ in x:
            t = text[p]
            if nm == 'END':
                if t.replace(' ', '') != 'RTS(DB,LR)' and not (t.startswith('JUMP 0x') and t.endswith('(DB)')):
                    raise SystemExit(f'secclk_patch: {p:#x} is "{t}", not RTS (DB, LR)')
            elif any(y in t for y in ('PC,', 'DO ', 'JUMP', 'CALL', 'RTS', '(DB)')) or p in ends:
                raise SystemExit(f'secclk_patch: {p:#x} "{t}" can\'t move')
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag != 5 and addr < DM0 + NDM and DM0 < addr + cnt:
            raise SystemExit(f'secclk_patch: loader record {i} writes into {DM0:#x}')
    pm = tw.code_room(e2)
    secs, syms = sasm.assemble(source(pm, names, text), 'secclk')
    words = [x for x in secs if x.kind == 'pm'][0].words
    if pm + len(words) > fg.B3_END48:
        raise SystemExit(f'secclk_patch: {len(words)} instructions at {pm:#x} run past Block 3')
    edits = {}
    for r, x in enumerate(sl):
        for j, (p, nm, _) in enumerate(x):
            edits[p] = tw.one(f'.section pm {p:#x}\n    JUMP {syms[f"SC_{r}_{j}"]:#x}{" (DB)" if nm == "END" else ""};\n')[0][0]
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, v in edits.items():
        doa.set_pm(w, own, a, v)
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w),
                                     pa.pack_init_l48(pm, words) + pa.pack_init_l32(DM0, [0] * NDM))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + '_SecClk'
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    print(f'secclk: {len(words)} instructions at {pm:#x}, data at {DM0:#x}; {len(edits)} points ({",".join(names)})')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, 'ALL OK' in r.stdout


def check(base, out, names):
    """ssim: each routine with and without stamps, same states: every memory word but the stamp data, same registers;
    prints the instructions per section."""
    import dsp_opt_prove as P, dsp_opt_port as dop
    i0, i1 = dop.Image(base), dop.Image(out)
    ok = True
    for r, x in zip(names, layout(names)):
        entry, pts, _, hints = SETS[r]
        bad, secs = [], None
        for seed in range(4):
            s0, s1 = P.make_sim(i0, {}, seed, entry, hints), P.make_sim(i1, {}, seed, entry, hints)
            for s in (s0, s1):
                for a in range(DM0, DM0 + NDM):
                    s.dm[a] = 0
            r0, r1 = P.run(s0, entry, 400000), P.run(s1, entry, 400000)
            if r0[0] != 'ok' or r1[0] != 'ok':
                bad.append((seed, r0[0], r1[0], r1[1] if r1[0] != 'ok' else ''))
                continue
            keys = (set(s0.dm) | set(s1.dm)) - set(range(DM0, DM0 + NDM))
            diff = [k for k in keys if s0.rd(k) != s1.rd(k)]
            regs = [n for n in range(0x50) if s0.u[n] != s1.u[n]]
            if diff or regs:
                bad.append((seed, [hex(k) for k in diff[:4]], [hex(n) for n in regs]))
            secs = ([s1.dm[slot] for _, _, slot in x][1:], r0[1], r1[1])
        print(('  ok   ' if not bad else '  FAIL ') + f'{r}: ssim, 4 seeds, every word and register as without stamps '
              f'(stamp instr per section {secs[0] if secs else None}; routine {secs[1] if secs else None} instr)')
        for b in bad[:3]:
            print('        ', b)
        ok &= not bad
    return ok


def read(names):
    import usb_read as ur
    rd = ur.Reader()
    sl = layout(names)
    n = sum(len(x) for x in sl)
    a = rd.read(DM0 + 4, 2 * n)
    time.sleep(3)
    b = rd.read(DM0 + 4, 2 * n)
    d = [(y - x) & 0xFFFFFFFF for x, y in zip(a, b)]
    k = 0
    for r, x in zip(names, sl):
        calls = d[2 * (k + len(x) - 1) + 1] or 1
        print(f'== {r} ({SETS[r][0]:#x}): {calls / 3:.0f} calls/s')
        tot = 0
        for j, (p, nm, _) in enumerate(x):
            if j == 0:
                continue
            c = d[2 * (k + j)] / calls
            tot += c
            print(f'   {x[j - 1][1]:<28} {c:8.0f} cyc/call')
        print(f'   {"all (incl. ~20/stamp)":<28} {tot:8.0f} cyc/call')
        k += len(x)


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read(a[1].split(','))
    base, names = os.path.abspath(a[0]), a[1].split(',')
    out, ok = build(base, names)
    if '--check' in a:
        ok &= check(base, out, names)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
