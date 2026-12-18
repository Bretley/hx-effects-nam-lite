"""tw_patch.py - tripwire image: each cold function's entry jumps to a stub that marks DM(HIT + k) = PC (nonzero), runs
the displaced instruction(s) and jumps back. usage: python tw_patch.py BASE.hxf COLD.json OUT.hxf
Stubs: one new ISA loader block at STUB (Block 2 gap: normal 0xC0000 + 1.5 x (A - 0xC0000), clear of all loads).
VISA entries: the first instructions covering >= 3 parcels become one 3-parcel JUMP (the 48-bit form); the displaced
VISA instructions are re-encoded as ISA (sasm) and checked by disassembling both forms to the same text.
"""
import json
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

STUB, HIT = 0xC4D00, 0x325800
NORM = lambda a: 0xC0000 + (3 * (a - 0xC0000)) // 2  # noqa: E731


def asm(src, at):
    secs, _ = sasm.assemble(f'.section pm {at:#x}\n' + src, 'tw')
    return [s for s in secs if s.kind == 'pm'][0].words


def norm_text(t):
    return re.sub(r'\s+', ' ', t.strip().rstrip(';')).lower()


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    base, coldp, out = sys.argv[1:4]
    cold = [c for c in json.load(open(coldp)) if c['ok']]
    old = vd.load(base)
    # region must be free: no loaded ISA in STUB.., no normal-word loads over its image
    lines, k_of, at = [], {}, STUB
    stubs = []
    for k, c in enumerate(cold):
        f, n = c['f'], c['n']
        body = [f'DM({HIT + k:#x}) = PC;']
        if c['isa']:
            disp = [old.pm[f]]
        else:
            disp = []
            for t in c['ins']:
                w = asm(f' {t};\n', 0)
                assert len(w) == 1, (hex(f), t)
                back = vd.isa_text(w[0], 0)
                assert back and norm_text(back) == norm_text(t), (hex(f), t, back)
                disp.append(w[0])
        stubs.append((f, n, c['isa'], disp))
    # lay out: per stub [mark, disp..., JUMP back]
    words, entry = [], {}
    for k, (f, n, isa, disp) in enumerate(stubs):
        a = STUB + len(words)
        entry[f] = a
        words += asm(f' DM({HIT + k:#x}) = PC;\n', a)
        words += disp
        words += asm(f' JUMP {f + n:#x};\n', STUB + len(words))
    end = STUB + len(words)
    assert NORM(end) <= 0xC7674 and NORM(STUB) >= 0xC7328, (hex(NORM(STUB)), hex(NORM(end)))
    assert not any(STUB <= a < end for a in old.pm), 'stub region already holds code'
    assert not any(NORM(STUB) <= a < NORM(end) + 2 for a in old.dm), 'stub region overlaps loaded data'
    # Entry 2 edits
    d, _ = pa.load_l6ia_from_any(base)
    e2 = l6ia.swap32(pa.get_entry_swapped(d, 2))
    w, blocks = dop.stream_blocks(e2)
    own5, own3 = {}, {}
    for i, tag, cnt, addr in blocks:
        if tag == 0:
            break
        if tag in (5, 2):
            for j in range(cnt):
                own5[addr + j] = (i, tag, addr)
        if tag in (3, 1):
            for j in range(cnt):
                own3[addr + j] = (i, tag, addr)
    want_pm, want_sw = {}, {}
    for f, n, isa, disp in stubs:
        jw = asm(f' JUMP {entry[f]:#x};\n', f)[0]
        if isa:
            want_pm[f] = jw
        else:
            ps = [jw >> 32 & 0xFFFF, jw >> 16 & 0xFFFF, jw & 0xFFFF]
            ins = vd.decode({f: ps[0], f + 1: ps[1], f + 2: ps[2]}, f)
            assert len(ins.parcels) == 3 and norm_text(ins.text) == f'jump {entry[f]:#x}', (hex(f), ins.text)
            for j in range(3):
                want_sw[f + j] = ps[j]
    for a, v in want_pm.items():
        i, tag, b = own5[a]
        assert tag == 5
        j = a - b
        kk, o = i + 3 + (6 * j) // 4, (6 * j) % 4
        raw = bytearray(struct.pack('<2I', w[kk], w[kk + 1]))
        raw[o:o + 6] = v.to_bytes(6, 'little')
        w[kk], w[kk + 1] = struct.unpack('<2I', bytes(raw))
    for a, v in want_sw.items():
        i, tag, b = own3[a]
        assert tag == 3, hex(a)
        j = a - b
        kk, sh = i + 3 + j // 2, 16 * (1 - (j & 1))
        w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
    # new ISA block before FINAL_INIT
    fin = blocks[-1][0]
    cnt = len(words)
    pad = words + [0] * (cnt & 1)
    raw = b''.join(x.to_bytes(6, 'little') for x in pad)
    blk = [5, cnt, STUB] + list(struct.unpack('<%dI' % (len(raw) // 4), raw))
    w = w[:fin] + blk + w[fin:]
    new_e2 = struct.pack('<%dI' % len(w), *w)
    assert len(new_e2) <= 0x80000
    new, _, _ = l6ia.rebuild_archive(d, {2: l6ia.swap32(new_e2)})
    image = out[:-4] + '.l6ia'
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, R + '/tools/hxf.py', 'pack', image, out, '--donor',
                    fg.STOCK], check=True,
                   capture_output=True)
    # read back
    nb = vd.load(out)
    bad = []
    for a in set(old.pm) | set(nb.pm):
        exp = want_pm.get(a, old.pm.get(a)) if not STUB <= a < end else words[a - STUB]
        if nb.pm.get(a) != exp:
            bad.append(f'pm {a:#x}')
    for a in set(old.sw) | set(nb.sw):
        if nb.sw.get(a) != want_sw.get(a, old.sw.get(a)):
            bad.append(f'sw {a:#x}')
    if nb.dm != old.dm:
        bad.append('dm changed')
    r = subprocess.run([sys.executable, R + '/tools/l6ia_verify.py', image], capture_output=True, text=True)
    if 'ALL OK' not in r.stdout:
        bad.append('l6ia_verify')
    print(f'{len(stubs)} tripwires ({sum(1 for s in stubs if s[2])} ISA, {sum(1 for s in stubs if not s[2])} VISA), '
          f'stubs {STUB:#x}..{end:#x} ({cnt} instructions), hits at {HIT:#x}..{HIT + len(stubs) - 1:#x}')
    print('read back: ' + ('OK' if not bad else f'{len(bad)} problems: {bad[:5]}'))
    json.dump([dict(k=k, f=s[0], isa=s[2]) for k, s in enumerate(stubs)], open(out[:-4] + '_tw.json', 'w'))


if __name__ == '__main__':
    main()
