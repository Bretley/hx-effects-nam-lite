#!/usr/bin/env python3
"""Draw both: in a column holding a block on each path, the signal-flow screen draws both icons, the one it chose
(the selected one, with tools/drawab_patch.py) on its row and the other on the other path's row. Goes on top of the
A/B cursor and drawing patches.

How the screen draws a column (docs/block-count-findings.md): the view (0x28086484) sets, per column c, an x and a y
in its state (view + 1 + c, view + 0xa + c; y is 0x0c when it draws the block at place 9 + c, else 0, so the two
paths have their own rows), then its column loop (0x28086586) picks one place with the helper 0x280b6b98, looks up
the icon for that place's block (by its category byte [model + 0x39 + place] and one of two icon tables, chosen by a
flag from 0x28105e90(ctx, selection value, &flag)) and writes one icon item into the column's scribble strip
(0x2808f5b4 x / y, 0x2808f5f8 and 0x2808f638 anchor and mode = 0, 0x2808f564 kind 5 + icon). Items 0..2 of strips
3..5 hold the columns, 3 and 4 the split and merge marks; each strip has twelve.

The change: that last call (0x28086610, `bl 0x2808f564`) goes to a hook that makes it, then, when both places of the
column hold a block and the column's y is 0 or 0x0c (a split column), adds a second icon item (item + 5) for the
other place: same x, y = 0x0c - y, the icon from the normal tables (0x280a2d4c, or 0x280a2d5c when that block's flag
is set) by the other block's category. Columns with one block, or outside a split, are drawn as before. The strips
are cleared at the start of each view pass, so the extra items go away with the second block.

usage: .venv/bin/python tools/drawboth_patch.py BASE.hxf   (BASE: an image with the A/B cursor and drawing patches)
Writes build/<base>_DrawBoth.hxf and checks it: only Entry 0 differs, only at the call site, plus the appended
segment; the hook is run in an ARM emulator (unicorn) with stand-ins for the drawing calls, the helper and the flag
lookup: one column item as before for one block, a split column with two blocks gets the second item with the other
block's icon and row, a non-split column doesn't; the loop's registers and stack are kept; every archive checksum
holds.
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
from thumb1 import Asm, bl_bytes  # noqa: E402

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
SEG_VA = 0x2904F000            # after the A/B drawing patch's 0x2904E000
SUFFIX = '_DrawBoth'
MAGIC = 0x48544F42             # 'BOTH'
SITE = 0x28086610              # bl 0x2808f564 in the view's column loop
SITE_STOCK = bytes.fromhex('08f0a8ff')
SET_ICON, SET_XY, SET_ANCHOR, SET_MODE = 0x2808F564, 0x2808F5B4, 0x2808F5F8, 0x2808F638
HELPER, FLAG = 0x280B6B98, 0x28105E90
ICONS, ICONS_FLAG = 0x280A2D4C, 0x280A2D5C
EXTRA = 5                      # the second icon's item: item + 5 (items 5..7; 3 and 4 are the split and merge marks)
ROW = 0x0C


def segment():
    a = Asm(SEG_VA)
    a.word('magic', MAGIC)
    a.label('hook')     # r0 strip, r1 item, r2 5, r3 icon; loop: r4 column, r5 model, sb view, sl ctx
    a.push(4, 5, 6, 7, 'lr')
    a.sub_sp(16)                       # [sp] strip, [sp+4] item, [sp+8] flag
    a.str_sp(0, 0)
    a.str_sp(1, 4)
    a.bl(SET_ICON)                     # the column's own icon, as before
    a.movs_i(6, 0x39)
    a.adds_r(6, 6, 5)
    a.adds_r(6, 6, 4)                  # r6 = model + 0x39 + column: the category bytes of place c, place 9 + c at +9
    a.ldrb(0, 6, 0)
    a.cmp_i(0, 0)
    a.bcc('eq', 'done')
    a.ldrb(0, 6, 9)
    a.cmp_i(0, 0)
    a.bcc('eq', 'done')                # both places hold a block
    a.mov(7, 9)
    a.adds_r(7, 7, 4)                  # r7 = view + column
    a.ldrb(0, 7, 0xA)                  # its y
    a.cmp_i(0, 0)
    a.bcc('eq', 'split')
    a.cmp_i(0, ROW)
    a.bcc('ne', 'done')                # not a split column: one row, nowhere for a second icon
    a.label('split')
    a.mov(0, 5)
    a.movs_i(1, 0)
    a.mov(2, 4)
    a.bl(HELPER)                       # the place the loop drew: 9 + c if non-zero, else c
    a.cmp_i(0, 0)
    a.bcc('ne', 'drew_hi')
    a.ldrb(6, 6, 9)                    # drew c: the other is 9 + c (selection value c + 12)
    a.movs_i(1, 12)
    a.b('other')
    a.label('drew_hi')
    a.ldrb(6, 6, 0)                    # drew 9 + c: the other is c (selection value c + 1)
    a.movs_i(1, 1)
    a.label('other')                   # r6 = the other block's category
    a.adds_r(1, 1, 4)
    a.movs_i(3, 0)
    a.str_sp(3, 8)
    a.mov(0, 10)                       # ctx
    a.data(struct.pack('<H', 0xAA02))  # add r2, sp, #8
    a.bl(FLAG)
    a.ldr_sp(0, 8)
    a.ldr_lit(2, 'icons')
    a.cmp_i(0, 0)
    a.bcc('eq', 'tab')
    a.ldr_lit(2, 'icons_flag')
    a.label('tab')
    a.adds_r(2, 2, 6)
    a.ldrb(5, 2, 0)                    # r5 = the other block's icon
    a.ldr_sp(1, 4)
    a.adds_i(1, EXTRA)
    a.str_sp(1, 4)                     # its item
    a.ldrb(2, 7, 1)                    # x: the column's
    a.ldrb(3, 7, 0xA)
    a.movs_i(0, ROW)
    a.subs_r(3, 0, 3)                  # y: the other row
    a.ldr_sp(0, 0)
    a.bl(SET_XY)
    a.ldr_sp(0, 0)
    a.ldr_sp(1, 4)
    a.movs_i(2, 0)
    a.bl(SET_ANCHOR)
    a.ldr_sp(0, 0)
    a.ldr_sp(1, 4)
    a.movs_i(2, 0)
    a.bl(SET_MODE)
    a.ldr_sp(0, 0)
    a.ldr_sp(1, 4)
    a.movs_i(2, 5)
    a.mov(3, 5)
    a.bl(SET_ICON)
    a.label('done')
    a.add_sp(16)
    a.pop(4, 5, 6, 7, 'pc')
    a.align4()
    a.word('icons', ICONS)
    a.word('icons_flag', ICONS_FLAG)
    return a.bytes(), dict(a.labels)


def patch_e0(e0):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)
    if any(s[3] <= SEG_VA < s[3] + s[2] for s in segs):
        sys.exit(f'drawboth_patch: {SEG_VA:#x} is already used by a segment')
    seg, lab = segment()
    ch = [(SITE, SITE_STOCK, bl_bytes(SITE, lab['hook']), 'the column loop\'s icon call -> the draw-both hook')]
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(segs, va, len(old))
        if bytes(e0[o:o + len(old)]) != old:
            sys.exit(f'drawboth_patch: unexpected bytes at {va:#x} ({what}): {bytes(e0[o:o + len(old)]).hex()}')
        e0[o:o + len(new)] = new
    return add_segment(bytes(e0), SEG_VA, seg), ch, seg, lab


# ---- checks --------------------------------------------------------------------------------------------------------

def emulate(e0n, lab):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn import arm_const as A
    MODEL, VIEW, CTX, STACK, END = 0x28800000, 0x28810000, 0x28820000, 0x20180000, 0x28830000
    REGS = [getattr(A, f'UC_ARM_REG_R{k}') for k in range(13)]
    icons = icons_flag = None

    def run(col, occ_lo, occ_hi, y, drew_hi, flag):
        nonlocal icons, icons_flag
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for lo, hi in ((0x10000000, 0x10100000), (0x20000000, 0x20200000), (0x28000000, 0x29100000)):
            mu.mem_map(lo, hi - lo)
        for s in pa._parse_e0_segments_any(e0n):
            mu.mem_write(s[3], bytes(e0n[s[1]:s[1] + s[2]]))
        icons = bytes(mu.mem_read(ICONS, 16))
        icons_flag = bytes(mu.mem_read(ICONS_FLAG, 16))
        mu.mem_write(END, b'\x00\xbf\x00\xbf')
        m = bytearray(0x60)
        m[0x39 + col], m[0x39 + 9 + col] = occ_lo, occ_hi
        mu.mem_write(MODEL, bytes(m))
        v = bytearray(0x20)
        v[1 + col], v[0xA + col] = 0x36, y
        mu.mem_write(VIEW, bytes(v))
        calls = []

        def stub(name, fn=None):
            def h(uc, addr, size, d):
                r = [uc.reg_read(REGS[k]) for k in range(4)]
                calls.append((name, r))
                ret = fn(uc, r) if fn else 0
                uc.reg_write(REGS[0], ret)
                uc.reg_write(A.UC_ARM_REG_PC, uc.reg_read(A.UC_ARM_REG_LR))
            return h
        for addr, name in ((SET_ICON, 'icon'), (SET_XY, 'xy'), (SET_ANCHOR, 'anchor'), (SET_MODE, 'mode')):
            mu.hook_add(UC_HOOK_CODE, stub(name), begin=addr, end=addr)
        mu.hook_add(UC_HOOK_CODE, stub('helper', lambda uc, r: 1 if drew_hi else 0), begin=HELPER, end=HELPER)
        mu.hook_add(UC_HOOK_CODE, stub('flag', lambda uc, r: uc.mem_write(r[2], bytes([flag])) or 0), begin=FLAG, end=FLAG)
        keep = {4: col, 5: MODEL, 6: 0x6666, 7: 0x7777, 8: 0x8888, 9: VIEW, 10: CTX, 11: 0xBBBB, 12: 0xCCCC}
        for k, x in keep.items():
            mu.reg_write(REGS[k], x)
        mu.reg_write(A.UC_ARM_REG_SP, STACK)
        mu.reg_write(REGS[0], 4)
        mu.reg_write(REGS[1], col % 3)
        mu.reg_write(REGS[2], 5)
        mu.reg_write(REGS[3], 0x0E)
        mu.reg_write(A.UC_ARM_REG_LR, END | 1)
        mu.emu_start(lab['hook'] | 1, END, count=5000)
        kept = all(mu.reg_read(REGS[k]) == x for k, x in keep.items() if k != 12) and mu.reg_read(A.UC_ARM_REG_SP) == STACK
        return calls, kept

    out = []

    def same_first(calls, col):
        return calls and calls[0][0] == 'icon' and calls[0][1] == [4, col % 3, 5, 0x0E]
    for what, col, lo, hi in (('one block (low place)', 3, 7, 0), ('one block (high place)', 3, 0, 7), ('empty', 3, 0, 0)):
        calls, kept = run(col, lo, hi, ROW, True, 0)
        out.append((same_first(calls, col) and len(calls) == 1 and kept, f'{what}: the column\'s icon only, as before'))
    for what, col, y, drew_hi, flag, lo, hi in (
            ('split column, drew the high place: the low place\'s block on the other row', 3, ROW, True, 0, 2, 5),
            ('split column, drew the low place: the high place\'s block, flagged icon table', 5, 0, False, 1, 2, 5),
            ('split column 9 (strip item 2 -> item 7)', 8, ROW, True, 0, 4, 9)):
        calls, kept = run(col, lo, hi, y, drew_hi, flag)
        other_cat = lo if drew_hi else hi
        icon = (icons_flag if flag else icons)[other_cat]
        sel = col + (1 if drew_hi else 12)
        names = [c[0] for c in calls]
        good = (same_first(calls, col) and kept and names == ['icon', 'helper', 'flag', 'xy', 'anchor', 'mode', 'icon']
                and calls[1][1][:3] == [0x28800000, 0, col] and calls[2][1][:2] == [0x28820000, sel]
                and calls[3][1] == [4, col % 3 + EXTRA, 0x36, ROW - y]
                and calls[4][1][:3] == [4, col % 3 + EXTRA, 0] and calls[5][1][:3] == [4, col % 3 + EXTRA, 0]
                and calls[6][1] == [4, col % 3 + EXTRA, 5, icon])
        out.append((good, f'{what}: item {col % 3 + EXTRA}, x 0x36, y {ROW - y:#x}, icon {icon:#x}'))
        if not good:
            print('   ', calls)
    calls, kept = run(3, 2, 5, 6, True, 0)
    out.append((same_first(calls, 3) and len(calls) == 1 and kept, 'two blocks outside a split (y 6): the column\'s icon only'))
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
    check(set(diff) <= allowed, f'Entry 0: outside the header, only the call site differs ({len(diff)} bytes)')
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    o = pa._e0_vaddr_to_foff(sn, SITE, 4)
    ins = list(md.disasm(e0n[o:o + 4], SITE))
    check(len(ins) == 1 and ins[0].op_str == f'#{lab["hook"]:#x}', f'{SITE:#x}: {ins[0].mnemonic} {ins[0].op_str}')
    code_end = lab['icons'] - SEG_VA
    code = list(md.disasm(seg[lab['hook'] - SEG_VA:code_end], lab['hook']))
    targets = {int(i.op_str[1:], 16) for i in code if i.mnemonic == 'bl'}
    check(sum(i.size for i in code) >= code_end - (lab['hook'] - SEG_VA) - 2
          and targets <= {SET_ICON, SET_XY, SET_ANCHOR, SET_MODE, HELPER, FLAG},
          f'the hook disassembles cleanly ({len(code)} instructions) and calls only the drawing calls, the helper and '
          f'the flag lookup')
    for c, m in emulate(e0n, lab):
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
