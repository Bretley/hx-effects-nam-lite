#!/usr/bin/env python3
"""Input gate per preset, test image 1: the input gate's three settings (tools/inputgate_patch.py: Gate On/Off,
Threshold, Decay, global ids 165..167) are saved in each preset and loaded with it, instead of being one setting
for every preset. Apply after inputgate_patch (the base must have the gate).

Where they live. A preset blob's section 5 (top-level key 5) is the preset's own global settings: a msgpack map
{global id: value}. The writer (0x280c84cc) writes it from a table of 15 ids at 0x280c94d8 (16 tempo, 45..56, 30,
134), each value through the global getter 0x280e98b8, under a fixmap header (0x8f). The loader (0x280c7ef0, called
from the preset load at 0x280c8eee / 0x280c8fba) first resets ids 30 and 134 to their defaults, then decodes the map
and keeps only ids <= 0x88: any other id is skipped. So:

  - stock firmware, HX Edit's presets and every preset saved before this image: no gate keys, nothing breaks;
  - this image writes three more keys, 165..167, with the gate's values (the gate's getter hook answers them);
  - a stock firmware loading such a preset skips the three keys (id > 0x88), as it skips any unknown id.

Entry 0 changes (base: a build with tools/inputgate_patch.py, e.g. the setup page's full recipe 5f41d2e8):
  0x280c8612  writer: `movs r3, #0x8f; ...; blx r3` (the fixmap header, the table's address) ->
              `str r7, [r5, #4]; bl wr_head; nop x7`: wr_head writes a map16 header for 18 entries (de 00 12) and
              returns this segment's 18-id table (the stock 15 + 165, 166, 167)
  0x280c862a  writer: the loop's end `add.w sl, r7, #0x1c` -> #0x22 (17 more ids after the first)
  0x280c7f0c  loader: `bl 0x280e98f0` (reset id 30 to its default) -> bl ld_reset: the same call, then the gate's
              three ids reset too (0x280e98f0 with source 9, the gate's reset hook: Off, -48 dB, 500 ms, applied
              live, not saved as the global setting), so a preset without gate keys plays with the gate off
  0x280c80ec  loader, a decoded {id: value}: `bl 0x280a66ec` -> bl ld_key: for 165..167 the value goes to the
              global setter 0x280e98d4 with source 8 (as the loader's own tempo set; the gate's set hook applies it
              and doesn't save it globally), then returns 0 so the stock code skips the id (> 0x88); any other id:
              0x280a66ec as before

On the unit (2026-12-07, image fd32fecb): works. 1B saved with On, -24 dB, 130 ms carries ids 165..167; a preset
without them turns the gate off; back to 1B restores it; a power-cycle on 1B starts with 1B's values (the preset
wins over the global setting). Each preset switch runs the loader twice. HX Edit 3.82 opens and backs up such a
preset, but an export imported back through HX Edit loses the three ids: HX Edit writes its own section 5 (25 ids,
some of them > 0x88 too: 111..116, 252, 253, 380, 381), so that copy plays with the gate off until it is set and
saved on the unit again.

Turning a gate knob in Global Settings changes the gate at once (and still saves the global value, which now only
matters until the first preset loads); save the preset to keep it with the preset. Not done here: marking the
preset as edited when a gate knob turns.

State for the memory window (`tools/memwin.py peek 0x29046000 16`): 'PGT1', preset loads seen (ld_reset), gate keys
applied in all, gate keys in the last load.

usage: .venv/Scripts/python tools/gatepreset_patch.py BASE.hxf
Writes build/<base>_PresetGate1.hxf and checks it: only Entry 0 differs, only at the four sites (and the header)
plus the new segment; the writer's section-5 loop and the loader run in an ARM emulator (unicorn) on the patched
Entry 0 itself: the written map decodes to the 18 ids with the gate's values, and a section 5 with and without gate
keys loads into the gate's records; every archive checksum holds (tools/l6ia_verify.py).
"""
import hashlib
import os
import struct
import subprocess
import sys

import capstone
import msgpack

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
from amps_group import add_segment  # noqa: E402
from thumb1 import bl_bytes  # noqa: E402
from globaleq_settings_patch import Asm2  # noqa: E402

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
SEG_VA = 0x29046000            # amps 0x29000000, Master Volume 0x29040000, combo 0x29041000, Global EQ 0x29042000,
                               # capture names 0x29043000, input gate 0x29044000 (to 0x29045354)
GATE_SEG = 0x29044000
SUFFIX = '_PresetGate1'
MAGIC = 0x31544750             # 'PGT1'

GATE_IDS = (165, 166, 167)
STOCK_IDS = (16, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 30, 134)
IDS = STOCK_IDS + GATE_IDS
TABLE_STOCK = 0x280C94D8

W_SITE = 0x280C8612
W_STOCK = bytes.fromhex('8f236f60674f8df818303246d4e9000349469847')
W_END_SITE, W_END_STOCK = 0x280C862A, bytes.fromhex('07f11c0a')        # add.w sl, r7, #0x1c
RS_SITE, RS_TARGET = 0x280C7F0C, 0x280E98F0                           # bl <reset to default>
K_SITE, K_TARGET = 0x280C80EC, 0x280A66EC                              # bl <tempo-is-global?>
RESET, SETTER, GETTER = 0x280E98F0, 0x280E98D4, 0x280E98B8
SRC_LOAD = 8
# the gate's hooks in its segment (tools/inputgate_patch.py), as b.w at the stock entry points
GATE_HOOKS = {GETTER: 0x29044454, RESET: 0x290444B4, 0x280E9234: 0x29044388}
GATE_RECS, GATE_REC = GATE_SEG + 0x40, 0x2C

O = dict(magic=0, loads=4, keys=8, keys_last=12)


def segment():
    a = Asm2(SEG_VA)
    a.word('magic', MAGIC)
    a.word('st_loads', 0)
    a.word('st_keys', 0)
    a.word('st_keys_last', 0)
    a.label('table')
    a.data(struct.pack(f'<{len(IDS)}H', *IDS))
    a.align4()

    # ---- wr_head (bl from the writer; r4 = the writer's stream {[0] position, [4] write(ctx, buf, n)}) ----------
    # writes de 00 12 (map16, 18 entries); returns r7 = the id table; keeps r4..r6, r8..r11
    a.label('wr_head')
    a.push(4, 'lr')
    a.sub_sp(8)
    a.mov(1, 13)
    a.movs_i(0, 0xDE)
    a.strb(0, 1, 0)
    a.movs_i(0, 0)
    a.strb(0, 1, 1)
    a.movs_i(0, len(IDS))
    a.strb(0, 1, 2)
    a.ldr(0, 4, 0)
    a.ldr(3, 4, 4)
    a.movs_i(2, 3)
    a.raw(struct.pack('<H', 0x4798))      # blx r3
    a.ldr_lit(7, 'wh_table')
    a.add_sp(8)
    a.pop(4, 'pc')

    # ---- ld_reset (bl from the loader's reset of id 30: r0 ctx, r1 30, r2 source) --------------------------------
    a.label('ld_reset')
    a.push(4, 5, 6, 'lr')
    a.mov(5, 0)
    a.mov(6, 2)
    a.bl(RESET)                           # id 30, as before
    a.mov(4, 0)
    a.ldr_lit(3, 'lr_state')
    a.ldr(0, 3, O['loads'])
    a.adds_i(0, 1)
    a.str(0, 3, O['loads'])
    a.movs_i(0, 0)
    a.str(0, 3, O['keys_last'])
    for i in GATE_IDS:                    # the gate's defaults (its reset hook; source 9: applied, not saved)
        a.mov(0, 5)
        a.movs_i(1, i)
        a.mov(2, 6)
        a.bl(RESET)
    a.mov(0, 4)
    a.pop(4, 5, 6, 'pc')

    # ---- ld_key (bl from 0x280c80ec; fp = the id, the caller's sp + 0x10 = {u8 type, value}) --------------------
    a.label('ld_key')
    a.push(4, 'lr')
    a.mov(1, 11)
    a.cmp_i(1, GATE_IDS[0])
    a.bcc('lo', 'lk_stock')
    a.cmp_i(1, GATE_IDS[-1])
    a.bcc('hi', 'lk_stock')
    a.mov(2, 13)
    a.adds_i(2, 8 + 0x10)                 # the caller's value
    a.movs_i(3, SRC_LOAD)
    a.movs_i(0, 0)
    a.bl(SETTER)
    a.ldr_lit(3, 'lk_state')
    a.ldr(0, 3, O['keys'])
    a.adds_i(0, 1)
    a.str(0, 3, O['keys'])
    a.ldr(0, 3, O['keys_last'])
    a.adds_i(0, 1)
    a.str(0, 3, O['keys_last'])
    a.movs_i(0, 0)                        # the stock code then skips the id (> 0x88)
    a.pop(4, 'pc')
    a.label('lk_stock')
    a.bl(K_TARGET)
    a.pop(4, 'pc')

    a.align4()
    a.word('wh_table', 0)                 # filled below (the table's address)
    a.word('lr_state', SEG_VA)
    a.word('lk_state', SEG_VA)
    while a.size % 16:
        a.align4()
        a.word(f'pad{a.size}', 0)
    lab = dict(a.labels)
    seg = bytearray(a.bytes())
    struct.pack_into('<I', seg, lab['wh_table'] - SEG_VA, lab['table'])
    return bytes(seg), lab


def writer_site(lab):
    """The 20 bytes at W_SITE: str r7, [r5, #4]; bl wr_head; nop x7."""
    out = W_STOCK[2:4] + bl_bytes(W_SITE + 2, lab['wr_head'])
    out += b'\x00\xbf' * ((len(W_STOCK) - len(out)) // 2)
    assert len(out) == len(W_STOCK)
    return out


def changes(lab):
    end = bytearray(W_END_STOCK)
    end[2] = 2 * (len(IDS) - 1)            # add.w sl, r7, #0x22
    return [(W_SITE, W_STOCK, writer_site(lab)), (W_END_SITE, W_END_STOCK, bytes(end)),
            (RS_SITE, bl_bytes(RS_SITE, RS_TARGET), bl_bytes(RS_SITE, lab['ld_reset'])),
            (K_SITE, bl_bytes(K_SITE, K_TARGET), bl_bytes(K_SITE, lab['ld_key']))]


def patch_e0(e0):
    segs = pa._parse_e0_segments_any(e0)
    assert not any(s[3] <= SEG_VA < s[3] + s[2] for s in segs), 'the base already has a segment at 0x29046000'
    fo = lambda va, n=4: pa._e0_vaddr_to_foff(segs, va, n)  # noqa: E731
    for site, target in GATE_HOOKS.items():
        if bytes(e0[fo(site):fo(site) + 4]) != bw_at(site, target):
            raise SystemExit(f'{site:#x}: not the input gate\'s hook (build the base with tools/inputgate_patch.py)')
    seg, lab = segment()
    ch = changes(lab)
    e0 = bytearray(e0)
    for site, old, new in ch:
        if bytes(e0[fo(site, len(old)):fo(site, len(old)) + len(old)]) != old:
            raise SystemExit(f'{site:#x}: not the stock bytes')
        e0[fo(site, len(new)):fo(site, len(new)) + len(new)] = new
    return add_segment(bytes(e0), SEG_VA, seg), ch, seg, lab


def bw_at(at, target):
    from globaleq_settings_patch import bw_bytes
    return bw_bytes(at, target)


# ------------------------------------------------------------------------------------------------------------------
# checks

def emulate(e0, lab):
    """Run the patched writer loop and loader on the patched Entry 0. Returns [(ok, message)]."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_UNMAPPED, UC_PROT_ALL
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                                   UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_SP,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R11)
    R = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
    segs = pa._parse_e0_segments_any(e0)
    STREAM, OUTFN, RAM_RECS, STACK = 0x2A000000, 0x2A001000, 0x2A010000, 0x2A0F0000
    res = []

    def machine():
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        for _, poff, slen, dst, _ in segs:
            base, end = dst & ~0xFFF, (dst + slen + 0xFFF) & ~0xFFF
            mu.mem_map(base, end - base, UC_PROT_ALL)
            mu.mem_write(dst, bytes(e0[poff:poff + slen]))
        mu.mem_map(0x28116000, 0x300000, UC_PROT_ALL)       # the app's RAM (records, buffers)
        mu.mem_map(0x2A000000, 0x100000, UC_PROT_ALL)
        return mu

    def run(mu, start, stop, regs, stubs, sp=STACK):
        """stubs: {address: fn(mu) -> r0 or None}; a stub returns to lr."""
        seen = []

        def code(uc, addr, size, d):
            if addr in stubs:
                seen.append(addr)
                r0 = stubs[addr](uc)
                if r0 == 'run':
                    return
                if r0 is not None:
                    uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

        def unmapped(uc, access, addr, size, value, d):
            res.append((False, f'emulator: unmapped access {addr:#x} at pc {uc.reg_read(UC_ARM_REG_PC):#x}'))
            return False
        h1 = mu.hook_add(UC_HOOK_CODE, code)
        h2 = mu.hook_add(UC_HOOK_MEM_UNMAPPED, unmapped)
        for r, v in regs.items():
            mu.reg_write(r, v)
        mu.reg_write(UC_ARM_REG_SP, sp)
        mu.reg_write(UC_ARM_REG_LR, 0x2A0FFF01)
        try:
            mu.emu_start(start | 1, stop, count=2_000_000)
        except Exception as e:                                 # noqa: BLE001
            res.append((False, f'emulator stopped: {e} at pc {mu.reg_read(UC_ARM_REG_PC):#x}'))
            return None
        mu.hook_del(h1)
        mu.hook_del(h2)
        return seen

    def gate_values(mu):
        out = []
        for k in range(3):
            r = GATE_RECS + GATE_REC * k
            t = mu.mem_read(r + 4, 1)[0]
            v = struct.unpack('<i', mu.mem_read(r + 8, 4))[0]
            out.append((t, v))
        return out

    # stubs shared by both: the stock getter/setter/reset past the gate's hooks, logging, error reports
    def stock_get(uc):        # 0x280e98bc (the stock getter after the hook): {int, id}, id 14 (0x0e) {int, 0}
        i, p = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        uc.mem_write(p, struct.pack('<BxxxI', 2, 0 if i == 14 else i))
        return 0
    stock_set_calls = []
    ret0 = lambda uc: 0                                        # noqa: E731
    heap = [0x2A020000]

    def malloc(uc):           # 0x2809d4fc (the app's malloc, behind a lock in run-time code): a bump allocator
        n = (uc.reg_read(UC_ARM_REG_R0) + 7) & ~7
        p = heap[0]
        heap[0] += n
        uc.mem_write(p, bytes(n))
        return p
    retr0 = lambda uc: None                                    # noqa: E731
    def only_others(uc):      # the gate's set / reset hooks: run for the gate's ids, return 0 for any other
        if uc.reg_read(UC_ARM_REG_R1) in GATE_IDS:
            return 'run'
        stock_set_calls.append(uc.reg_read(UC_ARM_REG_R1))
        return 0
    base_stubs = {0x280E98BC: stock_get, GATE_HOOKS[RESET]: only_others, GATE_HOOKS[0x280E9234]: only_others,
                  0x280D2F64: ret0, 0x280E82F4: ret0, 0x280E98AC: ret0, 0x2809D4FC: malloc, 0x2809D56C: ret0,
                  0x280D3894: retr0, 0x280D38D8: retr0, 0x280F9C00: ret0}

    # ---- the writer's section-5 loop: 0x280c8608 .. 0x280c86be
    mu = machine()
    out = bytearray()

    def write(uc):
        p, n = uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)
        out.extend(uc.mem_read(p, n))
        pos = struct.unpack('<I', uc.mem_read(STREAM + 0x100, 4))[0] + n
        uc.mem_write(STREAM + 0x100, struct.pack('<I', pos))
        return 0
    mu.mem_write(STREAM, struct.pack('<II', STREAM + 0x100, OUTFN))
    sp = STACK

    def tempo_ok(uc):         # 0x281067ac: the tempo source found
        return 0

    def tempo_val(uc):        # 0x2810d76c(src, out): {float, 120.0}
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack('<Bxxxf', 3, 120.0))
        return 0
    stubs = dict(base_stubs)
    stubs.update({OUTFN: write, 0x280E9A88: ret0, 0x281067AC: tempo_ok, 0x2810D76C: tempo_val})
    mu.mem_write(sp, b'\0' * 0x40)
    seen = run(mu, 0x280C8608, 0x280C86BE, {UC_ARM_REG_R4: STREAM, UC_ARM_REG_R5: sp + 0x20, UC_ARM_REG_R6: 1,
                                            UC_ARM_REG_R8: 0x2A002000, UC_ARM_REG_R7: 0}, stubs, sp)
    if seen is not None:
        try:
            u = msgpack.Unpacker(raw=True, strict_map_key=False)
            u.feed(bytes(out))
            m = u.unpack()
            rest = len(out) - u.tell()
            ok = (bytes(out[:3]) == b'\xde\x00\x12' and list(m) == list(IDS) and rest == 0
                  and m[165] is False and m[166] == -48 and m[167] == 50 and m[16] == 120.0
                  and all(m[i] == i for i in STOCK_IDS if i != 16))
            res.append((ok, f'writer: section 5 is a map16 of the 18 ids, the gate\'s as False, -48, 50 '
                            f'({bytes(out[:3]).hex()} ..., {len(out)} bytes)'))
        except Exception as e:                                 # noqa: BLE001
            res.append((False, f'writer: the output does not decode: {e}; {bytes(out).hex()}'))

    # ---- the loader, 0x280c7ef0(length), on section 5 bytes at 0x2815c69c
    def load(sec5, preset_gate):
        mu = machine()
        stock_set_calls.clear()
        buf = b'\x05' + sec5
        mu.mem_write(0x2815C69C, buf)
        stubs = dict(base_stubs)
        stubs.update({0x280E9A88: lambda uc: RAM_RECS, 0x280A66EC: ret0})
        # start from something else than the defaults, so the reset shows
        for k, (t, v) in enumerate([(1, 1), (2, -20), (2, 7)]):
            r = GATE_RECS + GATE_REC * k
            mu.mem_write(r + 4, bytes([t]))
            mu.mem_write(r + 8, struct.pack('<i', v))
        seen = run(mu, 0x280C7EF0, 0x2A0FFF00, {UC_ARM_REG_R0: len(buf)}, stubs)
        st = struct.unpack('<4I', mu.mem_read(SEG_VA, 16))
        return seen, gate_values(mu), st, list(stock_set_calls), mu
    pk = lambda d: msgpack.packb(d, use_bin_type=False, use_single_float=True)  # noqa: E731  floats as the unit's
    stock_sec5 = pk({i: (120.0 if i == 16 else 0) for i in STOCK_IDS})
    seen, g, st, sc, mu = load(stock_sec5, None)
    if seen is not None:
        res.append((g == [(1, 0), (2, -48), (2, 50)] and st[1] == 1 and st[3] == 0,
                    f'loader, a preset without gate keys: the gate reset to Off, -48 dB, 500 ms ({g}; state {st})'))
    sec5 = dict({i: (120.0 if i == 16 else 0) for i in STOCK_IDS})
    sec5.update({165: True, 166: -30, 167: 12})
    seen, g, st, sc, mu = load(pk(sec5), True)
    if seen is not None:
        res.append((g == [(1, 1), (2, -30), (2, 12)] and st[2] == 3 and st[3] == 3,
                    f'loader, a preset with gate keys On, -30, 12: the gate has them ({g}; state {st})'))
        res.append((0x280A66EC in seen, 'loader: other ids still go through 0x280a66ec'))
    bad = dict(sec5)
    bad.update({166: 5, 167: 0})                               # out of range: ignored, the defaults stay
    seen, g, st, sc, mu = load(pk(bad), True)
    if seen is not None:
        res.append((g == [(1, 1), (2, -48), (2, 50)],
                    f'loader, out-of-range gate values: ignored, the defaults stay ({g})'))
    if out:                   # what the writer wrote loads back
        seen, g, st, sc, mu = load(bytes(out), True)
        if seen is not None:
            res.append((g == [(1, 0), (2, -48), (2, 50)] and st[3] == 3,
                        f'loader, the writer\'s own section 5: three gate keys applied ({g}; state {st})'))
    return res


def check(base_arc, new_arc, ch, seg, lab):
    msgs, ok = [], True

    def c(cond, m):
        nonlocal ok
        ok &= bool(cond)
        msgs.append(('  ok   ' if cond else '  FAIL ') + m)
    a, b = l6ia.parse(base_arc), l6ia.parse(new_arc)
    c(len(a) == len(b), 'same entries')
    for i in range(1, len(a)):
        c(base_arc[a[i]['payload_off']:a[i]['payload_off'] + a[i]['payload_len']] ==
          new_arc[b[i]['payload_off']:b[i]['payload_off'] + b[i]['payload_len']], f'entry {i} unchanged')
    e0a, e0b = pa.get_entry_swapped(base_arc, 0), pa.get_entry_swapped(new_arc, 0)
    sa, sb = pa._parse_e0_segments_any(e0a), pa._parse_e0_segments_any(e0b)
    c(len(sb) == len(sa) + 1 and sb[-1][3] == SEG_VA, 'one new segment at 0x29046000')
    sites = set()
    for site, old, new in ch:
        sites |= set(range(site, site + len(new)))
    diffs = []
    for (_, pa_, la, da, _), (_, pb, lb, db, _) in zip(sa, sb):
        assert da == db and la == lb
        x, y = e0a[pa_:pa_ + la], e0b[pb:pb + lb]
        diffs += [da + k for k in range(la) if x[k] != y[k]]
    c(diffs and set(diffs) <= sites, f'Entry 0 differs only at the four sites ({len(diffs)} bytes)')
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    for site, old, new in ch:
        txt = '; '.join(f'{i.mnemonic} {i.op_str}' for i in md.disasm(new, site))
        msgs.append(f'         {site:#x}: {txt}')
    seg_bytes = e0b[sb[-1][1]:sb[-1][1] + sb[-1][2]]
    c(seg_bytes == seg, 'the segment is as built')
    for ok_, m in emulate(e0b, lab):
        c(ok_, m)
    return ok, msgs


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    base = os.path.abspath(sys.argv[1])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    e0n, ch, seg, lab = patch_e0(bytearray(pa.get_entry_swapped(arc, 0)))
    out_arc, _, _ = l6ia.rebuild_archive(arc, {0: e0n})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    ok, msgs = check(arc, pa.load_l6ia_from_any(out)[0], ch, seg, lab)
    ok &= 'ALL OK' in r.stdout
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n'
          + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
