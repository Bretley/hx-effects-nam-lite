#!/usr/bin/env python3
"""heapmove_patch.py - move the DSP's five audio-buffer heaps out of Block 0 into Block 2's tail (HX Effects 3.80.0).

nocaseguy's "buffer move" (hx-stomp-nam-lite, tools/dsp_opt/patch.json "heaps", GPL-3.0), ported to the HX Effects:
the kernels run from Block 0, and a DM access into the block the code runs from costs a cycle unless the same
instruction also does a PM data access. The audio buffers live in Block 0 too (heaps at 0x965EA..0x96A5A), so
nearly every effect pays that on its buffer reads and writes. On the HX Stomp the move made an empty preset about
1.5 points lighter.

What changes (Entry 2 only):
  - the five buffer pointers of the heap table at DM 0x965DE (sizes at 0x965E4..: 272, 160, 480, 192, 32 words),
    edited in place in the loader block that loads them;
  - a zero-fill record for the new area, 0xC7B00..0xC7F70 in Block 2's tail.
Not for NAM builds: NAM's code and staging fill Block 2's tail (0xC6F00..0xC7FF7). The no-NAM images load nothing
above 0xC6F00, and a NAM build running there shows nothing else uses that memory at run time.

Checks: the table is the stock one; no loader record writes the new area; read back, the table holds the new
pointers, the zero-fill covers them, and every other word of the boot image is as it was.

usage: .venv/Scripts/python.exe tools/heapmove_patch.py BASE.hxf       writes build/<base>_Heaps.hxf
"""
import os
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc')]
import l6ia                    # noqa: E402
import patch_amp as pa         # noqa: E402
import fxgate_patch as fg      # noqa: E402
import dsp_opt_port as dop     # noqa: E402

TABLE = 0x965DE
STOCK = [0x965EA, 0x966FA, 0x9679A, 0x9697A, 0x96A3A]
WORDS = [272, 160, 480, 192, 32]
NEW_BASE = 0xC7B00
NEW = [NEW_BASE + sum(WORDS[:k]) for k in range(5)]
NEW_END = NEW_BASE + sum(WORDS)
B2_TAIL = 0xC6F00                  # Block 2: the stock boot data ends below this


def spans(e2):
    """[(index, tag, lo, hi)] normal-word spans of Entry 2's loader records in Blocks 0..3."""
    out = []
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag == 5:
            base = addr & ~0x1FFFF
            lo, hi = base + (addr - base) * 3 // 2, base + (addr + ((cnt + 1) & ~1) - base) * 3 // 2
        else:
            lo, hi = addr, addr + (cnt if tag in (1, 2, 4, 10, 9) else (cnt + 1) // 2 if tag == 3 else 2 * cnt)
        out.append((i, tag, lo, hi))
    return out


def patch(e2):
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    recs = spans(e2)
    for i, tag, lo, hi in recs:
        if lo < NEW_END and NEW_BASE < hi and 0xC0000 <= lo < 0xE0000:
            raise SystemExit(f'heapmove_patch: loader record {i} (tag {tag}) writes {lo:#x}..{hi:#x}, inside the new area '
                             f'{NEW_BASE:#x}..{NEW_END:#x} (a NAM build?)')
    tab = [r for r in fg.ldr_records(e2) if r[1] == 4 and r[3] <= TABLE and TABLE + 11 <= r[3] + r[2]]
    if len(tab) != 1:
        raise SystemExit(f'heapmove_patch: the heap table is loaded by {len(tab)} 32-bit blocks (need 1)')
    i, _, cnt, addr = tab[-1]
    cur = [w[i + 3 + TABLE - addr + k] for k in range(11)]
    if cur[:5] != STOCK or cur[6:] != WORDS:
        raise SystemExit(f'heapmove_patch: the heap table is not the stock one: {[hex(v) for v in cur]}')
    for k, v in enumerate(NEW):
        w[i + 3 + TABLE - addr + k] = v
    e2b = struct.pack('<%dI' % len(w), *w)
    return pa.inject_sharc_ldr_blocks(e2b, [1, NEW_END - NEW_BASE, NEW_BASE])


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        raise SystemExit(__doc__)
    src = sys.argv[1]
    arc, _ = pa.load_l6ia_from_any(src)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    e2n = patch(e2)
    if len(e2n) > 0x80000:
        raise SystemExit(f'heapmove_patch: Entry 2 would be {len(e2n)} bytes')
    new_arc, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    out = os.path.join(ROOT, 'build', os.path.basename(src).replace('.hxf', '_Heaps.hxf'))
    pa.save_l6ia_to_any(bytes(new_arc), out, donor_hxf=fg.STOCK)
    # read back
    a, b = dop.Image(src), dop.Image(out)
    ok = True
    def say(c, m):
        nonlocal ok
        ok &= c
        print(('  ok   ' if c else '  FAIL ') + m)
    say([b.data.get(TABLE + k) for k in range(5)] == NEW, f'the heap table points at {[hex(x) for x in NEW]}')
    say(all(b.data.get(x) == 0 for x in range(NEW_BASE, NEW_END)), f'{NEW_BASE:#x}..{NEW_END:#x} loads as zeros')
    dd = [x for x in set(a.data) | set(b.data) if a.data.get(x) != b.data.get(x)
          and not (TABLE <= x < TABLE + 5 or NEW_BASE <= x < NEW_END)]
    say(not dd, 'every other data word as in the base' + (f': {[hex(x) for x in sorted(dd)[:6]]}' if dd else ''))
    say(a.code == b.code, 'the code is as in the base')
    others = [k for k in range(len(ents)) if k != 2 and pa.get_entry_swapped(arc, k) != pa.get_entry_swapped(
        pa.load_l6ia_from_any(out)[0], k)]
    say(not others, 'every other entry byte for byte the same')
    print(f'\n{out}')
    print('verified ALL OK' if ok else 'PROBLEMS')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
