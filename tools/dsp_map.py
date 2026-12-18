#!/usr/bin/env python3
"""dsp_map.py - a searchable map of the HX Effects DSP code: every function we can find, with what we know about it.

usage:
  dsp_map.py build IMAGE.hxf [--tw TW.json --timing TIMING.json] [--moved MOVED.json] [--scan SCAN.json]
  dsp_map.py profile NAME DELTA.json --table T.json [--base BASE_NAME]   add a PC-sampling run (tools/pcs_usb.py run) as a profile
  dsp_map.py note ADDR TEXT                               add a note to the function containing ADDR
  dsp_map.py find ADDR                                    the function containing ADDR, in full
  dsp_map.py grep TEXT                                    functions whose role, notes, tags or features match
  dsp_map.py top PROFILE [N]                              the N functions with the biggest share in a profile
  dsp_map.py tag TAG                                      functions with a tag
  dsp_map.py export [OUT.json]                            our findings only (default docs/dsp-map.json, committed)

The map is firmware/dsp_map.json (git-ignored: it is derived from Line 6's firmware). One record per function:
  addr, end, words (ISA: 48-bit words; VISA: 16-bit parcels), kind (isa | visa | visa-ddr | ours), region,
  callers / callees (function starts), registry (primitive-registry DM words that point at it: extra entry points),
  features (loops, SIMD, RECIPS, float constants, absolute DM addresses: for searching), role (short, from what we
  have worked out), notes, tags (setup-only, audio, idle, ui, moved-ddr, tripwire k, ...), tripwire (k, events that
  fired it), profiles ({name: share % of samples, delta vs its base}).
Roles and notes live in ROLES below (research, committed) and in the map's own 'notes' (added with `note`).
"""
import json
import os
import re
import struct
import sys

R = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [R + '/tools', R + '/tools/sharc', os.environ.get('UPSTREAM_SHARC', 'E:/Projects/hx-stomp-nam-lite/tools/sharc')]
MAP = os.path.join(R, 'firmware', 'dsp_map.json')
DDR_SW = 0x600000
REGISTRY = (0x200000, 0x2008C8)

# What we have worked out, by function start (see docs/dsp-heaps-findings.md and docs/dsp-to-arm-findings.md).
ROLES = {
    0x172769: ('idle loop', ['idle'], 'Where the DSP waits for the next audio block; its share is the free DSP time.'),
    0x8CB37: ('audio-graph dispatcher', ['audio'], 'Runs the blocks of the preset each audio block; grows with every '
              'block (was counted as idle before 2026-12-18).'),
    0x8E241: ('tube stage (amp nonlinearity)', ['audio', 'amp'], 'Per sample y = c / (1 - k x) by RECIPS and two '
              'Newton steps, plus filtering passes; 7.1% of the DSP for Brit Plexi Nrm.'),
    0x8DD6E: ('tube stage, smaller sibling', ['audio', 'amp'], 'Same division curve and structure as 0x8E241; 2.5% '
              'for Brit Plexi Nrm.'),
    0x8CE8F: ('SIMD 5-coefficient recursive filter', ['audio', 'filter'], 'Biquad family on both processing '
              'elements (MODE1 PEYEN); tone stack / EQ shaping likely.'),
    0x8CD7E: ('2x downsampler (half-band)', ['audio', 'resample'], 'Polyphase allpass half-band (3 allpass '
              'coefficients); 2 samples in, 1 out.'),
    0x8CD4E: ('2x upsampler (half-band)', ['audio', 'resample'], 'Same half-band filter, 1 sample in, 2 out.'),
    0x8EA50: ('RTOS dispatcher', ['rtos'], 'Interrupt dispatcher; switches to the secondary register set.'),
    0x1731DE: ('stock 10 Hz tick callback', ['rtos', 'timer'], 'Posts an RTOS object; its vector TMZLI is masked, '
               'so it never fires.'),
    0x1752F2: ('SPORT shut-down / reset', ['audio-io'], 'Writes SPCTL0/1, SPMCTL and the four DMA chain pointers.'),
    0x175486: ('reads SPORT DMA index registers', ['audio-io'], 'Which half of the ping-pong buffer is live.'),
}
# addresses inside functions worth a note (not function starts)
SPOTS = {
    0x8C010: 'TMZHI vector: stock self-jump; our heartbeat / PC sampling installs here',
    0x8EBED: 'BIT SET IRPTL 0x80000000: the RTOS context-switch software interrupt (vector 0x8c0a4)',
    0x1728D2: 'rewrites the RSTI vector (the pattern our installs copy)',
    0x1754E8: 'TPERIOD = 45,000,000 (the 10 Hz tick)',
}

CALL = re.compile(r'\b(?:CALL|CJUMP)\b[^;]*?(0x[0-9a-f]+)', re.I)
HEX = re.compile(r'0x[0-9a-f]+', re.I)


def runs(addrs):
    out = []
    for a in sorted(addrs):
        if out and a <= out[-1][1] + 1:
            out[-1][1] = a
        else:
            out.append([a, a])
    return [(a, b + 1) for a, b in out]


def f32(h):
    return struct.unpack('<f', struct.pack('<I', h))[0]


def build(a):
    import visa_dis as vd
    img = vd.load(a[1])
    isa = runs(img.pm)
    sw = runs(img.sw)
    code = [(s, t, 'isa' if s < 0xC0000 else 'ours') for s, t in isa] + \
        [(s, t, 'visa' if s < DDR_SW else 'visa-ddr') for s, t in sw]

    def run_of(x):
        for s, t, k in code:
            if s <= x < t:
                return s, t, k
        return None
    ins = {}
    for s, t, k in code:
        ins[(s, t)] = vd.disasm_pm(img.pm, s, t) if k in ('isa', 'ours') else vd.disasm(img.sw, s, t)
    starts = {s for s, _, _ in code}
    for (s, t), lst in ins.items():
        for i in lst:
            m = CALL.search(i.text or '')
            if m and run_of(int(m.group(1), 16)):
                starts.add(int(m.group(1), 16))
    reg = {}
    for k, v in img.dm.items():
        if run_of(v):
            starts.add(v)
            if REGISTRY[0] <= k < REGISTRY[1]:
                reg.setdefault(v, []).append(k)
    starts = sorted(starts)
    funcs = {}
    for i, s in enumerate(starts):
        rs, rt, kind = run_of(s)
        e = min([x for x in starts[i + 1:i + 2] if x < rt] + [rt])
        funcs[s] = dict(hex=f'{s:#x}', addr=s, end=e, words=e - s, kind=kind, region=region(s, kind), callers=[], callees=[],
                        registry=[], features={}, role='', notes=[], tags=[], tripwire=None, profiles={})
    fstarts = sorted(funcs)
    import bisect

    def owner(x):
        j = bisect.bisect_right(fstarts, x) - 1
        return fstarts[j] if j >= 0 and x < funcs[fstarts[j]]['end'] else None
    for (s, t), lst in ins.items():
        for i in lst:
            f = owner(i.addr)
            if f is None:
                continue
            d = funcs[f]['features']
            txt = i.text or ''
            u = txt.upper()
            d['instructions'] = d.get('instructions', 0) + 1
            if ' DO ' in ' ' + u:
                d['loops'] = d.get('loops', 0) + 1
            if 'RECIPS' in u:
                d['recips'] = d.get('recips', 0) + 1
            if 'RSQRTS' in u:
                d['rsqrts'] = d.get('rsqrts', 0) + 1
            if 'MODE1 0X200000' in u or 'PEYEN' in u:
                d['simd'] = True
            m = CALL.search(txt)
            if m:
                c = owner(int(m.group(1), 16))
                if c is not None:
                    if c not in funcs[f]['callees']:
                        funcs[f]['callees'].append(c)
                    if f not in funcs[c]['callers']:
                        funcs[c]['callers'].append(f)
            for h in HEX.findall(txt):
                v = int(h, 16)
                if 0x3C000000 <= v <= 0x47000000 or 0xBC000000 <= v <= 0xC7000000:
                    fl = d.setdefault('floats', [])
                    if len(fl) < 8 and round(f32(v), 6) not in fl:
                        fl.append(round(f32(v), 6))
                elif re.search(r'DM\(' + h, txt, re.I):
                    dm = d.setdefault('dm_abs', [])
                    if len(dm) < 8 and v not in dm:
                        dm.append(v)
    for v, ks in reg.items():
        f = owner(v)
        if f is not None:
            funcs[f]['registry'] += [dict(dm=k, to=v) for k in ks]
            funcs[f]['tags'].append('registry-entry')
    for s, (role, tags, note) in ROLES.items():
        f = owner(s)
        if f is not None:
            funcs[f]['role'] = role
            funcs[f]['tags'] += tags
            funcs[f]['notes'].append(note)
    for s, note in SPOTS.items():
        f = owner(s)
        if f is not None:
            funcs[f]['notes'].append(f'{s:#x}: {note}')
    if '--tw' in a:
        tw = json.load(open(a[a.index('--tw') + 1]))
        tim = json.load(open(a[a.index('--timing') + 1])) if '--timing' in a else {}
        for t in tw:
            f = owner(t['f'])
            if f is None:
                continue
            ev = sorted(name for name, hits in tim.items() if any(h == t['k'] or (isinstance(h, dict) and h.get('k') == t['k'])
                                                                  for h in hits))
            funcs[f]['tripwire'] = dict(k=t['k'], entry=t['f'], fired_on=ev)
            funcs[f]['tags'].append(f'tw{t["k"]}')
            if ev and not any(e.startswith('steady') for e in ev):
                funcs[f]['tags'].append('setup-only')
    if '--scan' in a:
        for o in json.load(open(a[a.index('--scan') + 1])):
            f = owner(o['f'])
            if f is not None and not o['ok']:
                funcs[f]['notes'].append(f'DDR move scan: not movable ({o["why"]})')
    if '--moved' in a:
        for m in json.load(open(a[a.index('--moved') + 1])):
            f = owner(m['lo'])
            if f is not None:
                funcs[f]['tags'].append('moved-ddr')
                funcs[f]['notes'].append(f'moved to DDR2 short-word {m["dst"]:#x} by ddrmove_patch.py (image mvG, '
                                         f'{m["lo"]:#x}..{m["hi"]:#x})')
    old = load(missing_ok=True)
    for f in funcs.values():                      # keep notes and profiles added earlier
        o = old['functions'].get(str(f['addr'])) if old else None
        if o:
            f['notes'] += [n for n in o['notes'] if n not in f['notes']]
            f['profiles'] = o['profiles']
        f['tags'] = sorted(set(f['tags']))
    out = dict(image=os.path.basename(a[1]), functions={str(k): v for k, v in sorted(funcs.items())},
               profiles=old['profiles'] if old else {})
    save(out)
    kinds = {}
    for f in funcs.values():
        kinds[f['kind']] = kinds.get(f['kind'], 0) + 1
    print(f'dsp_map: {len(funcs)} functions ({", ".join(f"{v} {k}" for k, v in sorted(kinds.items()))}) -> {MAP}')


def region(s, kind):
    if kind in ('isa', 'ours'):
        return f'internal PM (ISA) {"block 2, our code" if s >= 0xC0000 else ""}'.strip()
    if kind == 'visa-ddr':
        return 'DDR2 (VISA)'
    return 'internal (VISA short-word)'


def load(missing_ok=False):
    if not os.path.exists(MAP):
        if missing_ok:
            return None
        sys.exit(f'dsp_map: no map yet ({MAP}); run build first')
    return json.load(open(MAP))


def save(m):
    os.makedirs(os.path.dirname(MAP), exist_ok=True)
    json.dump(m, open(MAP, 'w'), indent=1)


def owner_of(m, x):
    best = None
    for k, f in m['functions'].items():
        if f['addr'] <= x < f['end']:
            best = f
    return best


def short(f, extra=''):
    t = ','.join(f['tags'])
    return f"{f['addr']:#08x} {f['kind']:8s} {f['words']:5d}w {f['role'][:40]:40s} {t[:50]}{extra}"


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == 'build':
        build(a)
    elif a[0] == 'profile':
        m = load()
        name, d = a[1], json.load(open(a[2]))
        base = a[a.index('--base') + 1] if '--base' in a else None
        st = json.load(open(a[a.index('--table') + 1]))['starts']
        tot = sum(d['counts']) or 1
        share = {}
        for i, s in enumerate(st):
            if d['counts'][i]:
                f = owner_of(m, s)
                if f is not None:
                    share[f['addr']] = share.get(f['addr'], 0) + 100 * d['counts'][i] / tot
        m['profiles'][name] = dict(samples=d['samples'], seconds=d.get('seconds'), base=base)
        for k, f in m['functions'].items():
            p = share.get(f['addr'], 0.0)
            if p or base:
                e = dict(share=round(p, 3))
                if base:
                    e['delta'] = round(p - f['profiles'].get(base, {}).get('share', 0.0), 3)
                if p or e.get('delta'):
                    f['profiles'][name] = e
        save(m)
        print(f'dsp_map: profile {name}: {len(share)} functions sampled')
    elif a[0] == 'note':
        m = load()
        f = owner_of(m, int(a[1], 16))
        f['notes'].append(' '.join(a[2:]))
        save(m)
        print(short(f))
    elif a[0] == 'find':
        f = owner_of(load(), int(a[1], 16))
        print(json.dumps(f, indent=1) if f else 'no function there')
    elif a[0] == 'grep':
        rx = re.compile(' '.join(a[1:]), re.I)
        for f in load()['functions'].values():
            hay = ' '.join([f['role'], ' '.join(f['notes']), ' '.join(f['tags']), json.dumps(f['features'])])
            if rx.search(hay):
                print(short(f))
    elif a[0] == 'top':
        n = int(a[2]) if len(a) > 2 else 20
        fs = [f for f in load()['functions'].values() if a[1] in f['profiles']]
        for f in sorted(fs, key=lambda f: -f['profiles'][a[1]]['share'])[:n]:
            p = f['profiles'][a[1]]
            print(short(f, f"  {p['share']:5.1f}%" + (f" ({p['delta']:+.1f})" if 'delta' in p else '')))
    elif a[0] == 'export':
        # our findings only, for the repo: no instruction-derived detail (constants, data addresses, call graph)
        m = load()
        keep = {}
        for f in m['functions'].values():
            ours = [t for t in f['tags'] if t != 'registry-entry']
            if f['role'] or f['notes'] or ours or f['tripwire'] or f['profiles']:
                keep[f['hex']] = {k: f[k] for k in ('hex', 'words', 'kind', 'role', 'notes', 'profiles') if f[k]}
                keep[f['hex']]['tags'] = ours
                if f['tripwire']:
                    keep[f['hex']]['tripwire'] = {k: v for k, v in f['tripwire'].items() if k != 'entry'}
        out = a[1] if len(a) > 1 else os.path.join(R, 'docs', 'dsp-map.json')
        json.dump(dict(about='HX Effects DSP functions: our findings (tools/dsp_map.py export). Addresses are VISA '
                       'short-word or ISA PM; profiles are % of PC samples (tools/pcs_usb.py).',
                       profiles=m['profiles'], functions=keep), open(out, 'w'), indent=1)
        print(f'dsp_map: {len(keep)} functions exported to {out}')
    elif a[0] == 'tag':
        for f in load()['functions'].values():
            if a[1] in f['tags']:
                print(short(f))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
