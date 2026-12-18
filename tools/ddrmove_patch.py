"""ddrmove_patch.py - move a VISA function out of internal memory into DDR2, to free its internal words.

usage: python tools/ddrmove_patch.py BASE.hxf OUT.hxf --func START:END --at WORD [--mark WORD]

START..END (short-word addresses, END inclusive) is the function's whole body: nothing outside it may branch into it
but to START (tools: an xref scan), and its PC-relative branches must stay inside it (checked here). The body is copied
verbatim, as parcels, into a new tag-10 loader record at DDR2 word WORD (short-word 2 x WORD, low half first, as the
stock DDR2 code is stored); relative branches keep working because the whole body moves together; absolute targets and
data addresses are untouched. START becomes a 3-parcel JUMP to the copy, and the rest of the old body a trap: 3-parcel
JUMP-to-itself units (a leftover parcel or two keep their old contents), so any stray entry shows as a stuck PC in the
heartbeat. --mark: the copy starts with DM(MARK) = PC, so a read of DM(MARK) shows the copy ran (zero MARK at boot with
dspsend_patch.py --blob).

Checks: every instruction of the copy disassembles to the original's text with PC-relative targets moved by the same
distance; the read-back image holds exactly the wanted parcels and nothing else changed; l6ia_verify.
"""
import os
import re
import struct
import subprocess
import sys

R = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [R + '/tools', R + '/tools/sharc', os.environ.get('UPSTREAM_SHARC', 'E:/Projects/hx-stomp-nam-lite/tools/sharc')]
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
import dsp_opt_port as dop  # noqa: E402
import sasm  # noqa: E402
import visa_dis as vd  # noqa: E402
import fxgate_patch as fg  # noqa: E402

REL = re.compile(r'\(PC,\s*(0x[0-9a-f]+)\)', re.I)


def asm48(src, at):
    secs, _ = sasm.assemble(f'.section pm {at:#x}\n {src};\n', 'mv')
    w = [s for s in secs if s.kind == 'pm'][0].words
    assert len(w) == 1, src
    return [w[0] >> 32 & 0xFFFF, w[0] >> 16 & 0xFFFF, w[0] & 0xFFFF]


def norm(t):
    return re.sub(r'\s+', ' ', (t or '').strip().rstrip(';')).lower()


def as_visa(src, at):
    """A 48-bit instruction as 3 VISA parcels at short-word address at, checked by decoding it back."""
    ps = asm48(src, at)
    ins = vd.decode({at: ps[0], at + 1: ps[1], at + 2: ps[2]}, at)
    assert len(ins.parcels) == 3 and norm(ins.text) == norm(src), (src, ins.text)
    return ps


def main():
    a = sys.argv[1:]
    if len(a) < 4 or '--func' not in a or '--at' not in a:
        sys.exit(__doc__)
    base, out = a[0], a[1]
    lo, hi = (int(x, 16) for x in a[a.index('--func') + 1].split(':'))
    word = int(a[a.index('--at') + 1], 16)
    mark = int(a[a.index('--mark') + 1], 16) if '--mark' in a else None
    dst = 2 * word                                       # the copy's short-word address
    old = vd.load(base)
    body = [old.sw[x] for x in range(lo, hi + 1)]
    assert all(x in old.sw for x in range(lo, hi + 1)), 'body not all loaded VISA'
    assert not any(dst <= x < dst + 2 * (hi - lo + 8) for x in old.sw), 'DDR2 target already holds code'

    # the copy: [marker] + body, decoded and compared instruction by instruction
    pre = as_visa(f'DM({mark:#x}) = PC', dst) if mark is not None else []
    copy = pre + body
    cmap = {dst + i: p for i, p in enumerate(copy)}
    x, y, n = lo, dst + len(pre), 0
    while x <= hi:
        io, ic = vd.decode(old.sw, x), vd.decode(cmap, y)
        assert len(io.parcels) == len(ic.parcels), hex(x)
        to = REL.findall(io.text or '')
        for t in to:
            assert lo <= int(t, 16) <= hi, f'{x:#x}: PC-relative branch out of the body: {io.text}'
        want = REL.sub(lambda m: f'(PC, {int(m.group(1), 16) - lo + dst + len(pre):#x})', io.text)
        assert norm(ic.text) == norm(want), (hex(x), io.text, ic.text)
        x += len(io.parcels)
        y += len(ic.parcels)
        n += 1
    assert x == hi + 1, 'body does not end on an instruction boundary'

    # the old body: entry JUMP, then traps
    want_sw = {}
    for i, p in enumerate(as_visa(f'JUMP {dst:#x}', lo)):
        want_sw[lo + i] = p
    t = lo + 3
    while t + 3 <= hi + 1:
        for i, p in enumerate(as_visa(f'JUMP {t:#x}', t)):
            want_sw[t + i] = p
        t += 3

    # Entry 2: patch the short-word records in place; add the tag-10 record before FINAL_INIT
    d, _ = pa.load_l6ia_from_any(base)
    e2 = l6ia.swap32(pa.get_entry_swapped(d, 2))
    w, blocks = dop.stream_blocks(e2)
    own3 = {}
    for i, tag, cnt, addr in blocks:
        if tag == 0:
            break
        if tag in (3, 1):
            for j in range(cnt):
                own3[addr + j] = (i, tag, addr)
    for adr, v in want_sw.items():
        i, tag, b = own3[adr]
        assert tag == 3, hex(adr)
        j = adr - b
        kk, sh = i + 3 + j // 2, 16 * (1 - (j & 1))
        w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
    pad = copy + [0] * (len(copy) & 1)
    words = [pad[2 * k] | pad[2 * k + 1] << 16 for k in range(len(pad) // 2)]   # low half first
    fin = blocks[-1][0]
    w = w[:fin] + [10, len(words), word] + words + w[fin:]
    new_e2 = struct.pack('<%dI' % len(w), *w)
    assert len(new_e2) <= 0x80000
    new, _, _ = l6ia.rebuild_archive(d, {2: l6ia.swap32(new_e2)})
    image = out[:-4] + '.l6ia'
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, R + '/tools/hxf.py', 'pack', image, out, '--donor', fg.STOCK], check=True,
                   capture_output=True)

    # read back
    nb = vd.load(out)
    bad = []
    for adr in set(old.sw) | set(nb.sw):
        exp = cmap.get(adr, want_sw.get(adr, old.sw.get(adr)))
        if nb.sw.get(adr) != exp:
            bad.append(f'sw {adr:#x}')
    if nb.pm != old.pm:
        bad.append('pm changed')
    if nb.dm != old.dm:
        bad.append('dm changed')
    r = subprocess.run([sys.executable, R + '/tools/l6ia_verify.py', image], capture_output=True, text=True)
    if 'ALL OK' not in r.stdout:
        bad.append('l6ia_verify')
    print(f'moved {lo:#x}..{hi:#x} ({hi - lo + 1} parcels, {n} instructions) to DDR2 word {word:#x} (short {dst:#x})'
          f'{f", marker DM({mark:#x})" if mark is not None else ""}; old body: entry JUMP + {(t - lo - 3) // 3} traps')
    print('read back: ' + ('OK' if not bad else f'{len(bad)} problems: {bad[:5]}'))


if __name__ == '__main__':
    main()
