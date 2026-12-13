#!/usr/bin/env python3
"""fxeq_patch.py - a 10-band graphic EQ built into the FX Loop and Return blocks: ten band knobs (31.25 Hz .. 16 kHz,
+-15 dB, the stock 10 Band Graphic's) after each block's own, on what comes back from the loop (the return), before the
block's Return level and Mix. The Send and the dry signal are not touched. Stereo blocks filter each side on its own.
No on/off and no Level: every band at 0 dB (the default) passes the return bit for bit, and Return sets the level.

The same route as tools/fxgate_patch.py (HXtra's FX Loop gate method): the return reader's (primitive 0x2618's)
registry record enters src/sharc/fx_eq.asm, which runs what the record entered before (the gate's wrapper, or the stock
reader) and then the filters; the knobs reach it as pids 103..112 through writers in each model's parameter map.

What changes (base: a build.py image; the manifest says where Block 3 is free):
  Entry 2: fx_eq.asm (225 instructions, 542 data words: about 880 normal words) in the manifest's b3_free room, or, when
           that is too small (a build with NAM), in Block 2's gap 0xC6F00..0xC7674 below NAM's code (never written in
           the Probe's recordings; not yet played on the unit there), and primitive 0x2618's registry
           record entering it for its process code and its control function.
  Entry 4: each of the 12 models' blobs gets an input node per band, a root default (0 dB) for each, and writers
           handing each band to each of its return readers as pids 103..112.
  Entry 3: each model's parameters and states, copied to the end of Entry 3 with the stock 10 Band Graphic Mono's ten
           band records after them (same names, ranges, 0 dB defaults and screens; no new strings).
  Entry 0: each model's Table 2 row counts ten more parameters; its DSP charge (Table 1) rises by EQ_COST a reader.

Checks (on the written image): only Entries 0, 2, 3 and 4 differ; in Entry 0 only the 12 count triples, the 12 charge
words and the header; Entry 2 is the base's stream with the EQ's three loader records added before its end, landing
only in free room; every other model in Entry 3 reads the same; each new parameter has its slot in its blob's map and
each writer names a return reader; and, in ssim on the image's own Entry 2 (with what the EQ wraps replaced by a bare
return): 0 dB passes bit for bit, boosts and cuts match double-precision RBJ filters within 0.05 dB from 20 Hz to
20 kHz, the control function hands other pids on untouched and keeps the C-preserved registers, the process code keeps
I0..I3, M0..M15, MODE1 and the stacks, and jacks are independent. Every archive checksum holds (l6ia_verify).

usage: .venv/Scripts/python tools/fxeq_patch.py BASE.hxf --manifest build/<...>_manifest.json [--data-at LO,HI]
  --data-at: the EQ's data in normal words LO..HI (a spare slot's unused model area) rather than after its code
Writes build/<base>_FxEQ.hxf and checks it.
"""
import hashlib
import json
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
import fxgate_patch as fg  # noqa: E402

STOCK = fg.STOCK
ASM = os.path.join(ROOT, 'src', 'sharc', 'fx_eq.asm')
SUFFIX = '_FxEQ'
READER, MODELS, JACKS = fg.READER, fg.MODELS, fg.JACKS
EQ_PID = 103
EQ_MODEL = 'HD2_EQGraphic10BandMono'
NB = 10
EQ_COST = 140                   # Table 1 units a reader (75 a percent): ~2650 cycles a call with every band on
BANDS = [(31.25, 1.4), (63.5, 1.4), (125, 1.4), (250, 1.4), (500, 1.4), (1000, 1.4), (2000, 1.4), (4000, 1.4),
         (8000, 1.4), (12000, 0.707)]           # the stock 10 Band Graphic's (its blob's start-up values)
FS = 48000.0
B3, B3_END = 0xE0000, 0xE8000
f2u, u2f = fg.f2u, fg.u2f
# Block 2's gap: the stock boot stream's last Block 2 record ends at 0xC6F00 (a zero fill from 0xC6EF5), and NAM's
# code (48-bit 0xC4EF8, normal 0xC7674) is the first thing above it in a NAM build. Never written in the Probe's
# recordings (docs/dsp-heaps-findings.md). Used when the manifest's Block 3 room is too small (a NAM build).
B2 = 0xC0000
B2_GAP = (0xC6F00, 0xC7674)


DATA_AT = None                  # --data-at LO,HI: the EQ's data in these normal words instead of after its code (a
                                # spare slot's unused model area, e.g. fx.6's 0x9846F..0x98811 in Block 0)


class NoRoom(Exception):
    pass


def base_of_normal(normal):
    return B2 if B2 <= normal < 0xC8000 else B3


def base_of48(a48):
    return B2 if B2 <= a48 < 0xC5556 else B3


def nw(a48):
    """The normal word where 48-bit instruction address a48 starts (Block 2 or Block 3)."""
    b = base_of48(a48)
    return b + (a48 - b) * 3 // 2


def span(tag, cnt, addr):
    """The Block 2 or Block 3 normal words a loader record writes, or None elsewhere."""
    if tag == 5:
        return (nw(addr), nw(addr + ((cnt + 1) & ~1))) if (B2 <= addr < 0xC5556 or B3 <= addr < 0xE5556) else None
    if not (B2 <= addr < 0xC8000 or B3 <= addr < B3_END or (DATA_AT and DATA_AT[0] <= addr < DATA_AT[1])):
        return None
    if tag in (1, 2, 4, 10, 9):
        return addr, addr + cnt
    if tag == 3:
        return addr, addr + (cnt + 1) // 2
    return addr, addr + 2 * cnt


def code48(normal):
    """The first even 48-bit address at or after normal word `normal` of Block 2 or 3 (build_all.b3_code48)."""
    b = base_of_normal(normal)
    return b + (((normal - b) * 2 + 2) // 3 + 1 & ~1)


def k_words():
    out = []
    for f, q in BANDS:
        w = 2 * math.pi * f / FS
        out += [f2u(math.cos(w)), f2u(math.sin(w) / (2 * q))]
    return out


TAB_WORDS = 512                 # E_TAB: the jacks' band records, written by the control function before use


def assemble(dm, pm, prev, prev_ctrl, tab=None):
    """tab: E_TAB's address; None = at dm, with E_K and E_SAVE right after it (one data block, as before)."""
    src = open(ASM).read()
    tab, dm = (dm, dm + TAB_WORDS) if tab is None else (tab, dm)
    for k, v in (('PREV_ENTRY', f'{prev:#x}'), ('PREV_CTRL_FN', f'{prev_ctrl:#x}'), ('EQ_PID_BASE', str(EQ_PID)),
                 ('EQ_TAB_BASE', f'{tab:#x}'), ('EQ_DM_BASE', f'{dm:#x}'), ('EQ_PM_BASE', f'{pm:#x}'), ('K_WORDS', ', '.join(map(hex, k_words())))):
        src = src.replace(k, v)
    return sasm.assemble(src, 'fx_eq.asm')


# ---------------------------------------------------------------- Entry 2

def live_record(e2, pid):
    """Primitive pid's registry record as the DSP ends up with it: the table's, then every later INIT_L32 record
    writing over it (the gate's wrapper writes the reader's) applied in stream order."""
    table, _ = pa.sharc_prim_table(e2)
    a = table[pid]
    rec = list(pa.sharc_prim_record(e2, pid))
    w = struct.unpack('<%dI' % (len(e2) // 4), e2)
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag == 4 and addr != 0x200000:
            for k in range(cnt):
                if a <= addr + k < a + 8:
                    rec[addr + k - a] = w[i + 3 + k]
    return rec


def patch_e2(e2, free):
    """(Entry 2 with the EQ, {what: (lo, hi) normal words}, symbols, record address, what it wraps)."""
    rec = live_record(e2, READER)
    prev, prev_ctrl = rec[5], rec[4]
    lo, hi = free
    pm = code48(lo)
    secs, syms = assemble(0, pm, prev, prev_ctrl)          # sizes first
    n = len([s for s in secs if s.kind == 'pm'][0].words)
    n += n & 1
    dm = nw(pm + n)
    secs, syms = assemble(dm, pm, prev, prev_ctrl, tab=None if DATA_AT is None else DATA_AT[0])
    code = [s for s in secs if s.kind == 'pm']
    data = sorted([s for s in secs if s.kind == 'dm'], key=lambda s: s.addr)
    assert len(code) == 1 and len(data) == 2
    if DATA_AT is None:                                   # one block, as before
        assert data[0].addr + len(data[0].words) == data[1].addr
        data = [type('S', (), dict(addr=dm, words=data[0].words + data[1].words, kind='dm'))()]
        spans = {'EQ code': (nw(pm), nw(pm + n)), 'EQ data': (dm, dm + len(data[0].words))}
    else:                                                 # E_TAB in the window, E_K and E_SAVE after the code
        assert data[0].addr == DATA_AT[0] and data[1].addr == dm
        spans = {'EQ code': (nw(pm), nw(pm + n)), 'EQ table': (DATA_AT[0], DATA_AT[0] + len(data[0].words)),
                 'EQ data': (dm, dm + len(data[1].words))}
    if DATA_AT is not None:
        if spans['EQ table'][1] > DATA_AT[1]:
            raise SystemExit(f'fxeq_patch: the EQ data needs {len(data[0].words)} words; {DATA_AT[0]:#x}..{DATA_AT[1]:#x} is too small')
        for i, tag, cnt, addr in fg.ldr_records(e2):             # nothing of the base's loads into the window
            n_ = cnt if tag in (1, 2, 4, 10, 9) else (cnt + 1) // 2 if tag == 3 else 2 * cnt
            if tag not in (1, 5) and addr < DATA_AT[1] and DATA_AT[0] < addr + n_:   # a zero fill (the heap's) is
                                                                         # fine: the EQ's records come after it
                raise SystemExit(f'fxeq_patch: the base loads {addr:#x} (word {i}, tag {tag}) inside --data-at')
    elif spans['EQ data'][1] > hi:
        raise NoRoom(f'the EQ needs normal words {lo:#x}..{spans["EQ data"][1]:#x}, but the free room ends at {hi:#x}')
    if spans['EQ code'][1] > hi:
        raise NoRoom(f'the EQ code needs normal words {lo:#x}..{spans["EQ code"][1]:#x}, but the free room ends at {hi:#x}')
    for i, tag, cnt, addr in fg.ldr_records(e2):
        sp = span(tag, cnt, addr)
        for what, (a, b) in spans.items():
            if DATA_AT is not None and what == 'EQ table' and tag == 1:   # the heap's zero fill, before the EQ's records
                continue
            if sp and sp[0] < b and a < sp[1]:
                raise SystemExit(f'fxeq_patch: {what} {a:#x}..{b:#x} overlaps the base\'s loader record at word {i} '
                                 f'({addr:#x}, tag {tag}): the manifest\'s b3_free is not free in this image')
    if prev in (syms['ENTRY_EQ'],) or prev_ctrl == syms['CTRL_EQ']:
        raise SystemExit('fxeq_patch: the reader already enters the EQ')
    table, _ = pa.sharc_prim_table(e2)
    new_rec = list(rec)
    new_rec[5], new_rec[4] = syms['ENTRY_EQ'], syms['CTRL_EQ']
    ldr = pa.pack_init_l48(pm, code[0].words) + sum((data_ldr(d.addr, d.words) for d in data), []) + \
        pa.pack_init_l32(table[READER], new_rec)
    return pa.inject_sharc_ldr_blocks(e2, ldr), spans, syms, table[READER], (prev, prev_ctrl)


def data_ldr(addr, words, min_run=8):
    """Loader records for data words: runs of at least min_run zeros as zero fills (tag 1, no payload: the stack-free
    state tables are 522 of the EQ's 542 words), the rest as INIT_L32. Keeps Entry 2 under its 512 KiB partition."""
    out, i, n = [], 0, len(words)
    while i < n:
        j = i
        while j < n and words[j] == 0:
            j += 1
        if j - i >= min_run or (j == n and j > i):
            out += [1, j - i, addr + i]
            i = j
            continue
        j = i
        while j < n:
            z = j
            while z < n and words[z] == 0:
                z += 1
            if z - j >= min_run or z == n and z > j:
                break
            j = z + 1 if z == j else z
        out += pa.pack_init_l32(addr + i, words[i:j])
        i = j
    return out


# ---------------------------------------------------------------- Entry 3

def knob_records(e3, info):
    """[(param record bytes, state name index, type)] for the ten bands, from the stock 10 Band Graphic Mono."""
    m = pa.find_model(info, EQ_MODEL)
    ps = m['params'][:NB]
    assert [p['name'] for p in ps] == ['31p25Hz', '62p5Hz', '125Hz', '250Hz', '500Hz', '1kHz', '2kHz', '4kHz', '8kHz',
                                       '16kHz'], [p['name'] for p in ps]
    out = []
    for k, p in enumerate(ps):
        assert p['type'] == 3 and (p['min'], p['max'], p['default']) == (-15.0, 15.0, 0.0), p
        st = struct.unpack_from('<5I', e3, m['words'][10] + 20 * k)
        assert info['strings'][st[2]] == p['name'] + 'State' and st[4] == k
        out.append((bytearray(e3[p['off']: p['off'] + 32]), st[2], 3))
    return out


# ---------------------------------------------------------------- the whole patch

def patch(arc, free, log=print):
    e0 = bytearray(pa.get_entry_swapped(arc, 0))
    e3 = bytes(pa.get_entry_swapped(arc, 3))
    e4 = bytes(pa.get_entry_swapped(arc, 4))
    ents = l6ia.parse(arc)
    e2 = arc[ents[2]['payload_off']: ents[2]['payload_off'] + ents[2]['payload_len']]
    try:
        e2n, spans, syms, rec_addr, prev = patch_e2(e2, free)
    except NoRoom as why:
        log(f'[+] Entry 2: Block 3 is too full ({why}); using Block 2\'s gap {B2_GAP[0]:#x}..{B2_GAP[1]:#x}')
        try:
            e2n, spans, syms, rec_addr, prev = patch_e2(e2, B2_GAP)
        except NoRoom as why2:
            raise SystemExit(f'fxeq_patch: no room in Block 3 or in Block 2\'s gap ({why2})')
    for what, (lo, hi) in spans.items():
        log(f'[+] Entry 2: {what} at normal words {lo:#x}..{hi:#x}')
    log(f'[+] Entry 2: primitive {READER:#06x} @ {rec_addr:#x} enters {syms["ENTRY_EQ"]:#x} (process, calls {prev[0]:#x}) '
        f'and {syms["CTRL_EQ"]:#x} (control, passes the rest to {prev[1]:#x}); {0x80000 - len(e2n)} bytes of Entry 2 left')
    knobs = knob_records(e3, pa.parse_entry3_full(e3))
    names = tuple(info_name for info_name in ('31p25Hz', '62p5Hz', '125Hz', '250Hz', '500Hz', '1kHz', '2kHz', '4kHz',
                                              '8kHz', '16kHz'))
    defaults = [(0.0, 3)] * NB
    changes = []
    for name in MODELS:
        info = pa.parse_entry3_full(e3)
        m = pa.find_model(info, name)
        w4 = struct.unpack('<%dI' % (len(e4) // 4), e4)
        b = eb.blob(w4, m['blob_index'])
        readers = fg.reader_slots(b, eb.blob(w4, 0))
        e3, first, old = fg.e3_add_gate(e3, name, knobs, names=names)
        e4 = fg.e4_replace_blob(e4, m['blob_index'], fg.blob_add_gate(b, first, readers, defaults, pid0=EQ_PID))
        r2, r1 = fg.e0_rows(bytes(e0), m['words'][2])
        assert struct.unpack_from('<3I', e0, r2) == (old,) * 3, f'{name}: Table 2 counts {struct.unpack_from("<3I", e0, r2)}'
        struct.pack_into('<3I', e0, r2, *(old + NB,) * 3)
        cost = struct.unpack_from('<I', e0, r1)[0]
        struct.pack_into('<I', e0, r1, cost + EQ_COST * len(readers))
        changes.append((name, m['words'][2], r2, r1, old, cost, len(readers)))
        log(f'[+] {name}: ten bands on slots {first}..{first + NB - 1} to {len(readers)} reader(s), '
            f'charge {cost} -> {cost + EQ_COST * len(readers)}')
    new, _, _ = l6ia.rebuild_archive(arc, {0: bytes(e0), 2: l6ia.swap32(e2n), 3: e3, 4: e4})
    return new, changes, spans, syms, rec_addr, prev


# ---------------------------------------------------------------- checks

def ref_response(gains, n):
    """Impulse response of the ten RBJ filters in double precision."""
    import numpy as np
    x = np.zeros(n)
    x[0] = 1.0
    for (f, q), g in zip(BANDS, gains):
        if g == 0:
            continue
        A = 10 ** (g / 40)
        w = 2 * math.pi * f / FS
        c, al = math.cos(w), math.sin(w) / (2 * q)
        if f == 12000:
            t = 2 * math.sqrt(A) * al
            b = [A * ((A + 1) + (A - 1) * c + t), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - t)]
            a = [(A + 1) - (A - 1) * c + t, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - t]
        else:
            b = [1 + al * A, -2 * c, 1 - al * A]
            a = [1 + al / A, -2 * c, 1 - al / A]
        y = np.zeros(n)
        x1 = x2 = y1 = y2 = 0.0
        for i in range(n):
            y[i] = (b[0] * x[i] + b[1] * x1 + b[2] * x2 - a[1] * y1 - a[2] * y2) / a[0]
            x2, x1, y2, y1 = x1, x[i], y1, y[i]
        x = y
    return x


def dsp_checks(path, syms, rec_addr, prev):
    """The EQ in ssim, on the image's own Entry 2, with what it wraps (prev) replaced by a bare return."""
    import numpy as np
    import ssim
    import dsp_opt_port as dop
    img = dop.Image(path)
    msgs, ok = [], True

    def say(cond, what):
        nonlocal ok
        ok &= bool(cond)
        msgs.append(('  ok   ' if cond else '  FAIL ') + what)

    rec = [img.ext.get(rec_addr + k, img.data.get(rec_addr + k)) for k in range(8)]
    say(rec[0] == READER and rec[5] == syms['ENTRY_EQ'] and rec[4] == syms['CTRL_EQ'],
        f'the image\'s registry record {rec_addr:#x} enters the EQ ({rec[5]:#x}, {rec[4]:#x})')
    STATE, OUT, VAL, FRAME, RET = 0x7000, 0x7100, 0x7200, 0x6800, 0x90000
    stubs, _ = sasm.assemble(f'.section pm {RET:#x}\n    RTS;\n.section pm {prev[0]:#x}\n    RTS;\n'
                             f'.section pm {prev[1]:#x}\n    R0 = 0x777;\n    RTS;\n', 'stubs')

    def sim():
        s = ssim.Sim()
        s.pm = dict(img.code)
        s.dm = dict(img.data)
        s.dm.update(img.ext)
        s.load(stubs)
        for k, v in ((5, 0), (6, 1), (7, 0xFFFFFFFF), (13, 0), (14, 1), (15, 0)):
            s.u[0x20 + k] = v
        s.u[ssim.U_MODE1] = ssim.CBUFEN
        return s

    def ctrl(s, jack, pid, value):
        s.dm[STATE] = jack
        s.dm[STATE + 1] = STATE
        s.dm[VAL] = value
        s.dm[FRAME - 1] = RET - 1
        s.dm[FRAME] = FRAME
        s.u[4], s.u[8], s.u[12] = pid, VAL, STATE + 1
        s.u[0x16], s.u[0x17] = FRAME, FRAME - 2
        keep = {r: s.u[r] for r in (3, 5, 6, 7, 9, 10, 11, 13, 14, 15)}
        s.u[0] = 0x12345
        s.call(syms['CTRL_EQ'], limit=20000)
        assert all(s.u[r] == v for r, v in keep.items()), 'the control function changed a C-preserved register'
        return s.u[0]

    def block(s, jack, xs):
        for k, x in enumerate(xs):
            s.dm[OUT + k] = f2u(x)
        s.dm[STATE] = jack
        s.u[0x10], s.u[0x40] = STATE, STATE
        s.u[0x12], s.u[0x42], s.u[0x32] = OUT, OUT, 0
        keep = {k: s.u[k] for k in [*range(0x10, 0x14), *range(0x20, 0x30), ssim.U_MODE1]}
        c0 = s.cycles
        s.call(syms['ENTRY_EQ'], limit=100000)
        bad = [k for k, v in keep.items() if s.u[k] != v]
        assert not bad and not s.pcstk and not getattr(s, 'loopstk', []), f'registers or stacks changed: {bad}'
        return [u2f(s.dm[OUT + k]) for k in range(16)], s.cycles - c0

    rng = np.random.default_rng(69)
    x = [float(np.float32(v)) for v in rng.normal(0, 0.1, 16)]
    bits = lambda v: [f2u(t) for t in v]
    s = sim()
    y, _ = block(s, 4, x)
    say(bits(y) == bits(x), 'no knobs yet: the return passes bit for bit')
    for k in range(NB):
        ctrl(s, 4, EQ_PID + k, f2u(0.0))
    y, _ = block(s, 4, x)
    say(bits(y) == bits(x), 'every band 0 dB: the return passes bit for bit')
    others = [ctrl(sim(), 4, p, f2u(1.0)) for p in (1, 2, 100, 101, 102, EQ_PID - 1, EQ_PID + NB)]
    say(others == [0x777] * len(others) and ctrl(sim(), 4, EQ_PID, f2u(3.0)) == 0,
        'pids outside 103..112 (the block\'s own and the gate\'s) go on to the wrapped control function; bands return 0')
    N = 16 * 1500
    worst = 0
    for what, gains in (('all +15 dB', [15.0] * NB), ('all -15 dB', [-15.0] * NB), ('alternating +-12 dB', [12, -12] * 5),
                        ('mixed', [3, -6, 1.5, 0, -2, 4, 0, -15, 9, 6])):
        s = sim()
        for k, g in enumerate(gains):
            ctrl(s, 6, EQ_PID + k, f2u(float(g)))
        imp = [1.0] + [0.0] * (N - 1)
        out = []
        for b in range(N // 16):
            y, cyc = block(s, 6, imp[16 * b: 16 * b + 16])
            out += y
            worst = max(worst, cyc)
        H, R = np.fft.rfft(out), np.fft.rfft(ref_response([float(g) for g in gains], N))
        fr = np.fft.rfftfreq(N, 1 / FS)
        sel = (fr >= 20) & (fr <= 20000)
        err = np.max(np.abs(20 * np.log10(np.abs(H[sel])) - 20 * np.log10(np.abs(R[sel]))))
        say(err < 0.05, f'{what}: within {err:.3f} dB of double-precision RBJ filters, 20 Hz..20 kHz')
    say(worst <= 2800, f'at most {worst} cycles a call (every band on)')
    s = sim()
    ctrl(s, 5, EQ_PID + 5, f2u(12.0))
    y4, _ = block(s, 4, x)
    y3, _ = block(s, 3, x)
    say(bits(y4) == bits(x) and bits(y3) == bits(x), 'a band set on jack 5 leaves jack 4 flat; jack 3 (no return) is never filtered')
    return ok, msgs


def check_image(old_arc, new_arc, changes, spans, syms, rec_addr, prev, path):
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
        if struct.unpack_from('<3I', n0, r2) != (old + NB,) * 3 or struct.unpack_from('<I', n0, r1)[0] != cost + EQ_COST * nr:
            say(False, f'{name}: Entry 0 row')
    e2o, e2n = raw(old_arc, po, 2), raw(new_arc, pn, 2)
    ro, rn = fg.ldr_records(e2o), fg.ldr_records(e2n)
    say([r[1:] for r in rn[:len(ro)]] == [r[1:] for r in ro] and len(rn) >= len(ro) + 3 and
        e2n[:ro[-1][0] * 4] == e2o[:ro[-1][0] * 4],
        f'Entry 2: the base\'s stream unchanged, {len(rn) - len(ro)} loader records added before its end')
    new_spans = [span(*r[1:]) for r in rn[len(ro):]]
    data_spans = new_spans[1:-1]
    want = [spans[k] for k in ('EQ table', 'EQ data') if k in spans]    # each block written whole, in order
    groups, cur = [], None
    for sp in data_spans:
        if sp and cur and cur[1] == sp[0]:
            cur = (cur[0], sp[1])
        else:
            cur = sp and (sp[0], sp[1])
            groups.append(cur)
        groups[-1] = cur
    say(new_spans[0] == spans['EQ code'] and data_spans and groups == want and rn[-1][3] == rec_addr,
        'Entry 2: they write the EQ\'s code, its data (zero runs as zero fills) and the reader\'s registry record, '
        'nothing else')
    i3o = pa.parse_entry3_full(bytes(pa.get_entry_swapped(old_arc, 3)))
    i3n = pa.parse_entry3_full(bytes(pa.get_entry_swapped(new_arc, 3)))
    view = lambda info: [(m['name'], m['meta'], [(p['name'], p['type'], p['slot'], p['meta'], p['min'], p['max'], p['default'])
                                                 for p in m['params']]) for m in info['models'] if m['name'] not in MODELS]
    say(repr(view(i3o)) == repr(view(i3n)), f'Entry 3: the other {len(view(i3n))} models read the same')
    e4n = bytes(pa.get_entry_swapped(new_arc, 4))
    w4 = struct.unpack('<%dI' % (len(e4n) // 4), e4n)
    band_names = [p['name'] for p in pa.find_model(i3o, EQ_MODEL)['params'][:NB]]
    good = True
    for name in MODELS:
        mo, mn = pa.find_model(i3o, name), pa.find_model(i3n, name)
        ps = mn['params']
        good &= [p['name'] for p in ps] == [p['name'] for p in mo['params']] + band_names
        good &= [p['slot'] for p in ps] == list(range(1, len(ps) + 1))
        good &= all((p['type'], p['min'], p['max'], p['default']) == (3, -15.0, 15.0, 0.0) for p in ps[-NB:])
        good &= not pa.pmap_slots_without_param(e4n, mn['blob_index'], ps)
        b = eb.blob(w4, mn['blob_index'])
        pm = b[b[6]: b[6] + b[7]]
        good &= fg.pmap_sizes(pm) == pm[12:18]
        readers = fg.reader_slots(b, eb.blob(w4, 0))
        nodes = [pm[pm[0] + 10 * k: pm[0] + 10 * k + 10] for k in range(pm[18])]
        wr = [(b[pm[nd[0]]: pm[nd[0]] + 2], pm[nd[0] + 1]) for nd in nodes if nd[3] == 1 and pm[nd[0] + 1] >= EQ_PID]
        good &= sorted(wr) == sorted(([1, s], EQ_PID + k) for s in readers for k in range(NB))
    say(good, 'Entry 3/4: the 12 models have the ten bands (-15..+15 dB, 0 dB) on the next slots, each slot in the '
              'parameter map, each band written to each return reader as pid 103..112')
    dok, dmsgs = dsp_checks(path, syms, rec_addr, prev)
    ok &= dok
    return ok, msgs + dmsgs


def main():
    global DATA_AT
    argv = sys.argv[1:]
    if len(argv) == 5 and argv[3] == '--data-at':
        DATA_AT = tuple(int(v, 0) for v in argv[4].split(','))
        argv = argv[:3]
    if len(argv) != 3 or argv[1] != '--manifest':
        sys.exit(__doc__)
    base = os.path.abspath(argv[0])
    man = json.load(open(os.path.join(ROOT, argv[2]) if not os.path.isabs(argv[2]) else argv[2]))
    if 'b3_free' not in man:
        sys.exit('fxeq_patch: the manifest has no b3_free (rebuild with this build_all.py)')
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    new, changes, spans, syms, rec_addr, prev = patch(arc, man['b3_free'])
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    back = pa.load_l6ia_from_any(out)[0]
    ok, msgs = check_image(arc, back, changes, spans, syms, rec_addr, prev, out)
    ok &= 'ALL OK' in r.stdout and back == new
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print(('  ok   ' if back == new else '  FAIL ') + 'the packed .hxf unpacks to the written archive')
    print('\n'.join(msgs))
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
