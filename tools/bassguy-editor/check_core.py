#!/usr/bin/env python3
"""check_core.py - bassguy-core.js against effects/bassguy (needs Node and effects/out/libfx.so).

usage: check_core.py

1. The bank: random banks written by bassguy-core.js bank() read back by readBank, and played by the C reference
   (so the C reference reads the page's layout).
2. The built-in patches: the page's copies equal the C reference's.
3. The preview: bassguy-core.js's Bass (float32, for the page) against the C reference (effects/bassguy/bassguy.c,
   through ctypes, denormals kept as JavaScript keeps them) on the same banks and knobs: every output word equal.
"""
import ctypes
import json
import os
import random
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'effects', 'common'))
import kernel_rig as kr  # noqa: E402

NSET = 16
SET_MAX = [1, 127, 31, 31, 31, 127, 31, 127, 127, 127, 31, 31, 127, 127, 127, 127]

NODE = r"""
const G = require(process.argv[2]), fs = require('fs');
const job = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const banks = job.banks.map(b => G.bank(b));
const out = { banks: banks.map(b => Array.from(b)), back: banks.map(b => G.readBank(b)), builtin: G.BUILTIN, renders: [] };
for (const r of job.renders) out.renders.push(Array.from(new Uint32Array(G.render(banks[r.bank], r.knobs, r.n).buffer)));
fs.writeFileSync(process.argv[4], JSON.stringify(out));
"""


def step(note, gate=16, vel=0, art=0, tie=False):
    return 0 if not note else note | (gate - 1) << 7 | vel << 11 | art << 13 | (1 << 16 if tie else 0)


def rnd_bank(r, n):
    pats = []
    for _ in range(n):
        ln = r.choice((4, 16, 32, 64))
        st = []
        for _ in range(ln):
            if r.random() < 0.25:
                st.append(0)
            else:
                st.append(step(r.randint(20, 64), r.randint(1, 16), r.randrange(4), r.randrange(6), r.random() < 0.3))
        patch = r.choice([[0, 41, 14, 31, 21, 30, 12, 104, 0, 127, 0, 31, 0, 0, 100, 61],
                          [r.randint(0, m) for m in SET_MAX]])
        pats.append({'steps': st, 'patch': patch})
    return pats


def c_render(words, knobs, n):
    lib = kr.lib()
    alg = kr.FxAlgorithm.in_dll(lib, 'fx_bassguy')
    st = ctypes.create_string_buffer(alg.state_bytes)
    alg.reset(st, 48000.0)
    keep = (ctypes.c_uint32 * 2048)(*words)
    lib.bassguy_set_user_slot(st, keep)
    p = (ctypes.c_float * 12)(*knobs)
    i = (ctypes.c_float * n)()
    o = (ctypes.c_float * n)()
    for a in range(0, n, 4096):
        m = min(4096, n - a)
        alg.process(st, p, ctypes.byref(i, 4 * a), ctypes.byref(o, 4 * a), m)
    return [kr.fw(v) for v in o]


def main():
    r = random.Random(7)
    banks = [rnd_bank(r, n) for n in (1, 3, 8, 20)]
    renders = []
    for b, bank in enumerate(banks):
        for _ in range(3):
            kn = [r.choice((0.3, 0.5, 0.75)), r.randrange(len(bank)), r.random(), r.random(), r.random(), r.random(),
                  r.randrange(21), r.random(), r.randrange(4)]
            renders.append({'bank': b, 'knobs': kn, 'n': 48000 * 2})
    renders.append({'bank': 0, 'knobs': [0.5, 0, 0.5, 0.5, 0.5, 0.5, 10, 0.5, 0], 'n': 48000 * 3})
    with tempfile.TemporaryDirectory() as tmp:
        job, res = os.path.join(tmp, 'job.json'), os.path.join(tmp, 'out.json')
        with open(job, 'w') as f:
            json.dump({'banks': banks, 'renders': renders}, f)
        script = os.path.join(tmp, 'run.js')
        with open(script, 'w') as f:
            f.write(NODE)
        subprocess.run(['node', script, os.path.join(HERE, 'bassguy-core.js'), job, res], check=True)
        with open(res) as f:
            out = json.load(f)
    bad = 0
    for k, bank in enumerate(banks):
        back = out['back'][k]
        if [p['steps'] for p in back] != [[s & 0x1FFFF for s in p['steps']] for p in bank] or [p['patch'] for p in back] != [p['patch'] for p in bank]:
            print(f'FAIL bank {k}: readBank does not give it back'); bad += 1
    lib = kr.lib()
    lib.bassguy_builtin.restype = ctypes.POINTER(ctypes.c_uint8)
    for p, (name, vals) in enumerate(out['builtin']):
        c = lib.bassguy_builtin(p)
        if [c[k] for k in range(NSET)] != vals:
            print(f'FAIL built-in {name}: the page has {vals}'); bad += 1
    for k, rj in enumerate(renders):
        words = out['banks'][rj['bank']]
        cw = c_render(words, rj['knobs'], rj['n'])
        jw = out['renders'][k]
        diff = [i for i in range(rj['n']) if cw[i] != jw[i]]
        sound = sum(1 for v in cw if v & 0x7FFFFFFF)
        if diff:
            print(f'FAIL render {k}: {len(diff)} of {rj["n"]} words differ, first at {diff[0]}'); bad += 1
        elif not sound:
            print(f'FAIL render {k}: silent'); bad += 1
    print('ALL OK' if not bad else f'{bad} FAILED', f'({len(banks)} banks, {len(renders)} renders, bit for bit)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
