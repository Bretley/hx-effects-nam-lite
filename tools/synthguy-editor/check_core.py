#!/usr/bin/env python3
"""check_core.py - synthguy-core.js against effects/synthguy (needs Node and effects/out/libfx.so).

usage: check_core.py

1. The note bank: random banks (every built-in patch, random custom ones, random steps, one at the slot's limit)
   written by notes.bank() and by synthguy-core.js bank(): the same 2,048 samples; readBank gives them back.
2. The built-in patches and the tables: the page's copies equal the C reference's.
3. The preview: synthguy-core.js's Synth (float32, for the page) against the C reference (effects/synthguy/synthguy.c,
   through ctypes, denormals kept as JavaScript keeps them) on the same banks and knobs: every output word equal.
"""
import ctypes
import json
import os
import random
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'effects', 'synthguy'))
sys.path.insert(0, os.path.join(ROOT, 'effects', 'common'))
import kernel_rig as kr  # noqa: E402
import notes  # noqa: E402

NODE = r"""
const G = require(process.argv[1]), fs = require('fs');
const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = { banks: job.banks.map(b => Array.from(G.bank(b))), back: G.readBank(G.bank(job.banks[0])),
  builtin: G.BUILTIN, max: G.SET_MAX, tables: G.tables, renders: [] };
for (const r of job.renders) out.renders.push(Array.from(new Uint32Array(G.render(Uint32Array.from(r.words), r.knobs, r.n).buffer)));
fs.writeFileSync(process.argv[3], JSON.stringify(out));
"""


def rnd_bank(r, n, full=False):
    pats = []
    for k in range(n):
        ln = 76 if full and k < 19 else (notes.MAX_STEPS - 19 * 76 if full else r.choice((4, 16, 28, 64, 96)))
        st = [notes.step(r.randint(1, 127), r.randint(1, 16), r.random() < 0.25, r.random() < 0.3) if r.random() < 0.8 else 0
              for _ in range(ln)]
        patch = r.randrange(11) if r.random() < 0.5 else [r.randint(0, m) for m in
                                                          (3, 4, 48, 100, 127, 1, 127, 127, 127, 127, 127, 127, 127, 31, 31,
                                                           31, 31, 127, 31, 31, 127, 8, 127, 3, 127, 127)]
        pats.append((st, patch))
    return pats


def c_render(words, knobs, n):
    """The C reference's output words for the synth alone, denormals kept (as JavaScript)."""
    lib = kr.lib()
    alg = kr.FxAlgorithm.in_dll(lib, 'fx_synthguy')
    st = ctypes.create_string_buffer(alg.state_bytes)
    alg.reset(st, 48000.0)
    keep = (ctypes.c_uint32 * 2048)(*words)
    lib.synthguy_set_user_slot(st, keep)
    p = (ctypes.c_float * 12)(*knobs)
    i = (ctypes.c_float * n)()
    o = (ctypes.c_float * n)()
    for a in range(0, n, 4096):
        m = min(4096, n - a)
        alg.process(st, p, ctypes.byref(i, 4 * a), ctypes.byref(o, 4 * a), m)
    return [kr.fw(v) for v in o]


def main():
    r = random.Random(11)
    banks = [rnd_bank(r, n) for n in (1, 3, 11, 20)] + [rnd_bank(r, 20, full=True)]
    as_js = [[{'steps': st, 'patch': p if isinstance(p, list) else notes.builtin(p)} for st, p in b] for b in banks]
    knobsets = [[0.5, 0, 0.5, 0.5, 0.5, 0, 10, 0.5, 0], [0.11, 2, 0.8, 0.2, 0.3, 0.6, 15, 1, 0], [0.2, 7, 0.1, 1, 1, 0, 0, 0.9, 5],
                [0.13, 19, 0.5, 0.5, 0.5, 0, 10, 1, 9], [0.3, 4, 0.6, 0.4, 0.2, 1, 20, 0.7, 11]]
    renders = []
    for k, kn in enumerate(knobsets):
        words = notes.bank(banks[k % len(banks)])
        renders.append(dict(words=words, knobs=kn, n=48000 * 3))
    with tempfile.TemporaryDirectory() as d:
        job, res = os.path.join(d, 'job.json'), os.path.join(d, 'out.json')
        json.dump(dict(banks=as_js, renders=renders), open(job, 'w'))
        subprocess.run(['node', '-e', NODE, os.path.join(HERE, 'synthguy-core.js'), job, res], check=True)
        out = json.load(open(res))
    ok = True
    for k, b in enumerate(banks):
        same = out['banks'][k] == notes.bank(b)
        ok &= same
        print(('ok  ' if same else 'FAIL') + f' bank of {len(b)} patterns ({sum(len(s) for s, _ in b)} steps): notes.py and '
              'synthguy-core.js write the same samples')
    back = [(p['steps'], p['patch']) for p in out['back']]
    same = back == [(st, p if isinstance(p, list) else notes.builtin(p)) for st, p in banks[0]]
    ok &= same
    print(('ok  ' if same else 'FAIL') + ' readBank gives the patterns and patches back')
    lib = kr.lib()
    lib.synthguy_builtin_name.restype = ctypes.c_char_p
    same = all(out['builtin'][p] == [lib.synthguy_builtin_name(p).decode(), notes.builtin(p)] for p in range(11))
    same &= out['max'] == [lib.synthguy_set_max(k) for k in range(notes.NSET)]
    ok &= same
    print(('ok  ' if same else 'FAIL') + ' the 11 built-in patches and the settings\' ranges are the reference\'s')
    sys.path.insert(0, os.path.join(ROOT, 'effects', 'synthguy', 'sharc'))
    import synthguy_kernel as sk
    tw, T = sk.table_words(), sk.T
    fl = lambda xs: [kr.fw(x) for x in xs]
    tb = out['tables']
    same = (fl(tb['SEMI']) == tw[T['SEMI']:T['SEMI'] + 12] and fl(tb['CUTG']) == tw[T['CUTG']:T['CUTG'] + 56]
            and fl(tb['ATT']) == tw[T['ATT']:T['ATT'] + 32] and fl(tb['DEC']) == tw[T['DEC']:T['DEC'] + 32]
            and fl(tb['GLD']) == tw[T['GLD']:T['GLD'] + 32] and fl(tb['CPS']) == tw[T['CPS']:T['CPS'] + 9])
    ok &= same
    print(('ok  ' if same else 'FAIL') + ' the note, cutoff, envelope, glide and LFO tables are the reference\'s')
    for k, rd in enumerate(renders):
        want = c_render(rd['words'], rd['knobs'], rd['n'])
        got = out['renders'][k]
        bad = [i for i in range(len(want)) if want[i] != got[i]]
        same = not bad
        ok &= same
        print(('ok  ' if same else 'FAIL') + f' preview, knobs {rd["knobs"]}: {rd["n"]} samples '
              + ('identical to the reference' if same else f'differ from sample {bad[0]} ({len(bad)} in all)'))
    print('ALL OK' if ok else 'FAILED')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
