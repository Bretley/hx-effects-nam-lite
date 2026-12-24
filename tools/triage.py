#!/usr/bin/env python3
"""triage.py - what the unit says after a boot, saved so builds can be compared (ours, upstream's, Line 6's).

usage: python tools/triage.py record TAG [--note TEXT]   read the log + check the presets -> build/triage/TAG.json
       python tools/triage.py compare TAG_A TAG_B         side by side: what only one of them has
       python tools/triage.py list

record: the ARM log (tools/memwin.py log; reading it empties it, so record soon after boot, before other tools),
the presets that failed to load and why, every error origin (file:line, code) with a count, and
tools/preset_health.py check's verdict. Images to compare against: build/REF_stock_MemWin.hxf
(tools/reference_build.py: Line 6's 3.80.0 + the memory window only) and upstream's own build (build.py full
in a checkout of upstream/main: it carries the memory window too).
"""
import collections
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
OUT = os.path.join(ROOT, 'build', 'triage')
PY = sys.executable


def read_log():
    tmp = os.path.join(OUT, '_log.txt')
    r = subprocess.run([PY, os.path.join(ROOT, 'tools', 'memwin.py'), 'log', '-o', tmp], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp):
        raise SystemExit(f'triage: no log ({(r.stderr or r.stdout).strip()[-200:]})')
    text = open(tmp, encoding='utf-8', errors='replace').read()
    os.remove(tmp)
    return text


def digest(text):
    loads, cur = [], None
    for line in text.splitlines():
        m = re.search(r'Loading preset\((\d+), (\d+)\)', line)
        if m:
            cur = {'setlist': int(m[1]), 'slot': int(m[2]), 'ok': True}
            loads.append(cur)
        m = re.search(r'hdiu_loadPresetFile (.*) failed with error: (-?\d+)', line)
        if m and cur:
            cur.update(ok=False, name=m[1], error=int(m[2]))
    origins = collections.Counter(re.sub(r'\s+', ' ', m[1]) for m in re.finditer(r'ERROR: origin at\s+(\S+: \S+ \(-?\d+\))', text))
    warns = collections.Counter(re.sub(r'\d+', 'N', m[1])[:120] for m in re.finditer(r'WARNING: (.*)', text))
    return {'preset_loads': loads, 'error_origins': dict(origins), 'warnings': dict(warns), 'log_lines': len(text.splitlines())}


def presets():
    r = subprocess.run([PY, os.path.join(ROOT, 'tools', 'preset_health.py'), 'check'], capture_output=True, text=True)
    return {'code': r.returncode, 'verdict': (r.stdout.strip().splitlines() or [''])[-1][:200]}


def record(tag, note):
    os.makedirs(OUT, exist_ok=True)
    rec = {'tag': tag, 'note': note, 'time': time.strftime('%Y-%m-%d %H:%M:%S'), **digest(read_log()), 'presets': presets()}
    json.dump(rec, open(os.path.join(OUT, tag + '.json'), 'w'), indent=1)
    bad = [f"{p['slot']}:{p.get('name', '?')} ({p.get('error')})" for p in rec['preset_loads'] if not p['ok']]
    print(f"{tag}: {len(rec['preset_loads'])} preset loads, {len(bad)} failed {bad}; {len(rec['error_origins'])} error "
          f"origins; presets: {rec['presets']['verdict'][:80]}")


def compare(a, b):
    A, B = (json.load(open(os.path.join(OUT, t + '.json'))) for t in (a, b))
    fa = {p['slot']: p.get('error') for p in A['preset_loads'] if not p['ok']}
    fb = {p['slot']: p.get('error') for p in B['preset_loads'] if not p['ok']}
    print(f'failed preset loads   {a}: {sorted(fa.items())}   {b}: {sorted(fb.items())}')
    for title, ka, kb in (('error origins', A['error_origins'], B['error_origins']), ('warnings', A['warnings'], B['warnings'])):
        only_a, only_b = sorted(set(ka) - set(kb)), sorted(set(kb) - set(ka))
        print(f'{title}: {len(set(ka) & set(kb))} in both')
        for k in only_a:
            print(f'  only {a}: {k} x{ka[k]}')
        for k in only_b:
            print(f'  only {b}: {k} x{kb[k]}')
    print(f"presets   {a}: {A['presets']['verdict'][:70]}   {b}: {B['presets']['verdict'][:70]}")


def main():
    a = sys.argv[1:]
    if a[:1] == ['record'] and len(a) >= 2:
        record(a[1], a[a.index('--note') + 1] if '--note' in a else '')
    elif a[:1] == ['compare'] and len(a) == 3:
        compare(a[1], a[2])
    elif a[:1] == ['list']:
        for f in sorted(os.listdir(OUT)) if os.path.isdir(OUT) else []:
            r = json.load(open(os.path.join(OUT, f)))
            print(f"{r['tag']:24s} {r['time']}  {r['note'][:60]}")
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
