#!/usr/bin/env python3
"""Boot errors on the screen (a diagnostic build): when the unit stops at "Boot Failure", the other five scribble
strips show the last five errors the firmware logged before it, oldest first: the source file's name on the top line,
its line number and the error code below. The failing check is usually the first of them; the later ones are the
callers passing the error up, ending with main.c's own.

Two error loggers take (code, file, line) in r0..r2: 0x280D3894 (always an error) and 0x280D38D8 (an error when
code < 0). Each gets a branch at its entry to a hook that records the entry in a ring of eight in this patch's
segment, then does the displaced instructions and goes back. The Boot Failure screen (0x280E82BC) draws its text on
strip 4 with 0x280E81B4 (top line, bottom line, strip); that call goes to a hook that makes it, then draws the ring's
last five entries on strips 0, 1, 2, 3 and 5 the same way (bottom line formatted with the firmware's own snprintf).
Nothing else changes; the hooks cost a few instructions per logged error.

usage: python3 tools/bootlog_patch.py BASE.hxf      -> build/<base>_BootLog.hxf

Checks (the last line is ALL OK or PROBLEMS): only Entry 0 differs, by the three sites and the new segment; the sites
held the expected instructions; the hooks disassemble cleanly; in an emulator the loggers' hooks record (and the
second only errors), leave r0..r3 alone and arrive at the instruction after the displaced ones with the stack and
flags as the original would have them; the screen hook makes the original call, then five calls on strips 0, 1, 2, 3, 5
with the right file names and "line code" text, oldest first, and with fewer than five entries only those.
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
SEG_VA = 0x2904C000
SUFFIX = '_BootLog'
MAGIC = 0x474F4C42             # 'BLOG'
LOG_A, LOG_A_STOCK = 0x280D3894, bytes.fromhex('10b584b0')    # push {r4, lr}; sub sp, #0x10
LOG_B, LOG_B_STOCK = 0x280D38D8, bytes.fromhex('10b5041e')    # push {r4, lr}; subs r4, r0, #0
SCREEN = 0x280E82DC            # bl 0x280e81b4 in the Boot Failure screen
DRAW = 0x280E81B4              # (top line, bottom line, strip)
SNPRINTF = 0x281152A0          # (buf, size, fmt, ...)
N, SHOW, STRIPS = 8, 5, (0, 1, 2, 3, 5)


def bw_bytes(at, target):
    """b.w target (the BL encoding with bit 14 of the second halfword clear)."""
    hi, lo = struct.unpack('<HH', bl_bytes(at, target))
    return struct.pack('<HH', hi, lo & ~0x4000)


def record(a):
    """Ring entry (file r1, line r2, code r0); uses r4..r7 (saved by the caller)."""
    a.ldr_lit(4, 'ring_p')
    a.ldr(5, 4, 0)                     # count
    a.lsls_i(6, 5, 29)
    a.lsrs_i(6, 6, 29)                 # count mod 8
    a.movs_i(7, 12)
    a.muls(6, 7)
    a.adds_r(6, 6, 4)
    a.str(1, 6, 4)
    a.str(2, 6, 8)
    a.str(0, 6, 12)
    a.adds_i(5, 1)
    a.str(5, 4, 0)


def back(a, name):
    """Go to a literal's address without touching r0..r3 or the flags: push {r0, r1}, put it in the r1 slot, pop."""
    a.push(0, 1)
    a.ldr_lit(0, name)
    a.str_sp(0, 4)
    a.pop(0, 'pc')


def segment():
    a = Asm(SEG_VA)
    a.word('magic', MAGIC)
    a.label('hook_a')                  # entered by b.w from 0x280d3894: lr is the caller's
    a.push(4, 5, 6, 7)
    record(a)
    a.pop(4, 5, 6, 7)
    a.push(4, 'lr')                    # the displaced push {r4, lr}; sub sp, #0x10
    a.sub_sp(0x10)
    back(a, 'ret_a')
    a.label('hook_b')                  # entered by b.w from 0x280d38d8
    a.cmp_i(0, 0)
    a.bcc('ge', 'b_go')
    a.push(4, 5, 6, 7)
    record(a)
    a.pop(4, 5, 6, 7)
    a.label('b_go')
    a.push(4, 'lr')                    # the displaced push {r4, lr}; subs r4, r0, #0 (its flags for the blt)
    a.data(struct.pack('<H', 0x1E04))
    back(a, 'ret_b')
    a.label('hook_screen')             # bl from the Boot Failure screen: r0 top, r1 bottom, r2 strip
    a.push(4, 5, 6, 7, 'lr')
    a.sub_sp(8)
    a.bl(DRAW)                         # its own text, as before
    a.movs_i(6, 0)                     # r6 = s, 0..4
    a.label('loop')
    a.ldr_lit(4, 'ring_p')
    a.ldr(5, 4, 0)
    a.subs_i(5, SHOW)
    a.adds_r(5, 5, 6)                  # entry count - 5 + s
    a.cmp_i(5, 0)
    a.bcc('lt', 'next')                # fewer than five logged: nothing for this strip
    a.lsls_i(5, 5, 29)
    a.lsrs_i(5, 5, 29)
    a.movs_i(7, 12)
    a.muls(5, 7)
    a.adds_r(5, 5, 4)                  # r5 = entry - 4
    a.ldr(0, 5, 12)
    a.str_sp(0, 0)                     # the code, snprintf's fifth argument
    a.ldr(3, 5, 8)                     # the line
    a.ldr_lit(2, 'fmt_p')
    a.movs_i(1, 32)
    a.lsls_i(0, 6, 5)
    a.ldr_lit(7, 'bufs_p')
    a.adds_r(0, 0, 7)                  # this strip's buffer
    a.bl(SNPRINTF)
    a.ldr(0, 5, 4)                     # the file: its name after the last '/'
    a.mov(7, 0)
    a.label('scan')
    a.ldrb(1, 0, 0)
    a.cmp_i(1, 0)
    a.bcc('eq', 'scanned')
    a.adds_i(0, 1)
    a.cmp_i(1, ord('/'))
    a.bcc('ne', 'scan')
    a.mov(7, 0)
    a.b('scan')
    a.label('scanned')
    a.mov(0, 7)
    a.lsls_i(1, 6, 5)
    a.ldr_lit(2, 'bufs_p')
    a.adds_r(1, 1, 2)
    a.movs_i(2, STRIPS[-1])            # strips 0..3, then 5 (4 is the Boot Failure text)
    a.cmp_i(6, 4)
    a.bcc('eq', 'draw')
    a.mov(2, 6)
    a.label('draw')
    a.bl(DRAW)
    a.label('next')
    a.adds_i(6, 1)
    a.cmp_i(6, SHOW)
    a.bcc('lt', 'loop')
    a.add_sp(8)
    a.pop(4, 5, 6, 7, 'pc')
    a.align4()
    a.word('ret_a', (LOG_A + 4) | 1)
    a.word('ret_b', (LOG_B + 4) | 1)
    a.word('fmt_p', 0)                 # filled below: the address of 'fmt'
    a.word('bufs_p', 0)
    a.word('ring_p', 0)
    a.label('fmt')
    a.data(b'%d  %d\x00\x00')
    a.align4()
    a.label('ring')
    a.data(bytes(4 + 12 * N))
    a.label('bufs')
    a.data(bytes(32 * SHOW))
    code = bytearray(a.bytes())
    lab = dict(a.labels)
    struct.pack_into('<I', code, lab['fmt_p'] - SEG_VA, lab['fmt'])
    struct.pack_into('<I', code, lab['bufs_p'] - SEG_VA, lab['bufs'])
    struct.pack_into('<I', code, lab['ring_p'] - SEG_VA, lab['ring'])
    return bytes(code), lab


def patch_e0(e0):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)
    if any(s[3] <= SEG_VA < s[3] + s[2] for s in segs):
        sys.exit(f'bootlog_patch: {SEG_VA:#x} is already used by a segment')
    seg, lab = segment()
    ch = [(LOG_A, LOG_A_STOCK, bw_bytes(LOG_A, lab['hook_a']), 'error logger A -> its hook'),
          (LOG_B, LOG_B_STOCK, bw_bytes(LOG_B, lab['hook_b']), 'error logger B -> its hook'),
          (SCREEN, bl_bytes(SCREEN, DRAW), bl_bytes(SCREEN, lab['hook_screen']), 'the Boot Failure text -> the screen hook')]
    for va, old, new, what in ch:
        o = pa._e0_vaddr_to_foff(segs, va, len(old))
        if bytes(e0[o:o + len(old)]) != old:
            sys.exit(f'bootlog_patch: unexpected bytes at {va:#x} ({what}): {bytes(e0[o:o + len(old)]).hex()}')
        e0[o:o + len(new)] = new
    return add_segment(bytes(e0), SEG_VA, seg), ch, seg, lab


# ---- checks --------------------------------------------------------------------------------------------------------

def emulate(e0n, lab):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn import arm_const as A
    STACK, RET = 0x20180000, 0x28830000
    REGS = [getattr(A, f'UC_ARM_REG_R{k}') for k in range(13)]
    FILES = [0x28840000 + 0x100 * k for k in range(N)]

    def machine():
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for lo, hi in ((0x10000000, 0x10100000), (0x20000000, 0x20200000), (0x28000000, 0x29100000)):
            mu.mem_map(lo, hi - lo)
        for s in pa._parse_e0_segments_any(e0n):
            mu.mem_write(s[3], bytes(e0n[s[1]:s[1] + s[2]]))
        mu.mem_write(RET, b'\x00\xbf\x00\xbf')
        for k, f in enumerate(FILES):
            mu.mem_write(f, f'../../lib/x/src/app/file{k}.c\x00'.encode())
        return mu

    def ring(mu):
        w = struct.unpack('<%dI' % (1 + 3 * N), bytes(mu.mem_read(lab['ring'], 4 + 12 * N)))
        return w[0], [w[1 + 3 * k: 4 + 3 * k] for k in range(N)]

    out = []
    keep = {4: 0x4444, 5: 0x5555, 6: 0x6666, 7: 0x7777, 8: 0x8888}

    def log(mu, site, stop, code, file, line):
        for k, x in keep.items():
            mu.reg_write(REGS[k], x)
        for k, x in enumerate((code & 0xFFFFFFFF, file, line, 0x3333)):
            mu.reg_write(REGS[k], x)
        mu.reg_write(A.UC_ARM_REG_SP, STACK)
        mu.reg_write(A.UC_ARM_REG_LR, RET | 1)
        mu.emu_start(site | 1, stop, count=200)
        regs = [mu.reg_read(REGS[k]) for k in range(9)]
        sp = mu.reg_read(A.UC_ARM_REG_SP)
        st = struct.unpack('<2I', bytes(mu.mem_read(sp, 8)))
        return regs, sp, st, mu.reg_read(A.UC_ARM_REG_CPSR)

    mu = machine()
    regs, sp, st, _ = log(mu, LOG_A, LOG_A + 4, -4, FILES[0], 126)
    cnt, r = ring(mu)
    out.append((cnt == 1 and r[0] == (FILES[0], 126, 0xFFFFFFFC), 'logger A: the error is recorded (file, line 126, code -4)'))
    out.append((regs[:4] == [0xFFFFFFFC, FILES[0], 126, 0x3333] and sp == STACK - 8 - 0x10
                and struct.unpack('<2I', bytes(mu.mem_read(STACK - 8, 8))) == (0x4444, RET | 1)
                and all(regs[k] == x for k, x in keep.items()),
                'logger A: arrives after its displaced push {r4, lr}; sub sp, #0x10, with r0..r8 as the original\'s'))
    regs, sp, st, cpsr = log(mu, LOG_B, LOG_B + 4, -7, FILES[1], 1665)
    cnt, r = ring(mu)
    out.append((cnt == 2 and r[1] == (FILES[1], 1665, 0xFFFFFFF9), 'logger B, an error: recorded'))
    out.append((regs[4] == 0xFFFFFFF9 and regs[:4] == [0xFFFFFFF9, FILES[1], 1665, 0x3333] and sp == STACK - 8
                and struct.unpack('<2I', bytes(mu.mem_read(STACK - 8, 8))) == (0x4444, RET | 1) and cpsr >> 31 & 1,
                'logger B, an error: arrives after push {r4, lr}; subs r4, r0, #0 with r4 = code and N set (for its blt)'))
    regs, sp, st, cpsr = log(mu, LOG_B, LOG_B + 4, 5, FILES[2], 10)
    cnt, r = ring(mu)
    out.append((cnt == 2 and regs[4] == 5 and not cpsr >> 31 & 1 and not cpsr >> 30 & 1,
                'logger B, not an error (5): nothing recorded, r4 = 5, N and Z clear'))

    def screen(entries):
        mu = machine()
        mu.mem_write(lab['ring'], struct.pack('<I', len(entries)) + bytes(12 * N))
        for k, (f, ln, c) in enumerate(entries):
            mu.mem_write(lab['ring'] + 4 + 12 * (k % N), struct.pack('<3I', f, ln, c & 0xFFFFFFFF))
        calls = []

        def stub(name):
            def h(uc, addr, size, d):
                r = [uc.reg_read(REGS[k]) for k in range(4)]
                if name == 'snprintf':
                    fmt = bytes(uc.mem_read(r[2], 16)).split(b'\0')[0].decode()
                    c5 = struct.unpack('<i', bytes(uc.mem_read(uc.reg_read(A.UC_ARM_REG_SP), 4)))[0]
                    s = (fmt % (r[3], c5)).encode()[:r[1] - 1] + b'\0'
                    uc.mem_write(r[0], s)
                else:
                    read = lambda p: bytes(uc.mem_read(p, 40)).split(b'\0')[0].decode()   # noqa: E731
                    calls.append((read(r[0]), read(r[1]), r[2]))
                uc.reg_write(REGS[0], 0)
                uc.reg_write(A.UC_ARM_REG_PC, uc.reg_read(A.UC_ARM_REG_LR))
            return h
        mu.hook_add(UC_HOOK_CODE, stub('draw'), begin=DRAW, end=DRAW)
        mu.hook_add(UC_HOOK_CODE, stub('snprintf'), begin=SNPRINTF, end=SNPRINTF)
        mu.mem_write(0x28850000, b'Boot Failure: \x00')
        mu.mem_write(0x28850100, b'res = -4\x00')
        for k, x in keep.items():
            mu.reg_write(REGS[k], x)
        mu.reg_write(REGS[0], 0x28850000)
        mu.reg_write(REGS[1], 0x28850100)
        mu.reg_write(REGS[2], 4)
        mu.reg_write(A.UC_ARM_REG_SP, STACK)
        mu.reg_write(A.UC_ARM_REG_LR, RET | 1)
        mu.emu_start(lab['hook_screen'] | 1, RET, count=20000)
        kept = all(mu.reg_read(REGS[k]) == x for k, x in keep.items()) and mu.reg_read(A.UC_ARM_REG_SP) == STACK
        return calls, kept

    ents = [(FILES[k % N], 100 + k, -(k + 1)) for k in range(11)]       # eleven logged: the ring wrapped
    calls, kept = screen(ents)
    want = [('Boot Failure: ', 'res = -4', 4)] + [(f'file{(6 + s) % N}.c', f'{106 + s}  {-(7 + s)}', STRIPS[s]) for s in range(SHOW)]
    out.append((calls == want and kept, 'Boot Failure screen, 11 entries logged: its own text on strip 4, then the last five '
                                        'oldest first on strips 0, 1, 2, 3, 5 ("file6.c" / "106  -7" ... "file10.c")'))
    if calls != want:
        print('   ', calls)
    calls, kept = screen(ents[:2])
    want2 = [('Boot Failure: ', 'res = -4', 4)] + [(f'file{s}.c', f'{100 + s}  {-(s + 1)}', STRIPS[3 + s]) for s in range(2)]
    out.append((calls == want2 and kept, 'Boot Failure screen, 2 entries logged: only those, on strips 3 and 5'))
    if calls != want2:
        print('   ', calls)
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
    check(set(diff) <= allowed, f'Entry 0: outside the header, only the three sites differ ({len(diff)} bytes)')
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    for va, tgt, mn in ((LOG_A, lab['hook_a'], 'b.w'), (LOG_B, lab['hook_b'], 'b.w'), (SCREEN, lab['hook_screen'], 'bl')):
        o = pa._e0_vaddr_to_foff(sn, va, 4)
        ins = list(md.disasm(e0n[o:o + 4], va))
        check(len(ins) == 1 and ins[0].mnemonic == mn and ins[0].op_str == f'#{tgt:#x}', f'{va:#x}: {ins[0].mnemonic} {ins[0].op_str}')
    code_end = lab['ret_a'] - SEG_VA
    code = list(md.disasm(seg[lab['hook_a'] - SEG_VA:code_end], lab['hook_a']))
    targets = {int(i.op_str[1:], 16) for i in code if i.mnemonic == 'bl'}
    check(sum(i.size for i in code) >= code_end - (lab['hook_a'] - SEG_VA) - 2 and targets <= {DRAW, SNPRINTF},
          f'the hooks disassemble cleanly ({len(code)} instructions) and call only the strip text call and snprintf')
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
