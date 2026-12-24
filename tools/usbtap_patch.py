#!/usr/bin/env python3
"""usbtap_patch.py - send the DSP's two stereo outputs to the USB core over the 192 kHz link, every audio block.

The frame loop's first instruction (`R4 = 0xc4611` at 0x175584; every pass of the loop starts there) becomes
`JUMP stub`; the stub ends with that instruction and `JUMP 0x175587`. (Its last word, `JUMP (PC, 0x175584)` at
0x175640, is one of several ways back to the top and runs only ~24 times a second.) The stub copies the last finished buffers of the two codec outputs (SPORT4A, SPORT4B; each three
32-word buffers of 16 stereo samples, chained 0xC4A40 -> 0xC4A60 -> 0xC4A80 and 0xC4AA0 -> 0xC4AC0 -> 0xC4AE0)
into the link buffer (SPORT5A; three 128-word buffers 0xC47A0 -> 0xC4820 -> 0xC48A0, 16 frames of 8 slots)
that the DMA just finished, so it goes out two buffers later:
    slot 0 = out A left | 1 (the USB core's frame marker), 1 = out A right, 2 = out B left, 3 = out B right,
    slots 4, 5 = input SPORT0A left, right; 6, 7 = input SPORT0B left, right (their buffers, 0xC4920.. and
    0xC4980.., are SPORT4A's minus 0x120 and 0xC0, with the same index).
The DMA's current buffer is read from its index registers (IISP4A 0x840, IISP5A 0x848). Then the stub restores its
registers and goes on with the loop. On the PC, USB channel n = slot n.

Data (normal words): CNT blocks copied, SAVE (6 words).
usage: python tools/usbtap_patch.py IMAGE.hxf          -> build/<image>_UsbTap.hxf
       python tools/usbtap_patch.py --read              (over USB, heartbeat image: blocks copied)
"""
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

SITE, SITE_TEXT, BACK = 0x175584, 'R4 = 0xc4611', 0x175587     # frame loop top: runs once a pass
STUB = 0x1CF000                    # short-word address (normal 0xE7800); stub and data in the free (never written)
D = 0xE7900                        # run 0xE6B79..0xE7BDE, clear of ownercnt/borrow/loadhook (0xE6800.., 0xE7400..)
CNT, SAVE, D_END = D, D + 1, D + 0x10            # SAVE: 8 words
OUT_A, OUT_B, LINK = (0xC4A40, 0xC4A60, 0xC4A80), (0xC4AA0, 0xC4AC0, 0xC4AE0), (0xC47A0, 0xC4820, 0xC48A0)
IISP4A, IISP5A = 0x840, 0x848
REGS = ('R0', 'R1', 'R3', 'I0', 'I1', 'I2', 'I3', 'I4')
IN_A, IN_B = -0x120, -0xC0       # SPORT0A / SPORT0B receive buffers, same index as SPORT4A's (all on PCG B)


def stub_src():
    a0, a1, a2 = OUT_A
    l0, l1, l2 = LINK
    assert OUT_B[0] - a0 == 0x60 and all(OUT_B[k] - OUT_A[k] == 0x60 for k in range(3))
    s = [f'DM({SAVE + k:#x}) = {r}' for k, r in enumerate(REGS)]
    s += [f'R0 = DM({CNT:#x})', 'R1 = 1', 'R0 = R0 + R1', f'DM({CNT:#x}) = R0']
    # source: the out-A buffer before the one the DMA is in
    s += [f'R0 = DM({IISP4A:#x})',
          f'I0 = {a2:#x}', f'R1 = {a1:#x}', 'COMP(R0, R1)', 'IF LT JUMP @src',
          f'I0 = {a0:#x}', f'R1 = {a2:#x}', 'COMP(R0, R1)', 'IF LT JUMP @src',
          f'I0 = {a1:#x}',
          '@src R0 = I0', 'R1 = 0x60', 'R0 = R0 + R1', 'I1 = R0',
          'R0 = I0', f'R1 = {-IN_A:#x}', 'R0 = R0 - R1', 'I3 = R0',
          'R0 = I0', f'R1 = {-IN_B:#x}', 'R0 = R0 - R1', 'I4 = R0']
    # destination: the link buffer before the one the DMA is in (it goes out two buffers later)
    s += [f'R0 = DM({IISP5A:#x})',
          f'I2 = {l2:#x}', f'R1 = {l1:#x}', 'COMP(R0, R1)', 'IF LT JUMP @dst',
          f'I2 = {l0:#x}', f'R1 = {l2:#x}', 'COMP(R0, R1)', 'IF LT JUMP @dst',
          f'I2 = {l1:#x}',
          '@dst R3 = 0x10']
    s += ['@loop R0 = DM(I0,1)', 'R1 = 1', 'R0 = R0 OR R1', 'DM(I2,1) = R0',
          'R0 = DM(I0,1)', 'DM(I2,1) = R0',
          'R0 = DM(I1,1)', 'DM(I2,1) = R0',
          'R0 = DM(I1,1)', 'DM(I2,1) = R0',
          'R0 = DM(I3,1)', 'DM(I2,1) = R0', 'R0 = DM(I3,1)', 'DM(I2,1) = R0',
          'R0 = DM(I4,1)', 'DM(I2,1) = R0', 'R0 = DM(I4,1)', 'DM(I2,1) = R0',
          'R3 = R3 - 1', 'IF NE JUMP @loop']
    s += [f'{r} = DM({SAVE + k:#x})' for k, r in enumerate(REGS)]
    s += [SITE_TEXT, f'JUMP {BACK:#x}']            # the displaced instruction, then on
    return s


def stub_parcels():
    import ddrmove_patch as dm
    src = stub_src()
    labels = {}
    for i, t in enumerate(src):
        if t.startswith('@'):
            labels[t.split()[0]] = STUB + 3 * i
    out = []
    for i, t in enumerate(src):
        if t.startswith('@'):
            t = t.split(None, 1)[1]
        for name, addr in labels.items():
            t = t.replace(name, f'{addr:#x}')
        p = dm.as_visa(t, STUB + 3 * i)
        assert len(p) == 3, (t, len(p))
        out += p
    return out


def build(base):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_port as dop, visa_dis as vd, ddrmove_patch as dm
    old = vd.load(base)
    got = vd.decode(old.sw, SITE)
    if dm.norm(got.text) != dm.norm(SITE_TEXT) or len(got.parcels) != 3:
        raise SystemExit(f'usbtap_patch: {SITE:#x} holds "{got.text}"')
    ps = stub_parcels()
    lo_n, hi_n = STUB // 2, (STUB + len(ps)) // 2 + 1
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag in (5, 2):
            lo, hi = dop.pm_parcel(addr) // 2, dop.pm_parcel(addr + cnt) // 2 + 1
        elif tag == 3 or (tag == 1 and addr >= 0x100000):
            lo, hi = addr // 2, (addr + cnt) // 2 + 1
        elif tag == 10:
            continue
        else:
            lo, hi = addr, addr + cnt
        for a0, a1 in ((lo_n, hi_n), (D, D_END)):
            if lo < a1 and a0 < hi:
                raise SystemExit(f'usbtap_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets {a0:#x}..{a1:#x}')
    w, blocks = dop.stream_blocks(l6ia.swap32(pa.get_entry_swapped(arc, 2)))
    site_txt = f'JUMP {STUB:#x}'
    new_site = dm.as_visa(site_txt, SITE)
    assert len(new_site) == 3
    done = 0
    for i, tag, cnt, addr in blocks:
        if tag == 3 and addr <= SITE and SITE + 3 <= addr + cnt:
            for k, v in enumerate(new_site):
                j = SITE + k - addr
                kk, sh = i + 3 + j // 2, 16 * (1 - (j & 1))
                w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
            done = 1
        if tag == 10 and addr <= SITE // 2 and (SITE + 2) // 2 < addr + cnt:
            for k, v in enumerate(new_site):
                sw = SITE + k
                kk, sh = i + 3 + sw // 2 - addr, 16 * (sw & 1)
                w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
            done = 1
    if not done:
        raise SystemExit('usbtap_patch: the hook site is not in a parcel or DDR2 record')
    pp = ps + [0] * (len(ps) & 1)
    rec3 = [3, len(pp), STUB] + [pp[2 * k] << 16 | pp[2 * k + 1] for k in range(len(pp) // 2)]
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w), rec3 + pa.pack_init_l32(D, [0] * (D_END - D)))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + '_UsbTap'
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    back = vd.load(out)
    ok_site = dm.norm(vd.decode(back.sw, SITE).text) == dm.norm(site_txt)
    ok_stub = all(back.sw.get(STUB + k) == v for k, v in enumerate(ps))
    print(f'usbtap: stub {len(ps) // 3} instructions at short {STUB:#x} (normal {lo_n:#x}), data {D:#x}..{D_END:#x}')
    print(('  ok   ' if ok_site and ok_stub else '  FAIL ') + 'read back: hook site and stub as built')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print(out)
    return out, ok_site and ok_stub and 'ALL OK' in r.stdout


def read():
    import hotpatch as hp
    d = hp.Dsp()
    try:
        print('blocks copied', d.read(CNT, 1)[0])
    finally:
        d.u.close()


def main():
    if '--read' in sys.argv:
        return read()
    out, ok = build(sys.argv[1])
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
