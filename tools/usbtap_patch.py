#!/usr/bin/env python3
"""usbtap_patch.py - send the DSP's outputs and inputs to the USB core over the 192 kHz link, every audio block.

The frame loop's first instruction (`R4 = 0xc4611` at 0x175584; every pass of the loop starts there) becomes
`JUMP stub`; the stub ends with that instruction and `JUMP 0x175587`. (Its last word, `JUMP (PC, 0x175584)` at
0x175640, is one of several ways back to the top and runs only ~24 times a second.) The stub copies the last
finished buffers of the two codec outputs (SPORT4A, SPORT4B; each three
32-word buffers of 16 stereo samples, chained 0xC4A40 -> 0xC4A60 -> 0xC4A80 and 0xC4AA0 -> 0xC4AC0 -> 0xC4AE0)
into the link buffer (SPORT5A; three 128-word buffers 0xC47A0 -> 0xC4820 -> 0xC48A0, 16 frames of 8 slots)
that the DMA just finished, so it goes out two buffers later:
    slot 0 = out A left | 1 (the USB core's frame marker), 1 = out A right, 2 = out B left, 3 = out B right,
    slots 4, 5 = input SPORT0A left, right; 6, 7 = input SPORT0B left, right (their buffers, 0xC4920.. and
    0xC4980.., are SPORT4A's minus 0x120 and 0xC0, with the same index).
The DMA's current buffer is read from its index registers (IISP4A 0x840, IISP5A 0x848). Then the stub restores its
registers and goes on with the loop. On the PC, USB channel n = slot n.

Stub at short-word 0x1CF000 and data at 0xE7900 (CNT blocks copied, SAVE 8 words): a run of Block 3 that the
firmware never writes. Needs v3.80 (the frame loop and buffer addresses are checked against it). Run it after
usbaudio_patch.py, which makes the USB core stream; the tap alone changes nothing audible.
usage: python tools/usbtap_patch.py IMAGE.hxf          -> build/<image>_UsbTap.hxf
"""
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc')]
STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')     # donor for hxf.py pack

SITE, SITE_TEXT, BACK = 0x175584, 'R4 = 0xc4611', 0x175587     # frame loop top: runs once a pass
STUB = 0x1CF000                    # short-word address (normal 0xE7800); stub and data in the free (never written)
D = 0xE7B00                        # run 0xE6B79..0xE7BDE of Block 3 (stub below it)
CNT, SAVE, D_END = D, D + 1, D + 0x10            # SAVE: 10 words
OUT_A, OUT_B, LINK = (0xC4A40, 0xC4A60, 0xC4A80), (0xC4AA0, 0xC4AC0, 0xC4AE0), (0xC47A0, 0xC4820, 0xC48A0)
IISP4A, IISP5A = 0x840, 0x848
REGS = ('R0', 'R1', 'R2', 'R3', 'I0', 'I1', 'I2', 'I3', 'I4', 'I5')
IN_A, IN_B = -0x120, -0xC0       # SPORT0A / SPORT0B receive buffers, same index as SPORT4A's (all on PCG B)


LOOPBACK = os.environ.get('USBTAP_LOOPBACK') == '1'
HB = os.environ.get('USBTAP_HB') == '1'     # call the resident heartbeat's install (then add it: tools/hbresident_patch.py)
PLAY = os.environ.get('USBTAP_PLAY', '1') == '1'   # playback: PC ch 1-2 mixed into the main out, PC ch 5 into the input
MIX_GAIN = D + 13                # float: PC ch 1-2 into main out L/R (0 = off); Windows' volume is the user's control
REAMP_GAIN = D + 14              # float: PC ch 5 added to the guitar input (0 = off); stereo players leave ch 5 silent
REAMP_CH = 5                      # not 3: Line 6's graph takes PC ch 3-4 itself (docs/usb-audio.md), so a DI there
                                  # would reach the blocks twice
MIX_DB = float(os.environ.get('USBTAP_MIX_DB', '0'))
REAMP_DB = float(os.environ.get('USBTAP_REAMP_DB', '0'))
SITE2, SITE2_TEXT, SITE2_BACK = 0x175643, 'CJUMP 0x8cb20 (DB)', 0x1755e8   # the loop's call of the audio graph   # test: USB channels 3-4 = what the PC plays on 1-2
LINK_IN = (0xC4620, 0xC46A0, 0xC4720)    # SPORT2A: the link from the ARM (what the PC plays), 3 x 128 words
FCNT = D + 11                    # loopback test: frame counter
BSAVE = D + 15                   # B1 while the PC's buffer is walked circularly
LAST = D + 12                    # the link buffer filled last: the loop runs several times a block, copy once


def _sel_out_a(prev, nxt, tag):
    """prev = the out-A buffer before the one its DMA is in, nxt = the one after (I registers)."""
    a0, a1, a2 = OUT_A
    return [f'R0 = DM({IISP4A:#x})',
            f'{prev} = {a2:#x}', f'{nxt} = {a1:#x}', f'R1 = {a1:#x}', 'COMP(R0, R1)', f'IF LT JUMP @{tag}',
            f'{prev} = {a0:#x}', f'{nxt} = {a2:#x}', f'R1 = {a2:#x}', 'COMP(R0, R1)', f'IF LT JUMP @{tag}',
            f'{prev} = {a1:#x}', f'{nxt} = {a0:#x}', f'@{tag} R0 = R0 - R0']


def _sel_pc(reg, tag):
    """reg = the PC's buffer (SPORT2A) with the index of the link buffer before SPORT5A's current one."""
    l0, l1, l2 = LINK
    d = l0 - LINK_IN[0]
    return [f'R0 = DM({IISP5A:#x})',
            f'R1 = {l2 - d:#x}', f'{reg} = R1', f'R1 = {l1:#x}', 'COMP(R0, R1)', f'IF LT JUMP @{tag}',
            f'R1 = {l0 - d:#x}', f'{reg} = R1', f'R1 = {l2:#x}', 'COMP(R0, R1)', f'IF LT JUMP @{tag}',
            f'R1 = {l1 - d:#x}', f'{reg} = R1', f'@{tag} R0 = R0 - R0'] + _align_pc(reg, tag)


def _align_pc(reg, tag):
    """The PC's frame does not start at word 0: each stream start puts its channel 1 at some word 0..7 of the
    frames (seen 3, 0, 2). Channel 1 carries a marker, bit 0 (the 24-bit samples leave the low byte 0): step reg
    to the first word with it. reg then walks the 3-buffer ring circularly (B1/L1; undone by _unalign_pc), so a
    frame that starts late in the buffer finishes in the next one. No marker (nothing playing): word 0."""
    assert reg == 'I1'
    return ['R0 = I1', 'R1 = B1', f'DM({BSAVE:#x}) = R1', f'B1 = {LINK_IN[0]:#x}', 'L1 = 0x180', 'I1 = R0',
            'R3 = 8', 'R1 = 1',
            f'@{tag}s R0 = DM(I1,1)', 'R0 = R0 AND R1', f'IF NE JUMP @{tag}f', 'R3 = R3 - 1', f'IF NE JUMP @{tag}s',
            'MODIFY(I1, -8)', f'JUMP @{tag}e',
            f'@{tag}f MODIFY(I1, -1)', f'@{tag}e R0 = R0 - R0']


def _unalign_pc():
    return ['L1 = 0', f'R0 = DM({BSAVE:#x})', 'B1 = R0']


def play_src():
    """@pre (the loop jumps here instead of calling the audio graph): reamp, call the graph returning to @post;
    @post: mix, back to the loop."""
    save = [f'DM({SAVE + k:#x}) = {r}' for k, r in enumerate(REGS)]
    load = [f'{r} = DM({SAVE + k:#x})' for k, r in enumerate(REGS)]
    s = ['@pre ' + save[0]] + save[1:]
    if HB:          # the resident heartbeat (tools/hbresident_patch.py): installed once, on the first frame
        import hbresident_patch as hbr
        s += [f'R0 = DM({hbr.layout()["HB_ON"][0]:#x})', 'R0 = PASS R0', f'IF EQ CALL {hbr.HB_AT:#x}']
    # reamp: the input buffer the graph reads next (the one SPORT0A finished, same index as out A's previous)
    # += PC ch REAMP_CH * REAMP_GAIN; its second slot (the converter 24 dB hotter) gets 16 x that
    s += [f'R2 = DM({REAMP_GAIN:#x})', 'R2 = PASS R2', 'IF EQ JUMP @rx']
    s += _sel_out_a('I0', 'I5', 'rsa') + _sel_pc('I1', 'rpc')
    s += ['R0 = I0', f'R1 = {-IN_A:#x}', 'R0 = R0 - R1', 'I3 = R0', 'R3 = 0x10',
          f'MODIFY(I1, {REAMP_CH - 1})',
          '@rlp R0 = DM(I1,8)', 'F0 = FLOAT R0', 'F0 = F0 * F2', 'R1 = DM(I3,0)', 'F1 = FLOAT R1', 'F1 = F0 + F1',
          'R1 = FIX F1', 'DM(I3,1) = R1', 'R1 = 4', 'F0 = SCALB F0 BY R1', 'R1 = DM(I3,0)', 'F1 = FLOAT R1',
          'F1 = F0 + F1', 'R1 = FIX F1', 'DM(I3,1) = R1',
          'R3 = R3 - 1', 'IF NE JUMP @rlp'] + _unalign_pc()
    s += ['@rx R0 = R0 - R0']
    s += load + ['CJUMP 0x8cb20 (DB)', 'DM(I7,M7) = R2', 'DM(I7,M7) = @postm1']
    s += ['@post ' + save[0]] + save[1:]
    # mix: out A's previous buffer (the one the graph just wrote) += PC ch 1-2 * MIX_GAIN; FIX saturates
    s += [f'R2 = DM({MIX_GAIN:#x})', 'R2 = PASS R2', 'IF EQ JUMP @mx']
    s += _sel_out_a('I0', 'I5', 'msa') + _sel_pc('I1', 'mpc')
    s += ['R3 = 0x20',
          '@mlp R0 = DM(I1,1)', 'F0 = FLOAT R0', 'F0 = F0 * F2', 'R1 = DM(I0,0)', 'F1 = FLOAT R1', 'F0 = F0 + F1',
          'R0 = FIX F0', 'DM(I0,1) = R0', 'R0 = R3', 'R1 = 1', 'R0 = R0 AND R1', 'IF EQ JUMP @mnx',
          'MODIFY(I1, 6)',
          '@mnx R3 = R3 - 1', 'IF NE JUMP @mlp'] + _unalign_pc()
    s += ['@mx R0 = R0 - R0']
    s += load + [f'JUMP {SITE2_BACK:#x}']
    return s


def stub_src():
    a0, a1, a2 = OUT_A
    l0, l1, l2 = LINK
    assert OUT_B[0] - a0 == 0x60 and all(OUT_B[k] - OUT_A[k] == 0x60 for k in range(3))
    s = [f'DM({SAVE + k:#x}) = {r}' for k, r in enumerate(REGS)]
    s += [f'R0 = DM({CNT:#x})', 'R1 = 1', 'R0 = R0 + R1', f'DM({CNT:#x}) = R0']
    # source: the out-A buffer before the one the DMA is in
    s += [f'R0 = DM({IISP4A:#x})',
          f'I0 = {a2:#x}', f'I5 = {a1:#x}', f'R1 = {a1:#x}', 'COMP(R0, R1)', 'IF LT JUMP @src',
          f'I0 = {a0:#x}', f'I5 = {a2:#x}', f'R1 = {a2:#x}', 'COMP(R0, R1)', 'IF LT JUMP @src',
          f'I0 = {a1:#x}', f'I5 = {a0:#x}',
          '@src R0 = I0', 'R1 = 0x60', 'R0 = R0 + R1', 'I1 = R0',
          'R0 = I0', f'R1 = {-IN_A:#x}', 'R0 = R0 - R1', 'I3 = R0',
          'R0 = I0', f'R1 = {-IN_B:#x}', 'R0 = R0 - R1', 'I4 = R0']
    # destination: the link buffer before the one the DMA is in (it goes out two buffers later)
    s += [f'R0 = DM({IISP5A:#x})',
          f'I2 = {l2:#x}', f'R1 = {l1:#x}', 'COMP(R0, R1)', 'IF LT JUMP @dst',
          f'I2 = {l0:#x}', f'R1 = {l2:#x}', 'COMP(R0, R1)', 'IF LT JUMP @dst',
          f'I2 = {l1:#x}',
          f'@dst R0 = DM({LAST:#x})', 'R1 = I2', 'COMP(R0, R1)', 'IF EQ JUMP @done',
          f'DM({LAST:#x}) = R1', 'R3 = 0x10']
    if LOOPBACK:        # I1 = the SPORT2A buffer with the destination's index (both links run off one clock)
        s += ['R0 = I2', f'R1 = {LINK[0] - LINK_IN[0]:#x}', 'R0 = R0 - R1', 'I1 = R0']
    s += ['@loop R0 = DM(I0,1)', 'R1 = 1', 'R0 = R0 OR R1', 'DM(I2,1) = R0',
          'R0 = DM(I0,1)', 'DM(I2,1) = R0',
          'R0 = DM(I1,1)', 'DM(I2,1) = R0']
    if LOOPBACK:        # slot 3 = a frame counter (<< 8), then skip the PC frame's other 7 words
        s += [f'R0 = DM({FCNT:#x})', 'R1 = 0x100', 'R0 = R0 + R1', f'DM({FCNT:#x}) = R0', 'DM(I2,1) = R0',
              'R0 = I1', 'R1 = 0x7', 'R0 = R0 + R1', 'I1 = R0']
    else:
        s += ['R0 = DM(I1,1)', 'DM(I2,1) = R0']
    s += ['R0 = DM(I3,1)', 'DM(I2,1) = R0', 'R0 = DM(I3,1)', 'DM(I2,1) = R0',
          'R0 = DM(I4,1)', 'DM(I2,1) = R0', 'R0 = DM(I4,1)', 'DM(I2,1) = R0',
          'R3 = R3 - 1', 'IF NE JUMP @loop']
    s += [f'@done {REGS[0]} = DM({SAVE:#x})'] + [f'{r} = DM({SAVE + k:#x})' for k, r in enumerate(REGS) if k]
    s += [SITE_TEXT, f'JUMP {BACK:#x}']            # the displaced instruction, then on
    return s


# Entry 2 loader records: words of payload after the 3-word header, by tag
LDR_WORDS = {5: lambda c: ((c + 1) & ~1) * 3 // 2, 4: lambda c: c, 3: lambda c: (c + 1) // 2,
             6: lambda c: c * 2, 10: lambda c: c, 9: lambda c: c, 1: lambda c: 0, 2: lambda c: 0}


def ldr_records(e2):
    """[(word index, tag, count, address)] of Entry 2's loader stream up to its FINAL_INIT."""
    w = struct.unpack('<%dI' % (len(e2) // 4), e2)
    out, i = [], 384
    while w[i] != 0:
        tag, cnt, addr = w[i:i + 3]
        assert tag in LDR_WORDS, f'Entry 2 loader desync at word {i}: tag {tag:#x}'
        out.append((i, tag, cnt, addr))
        i += 3 + LDR_WORDS[tag](cnt)
    return out


def asm48(src, at):
    """One 48-bit instruction as 3 VISA parcels (a 48-bit VISA instruction has the ISA encoding)."""
    import sasm
    secs, _ = sasm.assemble(f'.section pm {at:#x}\n {src};\n', 'mv')
    w = [s for s in secs if s.kind == 'pm'][0].words
    assert len(w) == 1, src
    return [w[0] >> 32 & 0xFFFF, w[0] >> 16 & 0xFFFF, w[0] & 0xFFFF]


def parcel_slots(blocks, at, n):
    """[(word index, shift)] holding short-word parcels at..at+n-1 in the loader stream (tag 3 parcel records,
    tag 10 DDR2 VISA records), or None."""
    for i, tag, cnt, addr in blocks:
        if tag == 3 and addr <= at and at + n <= addr + cnt:
            return [(i + 3 + (at + k - addr) // 2, 16 * (1 - ((at + k - addr) & 1))) for k in range(n)]
        if tag == 10 and addr <= at // 2 and (at + n - 1) // 2 < addr + cnt:
            return [(i + 3 + (at + k) // 2 - addr, 16 * ((at + k) & 1)) for k in range(n)]
    return None


def parcels_of(image, at, n):
    """The n short-word parcels at at in an image's Entry 2 (None where no record loads them)."""
    import patch_amp as pa, l6ia, dsp_opt_port as dop
    arc, _ = pa.load_l6ia_from_any(image)
    w, blocks = dop.stream_blocks(l6ia.swap32(pa.get_entry_swapped(arc, 2)))
    if any(t == 3 and a <= at < a + c for _, t, c, a in blocks):
        sl = parcel_slots(blocks, at, n)
        return [w[k] >> sh & 0xFFFF for k, sh in sl] if sl else None
    sl = parcel_slots(blocks, at, n)
    return [w[k] >> sh & 0xFFFF for k, sh in sl] if sl else None


def data_init():
    f = lambda db: struct.unpack('<I', struct.pack('<f', 10 ** (db / 20)))[0]
    w = [0] * (D_END - D)
    if PLAY:
        w[MIX_GAIN - D], w[REAMP_GAIN - D] = f(MIX_DB), f(REAMP_DB)
    return w


def stub_parcels():
    src = stub_src() + (play_src() if PLAY else [])
    labels = {}
    for i, t in enumerate(src):
        if t.startswith('@'):
            labels[t.split()[0]] = STUB + 3 * i
    if PLAY:
        labels['@postm1'] = labels['@post'] - 1        # the callee returns to the pushed address + 1
    labels = dict(sorted(labels.items(), key=lambda kv: -len(kv[0])))   # @postm1 before @post
    out = []
    for i, t in enumerate(src):
        if t.startswith('@'):
            t = t.split(None, 1)[1]
        for name, addr in labels.items():
            t = t.replace(name, f'{addr:#x}')
        out += asm48(t, STUB + 3 * i)
    return out


def build(base):
    import patch_amp as pa, l6ia, dsp_opt_port as dop
    got = parcels_of(base, SITE, 3)
    if got != asm48(SITE_TEXT, SITE):
        raise SystemExit(f'usbtap_patch: {SITE:#x} does not hold "{SITE_TEXT}" (not v3.80, or already patched)')
    ps = stub_parcels()
    lo_n, hi_n = STUB // 2, (STUB + len(ps)) // 2 + 1
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in ldr_records(e2):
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
    new_site = asm48(site_txt, SITE)
    sl = parcel_slots(blocks, SITE, 3)
    if not sl:
        raise SystemExit('usbtap_patch: the hook site is not in a parcel or DDR2 record')
    for (kk, sh), v in zip(sl, new_site):
        w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
    if PLAY:
        if parcels_of(base, SITE2, 3) != asm48(SITE2_TEXT, SITE2):
            raise SystemExit(f'usbtap_patch: {SITE2:#x} does not hold "{SITE2_TEXT}"')
        pre = STUB + 3 * len(stub_src())
        sl2 = parcel_slots(blocks, SITE2, 3)
        if not sl2:
            raise SystemExit('usbtap_patch: the graph call is not in a parcel or DDR2 record')
        for (kk, sh), v in zip(sl2, asm48(f'JUMP {pre:#x}', SITE2)):
            w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
    pp = ps + [0] * (len(ps) & 1)
    rec3 = [3, len(pp), STUB] + [pp[2 * k] << 16 | pp[2 * k + 1] for k in range(len(pp) // 2)]
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w), rec3 + pa.pack_init_l32(D, data_init()))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + ('_UsbTapLoop' if LOOPBACK else '_UsbTapPlay' + ('HB' if HB else '') + ('' if MIX_DB == REAMP_DB == 0 else f'_m{MIX_DB:g}_r{REAMP_DB:g}') if PLAY else '_UsbTap')
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    ok_site = parcels_of(out, SITE, 3) == new_site
    ok_stub = parcels_of(out, STUB, len(ps)) == ps
    print(f'usbtap: stub {len(ps) // 3} instructions at short {STUB:#x} (normal {lo_n:#x}), data {D:#x}..{D_END:#x}')
    print(('  ok   ' if ok_site and ok_stub else '  FAIL ') + 'read back: hook site and stub as built')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print(out)
    return out, ok_site and ok_stub and 'ALL OK' in r.stdout


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    out, ok = build(sys.argv[1])
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
