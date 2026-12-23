#!/usr/bin/env python3
"""loadhook_patch.py - a hook on the DSP's "create object" command (cmd 0x18), the step a preset load runs per object.

The command's handler (VISA 0x17630b, docs/dsp-to-arm-findings.md) reads its two header words, then creates the
object with `CJUMP 0x178e19 (DB)` at 0x17635a (R12 = header word a, R8 = words left, R4 = the stream). This points
that call at a stub in free Block 3 memory, which logs (R12, R4, R8) into a ring, counts the calls, restores its
registers and jumps on to 0x178e19 with the state the call made: the object is created exactly as before. It is the
place a per-preset loader would copy code in before an object that needs it is built.

Data (normal words): CNT calls, PTR next ring slot, SAVE (3), RING (3 words per call until full).
usage: python tools/loadhook_patch.py IMAGE.hxf [--check]  -> build/<image>_LoadHook.hxf
       python tools/loadhook_patch.py --read                  (over USB: count and the logged calls)
"""
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(os.path.dirname(ROOT), 'hx-stomp-nam-lite', 'tools', 'sharc')]

SITE = int(os.environ.get('LH_SITE', '0x17635a'), 0)        # cmd 0x18; cmd 3's per-object call: 0x175c6c -> 0x179535
TARGET = int(os.environ.get('LH_TARGET', '0x178e19'), 0)
STUB = int(os.environ.get('LH_STUB', '0x1CD000'), 0)     # short-word address (normal 0xE6800, free Block 3)
D = int(os.environ.get('LH_DATA', '0xE7400'), 0)
CNT, PTR, SAVE, RING, RING_END = D, D + 1, D + 2, D + 0x10, D + 0x200
# LH_TAIL: instead of a call site, a jump site: the site becomes `JUMP stub`, and the stub ends with this instruction
# (the site's own, which must not depend on where it runs). The dispatcher: LH_SITE=0x175a5f
# LH_TAIL="JUMP (M13,I12), R9 = R7 - 1" LH_REGS=R12,R7,R8 logs every command's number and length.
# A function entry: LH_TAIL="MODIFY(I7,-4); JUMP 0x17a8a2" (the displaced first instruction, then on to the second),
# LH_PRE="R2 = DM(M7,I6)" LH_REGS=R2,R4,R8 logs the return address (the caller) and the first two arguments.
TAIL = [t.strip() for t in os.environ['LH_TAIL'].split(';')] if os.environ.get('LH_TAIL') else None
PRE = [t.strip() for t in os.environ['LH_PRE'].split(';')] if os.environ.get('LH_PRE') else []
REGS = os.environ.get('LH_REGS', 'R12,R4,R8').split(',')
SHARE = os.environ.get('LH_SHARE') == '1'        # a second hook on an image that already has one: same data and ring, no data record


def stub_src():
    return [f'DM({SAVE:#x}) = R0', f'DM({SAVE + 1:#x}) = R1', f'DM({SAVE + 2:#x}) = I0', f'DM({SAVE + 3:#x}) = R2',
            *PRE,
            f'R0 = DM({CNT:#x})', 'R1 = 1', 'R0 = R0 + R1', f'DM({CNT:#x}) = R0',
            f'I0 = DM({PTR:#x})', 'R0 = I0', f'R1 = {RING_END - 2:#x}', 'COMP(R0, R1)', 'IF GE JUMP @done',
            *[f'DM(I0,M6) = {r}' for r in REGS], f'DM({PTR:#x}) = I0',
            f'@done R0 = DM({SAVE:#x})', f'R1 = DM({SAVE + 1:#x})', f'I0 = DM({SAVE + 2:#x})', f'R2 = DM({SAVE + 3:#x})',
            *(TAIL or [f'JUMP {TARGET:#x}'])]


def stub_parcels():
    import ddrmove_patch as dm
    src = stub_src()
    done = STUB + 3 * next(i for i, t in enumerate(src) if t.startswith('@done'))
    out = []
    for i, t in enumerate(src):
        t = t.replace('@done ', '').replace('@done', f'{done:#x}')
        out += dm.as_visa(t, STUB + 3 * i)
    return out


def build(base):
    import patch_amp as pa, l6ia, fxgate_patch as fg, dsp_opt_port as dop, visa_dis as vd, ddrmove_patch as dm
    old = vd.load(base)
    got = vd.decode(old.sw, SITE)
    want = TAIL[0] if TAIL else f'CJUMP {TARGET:#x} (DB)'
    if dm.norm(got.text) != dm.norm(want) or len(got.parcels) != 3:
        raise SystemExit(f'loadhook_patch: {SITE:#x} holds "{got.text}"')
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
        for a0, a1 in ((lo_n, hi_n),) + (() if SHARE else ((D, RING_END),)):
            if lo < a1 and a0 < hi:
                raise SystemExit(f'loadhook_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets {a0:#x}..{a1:#x}')
    w, blocks = dop.stream_blocks(l6ia.swap32(pa.get_entry_swapped(arc, 2)))
    site_txt = f'JUMP {STUB:#x}' if TAIL else f'CJUMP {STUB:#x} (DB)'
    new_site = dm.as_visa(site_txt, SITE)
    done = 0
    for i, tag, cnt, addr in blocks:
        if tag == 3 and addr <= SITE and SITE + 3 <= addr + cnt:
            for k, v in enumerate(new_site):
                j = SITE + k - addr
                kk, sh = i + 3 + j // 2, 16 * (1 - (j & 1))
                w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
            done = 1
        if tag == 10 and addr <= SITE // 2 and (SITE + 2) // 2 < addr + cnt:     # DDR2 VISA: word W = parcels 2W (low), 2W+1
            for k, v in enumerate(new_site):
                sw = SITE + k
                kk, sh = i + 3 + sw // 2 - addr, 16 * (sw & 1)
                w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
            done = 1
    if not done:
        raise SystemExit('loadhook_patch: the call site is not in a parcel or DDR2 record')
    pp = ps + [0] * (len(ps) & 1)
    rec3 = [3, len(pp), STUB] + [pp[2 * k] << 16 | pp[2 * k + 1] for k in range(len(pp) // 2)]
    data = [0, RING, 0, 0, 0] + [0] * 11
    e2n = pa.inject_sharc_ldr_blocks(struct.pack('<%dI' % len(w), *w), rec3 + ([] if SHARE else pa.pack_init_l32(D, data)))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + os.environ.get('LH_NAME', '_LoadHook')
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    back = vd.load(out)
    ok_site = dm.norm(vd.decode(back.sw, SITE).text) == dm.norm(site_txt)
    ok_stub = all(back.sw.get(STUB + k) == v for k, v in enumerate(ps))
    print(f'loadhook: stub {len(ps) // 3} instructions at short {STUB:#x} (normal {lo_n:#x}), data {D:#x}..{RING_END:#x}')
    print(('  ok   ' if ok_site and ok_stub else '  FAIL ') + 'read back: call site and stub as built')
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    return out, ok_site and ok_stub and 'ALL OK' in r.stdout


def check(out):
    """ssim has no VISA decoder, and the stub is all 48-bit instructions, so the same lines are assembled as ISA at a
    scratch address (the jump to 0x178e19 aimed at an end mark) and run with made-up registers: every register as it
    was, the count and one ring entry written, the ring full stops logging."""
    import sasm, ssim, dsp_opt_prove as P
    AT, END = 0x8F000, 0x8F100
    import re
    body = [re.sub(r'^JUMP 0x[0-9a-fA-F]+$', f'JUMP {END:#x}', t.replace('@done ', 'lh_done: ').replace('@done', 'lh_done'))
            for t in stub_src()]
    rn = {'R%d' % k: k for k in range(16)}
    secs, _ = sasm.assemble(f'.section pm {AT:#x}\n' + ''.join(f'    {t};\n' for t in body) +
                            f'.section pm {END:#x}\n    NOP;\n', 'lh')
    pm = {}
    for sec in secs:
        if sec.kind == 'pm':
            pm.update({sec.addr + i: w for i, w in enumerate(sec.words)})
    ok = True
    for n, full in ((0, 0), (1, 0), (2, 1)):
        s = P.FSim(n)
        s.pm, s.dm = dict(pm), {}
        for r in range(16):
            s.u[r] = 0x100 * n + r
        vals = [0xA000 + n, 0xC64D0, 7 + n]
        for r, v in zip(REGS, vals):
            s.u[rn[r]] = v
        s.u[0x26] = 1                                            # M6 = 1 (compiled C)
        s.u[0x16], s.u[0x27] = 0x9F000, 0xFFFFFFFF                # I6 (frame), M7 = -1
        pre_reg = PRE[0].split('=')[0].strip() if PRE else None   # LH_PRE loads the return address into this one
        s.dm[0x9F000 - 1] = vals[REGS.index(pre_reg)] if pre_reg in REGS else 0
        if TAIL:                                                 # the indirect jump lands on the end mark
            s.u[0x1C], s.u[0x2D] = END, 0                        # I12, M13
        ptr = RING_END - 2 if full else RING + 3 * n
        s.dm[CNT], s.dm[PTR] = n, ptr
        before = list(s.u)
        s.pc, steps = AT, 0
        while s.pc != END and steps < 200:
            s.step()
            steps += 1
        regs = [hex(r) for r in range(0x50) if s.u[r] != before[r] and not (TAIL and r == 9) and not (TAIL and r == 0x17)]
        ent = [s.dm.get(ptr + k, 0) for k in range(3)]
        want = [0, 0, 0] if full else [0xA000 + n, 0xC64D0, 7 + n]
        good = s.pc == END and not regs and s.dm[CNT] == n + 1 and ent == want and s.dm[PTR] == ptr + (0 if full else 3)
        ok &= good
        print(('  ok   ' if good else '  FAIL ') + f'ssim call {n}{" (ring full)" if full else ""}: {steps} steps, '
              f'registers changed {regs}, ring {[hex(x) for x in ent]}, count {s.dm[CNT]}')
    return ok


def read():
    import usb_read as ur
    r = ur.Reader()
    head = r.read(D, 2)
    n, ptr = head[0], head[1]
    k = max(0, min(ptr - RING, RING_END - RING))
    ring = r.read(RING, k) if k else []
    print(f'create-object calls: {n}; logged {k // 3}')
    for i in range(0, k, 3):
        print('  ' + ' '.join(f'{r}={ring[i + k]:#x}' for k, r in enumerate(REGS)))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--read':
        return read()
    out, ok = build(os.path.abspath(a[0]))
    if '--check' in a:
        ok &= check(out)
    print(out)
    print('ALL OK' if ok else 'PROBLEMS')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
