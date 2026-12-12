#!/usr/bin/env python3
"""fxgate_patch.py - a noise gate built into the FX Loop and Return blocks: Gate, Threshold and Decay knobs after each
block's own, gating what comes back from the loop (the return), before the block's Return level and Mix. The Send and
the dry signal are not gated. Stereo blocks gate each side on its own. Off (Gate Off) by default in every block.

A port of HXtra's FX Loop Noise Gate (wisemandenny/hxtra, issue #69, PR #105, merge ca7fa3f: tools/patch_gate.py and
src/sharc/fx_gate.asm, GPL-3.0-or-later; HXtra is HX Stomp firmware). Findings, what differs here and the test plan:
docs/fx-loop-gate-findings.md. Not flashed or played yet.

What changes (base: any build.py image: the code goes in Click's reservation, so not stock):
  Entry 2: src/sharc/fx_gate.asm (87 instructions, 16 data words) in the top of Block 3, in the room Click's
           reservation leaves: code from Click's code end to the block's end (48-bit 0xe5554), data between Click's
           data and its code (normal words 0xe7d43..0xe7d58); primitive 0x2618's (the return reader's) registry record
           then enters it for both its process code and its control function.
  Entry 4: each of the 12 models' blobs gets an input node per knob, a root default for each, and writers handing
           each knob to each of its return readers as pids 100, 101, 102 (HXtra's blob_add_gate, unchanged).
  Entry 3: each model's parameters and states, copied to the end of Entry 3 with three more each: Gate (a bool, Off
           and On, from the stock AM switch's labels), Threshold and Decay (the stock Noise Gate's records, so the
           same ranges, defaults -48 dB and 0.5 s and the same screens). No new strings: 'Gate', 'GateState',
           'Threshold', 'ThresholdState', 'Decay' and 'DecayState' are all stock strings.
  Entry 0: each model's UI Model Info Table (Table 2) row counts three more parameters; its DSP charge (Table 1, the
           table in use: stock or the amps build's copy) rises by GATE_COST a reader.

Checks (all on the written image): only Entries 0, 2, 3 and 4 differ; in Entry 0 only the 12 Table 2 count triples,
the 12 charge words and the header; Entry 2 is the base's stream with the gate's three loader records added before
its end, and those land only in the free room; every other model in Entry 3 reads the same; each new parameter has its
slot in its blob's parameter map and each writer names a return reader; and, in ssim on the image's own Entry 2, the
wrapper around the stock reader: no knobs or Gate Off passes the reader's samples bit for bit, Gate On passes a loud
signal and silences hiss under the threshold, Decay sets how fast it closes, the control function hands other pids to
the stock function untouched, and the process code leaves I0..I3, M0..M15, MODE1 and the stacks as it found them.
Every archive checksum holds (l6ia_verify).

usage: .venv/Scripts/python tools/fxgate_patch.py BASE.hxf
Writes build/<base>_FxGate.hxf and checks it.
"""
import hashlib
import math
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc')]
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
import entry4_blob as eb  # noqa: E402
import sasm  # noqa: E402

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
ASM = os.path.join(ROOT, 'src', 'sharc', 'fx_gate.asm')
SUFFIX = '_FxGate'

READER, ORIG, ORIG_CTRL = 0x2618, 0x8D86F, 0x60F961     # the return reader, its stock process code, its control function
GATE_PID = 100
MODELS = tuple(f'HD2_{kind}Mono{k}' for kind in ('FXLoop', 'Return') for k in range(1, 5)) + \
    tuple(f'HD2_{kind}Stereo{k}' for kind in ('FXLoop', 'Return') for k in ('1_2', '3_4'))
GATE_COST = 20                  # Table 1 units a reader (75 a percent); the wrapper's ~150 cycles a call are ~0.1 %
NOISE_GATE = 'HD2_GateNoiseGateMono'
BOOL_LABELS = {'false': 'Off', 'true': 'On'}             # a stock bool's meta list to point Gate at (AM, LFO, ...)
INPUT_OP = {1: 0x0D, 3: 0x0A}   # parameter type (bool, float) -> parameter-map input node op (as every stock blob)
JACKS = range(4, 8)             # the readers' jacks (init pid 1): Return 1..4

# Block 3 (normal words 0xe0000..0xe8000; 48-bit code addresses 0xe0000..0xe5554)
B3, B3_END48 = 0xE0000, 0xE5554
CLICK_CODE48, CLICK_DATA = 0xE5390, 0xE7C20              # effects/metronome/sharc/click_kernel.py PLACES['b3']


def nw(a48):
    """The Block 3 normal word where 48-bit instruction address a48 starts."""
    return B3 + (a48 - B3) * 3 // 2


def f2u(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def u2f(u):
    return struct.unpack('<f', struct.pack('<I', u & 0xFFFFFFFF))[0]


# ---------------------------------------------------------------- Entry 2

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


def b3_span(tag, cnt, addr):
    """The Block 3 normal words a loader record writes, or None outside Block 3."""
    if not B3 <= addr < 0xE8000:
        return None
    if tag == 5:
        return nw(addr), nw(addr + ((cnt + 1) & ~1))
    if tag in (1, 2, 4, 10, 9):          # 1/2: zero fill of cnt words
        return addr, addr + cnt
    if tag == 3:
        return addr, addr + (cnt + 1) // 2
    return addr, addr + 2 * cnt


def place(e2):
    """(DM base, PM base) for fx_gate.asm in this image: code from Click's code end, data from Click's data end."""
    recs = ldr_records(e2)
    click = [r for r in recs if r[1] == 5 and r[3] == CLICK_CODE48]
    if len(click) != 1:
        raise SystemExit('fxgate_patch: Click\'s code (48-bit 0xe5390) is not in this image: the gate\'s place is '
                         'Click\'s reservation, so it needs a build.py image (or extend place())')
    pm = CLICK_CODE48 + ((click[0][2] + 1) & ~1)
    ends = [b3_span(*r[1:])[1] for r in recs if r[1] != 5 and CLICK_DATA <= r[3] < nw(CLICK_CODE48)]
    assert ends, 'Click\'s data (0xe7c20..) is not in this image'
    dm = max(ends)
    return dm, pm


def assemble(dm, pm):
    src = open(ASM).read().replace('GATE_DM_BASE', f'{dm:#x}').replace('GATE_PM_BASE', f'{pm:#x}')
    return sasm.assemble(src, 'fx_gate.asm')


def patch_e2(e2):
    """(Entry 2 with the gate, {what: (lo, hi) normal words}, symbols)."""
    dm, pm = place(e2)
    secs, syms = assemble(dm, pm)
    code = [s for s in secs if s.kind == 'pm']
    data = [s for s in secs if s.kind == 'dm']
    assert len(code) == 1 and len(data) == 1
    n = len(code[0].words) + (len(code[0].words) & 1)
    if pm + n > B3_END48:
        raise SystemExit(f'fxgate_patch: the gate\'s {n} instructions at {pm:#x} run past Block 3 ({B3_END48:#x})')
    if dm + len(data[0].words) > nw(CLICK_CODE48):
        raise SystemExit(f'fxgate_patch: the gate\'s data at {dm:#x} runs into Click\'s code ({nw(CLICK_CODE48):#x})')
    spans = {'gate code': (nw(pm), nw(pm + n)), 'gate data': (dm, dm + len(data[0].words))}
    for i, tag, cnt, addr in ldr_records(e2):
        sp = b3_span(tag, cnt, addr)
        for what, (lo, hi) in spans.items():
            if sp and sp[0] < hi and lo < sp[1]:
                raise SystemExit(f'fxgate_patch: {what} {lo:#x}..{hi:#x} overlaps the base\'s loader record at word {i} '
                                 f'({addr:#x}, tag {tag})')
    rec = pa.sharc_prim_record(e2, READER)
    if rec[5] != ORIG or rec[4] != ORIG_CTRL:
        raise SystemExit(f'fxgate_patch: primitive {READER:#x} enters {rec[5]:#x} / {rec[4]:#x}, not the stock '
                         f'{ORIG:#x} / {ORIG_CTRL:#x} (already wrapped?)')
    table, _ = pa.sharc_prim_table(e2)
    new_rec = list(rec)
    new_rec[5], new_rec[4] = syms['ENTRY_2618'], syms['CTRL_2618']
    ldr = pa.pack_init_l48(pm, code[0].words) + pa.pack_init_l32(dm, data[0].words) + \
        pa.pack_init_l32(table[READER], new_rec)
    return pa.inject_sharc_ldr_blocks(e2, ldr), spans, syms, table[READER]


# ---------------------------------------------------------------- Entry 4 (HXtra's patch_gate.blob_add_gate)

def pmap_sizes(pm):
    """The parameter map's size words (header words 12..17) as its tables give them (HXtra's patch_comp.pmap_sizes)."""
    a = pm[0]
    nA, _, nC, nD, nE, _ = pm[18:24]
    nodes = [pm[a + 10 * k: a + 10 * k + 10] for k in range(nA)]
    inputs = sum(n[8] for n in nodes)
    return [sum(n[5] for n in nodes), nA, nD + sum(n[4] for n in nodes) + inputs, nC + nD + inputs, nD, nE]


def reader_slots(b, b0):
    members = eb.parse_composite(b0, eb.top_type(b))['members']
    return [k + 1 for k, m in enumerate(members) if m['type_id'] == READER]


def blob_add_gate(b, first_slot, readers, defaults, pid0=GATE_PID):
    """A model blob with an input node per knob (slots first_slot..) and a root default for each, each feeding a writer
    per reader slot that hands its value to that reader as pid pid0 + k (GATE_PID for the gate). HXtra's blob_add_gate:
    the parameter map, init records and relocation list are rebuilt after the node tree; nothing before the map moves.
    A blob this has already extended (the gate, then tools/fxeq_patch.py) ends in the earlier defaults' values after the
    sub-bindings: they move up with the tables, and the init records and inputs pointing at them follow."""
    po, pl, pin, npin, ini, nini, sub, nsub = b[6], b[7], b[10], b[11], b[4], b[5], b[8], b[9]
    ts = sub + 2 * nsub                 # the earlier defaults' values (none in a stock blob)
    assert b[0] == 3 and po < pin < ini < sub and ts <= len(b), 'unexpected blob layout'
    tail = b[ts:]
    pm = list(b[po: po + pl])
    assert pmap_sizes(pm) == pm[12:18], 'the parameter map\'s sizes do not follow its tables'
    a, c, d, e = pm[0], pm[4], pm[6], pm[8]
    nA, nC, nD, nE = pm[18], pm[20], pm[21], pm[22]
    nodes = [pm[a + 10 * k: a + 10 * k + 10] for k in range(nA)]
    ct = [pm[c + 4 * k: c + 4 * k + 4] for k in range(nC)]
    dt = [pm[d + 4 * k: d + 4 * k + 4] for k in range(nD)]
    et = [pm[e + 4 * k: e + 4 * k + 4] for k in range(nE)]
    assert sorted(r[2] for r in dt) == list(range(1, first_slot)), 'slot map is not slots 1..n'
    pins = [list(b[pin + 4 * k: pin + 4 * k + 4]) for k in range(npin)]
    root = {r[0] for r in pins if r[3] == 1 and b[r[0]: r[0] + 2] == [1, 0]}
    assert len(root) == 1, 'no single root path among the init records'
    root = root.pop()
    paths = []
    for s in readers:                   # each reader's path, as its init record (its jack) names it
        found = {r[0] for r in pins if b[r[0]: r[0] + 2] == [1, s]}
        assert len(found) == 1, f'no single path to the reader at slot {s}'
        paths.append(found.pop())
    n = len(defaults)
    for k, (_, typ) in enumerate(defaults):
        nodes.append([nodes[0][0], 0, nA + k, INPUT_OP[typ], 1, 2, 0, 0, 1, 0])
        dt.append([nA + k, nE + k, first_slot + k, 0])
        et.append([nA + k, nE + k, nE + k, 0])
    writers = []                        # where each writer's path word is in the parameter map, for the relocation list
    for p in paths:
        for k in range(n):
            writers.append(len(pm))
            nodes.append([len(pm), 0, len(nodes), 1, 0, 3, 3, 3, 0, 0])
            pm += [p, pid0 + k, 1]
            ct.append([nA + k, len(nodes) - 1, 0, 0])
    pm[0] = len(pm)
    pm += [w for nd in nodes for w in nd]
    pm[4] = len(pm)
    pm += [w for r in ct for w in r]
    pm[6] = len(pm)
    pm += [w for r in dt for w in r]
    pm[8] = len(pm)
    pm += [w for r in et for w in r]
    pm[18], pm[20], pm[21], pm[22] = len(nodes), len(ct), len(dt), len(et)
    pm[12:18] = pmap_sizes(pm)

    out = list(b[:po])
    new_po = len(out)
    out += pm
    new_pin = len(out)
    nts = new_pin + 4 * (npin + n) + 2 * (nini + len(writers) + n) + 2 * nsub
    vals = nts + len(tail)
    for r in pins:
        if ts <= r[2] < len(b):
            r[2] += nts - ts
        out += r
    for k in range(n):
        out += [root, first_slot + k, vals + 2 * k, 1]
    new_ini = len(out)
    for k in range(nini):
        t, off = b[ini + 2 * k: ini + 2 * k + 2]
        if po <= off < po + pl:
            off += new_po - po
        elif pin <= off < pin + 4 * npin:
            off += new_pin - pin
        elif ts <= off < len(b):
            off += nts - ts
        else:
            assert off < po, f'relocation at {off:#x} is in no table this moves'
        out += [t, off]
    for w in writers:
        out += [1, new_po + w]
    for k in range(n):
        out += [1, new_pin + 4 * (npin + k)]
    new_sub = len(out)
    out += b[sub: sub + 2 * nsub]
    assert all(w < po for w in b[sub: sub + 2 * nsub]), 'a sub-binding points past the node tree'
    out += tail
    assert len(out) == vals
    for dflt, _ in defaults:
        out += [1, f2u(dflt)]
    out[4], out[5], out[6], out[7] = new_ini, nini + len(writers) + n, new_po, len(pm)
    out[8], out[10], out[11] = new_sub, new_pin, npin + n
    return out


def e4_replace_blob(e4, idx, words):
    """Entry 4 with blob idx replaced by words, written past the end (nothing else moves)."""
    w4 = list(struct.unpack('<%dI' % (len(e4) // 4), e4))
    assert w4[0] == 0x28267E5E and w4[5] == len(w4)
    w4[w4[3] + 2 * idx: w4[3] + 2 * idx + 2] = [len(words), len(w4)]
    w4 += words
    w4[5] = len(w4)
    out = struct.pack('<%dI' % len(w4), *w4)
    if len(out) > pa.E4_MAX:
        raise SystemExit(f'Entry 4 would be {len(out):#x} bytes; its partition holds {pa.E4_MAX:#x}')
    return out


# ---------------------------------------------------------------- Entry 3

def knob_records(e3, info):
    """[(param record bytes without the slot set, state name index, type)] for Gate, Threshold, Decay, from stock
    records: Gate is a bool named 'Gate' with a stock Off/On meta list; Threshold and Decay are the Noise Gate's."""
    S = {s: i for i, s in reversed(list(enumerate(info['strings'])))}
    for s in ('Gate', 'GateState', 'Threshold', 'ThresholdState', 'Decay', 'DecayState'):
        assert s in S, f'Entry 3 has no string {s!r}'
    sw = next(m for m in info['models'] if m['name'] == NOISE_GATE)
    ng = {p['name']: p for p in sw['params']}
    bool_src = next(p for m in info['models'] for p in m['params'] if p['type'] == 1 and p['meta'] == BOOL_LABELS)
    raw = lambda p: bytearray(e3[p['off']: p['off'] + 32])
    gate = raw(bool_src)
    struct.pack_into('<I', gate, 8, S['Gate'])
    struct.pack_into('<3f', gate, 20, 0.0, 1.0, 0.0)          # Off by default
    out = [(gate, S['GateState'], 1)]
    for name in ('Threshold', 'Decay'):
        assert ng[name]['type'] == 3
        out.append((raw(ng[name]), S[name + 'State'], 3))
    return out, bool_src


def e3_add_gate(e3, model_name, knobs, names=('Gate', 'Threshold', 'Decay')):
    """Entry 3 with the knobs appended to the model's parameters and states (both arrays copied to the end).
    Returns (Entry 3, first new slot, old count)."""
    e3 = bytearray(e3)
    info = pa.parse_entry3_full(bytes(e3))
    m = pa.find_model(info, model_name)
    assert m['name'] == model_name
    d = list(m['words'])
    n_par, n_st = d[7], d[6]
    assert n_par == n_st and all(p['slot'] == k + 1 for k, p in enumerate(m['params'])), \
        f'{model_name}: parameters and states are not one per slot 1..{n_par}'
    assert not {p['name'] for p in m['params']} & set(names), f'{model_name} has {names[0]}.. already'
    st0 = struct.unpack_from('<5I', e3, d[10])
    base = pa._align(len(e3), 4)
    e3 += bytes(base - len(e3))
    states, params = bytearray(), bytearray()
    for k, (rec, st_name, typ) in enumerate(knobs):
        rec = bytearray(rec)
        struct.pack_into('<I', rec, 16, n_par + 1 + k)
        params += rec
        states += struct.pack('<5I', st0[0], st0[1], st_name, typ, n_st + k)
    d[10] = len(e3)
    e3 += bytes(e3[m['words'][10]: m['words'][10] + 20 * n_st]) + states
    d[11] = len(e3)
    e3 += bytes(e3[m['words'][11]: m['words'][11] + 32 * n_par]) + params
    d[6], d[7] = n_st + len(knobs), n_par + len(knobs)
    struct.pack_into('<14I', e3, m['off'], *d)
    struct.pack_into('<I', e3, 8, len(e3))
    if len(e3) > pa.E3_MAX:
        raise SystemExit(f'Entry 3 would be {len(e3):#x} bytes; its partition holds {pa.E3_MAX:#x}')
    return bytes(e3), n_par + 1, n_par


# ---------------------------------------------------------------- Entry 0

def e0_tables(e0):
    """(Table 2 address, count, Table 1 address, count, va -> file offset)."""
    import fair_costs
    A = pa.EFFECTS_E0
    segs = pa._parse_e0_segments_any(bytearray(e0))
    fo = lambda va, n=4: pa._e0_vaddr_to_foff(segs, va, n)
    t2 = struct.unpack_from('<I', e0, fo(A.TAB2_BASE_PTR))[0]
    counts = {pa._decode_thumb_movw(e0[fo(x):fo(x) + 4])[1] for x in A.TAB2_CNT_INSNS}
    assert len(counts) == 1, f'the Table 2 counts disagree: {counts}'
    t1, n1, _ = fair_costs.live_table(e0)
    return t2, counts.pop(), t1, n1, fo


def e0_rows(e0, name_idx):
    """(file offset of the Table 2 row's count triple, file offset of the Table 1 charge word)."""
    t2, n2, t1, n1, fo = e0_tables(e0)
    r2 = [fo(t2 + 44 * i + 24, 12) for i in range(n2) if struct.unpack_from('<I', e0, fo(t2 + 44 * i))[0] == name_idx]
    r1 = [fo(t1 + 12 * i + 8) for i in range(n1) if struct.unpack_from('<I', e0, fo(t1 + 12 * i))[0] == name_idx]
    assert len(r2) == 1 and len(r1) == 1, f'string {name_idx}: {len(r2)} Table 2 rows, {len(r1)} Table 1 rows'
    return r2[0], r1[0]


# ---------------------------------------------------------------- the whole patch

def patch(arc, log=print):
    e0 = bytearray(pa.get_entry_swapped(arc, 0))
    e3 = bytes(pa.get_entry_swapped(arc, 3))
    e4 = bytes(pa.get_entry_swapped(arc, 4))
    ents = l6ia.parse(arc)
    e2 = arc[ents[2]['payload_off']: ents[2]['payload_off'] + ents[2]['payload_len']]
    e2n, spans, syms, rec_addr = patch_e2(e2)
    for what, (lo, hi) in spans.items():
        log(f'[+] Entry 2: {what} at normal words {lo:#x}..{hi:#x}')
    log(f'[+] Entry 2: primitive {READER:#06x} @ {rec_addr:#x} enters {syms["ENTRY_2618"]:#x} (process, calls {ORIG:#x}) '
        f'and {syms["CTRL_2618"]:#x} (control, passes the rest to {ORIG_CTRL:#x}); {0x80000 - len(e2n)} bytes of Entry 2 left')
    info = pa.parse_entry3_full(e3)
    knobs, bool_src = knob_records(e3, info)
    log(f'[+] Entry 3: Gate\'s Off/On labels from {bool_src["name"]}\'s meta list; Threshold and Decay from {NOISE_GATE}')
    defaults = [(struct.unpack_from('<f', r, 28)[0], t) for r, _, t in knobs]   # Off, -48 dB, 0.5 s
    changes = []
    for name in MODELS:
        info = pa.parse_entry3_full(e3)
        m = pa.find_model(info, name)
        w4 = struct.unpack('<%dI' % (len(e4) // 4), e4)
        b = eb.blob(w4, m['blob_index'])
        readers = reader_slots(b, eb.blob(w4, 0))
        e3, first, old = e3_add_gate(e3, name, knobs)
        e4 = e4_replace_blob(e4, m['blob_index'], blob_add_gate(b, first, readers, defaults))
        r2, r1 = e0_rows(bytes(e0), m['words'][2])
        assert struct.unpack_from('<3I', e0, r2) == (old,) * 3, f'{name}: Table 2 counts {struct.unpack_from("<3I", e0, r2)}'
        struct.pack_into('<3I', e0, r2, *(old + 3,) * 3)
        cost = struct.unpack_from('<I', e0, r1)[0]
        struct.pack_into('<I', e0, r1, cost + GATE_COST * len(readers))
        changes.append((name, m['words'][2], r2, r1, old, cost, len(readers)))
        log(f'[+] {name}: Gate, Threshold, Decay on slots {first}..{first + 2} to {len(readers)} reader(s), '
            f'charge {cost} -> {cost + GATE_COST * len(readers)}')
    new, _, _ = l6ia.rebuild_archive(arc, {0: bytes(e0), 2: l6ia.swap32(e2n), 3: e3, 4: e4})
    return new, changes, spans, syms, rec_addr


# ---------------------------------------------------------------- checks

def dsp_checks(path, syms, rec_addr):
    """The gate in ssim, on the image's own Entry 2 (stock reader included)."""
    import ssim
    import dsp_opt_port as dop
    img = dop.Image(path)
    msgs, ok = [], True

    def say(cond, what):
        nonlocal ok
        ok &= bool(cond)
        msgs.append(('  ok   ' if cond else '  FAIL ') + what)

    rec = [img.ext.get(rec_addr + k, img.data.get(rec_addr + k)) for k in range(8)]
    say(rec[0] == READER and rec[5] == syms['ENTRY_2618'] and rec[4] == syms['CTRL_2618'],
        f'the image\'s registry record {rec_addr:#x} enters the gate ({rec[5]:#x}, {rec[4]:#x})')
    STATE, OUT, VAL, FRAME, RET = 0x7000, 0x7100, 0x7200, 0x6800, 0x90000
    secs, _ = sasm.assemble(f'.section pm {RET:#x}\n    RTS;\n.section pm {ORIG_CTRL:#x}\n    R0 = 0x777;\n    RTS;\n', 'stubs')
    STOCK_SETS = {0x22, 0x2C}            # M2 = M12 = 2: the stock reader sets them itself (as it sets L2 = 16, B12, I12)

    def sim():
        s = ssim.Sim()
        s.pm = dict(img.code)
        s.dm = dict(img.data)
        s.dm.update(img.ext)
        s.load(secs)
        for k, v in ((5, 0), (6, 1), (7, 0xFFFFFFFF), (13, 0), (14, 1), (15, 0)):
            s.u[0x20 + k] = v
        s.u[ssim.U_MODE1] = ssim.CBUFEN
        return s

    def ctrl(s, jack, pid, value):
        s.dm[STATE] = jack
        s.dm[STATE + 1] = STATE                 # R12's first word: the reader's state pointer
        s.dm[VAL] = value
        s.dm[FRAME - 1] = RET - 1               # the C return: I12 = DM(M7, I6), JUMP (M14, I12); RFRAME
        s.dm[FRAME] = FRAME
        s.u[4], s.u[8], s.u[12] = pid, VAL, STATE + 1
        s.u[0x16], s.u[0x17] = FRAME, FRAME - 2
        s.u[0] = 0x12345
        s.call(syms['CTRL_2618'], limit=10000)
        return s.u[0]

    def find_ring(jack):
        """Where the stock reader takes jack's 16 samples from: marked words through the bare reader."""
        s = sim()
        for a in range(0xE4400, 0xE4800):
            s.dm[a] = a
        s.dm[STATE] = jack
        s.u[0x10], s.u[0x40], s.u[0x12], s.u[0x42], s.u[0x32] = STATE, STATE, OUT, OUT, 0
        s.call(ORIG, limit=10000)
        got = [s.dm[OUT + k] for k in range(16)]
        assert got == list(range(got[0], got[0] + 16)), f'jack {jack}: the reader does not read 16 straight words'
        return got[0]
    ring = {j: find_ring(j) for j in JACKS}
    say(all(ring[j] == ring[4] + 16 * (j - 4) for j in JACKS), 'the stock reader takes jack j\'s samples from '
        + ', '.join(f'{ring[j]:#x}' for j in JACKS) + ' (16 words each)')

    def block(s, jack, samples):
        for k, x in enumerate(samples):
            s.dm[ring[jack] + k] = f2u(x)
        s.dm[STATE] = jack
        s.u[0x10], s.u[0x40] = STATE, STATE
        s.u[0x12], s.u[0x42], s.u[0x32] = OUT, OUT, 0
        keep = {k: s.u[k] for k in [*range(0x10, 0x14), *range(0x20, 0x30), ssim.U_MODE1]}
        s.call(syms['ENTRY_2618'], limit=10000)
        bad = [k for k, v in keep.items() if s.u[k] != v and k not in STOCK_SETS]
        assert not bad and not s.pcstk and not getattr(s, 'loopstk', []), f'registers or stacks changed: {bad}'
        return [u2f(s.dm[OUT + k]) for k in range(16)]

    rng = __import__('random').Random(69)
    hiss = lambda db: [rng.gauss(0, 10 ** (db / 20)) for _ in range(16)]

    # stock pass-through: the wrapper with no knobs, and with Gate Off, gives the reader's samples bit for bit
    s = sim()
    x = hiss(-45)
    y = block(s, 4, x)
    say([f2u(v) for v in y] == [f2u(v) for v in x], 'no knobs yet: the reader\'s samples pass bit for bit')
    for pid, v in ((GATE_PID + 1, f2u(-30.0)), (GATE_PID + 2, f2u(0.1)), (GATE_PID, 0)):
        ctrl(s, 4, pid, v)
    x = hiss(-45)
    say([f2u(v) for v in block(s, 4, x)] == [f2u(v) for v in x], 'Gate Off (Threshold and Decay set): bit for bit')

    # the control function: other pids reach the stock function with R4/R8/R12 as given
    s2 = sim()
    r = ctrl(s2, 4, 1, 4)
    say(r == 0x777 and s2.u[4] == 1 and s2.u[8] == VAL and s2.u[12] == STATE + 1,
        'pid 1 (the jack) goes to the stock control function, arguments untouched')
    for pid in (GATE_PID - 1, GATE_PID + 3):
        say(ctrl(sim(), 4, pid, 0) == 0x777, f'pid {pid} goes to the stock control function')
    say(ctrl(sim(), 4, GATE_PID, f2u(1.0)) == 0, 'pids 100..102 are kept and return 0')

    # threshold conversion: the table word against 2^(dB / 6.0206)
    s3 = sim()
    worst = 0.0
    for db in range(-96, 1, 3):
        ctrl(s3, 5, GATE_PID + 1, f2u(float(db)))
        lin = u2f(s3.dm[syms['G_TAB'] + 4 * 1] & 0x7FFFFFFF)
        worst = max(worst, abs(20 * math.log10(lin) - db))
    say(worst < 0.6, f'Threshold -96..0 dB: the linear threshold within {worst:.2f} dB')
    ctrl(s3, 5, GATE_PID, 0)
    say(s3.dm[syms['G_TAB'] + 4] >> 31 == 1, 'Gate Off sets the threshold word\'s sign')
    ctrl(s3, 5, GATE_PID + 1, f2u(-20.0))
    say(s3.dm[syms['G_TAB'] + 4] >> 31 == 1, 'a Threshold change while Off keeps it Off')
    ctrl(s3, 5, GATE_PID, f2u(1.0))
    say(s3.dm[syms['G_TAB'] + 4] >> 31 == 0, 'Gate On (a float 1.0) clears it')
    ctrl(s3, 5, GATE_PID, 0)
    ctrl(s3, 5, GATE_PID, 1)
    say(s3.dm[syms['G_TAB'] + 4] >> 31 == 0, 'Gate On (an integer 1) clears it')

    # the gate: On at -30 dB, decay 0.1 s: hiss at -45 dB closes to silence; a -10 dB tone passes; hiss again closes
    def run(decay, n_hiss=600):
        s = sim()
        for pid, v in ((GATE_PID + 1, f2u(-30.0)), (GATE_PID + 2, f2u(decay)), (GATE_PID, f2u(1.0))):
            ctrl(s, 6, pid, v)
        out = []
        for t in range(n_hiss):
            out.append(block(s, 6, hiss(-45)))
        tone = [0.316 * math.sin(2 * math.pi * 440 * (k + 16 * t) / 48000) for t in range(60) for k in range(16)]
        tout = [v for t in range(60) for v in block(s, 6, tone[16 * t: 16 * t + 16])]
        after = [block(s, 6, hiss(-45)) for _ in range(n_hiss)]
        return out, tone, tout, after

    def rms_db(xs):
        r = math.sqrt(sum(v * v for v in xs) / len(xs))
        return 20 * math.log10(r) if r > 0 else -999

    out, tone, tout, after = run(0.1)
    say(rms_db(out[-30:][0]) < -120 and all(v == 0 or abs(v) < 1e-7 for blk in out[-30:] for v in blk),
        f'Gate On, -30 dB: hiss at -45 dB closes ({rms_db([v for b in out[-30:] for v in b]):.0f} dB after 0.3 s)')
    gain = rms_db(tout[160:]) - rms_db(tone[160:])
    say(abs(gain) < 0.1, f'a -10 dB tone passes ({gain:+.3f} dB after 3 ms)')
    first = rms_db(tout[:16]) - rms_db(tone[:16])
    by3 = rms_db(tout[128:144]) - rms_db(tone[128:144])
    say(first > -20 and by3 > -1, f'it opens at once (first 0.33 ms {first:+.1f} dB, the 1 ms attack ramp) and is within 1 dB '
        f'by 2.7 ms ({by3:+.2f} dB)')
    steps = [abs(a - b) for a, b in zip(tout[1:], tout)]
    say(max(steps) < 0.1, f'no jump in the output as it opens (largest step {max(steps):.3f})')

    def close_ms(after):
        for t, blk in enumerate(after):
            if rms_db(blk) < -100:
                return t * 16 / 48
        return None
    fast = close_ms(after)
    say(fast is not None and fast < 300, f'Decay 0.1 s: closed after {fast} ms')
    _, _, _, after_slow = run(1.0, 1500)
    slow = close_ms(after_slow)
    say(slow is None or slow > 3 * fast, 'Decay 1 s: closes slower (' + (f'{slow} ms' if slow else 'still open after 500 ms') + ')')
    # stereo: each jack its own entry
    s4 = sim()
    for pid, v in ((GATE_PID + 1, f2u(-30.0)), (GATE_PID + 2, f2u(0.05)), (GATE_PID, f2u(1.0))):
        ctrl(s4, 4, pid, v)
    for _ in range(300):
        y4 = block(s4, 4, hiss(-45))
    x5 = hiss(-45)
    say(all(v == 0 or abs(v) < 1e-7 for v in y4) and [f2u(v) for v in block(s4, 5, x5)] == [f2u(v) for v in x5],
        'jack 4 gated, jack 5 (no knobs) passes: one entry a jack')
    return ok, msgs


def check_image(old_arc, new_arc, changes, spans, syms, rec_addr, path):
    po, pn = l6ia.parse(old_arc), l6ia.parse(new_arc)
    raw = lambda img, q, k: img[q[k]['payload_off']: q[k]['payload_off'] + q[k]['payload_len']]
    diff = [k for k in range(len(po)) if raw(old_arc, po, k) != raw(new_arc, pn, k)]
    msgs, ok = [], True

    def say(cond, what):
        nonlocal ok
        ok &= bool(cond)
        msgs.append(('  ok   ' if cond else '  FAIL ') + what)

    say(diff == [0, 2, 3, 4], f'only Entries 0, 2, 3 and 4 differ ({diff})')
    o0, n0 = bytes(pa.get_entry_swapped(old_arc, 0)), bytes(pa.get_entry_swapped(new_arc, 0))
    allowed = set(range(0, 0x34))
    for _, _, r2, r1, _, _, _ in changes:
        allowed |= set(range(r2, r2 + 12)) | set(range(r1, r1 + 4))
    d0 = [i for i in range(len(o0)) if o0[i] != n0[i]] if len(o0) == len(n0) else None
    say(d0 is not None and set(d0) <= allowed, 'Entry 0: only the 12 count triples, the 12 charge words and the header')
    for name, idx, r2, r1, old, cost, nr in changes:
        if struct.unpack_from('<3I', n0, r2) != (old + 3,) * 3 or struct.unpack_from('<I', n0, r1)[0] != cost + GATE_COST * nr:
            say(False, f'{name}: Entry 0 row')
    e2o, e2n = raw(old_arc, po, 2), raw(new_arc, pn, 2)
    ro, rn = ldr_records(e2o), ldr_records(e2n)
    say([r[1:] for r in rn[:len(ro)]] == [r[1:] for r in ro] and len(rn) == len(ro) + 3 and
        e2n[:ro[-1][0] * 4] == e2o[:ro[-1][0] * 4],
        'Entry 2: the base\'s stream unchanged, three loader records added before its end')
    new_spans = [b3_span(*r[1:]) for r in rn[len(ro):]]
    say(new_spans[0] == spans['gate code'] and new_spans[1] == spans['gate data'] and rn[-1][3] == rec_addr,
        'Entry 2: they write the gate\'s code, its data and the reader\'s registry record, nothing else')
    i3o, i3n = pa.parse_entry3_full(bytes(pa.get_entry_swapped(old_arc, 3))), pa.parse_entry3_full(bytes(pa.get_entry_swapped(new_arc, 3)))
    view = lambda info: [(m['name'], m['meta'], [(p['name'], p['type'], p['slot'], p['meta'], p['min'], p['max'], p['default'])
                                                 for p in m['params']]) for m in info['models'] if m['name'] not in MODELS]
    say(repr(view(i3o)) == repr(view(i3n)), f'Entry 3: the other {len(view(i3n))} models read the same')
    e4n = bytes(pa.get_entry_swapped(new_arc, 4))
    w4 = struct.unpack('<%dI' % (len(e4n) // 4), e4n)
    good = True
    for name in MODELS:
        mo, mn = pa.find_model(i3o, name), pa.find_model(i3n, name)
        ps = mn['params']
        good &= [p['name'] for p in ps] == [p['name'] for p in mo['params']] + ['Gate', 'Threshold', 'Decay']
        good &= [p['slot'] for p in ps] == list(range(1, len(ps) + 1))
        good &= ps[-3]['type'] == 1 and ps[-3]['meta'] == BOOL_LABELS and ps[-3]['default'] == 0.0
        good &= (ps[-2]['min'], ps[-2]['max'], ps[-2]['default']) == (-96.0, 0.0, -48.0)
        good &= ps[-1]['meta'].get('units') == 'sec' and ps[-1]['default'] == 0.5
        good &= not pa.pmap_slots_without_param(e4n, mn['blob_index'], ps)
        b = eb.blob(w4, mn['blob_index'])
        pm = b[b[6]: b[6] + b[7]]
        good &= pmap_sizes(pm) == pm[12:18]
        readers = reader_slots(b, eb.blob(w4, 0))
        nodes = [pm[pm[0] + 10 * k: pm[0] + 10 * k + 10] for k in range(pm[18])]
        wr = [(b[pm[nd[0]]: pm[nd[0]] + 2], pm[nd[0] + 1]) for nd in nodes if nd[3] == 1 and pm[nd[0] + 1] >= GATE_PID]
        good &= sorted(wr) == sorted(([1, s], GATE_PID + k) for s in readers for k in range(3))
    say(good, 'Entry 3/4: the 12 models have Gate (Off/On, Off), Threshold (-96..0, -48 dB), Decay (0.01..1, 0.5 s) '
              'on the next slots, each slot in the parameter map, each knob written to each return reader as pid 100..102')
    dok, dmsgs = dsp_checks(path, syms, rec_addr)
    ok &= dok
    return ok, msgs + dmsgs


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    base = os.path.abspath(sys.argv[1])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    new, changes, spans, syms, rec_addr = patch(arc)
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    back = pa.load_l6ia_from_any(out)[0]
    ok, msgs = check_image(arc, back, changes, spans, syms, rec_addr, out)
    ok &= 'ALL OK' in r.stdout and back == new
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print(('  ok   ' if back == new else '  FAIL ') + 'the packed .hxf unpacks to the written archive')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
