#!/usr/bin/env python3
"""dspwrite_patch.py - a DSP command that writes words at an address (src/sharc/dsp_write.asm).

usage: python tools/dspwrite_patch.py IMAGE.hxf [--cmd 0x14] [--pm 0xE5256]

The DSP's command dispatcher (VISA 0x175a26) jumps through a table at DM 0xc53f5, one word per command 1..0x28;
the unused commands (0x14-0x17, 0x1a-0x1f, 0x24-0x26) point at its default handler 0x175a62. This patch points one
of them (default 0x14) at dsp_write.asm's handler, placed in free Block 3 code room: a message
`cmd << 24 | n, target, address, n - 1 data words` then writes the data words at the address (DM, normal words:
internal memory or DDR2). The table word is edited in its own loader record, in place; the handler is a new
48-bit loader record. docs/dsp-to-arm-findings.md, "The DSP's command dispatcher", has how the dispatcher and the
handlers were read (with hx-stomp-nam-lite's tools/sharc/visa_dis.py).

Checks: the table and the dispatcher are the stock ones; the handler's room is loaded by no other record; in
ssim, against a fake message stream (the stream's read method in ISA): 300 words land at the address and nothing
past them, an address with no data, an empty body (error -0x21), a read error passed on; the dispatcher's I6, I7,
R10 and R13 kept. Not checked here: the real stream's read method (VISA), and the ARM side, which has no sender
for this command yet.
"""
import hashlib
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're')]
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
import sasm  # noqa: E402
import fxgate_patch as fg  # noqa: E402

ASM = os.path.join(ROOT, 'src', 'sharc', 'dsp_write.asm')
TABLE, NCMD, DEFAULT = 0xC53F5, 0x28, 0x175A62
EXIT_OK, EXIT_ERR = 0x175A7E, 0x175A7D
FREE_CMDS = (0x14, 0x15, 0x16, 0x17, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x24, 0x25, 0x26)
STOCK_TABLE = [0x175b20, 0x175b91, 0x175c10, 0x175c8c, 0x175d21, 0x175d9f, 0x175e11, 0x175e83, 0x175ef9, 0x175f73,
               0x175fe9, 0x176058, 0x176094, 0x1760d5, 0x176153, 0x1761b3, 0x1761c1, 0x17623c, 0x176260, DEFAULT,
               DEFAULT, DEFAULT, DEFAULT, 0x17630b, 0x176386, DEFAULT, DEFAULT, DEFAULT, DEFAULT, DEFAULT, DEFAULT,
               0x1763f0, 0x17642a, 0x1764f2, 0x176521, DEFAULT, DEFAULT, DEFAULT, 0x17659a, 0x176618]
# the dispatcher's VISA parcels at 0x175a26.. (I4 = 0xc53f5 ... JUMP (M13,I12), R9 = R7 - 1), as in 3.80
DISPATCH = (0x175A26, [0x0f14, 0x000c, 0x53f5, 0x727e, 0x8782, 0x1200, 0x0702, 0x0400, 0x00bb, 0x0f8d, 0x0002,
                       0x01a8, 0x8200, 0x0f81, 0x0028, 0x0f13, 0x012d, 0xe614, 0xac02, 0xffff, 0xff5c, 0x070e,
                       0x0000, 0x00ac, 0x023e, 0x7800, 0xe8c2, 0x023e, 0x3010, 0x0072])
CLICK_DATA = 0xE7C20


def source(pm):
    return open(ASM).read().replace('DW_PM_BASE', f'{pm:#x}').replace('DW_OK_ADDR', f'{EXIT_OK:#x}') \
        .replace('DW_ERR_ADDR', f'{EXIT_ERR:#x}')


def b3_used(e2):
    """Merged [lo, hi) Block 3 normal-word spans that Entry 2's loader records write."""
    spans = sorted(s for r in fg.ldr_records(e2) if (s := fg.b3_span(*r[1:])))
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def pick_pm(e2, n):
    """The highest even 48-bit address whose n instructions lie in a free stretch below Click's data."""
    used = b3_used(e2)
    gaps = [(used[i][1], used[i + 1][0]) for i in range(len(used) - 1)]
    for lo, hi in sorted(gaps, key=lambda g: -g[1]):
        hi = min(hi, CLICK_DATA)
        a48 = (fg.B3 + (hi - fg.B3) * 2 // 3 - n - 8) & ~1     # 8 instructions of margin below the stretch's top
        if a48 >= fg.B3 and fg.nw(a48) >= lo and fg.nw(a48 + n) + 1 <= hi:
            return a48
    raise SystemExit('dspwrite_patch: no free Block 3 room for the handler')


def set_dm(e2, addr, value):
    """Entry 2 with DM word `addr` changed in the last tag-4 record that loads it."""
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    recs = [r for r in fg.ldr_records(e2) if r[1] in (1, 2, 4, 9, 10) and r[3] <= addr < r[3] + r[2]]
    if not recs or recs[-1][1] != 4:
        raise SystemExit(f'dspwrite_patch: {addr:#x} is not loaded by a data record (tag 4) last: {recs}')
    i, _, _, base = recs[-1]
    w[i + 3 + addr - base] = value
    return struct.pack('<%dI' % len(w), *w)


def patch(arc, cmd, pm=None):
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    n = len(sasm.assemble(source(0xE5000), 'dsp_write.asm')[0][0].words)
    pm = pm or pick_pm(e2, n + (n & 1))
    secs, syms = sasm.assemble(source(pm), 'dsp_write.asm')
    code = secs[0].words
    used = b3_used(e2)
    lo, hi = fg.nw(pm), fg.nw(pm + len(code) + (len(code) & 1))
    if any(a < hi and lo < b for a, b in used):
        raise SystemExit(f'dspwrite_patch: {pm:#x}+{len(code)} overlaps a loader record')
    e2 = set_dm(e2, TABLE + cmd - 1, pm)
    e2 = pa.inject_sharc_ldr_blocks(e2, pa.pack_init_l48(pm, code))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2)})
    return new, syms, code, pm


def sim_checks(say):
    """The handler in ssim against a fake stream whose read method is ISA code."""
    import ssim
    PM, VT, CUR, ERRW, MSG = 0xE5256, 0xC7000, 0xC7001, 0xC7002, 0xC7100
    fake = f'''
.section pm 0xE5400
XOK:  R14 = 1;
      RTS;
XERR: R14 = 2;
      RTS;
FAKE_READ:
    R0 = DM({ERRW:#x});
    R0 = PASS R0;
    IF LT JUMP fr_ret;
    R1 = DM({CUR:#x});
    I0 = R1;
    I1 = R8;
    LCNTR = R12, DO fr_l UNTIL LCE;
    R1 = DM(I0, M6);
fr_l:
    DM(I1, M6) = R1;
    R1 = I0;
    DM({CUR:#x}) = R1;
    R0 = PASS R12;
fr_ret:
    I12 = DM(-1, I6);
    JUMP (M14, I12) (DB);
    I7 = I6;
    I6 = DM(0, I6);
'''
    src = open(ASM).read().replace('DW_PM_BASE', hex(PM)).replace('DW_OK_ADDR', '0xE5400').replace('DW_ERR_ADDR', '0xE5402')
    secs, syms = sasm.assemble(src + fake, 'dsp_write_sim')

    def case(msg, err=0):
        s = ssim.Sim()
        s.load(secs)
        s.wr(0xC64D0, VT); s.wr(VT, syms['FAKE_READ']); s.wr(CUR, MSG); s.wr(ERRW, err & 0xFFFFFFFF)
        for k, v in enumerate(msg):
            s.wr(MSG + k, v)
        for r, v in ((0x16, 0xC6000), (0x17, 0xC5E00), (0x14, 0xC6000 - 0x60)):
            s.set(r, v)
        for m, v in ((5, 0), (6, 1), (7, 0xFFFFFFFF), (13, 0), (14, 1)):
            s.set(0x20 + m, v)
        k = len(msg)
        s.setR(4, 0xC64D0); s.setR(7, k); s.setR(8, k); s.setR(9, (k - 1) & 0xFFFFFFFF); s.setR(13, 0x1234); s.setR(10, 0x5678)
        s.call(syms['DW_HANDLER'], 100000)
        return s
    dst, data = 0xC4000, [0x3F800000 + k for k in range(300)]
    s = case([dst] + data)
    say(s.R(14) == 1 and s.R(15) == 0, 'ssim: 300 words (more than one SPI frame): done, R15 = 0')
    say([s.rd(dst + k) for k in range(300)] == data and s.rd(dst + 300) == 0, 'ssim:   the words at the address, nothing past them')
    say(s.get(0x16) == 0xC6000 and s.get(0x17) == 0xC5E00 and s.R(13) == 0x1234 and s.R(10) == 0x5678,
        'ssim:   the dispatcher\'s I6, I7, R13, R10 as found')
    say(s.rd(CUR) == MSG + 301, 'ssim:   the whole body read')
    s = case([0xC4100])
    say(s.R(14) == 1 and s.R(15) == 0 and s.rd(CUR) == MSG + 1, 'ssim: an address and no data: done, one word read')
    s = case([])
    say(s.R(14) == 2 and s.R(0) == 0xFFFFFFDF and s.rd(CUR) == MSG, 'ssim: an empty body: error -0x21, nothing read')
    s = case([dst, 1, 2], err=-5)
    say(s.R(14) == 2 and s.R(0) == 0xFFFFFFFB, 'ssim: a read error: passed on (R0 = -5)')


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    cmd = int(a[a.index('--cmd') + 1], 0) if '--cmd' in a else 0x14
    pm = int(a[a.index('--pm') + 1], 0) if '--pm' in a else None
    if cmd not in FREE_CMDS:
        sys.exit(f'dspwrite_patch: command {cmd:#x} is not a free one ({", ".join(hex(c) for c in FREE_CMDS)})')
    import dsp_opt_port as dop
    base = os.path.abspath(a[0])
    old = dop.Image(base)
    msgs, ok = [], True

    def say(c, m):
        nonlocal ok
        ok &= bool(c)
        msgs.append(('  ok   ' if c else '  FAIL ') + m)
    tab = [old.data.get(TABLE + k) for k in range(NCMD)]
    if tab != STOCK_TABLE:
        sys.exit(f'dspwrite_patch: the command table at {TABLE:#x} is not the stock one (already patched?)')
    at, parcels = DISPATCH
    if [old.short.get(at + k) for k in range(len(parcels))] != parcels:
        sys.exit(f'dspwrite_patch: the dispatcher at {at:#x} is not the one this patch was written for')
    arc, _ = pa.load_l6ia_from_any(base)
    new, syms, code, pm = patch(arc, cmd, pm)
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_DspWrite.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}_DspWrite.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    say('ALL OK' in r.stdout, 'every archive checksum holds (l6ia_verify)')
    say(pa.load_l6ia_from_any(out)[0] == new, 'the packed .hxf unpacks to the written archive')
    img = dop.Image(out)
    want = list(STOCK_TABLE)
    want[cmd - 1] = pm
    say([img.data.get(TABLE + k) for k in range(NCMD)] == want, f'command {cmd:#x} -> {pm:#x}; the other 39 table words stock')
    say(all(img.code.get(pm + k) == w for k, w in enumerate(code)), f'the handler, {len(code)} instructions at {pm:#x}')
    say(img.short == old.short and all(img.code.get(k) == v for k, v in old.code.items())
        and all(img.data.get(k) == v for k, v in old.data.items() if k != TABLE + cmd - 1),
        'all other code and data as in the input image')
    sim_checks(say)
    print(f'handler {len(code)} instructions at {pm:#x}; command {cmd:#x}: body = address, then the words to write')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n'
          + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
