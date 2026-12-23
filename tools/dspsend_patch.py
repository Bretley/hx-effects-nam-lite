#!/usr/bin/env python3
"""dspsend_patch.py - the ARM side of the DSP write command: blocks of words sent to the DSP at start-up.

usage: python tools/dspsend_patch.py IMAGE.hxf --test [--cmd 0x14]
       python tools/dspsend_patch.py IMAGE.hxf --lightamp build/all_..._manifest.json
       python tools/dspsend_patch.py IMAGE.hxf --blob 0xC4000:words.bin [--blob ...] [--sends SENDS.json]

--lightamp: the light amp engine's table bodies (build_all.py with LIGHTAMP=...: the manifest's lightamp.sends,
each body then each model's "loaded" word); the image must hold zeros where each goes.

IMAGE must already have the DSP handler (tools/dspwrite_patch.py): command CMD (default 0x14) writes a message's
body, `address, words...`, at the address. This patch sends such messages once, at start-up, right after the DSP's
root program has loaded (main.c's "Load DSP Root", `bl 0x28115188` at 0x280e8998, which is dspManager's asset
load 0x1000a5c8 with asset 0): the call goes to a stub in a new Entry 0 segment, which makes the stock call and,
when it succeeded, sends every block of its table:

  lock the DSP manager's mutex (0x28115670, as the parameter-batch sender 0x10009648 does: 0x100876ec / 0x1008770c)
  per block {DSP address, words, pointer}:
      header through 0x1000aa54 (the client's command builder: client 0x28115688, target -1, cmd, the address word
      as its one argument, payload bytes): `cmd << 24 | 1 + words`, -1, address
      the words through the client's port (client[1]: its write method, vtable word 1), 0x200 bytes at a time,
      as 0x1000addc streams its payloads
  0x1000bf94 (the batch sender's last step after a send), unlock
  results kept at STATUS (blocks sent, the last error, the stock call's result) for tools/memwin.py peek

--test: a 104-word pattern (0xD5A70000 + k) to DSP 0xC7A00 (Block 2's gap: no loader record writes there, and no
build puts data there), and the Probe's Mode Mem page table (hostprobe_kernel.py PAGES) pointed at it, so a Probe
in Mode Mem plays it back (tools/dsp_mem.py listen). Needs an image with the Probe (build.py --dsprig).

Checks (unicorn, the stub with stand-ins for every call): the stock call's arguments and result passed through; the
mutex locked, then released; per block the header call's arguments and the exact bytes written to the port; nothing
sent when the stock call failed.
"""
import hashlib
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(ROOT, 'effects', 'hostprobe', 'sharc')]
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
from amps_group import add_segment  # noqa: E402
from thumb1 import Asm, bl_bytes  # noqa: E402

SEG_VA = 0x29060000                   # SDRAM nothing uses (docs/amps-findings.md "Room"); after the other patches'
SITE, STOCK_CALL = 0x280E8998, 0x28115188
MUTEX, LOCK, UNLOCK = 0x28115670, 0x100876EC, 0x1008770C
MGR, CLIENT = 0x28115678, 0x28115688
BUILD_HDR, KICK = 0x1000AA54, 0x1000BF94
CHUNK = 0x200
TEST_ADDR, TEST_WORDS = 0xC7A00, 104
DSP_TABLE, DSP_DEFAULT = 0xC53F5, 0x175A62


def blx(a, rm):
    a.data(struct.pack('<H', 0x4780 | rm << 3))


def segment(blocks, cmd):
    """(segment bytes, labels): the stub, its literals, STATUS, the block table, the blocks' words."""
    a = Asm(SEG_VA)
    a.push(4, 5, 6, 7, 'lr')
    a.bl(STOCK_CALL)                   # r0, r1 as the caller set them
    a.mov(4, 0)
    a.ldr_lit(5, 'status')
    a.str(4, 5, 8)                     # STATUS+8: the stock call's result
    a.cmp_i(4, 0)
    a.bcc('lt', 'done')
    a.ldr_lit(0, 'mutex')
    a.ldr_lit(3, 'lock')
    blx(a, 3)
    a.ldr_lit(5, 'table')
    a.label('next')
    a.ldr(6, 5, 4)                     # words
    a.cmp_i(6, 0)
    a.bcc('eq', 'unlock')
    a.sub_sp(8)
    a.lsls_i(1, 6, 2)
    a.str_sp(1, 4)                     # payload bytes
    a.movs_i(1, 4)
    a.str_sp(1, 0)                     # argument bytes: the address word
    a.ldr_lit(0, 'client')
    a.movs_i(1, 0)
    a.subs_i(1, 1)                     # target -1
    a.movs_i(2, cmd)
    a.mov(3, 5)                        # the argument: the block's address word
    a.ldr_lit(7, 'build')
    blx(a, 7)
    a.add_sp(8)
    a.cmp_i(0, 0)
    a.bcc('lt', 'fail')
    a.ldr(7, 5, 8)                     # pointer
    a.lsls_i(6, 6, 2)                  # bytes left
    a.label('chunk')
    a.ldr_lit(0, 'client')
    a.ldr(0, 0, 4)                     # the port
    a.ldr(3, 0, 0)
    a.ldr(3, 3, 4)                     # its write method
    a.mov(1, 7)
    a.movs_i(2, 1)
    a.lsls_i(2, 2, 9)                  # 0x200
    a.cmp_r(6, 2)
    a.bcc('hs', 'size')
    a.mov(2, 6)
    a.label('size')
    blx(a, 3)
    a.cmp_i(0, 0)
    a.bcc('le', 'fail')
    a.adds_r(7, 7, 0)
    a.subs_r(6, 6, 0)
    a.bcc('hi', 'chunk')               # (a short write: the rest next time round)
    a.bcc('lo', 'fail')                # more than asked: give up
    a.ldr_lit(1, 'status')
    a.ldr(0, 1, 0)
    a.adds_i(0, 1)
    a.str(0, 1, 0)                     # STATUS+0: blocks sent
    a.adds_i(5, 12)
    a.b('next')
    a.label('fail')
    a.ldr_lit(1, 'status')
    a.str(0, 1, 4)                     # STATUS+4: the error
    a.label('unlock')
    a.ldr_lit(0, 'mgr')
    a.ldr_lit(3, 'kick')
    blx(a, 3)
    a.ldr_lit(0, 'mutex')
    a.ldr_lit(3, 'unlock_fn')
    blx(a, 3)
    a.label('done')
    a.mov(0, 4)
    a.pop(4, 5, 6, 7, 'pc')
    a.align4()
    for name, v in (('mutex', MUTEX), ('lock', LOCK | 1), ('unlock_fn', UNLOCK | 1), ('client', CLIENT),
                    ('mgr', MGR), ('build', BUILD_HDR | 1), ('kick', KICK | 1)):
        a.word(name, v)
    a.word('status', SEG_VA + 0x400)
    a.word('table', SEG_VA + 0x410)
    code = a.bytes()
    assert len(code) <= 0x400, len(code)
    lab = dict(a.labels)
    seg = bytearray(code + b'\0' * (0x410 - len(code)))       # STATUS at +0x400: sent, error, stock result
    data_at = 0x410 + 12 * (len(blocks) + 1)
    data_at = (data_at + 15) & ~15
    tab, data, ptrs = b'', b'', []
    for addr, words in blocks:
        ptrs.append(SEG_VA + data_at + len(data))
        data += struct.pack('<%dI' % len(words), *words)
    for (addr, words), p in zip(blocks, ptrs):
        tab += struct.pack('<3I', addr, len(words), p)
    tab += struct.pack('<3I', 0, 0, 0)
    seg += tab + b'\0' * (data_at - 0x410 - len(tab)) + data
    seg += b'\0' * (-len(seg) % 4)
    lab.update(STATUS=SEG_VA + 0x400, TABLE=SEG_VA + 0x410, ptrs=ptrs)
    return bytes(seg), lab


def emulate(seg, lab, blocks, cmd, stock_result=0):
    """Run the stub in unicorn with stand-ins: [(what, args)] in call order, and the port's bytes."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn import arm_const as R
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for base, size in ((SEG_VA, 0x40000), (0x28110000, 0x10000), (0x10000000, 0x100000), (0x30000000, 0x1000),
                       (0x20000000, 0x10000)):
        mu.mem_map(base, size)
    mu.mem_write(SEG_VA, seg)
    PORT, PVT, WRITE, RET = 0x28115694, 0x30000100, 0x30000010, 0x30000020
    mu.mem_write(CLIENT, struct.pack('<2I', 0x1000B774, PORT))
    mu.mem_write(PORT, struct.pack('<I', PVT))
    mu.mem_write(PVT, struct.pack('<2I', 0x30000031, WRITE | 1))
    stubs = {STOCK_CALL: 'stock', LOCK: 'lock', UNLOCK: 'unlock', BUILD_HDR: 'build', KICK: 'kick', WRITE: 'write',
             RET: 'ret'}
    for ad in stubs:
        mu.mem_write(ad, struct.pack('<H', 0x4770))          # bx lr
    calls, port = [], bytearray()
    reg = lambda r: mu.reg_read(r)                           # noqa: E731

    def hook(uc, address, size, _):
        what = stubs.get(address)
        if what is None:
            return
        r = [reg(x) for x in (R.UC_ARM_REG_R0, R.UC_ARM_REG_R1, R.UC_ARM_REG_R2, R.UC_ARM_REG_R3)]
        sp = reg(R.UC_ARM_REG_SP)
        if what == 'stock':
            calls.append(('stock', r[0], r[1]))
            uc.reg_write(R.UC_ARM_REG_R0, stock_result & 0xFFFFFFFF)
        elif what == 'build':
            st = struct.unpack('<2I', uc.mem_read(sp, 8))
            arg = bytes(uc.mem_read(r[3], st[0]))
            calls.append(('build', r[0], r[1], r[2], arg, st[1]))
            port.extend(struct.pack('<2I', (r[2] << 24) | ((st[0] + st[1]) >> 2), r[1]) + arg)
            uc.reg_write(R.UC_ARM_REG_R0, 0)
        elif what == 'write':
            n = min(r[2], 0x200)
            port.extend(uc.mem_read(r[1], n))
            calls.append(('write', r[0], r[2]))
            uc.reg_write(R.UC_ARM_REG_R0, n)
        elif what in ('lock', 'unlock', 'kick'):
            calls.append((what, r[0]))
            uc.reg_write(R.UC_ARM_REG_R0, 0)
    mu.hook_add(UC_HOOK_CODE, hook)
    mu.reg_write(R.UC_ARM_REG_SP, 0x2000F000)
    mu.reg_write(R.UC_ARM_REG_R0, 0)
    mu.reg_write(R.UC_ARM_REG_R1, 0)
    mu.reg_write(R.UC_ARM_REG_LR, RET | 1)
    mu.emu_start(SEG_VA | 1, RET, count=200000)
    r0 = reg(R.UC_ARM_REG_R0)
    status = struct.unpack('<3I', bytes(mu.mem_read(lab['STATUS'], 12)))
    return calls, bytes(port), r0, status


def checks(seg, lab, blocks, cmd, say):
    calls, port, r0, st = emulate(seg, lab, blocks, cmd)
    want = b''.join(struct.pack('<3I', cmd << 24 | (1 + len(w)), 0xFFFFFFFF, ad) + struct.pack('<%dI' % len(w), *w)
                    for ad, w in blocks)
    say(calls[0] == ('stock', 0, 0) and r0 == 0, 'emulated: the stock root load called with r0, r1 as given; its result returned')
    say(calls[1] == ('lock', MUTEX) and calls[-2:] == [('kick', MGR), ('unlock', MUTEX)],
        'emulated: the DSP manager mutex taken first, the batch sender\'s last step and the release last')
    builds = [c for c in calls if c[0] == 'build']
    say(len(builds) == len(blocks) and all(b[1] == CLIENT and b[2] == 0xFFFFFFFF and b[3] == cmd and b[5] == 4 * len(w)
                                           for b, (ad, w) in zip(builds, blocks)),
        f'emulated: {len(blocks)} header calls (client {CLIENT:#x}, target -1, cmd {cmd:#x}, the address word, payload bytes)')
    say(port == want, f'emulated: the port receives exactly the {len(want) // 4} words of the messages')
    say(st[0] == len(blocks) and st[1] == 0 and st[2] == 0, 'emulated: STATUS = blocks sent, no error')
    calls, port, r0, st = emulate(seg, lab, blocks, cmd, stock_result=-4)
    say(r0 == 0xFFFFFFFC and [c[0] for c in calls] == ['stock'] and not port, 'emulated: the root load failing: '
        'its error returned, nothing locked or sent')


def site_check(e0, segs):
    o = pa._e0_vaddr_to_foff(segs, SITE, 4)
    return bytes(e0[o:o + 4]) == bl_bytes(SITE, STOCK_CALL), o


def test_blocks():
    return [(TEST_ADDR, [0xD5A70000 + k for k in range(TEST_WORDS)])]


def probe_pages(arc, at=None):
    """Entry 2 with the Probe's Mode Mem page table pointed at the test block, or at the addresses `at` (as
    piececlk_patch.py does)."""
    from hostprobe_kernel import PAGES
    import fxgate_patch as fg
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    for i, tag, cnt, addr in (fg.ldr_records(e2) if at is None else []):
        hi = addr + (cnt if tag in (1, 2, 4, 10, 9) else (cnt + 1) // 2 if tag == 3 else 2 * cnt)
        if tag != 5 and addr < TEST_ADDR + TEST_WORDS and TEST_ADDR < hi:
            raise SystemExit(f'dspsend_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) writes into the test block')
    old = [v for p in PAGES for v in p]
    pages = [(TEST_ADDR + 26 * i, 1) for i in range(TEST_WORDS // 26)] if at is None else [(x, 1) for x in at]
    pages = (pages * (len(PAGES) // len(pages) + 1))[:len(PAGES)]
    new = [v for p in pages for v in p]
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    at = [i for i in range(len(w) - len(old)) if w[i:i + len(old)] == old]
    if len(at) != 1:
        raise SystemExit(f'dspsend_patch: the Probe\'s page table found {len(at)} times in Entry 2 (need 1; --test needs a --dsprig image)')
    w[at[0]:at[0] + len(old)] = new
    return l6ia.swap32(struct.pack('<%dI' % len(w), *w)), pages


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    cmd = int(a[a.index('--cmd') + 1], 0) if '--cmd' in a else 0x14
    test = '--test' in a
    blocks = test_blocks() if test else []
    for k, x in enumerate(a):
        if x == '--blob':
            ad, path = a[k + 1].split(':', 1)
            raw = open(path, 'rb').read()
            blocks.append((int(ad, 0), list(struct.unpack('<%dI' % (len(raw) // 4), raw))))
    for k, x in enumerate(a):
        if x == '--sends':                                  # [[address, [words]], ...], sent in this order
            import json
            blocks += [(int(ad), list(ws)) for ad, ws in json.load(open(a[k + 1]))]
    la = None
    if '--lightamp' in a:
        import json
        la = json.load(open(a[a.index('--lightamp') + 1]))['lightamp']
        blocks += [(ad, ws) for ad, ws in la['sends']]
    if not blocks:
        sys.exit('dspsend_patch: nothing to send (--test, --lightamp MANIFEST or --blob ADDR:FILE)')
    import dsp_opt_port as dop
    base = os.path.abspath(a[0])
    img = dop.Image(base)
    if img.data.get(DSP_TABLE + cmd - 1) in (None, DSP_DEFAULT):
        sys.exit(f'dspsend_patch: the image\'s DSP has no handler for command {cmd:#x} (run tools/dspwrite_patch.py first)')
    if la:
        nz = [ad for ad, ws in la['sends'] for k in range(len(ws)) if img.data.get(ad + k, 0) != 0]
        if nz:
            sys.exit(f'dspsend_patch: the image is not the manifest\'s (nonzero at {len(nz)} table words, first {nz[0]:#x})')
    arc, _ = pa.load_l6ia_from_any(base)
    e0 = bytearray(pa.get_entry_swapped(arc, 0))
    segs = pa._parse_e0_segments_any(e0)
    if any(s[3] <= SEG_VA < s[3] + s[2] for s in segs):
        sys.exit(f'dspsend_patch: {SEG_VA:#x} is already used by a segment')
    ok_site, o = site_check(e0, segs)
    if not ok_site:
        sys.exit(f'dspsend_patch: {SITE:#x} is not the stock bl {STOCK_CALL:#x}')
    seg, lab = segment(blocks, cmd)
    e0[o:o + 4] = bl_bytes(SITE, SEG_VA)
    e0n = add_segment(bytes(e0), SEG_VA, seg)
    repl = {0: e0n}
    pages = None
    if test:
        repl[2], pages = probe_pages(arc)
    elif la and '--probe' in a:                # the Probe's Mode Mem pages on each model's "loaded" word + its body
        repl[2], pages = probe_pages(arc, [ad for ad, ws in la['sends'] if len(ws) == 1])
    new, _, _ = l6ia.rebuild_archive(arc, repl)
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_DspSend{"Test" if test else "LA" if la else ""}{"Probe" if pages and la else ""}.l6ia')
    out = image[:-5] + '.hxf'
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor',
                    os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')], check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    msgs, ok = [], True

    def say(c, m):
        nonlocal ok
        ok &= bool(c)
        msgs.append(('  ok   ' if c else '  FAIL ') + m)
    say('ALL OK' in r.stdout, 'every archive checksum holds (l6ia_verify)')
    say(pa.load_l6ia_from_any(out)[0] == new, 'the packed .hxf unpacks to the written archive')
    e0b = pa.get_entry_swapped(new, 0)
    sb = pa._parse_e0_segments_any(e0b)
    o2 = pa._e0_vaddr_to_foff(sb, SITE, 4)
    say(bytes(e0b[o2:o2 + 4]) == bl_bytes(SITE, SEG_VA), f'{SITE:#x}: bl {SEG_VA:#x} (was bl {STOCK_CALL:#x})')
    o3 = pa._e0_vaddr_to_foff(sb, SEG_VA, len(seg))
    say(bytes(e0b[o3:o3 + len(seg)]) == seg, f'the segment at {SEG_VA:#x} ({len(seg)} bytes) as built')
    old_e0 = bytes(pa.get_entry_swapped(arc, 0))
    so = pa._parse_e0_segments_any(old_e0)
    same = all(bytes(e0b[pa._e0_vaddr_to_foff(sb, s[3], s[2]):][:s[2]]) == bytes(old_e0[pa._e0_vaddr_to_foff(so, s[3], s[2]):][:s[2]])
               or s[3] <= SITE < s[3] + s[2] for s in so)
    say(same, 'every other Entry 0 segment unchanged')
    img2 = dop.Image(out)
    say(img2.data.get(DSP_TABLE + cmd - 1) == img.data.get(DSP_TABLE + cmd - 1), f'the DSP handler for {cmd:#x} still in place')
    checks(seg, lab, blocks, cmd, say)
    print(f'stub + table + {sum(len(w) for _, w in blocks)} words in a {len(seg)}-byte segment at {SEG_VA:#x}; '
          f'STATUS at {lab["STATUS"]:#x}; blocks: ' + ', '.join(f'{ad:#x}+{len(w)}' for ad, w in blocks)
          + (f'; Probe pages -> {pages[0][0]:#x}..' if pages else ''))
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n'
          + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
