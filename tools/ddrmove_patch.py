"""ddrmove_patch.py - move a VISA function out of internal memory into DDR2, to free its internal words.

usage: python tools/ddrmove_patch.py BASE.hxf OUT.hxf (--func START:END ... | --funcs LIST.json) --at WORD [--mark WORD]
           [--blob-out SENDS.json]  nothing in Entry 2 (its 512 KB cap): SENDS.json lists, in order, the DDR2 copy, then
                               each function's entry jump and traps as normal words, for dspsend_patch.py --sends: the
                               ARM sends them after the DSP's root load, so the old bodies run until then

Several functions go one after another into one DDR2 record; with --mark, function i's copy writes DM(MARK + i).
A function that fails a check is left in place and reported (the others still move).

START..END (short-word addresses, END inclusive) is the function's whole body: nothing outside it may branch into it
but to START (tools: an xref scan), and its PC-relative branches must stay inside it (checked here). The body is copied
verbatim, as parcels, into a new tag-10 loader record at DDR2 word WORD (short-word 2 x WORD, low half first, as the
stock DDR2 code is stored); relative branches keep working because the whole body moves together; absolute targets and
data addresses outside it are untouched; absolute branches to places in the body and address constants into it are
re-encoded with the moved address. START becomes a 3-parcel JUMP to the copy, and the rest of the old body a trap: 3-parcel
JUMP-to-itself units (a leftover parcel or two keep their old contents), so any stray entry shows as a stuck PC in the
heartbeat. --mark: the copy starts with DM(MARK) = PC, so a read of DM(MARK) shows the copy ran (zero MARK at boot with
dspsend_patch.py --blob).

Checks: every instruction of the copy disassembles to the original's text with PC-relative targets moved by the same
distance; the read-back image holds exactly the wanted parcels and nothing else changed; l6ia_verify.
"""
import json
import os
import re
import struct
import subprocess
import sys

R = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [R + '/tools', R + '/tools/sharc', os.environ.get('UPSTREAM_SHARC', 'E:/Projects/hx-stomp-nam-lite/tools/sharc')]
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
import dsp_opt_port as dop  # noqa: E402
import sasm  # noqa: E402
import visa_dis as vd  # noqa: E402
import fxgate_patch as fg  # noqa: E402

REL = re.compile(r'\(PC,\s*(0x[0-9a-f]+)\)', re.I)


def asm48(src, at):
    secs, _ = sasm.assemble(f'.section pm {at:#x}\n {src};\n', 'mv')
    w = [s for s in secs if s.kind == 'pm'][0].words
    assert len(w) == 1, src
    return [w[0] >> 32 & 0xFFFF, w[0] >> 16 & 0xFFFF, w[0] & 0xFFFF]


def norm(t):
    return re.sub(r'\s+', ' ', (t or '').strip().rstrip(';')).lower()


def as_visa(src, at):
    """A 48-bit instruction as 3 VISA parcels at short-word address at, checked by decoding it back."""
    ps = asm48(src, at)
    ins = vd.decode({at: ps[0], at + 1: ps[1], at + 2: ps[2]}, at)
    assert len(ins.parcels) == 3 and norm(ins.text) == norm(src), (src, ins.text)
    return ps


TGT = re.compile(r'(?:JUMP|CALL|DO|CJUMP)\s*(?:\(PC,\s*(0x[0-9a-f]+)\)|\(?(0x[0-9a-f]+))', re.I)
EXIT = re.compile(r'^(JUMP \(M14,I12\)|RTS|RTI|JUMP 0x[0-9a-f]+|JUMP \(PC, 0x[0-9a-f]+\))', re.I)


def tg(t):
    return [a or b for a, b in TGT.findall(t)]


def move_one(old, lo, hi, dst, mark):
    """One function: (copy parcels, {old short-word: new parcel}) or AssertionError naming the problem."""
    assert all(x in old.sw for x in range(lo, hi + 1)), 'body not all loaded VISA'
    assert hi - lo + 1 >= 3, 'too short for the entry JUMP'
    mid = [k for k, v in old.dm.items() if lo < v <= hi]
    assert not mid, f'loaded data points into the body: DM({mid[0]:#x}) = {old.dm[mid[0]]:#x}'
    pre = as_visa(f'DM({mark:#x}) = PC', dst) if mark is not None else []
    body = [old.sw[x] for x in range(lo, hi + 1)]
    delta = dst + len(pre) - lo
    # constants that are addresses in the body (calls store the return PC as an immediate: DM(I7,M7) = ret):
    # re-encode them with the moved address; refuse what cannot be re-encoded
    x = lo
    while x <= hi:
        io = vd.decode(old.sw, x)
        L = len(io.parcels)
        t = io.text or ''
        # 00c1: one parcel, type 22c's shape with IDLE and EMUIDLE both set (undefined in the manual; 72 in stock, before
        # jump-table entries): no address field, so a verbatim copy is the same instruction anywhere
        assert io.parcels == (0x00C1,) or (t and not t.startswith('??')), \
            f'{x:#x} undecoded instruction (could be PC-relative)'
        rest = TGT.sub('T', t)
        hits = [int(v, 16) for v in re.findall(r'0x[0-9a-f]+', rest, re.I) if lo <= int(v, 16) <= hi + 1]
        # a PC-relative branch out of the body (a call into ISA code, say) becomes absolute, same length
        outs = [int(v, 16) for v in REL.findall(t) if not lo <= int(v, 16) <= hi]
        if outs:
            assert L == 3 and len(REL.findall(t)) == 1, f'{x:#x} relative branch out: {t}'
            ps = as_visa(REL.sub(f'{outs[0]:#x}', t), x + delta)
            body[x - lo:x - lo + 3] = ps
        # an absolute branch to a place in the body (IF EQ JUMP 0x17b62e): re-encode it with the moved target
        absin = [int(m.group(2), 16) for m in TGT.finditer(t) if m.group(2) and lo <= int(m.group(2), 16) <= hi]
        if absin and L == 3:
            here = vd.decode({x + delta + k: p for k, p in enumerate(io.parcels)}, x + delta).text or ''
            moved = [int(m.group(2), 16) for m in TGT.finditer(here) if m.group(2)]
            if moved == absin:                          # not PC-relative after all: it did not move with the copy
                assert len(absin) == 1, f'{x:#x} two absolute targets: {t}'
                src = re.sub(f'{absin[0]:#x}', f'{absin[0] + delta:#x}', t, flags=re.I)
                body[x - lo:x - lo + 3] = as_visa(src, x + delta)
        if hits:
            assert len(hits) == 1 and L == 3, f'{x:#x} address constant: {t}'
            v = hits[0]
            src = re.sub(f'{v:#x}', f'{v + delta:#x}', t, flags=re.I)
            ps = as_visa(src, x + delta)
            body[x - lo:x - lo + 3] = ps
        x += L
    copy = pre + body
    cmap = {dst + i: p for i, p in enumerate(copy)}
    x, y, seq = lo, dst + len(pre), []
    while x <= hi:
        io, ic = vd.decode(old.sw, x), vd.decode(cmap, y)
        assert len(io.parcels) == len(ic.parcels), f'{x:#x} length'
        to, tc = tg(io.text or ''), tg(ic.text or '')
        assert len(to) == len(tc), f'{x:#x} text'
        for a_, b_ in zip(to, tc):
            a_, b_ = int(a_, 16), int(b_, 16)
            exp = a_ + delta if lo <= a_ <= hi else a_
            assert b_ == exp, f'{x:#x} target {a_:#x} -> {b_:#x}: {io.text}'
        ref = re.sub(r'0x[0-9a-f]+', lambda m: f'{int(m.group(0), 16) + delta:#x}' if lo <= int(m.group(0), 16) <= hi + 1
                     else m.group(0), TGT.sub('T', io.text), flags=re.I)
        assert norm(ref) == norm(TGT.sub('T', ic.text)), f'{x:#x} text: {io.text} / {ic.text}'
        seq.append((x, io.text or ''))
        x += len(io.parcels)
        y += len(ic.parcels)
    assert x == hi + 1, 'no instruction boundary at the end'
    # must not fall through: the last instruction, or one of the two before it with (DB), is an unconditional exit
    tail = seq[-3:]
    ok = any(EXIT.match(t.strip()) and (j == len(tail) - 1 or '(DB)' in t.upper()) for j, (_, t) in enumerate(tail))
    assert ok, f'falls through at {hi:#x}'
    want = {}
    for i, p in enumerate(as_visa(f'JUMP {dst:#x}', lo)):
        want[lo + i] = p
    t = lo + 3
    while t + 3 <= hi + 1:
        for i, p in enumerate(as_visa(f'JUMP {t:#x}', t)):
            want[t + i] = p
        t += 3
    return copy, want


def main():
    a = sys.argv[1:]
    if len(a) < 4 or not ('--func' in a or '--funcs' in a) or '--at' not in a:
        sys.exit(__doc__)
    base, out = a[0], a[1]
    funcs = [tuple(int(x, 16) for x in a[i + 1].split(':')) for i in range(len(a)) if a[i] == '--func']
    if '--funcs' in a:
        funcs += [tuple(f) for f in json.load(open(a[a.index('--funcs') + 1]))]
    word = int(a[a.index('--at') + 1], 16)
    mark = int(a[a.index('--mark') + 1], 16) if '--mark' in a else None
    blob_out = a[a.index('--blob-out') + 1] if '--blob-out' in a else None
    old = vd.load(base)
    dst0 = 2 * word
    copy, want_sw, moved, skipped = [], {}, [], []
    for fi, (lo, hi) in enumerate(funcs):
        copy += [0] * (len(copy) & 1)              # each copy starts on a DDR2 word (even short-word address)
        try:
            c, w_sw = move_one(old, lo, hi, dst0 + len(copy), None if mark is None else mark + len(moved))
        except AssertionError as e:
            skipped.append((lo, str(e)[:60]))
            continue
        copy += c
        want_sw.update(w_sw)
        moved.append((lo, hi, dst0 + len(copy) - len(c)))
    assert moved, 'nothing to move'
    assert not any(dst0 <= x < dst0 + len(copy) + 16 for x in old.sw), 'DDR2 target already holds code'
    copy += [0] * (len(copy) & 1)
    cmap = {dst0 + i: p for i, p in enumerate(copy)}

    # Entry 2: patch the short-word records in place; add the tag-10 record before FINAL_INIT
    d, _ = pa.load_l6ia_from_any(base)
    e2 = l6ia.swap32(pa.get_entry_swapped(d, 2))
    w, blocks = dop.stream_blocks(e2)
    own3 = {}
    for i, tag, cnt, addr in blocks:
        if tag == 0:
            break
        if tag in (3, 1):
            for j in range(cnt):
                own3[addr + j] = (i, tag, addr)
    entries = {l + j for l, _, _ in moved for j in range(3)}
    for adr in [x for x in want_sw if own3[x][1] != 3]:       # zero-filled stretches (tag 1) keep their zeros
        assert adr not in entries, f'entry {adr:#x} is in a zero-fill record'
        del want_sw[adr]
    sends = []
    if blob_out:                                    # Entry 2 untouched: the old bodies work until the boot send, which
        for lo_, hi_, _ in moved:                   # delivers the copy first, then the entry jumps and traps
            n0, n1 = lo_ >> 1, hi_ >> 1             # normal word n = short words 2n (low half), 2n + 1
            sends.append([n0, [want_sw.get(2 * n, old.sw.get(2 * n, 0)) | want_sw.get(2 * n + 1, old.sw.get(2 * n + 1, 0)) << 16
                               for n in range(n0, n1 + 1)]])
        want_sw = {}
    for adr, v in want_sw.items():
        i, tag, b = own3[adr]
        assert tag == 3, hex(adr)
        j = adr - b
        kk, sh = i + 3 + j // 2, 16 * (1 - (j & 1))
        w[kk] = (w[kk] & ~(0xFFFF << sh) & 0xFFFFFFFF) | (v << sh)
    pad = copy + [0] * (len(copy) & 1)
    words = [pad[2 * k] | pad[2 * k + 1] << 16 for k in range(len(pad) // 2)]   # low half first
    if blob_out:                                    # for dspsend_patch.py --sends: the copy, then the entries
        json.dump([[word, words]] + sends, open(blob_out, 'w'))
    else:
        fin = blocks[-1][0]
        w = w[:fin] + [10, len(words), word] + words + w[fin:]
    new_e2 = struct.pack('<%dI' % len(w), *w)
    assert len(new_e2) <= 0x80000
    new, _, _ = l6ia.rebuild_archive(d, {2: l6ia.swap32(new_e2)})
    image = out[:-4] + '.l6ia'
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, R + '/tools/hxf.py', 'pack', image, out, '--donor', fg.STOCK], check=True,
                   capture_output=True)

    # read back
    nb = vd.load(out)
    bad = []
    for adr in set(old.sw) | set(nb.sw):
        exp = old.sw.get(adr) if blob_out else cmap.get(adr, want_sw.get(adr, old.sw.get(adr)))
        if nb.sw.get(adr) != exp:
            bad.append(f'sw {adr:#x}')
    if nb.pm != old.pm:
        bad.append('pm changed')
    if nb.dm != old.dm:
        bad.append('dm changed')
    r = subprocess.run([sys.executable, R + '/tools/l6ia_verify.py', image], capture_output=True, text=True)
    if 'ALL OK' not in r.stdout:
        bad.append('l6ia_verify')
    print(f'moved {len(moved)} functions ({sum(h - l + 1 for l, h, _ in moved)} parcels) to DDR2 from word {word:#x}'
          f' ({len(copy)} parcels){f", markers DM({mark:#x}..)" if mark is not None else ""}; skipped {len(skipped)}: '
          + ', '.join(f'{l:#x} {why}' for l, why in skipped))
    json.dump([dict(lo=l, hi=h, dst=d_) for l, h, d_ in moved], open(out[:-4] + '_moved.json', 'w'))
    print('read back: ' + ('OK' if not bad else f'{len(bad)} problems: {bad[:5]}'))


if __name__ == '__main__':
    main()
