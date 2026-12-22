#!/usr/bin/env python3
"""tankwr_patch.py - the reverb tank (primitive 0x43f, process routine 0x8e721) writes its delay lines in order.

Stock: after the 8x8 mixing, each sample's 8 results go to the 8 delay lines at once, DM(I3,M3) with M3 = 0x2600:
64 writes a call, each 0x2600 words (38 KB) from the last, so each opens a new DDR2 row (~40 cycles, measured with
dsp_cmd.py stride). Here the mixing loop puts its results in the tank's own scratch (0x9b576, the 64 words it has
just read them from: line j, sample s at j*8 + s, a slot already consumed), and a write-out then writes each line's
8 samples in order: the same values to the same addresses, so the delay lines, the outputs and the routine's state
are bit for bit the stock ones (checked in ssim: --check). What differs after a call: the scratch (left holding the
results instead of the inputs; nothing reads it before writing it) and scratch registers R0, I12, M12, B12 (L12 = 0).

Edits, in place: 0x8e789 (M3 = 0x2600) -> JUMP to a stub that sets B12/L12/M12 and returns to 0x8e78c (the jump's
delay slots are the stock 0x8e78a/b); the 8 writes in the loop (0x8e79d..0x8e7a4) -> PM(I12,M12) / PM(I12,9);
0x8e7a6 RTS (DB, LR) -> JUMP to the write-out (DB) (the stock delay slots store I3). New code: Block 3, after the
last code record there.

usage: python tools/tankwr_patch.py IMAGE.hxf [--check]   -> build/<image>_TankWr.hxf
"""
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]
import patch_amp as pa, l6ia, sasm          # noqa: E402
import fxgate_patch as fg                   # noqa: E402
import dsp_opt_apply as doa                 # noqa: E402

ENTRY = 0x8e721
SCR = 0x9b576
STOCK = {0x8e789: 'M3 = 0x2600', 0x8e79d: 'F0 = F0 + F1, F1 = F0 - F1, DM(I3,M3) = R8',
         0x8e7a1: 'DM(I3,M3) = R12', 0x8e7a6: 'RTS (DB, LR)'}

LOOP_WRITES = [  # (address, new instruction)
    (0x8e79d, 'F0 = F0 + F1, F1 = F0 - F1, PM(I12, M12) = R8;'),
    (0x8e79e, 'F2 = F2 + F3, F3 = F2 - F3, PM(I12, M12) = R9;'),
    (0x8e79f, 'F4 = F4 + F5, F5 = F4 - F5, PM(I12, M12) = R10;'),
    (0x8e7a0, 'F6 = F6 + F7, F7 = F6 - F7, PM(I12, M12) = R11;'),
    (0x8e7a1, 'PM(I12, M12) = R12;'),
    (0x8e7a2, 'PM(I12, M12) = R13;'),
    (0x8e7a3, 'PM(I12, M12) = R14;'),
    (0x8e7a4, 'PM(I12, 9) = R15;'),
]


def source(pm):
    return f""".section pm {pm:#x}
TW_STUB:
    B12 = {SCR:#x};
    JUMP 0x8e78c (DB);
    L12 = 0x40;
    M12 = 8;
TW_OUT:                                  // I3 = p0 + 8 (circular); line j's samples at scratch j*8 .. j*8 + 7
    MODIFY(I3, -8);
    M3 = 0x25F8;
    I12 = {SCR:#x};
    M12 = 1;
    LCNTR = 8, DO tw_line UNTIL LCE;
    R0 = PM(I12, M12);
    LCNTR = 7, DO tw_s UNTIL LCE;
tw_s:
    DM(I3, M2) = R0, R0 = PM(I12, M12);
    DM(I3, M2) = R0;
tw_line:
    MODIFY(I3, M3);
    MODIFY(I3, 8);
    M3 = 0x2600;
    L12 = 0;
    RTS (LR);
"""


def one(src, name='x'):
    secs, syms = sasm.assemble(src, name)
    return [s for s in secs if s.kind == 'pm'][0].words, syms


def code_room(e2):
    """First even 48-bit address after every code record in Block 3's Click room."""
    end = fg.CLICK_CODE48
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag == 5 and fg.CLICK_CODE48 <= addr < fg.B3_END48:
            end = max(end, addr + cnt)
    return end + (end & 1)


def patch(arc):
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    pm = code_room(e2)
    words, syms = one(source(pm), 'tankwr')
    if pm + len(words) > fg.B3_END48:
        raise SystemExit(f'tankwr_patch: {len(words)} instructions at {pm:#x} run past Block 3 ({fg.B3_END48:#x})')
    edits = {a: one(f'.section pm {a:#x}\n    {t}\n')[0][0] for a, t in LOOP_WRITES}
    edits[0x8e789] = one(f'.section pm {0x8e789:#x}\n    JUMP {syms["TW_STUB"]:#x} (DB);\n')[0][0]
    edits[0x8e7a6] = one(f'.section pm {0x8e7a6:#x}\n    JUMP {syms["TW_OUT"]:#x} (DB);\n')[0][0]
    _, own = doa.owners(e2)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    for a, v in edits.items():
        doa.set_pm(w, own, a, v)
    e2b = struct.pack('<%dI' % len(w), *w)
    e2n = pa.inject_sharc_ldr_blocks(e2b, pa.pack_init_l48(pm, words))
    new_arc, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    return new_arc, pm, words, edits, syms


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    base = os.path.abspath(a[0])
    arc, _ = pa.load_l6ia_from_any(base)
    import dsp_opt_port as dop
    img = dop.Image(base)
    import visa_dis as vd
    for addr, txt in STOCK.items():
        got = vd.disasm_pm({addr: img.code[addr]}, addr, addr + 1)[0].text.replace(' ', '')
        if got != txt.replace(' ', ''):
            raise SystemExit(f'tankwr_patch: {addr:#x} holds "{got}", not the stock "{txt}"')
    new, pm, words, edits, syms = patch(arc)
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_TankWr.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}_TankWr.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    ok = 'ALL OK' in r.stdout
    print(f'tankwr: {len(words)} instructions at {pm:#x}; {len(edits)} instructions edited in place')
    print(('  ok   ' if ok else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    if '--check' in a:
        ok &= check(base, out)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


def check(base, out):
    """ssim: stock and patched tank from the same states; every memory word but the scratch, and I3/M3 the same."""
    import dsp_opt_prove as P
    import dsp_opt_port as dop
    f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
    i0, i1 = dop.Image(base), dop.Image(out)
    bad, runs, writes = [], 0, 0
    for seed in range(6):
        for pos in (0x1234, 0x2600 - 3, 0x13000 - 5, 0x13000 - 1, 0):   # write positions, wraps within a line too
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
                bad.append((seed, pos, r0[0], r1[0], str(r1[1])[:60]))
                continue
            keys = (set(s0.dm) | set(s1.dm)) - set(range(SCR, SCR + 0x40))
            diff = [k for k in keys if s0.rd(k) != s1.rd(k)]
            regs = [n for n in (0x13, 0x23, 0x17, 0x47, 0x37, 0x25, 0x26, 0x27, 0x2D, 0x2E, 0x2F) if s0.u[n] != s1.u[n]]
            writes += len([k for k in s0.written if 0x400000 <= k < 0x413000])
            if diff or regs:
                bad.append((seed, pos, [hex(k) for k in diff[:4]], [hex(n) for n in regs]))
    print(('  ok   ' if not bad else '  FAIL ') + f'ssim, {runs} runs (6 seeds x 5 write positions): every memory word '
          f'but the scratch, and I3, M3, I7/B7/L7, M5-M7, M13-M15, as stock ({writes} delay-line writes compared)')
    for b in bad[:4]:
        print('        ', b)
    return not bad


if __name__ == '__main__':
    main()
