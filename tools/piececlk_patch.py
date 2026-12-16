#!/usr/bin/env python3
"""piececlk_patch.py - a MEASURING image: time chosen DSP pieces on the unit (src/sharc/piece_clk.asm).

usage: python tools/piececlk_patch.py IMAGE.hxf --models HD2_AmpUSDoubleNrm,HD2_AmpBrit2203
       python tools/piececlk_patch.py --show REC.wav            (decode: tools/dsp_mem.py's Mem frames)

The dispatcher's piece call "CALL (M15,I15) (DB);" (0x8cb3d) becomes "CALL PC_HOOK (DB);" (the delay slots load the piece's I1/I2). The hook stamps EMUCLK around the
piece and keeps, for each process entry in its table (the given models' pieces), {entry, calls, S} with S/32 a
running mean of the call's cycles. The hook's code and table go in Click's Block 3 room (as fxgate_patch.py's gate,
so not with --fx-gate). The Probe's Mode Mem page table (hostprobe_kernel.py PAGES, a data table in the image) is
rewritten to read the hook's table instead, so no Probe rebuild is needed. Checks, in ssim: the hook around a piece
leaves every memory word and register the piece leaves (its own DM words apart), and adds the call to its entry.
"""
import os, sys, struct, json, hashlib, collections

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're'),
                os.path.join(ROOT, 'effects', 'hostprobe', 'sharc')]
import patch_amp as pa, l6ia, sasm
import fxgate_patch as fg

ASM = os.path.join(ROOT, 'src', 'sharc', 'piece_clk.asm')
CALL_AT = 0x8cb3d
CALL_WORD = 0x08bffc000000          # CALL (M15,I15) (DB): delayed; its two delay slots load the piece's I1 and I2
PAGE_WORDS = 26
DM_BASE = int(os.environ.get("PIECECLK_DM", "0xC7200"), 0)   # Block 2 gap, above kernel data moved to 0xC6F00..
INNER_AT, INNER_WORD, INNER_MARK = 0x8e26c, 0x08bfe4000000, 0x8cd46   # 0x800's call of its shaper helper: CALL (M12,I15) (DB)


CLAIM = bool(os.environ.get('PIECECLK_CLAIM'))   # slots claimed at run time by the first piece that hashes there


def pick_shift(entries):
    """(shift, bits): the fewest slot bits, then the lowest shift, that give each entry its own slot."""
    if CLAIM:
        return 0, 7                      # 128 slots: 384 words, 15 of the Probe's 16 pages
    for bits in (6, 7, 8):
        for sh in range(0, 20):
            if len({(e >> sh) & ((1 << bits) - 1) for e in entries}) == len(entries):
                return sh, bits
    raise SystemExit(f'piececlk_patch: no slot field gives the {len(entries)} entries a slot each')


def source(dm, pm, entries):
    src = open(ASM).read()
    if INNER_MARK in entries:
        sh, bits = pick_shift(entries)
        src = src.replace('PC_INSLOT', str((INNER_MARK >> sh) & ((1 << bits) - 1)))
        if os.environ.get('PIECECLK_INNER_ONLY'):   # the dispatcher stays stock: only the inner timer
            a, b = src.index('PC_HOOK:\n'), src.index('// PC_HOOK2:')
            src = src[:a] + src[b:]
    else:
        src = src[:src.index('// PC_HOOK2:')]
    if os.environ.get('PIECECLK_NOP'):     # bisect: the hook only jumps to the piece (no timing, no table)
        hdr = src[:src.index('.section pm PC_PM_BASE')]
        src = hdr + '.section pm PC_PM_BASE\nPC_HOOK:\n    JUMP (M15, I15);\n'
    if CLAIM:
        old = '''    R1 = DM(0, I4);
    R0 = I15;
    COMP(R0, R1);
    IF NE JUMP pc_plain;                // not a timed piece
'''
        assert src.count(old) == 1
        src = src.replace(old, '''    R0 = I15;
    R1 = 0x8cb00;
    COMP(R0, R1);
    IF LT JUMP pc_go;
    R1 = 0x8cc00;
    COMP(R0, R1);
    IF LT JUMP pc_plain;                // the dispatcher's own runners (0x8cb00..0x8cbff): untimed, so the pieces they run are timed
pc_go:
    R1 = DM(0, I4);
    R1 = PASS R1;
    IF NE JUMP pc_have;
    DM(0, I4) = R0;                     // an empty slot: this piece claims it
    R1 = R0;
pc_have:
    COMP(R0, R1);
    IF NE JUMP pc_plain;                // another piece has the slot: untimed
''')
    sh, bits = pick_shift(entries)
    return src.replace('PC_DM_BASE', f'{dm:#x}').replace('PC_PM_BASE', f'{pm:#x}').replace(
        'PC_SHIFT:6', f'{sh}:{bits}').replace('PC_TABWORDS', str(3 << bits))


def model_entries(e2, models):
    from fw import effects as FE
    from graphs import Graphs
    G = Graphs(FE)
    NC = G.b0[0x0f]
    tab, _ = pa.sharc_prim_table(e2)
    out = collections.OrderedDict()
    for M in models:
        def walk(c):
            for r in G.members(c):
                if r[6] < 0x600000:
                    if r[6] in tab:
                        e = pa.sharc_prim_record(e2, r[6])[5]
                        out.setdefault(e, set()).add(r[6])
                elif 0x600000 <= r[6] < 0x600000 + NC:
                    walk(r[6])
        walk(G.root(M))
    return out


def page_table_words(pages):
    return [v for p in pages for v in p]


def code_of(e2):
    import dsp_opt_port as dop
    w, blocks = dop.stream_blocks(e2)
    code = {}
    for blk in blocks:
        if blk[1] == 0:
            break
        if blk[1] in (5, 2):
            for a, v in dop.block_units(w, blk):
                code[a] = v
    return code


def patch(arc, models, log=print):
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    ent = model_entries(e2, models)
    if os.environ.get('PIECECLK_ENTRIES'):       # time these code addresses instead: our kernels are called at their own
        ent = collections.OrderedDict(              # address (the build's "instructions at"), not their record's entry
            (int(x, 0), ['kernel']) for x in os.environ['PIECECLK_ENTRIES'].split(','))
    if os.environ.get('PIECECLK_ONLY'):          # time only these entries (fewer Probe pages)
        keep = {int(x, 0) for x in os.environ['PIECECLK_ONLY'].split(',')}
        ent = collections.OrderedDict((k, v) for k, v in ent.items() if k in keep)
    inner = bool(os.environ.get('PIECECLK_INNER'))
    if inner:
        ent[INNER_MARK] = ['inner']
    entries = list(ent)
    code0 = code_of(e2)
    if code0.get(CALL_AT) != CALL_WORD:
        raise SystemExit(f'piececlk_patch: {CALL_AT:#x} holds {code0.get(CALL_AT, 0):#014x}, not the stock CALL (M15,I15)')
    _, pm = fg.place(e2)
    dm = DM_BASE                       # Block 2's gap (free in a no-NAM image: no loader record writes there)
    for i, tag, cnt, addr in fg.ldr_records(e2):
        if tag == 5:
            continue
        lo = addr
        hi = addr + (cnt if tag in (1, 2, 4, 10, 9) else (cnt + 1) // 2 if tag == 3 else 2 * cnt)
        if lo < dm + 0x400 and dm < hi:
            raise SystemExit(f'piececlk_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) writes into {dm:#x}..')
    secs, syms = sasm.assemble(source(dm, pm, entries), 'piece_clk.asm')
    code = [s_ for s_ in secs if s_.kind == 'pm'][0]
    data = [s_ for s_ in secs if s_.kind == 'dm'][0]
    n = len(code.words) + (len(code.words) & 1)
    if pm + n > fg.B3_END48:
        raise SystemExit(f'piececlk_patch: {n} instructions at {pm:#x} run past Block 3')
    if len(data.words) > 0x400:
        raise SystemExit(f'piececlk_patch: {len(data.words)} data words: more than the 0x400 checked')
    tab = syms['PC_TAB']
    dwords = list(data.words)
    sh, bits = pick_shift(entries)
    slot = {en: (en >> sh) & ((1 << bits) - 1) for en in entries}
    for en in ([] if CLAIM else entries):
        dwords[tab - dm + 3 * slot[en]] = en
    if CLAIM:
        slot = {en: (en >> sh) & ((1 << bits) - 1) for en in entries}
        slot[None] = (1 << bits) - 1     # the pages cover the whole table
    only_inner = bool(os.environ.get('PIECECLK_INNER_ONLY'))
    hook = CALL_WORD if only_inner else \
        sasm.assemble(f'.section pm {CALL_AT:#x}\n    CALL {syms["PC_HOOK"]:#x} (DB);\n', 'hook')[0][0].words[0]
    from hostprobe_kernel import PAGES
    old = page_table_words(PAGES)
    pages = [(tab + PAGE_WORDS * i, 1) for i in range((3 * max(slot.values()) + 3 + PAGE_WORDS - 1) // PAGE_WORDS)]
    pages = (pages * (len(PAGES) // len(pages) + 1))[:len(PAGES)]
    new = page_table_words(pages)
    w = list(struct.unpack('<%dI' % (len(e2) // 4), e2))
    at = [i for i in range(len(w) - len(old)) if w[i:i + len(old)] == old]
    if len(at) != 1:
        raise SystemExit(f'piececlk_patch: the Probe\'s page table found {len(at)} times in Entry 2 (need 1)')
    if not os.environ.get('PIECECLK_MIN'):    # bisect: leave the Probe's page table as it is
        w[at[0]:at[0] + len(old)] = new
    # the dispatcher's call: edited in the loader block that loads it, in place (as dsp_opt_apply.py edits Block 0;
    # a new 48-bit record into Block 0's code silenced the unit, 2026-12-13)
    import dsp_opt_apply as doa
    _, own = doa.owners(e2)
    if not only_inner:
        doa.set_pm(w, own, CALL_AT, hook)
    if inner:
        if code0.get(INNER_AT) != INNER_WORD:
            raise SystemExit(f'piececlk_patch: {INNER_AT:#x} holds {code0.get(INNER_AT, 0):#014x}, not CALL (M12,I15) (DB)')
        hook2 = sasm.assemble(f'.section pm {INNER_AT:#x}\n    CALL {syms["PC_HOOK2"]:#x} (DB);\n', 'h2')[0][0].words[0]
        doa.set_pm(w, own, INNER_AT, hook2)
    e2b = struct.pack('<%dI' % len(w), *w)
    ldr = pa.pack_init_l48(pm, code.words) + ([] if os.environ.get('PIECECLK_MIN') else pa.pack_init_l32(dm, dwords))
    e2n = pa.inject_sharc_ldr_blocks(e2b, ldr)
    log(f'hook {len(code.words)} instructions at {pm:#x}, data {len(dwords)} words at {dm:#x} (table {tab:#x}, '
        f'{len(entries)} entries); {CALL_AT:#x} -> {"stock" if only_inner else hex(syms["PC_HOOK"])}; Probe pages -> the table: {pages[:3]}')
    new_arc, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    return new_arc, syms, entries, ent, dict(dm=dm, pm=pm, code=code.words, data=dwords, hook=hook, pages=pages, slot=slot, inner=inner)


def checks(new_path, syms, entries, info):
    """In ssim, from the patched image: the hook around each entry against the entry alone."""
    import dsp_opt_port as dop, dsp_opt_prove as P
    img = dop.Image(new_path)
    msgs, ok = [], True
    entries = [e for e in entries if e != INNER_MARK]
    def say(c, m):
        nonlocal ok
        ok &= c
        msgs.append(('  ok   ' if c else '  FAIL ') + m)
    say(img.code.get(CALL_AT) == info['hook'], f'{CALL_AT:#x} is {"the stock call" if "PC_HOOK" not in syms else "CALL PC_HOOK"} in the image')
    say(img.code.get(CALL_AT - 1) == dop.Image(fg.STOCK).code.get(CALL_AT - 1), f'{CALL_AT - 1:#x} unchanged')
    say(all(img.code.get(info['pm'] + i) == v for i, v in enumerate(info['code'])), 'the hook\'s code is in the image')
    say(all(img.data.get(info['dm'] + i) == v for i, v in enumerate(info['data'])), 'the hook\'s table is in the image')
    own = set(range(info['dm'], info['dm'] + len(info['data'])))
    tab = syms['PC_TAB']
    hook = syms.get('PC_HOOK')
    if hook is None:
        entries = []

    def stack(sim):                     # the C stack below the caller's I7: the frames, and the pieces' own scratch
        i7 = sim.u[0x17]
        return set(range(i7 - 512, i7 + 1))

    def compare(a, b, extra_regs=()):
        wa = (a.written | b.written) - own - stack(a)
        dmem = [hex(x) for x in sorted(wa) if a.rd(x) != b.rd(x)]
        keep = [hex(c) for c in range(len(a.u)) if c not in (0x69, 0x6A, *extra_regs) and a.u[c] != b.u[c]]
        return dmem, keep

    bad = []
    for k, en in enumerate(entries):
        for seed in (1, 2):
            a = P.make_sim(img, {}, seed, en)
            ra = P.run(a, en, 3_000_000)
            b = P.make_sim(img, {}, seed, hook)
            b.u[0x10 + 15] = b.u[0x40 + 15] = en           # I15 = the piece, as the dispatcher sets it
            i7 = b.u[0x17]
            rb = P.run(b, hook, 3_000_000)
            if ra[0] != 'ok' or rb[0] != 'ok':
                bad.append((hex(en), seed, ra[0], rb[0], str(rb[1])[:60]))
                continue
            dmem, keep = compare(a, b)
            calls, S = b.rd(tab + 3 * info['slot'][en] + 1), b.rd(tab + 3 * info['slot'][en] + 2)
            if dmem or keep or b.u[0x17] != i7 or calls != 1 or not (a.cycles <= S <= a.cycles + 40):
                bad.append((hex(en), seed, dmem[:4], keep[:6], calls, S, a.cycles))
    say(not bad, f'the hook around each of {len(entries)} pieces x 2 seeds: memory and registers as the piece alone '
                 f'(I7 as found), the call counted, its cycles taken' + (f'\n        {bad[:4]}' if bad else ''))

    if info.get('inner'):
        islot = info['slot'][INNER_MARK]
        say(img.code.get(INNER_AT) == sasm.assemble(f'.section pm {INNER_AT:#x}\n    CALL {syms["PC_HOOK2"]:#x} (DB);\n',
                                                     'h2')[0][0].words[0], f'{INNER_AT:#x} is CALL PC_HOOK2 (DB)')
        outer = [0x8e241]                 # 0x800's process entry: INNER_AT is in it
        bad = []
        for en in outer:
            for seed in (1, 2, 3):
                for busy in (0, 1):
                    a = P.make_sim(img, {INNER_AT: INNER_WORD}, seed, en)
                    ra = P.run(a, en, 3_000_000)
                    b = P.make_sim(img, {}, seed, en)
                    b.dm[syms['PC_BUSY2']] = busy
                    rb = P.run(b, en, 3_000_000)
                    if ra[0] != 'ok' or rb[0] != 'ok':
                        bad.append((hex(en), seed, ra[0], rb[0], str(rb[1])[:60]))
                        continue
                    dmem, keep = compare(a, b)
                    n = b.rd(tab + 3 * islot + 1)
                    if dmem or keep or n != 1 - busy or b.rd(syms['PC_BUSY2']) != busy:
                        bad.append((hex(en), seed, busy, dmem[:3], keep[:4], n))
        say(outer and not bad, f'{[hex(e) for e in outer]} with its inner call timed (busy 0) or passed (busy 1), 3 seeds: '
            'memory and registers as with the stock call, the inner call counted once (busy 0)'
            + (f'\n        {bad[:4]}' if bad else ''))
    if hook is None:
        return ok, msgs

    # untimed pieces (not in the table): as the piece alone, and the hook's cost on them
    others = [0x8d86f, 0x8e9f0, 0x8cbb1] + [x for x in sorted(set(img.code)) if False]
    l6, _ = pa.load_l6ia_from_any(new_path)
    e2 = l6[l6ia.parse(l6)[2]['payload_off']:][:l6ia.parse(l6)[2]['payload_len']]
    ptab, _ = pa.sharc_prim_table(e2)
    others = sorted({pa.sharc_prim_record(e2, p_)[5] for p_ in list(ptab)[:400]} - set(entries))[:24]
    bad, over = [], []
    for en in others:
        a = P.make_sim(img, {}, 4, en)
        ra = P.run(a, en, 3_000_000)
        b = P.make_sim(img, {}, 4, hook)
        b.u[0x10 + 15] = b.u[0x40 + 15] = en
        rb = P.run(b, hook, 3_000_000)
        if ra[0] != 'ok' or rb[0] != 'ok':
            continue
        dmem, keep = compare(a, b, extra_regs=(0x4F,))
        if dmem or keep:
            bad.append((hex(en), dmem[:3], keep[:4]))
        over.append(b.cycles - a.cycles)
    say(not bad and over and max(over) <= 25, f'{len(over)} untimed pieces through the hook: as the piece alone; the '
        f'hook costs them {min(over) if over else "?"}..{max(over) if over else "?"} instructions'
        + (f'\n        {bad[:4]}' if bad else ''))

    # through the dispatcher's own code (0x8cb39..0x8cb3f: I15, I0, I8 from the record, the call, its two delay slots
    # loading I1 and I2), with the image's call against the stock CALL (M15,I15) (DB); I1, I2, I15 junk beforehand
    D = 0x8F480
    rts = sasm.assemble(f'.section pm {D + 6:#x}\n    RTS;\n', 'rts')[0][0].words[0]
    body = [img.code[0x8cb39], img.code[0x8cb3a], img.code[0x8cb3b], None, img.code[0x8cb3e], img.code[0x8cb3f], rts]
    say(img.code[0x8cb3e] == 0xa64100000006 and img.code[0x8cb3f] == 0xa64200000007,
        'the dispatcher\'s delay slots are the stock I1 / I2 loads')
    bad, n_ok = [], 0
    for en in list(entries) + others[:8]:
        res = []
        for word in (CALL_WORD, img.code[CALL_AT]):
            dc = {D + i: (word if v is None else v) for i, v in enumerate(body)}
            m = P.make_sim(img, dc, 5, en)
            for r in (0x11, 0x41, 0x12, 0x42, 0x1F, 0x4F):
                m.u[r] = 0x8E000 + r
            res.append((m, P.run(m, D, 3_000_000)))
        (a, ra), (b, rb) = res
        if ra[0] != 'ok' or rb[0] != 'ok':
            bad.append((hex(en), ra[0], rb[0], str(rb[1])[:60]))
            continue
        dmem, keep = compare(a, b, extra_regs=(0x4F, 0x11, 0x12))
        if dmem or keep:
            bad.append((hex(en), dmem[:3], keep[:4]))
        else:
            n_ok += 1
    say(not bad, f'through the dispatcher\'s code (delay slots and all), {n_ok} pieces: as the stock call'
        + (f'\n        {bad[:4]}' if bad else ''))

    # nested, as when the dispatcher's interrupt runs pieces while a piece is in the hook: the outer "piece" sets I15
    # and calls the hook again; against the same outer code calling the piece directly
    T = 0x8F400
    nest = sasm.assemble(f'.section pm {T:#x}\nP_H:\n    I15 = R9;\n    CALL {hook:#x};\n    RTS;\n'
                         f'P_D:\n    I15 = R9;\n    CALL (M15, I15);\n    RTS;\n', 'nest')
    ncode = {T + i: v for i, v in enumerate(nest[0][0].words)}
    ph, pd = nest[1]['P_H'], nest[1]['P_D']
    for busy in (0, 1):
        bad = []
        for k, en in enumerate(entries):
            a = P.make_sim(img, ncode, 3, pd)
            a.u[9] = en
            a.dm[syms['PC_BUSY']] = busy
            ra = P.run(a, pd, 3_000_000)
            b = P.make_sim(img, ncode, 3, hook)
            b.u[9] = en
            b.dm[syms['PC_BUSY']] = busy
            b.u[0x10 + 15] = b.u[0x40 + 15] = ph
            i7 = b.u[0x17]
            rb = P.run(b, hook, 3_000_000)
            if ra[0] != 'ok' or rb[0] != 'ok':
                bad.append((hex(en), ra[0], rb[0], str(rb[1])[:60]))
                continue
            dmem, keep = compare(a, b, extra_regs=(0x4F,))
            n = b.rd(tab + 3 * info['slot'][en] + 1)
            if dmem or keep or b.u[0x17] != i7 or n != 1 - busy or b.rd(syms['PC_BUSY']) != busy:
                bad.append((hex(en), dmem[:4], keep[:6], n, b.rd(syms['PC_BUSY'])))
        say(not bad, f'nested (the hook called from untimed code that the hook ran), busy {busy}, each of '
                     f'{len(entries)} pieces: as calling the piece directly, I7 as found, the inner call '
                     + ('timed, busy clear after' if not busy else 'untimed, busy left set (the outer call\'s)')
                     + (f'\n        {bad[:4]}' if bad else ''))
    return ok, msgs


def show(path):
    """Decode the table from a recording of Mode Mem frames."""
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'dsp_mem.py'), 'decode', path, '--raw'],
                       capture_output=True, text=True)
    print(r.stdout[-4000:], r.stderr[-2000:])


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    if a[0] == '--show':
        return show(a[1])
    import subprocess
    base = os.path.abspath(a[0])
    models = a[a.index('--models') + 1].split(',') if '--models' in a else ['HD2_AmpUSDoubleNrm', 'HD2_AmpBrit2203']
    arc, _ = pa.load_l6ia_from_any(base)
    new, syms, entries, ent, info = patch(arc, models)
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}_PieceClk.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}_PieceClk{"Claim" if CLAIM else ""}.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', fg.STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    back = pa.load_l6ia_from_any(out)[0]
    if os.environ.get('PIECECLK_NOP'):
        import dsp_opt_port as dop
        img = dop.Image(out)
        ok = img.code.get(CALL_AT) == info['hook'] and img.code.get(syms['PC_HOOK']) == info['code'][0]
        msgs = [('  ok   ' if ok else '  FAIL ') + f'NOP hook: {CALL_AT:#x} calls {syms["PC_HOOK"]:#x}, which is JUMP (M15,I15)']
        out2 = out.replace('_PieceClk.hxf', '_PieceClkNopMin.hxf' if os.environ.get('PIECECLK_MIN') else '_PieceClkNop.hxf')
        os.replace(out, out2)
        out = out2
    else:
        ok, msgs = checks(out, syms, entries, info)
    ok &= 'ALL OK' in r.stdout and back == new
    print(('  ok   ' if 'ALL OK' in r.stdout else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print(('  ok   ' if back == new else '  FAIL ') + 'the packed .hxf unpacks to the written archive')
    print('\n'.join(msgs))
    json.dump({'table': syms['PC_TAB'], 'entries': entries, 'slot': {hex(k): v for k, v in info['slot'].items() if k is not None}, 'claim': CLAIM, 'prims': {hex(k): sorted(v) for k, v in ent.items()},
               'pages': info['pages']}, open(os.path.join(ROOT, 'build', 'piececlk_table.json'), 'w'), indent=1)
    print(f'\n{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' +
          ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
