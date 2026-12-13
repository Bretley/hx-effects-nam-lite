#!/usr/bin/env python3
"""Ten blocks, test image 1: the app's flow gets ten block records instead of nine, the tenth (the looper's record
room) on the free DSP slot fx.6. The looper is given up: its record and slot are no longer set up.

What the app does (docs/block-count-findings.md): the flow set-up 0x280f1060 is called once (0x280f9382) with the
block count as a constant (`movs r2, #9` at 0x280f9374, its 5th argument); it keeps the count at flow+0xb14 and sets
up that many 0x9f4-byte records from flow+0xb40, each on the DSP slot named by the symbol table at 0x280f1a18
(fx.0..5, and fx.13..15 since the amps build). The structure has room for ten: record 9 (flow+0x64d4) is the
looper's, set up after the loop by its own code (0x280f1282..0x280f133d: symbols 0xf47 looper slot, 0xf5f
HD2_AppLooperHarness, 0xf60, 0xf31). Every record walk in the app takes the count from flow+0xb14, except one per-type
tally (0x280f0c22) that stops at a fixed flow+0x5994 (nine records). The looper tests elsewhere check record 9's
type (0x16) before treating it as the looper, so a normal block there isn't taken for one.

Changes, all in Entry 0:
  0x280f9374  movs r2, #9  ->  movs r2, #10                        the count passed to the flow set-up
  0x280f1414  literal 0x280f1a18 -> a copy of the table with a tenth symbol, fx.6 (0xfb3), in a new segment
  0x280f1282  the looper's set-up is jumped over: mov.w sl, #0; b.w 0x280f133e (sl = 0 as the looper code leaves it)
  0x280f0c22  the tally's end: flow + 0x5980 + 0x14 -> flow + 0x6300 + 0x88 (ten records)
No change to the DSP program, Entry 3 or Entry 4: fx.6 is one of the HX Effects' own block slots (records 6..8 used it
and fx.7, fx.8 before the amps build moved them), so it accepts both effect harnesses and has its memory.

Limits of this test: block types the app places only in fx.13..15 (amps) can't use record 9; the HX looper block
doesn't work; the screens draw one block per column (two in a column show as one).

usage: .venv/bin/python tools/blocks10_patch.py BASE.hxf
Writes build/<base>_Blocks10.hxf and checks it: only Entry 0 differs, only at the four sites (each holding the stock
code before), plus one appended segment holding the table; the new instructions decode as intended; fx.6 allows the
harnesses (Entry 3); the real flow set-up code from the image is run in an ARM emulator (unicorn) on the base and on
the new image with stand-ins for the DSP API: the new one sets up ten records (fx.0..5, fx.13..15, fx.6), never asks
for the looper's objects, and makes every other call the base makes, in the same order; every archive checksum holds.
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

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
SEG_VA = 0x2904C000            # after the looper patch's 0x2904A000
SUFFIX = '_Blocks10'
MAGIC = 0x30314B42             # 'BK10'
SYM_FX6 = 0xFB3
SYM_LOOPER = (0xF47, 0xF5F, 0xF60, 0xF31)
SYM_HARNESSES = (0x914, 0xC5A)  # HD2_AppFxHarnessMono / Stereo

FLOW_SETUP = 0x280F1060
COUNT_SITE = 0x280F9374
TABLE, TABLE_LIT = 0x280F1A18, 0x280F1414
LOOPER_SITE, LOOPER_END = 0x280F1282, 0x280F133E
TALLY_ADD, TALLY_ADDS = 0x280F0C22, 0x280F0C2A
REC0, REC_SIZE, COUNT_OFF = 0xB40, 0x9F4, 0xB14
STOP = 0x280F1430            # past the changed part (records, looper, the flow objects after it); same code on both

API = {0x280ECBF4: 'getChild', 0x280ECC10: 'getChildAt', 0x280ECC30: 'create', 0x280ECC3C: 'getParam',
       0x280ECC74: 'bind', 0x280ECC7C: 'link', 0x280ECC84: 'set'}
LOGGERS = (0x280D2F74, 0x280D38D8, 0x280D3894)

MD = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)


def dis1(code, at):
    ins = list(MD.disasm(code, at))
    return ins


def enc_search(stock, at, want, fields):
    """Thumb-2 encoding of `want` (mnemonic + op_str) found by varying the immediate bits of `stock`: fields is a list
    of (halfword index, bit mask) whose bits are tried."""
    hw = list(struct.unpack('<2H', stock))
    bits = [(h, b) for h, m in fields for b in range(16) if m >> b & 1]
    for v in range(1 << len(bits)):
        h2 = list(hw)
        for k, (h, b) in enumerate(bits):
            h2[h] = (h2[h] & ~(1 << b)) | ((v >> k & 1) << b)
        code = struct.pack('<2H', *h2)
        ins = dis1(code, at)
        if len(ins) == 1 and f'{ins[0].mnemonic} {ins[0].op_str}' == want:
            return code
    sys.exit(f'blocks10_patch: no encoding for {want!r}')


def b_w(at, target):
    """Thumb-2 B.W (T4) from `at` to `target`."""
    off = target - (at + 4)
    assert -(1 << 24) <= off < (1 << 24) and off % 2 == 0
    s = 1 if off < 0 else 0
    off &= (1 << 25) - 1
    i1, i2 = off >> 23 & 1, off >> 22 & 1
    imm10, imm11 = off >> 12 & 0x3FF, off >> 1 & 0x7FF
    j1, j2 = (~(i1 ^ s)) & 1, (~(i2 ^ s)) & 1
    return struct.pack('<2H', 0xF000 | s << 10 | imm10, 0x9000 | j1 << 13 | j2 << 11 | imm11)


def changes(e0, segs):
    def rd(va, n):
        o = pa._e0_vaddr_to_foff(segs, va, n)
        return bytes(e0[o:o + n])
    table9 = list(struct.unpack('<9I', rd(TABLE, 36)))
    if SYM_FX6 in table9:
        sys.exit('blocks10_patch: fx.6 is already in the slot table')
    seg = struct.pack('<I', MAGIC) + struct.pack('<10I', *(table9 + [SYM_FX6]))
    table_va = SEG_VA + 4
    looper_new = bytes.fromhex('4ff0000a') + b_w(LOOPER_SITE + 4, LOOPER_END) + bytes.fromhex('00bf')
    add_new = enc_search(rd(TALLY_ADD, 4), TALLY_ADD, 'add.w r1, r0, #0x6300', [(0, 0x0400), (1, 0x70FF)])
    ch = [
        (COUNT_SITE, bytes.fromhex('0922'), bytes.fromhex('0a22'), 'the block count passed to the flow set-up: 10'),
        (TABLE_LIT, struct.pack('<I', TABLE), struct.pack('<I', table_va), 'the slot table literal: the ten-entry copy'),
        (LOOPER_SITE, bytes.fromhex('e868d4f8181b04f5ca43'), looper_new, 'the looper\'s set-up jumped over'),
        (TALLY_ADD, bytes.fromhex('00f5b341'), add_new, 'the per-type tally walks ten records (end, part 1)'),
        (TALLY_ADDS, bytes.fromhex('1431'), bytes.fromhex('8831'), 'the per-type tally walks ten records (end, part 2)'),
    ]
    return ch, seg, table9


def patch_e0(e0):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)
    if any(s[3] <= SEG_VA < s[3] + s[2] for s in segs):
        sys.exit(f'blocks10_patch: {SEG_VA:#x} is already used by a segment')
    ch, seg, table9 = changes(e0, segs)
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(segs, va, len(old))
        if bytes(e0[o:o + len(old)]) != old:
            sys.exit(f'blocks10_patch: unexpected bytes at {va:#x} ({what}): {bytes(e0[o:o + len(old)]).hex()}')
        e0[o:o + len(new)] = new
    return add_segment(bytes(e0), SEG_VA, seg), ch, seg, table9


# ---- checks --------------------------------------------------------------------------------------------------------

def emulate_setup(e0, count):
    """Run the image's flow set-up (0x280f1060) for flow 0 with stand-ins for the DSP API and the loggers; returns
    (result, [(api name, r1 handle name, r2), ...], count byte kept in the flow)."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7,
                                   UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11)
    segs = pa._parse_e0_segments_any(e0)
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mapped = []

    def mapr(lo, hi):
        lo, hi = lo & ~0xFFF, (hi + 0xFFF) & ~0xFFF
        for a, b in mapped:
            if lo < b and a < hi:
                lo2, hi2 = min(lo, a), max(hi, b)
                raise RuntimeError(f'overlap {lo:#x}..{hi:#x} with {a:#x}..{b:#x} ({lo2:#x}..{hi2:#x})')
        mu.mem_map(lo, hi - lo)
        mapped.append((lo, hi))
    mapr(0x10000000, 0x10100000)
    mapr(0x20000000, 0x20200000)
    mapr(0x28000000, 0x29100000)
    for s in segs:
        mu.mem_write(s[3], bytes(e0[s[1]:s[1] + s[2]]))
    FLOW, CTX, APIOBJ, STACK, END = 0x28800000, 0x28810000, 0x28820000, 0x20180000, 0x28830000
    mu.mem_write(CTX, struct.pack('<4I', 0, 0, 0, APIOBJ))
    mu.mem_write(END, b'\x00\xbf\x00\xbf')
    names, calls, n = {}, [], [0]
    ROOT_H = 0x51000000
    names[ROOT_H] = 'root'

    def name(h):
        return names.get(h, f'{h:#x}')

    def stub(uc, addr, size, d):
        r = [uc.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        fn = API[addr]
        calls.append((fn, name(r[1]), r[2] if fn in ('getChild', 'getParam', 'create', 'getChildAt') else name(r[2])))
        if fn in ('getChild', 'getParam', 'create'):
            n[0] += 1
            h = 0x60000000 + n[0]
            names[h] = f'{fn}:{r[2]:#x}'
            uc.mem_write(r[3], struct.pack('<I', h))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def logger(uc, addr, size, d):
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
    for fn in API:
        mu.hook_add(UC_HOOK_CODE, stub, begin=fn, end=fn)
    for fn in LOGGERS:
        mu.hook_add(UC_HOOK_CODE, logger, begin=fn, end=fn)
    sp = STACK - 0x40
    mu.mem_write(sp, struct.pack('<I', count))
    mu.reg_write(UC_ARM_REG_SP, sp)
    mu.reg_write(UC_ARM_REG_R0, CTX)
    mu.reg_write(UC_ARM_REG_R1, FLOW)
    mu.reg_write(UC_ARM_REG_R2, 0)
    mu.reg_write(UC_ARM_REG_R3, ROOT_H)
    mu.reg_write(UC_ARM_REG_LR, END | 1)
    mu.emu_start(FLOW_SETUP | 1, STOP, count=2_000_000)
    pc = mu.reg_read(UC_ARM_REG_PC)
    regs = [mu.reg_read(r) for r in (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7, UC_ARM_REG_R9, UC_ARM_REG_R10)]
    fp = mu.reg_read(UC_ARM_REG_R11)
    res = (pc == STOP and regs == [FLOW, CTX, FLOW, 0, 0] and fp < 0x80000000, pc, regs)
    cnt = bytes(mu.mem_read(FLOW + COUNT_OFF, 1))[0]
    slots = [struct.unpack('<I', bytes(mu.mem_read(FLOW + REC0 + k * REC_SIZE + 0x30, 4)))[0] for k in range(10)]
    return res, calls, cnt, [name(h) for h in slots]


def check_image(base_arc, new_arc, ch, seg, table9):
    ok = True
    msgs = []

    def check(c, m):
        nonlocal ok
        ok &= bool(c)
        msgs.append(('  ok   ' if c else '  FAIL ') + m)
    po, pn = l6ia.parse(base_arc), l6ia.parse(new_arc)
    raw = lambda img, p, k: img[p[k]['payload_off']: p[k]['payload_off'] + p[k]['payload_len']]   # noqa: E731
    check(len(po) == len(pn) and [k for k in range(len(po)) if raw(base_arc, po, k) != raw(new_arc, pn, k)] == [0],
          'only Entry 0 differs from the base (no change to the DSP program, Entry 4, or Entry 3)')
    e0b, e0n = bytes(pa.get_entry_swapped(base_arc, 0)), bytes(pa.get_entry_swapped(new_arc, 0))
    sb, sn = pa._parse_e0_segments_any(e0b), pa._parse_e0_segments_any(e0n)
    check(len(sn) == len(sb) + 1 and sn[:-1] == list(sb) and sn[-1][3] == SEG_VA and e0n[sn[-1][1]:] == seg,
          f'Entry 0: the base\'s segments in place, plus one at {SEG_VA:#x} ({len(seg)} bytes) holding the table')
    allowed = set(range(0, 0x34))
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(sb, va, len(old))
        allowed |= set(range(o, o + len(old)))
    diff = [i for i in range(len(e0b)) if e0b[i] != e0n[i]]
    check(set(diff) <= allowed, f'Entry 0: outside the header, only the five sites differ ({len(diff)} bytes)')

    def rdn(va, k):
        o = pa._e0_vaddr_to_foff(sn, va, k)
        return e0n[o:o + k]
    ins = dis1(rdn(COUNT_SITE, 2), COUNT_SITE)
    check(len(ins) == 1 and ins[0].op_str == 'r2, #0xa', f'{COUNT_SITE:#x}: {ins[0].mnemonic} {ins[0].op_str}')
    lit = struct.unpack('<I', rdn(TABLE_LIT, 4))[0]
    tab = list(struct.unpack('<10I', rdn(lit, 40)))
    check(lit == SEG_VA + 4 and tab == table9 + [SYM_FX6] and len(set(tab)) == 10,
          f'{TABLE_LIT:#x}: the slot table literal points at {lit:#x}: ' + ', '.join(f'{s:#x}' for s in tab))
    ins = dis1(rdn(LOOPER_SITE, 10), LOOPER_SITE)
    txt = [f'{i.mnemonic} {i.op_str}'.strip() for i in ins]
    check(txt == ['mov.w sl, #0', f'b.w #{LOOPER_END:#x}', 'nop'], f'{LOOPER_SITE:#x}: ' + '; '.join(txt))
    a1 = dis1(rdn(TALLY_ADD, 4), TALLY_ADD)
    a2 = dis1(rdn(TALLY_ADDS, 2), TALLY_ADDS)
    end = 0x6300 + 0x88
    check(len(a1) == 1 and a1[0].op_str == 'r1, r0, #0x6300' and len(a2) == 1 and a2[0].op_str == 'r1, #0x88'
          and end == 10 * REC_SIZE, f'{TALLY_ADD:#x}: the tally ends at flow + {end:#x} = 10 x {REC_SIZE:#x}')
    for c, m in allowed_harnesses(new_arc):
        check(c, m)
    rb, cb, nb, slb = emulate_setup(e0b, 9)
    rn, cn, nn, sln = emulate_setup(e0n, 10)
    check(rb[0] and rn[0], f'both reach {STOP:#x} (after the flow objects) with r4 = r7 = flow, r5 = ctx, sb = sl = 0, '
                         f'no error (base pc {rb[1]:#x}, new pc {rn[1]:#x})')
    check(nb == 9 and nn == 10, f'the flow keeps the count: base {nb}, new {nn}')
    slot_b = [c[2] for c in cb if c[0] == 'getChild' and c[1] == 'root' and c[2] in table9]
    slot_n = [c[2] for c in cn if c[0] == 'getChild' and c[1] == 'root' and c[2] in table9 + [SYM_FX6]]
    check(slot_b == table9 and slot_n == table9 + [SYM_FX6],
          'records get their slots in table order: new ' + ', '.join(f'{s:#x}' for s in slot_n))
    check(sln == [f'getChild:{s:#x}' for s in table9 + [SYM_FX6]],
          'each record keeps its slot handle at record+0x30 (record 9: fx.6)')
    looper_b = [c for c in cb if c[0] in ('getChild', 'create') and c[2] in SYM_LOOPER]
    looper_n = [c for c in cn if c[0] in ('getChild', 'create') and c[2] in SYM_LOOPER]
    check(len(looper_b) == 4 and not looper_n, f'the looper\'s objects: base asks for {len(looper_b)}, new for none')
    # the tenth record's calls: everything whose object comes from getChild(root, fx.6)
    fx6 = f'getChild:{SYM_FX6:#x}'

    def strip(calls, tenth):
        out, kids = [], {fx6} if tenth else set()
        loop = {f'getChild:{s:#x}' for s in SYM_LOOPER} | {f'create:{s:#x}' for s in SYM_LOOPER}
        for c in calls:
            if tenth and c[0] == 'getChild' and c[1] == 'root' and c[2] == SYM_FX6:
                continue
            if c[1] in kids or c[1] in loop:
                continue
            if c[0] in ('getChild', 'create') and c[2] in SYM_LOOPER:
                continue
            out.append(c)
        return out
    tenth = [c for c in cn if c[1] == fx6]
    check([c[0] for c in tenth] == ['create', 'bind', 'getParam', 'getChild'] and tenth[0][2] == 0x914,
          'the tenth record gets what the others get: ' + ', '.join(f'{c[0]} {c[2] if isinstance(c[2], str) else hex(c[2])}'
                                                                    for c in tenth))
    sb_, sn_ = strip(cb, False), strip(cn, True)
    check(sb_ == sn_, f'every other DSP call is the same and in the same order ({len(sn_)} calls; base {len(cb)}, '
                      f'new {len(cn)})')
    return ok, msgs


def allowed_harnesses(arc):
    """fx.6 must allow the effect harnesses (Entry 3: the app object's slot records)."""
    e3 = bytes(pa.get_entry_swapped(arc, 3))
    info = pa.parse_entry3_full(e3)
    ms, strings = info['models'], info['strings']
    w = ms[0]['words']
    slots = {}
    for i in range(w[5]):
        r = struct.unpack_from('<8I', e3, w[9] + 32 * i)
        slots[r[2]] = [ms[x]['name'] for x in struct.unpack_from('<%dI' % r[5], e3, r[6])]
    got = slots.get(SYM_FX6, [])
    return [(strings[SYM_FX6] == 'fx.6', f'symbol {SYM_FX6:#x} is {strings[SYM_FX6]}'),
            (all(strings[h] in got for h in SYM_HARNESSES), f'fx.6 allows {", ".join(got)}')]


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    sys.path.insert(0, os.path.join(ROOT, 're'))
    base = os.path.abspath(sys.argv[1])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    e0n, ch, seg, table9 = patch_e0(bytes(pa.get_entry_swapped(arc, 0)))
    out_arc, _, _ = l6ia.rebuild_archive(arc, {0: e0n})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    ok, msgs = check_image(arc, pa.load_l6ia_from_any(out)[0], ch, seg, table9)
    ok &= 'ALL OK' in r.stdout
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
