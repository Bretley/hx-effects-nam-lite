#!/usr/bin/env python3
"""Twelve blocks, test image 2: the app's block records move out of the flow structure into a new zeroed area; the
flow sets up twelve records, on the DSP slots fx.0..8 and fx.13..15, and the looper's record (and the HX looper block)
comes back after them. (Written for sixteen; on the unit, binding a block to fx.9 failed with dspManager.c:719
ERROR_NOT_FOUND. The cause: build.py's Global EQ holds fx.9 and its input gate fx.10 from start-up; fx.11 and fx.12
are free. --slots 14 adds those two; --slots 16 takes all sixteen, for an image built without the Global EQ and the
input gate.)

Why the records move (docs/block-count-findings.md): they sit at the end of the flow (flow + 0xb40, 0x9f4 bytes each,
nine blocks and the looper's in record 9) and the context's own fields follow at flow + 0x6ec8, so they can't grow in
place. There is one flow (a static at 0x282a29e8), so the new area is a fixed address. Every place the app reaches a
record starts from one of a few instructions; each becomes a `bl` (a `b.w` in the one leaf function) to a two- or
three-instruction stub in a new segment that loads the same register with the matching address in the new area, so
the code after it runs unchanged:

  records (start)   allocator 0x280ed416; the amp path 0x280ed466 (start record 6 -> 9); the walks at 0x280ed97e and
                    0x280f0ba8; the per-type tally 0x280f0c22 (fixed end: nine records -> twelve); the DSP budget
                    sum 0x280f0fe4; the flow set-up 0x280f1168
  looper's record   0x280ed4f6 (the allocator's looper path), 0x280ed9fa, 0x280eedea, 0x280eee26, 0x280eee60, and in
                    the flow set-up 0x280f1288, 0x280f12a0, 0x280f12f2
  the count         0x280f9374: movs r2, #9 -> #12
  the slot table    literal 0x280f1414 -> fx.0 .. fx.8, fx.13 .. fx.15 in a new segment

Amps (and amp + cab) start at record 9, so they land on fx.13..15; effects fill from record 0 and reach 9..11 only
when 0..8 are full. The area (13 x 0x9f4 bytes) is a zero segment at 0x29050000, in SDRAM nothing else uses. No change
to the DSP program, Entry 3 or Entry 4.

Limits of this test: the screens draw one block per column and refuse a second block in a column (presets with more
than nine blocks come from tools/preset_send.py); the zone counter at flow + 0xb10 stays 9.

usage: .venv/bin/python tools/blocks12_patch.py BASE.hxf     (BASE: an image without blocks10_patch)
Writes build/<base>_Blocks12.hxf and checks it: only Entry 0 differs, only at the sites (each holding the expected
code before), plus the two appended segments; then, in an ARM emulator (unicorn), the image's own code on the base
and on the new image: the flow set-up (twelve records on their slots in the new area, the looper's objects as before,
the old record area untouched), the allocator (effects 0..11, amps 9..11, the looper's record once), and each
changed walk on the same blocks laid out the old way (count 9) and the new way (count 12), with the same results;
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
from thumb1 import Asm, bl_bytes  # noqa: E402
from blocks10_patch import b_w, API, LOGGERS  # noqa: E402

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
SEG_VA = 0x2904C000            # the stubs and the table (the blocks10 test used this address; the two don't combine)
AREA_VA = 0x29050000           # the records: the blocks, then the looper's
SUFFIX = '_Blocks12'
MAGIC = 0x32314B42             # 'BK12'
N = 12                         # fx.0..8 and fx.13..15: fx.9..12 are named in the slot list but the HX Effects'
                               # DSP program doesn't provide them (on the unit: binding a block to fx.9 fails, dspManager.c:719 NOT_FOUND)
REC0, REC_SIZE, COUNT_OFF = 0xB40, 0x9F4, 0xB14
NEW = AREA_VA                  # record k at NEW + k * REC_SIZE
LOOP = AREA_VA + N * REC_SIZE  # the looper's record
AREA_SIZE = (N + 1) * REC_SIZE
OLD_LOOP = REC0 + 9 * REC_SIZE  # 0x64d4 from the flow
TABLE, TABLE_LIT = 0x280F1A18, 0x280F1414
TABLE9 = [0xFAD, 0xFAE, 0xFAF, 0xFB0, 0xFB1, 0xFB2, 0xFBA, 0xFBB, 0xFBC]
TABLE12 = list(range(0xFAD, 0xFAD + 9)) + [0xFBA, 0xFBB, 0xFBC]    # fx.0 .. fx.8, fx.13 .. fx.15
SYM_LOOPER = (0xF47, 0xF5F, 0xF60, 0xF31)
AMP_FIRST = 9                  # records 9..11: fx.13..15, the amp slots
COUNT_SITE = 0x280F9374
BUDGET_SITE, BUDGET_BACK = 0x280F0FE4, 0x280F0FEE
FLOW_SETUP, STOP = 0x280F1060, 0x280F1430

MD = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)


def stubs():
    """The stub segment: magic, the slot table, then the stubs. Returns (bytes, labels)."""
    a = Asm(SEG_VA)
    a.word('magic', MAGIC)
    a.label('table')
    for s in TABLE12:
        a.data(struct.pack('<I', s))
    lits = {}

    def lit(v):
        if v not in lits:
            lits[v] = f'k{len(lits)}'
        return lits[v]

    def stub(name, sets, movs=()):
        a.label(name)
        for r, v in sets:
            a.ldr_lit(r, lit(v))
        for rd, rm in movs:
            a.mov(rd, rm)
        a.bx(14)
    stub('a1', [(3, NEW)])                                         # allocator: r3 = record 0
    stub('a2', [(3, NEW + AMP_FIRST * REC_SIZE)])                  # amp path: r3 = record 9
    stub('l1', [(2, LOOP - 0x4D4), (4, LOOP - 0x54)])             # looper path: r2 + 0x4f8 = flags, r4 + 0x54 = record
    stub('w1', [(4, NEW - REC0)], movs=[(11, 5)])                  # walk: r4 + 0xb40 = record 0; mov fp, r5
    stub('lr3', [(3, LOOP - 0x4D4)])                               # looper checks: r3 + 0x4d4 = the looper's record
    stub('lr2', [(2, LOOP - 0x54)])                                # r2 + 0x54 = the looper's record
    stub('t1', [(3, NEW - REC0)], movs=[(12, 5)])                  # per-type count: r3 + 0xb40 = record 0; mov ip, r5
    stub('t2', [(1, NEW - REC0 + N * REC_SIZE), (3, NEW - REC0)])  # tally: end after record 15, start at record 0
    stub('s0', [(6, NEW + 0x34)])                                  # flow set-up: r6 = record 0 + 0x34
    stub('s13', [(3, LOOP + 0x2C)])                                # looper set-up: r3 + 4 / + 8 = slot handle fields
    stub('s2', [(6, LOOP - 0x4D4)])                                # looper set-up: r6 + 0x4d4 = the looper's record
    a.label('budget')                                              # leaf function, entered by b.w (lr is live)
    a.ldr_lit(2, lit(REC_SIZE))
    a.ldr_lit(3, lit(NEW - REC0))
    a.muls(1, 2)                                                   # r1 = count * 0x9f4
    a.adds_r(1, 1, 3)                                              # end = start + count * 0x9f4
    at = a.here()
    a.data(b_w(at, BUDGET_BACK))
    a.align4()
    for v, name in lits.items():
        a.word(name, v)
    return a.bytes(), dict(a.labels)


def sites(lab):
    """[(address, stock bytes, new bytes, what)]"""
    def bl(at, name):
        return bl_bytes(at, lab[name])
    nop = bytes.fromhex('00bf')
    return [
        (0x280ED416, bytes.fromhex('06f53463'), bl(0x280ED416, 'a1'), 'allocator: first record'),
        (0x280ED466, bytes.fromhex('44f2f86333440622'), bl(0x280ED466, 'a2') + bytes([AMP_FIRST, 0x22]) + nop,
         f'allocator, amp path: start record 6 -> {AMP_FIRST} (movs r2, #{AMP_FIRST})'),
        (0x280ED4F6, bytes.fromhex('01f5c04201f5c944'), bl(0x280ED4F6, 'l1') + nop + nop, 'allocator, looper path'),
        (0x280ED97E, bytes.fromhex('0c46ab46'), bl(0x280ED97E, 'w1'), 'record walk 0x280ed968: start'),
        (0x280ED9FA, bytes.fromhex('08f5c043'), bl(0x280ED9FA, 'lr3'), '0x280ed968: the looper\'s record'),
        (0x280EEDEA, bytes.fromhex('04f5c043'), bl(0x280EEDEA, 'lr3'), '0x280eedcc: the looper\'s record'),
        (0x280EEE26, bytes.fromhex('04f5c043'), bl(0x280EEE26, 'lr3'), '0x280eee0c: the looper\'s record'),
        (0x280EEE60, bytes.fromhex('04f5c942'), bl(0x280EEE60, 'lr2'), '0x280eee0c: the looper\'s record (arg)'),
        (0x280F0BA8, bytes.fromhex('0346ac46'), bl(0x280F0BA8, 't1'), 'per-type count 0x280f0b8c: start'),
        (0x280F0C22, bytes.fromhex('00f5b341'), bl(0x280F0C22, 't2'), f'tally: start and end ({N} records)'),
        (0x280F0C2A, bytes.fromhex('1431'), nop, 'tally: (end, was + 0x14)'),
        (0x280F0C2C, bytes.fromhex('0346'), nop, 'tally: (start, was mov r3, r0)'),
        (BUDGET_SITE, bytes.fromhex('40f6f412034602fb0101'), b_w(BUDGET_SITE, lab['budget']) + nop * 3,
         'DSP budget sum 0x280f0fdc: start and end'),
        (0x280F1168, bytes.fromhex('04f67436'), bl(0x280F1168, 's0'), 'flow set-up: first record'),
        (0x280F1288, bytes.fromhex('04f5ca43'), bl(0x280F1288, 's13'), 'looper set-up: slot handle field'),
        (0x280F12A0, bytes.fromhex('04f5c046'), bl(0x280F12A0, 's2'), 'looper set-up: the looper\'s record'),
        (0x280F12F2, bytes.fromhex('04f5ca43'), bl(0x280F12F2, 's13'), 'looper set-up: second handle field'),
        (COUNT_SITE, bytes.fromhex('0922'), bytes([N, 0x22]), f'the block count passed to the flow set-up: {N}'),
        (TABLE_LIT, struct.pack('<I', TABLE), struct.pack('<I', lab['table']), 'the slot table literal: fx.0 .. fx.8, fx.13 .. fx.15'),
    ]


def patch_e0(e0):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)
    for va, size in ((SEG_VA, 0x1000), (AREA_VA, AREA_SIZE)):
        if any(s[3] < va + size and va < s[3] + s[2] for s in segs):
            sys.exit(f'blocks12_patch: {va:#x} is already used by a segment')
    seg, lab = stubs()
    ch = sites(lab)
    for va, old, new, what in ch:
        assert len(old) == len(new), what
        o = pa._e0_vaddr_to_foff(segs, va, len(old))
        if bytes(e0[o:o + len(old)]) != old:
            sys.exit(f'blocks12_patch: unexpected bytes at {va:#x} ({what}): {bytes(e0[o:o + len(old)]).hex()}')
        e0[o:o + len(new)] = new
    out = add_segment(bytes(e0), SEG_VA, seg)
    out = add_segment(out, AREA_VA, bytes(AREA_SIZE))
    return out, ch, seg, lab


# ---- checks --------------------------------------------------------------------------------------------------------

FLOW, CTX, APIOBJ, STACK, END = 0x28800000, 0x28810000, 0x28820000, 0x20180000, 0x28830000


class Emu:
    """The image's Entry 0 loaded in unicorn, with stand-ins for some functions."""

    def __init__(self, e0):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
        from unicorn import arm_const as A
        self.A = A
        self.HOOK = UC_HOOK_CODE
        self.mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for lo, hi in ((0x10000000, 0x10100000), (0x20000000, 0x20200000), (0x28000000, 0x29100000)):
            self.mu.mem_map(lo, hi - lo)
        for s in pa._parse_e0_segments_any(e0):
            self.mu.mem_write(s[3], bytes(e0[s[1]:s[1] + s[2]]))
        self.mu.mem_write(END, b'\x00\xbf\x00\xbf')
        self.log = []

    def stub(self, addr, fn):
        A = self.A

        def h(uc, a, size, d):
            r = [uc.reg_read(x) for x in (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3)]
            uc.reg_write(A.UC_ARM_REG_R0, fn(uc, r) or 0)
            uc.reg_write(A.UC_ARM_REG_PC, uc.reg_read(A.UC_ARM_REG_LR))
        self.mu.hook_add(self.HOOK, h, begin=addr, end=addr)

    def quiet(self, *addrs):
        for a in addrs:
            self.stub(a, lambda uc, r: 0)

    def call(self, fn, *args):
        A = self.A
        regs = (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3)
        for r, v in zip(regs, args):
            self.mu.reg_write(r, v)
        self.mu.reg_write(A.UC_ARM_REG_SP, STACK - 0x100)
        self.mu.reg_write(A.UC_ARM_REG_LR, END | 1)
        self.mu.emu_start(fn | 1, END, count=2_000_000)
        return self.mu.reg_read(A.UC_ARM_REG_R0)

    def w32(self, a, v):
        self.mu.mem_write(a, struct.pack('<I', v))

    def r32(self, a):
        return struct.unpack('<I', bytes(self.mu.mem_read(a, 4)))[0]

    def w8(self, a, v):
        self.mu.mem_write(a, bytes([v]))


def rec_va(new, k):
    """Record k's address: the new area, or the flow's old one."""
    if k == 'loop':
        return LOOP if new else FLOW + OLD_LOOP
    return (NEW if new else FLOW + REC0) + k * REC_SIZE


def layout(emu, new, blocks, looper=None):
    """Write blocks {record: (flags, type, word0, extra {offset: value})} the old way or the new way."""
    emu.w8(FLOW + COUNT_OFF, N if new else 9)
    for k, (flags, typ, w0, extra) in blocks.items():
        r = rec_va(new, k)
        emu.w32(r, w0)
        emu.w32(r + 0x24, flags)
        emu.w8(r + 0x28, typ)
        for off, v in extra.items():
            emu.w32(r + off, v)
    if looper:
        r = rec_va(new, 'loop')
        emu.w32(r, looper[2])
        emu.w32(r + 0x24, looper[0])
        emu.w8(r + 0x28, looper[1])


def check_setup(e0b, e0n):
    """The flow set-up on both images: (messages)."""
    from blocks10_patch import emulate_setup
    out = []
    rb, cb, nb, _ = emulate_setup(e0b, 9)
    rn, cn, nn, _ = emulate_setup(e0n, N)
    out.append((rb[0] and rn[0], f'flow set-up: both reach {STOP:#x} with r4 = r7 = flow, r5 = ctx, sb = sl = 0 '
                                 f'(base pc {rb[1]:#x}, new pc {rn[1]:#x})'))
    out.append((nb == 9 and nn == N, f'flow set-up: the flow keeps the count: base {nb}, new {nn}'))
    sb = [c[2] for c in cb if c[0] == 'getChild' and c[1] == 'root' and c[2] in TABLE12]
    sn = [c[2] for c in cn if c[0] == 'getChild' and c[1] == 'root' and c[2] in TABLE12]
    out.append((sb == TABLE9 and sn == TABLE12, 'flow set-up: records get slots in table order: ' +
                ', '.join(f'{s:#x}' for s in sn)))
    lb = [c for c in cb if c[0] in ('getChild', 'create') and c[2] in SYM_LOOPER]
    ln = [c for c in cn if c[0] in ('getChild', 'create') and c[2] in SYM_LOOPER]
    out.append((len(lb) == 4 and [c[0] for c in ln] == [c[0] for c in lb] and [c[2] for c in ln] == [c[2] for c in lb],
                f'flow set-up: the looper\'s objects asked for as on the base ({len(ln)})'))

    def per_record(calls):
        slots = {f'getChild:{s:#x}' for s in TABLE12}
        return {h: [c[0] for c in calls if c[1] == h] for h in slots if any(c[1] == h for c in calls)}

    def strip(calls):
        slots = {f'getChild:{s:#x}' for s in TABLE12}
        return [c for c in calls if c[1] not in slots and not (c[0] == 'getChild' and c[1] == 'root'
                                                                 and c[2] in TABLE12)]
    pb, pn = per_record(cb), per_record(cn)
    kinds = set(map(tuple, pb.values()))
    out.append((len(pn) == N and len(kinds) == 1 and set(map(tuple, pn.values())) == kinds,
                f'flow set-up: each of the {len(pn)} records gets what each of the base\'s nine gets: '
                f'{", ".join(next(iter(kinds)))}'))
    out.append((len(strip(cb)) == len(strip(cn)) and [c[0] for c in strip(cb)] == [c[0] for c in strip(cn)],
                f'flow set-up: every other call the same, in the same order ({len(strip(cn))})'))
    out.append(_setup_memory(e0n))
    return out


def _setup_memory(e0n):
    """Run the new set-up once more and look at memory: slot handles at new record + 0x30, the old area untouched."""
    emu = Emu(e0n)
    A = emu.A
    emu.mu.mem_write(CTX, struct.pack('<4I', 0, 0, 0, APIOBJ))
    n = [0]
    names = {0x51000000: 'root'}

    def api(name):
        def fn(uc, r):
            if name in ('getChild', 'getParam', 'create'):
                n[0] += 1
                h = 0x60000000 + n[0]
                names[h] = f'{name}:{r[2]:#x}'
                uc.mem_write(r[3], struct.pack('<I', h))
            return 0
        return fn
    for a, name in API.items():
        emu.stub(a, api(name))
    emu.quiet(*LOGGERS)
    sp = STACK - 0x100
    emu.mu.mem_write(sp, struct.pack('<I', N))
    emu.mu.reg_write(A.UC_ARM_REG_SP, sp)
    for r, v in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3), (CTX, FLOW, 0, 0x51000000)):
        emu.mu.reg_write(r, v)
    emu.mu.reg_write(A.UC_ARM_REG_LR, END | 1)
    emu.mu.emu_start(FLOW_SETUP | 1, STOP, count=2_000_000)
    slots = [names.get(emu.r32(NEW + k * REC_SIZE + 0x30), '?') for k in range(N)]
    loop_h = names.get(emu.r32(LOOP + 0x30), '?')
    old = bytes(emu.mu.mem_read(FLOW + REC0, 10 * REC_SIZE))
    good = (slots == [f'getChild:{s:#x}' for s in TABLE12] and loop_h == 'getChild:0xf47' and not any(old))
    return (good, f'flow set-up, memory: record k\'s slot handle at new record k + 0x30 (table order), the looper\'s at '
                  f'{LOOP + 0x30:#x} ({loop_h}), the old record area all zero ({"yes" if not any(old) else "NO"})')


def check_alloc(e0n):
    """The allocator on the new image: effects take 0..15, amps 13..15, the looper its record once."""
    out = []

    def run(seq, pre=()):
        emu = Emu(e0n)
        emu.quiet(*LOGGERS)
        emu.stub(0x280ED258, lambda uc, r: 0)      # the record binder (ids, clears)
        emu.w8(FLOW + COUNT_OFF, N)
        for k in pre:
            emu.w32(NEW + k * REC_SIZE + 0x24, 1)
        got = []
        for typ in seq:
            r = emu.call(0x280ED4BC, CTX, FLOW, typ)    # cmp r2, #0x16; push {r4, lr}; ...
            if r == 0:
                got.append(None)
            elif r == LOOP:
                got.append('loop')
            else:
                k, rem = divmod(r - NEW, REC_SIZE)
                got.append(k if rem == 0 and 0 <= k < N else hex(r))
        return got
    g = run([1] * (N + 1))
    out.append((g == list(range(N)) + [None], f'allocator: {N + 1} effects -> records {g}'))
    amps = list(range(AMP_FIRST, N))
    g = run([0x11] * (len(amps) + 1))
    out.append((g == amps + [None], f'allocator: {len(amps) + 1} amps -> {g}'))
    g = run([0x11, 1, 1], pre=range(AMP_FIRST))
    out.append((g == amps, f'allocator: records 0..{AMP_FIRST - 1} in use, an amp then two effects -> {g}'))
    g = run([0x16, 0x16, 1])
    out.append((g == ['loop', None, 0], f'allocator: the looper twice, then an effect -> {g}'))
    return out


def check_walks(e0b, e0n):
    """Each changed walk on the same blocks, laid out the old way (base) and the new way (new)."""
    out = []
    blocks = {0: (1, 1, 0xA0, {0x44: 7}), 3: (3, 0x17, 0xA3, {0x44: 11, 0x54: 0x620}), 5: (0, 1, 0xA5, {0x44: 99}),
              8: (1, 0x11, 0xA8, {0x44: 13, 0x54: 0x60B})}
    loop = (1, 0x16, 0xBB)

    def emu_for(e0, new):
        emu = Emu(e0)
        emu.quiet(*LOGGERS)
        layout(emu, new, blocks, loop)
        return emu

    # 0x280ed968: visits each in-use record's word 0, then the looper's (when asked)
    res = {}
    for name, e0, new in (('base', e0b, False), ('new', e0n, True)):
        emu = emu_for(e0, new)
        seen = []
        emu.stub(0x280F5208, lambda uc, r, seen=seen: seen.append(r[1]) or 0)
        emu.stub(0x280ED8E8, lambda uc, r: 0)
        emu.call(0x280ED968, CTX, FLOW, 1)
        res[name] = seen
    out.append((res['base'] == res['new'] == [0xA0, 0xA3, 0xA8, 0xBB],
                f'walk 0x280ed968: base visits {[hex(x) for x in res["base"]]}, new {[hex(x) for x in res["new"]]}'))

    # 0x280eedcc: the looper's word 0
    res = {}
    for name, e0, new in (('base', e0b, False), ('new', e0n, True)):
        emu = emu_for(e0, new)
        emu.stub(0x280F8ED0, lambda uc, r: uc.mem_write(r[2], struct.pack('<I', FLOW)) or 0)
        p1, p2 = STACK - 0x400, STACK - 0x3F0
        emu.call(0x280EEDCC, CTX, p1, p2)
        res[name] = (emu.r32(p1), emu.r32(p2))
    out.append((res['base'] == res['new'] == (0xBB, FLOW),
                f'0x280eedcc: looper word 0 / flow: base {tuple(map(hex, res["base"]))}, new {tuple(map(hex, res["new"]))}'))

    # 0x280eee0c: passes the looper's record to 0x280edcec
    res = {}
    for name, e0, new in (('base', e0b, False), ('new', e0n, True)):
        emu = emu_for(e0, new)
        emu.stub(0x280F8ED0, lambda uc, r: uc.mem_write(r[2], struct.pack('<I', FLOW)) or 0)
        emu.stub(0x280F48E8, lambda uc, r: uc.mem_write(r[2], struct.pack('<2I', 1, 2)) or 0)
        got = []
        emu.stub(0x280EDCEC, lambda uc, r, got=got: got.append(r[2]) or 0)
        arg = STACK - 0x500
        emu.mu.mem_write(arg, struct.pack('<2I', 0x0305, 9))
        ptr = STACK - 0x480
        emu.call(0x280EEE0C, CTX, arg, ptr)
        res[name] = got
    out.append((res['base'] == [FLOW + OLD_LOOP] and res['new'] == [LOOP],
                f'0x280eee0c: the looper record passed on: base {[hex(x) for x in res["base"]]}, '
                f'new {[hex(x) for x in res["new"]]}'))

    # 0x280f0b8c (per-type count and tally) and 0x280f0fdc (budget): the flow fields they write
    res = {}
    for name, e0, new in (('base', e0b, False), ('new', e0n, True)):
        emu = emu_for(e0, new)
        emu.call(0x280F0B8C, FLOW)
        emu.call(0x280F0FDC, FLOW)
        res[name] = bytes(emu.mu.mem_read(FLOW + 0xAD0, 0x40))
    out.append((res['base'] == res['new'] and any(res['new']),
                'per-type count, tally and budget (0x280f0b8c, 0x280f0fdc): the same flow fields '
                f'(flow+0xad0..0xb10: {res["new"].hex()[:48]}...)'))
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
          'only Entry 0 differs from the base (no change to the DSP program, Entry 3 or Entry 4)')
    e0b, e0n = bytes(pa.get_entry_swapped(base_arc, 0)), bytes(pa.get_entry_swapped(new_arc, 0))
    sb, sn = pa._parse_e0_segments_any(e0b), pa._parse_e0_segments_any(e0n)
    check(len(sn) == len(sb) + 2 and sn[:-2] == list(sb) and sn[-2][3] == SEG_VA and sn[-1][3] == AREA_VA
          and e0n[sn[-2][1]:sn[-2][1] + sn[-2][2]] == seg and sn[-1][2] == AREA_SIZE
          and not any(e0n[sn[-1][1]:sn[-1][1] + AREA_SIZE]),
          f'Entry 0: the base\'s segments in place, plus the stubs at {SEG_VA:#x} ({len(seg)} bytes) and the zeroed '
          f'records at {AREA_VA:#x} ({AREA_SIZE:#x} bytes)')
    allowed = set(range(0, 0x34))
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(sb, va, len(old))
        allowed |= set(range(o, o + len(old)))
    diff = [i for i in range(len(e0b)) if e0b[i] != e0n[i]]
    check(set(diff) <= allowed, f'Entry 0: outside the header, only the {len(ch)} sites differ ({len(diff)} bytes)')
    for va, old, new, what in ch:
        if va == TABLE_LIT:
            continue
        o = pa._e0_vaddr_to_foff(sn, va, len(new))
        ins = list(MD.disasm(e0n[o:o + len(new)], va))
        txt = '; '.join(f'{i.mnemonic} {i.op_str}'.strip() for i in ins)
        good = sum(i.size for i in ins) == len(new)
        if new[:2] != bytes([N, 0x22]) and set(new) != {0x00, 0xBF}:
            first = ins[0]
            good &= first.mnemonic in ('bl', 'b.w') and int(first.op_str[1:], 16) in lab.values()
        check(good, f'{va:#x} {what}: {txt}')
    code = list(MD.disasm(seg[lab['a1'] - SEG_VA:], lab['a1']))
    bad = [i for i in code if i.mnemonic.startswith('bl') or (i.mnemonic == 'b.w' and i.op_str != f'#{BUDGET_BACK:#x}')]
    check(not bad, f'the stubs call nothing; the budget stub returns by b.w {BUDGET_BACK:#x}')
    for c, m in check_setup(e0b, e0n):
        check(c, m)
    for c, m in check_alloc(e0n):
        check(c, m)
    for c, m in check_walks(e0b, e0n):
        check(c, m)
    return ok, msgs


def configure(slots):
    """12 (default): fx.0..8 + fx.13..15; 14: + fx.11, fx.12 (free beside the Global EQ in fx.9 and the input gate in
    fx.10); 16: every slot (only for an image without the Global EQ and the input gate)."""
    global N, TABLE12, AMP_FIRST, LOOP, AREA_SIZE, SUFFIX, MAGIC
    extra = {12: [], 14: [0xFB8, 0xFB9], 16: [0xFB6, 0xFB7, 0xFB8, 0xFB9]}[slots]
    TABLE12 = list(range(0xFAD, 0xFAD + 9)) + extra + [0xFBA, 0xFBB, 0xFBC]
    N, AMP_FIRST = len(TABLE12), len(TABLE12) - 3
    LOOP, AREA_SIZE = AREA_VA + N * REC_SIZE, (N + 1) * REC_SIZE
    SUFFIX, MAGIC = f'_Blocks{N}', struct.unpack('<I', b'BK' + str(N).encode())[0]


def main():
    argv = sys.argv[1:]
    if '--slots' in argv:
        k = argv.index('--slots')
        configure(int(argv[k + 1]))
        del argv[k:k + 2]
    if len(argv) != 1 or argv[0] in ('-h', '--help'):
        sys.exit(__doc__)
    sys.argv[1:] = argv
    sys.path.insert(0, os.path.join(ROOT, 're'))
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
