#!/usr/bin/env python3
"""A/B drawing: in a column holding a block on path A and one on path B, the signal-flow screen draws the block the
cursor is on (A's when A is selected, else B's as before). Goes with tools/cursorab_patch.py.

0x280b6b98(model, flow, column) answers "is path B occupied in this column" ([model + 0x42 + flow * 18 + column]); its
ten callers are all screen code, and they draw B when it says yes. It now says no when the column's A is occupied too
([model + 0x39 + ...]) and the selection ([0x2816fd78], read directly: no lock) is that column's A (flow * 22 +
column + 1). Its first instruction becomes a b.w to the new version, which does the stock reads itself.

usage: .venv/bin/python tools/drawab_patch.py BASE.hxf   (BASE: the A/B cursor image)
Writes build/<base>_DrawAB.hxf and checks it: only Entry 0 differs, only at the helper's first instruction, plus the
appended segment; the new helper is run in an ARM emulator (unicorn) on the named cases and on every column x
occupancy x selection, where it must give the stock answer except "both occupied, A selected"; every archive
checksum holds.
"""
import hashlib
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import capstone  # noqa: E402
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
from amps_group import add_segment  # noqa: E402
from blocks10_patch import b_w  # noqa: E402
from thumb1 import Asm, bl_bytes  # noqa: E402

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
SEG_VA = 0x2904E000            # after the A/B cursor's 0x2904D000
SUFFIX = '_DrawAB'
MAGIC = 0x42415744             # 'DWAB'
HELPER = 0x280B6B98
HELPER_STOCK = bytes.fromhex('01eb c1 01'.replace(' ', ''))
SEL = 0x2816FD78               # the selection value (0x2816ed9c + 0xfdc, the literal at 0x280cf1c8)


def segment():
    a = Asm(SEG_VA)
    a.word('magic', MAGIC)
    a.label('hook')                        # r0 = model, r1 = flow, r2 = column -> r0 = draw B (1) or not (0)
    a.push(4, 5, 'lr')
    a.movs_i(3, 18)
    a.muls(3, 1)
    a.adds_r(3, 3, 0)
    a.adds_r(3, 3, 2)                      # r3 = model + 18 * flow + column
    a.movs_i(4, 0x42)
    a.adds_r(4, 4, 3)
    a.ldrb(4, 4, 0)                        # B occupied?
    a.cmp_i(4, 0)
    a.bcc('eq', 'no')
    a.movs_i(4, 0x39)
    a.adds_r(4, 4, 3)
    a.ldrb(4, 4, 0)                        # A occupied?
    a.cmp_i(4, 0)
    a.bcc('eq', 'yes')
    a.movs_i(4, 22)
    a.muls(4, 1)
    a.adds_r(4, 4, 2)
    a.adds_i(4, 1)                         # A's selection value: 22 * flow + column + 1
    a.ldr_lit(5, 'sel')
    a.ldr(5, 5, 0)
    a.cmp_r(4, 5)
    a.bcc('eq', 'no')                      # A selected: draw A
    a.label('yes')
    a.movs_i(0, 1)
    a.pop(4, 5, 'pc')
    a.label('no')
    a.movs_i(0, 0)
    a.pop(4, 5, 'pc')
    a.align4()
    a.word('sel', SEL)
    return a.bytes(), dict(a.labels)


def changes():
    seg, lab = segment()
    return [(HELPER, HELPER_STOCK, b_w(HELPER, lab['hook']), 'is-B-occupied helper -> the A/B drawing version')], seg, lab


def patch_e0(e0):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)
    if any(s[3] <= SEG_VA < s[3] + s[2] for s in segs):
        sys.exit(f'drawab_patch: {SEG_VA:#x} is already used by a segment')
    ch, seg, lab = changes()
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(segs, va, len(old))
        if bytes(e0[o:o + len(old)]) != old:
            sys.exit(f'drawab_patch: unexpected bytes at {va:#x} ({what}): {bytes(e0[o:o + len(old)]).hex()}')
        e0[o:o + len(new)] = new
    lit = pa._e0_vaddr_to_foff(segs, 0x280CF1C8, 4)
    if struct.unpack_from('<I', e0, lit)[0] + 0xFDC != SEL:
        sys.exit('drawab_patch: the selection global is not where expected')
    return add_segment(bytes(e0), SEG_VA, seg), ch, seg, lab


# ---- checks --------------------------------------------------------------------------------------------------------

def emulate(seg, lab):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R5,
                                   UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP)
    MODEL, STACK, H = 0x100000, 0x80000, SEG_VA + 0x8000

    def run(flow, col, occ, sel):
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(SEG_VA, 0x10000)
        mu.mem_write(SEG_VA, seg)
        mu.mem_map(0, 0x200000)
        mu.mem_map(SEL & ~0xFFF, 0x1000)
        mu.mem_write(SEL, struct.pack('<I', sel))
        mem = bytearray(0x100)
        for p in occ:
            mem[0x39 + 18 * flow + p] = 7
        mu.mem_write(MODEL, bytes(mem))
        a = Asm(H)
        a.bl(lab['hook'])
        mu.mem_write(H, a.bytes())
        keep = {UC_ARM_REG_R4: 0x4444, UC_ARM_REG_R5: 0x5555, UC_ARM_REG_R6: 0x6666, UC_ARM_REG_R7: 0x7777}
        for r, x in keep.items():
            mu.reg_write(r, x)
        mu.reg_write(UC_ARM_REG_SP, STACK)
        mu.reg_write(UC_ARM_REG_R0, MODEL)
        mu.reg_write(UC_ARM_REG_R1, flow)
        mu.reg_write(UC_ARM_REG_R2, col)
        mu.emu_start(H | 1, H + 4, count=500)
        kept = all(mu.reg_read(r) == x for r, x in keep.items()) and mu.reg_read(UC_ARM_REG_SP) == STACK
        return mu.reg_read(UC_ARM_REG_R0), kept

    def stock(flow, col, occ):
        return 1 if (9 + col) in occ else 0
    out, bad = [], []
    cases = [
        ('both, A selected: draw A', 0, 3, {3, 12}, 4, 0),
        ('both, B selected: draw B', 0, 3, {3, 12}, 15, 1),
        ('both, another column selected: draw B (as before)', 0, 3, {3, 12}, 5, 1),
        ('B only, its column A value selected: draw B', 0, 3, {12}, 4, 1),
        ('A only: not B (as before)', 0, 3, {3}, 4, 0),
        ('empty: not B', 0, 3, set(), 4, 0),
        ('flow 1, both, A selected: draw A', 1, 8, {8, 17}, 22 + 9, 0),
        ('flow 1, both, flow 0\'s A value selected: draw B', 1, 8, {8, 17}, 9, 1),
    ]
    for what, flow, col, occ, sel, want in cases:
        r0, kept = run(flow, col, occ, sel)
        good = r0 == want and kept
        out.append((good, what))
        if not good:
            bad.append((what, r0, kept))
    # every case where the column isn't shared or A isn't selected answers as the stock helper
    diffs = 0
    for col in range(9):
        for occ in (set(), {col}, {9 + col}, {col, 9 + col}):
            for sel in range(0, 23):
                r0, kept = run(0, col, occ, sel)
                want = 0 if (col in occ and 9 + col in occ and sel == col + 1) else stock(0, col, occ)
                diffs += (r0 != want) or not kept
    out.append((diffs == 0, f'all 9 columns x 4 occupancies x 23 selections: the stock answer except "both, A '
                            f'selected" ({diffs} wrong)'))
    if bad:
        print('   ', bad)
    return out


def check_image(base_arc, new_arc, ch, seg, lab):
    ok = True
    msgs = []

    def check(c, m):
        nonlocal ok
        ok &= bool(c)
        msgs.append(('  ok   ' if c else '  FAIL ') + m)
    po, pn = l6ia.parse(base_arc), l6ia.parse(new_arc)
    raw = lambda img, p, k: img[p[k]['payload_off']: p[k]['payload_off'] + p[k]['payload_len']]   # noqa: E731
    check(len(po) == len(pn) and [k for k in range(len(po)) if raw(base_arc, po, k) != raw(new_arc, pn, k)] == [0],
          'only Entry 0 differs from the base')
    e0b, e0n = bytes(pa.get_entry_swapped(base_arc, 0)), bytes(pa.get_entry_swapped(new_arc, 0))
    sb, sn = pa._parse_e0_segments_any(e0b), pa._parse_e0_segments_any(e0n)
    check(len(sn) == len(sb) + 1 and sn[:-1] == list(sb) and sn[-1][3] == SEG_VA and e0n[sn[-1][1]:] == seg,
          f'Entry 0: the base\'s segments in place, plus one at {SEG_VA:#x} ({len(seg)} bytes)')
    allowed = set(range(0, 0x34))
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(sb, va, len(old))
        allowed |= set(range(o, o + len(old)))
    diff = [i for i in range(len(e0b)) if e0b[i] != e0n[i]]
    check(set(diff) <= allowed, f'Entry 0: outside the header, only the helper\'s first instruction differs ({len(diff)} bytes)')
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    o = pa._e0_vaddr_to_foff(sn, HELPER, 4)
    ins = list(md.disasm(e0n[o:o + 4], HELPER))
    check(len(ins) == 1 and ins[0].op_str == f'#{lab["hook"]:#x}', f'{HELPER:#x}: {ins[0].mnemonic} {ins[0].op_str}')
    code_end = lab['sel'] - SEG_VA
    code = list(md.disasm(seg[lab['hook'] - SEG_VA:code_end], lab['hook']))
    check(sum(i.size for i in code) == code_end - (lab['hook'] - SEG_VA) and not any(i.mnemonic.startswith('bl') for i in code),
          f'the new helper disassembles cleanly and calls nothing ({len(code)} Thumb instructions)')
    for c, m in emulate(seg, lab):
        check(c, m)
    return ok, msgs


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    base = os.path.abspath(sys.argv[1])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    e0n, ch, seg, lab = patch_e0(bytes(pa.get_entry_swapped(arc, 0)))
    out_arc, _, _ = l6ia.rebuild_archive(arc, {0: e0n})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    ok, msgs = check_image(arc, pa.load_l6ia_from_any(out)[0], ch, seg, lab)
    ok &= 'ALL OK' in r.stdout
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
