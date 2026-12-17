"""A brand-new block under its own identity: a copy of a stock effect with a new model, name, preset id and menu item.

usage: python tools/newblock_patch.py IMAGE.hxf [--src HD2_DistKinkyBoostMono] [--name HDX_IdTestMono]
                                     [--display "ID Test"] [--short "ID Test"] [--pid N]

Nothing stock is replaced. The test of whether the unit takes a model that is new on both sides:

Entry 3 (the model registry):
  a new model (the next model id) with a new internal name string and displayName; its parameters, states and DSP
  graph (Entry 4 blob) are the source's own records, shared, so no new DSP code. patch_amp.add_model_entry3 also puts
  the new id in every slot / container list that accepts the source (HD2_AppFxHarnessMono's modelSlot among them:
  docs/new-block-lookup-findings.md, "What this leaves open").

Entry 0 (the application), in one new segment at SEG_VA:
  Table 1 (placeable blocks {name index, preset id, 0, cost}): the live table (amps_group's, or stock) plus one row;
    the references amps_group patches (five base literals, the end literal, three last-index sites, the row count).
  Table 2 (44-byte model info, searched linearly by name index at 0x280bd856): the stock 777 rows plus a copy of the
    source's row (name index, short name). Its one base literal 0x280bd8f8 and its one count, the search loop's
    `movw ip, #0x309` at 0x280bd85c. (patch_amp.EFFECTS_E0.TAB2_CNT_INSNS also lists 0x2807b2be and 0x280ed796:
    both are error-log line numbers that happen to be 0x309; left alone.) The old table stays where it was: six
    literals elsewhere point into its short-name strings.
  The menu: the source's first list (Distortion > Mono for a distortion) moved, with the new item appended.

Writes build/<base>_NewBlock.hxf.
"""
import argparse
import hashlib
import os
import struct
import subprocess
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amps_group as ag  # noqa: E402
import fair_costs  # noqa: E402
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
SUFFIX = '_NewBlock'
SEG_VA = 0x29070000
T2_LIT = 0x280BD8F8
T2_CNT_SITE = (0x280BD85C, 12)          # movw ip, #count
T2_ROW = 44
ITEM = 48


def movw_dec(b):
    return pa._decode_thumb_movw(b)


def add_entry3(arc, src_name, new_name, display):
    """(Entry 3 with the new model, new model id, its name index, source model, slot lists it joined).

    A pure append; no record moves except the model table: the two strings go into the gap between the string
    section and the model table; the model table (one descriptor longer), the new model's metadata and every slot
    list that gains the new id are written at the end. The old table and lists stay as dead bytes. (Not
    patch_amp.add_model_entry3: it rebuilds the tail and would drop data other patches put there, e.g. the FX gate's
    extra Return parameters.)"""
    e3 = bytearray(pa.get_entry_swapped(arc, 3))
    info = pa.parse_entry3_full(bytes(e3))
    src = pa.find_model(info, src_name)
    h = list(struct.unpack_from('<10I', e3, 0))
    magic, ver, tsize, str_off, scrc, str_len, mtab, mcnt, gtab, gcnt = h
    assert tsize == len(e3)
    nstr, slen = struct.unpack_from('<2I', e3, str_off)
    assert slen == str_len
    recs = bytes(e3[str_off + 8: str_off + 8 + 12 * nstr])
    data = bytes(e3[str_off + 8 + 12 * nstr: str_off + slen])
    strings = info['strings']
    assert new_name not in strings, f'a string {new_name!r} already exists'
    added = []

    def string(sv):
        nonlocal data
        if sv in strings:
            return strings.index(sv)
        raw = sv.encode('latin1')
        added.append(struct.pack('<3I', len(data), zlib.crc32(raw) & 0xffffffff, len(raw)))
        data += raw + b'\0'
        strings.append(sv)
        return len(strings) - 1
    i_name, i_disp = string(new_name), string(display)
    i_key = strings.index('displayName')
    section = struct.pack('<2I', nstr + len(added), 8 + 12 * (nstr + len(added)) + len(data)) + recs + b''.join(added) + data
    assert str_off + len(section) <= mtab, f'the strings outgrow the gap before the model table ({mtab - str_off - len(section)})'
    e3[str_off:str_off + len(section)] = section

    def append(b):
        nonlocal e3
        e3 += bytes((-len(e3)) % 4)
        at = len(e3)
        e3 += b
        return at
    d = list(src['words'])
    meta = bytearray(e3[d[1]: d[1] + 12 * d[0]])
    hit = 0
    for k in range(d[0]):
        ks, kt, kv = struct.unpack_from('<3I', meta, 12 * k)
        if ks == i_key:
            assert kt == 7
            struct.pack_into('<3I', meta, 12 * k, ks, kt, i_disp)
            hit += 1
    assert hit == 1, 'the source has no displayName'
    d[1] = append(bytes(meta))
    d[2], d[3] = i_name, mcnt                       # name, model id; params, states, blob: the source's
    new_mtab = append(bytes(e3[mtab: mtab + 56 * mcnt]) + struct.pack('<14I', *d))
    slots = []
    for k in range(gcnt):
        rec = gtab + 32 * k
        lc, lo = struct.unpack_from('<2I', e3, rec + 20)
        lst = list(struct.unpack_from(f'<{lc}I', e3, lo)) if lc else []
        if src['model_id'] in lst:
            at = append(struct.pack(f'<{lc + 1}I', *lst, mcnt))
            struct.pack_into('<2I', e3, rec + 20, lc + 1, at)
            slots.append(k)
    e3 += bytes((-len(e3)) % 4)
    h[2], h[4], h[5], h[6], h[7] = len(e3), zlib.crc32(section) & 0xffffffff, len(section), new_mtab, mcnt + 1
    struct.pack_into('<10I', e3, 0, *h)
    assert len(e3) <= pa.E3_MAX, f'Entry 3 would be {len(e3):#x} bytes; its partition holds {pa.E3_MAX:#x}'
    e3 = bytes(l6ia.fix_internal_crcs(bytes(e3)))
    chk = pa.parse_entry3_full(e3)['models']
    n = chk[mcnt]
    assert (n['name'], n['displayName'], n['blob_index']) == (new_name, display, src['blob_index'])
    assert [(p['name'], p['slot'], p['type']) for p in n['params']] == [(p['name'], p['slot'], p['type']) for p in src['params']]
    old = {m['model_id']: m for m in info['models']}
    for i, m in enumerate(chk[:mcnt]):             # every model reads back as before
        o = old[i]
        assert (m['name'], m['displayName'], m['blob_index'], m.get('meta')) == (o['name'], o['displayName'], o['blob_index'], o.get('meta')), i
        f = lambda ps: [(p['name'], p['slot'], p['type'], struct.pack('<3f', p['min'], p['max'], p['default'])) for p in ps]
        assert f(m['params']) == f(o['params']), i       # floats as bytes: some are NaN
    return e3, mcnt, i_name, src, slots


def patch_e0(e0, src_idx, new_idx, display, short, pid=None, seg_va=None):
    e0 = bytearray(e0)
    A = pa.EFFECTS_E0
    segs = pa._parse_e0_segments_any(e0)
    rd = lambda va, n: bytes(e0[pa._e0_vaddr_to_foff(segs, va, n):][:n])
    u32 = lambda va: struct.unpack('<I', rd(va, 4))[0]
    ch = []
    if seg_va is None:                       # after every segment already in the 0x29xxxxxx area (ours: 0x29070000 up)
        ends = [s[3] + s[2] for s in segs if 0x29000000 <= s[3] < 0x2A000000]
        seg_va = max([SEG_VA] + [(e + 0xFFF) & ~0xFFF for e in ends])

    # Table 1
    t1, n1, _ = fair_costs.live_table(bytes(e0))
    rows = rd(t1, 12 * n1)
    r = [struct.unpack_from('<IHHI', rows, 12 * i) for i in range(n1)]
    assert new_idx not in {x[0] for x in r}
    src_row = [x for x in r if x[0] == src_idx]
    assert len(src_row) == 1, 'the source has no Table 1 row'
    used = {x[1] for x in r}
    if pid is None:
        pid = max(set(range(1, ag.PRESET_MAP_ENTRIES)) - used)
    assert 0 < pid < ag.PRESET_MAP_ENTRIES and pid not in used, f'preset id {pid} is taken or out of range'
    t1_new = rows + struct.pack('<IHHI', new_idx, pid, 0, src_row[0][3])
    n1_new = n1 + 1

    # Table 2
    t2 = u32(T2_LIT)
    _, n2 = movw_dec(rd(T2_CNT_SITE[0], 4))
    assert (t2, n2) == (A.TAB2_BASE, A.TAB2_CNT) or n2 > A.TAB2_CNT, f'Table 2 at {t2:#x}, {n2} rows: unexpected'
    t2rows = rd(t2, T2_ROW * n2)
    srow = [bytearray(t2rows[T2_ROW * i:T2_ROW * (i + 1)]) for i in range(n2)
            if struct.unpack_from('<I', t2rows, T2_ROW * i)[0] == src_idx]
    assert len(srow) == 1, 'the source has no Table 2 row'
    row = srow[0]
    struct.pack_into('<I', row, 0, new_idx)
    row[4:20] = short.encode('latin1')[:16].ljust(16, b'\0')
    t2_new = t2rows + bytes(row)
    n2_new = n2 + 1

    # the menu: the first list holding the source
    hit = None
    for slot in range(52):
        p, c = u32(A.BLIST_PTR_TAB + 4 * slot), u32(A.BLIST_CNT_TAB + 4 * slot)
        for k in range(c if p else 0):
            if u32(p + ITEM * k + 4) == src_idx:
                hit = (slot, p, c, k)
                break
        if hit:
            break
    assert hit, 'the source is in no menu list'
    slot, lp, lc, k = hit
    lst = rd(lp, ITEM * lc)
    item = bytearray(lst[ITEM * k: ITEM * (k + 1)])
    btype, _, second = struct.unpack_from('<IIi', item, 0)
    assert second == -1, 'the source item is a pair'
    struct.pack_into('<IIiH', item, 0, btype, new_idx, -1, pid)
    item[14:40] = display.encode('latin1')[:25].ljust(26, b'\0')
    lst_new = lst + bytes(item)

    # the segment
    t1_va = seg_va
    t2_va = t1_va + len(t1_new)
    l_va = t2_va + len(t2_new)
    seg = t1_new + t2_new + lst_new
    assert len(seg) % 4 == 0
    for lit in ag.T1_BASE_LITS:
        assert u32(lit) == t1
        ch.append((lit, struct.pack('<I', t1_va), 'Table 1 address'))
    ch.append((ag.T1_END_LIT, struct.pack('<I', t1_va + 12 * n1_new), 'Table 1 end'))
    for va, reg in ag.T1_LAST_SITES:
        ch.append((va, ag.movw(reg, n1_new - 1), f'Table 1 last index {n1 - 1} -> {n1_new - 1}'))
    ch.append((ag.T1_COUNT_SITE[0], ag.movw(ag.T1_COUNT_SITE[1], n1_new), f'Table 1 rows {n1} -> {n1_new}'))
    ch.append((T2_LIT, struct.pack('<I', t2_va), 'Table 2 address'))
    ch.append((T2_CNT_SITE[0], ag.movw(T2_CNT_SITE[1], n2_new), f'Table 2 rows {n2} -> {n2_new}'))
    ch.append((A.BLIST_PTR_TAB + 4 * slot, struct.pack('<I', l_va), f'menu list {slot} address'))
    ch.append((A.BLIST_CNT_TAB + 4 * slot, struct.pack('<I', lc + 1), f'menu list {slot} items {lc} -> {lc + 1}'))
    for va, b, _ in ch:
        o = pa._e0_vaddr_to_foff(segs, va, len(b))
        e0[o:o + len(b)] = b
    e0n = ag.add_segment(bytes(l6ia.fix_internal_crcs(bytes(e0))), seg_va, seg)
    info = dict(seg_va=seg_va, pid=pid, slot=slot, t1=(t1_va, n1_new), t2=(t2_va, n2_new), list=(l_va, lc + 1), seg_len=len(seg),
                cost=src_row[0][3])
    return e0n, ch, seg, info


def check(arc, out_arc, new_name, display, new_id, new_idx, info):
    """Read the written image back: [(ok, what)]."""
    res = []
    e3 = pa.get_entry_swapped(out_arc, 3)
    ms = pa.parse_entry3_full(e3)['models']
    res.append((ms[new_id]['name'] == new_name and ms[new_id]['displayName'] == display, f'Entry 3 model {new_id} {new_name}'))
    if info.get('own'):
        res.append((e3 == pa.get_entry_swapped(arc, 3), 'Entry 3 unchanged (existing model)'))
    e0 = pa.get_entry_swapped(out_arc, 0)
    segs = pa._parse_e0_segments_any(bytearray(e0))
    rd = lambda va, n: bytes(e0[pa._e0_vaddr_to_foff(segs, va, n):][:n])
    u32 = lambda va: struct.unpack('<I', rd(va, 4))[0]
    t1, n1, _ = fair_costs.live_table(e0)
    res.append(((t1, n1) == info['t1'], f'Table 1 at {t1:#x}, {n1} rows'))
    res.append((rd(t1 + 12 * (n1 - 1), 8) == struct.pack('<IHH', new_idx, info['pid'], 0), 'Table 1 last row = the new block'))
    _, n2 = movw_dec(rd(T2_CNT_SITE[0], 4))
    t2 = u32(T2_LIT)
    res.append(((t2, n2) == info['t2'] and u32(t2 + T2_ROW * (n2 - 1)) == new_idx, f'Table 2 at {t2:#x}, {n2} rows, last = new'))
    A = pa.EFFECTS_E0
    lp, lc = u32(A.BLIST_PTR_TAB + 4 * info['slot']), u32(A.BLIST_CNT_TAB + 4 * info['slot'])
    res.append(((lp, lc) == info['list'] and u32(lp + ITEM * (lc - 1) + 4) == new_idx, f'menu list {info["slot"]}: last item = new'))
    # nothing else in Entry 0 moved: every other byte of the old segments is the input's
    e0a = pa.get_entry_swapped(arc, 0)
    sa = pa._parse_e0_segments_any(bytearray(e0a))
    changed = set()
    for va, b, _ in info['ch']:
        changed.update(range(va, va + len(b)))
    bad = 0
    for s in sa:
        va0, ln, off = s[3], s[2], s[1]
        old = e0a[off:off + ln]
        o2 = pa._e0_vaddr_to_foff(segs, va0, ln)
        new = e0[o2:o2 + ln]
        bad += sum(1 for i in range(ln) if old[i] != new[i] and va0 + i not in changed)
    res.append((bad == 0, f'Entry 0: no byte changed outside the listed sites ({bad})'))
    for k in (1, 2, 4, 5):
        same = pa.get_entry_swapped(arc, k) == pa.get_entry_swapped(out_arc, k) if k < 5 else True
        if k in (1, 2, 4):
            res.append((same, f'Entry {k} unchanged'))
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('image')
    ap.add_argument('--src', default='HD2_DistKinkyBoostMono')
    ap.add_argument('--name', default='HDX_IdTestMono')
    ap.add_argument('--display', default='ID Test')
    ap.add_argument('--short', default=None)
    ap.add_argument('--pid', type=int, default=None)
    ap.add_argument('--own', default=None, help='an Entry 3 model the image already has (a takeover\'s own model, '
                    'e.g. HD2_AmpTwofold): list it under its own name index, copying its host\'s rows and menu item')
    a = ap.parse_args()
    base = os.path.abspath(a.image)
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    if a.own:
        e3n = pa.get_entry_swapped(arc, 3)
        ms = pa.parse_entry3_full(e3n)['models']
        own = pa.find_model({'models': ms, 'strings': pa.parse_entry3_full(e3n)['strings']}, a.own)
        hosts = [m for m in ms[:pa.DEV.STOCK_MODELS] if m['blob_index'] == own['blob_index']]
        assert len(hosts) == 1, f'{a.own}: {len(hosts)} stock models carry its graph'
        src, new_id, new_idx, slots = hosts[0], own['model_id'], own['words'][2], []
        a.name, a.display = own['name'], own['displayName']
        suffix = '_Own' + ''.join(ch for ch in a.display if ch.isalnum())
    else:
        e3n, new_id, new_idx, src, slots = add_entry3(arc, a.src, a.name, a.display)
        suffix = SUFFIX
    e0n, ch, seg, info = patch_e0(pa.get_entry_swapped(arc, 0), src['words'][2], new_idx, a.display,
                                  a.short or a.display, a.pid)
    info['ch'] = ch
    info['own'] = bool(a.own)
    out_arc, _, _ = l6ia.rebuild_archive(arc, {0: e0n, 3: e3n})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{suffix}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{suffix}.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    res = check(arc, pa.load_l6ia_from_any(out)[0], a.name, a.display, new_id, new_idx, info)
    res.append(('ALL OK' in r.stdout, 'every archive checksum holds (l6ia_verify)'))
    print(f'{"own entry for" if a.own else "new"} model {new_id} {a.name} "{a.display}" ({"host" if a.own else "copy of"} {src["name"]} {src["model_id"]}), name index {new_idx}, '
          f'preset id {info["pid"]}, cost {info["cost"]}, in {len(slots)} slot lists; menu list {info["slot"]}; '
          f'segment {info["seg_va"]:#x} +{info["seg_len"]:#x}')
    for ok, what in res:
        print(('  ok   ' if ok else '  FAIL ') + what)
    ok = all(x for x, _ in res)
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n'
          + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
