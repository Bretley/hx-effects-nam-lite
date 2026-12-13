#!/usr/bin/env python3
"""A/B cursor: on the signal-flow screen, a column holding a block on path A and one on path B lets the cursor reach
both. Moving right visits a column's A block, then its B block; moving left, B then A. Columns with one block behave
as before.

Why it's needed (docs/block-count-findings.md, "Why the screen hides path A's block"): the selection is one value
(A column c = c + 1, B column c = c + 12, per flow 22 values); the cursor move, signalFlowModel 0x280b738c(model, flow,
direction > 0 right / <= 0 left), picks the next column and selects its B place if that is occupied, else its A
place, so a column's A block is never selected when B holds one. Occupancy: byte [model + 0x39 + flow * 18 + place],
place = c (A) or 9 + c (B).

The wrapper (new segment), called instead of 0x280b738c at its three call sites (0x28082540 b.w, 0x280855e2 bl,
0x28085662 bl):
  right, on A_c, B_c occupied  -> select B_c                       (else: the stock move)
  left,  on B_c, A_c occupied  -> select A_c                       (else: the stock move)
  after a stock move to the right that lands on B_c with A_c occupied -> select A_c
Selecting goes through the app's own setter (0x280cdb48(value, 0), which tells the screen) and sets [model + 0x20] =
0xf as the stock move does after selecting. The stock function is unchanged. A counter of the wrapper's own choices
is kept at SEG_VA + 4 for `tools/memwin.py peek`.

usage: .venv/bin/python tools/cursorab_patch.py BASE.hxf
Writes build/<base>_CursorAB.hxf and checks it: only Entry 0 differs, only at the three call sites (holding the stock
calls before), plus the appended segment; the wrapper is run in an ARM emulator (unicorn) against stand-ins for the
selection getter/setter and the stock move, over every case above and their negatives, two flows, and the edges;
every archive checksum holds.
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
SEG_VA = 0x2904D000            # after Blocks10's 0x2904C000; within b.w / bl reach of the call sites
SUFFIX = '_CursorAB'
MAGIC = 0x42415243             # 'CRAB'
ORIG, GET, SET = 0x280B738C, 0x280CDB44, 0x280CDB48
SITES = [(0x28082540, 'b.w'), (0x280855E2, 'bl'), (0x28085662, 'bl')]
FRAME = 12                     # [0] base = 22 * flow, [4] occupancy pointer, [8] the stock move's result


def segment():
    a = Asm(SEG_VA)
    a.word('magic', MAGIC)
    a.word('count', 0)
    a.label('hook')
    a.push(4, 5, 6, 7, 'lr')
    a.sub_sp(FRAME)
    a.mov(4, 0)                            # r4 = model
    a.mov(5, 1)                            # r5 = flow
    a.mov(6, 2)                            # r6 = direction
    a.movs_i(0, 0)
    a.bl(GET)
    a.mov(7, 0)                            # r7 = selection
    a.movs_i(3, 22)
    a.muls(3, 5)
    a.str_sp(3, 0)                         # base = 22 * flow
    a.movs_i(2, 18)
    a.muls(2, 5)
    a.adds_r(2, 2, 4)
    a.adds_i(2, 0x39)
    a.str_sp(2, 4)                         # occupancy of place 0 of this flow
    a.subs_r(1, 7, 3)                      # r1 = d = selection - base
    a.cmp_i(6, 0)
    a.bcc('le', 'left')
    a.movs_r(0, 1)                         # right: on A_c (d = c + 1, c 0..8)?
    a.subs_i(0, 1)
    a.cmp_i(0, 8)
    a.bcc('hi', 'orig')
    a.ldr_sp(2, 4)
    a.adds_r(2, 2, 0)
    a.ldrb(2, 2, 9)                        # B_c occupied?
    a.cmp_i(2, 0)
    a.bcc('eq', 'orig')
    a.movs_r(0, 7)
    a.adds_i(0, 11)                        # B_c = selection + 11
    a.b('select')
    a.label('left')
    a.movs_r(0, 1)                         # left: on B_c (d = c + 12)?
    a.subs_i(0, 12)
    a.cmp_i(0, 8)
    a.bcc('hi', 'orig')
    a.ldr_sp(2, 4)
    a.adds_r(2, 2, 0)
    a.ldrb(2, 2, 0)                        # A_c occupied?
    a.cmp_i(2, 0)
    a.bcc('eq', 'orig')
    a.movs_r(0, 7)
    a.subs_i(0, 11)                        # A_c = selection - 11
    a.label('select')                      # r0 = the value to select
    a.movs_i(1, 0)
    a.bl(SET)
    a.movs_i(3, 0xF)
    a.movs_i(1, 0x20)
    a.adds_r(1, 1, 4)
    a.strb(3, 1, 0)                        # [model + 0x20] = 0xf, as the stock move does after selecting
    a.ldr_lit(2, 'count_addr')
    a.ldr(3, 2, 0)
    a.adds_i(3, 1)
    a.str(3, 2, 0)
    a.movs_i(0, 0)
    a.b('ret')
    a.label('orig')
    a.mov(0, 4)
    a.mov(1, 5)
    a.mov(2, 6)
    a.bl(ORIG)
    a.str_sp(0, 8)
    a.cmp_i(6, 0)
    a.bcc('le', 'done')                    # left: B first is already the order
    a.movs_i(0, 0)
    a.bl(GET)                              # where the stock move went
    a.ldr_sp(3, 0)
    a.subs_r(1, 0, 3)
    a.movs_r(2, 1)
    a.subs_i(2, 12)
    a.cmp_i(2, 8)
    a.bcc('hi', 'done')                    # not a B place
    a.ldr_sp(3, 4)
    a.adds_r(3, 3, 2)
    a.ldrb(3, 3, 0)                        # its A occupied?
    a.cmp_i(3, 0)
    a.bcc('eq', 'done')
    a.subs_i(0, 11)                        # enter on A instead
    a.movs_i(1, 0)
    a.bl(SET)
    a.movs_i(3, 0xF)
    a.movs_i(1, 0x20)
    a.adds_r(1, 1, 4)
    a.strb(3, 1, 0)
    a.ldr_lit(2, 'count_addr')
    a.ldr(3, 2, 0)
    a.adds_i(3, 1)
    a.str(3, 2, 0)
    a.label('done')
    a.ldr_sp(0, 8)                         # the stock move's result
    a.label('ret')
    a.add_sp(FRAME)
    a.pop(4, 5, 6, 7, 'pc')
    a.align4()
    a.word('count_addr', SEG_VA + 4)
    return a.bytes(), dict(a.labels)


def changes():
    seg, lab = segment()
    h = lab['hook']
    ch = []
    for va, kind in SITES:
        old = b_w(va, ORIG) if kind == 'b.w' else bl_bytes(va, ORIG)
        new = b_w(va, h) if kind == 'b.w' else bl_bytes(va, h)
        ch.append((va, old, new, f'{kind} to the cursor move -> the A/B wrapper'))
    return ch, seg, lab


def patch_e0(e0):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)
    if any(s[3] <= SEG_VA < s[3] + s[2] for s in segs):
        sys.exit(f'cursorab_patch: {SEG_VA:#x} is already used by a segment')
    ch, seg, lab = changes()
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(segs, va, len(old))
        if bytes(e0[o:o + len(old)]) != old:
            sys.exit(f'cursorab_patch: unexpected bytes at {va:#x} ({what}): {bytes(e0[o:o + len(old)]).hex()}')
        e0[o:o + len(new)] = new
    return add_segment(bytes(e0), SEG_VA, seg), ch, seg, lab


# ---- checks --------------------------------------------------------------------------------------------------------

def emulate(seg, lab):
    """Run the wrapper on an emulated Cortex-M with stand-ins: [(ok, message)]."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R5,
                                   UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R11, UC_ARM_REG_SP,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC)
    MODEL, STACK, H = 0x100000, 0x80000, SEG_VA + 0x8000
    END = H + 0x10

    def run(flow, direction, sel, occ, stock_to=None):
        """occ: set of occupied places (0..17) of this flow; stock_to: where the stand-in stock move goes."""
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(SEG_VA, 0x10000)
        mu.mem_write(SEG_VA, seg)
        mu.mem_map(0, 0x200000)
        mu.mem_map(0x280B7000, 0x1000)
        mu.mem_map(0x280CD000, 0x1000)
        mem = bytearray(0x100)
        for p in occ:
            mem[0x39 + 18 * flow + p] = 1
        mu.mem_write(MODEL, bytes(mem))
        a = Asm(H)
        a.bl(lab['hook'])
        mu.mem_write(H, a.bytes())
        st = {'sel': sel, 'sets': [], 'orig': []}

        def ret(uc, v):
            uc.reg_write(UC_ARM_REG_R0, v)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        def get(uc, addr, size, d):
            ret(uc, st['sel'])

        def set_(uc, addr, size, d):
            st['sets'].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
            st['sel'] = uc.reg_read(UC_ARM_REG_R0)
            ret(uc, 0)

        def orig(uc, addr, size, d):
            st['orig'].append(tuple(uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
            if stock_to is not None:
                st['sel'] = stock_to
            uc.mem_write(MODEL + 0x20, b'\x0f')
            ret(uc, 0x77)
        mu.hook_add(UC_HOOK_CODE, get, begin=GET, end=GET)
        mu.hook_add(UC_HOOK_CODE, set_, begin=SET, end=SET)
        mu.hook_add(UC_HOOK_CODE, orig, begin=ORIG, end=ORIG)
        keep = {UC_ARM_REG_R4: 0x4444, UC_ARM_REG_R5: 0x5555, UC_ARM_REG_R6: 0x6666, UC_ARM_REG_R7: 0x7777,
                UC_ARM_REG_R8: 0x8888, UC_ARM_REG_R11: 0xBBBB}
        for r, x in keep.items():
            mu.reg_write(r, x)
        mu.reg_write(UC_ARM_REG_SP, STACK)
        mu.reg_write(UC_ARM_REG_R0, MODEL)
        mu.reg_write(UC_ARM_REG_R1, flow)
        mu.reg_write(UC_ARM_REG_R2, direction & 0xFFFFFFFF)
        mu.emu_start(H | 1, H + 4, count=5000)
        kept = all(mu.reg_read(r) == x for r, x in keep.items()) and mu.reg_read(UC_ARM_REG_SP) == STACK
        r0 = mu.reg_read(UC_ARM_REG_R0)
        flag = bytes(mu.mem_read(MODEL + 0x20, 1))[0]
        return st, kept, r0, flag

    out = []
    A = lambda c: c + 1                    # noqa: E731  selection values, flow 0
    B = lambda c: c + 12                   # noqa: E731
    pa_, pb = (lambda c: c), (lambda c: 9 + c)  # occupancy places
    cases = [
        # (what, flow, dir, sel, occupied, stock_to, want_sets, want_orig_called, want_r0)
        ('right on A4, B4 occupied: to B4', 0, 1, A(3), {pa_(3), pb(3)}, None, [(B(3), 0)], False, 0),
        ('right on A4, B4 empty: the stock move', 0, 1, A(3), {pa_(3), pa_(4)}, A(4), [], True, 0x77),
        ('right, stock lands on B5 with A5 occupied: to A5', 0, 1, B(3), {pa_(3), pb(3), pa_(4), pb(4)}, B(4),
         [(A(4), 0)], True, 0x77),
        ('right, stock lands on B5 with A5 empty: stays', 0, 1, B(3), {pb(3), pb(4)}, B(4), [], True, 0x77),
        ('right, stock lands on a special place (0x15): stays', 0, 1, A(8), {pa_(8)}, 0x15, [], True, 0x77),
        ('left on B4, A4 occupied: to A4', 0, -1, B(3), {pa_(3), pb(3)}, None, [(A(3), 0)], False, 0),
        ('left on B4, A4 empty: the stock move', 0, -1, B(3), {pb(3), pb(2)}, B(2), [], True, 0x77),
        ('left, stock lands on B3 with A3 occupied: stays on B (B then A going left)', 0, -1, A(3),
         {pa_(2), pb(2), pa_(3)}, B(2), [], True, 0x77),
        ('left on A1: the stock move', 0, 0, A(0), {pa_(0), pb(0)}, 0xA, [], True, 0x77),
        ('flow 1: right on A9 with B9 occupied: to B9', 1, 1, 22 + A(8), {pa_(8), pb(8)}, None, [(22 + B(8), 0)],
         False, 0),
        ('flow 1: flow 0\'s occupancy is not read', 1, 1, 22 + A(2), set(), 22 + A(3), [], True, 0x77),
        ('right on the split place (0xa): the stock move', 0, 1, 0xA, {pb(0), pa_(0)}, B(0), [(A(0), 0)], True, 0x77),
    ]
    bad = []
    for what, flow, d, sel, occ, to, want_sets, want_orig, want_r0 in cases:
        st, kept, r0, flag = run(flow, d, sel, occ, to)
        good = (st['sets'] == want_sets and bool(st['orig']) == want_orig and r0 == want_r0 and kept
                and (not st['orig'] or st['orig'] == [(MODEL, flow, d & 0xFFFFFFFF)])
                and (flag == 0xF if (want_sets or want_orig) else True))
        out.append((good, what))
        if not good:
            bad.append((what, st, kept, hex(r0), flag))
    if bad:
        for b in bad:
            print('   ', b)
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
          f'Entry 0: the base\'s segments in place, plus one at {SEG_VA:#x} ({len(seg)} bytes) holding the wrapper')
    allowed = set(range(0, 0x34))
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(sb, va, len(old))
        allowed |= set(range(o, o + len(old)))
    diff = [i for i in range(len(e0b)) if e0b[i] != e0n[i]]
    check(set(diff) <= allowed, f'Entry 0: outside the header, only the three call sites differ ({len(diff)} bytes)')
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(sn, va, 4)
        ins = list(md.disasm(e0n[o:o + 4], va))
        check(len(ins) == 1 and ins[0].op_str == f'#{lab["hook"]:#x}', f'{va:#x}: {ins[0].mnemonic} {ins[0].op_str} '
                                                                         f'({what})')
    code_end = lab['count_addr'] - SEG_VA
    code = list(md.disasm(seg[lab['hook'] - SEG_VA:code_end], lab['hook']))
    check(sum(i.size for i in code) == code_end - (lab['hook'] - SEG_VA),
          f'the wrapper disassembles cleanly ({len(code)} Thumb instructions)')
    targets = sorted({int(i.op_str[1:], 16) for i in code if i.mnemonic == 'bl'})
    check(targets == sorted([ORIG, GET, SET]), 'its calls go only to the stock move, the selection getter and setter')
    sys.path.insert(0, os.path.join(ROOT, 're'))
    from fw import App
    st = App(STOCK)
    same = all(st.bytes(t, 16) == e0n[pa._e0_vaddr_to_foff(sn, t, 16):][:16] for t in (ORIG, GET, SET))
    check(same, 'the three functions it calls are the stock code in this image')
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
