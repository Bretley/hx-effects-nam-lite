#!/usr/bin/env python3
"""NAM capture names: NAM A2 Lite's Model knob shows the User IR slot's name instead of its number.

A user's request (2026-12-05). Model, NAM's first knob, picks the User IR slot holding the capture; its value showed
the slot number. The firmware already names IR slots, but only for IR blocks.

How (study: HANDOVER "NAM capture names"). Each screen that shows a block parameter formats its value as text with
0x28113528 into a 17-byte buffer and draws it with 0x2808f2a4 (r0 = screen, r1 = line or column, r2 = the text).
Three of them also have an IR-name path for an IR block's first parameter (block type 0x0b): value - 1 is the slot
index, 0x280aa6a8 says whether the slot holds an IR, 0x280aa6f8 gives a pointer to its record, whose name is the
record's first string; an empty slot shows "<EMPTY>" (0x2809edbc). The value-text draw of each is hooked (SITES):
  1. 0x2808ab2e in 0x2808a830 (fsSpillView.c): value sp + 0x38, block info sp + 0xbc, knob index fp
  2. 0x2807aebe in 0x2807a7dc (fsModelEditUI.c): value sp + 0x30, block info sp + 0xdc, knob index fp
  3. 0x280a4d0a in 0x280a4b74 (fsPedalEditView.c): value sp + 0x1c, block info sp + 0xac, parameter index r4
(The value struct: type byte, then the value; the block info, from 0x281114bc: model id at + 1, type at + 0xc.)
Image 1 hooked only site 1: never called on the HX Effects. Image 2 added site 2: called, but the first knob it saw
was the Mixer's (model 799), with NAM selected. Image 3 adds site 3 and a log.

Each hook:
  - logs the call (LOG_N entries in a ring: site, index, label[0:2], model, value, the text's first 4 bytes);
  - when the index is 0, the parameter's label is "Model" (only NAM A2 Lite's Model has it: checked in Entry 3;
    image 3 showed the block info naming the Mixer while NAM's knobs were drawn) and the value is 1..128: replaces the text with the slot's name (MAX_CHARS characters at most) or "<EMPTY>";
  - in every other case leaves the text alone;
then goes on to 0x2808f2a4 with r0..r7 and lr as they were, so the draw happens as stock.
Display only: presets, the knob's value, the capture loading and the sound are untouched.

State for the USB memory window (tools/memwin.py peek SEG_VA 0x220): 'NAMN', calls per site (3 words), names
written, empties written, log count; then the log (16 bytes per entry: site, index, label[0:2], model, value, text[0:4]).

usage: .venv/bin/python tools/namnames_patch.py BASE.hxf
       .venv/bin/python tools/namnames_patch.py --show PEEK.txt     decode a memwin peek of SEG_VA 0x220
Writes build/<base>_NamNames.hxf and checks it: only Entry 0 differs, only the three calls' 4 bytes outside its
header and the new segment; each hook runs in an ARM emulator (unicorn) through every case above; every archive
checksum holds (tools/l6ia_verify.py).
"""
import hashlib
import os
import re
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
SEG_VA = 0x29043000                  # Master Volume 0x29040000, combo 0x29041000, Global EQ 0x29042000
SUFFIX = '_NamNames'
MAGIC = 0x4E4D414E                   # 'NAMN'
DRAW_TEXT = 0x2808F2A4
# (the bl 0x2808f2a4 drawing the value text, value struct, block info, where the index is, the text's offset,
#  the parameter's label: the parameter info (filled by the formatter) + 0x10)
SITES = [(0x2808AB2E, 0x38, 0xBC, 'fp', 0x48, 0xA0),          # fsSpillView.c
         (0x2807AEBE, 0x30, 0xDC, 'fp', 0x54, 0xC0),          # fsModelEditUI.c
         (0x280A4D0A, 0x1C, 0xAC, 'r4', 0x38, 0x90)]          # fsPedalEditView.c
LABEL = b'Model'                                     # only NAM A2 Lite's Model is labelled so (checked in Entry 3)
IR_USED, IR_RECORD = 0x280AA6A8, 0x280AA6F8          # (index) -> > 0 when the slot holds an IR; (index, &ptr) -> 0
EMPTY_STR = 0x2809EDBC                               # "<EMPTY>"
MAX_CHARS = 9                                        # the knob's text space holds 8 to 10 characters (user)
NAM_DISPLAY = 'NAM A2 Lite'
# state
S_MAGIC, S_CALLS, S_NAMED, S_EMPTY, S_LOGN = 0, 4, 16, 20, 24
LOG_OFF, LOG_N, LOG_SZ = 0x20, 32, 16
STATE_LEN = LOG_OFF + LOG_N * LOG_SZ
FRAME = 9 * 4                                         # push {r0-r7, lr}


def nam_ids(arc):
    info = pa.parse_entry3_full(bytes(pa.get_entry_swapped(arc, 3)))
    ms = info['models'].items() if isinstance(info['models'], dict) else enumerate(info['models'])
    return sorted(mid for mid, m in ms if m and m.get('displayName') == NAM_DISPLAY)


def labelled(arc):
    """Model ids with a parameter whose displayName or displayNameShort is LABEL."""
    info = pa.parse_entry3_full(bytes(pa.get_entry_swapped(arc, 3)))
    ms = info['models'].items() if isinstance(info['models'], dict) else enumerate(info['models'])
    out = set()
    for mid, m in ms:
        for prm in (m or {}).get('params', []):
            names = {prm.get('displayName'), prm.get('displayNameShort')}
            meta = prm.get('meta')
            if isinstance(meta, dict):
                names |= {meta.get('displayName'), meta.get('displayNameShort')}
            if LABEL.decode() in names:
                out.add(mid)
    return sorted(out)


def segment(ids):
    """(bytes, {name: address}) of the new segment."""
    assert 1 <= len(ids) <= 2
    a = Asm(SEG_VA)
    a.word('magic', MAGIC)
    a.data(bytes(STATE_LEN - 4))

    def bump(word):
        a.ldr_lit(3, 'state_addr')
        a.ldr(0, 3, word)
        a.adds_i(0, 1)
        a.str(0, 3, word)

    def load_u32(rd, rbase, off, tmp):
        """rd = the little-endian word at rbase + off (unaligned), byte by byte; rd, rbase and tmp all differ."""
        assert len({rd, rbase, tmp}) == 3
        a.ldrb(rd, rbase, off)
        for k in (1, 2, 3):
            a.ldrb(tmp, rbase, off + k)
            a.lsls_i(tmp, tmp, 8 * k)
            a.orrs(rd, tmp)

    def hook(k, value_off, info_off, idx, label_off):
        p = f's{k}_'
        a.label(p + 'hook')                  # bl from the site: r0 screen, r1 line/column, r2 text; lr = the site + 5
        a.push(0, 1, 2, 3, 4, 5, 6, 7, 'lr')
        a.mov(4, 13)
        a.adds_i(4, FRAME)                   # r4 = the drawing routine's sp
        bump(S_CALLS + 4 * k)
        if idx == 'fp':
            a.mov(6, 11)                     # r6 = the knob / parameter index
        else:
            a.ldr_sp(6, 16)                  # the saved r4
        a.movs_r(5, 4)
        a.adds_i(5, info_off)
        load_u32(7, 5, 1, 1)                 # r7 = the block's model id
        a.movs_r(5, 4)
        a.adds_i(5, value_off)
        load_u32(0, 5, 1, 1)
        a.movs_r(5, 0)                       # r5 = the value
        # the log entry: [n % LOG_N]
        a.ldr_lit(3, 'state_addr')
        a.ldr(0, 3, S_LOGN)
        a.adds_i(0, 1)
        a.str(0, 3, S_LOGN)
        a.subs_i(0, 1)
        a.lsls_i(0, 0, 32 - 5)               # % 32
        a.lsrs_i(0, 0, 32 - 5 - 4)           # * 16
        a.ldr_lit(3, 'log_addr')
        a.adds_r(3, 3, 0)
        a.movs_i(0, k + 1)
        a.strb(0, 3, 0)
        a.strb(6, 3, 1)
        a.movs_r(1, 4)
        a.adds_i(1, label_off)
        a.ldrb(0, 1, 0)                      # the label's first two letters
        a.strb(0, 3, 2)
        a.ldrb(0, 1, 1)
        a.strb(0, 3, 3)
        a.str(7, 3, 4)
        a.str(5, 3, 8)
        a.ldr_sp(2, 8)                       # the text
        for j in range(4):
            a.ldrb(0, 2, j)
            a.strb(0, 3, 12 + j)
        # NAM's Model: the first parameter, labelled "Model" (the block info's model is not reliable: on the
        # HX Effects' edit screen it named the Mixer while NAM's knobs were drawn)
        a.cmp_i(6, 0)
        a.bcc('ne', p + 'out')
        a.movs_r(0, 4)
        a.adds_i(0, label_off)
        for j, c in enumerate(LABEL + b'\0'):
            a.ldrb(1, 0, j)
            a.cmp_i(1, c)
            a.bcc('ne', p + 'out')
        a.cmp_i(5, 1)
        a.bcc('lo', p + 'out')
        a.cmp_i(5, 128)
        a.bcc('hi', p + 'out')
        a.subs_i(5, 1)                       # r5 = the slot index
        a.movs_r(0, 5)
        a.bl(IR_USED)
        a.cmp_i(0, 0)
        a.bcc('le', p + 'empty')
        a.sub_sp(8)
        a.movs_i(0, 0)
        a.str_sp(0, 0)
        a.movs_r(0, 5)
        a.mov(1, 13)
        a.bl(IR_RECORD)
        a.ldr_sp(1, 0)                       # r1 = the slot's record: its name first
        a.add_sp(8)
        a.cmp_i(0, 0)
        a.bcc('lt', p + 'out')
        a.cmp_i(1, 0)
        a.bcc('eq', p + 'out')
        a.movs_r(6, 1)
        bump(S_NAMED)
        a.movs_r(1, 6)
        a.b(p + 'copy')
        a.label(p + 'empty')
        bump(S_EMPTY)
        a.ldr_lit(1, 'empty_str')
        a.label(p + 'copy')                  # r1 = the text to show: at most MAX_CHARS characters, then a NUL
        a.ldr_sp(2, 8)
        a.movs_i(3, MAX_CHARS)
        a.label(p + 'copy_loop')
        a.ldrb(0, 1, 0)
        a.strb(0, 2, 0)
        a.cmp_i(0, 0)
        a.bcc('eq', p + 'out')
        a.adds_i(1, 1)
        a.adds_i(2, 1)
        a.subs_i(3, 1)
        a.bcc('ne', p + 'copy_loop')
        a.movs_i(0, 0)
        a.strb(0, 2, 0)
        a.label(p + 'out')                   # on to 0x2808f2a4 with r0..r7 as they came and lr = the caller's
        a.ldr_sp(3, 32)
        a.mov(14, 3)
        a.ldr_lit(3, 'draw')
        a.str_sp(3, 32)
        a.pop(0, 1, 2, 3, 4, 5, 6, 7, 'pc')

    for k, (site, value_off, info_off, idx, _, label_off) in enumerate(SITES):
        hook(k, value_off, info_off, idx, label_off)
    a.align4()
    a.word('state_addr', SEG_VA)
    a.word('log_addr', SEG_VA + LOG_OFF)
    a.word('empty_str', EMPTY_STR)
    a.word('draw', DRAW_TEXT | 1)
    return a.bytes(), dict(a.labels)


def changes(ids):
    seg, lab = segment(ids)
    return [(site, bl_bytes(site, DRAW_TEXT), bl_bytes(site, lab[f's{k}_hook']),
             f'site {k + 1}: the value text goes through hook {k + 1}') for k, (site, *_) in enumerate(SITES)], seg, lab


def patch_e0(e0, ids):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)
    if any(s[3] <= SEG_VA < s[3] + s[2] or SEG_VA <= s[3] < SEG_VA + 0x1000 for s in segs):
        sys.exit(f'namnames_patch: {SEG_VA:#x} is taken in the base')
    ch, seg, lab = changes(ids)
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(segs, va, len(old))
        if bytes(e0[o:o + len(old)]) != old:
            sys.exit(f'namnames_patch: unexpected bytes at {va:#x} ({what}): {bytes(e0[o:o + len(old)]).hex()}')
        e0[o:o + len(new)] = new
    return add_segment(bytes(e0), SEG_VA, seg), ch, seg, lab


def show(state):
    """The state (bytes from SEG_VA) as text."""
    w = struct.unpack_from('<7I', state)
    out = [f'magic {state[:4]!r}, calls per site {w[1:4]}, names {w[4]}, empties {w[5]}, log count {w[6]}']
    n = w[6]
    for i in range(max(0, n - LOG_N), n):
        e = state[LOG_OFF + LOG_SZ * (i % LOG_N):][:LOG_SZ]
        site, idx, model, value = e[0], e[1], *struct.unpack_from('<2I', e, 4)
        out.append(f'  #{i:4d} site {site} index {idx:3d} label {bytes(e[2:4])!r:8} model {model:5d} '
                   f'value {value:#010x} ({value}) '
                   f'text {bytes(e[12:16]).split(bytes(1))[0]!r}')
    return '\n'.join(out)


# ---- checks --------------------------------------------------------------------------------------------------------

def emulate(seg, lab, ids):
    """Run each hook on an emulated Cortex-M (unicorn), in its own routine's frame: [(ok, message)]."""
    res = []
    for k, (site, *_) in enumerate(SITES):
        res += [(c, f'hook {k + 1} ({site:#x}): {m}') for c, m in emulate_site(seg, lab, ids, k)]
    return res


def emulate_site(seg, lab, ids, k):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                                   UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
                                   UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)
    site, value_off, info_off, idx_reg, text_off, label_off = SITES[k]
    entry, ret = lab[f's{k}_hook'], site + 4
    STACK, RECS = 0x80000, 0x40000             # the drawing routine's sp; the IR slot records (112 bytes each)
    TEXT = STACK + text_off
    NAM = ids[0]
    names = {0: b'Plexi Crunch', 2: b'A very long capture name that goes on', 5: b''}   # slot index -> name

    class M:
        def __init__(self, rec_ret=0):
            mu = self.mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            mu.mem_map(SEG_VA, 0x1000)
            mu.mem_write(SEG_VA, seg)
            mu.mem_map(0, 0x100000)
            for pg in {DRAW_TEXT & ~0xFFF, IR_USED & ~0xFFF, EMPTY_STR & ~0xFFF, site & ~0xFFF}:
                mu.mem_map(pg, 0x1000)
            mu.mem_write(EMPTY_STR, b'<EMPTY>\0')
            for at in (IR_USED, IR_RECORD):
                mu.mem_write(at, struct.pack('<H', 0x4770))                  # bx lr; results set by the hooks below
            for i, n in names.items():
                mu.mem_write(RECS + 112 * i, n + b'\0')
            self.calls = []

            def on_used(uc, a, s, d):
                i = uc.reg_read(UC_ARM_REG_R0)
                self.calls.append(('used', i))
                uc.reg_write(UC_ARM_REG_R0, 1 if i in names else 0)

            def on_rec(uc, a, s, d):
                i, p = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
                self.calls.append(('record', i))
                uc.mem_write(p, struct.pack('<I', RECS + 112 * i))
                uc.reg_write(UC_ARM_REG_R0, rec_ret & 0xFFFFFFFF)
            mu.hook_add(UC_HOOK_CODE, on_used, begin=IR_USED, end=IR_USED)
            mu.hook_add(UC_HOOK_CODE, on_rec, begin=IR_RECORD, end=IR_RECORD)

        def state(self):
            return bytes(self.mu.mem_read(SEG_VA, STATE_LEN))

        def run(self, model, value, index=0, text=b'12', vtype=2, label=LABEL):
            mu = self.mu
            mu.mem_write(STACK, bytes(0x100))
            mu.mem_write(STACK + value_off, struct.pack('<BI', vtype, value & 0xFFFFFFFF))
            mu.mem_write(STACK + info_off, struct.pack('<BI', 1, model))
            mu.mem_write(STACK + label_off, (label + bytes(8))[:8])
            mu.mem_write(TEXT, text + b'\0')
            mu.mem_write(TEXT + 17, b'\xAA' * 8)                                 # past the 17-byte buffer
            regs = {UC_ARM_REG_R0: 0x1000, UC_ARM_REG_R1: 4, UC_ARM_REG_R2: TEXT, UC_ARM_REG_R3: 0x33,
                    UC_ARM_REG_R4: 0x44, UC_ARM_REG_R5: 0x55, UC_ARM_REG_R6: 0x66, UC_ARM_REG_R7: 0x77,
                    UC_ARM_REG_R8: 0x88, UC_ARM_REG_R9: 0x99, UC_ARM_REG_R10: 0xAA, UC_ARM_REG_R11: 0xBB}
            regs[UC_ARM_REG_R11 if idx_reg == 'fp' else UC_ARM_REG_R4] = index
            for r, x in regs.items():
                mu.reg_write(r, x)
            mu.reg_write(UC_ARM_REG_SP, STACK)
            mu.reg_write(UC_ARM_REG_LR, ret | 1)
            mu.emu_start(entry | 1, DRAW_TEXT, count=3000)
            pc = mu.reg_read(UC_ARM_REG_PC)
            kept = (pc == DRAW_TEXT and mu.reg_read(UC_ARM_REG_SP) == STACK
                    and mu.reg_read(UC_ARM_REG_LR) == ret | 1
                    and all(mu.reg_read(r) == x for r, x in regs.items()))
            out = bytes(mu.mem_read(TEXT, 17)).split(b'\0')[0]
            spill = bytes(mu.mem_read(TEXT + 17, 8)) == b'\xAA' * 8
            return out, kept and spill

    res = []
    cut = lambda b: b[:MAX_CHARS]  # noqa: E731
    m = M()
    t, ok = m.run(NAM, 1)
    res.append((t == cut(b'Plexi Crunch') and ok, f'NAM, Model 1 (slot index 0 holds "Plexi Crunch"): shows {t!r}, '
                                                  f'then draws as stock (registers, sp, lr kept)'))
    t, ok = m.run(NAM, 3)
    res.append((t == cut(b'A very long capture') and ok and len(t) == MAX_CHARS,
                f'a long name is cut to {MAX_CHARS} characters, nothing written past the 17-byte buffer: {t!r}'))
    t, ok = m.run(NAM, 2)
    res.append((t == b'<EMPTY>' and ok, f'an empty slot shows {t!r}'))
    t, ok = m.run(NAM, 6)
    res.append((t == b'' and ok, f'a slot holding an IR with an empty name shows an empty name: {t!r}'))
    if len(ids) > 1:
        t, ok = m.run(ids[1], 1)
        res.append((t == cut(b'Plexi Crunch') and ok, f'the other NAM A2 Lite model id ({ids[1]}) too: {t!r}'))
    t, ok = m.run(799, 1)
    res.append((t == cut(b'Plexi Crunch') and ok, f'NAM\'s Model with the block info naming the Mixer (model 799, as '
                                                  f'seen on the unit): {t!r}'))
    t, ok = m.run(NAM, 128)
    res.append((t == b'<EMPTY>' and ok and ('used', 127) in m.calls, f'Model 128 asks for slot index 127: {t!r}'))
    before = list(m.calls)
    cases = [('another block\'s first parameter (label "Drive")', dict(model=NAM, value=1, label=b'Drive')),
             ('a label starting "Model" ("Models")', dict(model=NAM, value=1, label=b'Models')),
             ('a label "Mode"', dict(model=NAM, value=1, label=b'Mode')),
             ('NAM, second parameter (index 1)', dict(model=NAM, value=1, index=1)),
             ('NAM, a parameter on page 2 (index 3)', dict(model=NAM, value=1, index=3)),
             ('NAM, value 0', dict(model=NAM, value=0)),
             ('NAM, value 129', dict(model=NAM, value=129)),
             ('NAM, value -1', dict(model=NAM, value=-1)),
             ('NAM, a float value 0.5', dict(model=NAM, value=0x3F000000, vtype=3))]
    for what, kw in cases:
        t, ok = m.run(text=b'5.0', **kw)
        res.append((t == b'5.0' and ok, f'{what}: text left alone ({t!r})'))
    res.append((m.calls == before, 'none of those asked for a slot'))
    m2 = M(rec_ret=-5)
    t, ok = m2.run(NAM, 1)
    res.append((t == b'12' and ok, f'the record lookup failing: text left alone ({t!r})'))
    st = m.state()
    w = struct.unpack_from('<7I', st)
    n = 6 + len(ids) - 1 + len(cases)
    calls = list(w[1:4]) == [n if j == k else 0 for j in range(3)]
    last = st[LOG_OFF + LOG_SZ * ((n - 1) % LOG_N):][:LOG_SZ]
    first = st[LOG_OFF:LOG_OFF + LOG_SZ]
    logs = (w[6] == n and first[0] == k + 1 and first[1] == 0 and first[2:4] == b'Mo' and struct.unpack_from('<2I', first, 4) == (NAM, 1)
            and first[12:14] == b'12' and last[0] == k + 1 and struct.unpack_from('<2I', last, 4) == (NAM, 0x3F000000)
            and last[12:15] == b'5.0')
    res.append((w[0] == MAGIC and calls and w[4] == 4 + len(ids) - 1 and w[5] == 2 and logs,
                f'counters and log: calls {w[1:4]}, names {w[4]}, empties {w[5]}, log count {w[6]}, first and last '
                f'entries right'))
    m3 = M()
    for i in range(LOG_N + 3):
        m3.run(1000 + i, i, index=i % 7, text=b'ab')
    st = m3.state()
    ents = [st[LOG_OFF + LOG_SZ * j:][:LOG_SZ] for j in range(LOG_N)]
    wrap = (struct.unpack_from('<I', st, S_LOGN)[0] == LOG_N + 3
            and [struct.unpack_from('<I', e, 4)[0] for e in ents[:3]] == [1000 + LOG_N, 1001 + LOG_N, 1002 + LOG_N]
            and struct.unpack_from('<I', ents[3], 4)[0] == 1003 and bytes(m3.mu.mem_read(SEG_VA + STATE_LEN, 4)) ==
            seg[STATE_LEN:STATE_LEN + 4])
    res.append((wrap, f'the log wraps after {LOG_N} entries and never writes past its end'))
    return res


def check_image(base_arc, new_arc, ch, seg, lab, ids):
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
    check(ids and nam_ids(new_arc) == ids, f'NAM A2 Lite\'s model ids from Entry 3: {ids}')
    check(labelled(new_arc) == ids, f'only NAM A2 Lite has a parameter labelled "{LABEL.decode()}" (Entry 3: '
                                    f'{labelled(new_arc)})')
    e0b, e0n = bytes(pa.get_entry_swapped(base_arc, 0)), bytes(pa.get_entry_swapped(new_arc, 0))
    sb, sn = pa._parse_e0_segments_any(e0b), pa._parse_e0_segments_any(e0n)
    check(len(sn) == len(sb) + 1 and sn[:-1] == [s for s in sb] and sn[-1][3] == SEG_VA and e0n[sn[-1][1]:] == seg,
          f'Entry 0: the base\'s segments in place, plus one at {SEG_VA:#x} ({len(seg)} bytes) holding the hook')
    allowed = set(range(0, 0x34))
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(sb, va, len(old))
        allowed |= set(range(o, o + len(old)))
    diff = [i for i in range(len(e0b)) if e0b[i] != e0n[i]]
    check(set(diff) <= allowed, f'Entry 0: outside the header, only the three calls\' 4 bytes each differ ({len(diff)} bytes)')
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(sn, va, len(new))
        ins = list(md.disasm(e0n[o:o + len(new)], va))
        old_ins = list(md.disasm(old, va))
        check(e0n[o:o + len(new)] == new and ins and ins[0].mnemonic == 'bl' and int(ins[0].op_str[1:], 0) in [lab[f's{j}_hook'] for j in range(len(SITES))]
              and old_ins[0].mnemonic == 'bl' and int(old_ins[0].op_str[1:], 0) == DRAW_TEXT,
              f'{va:#x}: {what}  (was bl {DRAW_TEXT:#x}, now {ins[0].mnemonic} {ins[0].op_str})')
    o = pa._e0_vaddr_to_foff(sn, EMPTY_STR, 8)
    check(e0n[o:o + 8] == b'<EMPTY>\0', f'{EMPTY_STR:#x} is "<EMPTY>"')
    code = list(md.disasm(seg[lab['s0_hook'] - SEG_VA:lab['state_addr'] - SEG_VA], lab['s0_hook']))
    check(sum(i.size for i in code) == lab['state_addr'] - lab['s0_hook'],
          f'the hook disassembles cleanly ({len(code)} Thumb instructions)')
    for c, m in emulate(seg, lab, ids):
        check(c, m)
    return ok, msgs


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--show':
        data = bytearray()
        for ln in open(sys.argv[2]):
            m = re.match(r'^[0-9a-f]{8}  ((?:[0-9a-f]{2} ?)+)', ln)
            if m:
                data += bytes.fromhex(m.group(1).replace(' ', ''))
        print(show(bytes(data)))
        return
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    base = os.path.abspath(sys.argv[1])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    ids = nam_ids(arc)
    if not 1 <= len(ids) <= 2:
        sys.exit(f'namnames_patch: expected one or two "{NAM_DISPLAY}" models in Entry 3, found {ids}')
    e0n, ch, seg, lab = patch_e0(bytes(pa.get_entry_swapped(arc, 0)), ids)
    out_arc, _, _ = l6ia.rebuild_archive(arc, {0: e0n})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    ok, msgs = check_image(arc, pa.load_l6ia_from_any(out)[0], ch, seg, lab, ids)
    ok &= 'ALL OK' in r.stdout
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
