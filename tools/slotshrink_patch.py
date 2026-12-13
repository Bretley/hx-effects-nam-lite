#!/usr/bin/env python3
"""Slot shrink (a test build): give idle effect slots back the DSP memory their model area reserves.

Each fx slot is a member of the DSP's top-level program (Blob 0's root member table) built from composite 0x600004,
the effect harness: mixers for bypass and trails, and child 5, the model area (composite 0x600010, two placeholders,
needing nothing), whose record reserves 930 DM / 480 PM / 405,504 SDRAM words for the model a block puts there later.
The harness's own pieces need 12 DM / 6 PM. This build adds one copy of 0x600004 whose model-area record reserves
nothing, points each named slot's member at it, and lowers that member's words 13..15 and the header totals (words
3..5) by 930 / 480 / 405,504 each. docs/dsp-heaps-findings.md ("The unused effect slots") has the decode.

What must stay: the App blob (Entry 4) sets up 7 paths into every fx harness at boot (the slot and its children),
whether a block uses it or not; emptying the member outright broke them (Boot Failure -4, twice). Here every child
stays, so the paths stay valid. No member is renumbered: the App slot table, the App blob and the ARM's lookups by
name are unchanged. The heaps are carved in member order, so the members after a shrunk slot (fx.13..15, the looper)
get their room lower down and the freed words collect at the heaps' tops.

Only slots nothing binds may be shrunk: the stock flow uses fx.0..5 and fx.13..15, build.py's Global EQ fx.9 and its
input gate fx.10; the 12/14/16-block patches use more (don't combine them). A shrunk slot can never hold a block.

usage: python3 tools/slotshrink_patch.py BASE.hxf [fx.6[,fx.7...]]      (default fx.6) -> build/<base>_Shrink<N>.hxf

Blob 0 grows by the copy (and a copy of the composite table, one entry longer, as clone_composite_in_blob0 makes
it), past its buffer: the buffer (Entry 2) grows by 0x1000 words into the DDR2 NAM's slots would use, so this takes
only a --no-nam image.

Checks: only Entries 2 and 4 differ (in Entry 2 only the buffer size), and in Entry 4 every blob but Blob 0 is unchanged; in Blob 0 only the header (totals,
composite count and table), the shrunk members' words 6 and 13..15, and new words past the old end; the SHARC's
Blob 0 loader model accepts it within the image's own buffer (read from Entry 2); the new composite is 0x600004 with
only its model area's reservation zeroed, and 0x600004 itself is unchanged; the header totals equal the members' sums
(+32 DM); the layout the totals give is printed; every archive checksum holds.
"""
import hashlib
import os
import struct
import subprocess
import sys
import types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
HEAP1, HEAP2 = (0x96A5A, 0x9B576), (0xE19F4, 0xE3C81)
HARNESS, MODEL_AREA, AREA_CHILD = 0x600004, 0x600010, 5
USED = {'fx.0', 'fx.1', 'fx.2', 'fx.3', 'fx.4', 'fx.5', 'fx.9', 'fx.10', 'fx.13', 'fx.14', 'fx.15'}


def words(b):
    return list(struct.unpack('<%dI' % (len(b) // 4), b))


def pack(w):
    return struct.pack('<%dI' % len(w), *w)


def blobs(w4):
    """[(length, offset)] from Entry 4's directory (header: magic, 4, count, directory, Blob 0 offset, total)."""
    n, d = w4[2], w4[3]
    return [(w4[d + 2 * k], w4[d + 2 * k + 1]) for k in range(n)]


def with_blob0(w4, b0):
    """Entry 4 with Blob 0 replaced (it may grow): the directory and every blob after it are laid out again, in
    their old order, as add_model_entry4 does; blobs before the directory stay where they are."""
    assert w4[0] == 0x28267e5e and w4[1] == 4 and w4[5] == len(w4)
    pairs = blobs(w4)
    d = w4[3]
    assert d > 6 and pairs[0][1] > d, 'Blob 0 is not after the directory (not a built image?)'
    tail = sorted((off, k) for k, (ln, off) in enumerate(pairs) if off >= d)
    data = {k: (b0 if k == 0 else list(w4[off: off + pairs[k][0]])) for off, k in tail}
    out = list(w4[:d])
    cur = d + 2 * len(pairs)
    for off, k in tail:
        pairs[k] = (len(data[k]), cur)
        cur += len(data[k])
    for ln, off in pairs:
        out.extend((ln, off))
    for off, k in tail:
        out.extend(data[k])
    out[4] = pairs[0][1]
    out[5] = len(out)
    assert len(out) * 4 <= pa.E4_MAX, 'Entry 4 too big for its partition'
    return out


GROW = 0x1000                   # words added to the Blob 0 buffer, into NAM's DDR2 slots (unused without NAM)
NAM_SLOT_WORDS = 2 * 0x5000     # build_all: NAM_SLOTS x 0x5000, between the Blob 0 buffer and the overlays' rings


def e2_raw(arc):
    e = l6ia.parse(arc)[2]
    return arc[e['payload_off']: e['payload_off'] + e['payload_len']]


def blob0_buffer(raw, new=None):
    """The Blob 0 buffer size the image's DSP code sets up (Entry 2's R0 load, as expand_sharc_blob0_buffer writes
    it); with `new`, Entry 2 (raw) with that size instead."""
    w = words(raw)
    kind, i = pa.DEV.BLOB0_SIZE
    assert kind == 'word' and w[i - 1] & 0xffff == 0x0f00 and w[i + 1] >> 16 == 0x1901, 'no Blob 0 size load in Entry 2'
    if new is None:
        return w[i]
    w[i] = new
    return pack(w)


def slot_members(e3):
    """{slot name: top-level member} from the App model's slot table (word 4 = member + 1)."""
    info = pa.parse_entry3_full(e3)
    st = info['strings']
    app = [m for m in info['models'] if m['name'] == 'HelixFx_App'][0]['words']
    out = {}
    for i in range(app[5]):
        e = struct.unpack_from('<8I', e3, app[9] + 32 * i)        # word 9 is the table's offset in Entry 3
        out[st[e[2]]] = e[4] - 1
    return out


def comp(b0, cid):
    h = b0[b0[0x10] + 7 * (cid - 0x600000):][:7]
    return h, [b0[h[3] + 20 * i: h[3] + 20 * i + 20] for i in range(h[2])]


def layout(b0):
    n, o = b0[10], b0[11]
    dm, pm = HEAP1[0] + 32, HEAP2[0]
    out = []
    for m in range(n):
        r = b0[o + 20 * m: o + 20 * m + 20]
        out.append((dm, pm))
        dm += r[13]
        pm += r[14]
    return out, dm, pm


def totals_ok(b0):
    n, o = b0[10], b0[11]
    rs = [b0[o + 20 * m: o + 20 * m + 20] for m in range(n)]
    return [b0[3] - 32, b0[4], b0[5]] == [sum(r[13] for r in rs), sum(r[14] for r in rs), sum(r[15] for r in rs)]


def patch_blob0(b0, members, buf):
    dev = pa.DEV
    pa.DEV = types.SimpleNamespace(**{**vars(dev), 'BLOB0_MAX_WORDS': buf})    # the clone's own check, at this buffer
    try:
        b0, cid = pa.clone_composite_in_blob0(b0, HARNESS)
    finally:
        pa.DEV = dev
    h, _ = comp(b0, cid)
    r = h[3] + 20 * AREA_CHILD
    assert b0[r + 6] == MODEL_AREA
    area = b0[r + 13:r + 16]
    b0[r + 13:r + 16] = [0, 0, 0]
    o = b0[11]
    for m in members:
        rm = o + 20 * m
        assert b0[rm + 6] == HARNESS, f'member {m} is not an effect harness'
        b0[rm + 6] = cid
        for k in range(3):
            b0[rm + 13 + k] -= area[k]
            b0[3 + k] -= area[k]
    return b0, cid, area


def main():
    args = sys.argv[1:]
    if not args or len(args) > 2 or args[0] in ('-h', '--help'):
        sys.exit(__doc__)
    names = (args[1] if len(args) == 2 else 'fx.6').split(',')
    bad = [s for s in names if s in USED or not s.startswith('fx.')]
    if bad:
        sys.exit(f'slotshrink_patch: {bad} in use (or not an effect slot)')
    base = os.path.abspath(args[0])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    if '_NoNam' not in os.path.basename(base):
        sys.exit('slotshrink_patch: needs a --no-nam image (Blob 0 grows into the DDR2 that NAM would use)')
    raw2 = e2_raw(arc)
    buf0 = blob0_buffer(raw2)
    buf = buf0 + GROW
    assert GROW <= NAM_SLOT_WORDS
    sm = slot_members(bytes(pa.get_entry_swapped(arc, 3)))
    members = [sm[s] for s in names]
    w4 = words(bytes(pa.get_entry_swapped(arc, 4)))
    ln0, off0 = blobs(w4)[0]
    b0 = w4[off0:off0 + ln0]
    b0n, cid, area = patch_blob0(b0, members, buf)
    out_arc, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(blob0_buffer(raw2, buf)), 4: pack(with_blob0(w4, b0n))})
    suffix = f'_Shrink{len(names)}'
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{suffix}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{suffix}.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)

    ok, msgs = True, []

    def check(c, m):
        nonlocal ok
        ok &= bool(c)
        msgs.append(('  ok   ' if c else '  FAIL ') + m)
    new_arc = pa.load_l6ia_from_any(out)[0]
    po, pn = l6ia.parse(arc), l6ia.parse(new_arc)
    raw = lambda img, p, k: img[p[k]['payload_off']: p[k]['payload_off'] + p[k]['payload_len']]   # noqa: E731
    check([k for k in range(len(po)) if raw(arc, po, k) != raw(new_arc, pn, k)] == [2, 4], 'only Entries 2 and 4 differ from the base')
    r2, r2n = words(raw2), words(e2_raw(new_arc))
    check([i for i in range(len(r2)) if r2[i] != r2n[i]] == [pa.DEV.BLOB0_SIZE[1]] and blob0_buffer(e2_raw(new_arc)) == buf,
          f'Entry 2: only the Blob 0 buffer size differs ({buf0:#x} -> {buf:#x} words, into NAM\'s unused DDR2 slots; '
          f'the overlays\' rings start {NAM_SLOT_WORDS:#x} words above the old end)')
    wx = words(bytes(pa.get_entry_swapped(new_arc, 4)))
    bo, bx = blobs(w4), blobs(wx)
    get = lambda w, p, k: w[p[k][1]: p[k][1] + p[k][0]]   # noqa: E731
    b0x = get(wx, bx, 0)
    check(len(bo) == len(bx) and all(get(w4, bo, k) == get(wx, bx, k) for k in range(1, len(bo))),
          f'Entry 4: every blob but Blob 0 is unchanged ({len(bo)} blobs)')
    check(b0x == b0n, f'Blob 0 in the image is the patched one ({len(b0x):#x} words, was {ln0:#x})')
    diff = [i for i in range(ln0) if b0[i] != b0x[i]]
    allowed = {3, 4, 5, 0xf, 0x10}
    for m in members:
        allowed |= {b0[11] + 20 * m + k for k in (6, 13, 14, 15)}
    check(set(diff) <= allowed, f'Blob 0: before the old end only the header and the shrunk members\' words 6, 13..15 differ ({len(diff)} words)')
    err = pa.sharc_blob0_check(list(b0x), buf)
    check(err is None and len(b0x) <= buf, f'the SHARC\'s Blob 0 loader model accepts it within the image\'s {buf:#x}-word buffer ({err})')
    ho, mo = comp(b0, HARNESS)
    hn, mn = comp(b0x, cid)
    REL = (2, 8, 10, 12)                                     # offsets the clone relocates to the copy

    def fixed(r, i):                                         # a record without its offsets (and the area's room)
        return [x for k, x in enumerate(r) if k not in REL and not (i == AREA_CHILD and 13 <= k < 16)]

    def pointed(b, r):                                       # what the offsets point at: connections, in, out, ctl
        return (b[r[2]: r[2] + 3 * (r[1] >> 1)], b[r[8]: r[8] + r[7]], b[r[10]: r[10] + r[9]], b[r[12]: r[12] + 2 * r[11]])

    def conns(b, r):                                         # connection records without their relocated offsets
        c = pointed(b, r)
        return [c[0][j] for j in range(len(c[0])) if j % 3 != 1], c[1:]
    same = len(mo) == len(mn) and all(fixed(mo[i], i) == fixed(mn[i], i) for i in range(len(mo))) and \
        mn[AREA_CHILD][13:16] == [0, 0, 0] and mn[AREA_CHILD][6] == MODEL_AREA and \
        all(conns(b0, mo[i]) == conns(b0x, mn[i]) for i in range(len(mo)))
    check(same and ho[:3] == hn[:3] and ho[4] == hn[4] and ho[6] == hn[6],
          f'composite {cid:#x} is {HARNESS:#x} with only the model area\'s reservation zeroed (was {list(area)})')
    check(comp(b0x, HARNESS) == (ho, mo), f'{HARNESS:#x} itself is unchanged (the other slots keep it)')
    check(totals_ok(b0) and totals_ok(b0x), 'the header totals equal the members\' sums (+32 DM), on the base and the new')
    for s, m in zip(names, members):
        rr = b0x[b0[11] + 20 * m: b0[11] + 20 * m + 20]
        check(rr[6] == cid and rr[13:16] == [942 - area[0], 486 - area[1], 405504 - area[2]],
              f'{s} is member {m}: harness {cid:#x}, needing {rr[13:16]}')
    lb, db, pb = layout(b0)
    ln, dn, pn_ = layout(b0x)
    check(db == HEAP1[1] and pb == HEAP2[1], f'base layout ends at the heaps\' ends ({db:#x}, {pb:#x})')
    msgs.append(f'  ..   freed at the heaps\' tops: DM {dn:#x}..{HEAP1[1]:#x} ({HEAP1[1] - dn} words, Block 0), '
                f'PM {pn_:#x}..{HEAP2[1]:#x} ({HEAP2[1] - pn_} words, Block 3)')
    inv = {v: k for k, v in sm.items()}
    msgs.append('  ..   moved down: ' + ', '.join(inv[m] for m in range(len(lb)) if lb[m] != ln[m] and m in inv))
    ok &= 'ALL OK' in r.stdout
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
