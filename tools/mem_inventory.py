"""Inventory of the DSP's internal memory: who owns each word.

usage: mem_inventory.py STOCK.hxf IMAGE.hxf --presets DIR [--reach reach.pkl] [--map dsp_map.json] [--out OUT.json]

Sources:
- the boot stream (Entry 2) of the stock image and of IMAGE: what is loaded where (code, data, zero fills); words that
  IMAGE loads differently from stock are ours;
- the heaps (docs/dsp-heaps-findings.md): run-time memory; heap 1 (program DM) and heap 2 (program PM) are carved
  per top-level member in order (Blob 0's member records, words 13 and 14), so each slot's room is known;
- the stock call graph (reach.pkl from the residency scan): functions, and which primitives reach each one
  (registry words 1..4 = set-up/control, word 5 = process);
- Entry 3/4: which models use which primitives;
- presets read with `preset_send.py read` (DIR/*.json): the models the user's presets use;
- dsp_map.json: PC-sampling profiles (a function with a share > 0 ran).
Writes OUT (default firmware/mem_inventory.json: firmware-derived, never commit) and prints a short summary.
"""
import bisect
import collections
import glob
import json
import os
import pickle
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'sharc')]
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
import dsp_opt_port as dop  # noqa: E402
import entry4_blob as e4b  # noqa: E402
import slotshrink_patch as ssp  # noqa: E402

BLOCKS = [(0, 0x92000, 0x9E000), (1, 0xB2000, 0xBE000), (2, 0xC0000, 0xC8000), (3, 0xE0000, 0xE8000)]
LO, HI = 0x8C000, 0xE8000
HEAPS = {1: (0x96A5A, 0x9B576), 2: (0xE19F4, 0xE3C81), 4: (0x9B676, 0x9C016), 5: (0xB2000, 0xB6C10),
         8: (0x9C016, 0x9C998), 9: (0x9C998, 0x9D31A)}
ISA, VISA, DATA, ZERO = 'isa code', 'visa code', 'data', 'zero fill'


def norm48(a):
    return dop.pm_parcel(a) // 2


def loaded(path):
    """{normal word: (kind, value)} for internal memory from Entry 2's records."""
    arc, _ = pa.load_l6ia_from_any(path)
    e2 = l6ia.swap32(pa.get_entry_swapped(arc, 2))
    w, blocks = dop.stream_blocks(e2)
    out, other = {}, collections.Counter()
    for blk in blocks:
        i, tag, cnt, addr = blk
        if tag == 0:
            break
        if tag == 5:
            for a, v in dop.block_units(w, blk):
                n = dop.pm_parcel(a)                       # 3 parcels = 1.5 normal words
                for p in range(3):
                    s = n + p
                    out.setdefault(s // 2, [ISA, 0])[1] ^= ((v >> (16 * p)) & 0xFFFF) << (16 * (s & 1))
        elif tag == 3 or (tag == 1 and addr >= 0x100000):  # packed 16-bit parcels (short-word addresses)
            for a, v in dop.block_units(w, blk):
                k = out.setdefault(a // 2, [VISA if tag == 3 else ZERO, 0])
                k[1] |= v << (16 * (a & 1))
        elif tag in (4, 1):                                # 32-bit data / zero fill at normal addresses
            if LO <= addr < HI:
                for a, v in dop.block_units(w, blk):
                    out[a] = [DATA if tag == 4 else ZERO, v]
        elif tag == 2:                                     # 48-bit zero fill (code addresses)
            for j in range(cnt):
                n = dop.pm_parcel(addr + j)
                for p in range(3):
                    out.setdefault((n + p) // 2, [ZERO, 0])
        elif tag != 10:
            other[tag] += cnt
    return {k: tuple(v) for k, v in out.items() if LO <= k < HI}, other, arc


def runs(pairs):
    """[(lo, hi, label)] from sorted (address, label)."""
    out = []
    for a, lab in pairs:
        if out and out[-1][1] == a and out[-1][2] == lab:
            out[-1][1] = a + 1
        else:
            out.append([a, a + 1, lab])
    return out


def main():
    a = sys.argv[1:]
    if len(a) < 2 or '--presets' not in a:
        sys.exit(__doc__)
    opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    S = 'E:/Scratch/hx-effects-nam-lite-claude/'
    stock, image = a[0], a[1]
    reach_p = opt('--reach', S + 'menu/reach.pkl')
    map_p = opt('--map', os.path.join(HERE, '..', 'firmware', 'dsp_map.json'))
    out_p = opt('--out', os.path.join(HERE, '..', 'firmware', 'mem_inventory.json'))

    st, st_other, arc = loaded(stock)
    im, im_other, iarc = loaded(image)

    # ---- per-word owner label
    label = {}
    for b, lo, hi in BLOCKS:
        for n in range(lo, hi):
            label[n] = 'free (never written)'
    for n, (k, v) in st.items():
        if n in label:
            label[n] = 'stock ' + k
    ours = 0
    for n, (k, v) in im.items():
        if n in label and st.get(n) != (k, v):
            label[n] = 'ours ' + ('code' if k in (ISA, VISA) else 'data' if k == DATA else 'zero fill (filled at run time)')
            ours += 1

    # heaps: run-time memory (heap 1/2 by member)
    w4 = ssp.words(pa.get_entry_swapped(arc, 4))
    bl = ssp.blobs(w4)
    b0 = w4[bl[0][1]: bl[0][1] + bl[0][0]]
    slots = {m: s for s, m in ssp.slot_members(pa.get_entry_swapped(arc, 3)).items()}
    n_m, o_m = b0[10], b0[11]
    dm, pm = HEAPS[1][0] + 32, HEAPS[2][0]
    members = []
    for m in range(n_m):
        r = b0[o_m + 20 * m: o_m + 20 * m + 20]
        members.append({'member': m, 'slot': slots.get(m), 'type': hex(r[0]), 'dm': [dm, dm + r[13]], 'pm': [pm, pm + r[14]]})
        dm += r[13]
        pm += r[14]
    used_slots = set(ssp.USED)
    for hid, (lo, hi) in HEAPS.items():
        for n in range(lo, hi):
            if label.get(n, '').startswith('ours'):
                continue
            label[n] = f'heap {hid} (run time)'
    for mb in members:
        s = mb['slot']
        if s and s.startswith('fx.'):
            tag = 'slot ' + ('in use' if s in used_slots else 'idle') + ' ' + s
        elif s:
            tag = 'framework ' + s
        else:
            tag = 'framework member'
        for key, hid in (('dm', 1), ('pm', 2)):
            for n in range(*mb[key]):
                if not label.get(n, '').startswith('ours'):
                    label[n] = f'heap {hid}: {tag}'

    # ---- code: functions, reach by primitive, users
    sl, size, edges, Aud, Ctl = pickle.load(open(reach_p, 'rb'))
    e2s = struct.unpack('<%dI' % (len(l6ia.swap32(pa.get_entry_swapped(arc, 2))) // 4), l6ia.swap32(pa.get_entry_swapped(arc, 2)))
    w2, blocks2 = dop.stream_blocks(l6ia.swap32(pa.get_entry_swapped(arc, 2)))
    R = next(w2[i + 3: i + 3 + c] for i, t, c, ad in blocks2 if t == 4 and ad == 0x200000)
    prims = {R[k]: R[k:k + 8] for k in range(0, len(R), 8)}
    sset = set(sl)

    def reach(roots):
        seen, stack = set(), [r for r in roots if r in sset]
        while stack:
            f = stack.pop()
            if f not in seen:
                seen.add(f)
                stack.extend(edges.get(f, ()))
        return seen
    by_fn = collections.defaultdict(set)
    for pid, r in prims.items():
        for f in reach([r[k] for k in (1, 2, 3, 4, 5) if r[k]]):
            by_fn[f].add(pid)
    info = pa.parse_entry3_full(pa.get_entry_swapped(arc, 3))
    w4b = ssp.words(pa.get_entry_swapped(arc, 4))
    b0e = e4b.blob(w4b, 0)
    users, cat, model_prims = collections.defaultdict(set), {}, {}
    for m in info['models']:
        cat[m['name']] = (m.get('meta') or {}).get('category', '?')
        ps = set()
        try:
            for _, t, _, _ in e4b.nodes(e4b.blob(w4b, m['blob_index'])):
                ps |= set(e4b.expand_composite_primitives(b0e, t) if 0x600000 <= t < 0x601000 else [t])
        except Exception:
            pass
        model_prims[m['name']] = ps
        for p in ps:
            users[p].add(m['name'])

    # presets -> models
    import preset_send as ps_
    by_name, by_pid_m = ps_.model_table(image)
    by_pid = {pid: (m.get('name') or next((k for k, v in by_name.items() if v is m), None)) for pid, m in by_pid_m.items()}
    preset_models = collections.Counter()

    def walk(x):
        if isinstance(x, dict):
            blk = x.get('20')
            if isinstance(blk, dict):
                pid = blk.get('8', (blk.get('24') or {}).get('25') if isinstance(blk.get('24'), dict) else None)
                if isinstance(pid, int):
                    yield pid
            for v in x.values():
                yield from walk(v)
        elif isinstance(x, list):
            for v in x:
                yield from walk(v)
    files = sorted(glob.glob(os.path.join(opt('--presets'), '*.json')))
    for f in files:
        for pid in set(walk(json.load(open(f))['preset'])):
            if pid in by_pid:
                preset_models[by_pid[pid]] += 1
    mine = set().union(*(model_prims.get(m, set()) for m in preset_models)) if preset_models else set()

    prof = {}
    if os.path.exists(map_p):
        mp = json.load(open(map_p))['functions']
        for v in mp.values():
            prof[v['addr']] = any((p.get('share') or 0) > 0 for p in v['profiles'].values())

    fn_rows = []
    for j, f in enumerate(sl):
        if f >= 0x600000:
            continue
        isa = f < 0x100000
        lo = norm48(f) if isa else f // 2
        nw = int(size[f])
        pids = by_fn.get(f, set())
        cls = 'audio' if f in Aud else 'control' if f in Ctl else 'framework'
        us = set().union(*(users.get(p, set()) for p in pids)) if pids else set()
        if not pids:
            who = 'framework'
        elif pids & mine:
            who = 'your presets'
        elif us:
            who = 'other models only'
        else:
            who = 'no model'
        cats = sorted({cat.get(u, '?') for u in us})
        fn_rows.append({'pc': hex(f), 'lo': lo, 'words': nw, 'class': cls, 'who': who, 'ran': prof.get(f),
                        'prims': sorted(hex(p) for p in pids)[:12], 'models': len(us), 'cats': cats})
        for n in range(lo, lo + nw):
            if label.get(n, '').startswith('stock'):
                label[n] = f'stock code: {cls}, {who}'

    # ---- output
    tot = collections.Counter(label.values())
    per_block = {}
    for b, lo, hi in BLOCKS:
        c = collections.Counter(label[n] for n in range(lo, hi))
        per_block[b] = dict(c.most_common())
    rr = runs(sorted(label.items()))
    free_runs = sorted(((lo, hi) for lo, hi, lab in rr if lab == 'free (never written)'), key=lambda x: x[0] - x[1])
    js = {'stock': os.path.basename(stock), 'image': os.path.basename(image),
          'blocks': [{'block': b, 'lo': lo, 'hi': hi} for b, lo, hi in BLOCKS], 'totals': dict(tot.most_common()),
          'per_block': per_block, 'runs': [[lo, hi, lab] for lo, hi, lab in rr], 'members': members,
          'functions': fn_rows, 'preset_models': dict(preset_models.most_common()),
          'free_runs': [[lo, hi] for lo, hi in free_runs[:20]], 'unknown_tags': {'stock': dict(st_other), 'image': dict(im_other)}}
    json.dump(js, open(out_p, 'w'))
    print(f'presets {len(files)}, models in them {len(preset_models)}; functions {len(fn_rows)}; ours {ours} words')
    for k, v in tot.most_common():
        print(f'{v:7d}  {k}')
    print('largest free runs', [(hex(lo), hi - lo) for lo, hi in free_runs[:5]])
    print('->', out_p)


if __name__ == '__main__':
    main()
