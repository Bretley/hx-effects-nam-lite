#!/usr/bin/env python3
"""borrow_patch.py - the owner / borrower guard for the Poly / Feedbacker space (docs/borrow-design.md), with test data.

Input: an image with the owner counters (tools/ownercnt_patch.py: D+0 Poly count, D+1 Feedbacker count, D = 0xE7400).
Adds:
  1. create hook (VISA 0x176BD4, R8 = primitive id): an owner (0x9c4e Poly, 0x9c78 Feedbacker) being created sets
     PEND = 3000 (frames: one second), so the space counts as owned before the owner's first frame.
  2. claim routine (ISA, Block 2 room at CODE48), run ahead of a host primitive's process (default 0x89, a system
     primitive in every preset, once a frame):
       a counter moved since the last call  -> owner alive: PEND = 0, STATE = 0, PROG = 0, QUIET = 0
       PEND > 0                             -> PEND - 1, owned as above
       otherwise QUIET + 1; once QUIET >= 4 and STATE == 0: fill 256 words of the test piece (0xC0000..0xC07FF) with
       markers (0x00800000 | address), PROG + 256; after 2048, STATE = 1 and CLAIMS + 1.
     The test data stands in for a real borrower's copy-in. A real borrower reads STATE: 1 = its copy is in the space.

Data (normal words, G = 0xE7410): PEND, LASTP, LASTF, QUIET, STATE, PROG, CLAIMS, then saves.
usage: python tools/borrow_patch.py IMAGE_OwnerCnt.hxf [--check]   -> build/<image>_Borrow.hxf
       python tools/borrow_patch.py --read                           (over USB: the guard words and the piece)
"""
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

D = 0xE7400                                     # ownercnt's counters
CNTP, CNTF = D, D + 1
G = int(os.environ.get('BR_DATA', '0xE7410'), 0)
PEND, LASTP, LASTF, QUIET, STATE, PROG, CLAIMS = range(G, G + 7)
SV = G + 8                                      # R0 R1 R2 R3 I0 L0
PIECE, PIECE_N, STEP = 0xC0000, 2048, 256
OWNERS = (0x9C4E, 0x9C78)
CODE48 = int(os.environ.get('BR_CODE48', '0xC4CCC'), 0)     # Block 2 room (normal 0xC7332..), as tankdma_patch
ROOM_END = 0xC7660
HOST = int(os.environ.get('BR_HOST', '0x8da25'), 0)         # 0x89's process entry
HOST_FIRST = os.environ.get('BR_HOST_FIRST', 'R15 = 0x10')
CSTUB = int(os.environ.get('BR_CSTUB', '0x1CD100'), 0)      # create-hook VISA stub (ownercnt's stubs end below it)


def create_src():
    return [f'DM({SV:#x}) = R0', f'R0 = {OWNERS[0]:#x}', 'COMP(R8, R0)', 'IF EQ JUMP @set',
            f'R0 = {OWNERS[1]:#x}', 'COMP(R8, R0)', 'IF EQ JUMP @set', 'JUMP @done',
            '@set R0 = 0xbb8', f'DM({PEND:#x}) = R0',
            f'@done R0 = DM({SV:#x})', 'MODIFY(I7,-2)', 'JUMP 0x176bd7']


def create_parcels():
    """VISA parcels of create_src() at CSTUB: two passes, since VISA instructions are 1 to 3 parcels long."""
    import ddrmove_patch as dm
    src = create_src()
    body = [t.split(' ', 1)[1] if t.startswith('@') else t for t in src]
    lab = {t.split()[0]: CSTUB for t in src if t.startswith('@')}
    for _ in range(3):
        at, a = [], CSTUB
        for t in body:
            for k, v in lab.items():
                t = t.replace(k, f'{v:#x}')
            at.append(a)
            a += len(dm.as_visa(t, a))
        new = {t.split()[0]: at[i] for i, t in enumerate(src) if t.startswith('@')}
        if new == lab:
            break
        lab = new
    out = []
    for t, a in zip(body, at):
        for k, v in lab.items():
            t = t.replace(k, f'{v:#x}')
        p = dm.as_visa(t, a)
        if a != CSTUB + len(out):
            raise SystemExit('borrow_patch: create stub layout did not settle')
        out += p
    return out


def claim_src(back):
    s = f"""
br_claim:
    DM({SV:#x}) = R0;
    DM({SV + 1:#x}) = R1;
    DM({SV + 2:#x}) = R2;
    DM({SV + 3:#x}) = R3;
    DM({SV + 4:#x}) = I0;
    DM({SV + 5:#x}) = L0;
    R0 = DM({CNTP:#x});
    R1 = DM({LASTP:#x});
    COMP(R0, R1);
    IF NE JUMP br_alive;
    R0 = DM({CNTF:#x});
    R1 = DM({LASTF:#x});
    COMP(R0, R1);
    IF NE JUMP br_alive;
    R0 = DM({PEND:#x});
    R0 = PASS R0;
    IF EQ JUMP br_quiet;
    R0 = R0 - 1;
    DM({PEND:#x}) = R0;
    JUMP br_owned;
br_alive:
    R0 = DM({CNTP:#x});
    DM({LASTP:#x}) = R0;
    R0 = DM({CNTF:#x});
    DM({LASTF:#x}) = R0;
    R0 = 0;
    DM({PEND:#x}) = R0;
br_owned:
    R0 = 0;
    DM({STATE:#x}) = R0;
    DM({PROG:#x}) = R0;
    DM({QUIET:#x}) = R0;
    JUMP br_out;
br_quiet:
    R0 = DM({QUIET:#x});
    R0 = R0 + 1;
    DM({QUIET:#x}) = R0;
    R1 = 4;
    COMP(R0, R1);
    IF LT JUMP br_out;
    R0 = DM({STATE:#x});
    R0 = PASS R0;
    IF NE JUMP br_out;
    R0 = DM({PROG:#x});
    R1 = {PIECE:#x};
    R0 = R0 + R1;
    I0 = R0;
    L0 = 0;
    R2 = {STEP:#x};
    R3 = 0x800000;
br_fill:
    R0 = I0;
    R0 = R0 OR R3;
    DM(I0, 1) = R0;
    R2 = R2 - 1;
    IF NE JUMP br_fill;
    R0 = DM({PROG:#x});
    R1 = {STEP:#x};
    R0 = R0 + R1;
    DM({PROG:#x}) = R0;
    R1 = {PIECE_N:#x};
    COMP(R0, R1);
    IF LT JUMP br_out;
    R0 = 1;
    DM({STATE:#x}) = R0;
    R0 = DM({CLAIMS:#x});
    R0 = R0 + 1;
    DM({CLAIMS:#x}) = R0;
br_out:
    R0 = DM({SV:#x});
    R1 = DM({SV + 1:#x});
    R2 = DM({SV + 2:#x});
    R3 = DM({SV + 3:#x});
    I0 = DM({SV + 4:#x});
    L0 = DM({SV + 5:#x});
    {HOST_FIRST};
    JUMP {back:#x};
"""
    return f'.section pm {CODE48:#x}\n' + s


def build(base):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_apply as doa, dsp_opt_port as dop, visa_dis as vd
    import tankwr_patch as tw, sasm
    import loadhook_patch as lh
    img = dop.Image(base)
    got = vd.disasm_pm({HOST: img.code[HOST]}, HOST, HOST + 1)[0].text.replace(' ', '')
    if got != HOST_FIRST.replace(' ', ''):
        raise SystemExit(f'borrow_patch: host {HOST:#x} holds "{got}", not "{HOST_FIRST}"')
    if 'CJUMP' not in vd.disasm_pm({0x8EA2F: img.code[0x8EA2F]}, 0x8EA2F, 0x8EA30)[0].text or \
            vd.disasm_pm({0x8EA2F: img.code[0x8EA2F]}, 0x8EA2F, 0x8EA30)[0].text.replace(' ', '') == 'CJUMP0x17a2ff(DB)':
        raise SystemExit('borrow_patch: the input has no owner counters (run tools/ownercnt_patch.py first)')
    # 1. the create hook, through loadhook_patch's site code (its ring data is not used: SHARE)
    lh.SITE, lh.TAIL, lh.PRE, lh.STUB, lh.SHARE = 0x176BD4, ['MODIFY(I7,-2)', 'JUMP 0x176bd7'], [], CSTUB, True
    lh.stub_src, lh.stub_parcels = create_src, create_parcels
    os.environ['LH_NAME'] = '_BrCreate'
    mid, ok1 = lh.build(base)
    # 2. the claim routine and its host hook
    secs, syms = sasm.assemble(claim_src(HOST + 1), 'borrow')
    words = [x for x in secs if x.kind == 'pm'][0].words
    n_lo, n_hi = 0xC0000 + (CODE48 - 0xC0000) * 3 // 2, 0xC0000 + (CODE48 + len(words) + 1 - 0xC0000) * 3 // 2
    if n_hi > ROOM_END:
        raise SystemExit(f'borrow_patch: {len(words)} instructions overrun the room ({n_hi:#x} > {ROOM_END:#x})')
    arc, _ = pa.load_l6ia_from_any(mid)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in fg.ldr_records(e2):
        lo, hi = (0xC0000 + (addr - 0xC0000) * 3 // 2, 0xC0000 + (addr + cnt - 0xC0000) * 3 // 2) if tag == 5 \
            else (addr, addr + cnt)
        if 0xC0000 <= lo < 0xC8000 and lo < n_hi and n_lo < hi:
            raise SystemExit(f'borrow_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets our room')
        if tag not in (5, 2, 3, 10) and lo < SV + 6 and G < hi:
            raise SystemExit(f'borrow_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets the data')
    e2n = pa.inject_sharc_ldr_blocks(e2, pa.pack_init_l48(CODE48, words) + pa.pack_init_l32(G, [0] * 14))
    _, own = doa.owners(e2n)
    w = list(struct.unpack('<%dI' % (len(e2n) // 4), e2n))
    doa.set_pm(w, own, HOST, tw.one(f'.section pm {HOST:#x}\n    JUMP {syms["BR_CLAIM"]:#x};\n')[0][0])
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(struct.pack('<%dI' % len(w), *w))})
    stem = os.path.splitext(os.path.basename(base))[0] + '_Borrow'
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    back = dop.Image(out)
    t = vd.disasm_pm({HOST: back.code[HOST]}, HOST, HOST + 1)[0].text.replace(' ', '')
    ok = t == f'JUMP{syms["BR_CLAIM"]:#x}' and all(back.code.get(CODE48 + k) == v for k, v in enumerate(words))
    print(f'borrow: claim {len(words)} instructions at {CODE48:#x} (normal {n_lo:#x}..{n_hi:#x}), host {HOST:#x}, '
          f'create stub {CSTUB:#x}, data {G:#x}')
    print(('  ok   ' if ok else '  FAIL ') + 'read back: host jump and claim code as built')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, ok and ok1 and 'ALL OK' in r.stdout


def check():
    """ssim: the claim routine through a scripted run of frames; registers as they were (status aside); the create
    stub as ISA with each owner id and one other."""
    import sasm, dsp_opt_prove as P
    END = 0x8F100
    secs, syms = sasm.assemble(claim_src(END) + f'.section pm {END:#x}\n    NOP;\n', 'borrow')
    pm = {sec.addr + i: w for sec in secs if sec.kind == 'pm' for i, w in enumerate(sec.words)}
    dm = {a: 0 for a in range(G, SV + 6)}
    dm.update({CNTP: 0, CNTF: 0})
    ok = True

    def frame(note, want):
        nonlocal ok
        s = P.FSim(0)
        s.pm, s.dm = pm, dm
        for r in range(16):
            s.u[r] = 0x2000 + r
        before = list(s.u)
        s.pc, steps = syms['BR_CLAIM'], 0
        while s.pc != END and steps < 3000:
            s.step(); steps += 1
        regs = [hex(r) for r in range(0x40) if s.u[r] != before[r] and not (r == 15 and s.u[15] == 0x10)]
        got = {k: dm[v] for k, v in (('STATE', STATE), ('PROG', PROG), ('QUIET', QUIET), ('PEND', PEND))}
        good = s.pc == END and not regs and all(got[k] == v for k, v in want.items())
        ok &= good
        if not good or note:
            print(('  ok   ' if good else '  FAIL ') + f'{note}: {steps} steps, {got}, registers changed {regs}')
    frame('owner running', {'STATE': 0, 'PROG': 0})
    dm[CNTP] += 1
    frame('Poly counter moved', {'STATE': 0, 'QUIET': 0})
    for k in range(3):
        frame('', {'QUIET': k + 1, 'PROG': 0})
    for k in range(8):
        frame('' if k < 7 else 'eighth fill frame', {'PROG': STEP * (k + 1), 'STATE': 1 if k == 7 else 0})
    good = all(dm.get(a) == (0x800000 | a) for a in range(PIECE, PIECE + PIECE_N))
    ok &= good
    print(('  ok   ' if good else '  FAIL ') + f'piece {PIECE:#x}+{PIECE_N} holds the markers')
    frame('claimed, quiet', {'STATE': 1, 'PROG': 2048})
    dm[PEND] = 2
    frame('owner created (PEND)', {'STATE': 0, 'PROG': 0, 'PEND': 1})
    frame('', {'STATE': 0, 'PEND': 0})
    dm[CNTF] += 5
    frame('Feedbacker counter moved', {'STATE': 0, 'QUIET': 0, 'PEND': 0})
    # the create stub's decision, as ISA
    for rid, want in ((0x9C4E, 3000), (0x9C78, 3000), (0x2338, 0)):
        src = [t.replace('@set ', 'c_set: ').replace('@done ', 'c_done: ').replace('@set', 'c_set')
               .replace('@done', 'c_done') for t in create_src()]
        src = [t for t in src if not t.startswith('MODIFY')]
        src[-1] = f'JUMP {END:#x}'
        secs2, _ = sasm.assemble(f'.section pm 0x8F000\n' + ''.join(f'    {t};\n' for t in src) +
                                 f'.section pm {END:#x}\n    NOP;\n', 'brc')
        s = P.FSim(0)
        s.pm = {sec.addr + i: w for sec in secs2 if sec.kind == 'pm' for i, w in enumerate(sec.words)}
        s.dm = {PEND: 0, SV: 0}
        for r in range(16):
            s.u[r] = 0x3000 + r
        s.u[8] = rid
        before = list(s.u)
        s.pc, steps = 0x8F000, 0
        while s.pc != END and steps < 50:
            s.step(); steps += 1
        regs = [hex(r) for r in range(0x40) if s.u[r] != before[r]]
        good = s.pc == END and s.dm[PEND] == want and not regs
        ok &= good
        print(('  ok   ' if good else '  FAIL ') + f'create stub, id {rid:#x}: PEND {s.dm[PEND]}, registers changed {regs}')
    return ok


def read():
    import hotpatch as hp
    d = hp.Dsp(); c = d.read(D, 2); g = d.read(G, 7)
    piece = []
    for a in range(PIECE, PIECE + PIECE_N, 512):
        piece += d.read(a, 512)
    d.u.close()
    mk = sum(1 for i, v in enumerate(piece) if v == (0x800000 | (PIECE + i)))
    names = ['PEND', 'LASTP', 'LASTF', 'QUIET', 'STATE', 'PROG', 'CLAIMS']
    print(f'counts Poly {c[0]} Feedbacker {c[1]}  ' + ' '.join(f'{n} {v}' for n, v in zip(names, g)) +
          f'  piece markers {mk}/{PIECE_N}')
    return dict(zip(names, g), markers=mk)


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read()
    out, ok = build(os.path.abspath(a[0]))
    if '--check' in a:
        ok &= check()
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
