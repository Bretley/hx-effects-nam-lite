"""Read an all-in-one image back and check it, using its manifest (written by build_all.py; default
build/all_commander_corrupt_ottobit_doomchug_manifest.json, or e.g. build/all_manifest.json) for the addresses and the
single-effect images for comparison:

- NAM (model 72) and Click (model 48): parameters, metadata, states and Entry 0 rows as in their own
  images (build_effects.py, build_click.py); host blobs word for word but for the composite id;
- Geiger (model 7, the mono Megaphone), and Commander / Corrupt when built in: the eight knobs as
  build_all.py defines them, in Distortion > Mono, the map writing the instance words of their knobs (5..11 and 13;
  Drum Chapel also 14, its Groove);
- Entry 2: each kernel's code and data are what its assembler makes for its place (NAM from
  build/nam_lite_2slots[_fd17].asm), each hook record points at its kernel, Blob 0's size word and Heap 6;
- Blob 0: the three host composites, member 1 of each on its own primitive, within the buffer;
- no byte of internal memory used by two kernels (from the image's own load blocks);
- every other entry identical to stock.

usage: python3 tools/verify/verify_all.py [manifest.json]   (after build_effects.py, build_click.py and build_all.py)
"""
import json
import os
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
for p in ('tools', 'tools/sharc', 'effects/metronome/sharc', 'effects/geiger/sharc', 'effects/common',
          'effects/commander/sharc', 'effects/corrupt/sharc', 'effects/ottobit/sharc', 'effects/syntax/sharc',
          'effects/doomchug/sharc', 'effects/purewhitey/sharc', 'effects/greasy/sharc', 'effects/drumchapel/sharc',
          'effects/drumchapel', 'effects/bethblahem/sharc', 'effects/puggy/sharc', 'effects/hostprobe/sharc',
          'effects/synthguy/sharc', 'effects/synthguy', 'effects/bassguy/sharc', 'effects/bassguy', '.'):
    sys.path.insert(0, os.path.join(ROOT, p))
os.environ['NAM_DEVICE'] = 'effects'
import build_all  # noqa: E402
import click_kernel  # noqa: E402
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
import sasm  # noqa: E402

ok = True


def check(c, msg):
    global ok
    print(('  ok  ' if c else '  FAIL ') + msg)
    ok &= bool(c)


man = json.load(open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'build', 'all_commander_corrupt_ottobit_doomchug_manifest.json')))
FX = [man.get('first', 'geiger')] + man.get('extras', [])   # Geiger, or the resident Probe in its place (--dsprig)
OVL = man.get('overlay')
for _k in (OVL or {}).get('names', []):                 # --ovl-cc: Commander and Corrupt as overlays too
    if _k in ('commander', 'corrupt'):
        build_all.EFFECTS[_k]['entry'] = f'OVL_ENTRY_{_k.upper()}'
        build_all.EFFECTS[_k]['cost'] = build_all.OVL_COST[_k]
if OVL:                                               # what the build set: the kernels assemble as they did for the image
    import geiger_kernel  # noqa: E402
    import importlib  # noqa: E402
    import ovl_stub_kernel  # noqa: E402
    geiger_kernel.EXT_CURVES = OVL['curves']
    rings = OVL.get('rings') or {'ottobit': OVL['ring0']}
    OVL_MEMBERS = []
    for n in OVL['names']:
        mod = importlib.import_module(f'{n}_kernel')
        if n in rings:
            mod.SPEC = mod.make_spec(rings[n])
        mod.SPEC.places['b3'] = tuple(OVL['place'])
        if n == 'drumchapel' and OVL.get('grooves'):   # its grooves bank and samples, where the build put them
            samp_at = mod.place_bank(mod.SPEC, OVL['grooves']['bank'])
            assert 'samples' not in OVL or OVL['samples']['addr'] == samp_at
        if n == 'synthguy' and OVL.get('synthguy'):      # its read-only tables, where the build put them
            mod.place_tables(mod.SPEC, OVL['synthguy']['tables'])
        if n == 'bassguy' and OVL.get('bassguy'):
            mod.place_tables(mod.SPEC, OVL['bassguy']['tables'])
        if n == 'geiger':                                # Geiger as an overlay (since 2026-12-22): its curves in Blob 0
            mod.place_curves(mod.SPEC, OVL['curves'])
        OVL_MEMBERS.append((n.upper(), mod.SPEC, 'b3', f'{n.upper()}_ENTRY'))
    ovl_stub_kernel.configure(code_n=OVL['code_n'], data0=OVL['data0'], members=OVL['members'], meter=OVL.get('meter', False))


def load(name):
    img, _ = pa.load_l6ia_from_any(os.path.join(ROOT, name))
    pa.select_device(img)
    return img


allimg = load(man['output'])
nam_img = load('build/HX_Effects_v3.80.0_NAM_A2_Lite.hxf')
click_img = load('build/HX_Effects_v3.80.0_Click.hxf')
stock = load('firmware/HX_Effects_v3.80.0_0xd97239907.hxf')
import hashlib  # noqa: E402
check(hashlib.md5(open(os.path.join(ROOT, man['output']), 'rb').read()).hexdigest() == man['output_md5'],
      f'{man["output"]} is the image the manifest describes ({man["output_md5"]})')


def entry(img, k):
    es = l6ia.parse(img)
    return img[es[k]['payload_off']: es[k]['payload_off'] + es[k]['payload_len']]


def model(img, name):
    e3 = pa.get_entry_swapped(img, 3)
    info = pa.parse_entry3_full(e3)
    m = pa.find_model(info, name)
    S, d = info['strings'], m['words']
    states = [S[struct.unpack_from('<5I', e3, d[10] + 20 * k)[2]] for k in range(d[6])]
    params = [(p['name'], p['type'], p['slot'], struct.unpack_from('<3I', e3, p['off'] + 20), sorted((p.get('meta') or {}).items()))
              for p in sorted(m['params'], key=lambda p: p['slot'])]
    return dict(display=m['displayName'], meta=sorted((m.get('meta') or {}).items()), states=states, params=params), m


def blob(img, idx):
    e4 = pa.get_entry_swapped(img, 4)
    w4 = struct.unpack('<%dI' % (len(e4) // 4), e4)
    d = w4[3]
    ln, off = w4[d + 2 * idx], w4[d + 2 * idx + 1]
    return list(w4[off:off + ln])


def e0_rows(img, name):
    e0 = pa.get_entry_swapped(img, 0)
    idx = pa.find_model(pa.parse_entry3_full(pa.get_entry_swapped(stock, 3)), name)['words'][2]
    A = pa.EFFECTS_E0
    segs = pa._parse_e0_segments_any(e0)
    fo = lambda va, ln=4: pa._e0_vaddr_to_foff(segs, va, ln)
    t1 = next((struct.unpack_from('<IHHI', e0, fo(A.TAB1_BASE + 12 * i, 12)) for i in range(A.TAB1_CNT)
               if struct.unpack_from('<I', e0, fo(A.TAB1_BASE + 12 * i))[0] == idx), None)   # None: an amp (listed later)
    t2 = next(bytes(e0[fo(A.TAB2_BASE + 44 * i, 44): fo(A.TAB2_BASE + 44 * i, 44) + 44]) for i in range(A.TAB2_CNT)
              if struct.unpack_from('<I', e0, fo(A.TAB2_BASE + 44 * i))[0] == idx)
    return t1, t2


# NAM and Click: as in their own images (a --no-nam build has no NAM: its host block must be stock)
if 'nam' not in man:
    regal = build_all.NAM_HOSTS['regal']
    check(model(allimg, regal)[0] == model(stock, regal)[0] and e0_rows(allimg, regal) == e0_rows(stock, regal),
          f'no NAM (--no-nam): {regal} is stock')
for key, single in (('nam', nam_img), ('click', click_img)):
    if key not in man:
        continue
    name = man[key]['model']
    if key == 'nam' and man['nam'].get('moved'):        # NAM on a non-IR block: same knobs but Model, the 1024 IR left stock
        ir1024 = 'HD2_ImpulseResponse1024Mono'
        a, ma = model(allimg, name)
        b, mb = model(single, ir1024)
        check(a['display'] == b['display'] and a['states'] == b['states'] and a['params'][1:] == b['params'][1:]
              and a['params'][0][:3] == b['params'][0][:3], f'{name} ({a["display"]}): knobs and states as NAM\'s own, Model the same parameter')
        check(dict(a['meta']).get('category') == 'distortion' and dict(a['meta']).get('subcategory') == 'mono', '  in Distortion > Mono')
        check(dict(a['params'][0][4]).get('displayType') == 'list' and a['params'][0][3][:2] == (1, build_all.NAM_LIST_SLOTS), '  Model a list of User IR slots')
        ba, bb = blob(allimg, ma['blob_index']), blob(single, mb['blob_index'])
        tree = ba[2]
        check(len(ba) == len(bb) and all(x == y or k == tree + 1 for k, (x, y) in enumerate(zip(ba, bb))),
              f'  host blob {ma["blob_index"]} word for word as in its image, composite {ba[tree + 1]:#x}')
        check(model(allimg, ir1024)[0] == model(stock, ir1024)[0] and e0_rows(allimg, ir1024) == e0_rows(stock, ir1024), '  the 1024 IR block is stock again')
        continue
    a, ma = model(allimg, name)
    b, mb = model(single, name)
    check(a == b, f'{name} ({a["display"]}): parameters, metadata and states as in its own image')
    ba, bb = blob(allimg, ma['blob_index']), blob(single, mb['blob_index'])
    tree = ba[2]
    check(len(ba) == len(bb) and all(x == y or k == tree + 1 for k, (x, y) in enumerate(zip(ba, bb))),
          f'  host blob {ma["blob_index"]} word for word as in its image, composite {ba[tree + 1]:#x}')
    check(e0_rows(allimg, name) == e0_rows(single, name), '  Entry 0 rows as in its image')

# Geiger, Commander, Corrupt: the eight knobs as defined
for k in FX:
    E = build_all.EFFECTS[k]
    g, mg = model(allimg, man[k]['model'])
    gmeta = dict(g['meta'])
    smeta = pa.find_model(pa.parse_entry3_full(pa.get_entry_swapped(stock, 3)), E['takeover'])['meta']
    cat = (smeta.get('category'), smeta.get('subcategory') if E.get('amp') else 'mono')
    check(g['display'] == E['display'] and gmeta.get('category') == cat[0] and gmeta.get('subcategory') == cat[1],
          f'{man[k]["model"]} (model {mg["model_id"]}) is {g["display"]}, {gmeta.get("category")} > {gmeta.get("subcategory")}')
    if E.get('meta_drop') or E.get('meta_type'):     # a host whose DSP owns its on/off (Ratchet): bypassed like any block
        check(not set(E.get('meta_drop', ())) & set(gmeta) and gmeta.get('type', E.get('meta_type')) == E.get('meta_type', gmeta.get('type')),
              f'  {g["display"]}: no {", ".join(E.get("meta_drop", ()))} in its metadata; type {gmeta.get("type")}')
    got =[(p[2], p[0], dict(p[4]).get('displayName')) for p in g['params']]
    if E.get('sync'):                                 # Time and its tempo-sync pair, as Click's, around the knobs
        knobs = [t for t in E['params'] if t[0] != 1]
        want = [(1, 'Time', got[0][2])] + [(t[0], t[3], t[4]) for t in knobs] + \
            [(len(knobs) + 2, 'SyncSelect1', got[-2][2]), (len(knobs) + 3, 'TempoSync1', got[-1][2])]
    else:
        want = [(t[0], t[3], t[4]) for t in E['params']]
    check(got == want, f'  knobs: {[x[2] for x in got]}')
    for p in g['params']:
        lab = [v for kk, v in p[4] if kk.isdigit()]
        if lab:
            print(f'      {dict(p[4]).get("displayName")}: {lab[:4]}{" ..." if len(lab) > 4 else ""} ({len(lab)})')
    bg = blob(allimg, mg['blob_index'])
    pin, npin = bg[10], bg[11]
    writes = sorted(bg[pin + 4 * j + 1] for j in range(npin) if bg[pin + 4 * j + 3] == 2 and bg[pin + 4 * j] == 0x0e)
    want_words = sorted({t[1] for t in E['params'] if not (E.get('sync') and t[0] == 1)} | ({5} if E.get('sync') else set()))
    check(writes == want_words, f'  its map writes instance words {writes}' + (' (word 5: Time, through the tempo-sync nodes)' if E.get('sync') else ''))
    check(pa.pmap_slots_without_param(pa.get_entry_swapped(allimg, 4), mg['blob_index'], mg['params']) == [], '  every mapped slot has a knob')
    t1, t2 = e0_rows(allimg, man[k]['model'])
    short = E.get('short', E['display']).encode()
    nk = len(g['params'])
    counts = (nk - 2, nk, nk) if E.get('sync') else (nk, nk, nk)
    check((t1 is None if E.get('amp') else t1[3] == man[k]['dsp_cost']) and struct.unpack_from('<3I', t2, 24) == counts
          and t2[4:4 + len(short)] == short,
          f'  Entry 0: dsp_cost {"(an amp: in the Amps list, build_amps.py)" if t1 is None else t1[3]}, counts {struct.unpack_from("<3I", t2, 24)}, short name {t2[4:20].rstrip(bytes(1))!r}')
    fe = struct.unpack_from('<I', t2, 36)[0]          # 1 = followEnable: the unit keeps the block running when off
    check(fe == (1 if 'followEnable' in gmeta else 0),
          f'  Entry 0 follow-enable word {fe}, matching its metadata (0: the footswitch bypasses it)')
    if E.get('plain_delay'):                          # a 'special' delay host made ordinary (tools/special_delay_patch.py)
        import special_delay_patch as sdp
        n0 = bytes(pa.get_entry_swapped(allimg, 0))
        s0 = pa._parse_e0_segments_any(bytearray(n0))
        movs = [pa._decode_thumb_movw(n0[pa._e0_vaddr_to_foff(s0, va, 4):][:4])[1] for va in sdp.SITES]
        types = []
        for slot in range(52):
            lp = struct.unpack_from('<I', n0, pa._e0_vaddr_to_foff(s0, pa.EFFECTS_E0.BLIST_PTR_TAB + 4 * slot))[0]
            lc = struct.unpack_from('<I', n0, pa._e0_vaddr_to_foff(s0, pa.EFFECTS_E0.BLIST_CNT_TAB + 4 * slot))[0]
            for i in range(lc if lp else 0):
                o = pa._e0_vaddr_to_foff(s0, lp + 48 * i, 8)
                if struct.unpack_from('<I', n0, o + 4)[0] == sdp.RATCHET_MONO:
                    types.append(n0[o])
        check(movs == [sdp.NOBODY] * 3 and types == [sdp.DELAY_TYPE],
              f'  an ordinary delay: block type {[hex(t) for t in types]}, special-delay compares look for {[hex(m) for m in movs]}')

# Blob 0
b0 = blob(allimg, 0)
ctab = b0[0x10]
prims = {}
order = [k for k in ('nam', 'click') if k in man] + FX
for cid in range(0x6001c1, 0x6001c1 + len(order)):
    hdr = b0[ctab + 7 * (cid - 0x600000): ctab + 7 * (cid - 0x600000) + 7]
    prims[cid] = b0[hdr[3] + 20 + 6]
    sdr = b0[hdr[3] + 20 + 15]
    who = order[cid - 0x6001c1]
    want_sdr = build_all.EFFECTS[who].get('sdram', 0) if who in build_all.EFFECTS else 0
    if want_sdr or sdr:                              # only the host probe's member asks for SDRAM
        check(sdr == want_sdr, f'  {who}: its member asks for {sdr:#x} SDRAM words ({want_sdr:#x})')
want = {0x6001c1 + j: man[k]['primitive'] for j, k in enumerate(order)}
check(prims == want, f'Blob 0 host composites on primitives { {hex(k): hex(v) for k, v in prims.items()} }')
LA = man.get('lightamp')                              # the light amp engine's table bodies: sent by the ARM at start-up
if LA:
    _lk = build_all.Kernel('lightamp')
    _lk.set_place(*man[LA['amps'][0]]['place'])
    _lk.assemble()
    _ls = _lk.eng.sends['b3']
    check([[a, ws] for a, ws in _ls] == LA['sends'], f'the light amp tables to send ({len(_ls)} blocks, '
          f'{sum(len(ws) for _, ws in _ls)} words) as assembled')
if OVL:
    base = pa.SHARC_BLOB0_BASE
    t = OVL['curves'] - base
    curves = geiger_kernel.tables()
    gr = OVL.get('grooves')
    dcm = importlib.import_module('drumchapel_kernel') if gr else None
    dc_bank = dcm.bank() if gr else []
    sm = OVL.get('samples')
    dc_samp = dcm.samples() if sm else []
    if gr:
        check(gr['bank'] == OVL['curves'] + len(curves) and gr['words'] == len(dc_bank),
              f'Drum Chapel grooves: {len(dc_bank)} words at DDR2 {gr["bank"]:#x} (right after Geiger\'s curves), '
              f'{gr["families"]} of 11 families')
    if sm:
        check(sm['addr'] == gr['bank'] + len(dc_bank) and sm['words'] == len(dc_samp) and sm['sampled'] == dcm.sampled()
              and dcm.SPEC.samp_addr == sm['addr'] and f'.equ T_SAMP, {sm["addr"]:#x}' in dcm.SPEC.extra_equ,
              f'Drum Chapel samples: {len(dc_samp)} words at DDR2 {sm["addr"]:#x} (right after the grooves, the kernel\'s T_SAMP)'
              + f' (the Acoustic hits, then the seven kits)')
        if dc_samp:
            check(b0[sm['addr'] - base: sm['addr'] - base + len(dc_samp)] == dc_samp and sm['addr'] - base + len(dc_samp) <= len(b0),
                  f'  its {len(dc_samp)} words are in Blob 0 at {sm["addr"] - base:#x}..{sm["addr"] - base + len(dc_samp):#x}, as converted')
    sgo = OVL.get('synthguy')
    sg_tab = importlib.import_module('synthguy_kernel').table_words() if sgo else []
    if sgo:
        check(sgo['tables'] == OVL['curves'] + len(curves) + len(dc_bank) + len(dc_samp) and sgo['words'] == len(sg_tab)
              and f'.equ T_SGT, {sgo["tables"]:#x}' in importlib.import_module('synthguy_kernel').SPEC.extra_equ,
              f'Synth Guy tables: {len(sg_tab)} words at DDR2 {sgo["tables"]:#x} (after Drum Chapel\'s, the kernel\'s T_SGT)')
    bgo = OVL.get('bassguy')
    bg_tab = importlib.import_module('bassguy_kernel').table_words() if bgo else []
    if bgo:
        check(bgo['tables'] == OVL['curves'] + len(curves) + len(dc_bank) + len(dc_samp) + len(sg_tab) and bgo['words'] == len(bg_tab)
              and f'.equ T_BGT, {bgo["tables"]:#x}' in importlib.import_module('bassguy_kernel').SPEC.extra_equ,
              f'Bass Guy tables: {len(bg_tab)} words at DDR2 {bgo["tables"]:#x} (after Synth Guy\'s, the kernel\'s T_BGT)')
    o_words, o_cfg = ovl_stub_kernel.layout(OVL_MEMBERS, OVL['curves'] + len(curves) + len(dc_bank) + len(dc_samp) + len(sg_tab) + len(bg_tab))
    want_pad = curves + dc_bank + dc_samp + sg_tab + bg_tab + o_words
    what = ("Geiger's curves, Drum Chapel's grooves" + (" and samples" if dc_samp else "") if gr else "Geiger's curves") + \
        (", Synth Guy's tables" if sg_tab else "") + (", Bass Guy's tables" if bg_tab else "")
    check(b0[t: t + len(want_pad)] == want_pad and o_cfg['members'] == OVL['members'],
          f'Blob 0 carries {what} and the overlays at {t:#x} ({len(want_pad)} words), as assembled')
    check(ctab == t + len(want_pad), '  right before the last composite table')
    h = b0[ctab + 7 * (b0[0xf] - 1): ctab + 7 * b0[0xf]]
    check(h[5] + 4 * h[4] == len(b0), '  Blob 0 still ends at its last composite')
err = pa.sharc_blob0_check(list(b0), man['blob0_words'])
check(err is None, f'Blob 0 ({len(b0):#x} words) fits the {man["blob0_words"]:#x}-word buffer{"" if err is None else ": " + err}')


# Entry 2: the load blocks
def blocks(img):
    e2 = entry(img, 2)
    w = struct.unpack('<%dI' % (len(e2) // 4), e2)
    NW = {5: lambda c: ((c + 1) & ~1) * 3 // 2, 4: lambda c: c, 3: lambda c: (c + 1) // 2, 6: lambda c: c * 2,
          0: lambda c: 384, 10: lambda c: c, 9: lambda c: c}
    pm, dm = {}, {}
    i = 384
    while i + 3 <= len(w):
        tag, cnt, addr = w[i:i + 3]
        if tag == 0:
            break
        body = w[i + 3: i + 3 + NW.get(tag, lambda c: 0)(cnt)]
        if tag == 5:
            raw = struct.pack('<%dI' % len(body), *body)
            for k in range(cnt):
                pm[addr + k] = int.from_bytes(raw[6 * k: 6 * k + 6], 'little')
        elif tag == 4:
            for k in range(cnt):
                dm[addr + k] = body[k]
        elif tag == 1:                                # ZERO_LDATA
            for k in range(cnt):
                dm[addr + k] = 0
        i += 3 + NW.get(tag, lambda c: 0)(cnt)
    return pm, dm, w


apm, adm, aw = blocks(allimg)
spm, sdm, _ = blocks(stock)
_, c_secs, c_syms, _, _ = click_kernel.assemble(place='b3')
owners = []
if 'nam' in man:
    nam_asm = 'nam_lite_2slots.asm' if 'far_d' not in man['nam'] else f'nam_lite_2slots_fd{man["nam"]["far_d"]}.asm'
    n_secs, n_syms = sasm.assemble(open(os.path.join(ROOT, 'build', nam_asm)).read(), nam_asm)
    owners.append(('NAM', n_secs, n_syms['CUSTOM_AMP_ENTRY'], man['nam']['primitive']))
owners.append(('Click', c_secs, c_syms['CLICK_ENTRY'], man['click']['primitive']))
done = set()
for k in FX:
    b = man[k].get('kernel', k)                       # Commander and Corrupt may share one kernel
    kern = build_all.Kernel(b)
    kern.set_place(*man[k]['place'])
    _, k_secs, k_syms, _, _ = kern.assemble()
    ent = f'OVL_ENTRY_{k.upper()}' if b == 'ovl_stub' else build_all.EFFECTS[k]['entry']   # an overlay: through the stub
    owners.append((build_all.EFFECTS[k]['display'] + (f' ({b})' if b != k else ''), [] if b in done else k_secs,
                   k_syms[ent], man[k]['primitive']))
    done.add(b)
used = {}                                             # byte -> owner, for the overlap check
for who, secs, ent, prim in owners:
    pmw = {s.addr + k: v for s in secs if s.kind == 'pm' for k, v in enumerate(s.words)}
    dmw = {s.addr + k: v for s in secs if s.kind == 'dm' for k, v in enumerate(s.words)}
    if pmw:
        check(all(apm.get(a) == v for a, v in pmw.items()) and all(adm.get(a) == v for a, v in dmw.items()),
              f'{who}: {len(pmw)} instructions at {min(pmw):#x} and {len(dmw)} data words as assembled for its place')
    table, _ = pa.sharc_prim_table(entry(allimg, 2))
    rec = [adm.get(table[prim] + k) for k in range(8)]
    check(rec[0] == prim and rec[5] == ent and rec[6:] == [0x91, 0x0d], f'  primitive {prim:#06x} -> {ent:#x}')
    for a in pmw:
        base = a & ~0xFFFF
        for byte in range((a - base) * 6, (a - base) * 6 + 6):
            used.setdefault((base, byte), set()).add(who)
    for a in dmw:
        base = a & ~0xFFFF
        for byte in range((a - base) * 4, (a - base) * 4 + 4):
            used.setdefault((base, byte), set()).add(who)
lo, hi = man['nam']['block3'] if 'nam' in man else (0, 0)
for a in range(lo, hi):
    for byte in range((a - 0xE0000) * 4, (a - 0xE0000) * 4 + 4):
        used.setdefault((0xE0000, byte), set()).add('NAM')
shared = [k for k, v in used.items() if len(v) > 1]
check(not shared, f'no byte of internal memory used by two kernels ({len(used)} bytes in use)')


def stock_prim_users(img, prims):
    """{primitive: stock models whose graph uses it}, from every model's Entry 4 blob: its nodes, and the composites
    they name expanded to leaf primitives. A model blob can name a primitive directly, not only through Blob 0 (how
    Industrial Fuzz names 0x0833, which Bethblahem's kernel took over until 2026-11-29)."""
    import entry4_blob as e4b
    e4 = pa.get_entry_swapped(img, 4)
    w4 = struct.unpack('<%dI' % (len(e4) // 4), e4)
    b0 = e4b.blob(w4, 0)
    out = {p: set() for p in prims}
    for m in pa.parse_entry3_full(pa.get_entry_swapped(img, 3))['models']:
        for _, t, _, _ in e4b.nodes(e4b.blob(w4, m['blob_index'])):
            for p in (e4b.expand_composite_primitives(b0, t) if 0x600000 <= t < 0x601000 else [t]):
                if p in out:
                    out[p].add(m['name'])
    return out


kprims = sorted({prim for _, _, _, prim in owners})
users = stock_prim_users(stock, kprims)
clash = {f'{p:#06x}': sorted(v) for p, v in users.items() if v}
check(not clash, f'no stock model\'s graph uses a kernel\'s primitive ({", ".join(f"{p:#x}" for p in kprims)})'
      + (f': {clash}' if clash else ''))
def blob0_prim_users(img, prims):
    """{primitive: member records naming it in Blob 0}: the shared graphs (App, harnesses) the start-up builds, which
    no model blob names. Claudia on 0x261a (2026-12-14) passed the model check but silenced Out R: Blob 0 uses it."""
    import entry4_blob as e4b
    e4 = pa.get_entry_swapped(img, 4)
    b = e4b.blob(struct.unpack('<%dI' % (len(e4) // 4), e4), 0)
    out = {p: 0 for p in prims}
    for i in range(len(b) - 7):            # member record: idx, 0, conn off, 0, kind, idx, type, ...
        if b[i] == b[i + 5] and b[i + 1] == 0 and b[i + 3] == 0 and b[i] < 0x400 and b[i + 4] in (0, 1, 4, 8) \
                and b[i + 6] in out:
            out[b[i + 6]] += 1
    return out


b0use = {f'{p:#06x}': n for p, n in blob0_prim_users(stock, kprims).items() if n}
check(not b0use, 'no Blob 0 (shared start-up graph) member uses a kernel\'s primitive'
      + (f': {b0use}' if b0use else ''))
srec = {p: pa.sharc_prim_record(entry(stock, 2), p) for p in pa.sharc_prim_table(entry(stock, 2))[0]}
for p in kprims:                                      # a routine shared with a used primitive: noted, not a failure
    near = sorted(q for q, r in srec.items() if q != p and r[5] == srec[p][5])
    if near:
        print(f'  --   primitive {p:#06x} shares its routine word with {", ".join(f"{q:#x}" for q in near)}')
D = pa.EFFECTS_DSP
check(aw[D.BLOB0_SIZE[1]] == man['blob0_words'] and (aw[D.HEAP6_WORDS[0]], aw[D.HEAP6_WORDS[1]]) == D.HEAP6_MOVED,
      f'Blob 0 buffer size word {aw[D.BLOB0_SIZE[1]]:#x}, Heap 6 moved to {aw[D.HEAP6_WORDS[0]]:#x}')

e2_bytes = len(entry(allimg, 2))
check(e2_bytes <= 0x80000, f'Entry 2: {e2_bytes} bytes, within its 512 KiB partition ({0x80000 - e2_bytes} free)')
others = [k for k in range(len(l6ia.parse(allimg))) if k not in (0, 2, 3, 4)]
check(all(entry(allimg, k) == entry(stock, k) for k in others), f'entries {others} identical to stock')
print('ALL OK' if ok else 'PROBLEMS')
sys.exit(0 if ok else 1)
