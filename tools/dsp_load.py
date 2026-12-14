#!/usr/bin/env python3
"""dsp_load.py - measure the HX Effects' DSP load with the probe image's "Probe" block and the Mac's microphone.

usage:
  .venv/bin/python tools/dsp_load.py listen [--seconds S] [--device NAME] [--save REC.wav]
        record the unit's output from a microphone (default: the Mac's own), decode the Probe's frames, print the load
  .venv/bin/python tools/dsp_load.py measure SLOT [MODEL ...] [--seconds S] [--device NAME] [--save REC.wav]
        build a preset in SLOT: a Probe on Noise, the MODELs (firmware model names, as preset_send.py models lists
        them), a Probe on Load; switch to it, listen, then put SLOT back exactly as it was and switch back to the
        preset that was loaded. No MODEL: the two Probes alone (the base load). --silent: the first Probe silent.
  .venv/bin/python tools/dsp_load.py sweep SLOT [--categories amp,reverb,...] [--start N] [--limit N] [--only M1,M2] [--seconds S]
                                                               [--corners] [--out FILE.jsonl]
        every model alone between the two Probes, in SLOT (backed up once, put back at the end), heavy categories
        first, the base (the Probes alone) again every 25 models; a line of JSON a result (build/dsp_load/); stops if
        the base gives no frames after three silent models. One point a model: its factory knobs with noise in.
        --corners: six (silent, noise, all knobs at max, all at min, two seeded random sets; all but the first with
        noise), the model's figure being its worst point.
  .venv/bin/python tools/dsp_load.py models                    the models a sweep goes through, in its order
  .venv/bin/python tools/dsp_load.py decode REC.wav            a recording made before
  .venv/bin/python tools/dsp_load.py selftest                  the C reference's frames, through a simulated path

Needs: the rig image on the unit (python build.py full -- --dsprig: the Probe resident in Geiger's place,
Distortion > Mono > "Probe", so measuring an overlay effect swaps nothing the Probe causes), HX Edit closed, and the
unit's output audible to the microphone (an amp or monitor; turn it up until the bursts are clearly heard, not
distorted). The tool builds each preset as Probe (Noise: white noise at Level 0.25, -12 dBFS peak, so the block under
test has a signal) -> the block -> Probe (Load: it replaces the sound with its bursts, one every 2.22 s of 10 ms tones,
so a 12 s recording holds four or five frames). Both Probes are in the base reading.

The load: the DSP's idle word (DM 0xc28c9 on the HX Effects, its HX Stomp twin at 0xc2fd5), read by the Probe every
16-sample call. Each frame carries its value at the frame's start and its lowest since the last frame (the busiest
moment). On the HX Stomp the word reads as the idle percentage of a call, 1,509 cycles a point, so a call is about
150,900 cycles. This tool prints the raw word and the load it implies under that reading; check the first readings
against an empty preset before relying on the scale.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import input_level as il  # noqa: E402

PY = sys.executable
PROBE_IMAGE = os.path.join(ROOT, 'build', 'HX_Effects_v3.80.0_NAM_Amps_Effects_DspRig.hxf')
if not os.path.isfile(PROBE_IMAGE):     # the no-NAM rig (build.py full --no-nam -- --dsprig): NAM leaves no room for it
    PROBE_IMAGE = os.path.join(ROOT, 'build', 'HX_Effects_v3.80.0_Amps_Effects_NoNam_DspRig.hxf')
PROBE_IMAGE = os.environ.get('DSP_LOAD_IMAGE', PROBE_IMAGE)   # the image on the unit, when it is another rig build
PROBE_MODEL = 'HD2_DistMegaphoneMono'       # Geiger's host; the rig image (--dsprig) puts the resident Probe there
LOAD = 2                                    # the Probe's Mode Load: 6 words of 10 ms symbols, a frame 2.22 s
NOISE = 3                                   # Mode Noise: white noise at Level, the input ignored
NOISE_LEVEL = 0.05                          # -26 dBFS peak: quiet in headphones (was 0.25; the user asked, 2026-12-13)
POINTS = ('noise',)                         # a sweep's points a model (--corners: CORNERS)
CORNERS = ('silent', 'noise', 'max', 'min', 'rand1', 'rand2')
MAGIC_L, LSYM, LPILOT, LNWORDS = 0x5052424C, 480, 20, 6
DEVICE = 'MacBook Air Microphone'
LEVEL = 0.1                                 # the Probe's Level knob: its bursts' peak (1.0 = full scale; was 0.5, quieter on request)
CYCLES_A_POINT = 1509                       # the HX Stomp's calibration (nocaseguy, KIT_UNIT_MEASUREMENTS.md)


RECORDER = os.path.join(ROOT, 'build', 'mac_record')


def record(seconds, device, path):
    """Record from the Mac's default input with tools/mac_record.swift (built on first use), which keeps every
    sample; ffmpeg only if there is no Swift (its AVFoundation capture drops 5-10% of the buffers on this Mac, which
    breaks frames: --device then picks its input). On Windows: sounddevice, --device an input's index or name
    (python -m sounddevice lists them), its first channel."""
    if os.name == 'nt':
        import sounddevice as sd
        dev = int(device) if str(device).isdigit() else (None if device == DEVICE else device)
        info = sd.query_devices(dev, 'input')
        rate = int(info['default_samplerate'])
        x = sd.rec(int(seconds * rate), samplerate=rate, channels=min(2, int(info['max_input_channels'])),
                   dtype='float32', device=dev)
        sd.wait()
        x = x.astype(np.float64)
        il.write_wav(path, x, rate)
        return x[:, 0], rate
    src = os.path.join(HERE, 'mac_record.swift')
    if shutil.which('swiftc') and (not os.path.isfile(RECORDER) or os.path.getmtime(RECORDER) < os.path.getmtime(src)):
        subprocess.run(['swiftc', '-O', src, '-o', RECORDER], check=True, capture_output=True)
    if os.path.isfile(RECORDER):
        r = subprocess.run([RECORDER, str(seconds), path], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f'dsp_load.py: recording failed: {(r.stdout + r.stderr).strip()[-300:]}')
        x, rate = il.read_wav(path)
        return (x[:, 0] if x.ndim > 1 else x), rate
    if not shutil.which('ffmpeg'):
        sys.exit('dsp_load.py: ffmpeg not found (brew install ffmpeg)')
    r = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-i', f':{device}',
                        '-t', str(seconds), '-ac', '1', '-ar', '48000', '-y', path], capture_output=True, text=True)
    if r.returncode or not os.path.isfile(path):
        sys.exit(f'dsp_load.py: recording from {device!r} failed: {r.stderr.strip()[-300:]}\n'
                 '(the devices: ffmpeg -f avfoundation -list_devices true -i "")')
    x, rate = il.read_wav(path)
    return (x[:, 0] if x.ndim > 1 else x), rate


def f32(u):
    return struct.unpack('<f', struct.pack('<I', u))[0]


def reading(u):
    """The idle word as a percentage, if it reads as one (float 0..100, else an integer 0..100), else None."""
    f = f32(u)
    if 0.0 <= f <= 100.0 and u != 0:
        return f
    if u <= 100:
        return float(u)
    return None


def ldecode(x, rate):
    """The Probe's Load frames (Mode Load) in a recording: [sync, magic, frames, idle now, idle lowest, sum].
    The pilot first (input_level.decode); if that finds nothing, a search for the sync word itself, for a path that
    loses the 6 kHz pilot (a laptop's microphone off-axis to a guitar speaker hears 2 and 4 kHz, hardly 6)."""
    got = {w[2]: w for w in il.decode(x, rate, LSYM, LPILOT, LNWORDS) if w[1] == MAGIC_L}
    for w in sync_search(x, rate):                    # both, so a frame either one misses is still found
        got.setdefault(w[2], w)
    return [got[k] for k in sorted(got)]


def sync_search(x, rate, max_wrong=3):
    """Frames found by their sync word alone: 2 and 4 kHz powers on a grid of 1/8 symbol, each candidate start's 32
    sync bits compared at once, the best start in each run of matches read out and kept if its checksum holds."""
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()
    sps = LSYM * rate / 48000.0
    hop = sps / 8
    tn = il.Tones(x, rate)
    grid = np.arange(0, len(x) - sps, hop)
    a, b = np.round(grid + 0.2 * sps).astype(np.int64), np.round(grid + 0.8 * sps).astype(np.int64)
    p0, p1 = tn.power(il.F0, a, b), tn.power(il.F1, a, b)
    floor = {il.F0: float(np.percentile(p0, 10)) / 0.6, il.F1: float(np.percentile(p1, 10)) / 0.6}
    q0, q1 = np.maximum(p0 - 0.6 * floor[il.F0], 0), np.maximum(p1 - 0.6 * floor[il.F1], 0)
    gain = {il.F0: max(float(np.percentile(q0, 98)), 1e-30), il.F1: max(float(np.percentile(q1, 98)), 1e-30)}
    bit = (q1 / gain[il.F1] > q0 / gain[il.F0]).astype(np.int8)
    want = np.array([(il.SYNC >> (31 - j)) & 1 for j in range(32)], dtype=np.int8)
    n = len(bit) - 8 * (32 * LNWORDS)
    if n <= 0:
        return []
    idx = np.arange(n)[:, None] + 8 * np.arange(32)[None, :]
    wrong = (bit[idx] != want[None, :]).sum(axis=1)
    frames, i = [], 0
    while i < n:
        if wrong[i] > max_wrong:
            i += 1
            continue
        j = i
        while j < n and wrong[j] <= max_wrong:
            j += 1
        k = i + int(np.argmin(wrong[i:j]))
        for start in (grid[k] + d * hop / 4 for d in range(-4, 5)):
            bits, margin = il.bits_at(tn, start, sps, 32 * LNWORDS, gain, floor)
            w = repair(bits, margin)
            if w:
                frames.append(w)
                break
        i = j + 8 * 32 * LNWORDS
    return frames


def frame_ok(w):
    return (len(w) == LNWORDS and w[0] == il.SYNC and w[1] == MAGIC_L and w[5] == sum(w[1:5]) & 0xFFFFFFFF
            and reading(w[3]) is not None and reading(w[4]) is not None)


def repair(bits, margin, weakest=10, most=3):
    """A Load frame from its bits, mending a few: words 0 and 1 are known (the sync and magic words), so they are
    set; then, if the checksum fails, up to `most` of the `weakest` least certain bits of words 2-5 are flipped, each
    set of flips tried in turn, and the first that makes the checksum hold (and both idle words read as percentages)
    is kept. A room's noise costs a 192-bit frame one or two bits at a time; a 32-bit checksum makes a wrong mend
    from at most 175 tries about 4e-8 likely. None if nothing holds."""
    import itertools
    if len(bits) < 32 * LNWORDS:
        return None
    b = np.array(bits[:32 * LNWORDS], dtype=np.uint8)
    b[:64] = [(v >> (31 - j)) & 1 for v in (il.SYNC, MAGIC_L) for j in range(32)]
    w = il.words_of(b)
    if frame_ok(w):
        return w
    weak = 64 + np.argsort(np.asarray(margin[64:32 * LNWORDS]))[:weakest]
    for n in range(1, most + 1):
        for flips in itertools.combinations(weak, n):
            c = b.copy()
            c[list(flips)] ^= 1
            w = il.words_of(c)
            if frame_ok(w):
                return w
    return None


def report(frames, out=print):
    """Print each Load frame's idle words and the load they imply; return [(load now, load peak)] in percent."""
    if not frames:
        out('no frames decoded: is the Probe last on the path, Mode on Report, and its bursts clearly audible to the '
            'microphone (not distorted)?')
        return []
    res = []
    for w in frames:
        now, low = w[3], w[4]
        if w[2] <= 1 and len(frames) > 1:
            low = now                     # frame 1's lowest covers the preset loading (about 85%): not the block's
        pn, pl = reading(now), reading(low)
        line = f'frame {w[2]:4d}: idle word {now:#010x} (float {f32(now):.4g}), lowest {low:#010x} (float {f32(low):.4g})'
        if pn is not None and pl is not None:
            ln, lp = 100.0 - pn, 100.0 - pl
            res.append((ln, lp))
            line += f'  ->  load {ln:5.1f}% (~{ln * CYCLES_A_POINT:,.0f} cycles), peak {lp:5.1f}%'
        out(line)
    if res:
        a = np.array(res)
        out(f'load over {len(res)} frames: mean {a[:, 0].mean():.1f}%, peak {a[:, 1].max():.1f}% '
            f'(100% = about {100 * CYCLES_A_POINT:,} cycles a 16-sample call, if the HX Stomp\'s scale holds)')
    return res


def listen(seconds, device, save=None, out=print):
    path = save or os.path.join(tempfile.mkdtemp(prefix='dsp_load-'), 'rec.wav')
    out(f'listening for {seconds} s ...')
    x, rate = record(seconds, device, path)
    pk = float(np.abs(x).max()) if len(x) else 0.0
    out(f'recorded {len(x) / rate:.1f} s, peak {20 * np.log10(max(pk, 1e-9)):.1f} dBFS' +
        ('  (clipping: turn the unit down)' if pk > 0.99 else '') + (f'; saved {path}' if save else ''))
    return report(ldecode(x, rate), out)


def ps(*args, check=True, tries=3):
    """preset_send.py, tried up to three times: a USB answer now and then comes back garbled ("unexpected
    notification service answer"), and every command it runs here (read, build, write, load) is safe to repeat;
    write and build read back what they wrote."""
    for k in range(tries):
        r = subprocess.run([PY, os.path.join(HERE, 'preset_send.py'), *args], capture_output=True, text=True, cwd=ROOT)
        if not r.returncode:
            break
        if k + 1 < tries:
            print(f'preset_send.py {args[0]}: failed, trying again ({(r.stdout + r.stderr).strip()[-120:]})')
            time.sleep(3.0)
    if check and r.returncode:
        raise SystemExit(f'preset_send.py {" ".join(args)} failed:\n{(r.stdout + r.stderr).strip()[-600:]}')
    return r.stdout.strip()


def slot_name(slot, backup):
    """The borrowed slot's name, to write it back under: the dump holds none, so the list's (index, bank/slot, name)."""
    name = json.load(open(backup + '.json')).get('name')
    for line in ([] if name else ps('list').splitlines()):
        f = line.split(None, 2)
        if len(f) == 3 and slot.upper() in (f[0], f[1]):
            name = f[2].strip()
    return name or 'New Preset'


def chain(models, values=None, noise=True):
    """The blocks of a test preset: Probe (Noise, or silent), the models (values: a list a model, None for its
    defaults), Probe (Load)."""
    values = values or [None] * len(models)
    blocks = [dict(pos=1, model=PROBE_MODEL, on=True, values=[NOISE, NOISE_LEVEL if noise else 0.0])]
    for k, (m, v) in enumerate(zip(models, values)):
        blocks.append(dict(pos=k + 2, model=m, on=True, **({'values': v} if v is not None else {})))
    blocks.append(dict(pos=len(models) + 2, model=PROBE_MODEL, on=True, values=[LOAD, LEVEL]))
    if os.environ.get('DSP_LOAD_FXLOOP'):   # the recorder hears the unit through the FX Loop (an IR-2 in the loop)
        blocks.append(dict(pos=len(models) + 3, model='HD2_FXLoopMono1', on=True))
    return blocks


def corner_values(params, point, seed):
    """A model's knob values for a sweep point (None: its defaults)."""
    import random
    if point in ('silent', 'noise'):
        return None
    r = random.Random(f'{seed}:{point}')
    out = []
    for p in params:
        lo, hi = p['min'], p['max']
        if p['type'] == 1:
            out.append(bool(point == 'max') if point in ('max', 'min') else r.random() < 0.5)
        elif p['type'] == 2:
            out.append(hi if point == 'max' else lo if point == 'min' else r.randint(int(lo), int(hi)))
        else:
            out.append(hi if point == 'max' else lo if point == 'min' else r.uniform(lo, hi))
    return out


def measure(slot, models, seconds, device, save=None, noise=True):
    if not os.path.isfile(PROBE_IMAGE):
        sys.exit(f'dsp_load.py: {os.path.relpath(PROBE_IMAGE, ROOT)} not found: python build.py full -- --dsprig')
    if len(models) > 7:
        sys.exit('dsp_load.py: at most 7 models (the two Probes take the other places on the main path)')
    cur = ps('current').split()
    back_to = cur[1] if len(cur) > 1 else None
    tmp = tempfile.mkdtemp(prefix='dsp_load-')
    backup = os.path.join(tmp, 'backup')
    print(ps('read', slot, backup))
    old_name = slot_name(slot, backup)
    spec = dict(name='DSP Load Test', split=1, merge=10, blocks=chain(models, noise=noise))
    sp = os.path.join(tmp, 'spec.json')
    json.dump(spec, open(sp, 'w'))
    try:
        print(ps('build', slot, sp, '--image', PROBE_IMAGE))
        print(ps('load', slot))
        time.sleep(2.0)                                   # let the preset settle before listening
        res = listen(seconds, device, save)
    finally:
        print(ps('write', slot, backup + '.bin', old_name))
        if back_to:
            print(ps('load', back_to, check=False))
    return res


ORDER = ['amp', 'preamp', 'distortion', 'reverb', 'pitch', 'synth', 'delay', 'modulation', 'filter', 'dynamics', 'wah',
         'eq', 'cab', 'volume']
SKIP = ('Looper', 'Send', 'Return', 'FxLoop', 'FXLoop', 'ImpulseResponse', PROBE_MODEL)


def sweep_models(categories=None):
    """[(model, display, category)] of the probe image, heavy categories first; loops, sends/returns, IR blocks (they
    need an IR's MD5) and the Probe left out."""
    import patch_amp as pa
    import preset_send as ps_
    table = ps_.model_table(PROBE_IMAGE)[0]
    arc, _ = pa.load_l6ia_from_any(PROBE_IMAGE)
    pa.select_device(arc)
    info = pa.parse_entry3_full(bytes(pa.get_entry_swapped(arc, 3)))
    meta = {m['name']: m for m in info['models']}
    out = []
    for name in table:
        if not isinstance(name, str) or any(s in name for s in SKIP):
            continue
        m = meta.get(name) or {}
        cat = (m.get('meta') or {}).get('category', '?')
        if categories and cat not in categories:
            continue
        out.append((name, m.get('displayName', ''), cat))
    out.sort(key=lambda t: (ORDER.index(t[2]) if t[2] in ORDER else len(ORDER), t[0]))
    return out


def sweep(slot, seconds, device, outfile, categories=None, start=0, limit=None, base_every=25, only=None, points=POINTS):
    """Each model alone between the Probes, at each of `points`, in SLOT (backed up first, put back at the end); a line of JSON a
    result in OUTFILE. Stops when the base gives no frames after three silent models in a row."""
    models = sweep_models(categories)[start:]
    if only:
        models = [m for m in models if m[0] in only]
    if limit:
        models = models[:limit]
    import preset_send as ps_
    table = ps_.model_table(PROBE_IMAGE)[0]
    tmp = tempfile.mkdtemp(prefix='dsp_load-')
    backup = os.path.join(tmp, 'backup')
    print(ps('read', slot, backup))
    old_name = slot_name(slot, backup)
    os.makedirs(os.path.dirname(outfile), exist_ok=True)
    fh = open(outfile, 'a')
    quiet = lambda *a: None

    def one(blocks_models, label, values=None, noise=True):
        sp = os.path.join(tmp, 'spec.json')
        json.dump(dict(name='DSP Load Test', split=1, merge=10, blocks=chain(blocks_models, values, noise)), open(sp, 'w'))
        err = None
        for attempt in range(3):                          # a stray USB notification can upset one request
            r = subprocess.run([PY, os.path.join(HERE, 'preset_send.py'), 'build', slot, sp, '--image', PROBE_IMAGE],
                               capture_output=True, text=True, cwd=ROOT)
            if not r.returncode:
                r = subprocess.run([PY, os.path.join(HERE, 'preset_send.py'), 'load', slot], capture_output=True,
                                   text=True, cwd=ROOT)
            if not r.returncode:
                err = None
                break
            err = (r.stdout + r.stderr).strip()[-300:]
            time.sleep(3.0)
        if err:
            return dict(label=label, models=blocks_models, error=err)
        time.sleep(2.0)
        res = listen(seconds, device, None, out=quiet)
        rec = dict(label=label, models=blocks_models, t=time.strftime('%H:%M:%S'), frames=len(res),
                   load=[round(a, 2) for a, _ in res], peak=[round(b, 2) for _, b in res])
        return rec

    def base():
        return one([], 'base')

    silent, done = 0, 0
    try:
        b = base()
        fh.write(json.dumps(b) + '\n'); fh.flush()
        print(f'base: {b.get("load")} (frames {b.get("frames")})')
        if not b.get('frames'):
            raise SystemExit('the base gave no frames: is the unit\'s output audible to the microphone?')
        for k, (name, disp, cat) in enumerate(models):
            for point in points:
                vals = corner_values(table[name]['params'], point, name)
                rec = one([name], name, [vals], noise=point != 'silent')
                rec.update(display=disp, category=cat, point=point, **({'values': vals} if vals is not None else {}))
                fh.write(json.dumps(rec) + '\n'); fh.flush()
                lo = rec.get('load') or []
                print(f'{k + start:4d} {cat:11} {disp or name:24} {point:6} ' +
                      (f'error: {rec["error"][:80]}' if 'error' in rec else
                       f'load {np.median(lo):5.1f}% peak {max(rec["peak"]):5.1f}% ({rec["frames"]} frames)' if lo else 'no frames'),
                      flush=True)
                silent = silent + 1 if ('error' not in rec and not lo) else 0
            done += 1
            if silent >= 3 or (done % base_every == 0):
                for attempt in range(3):
                    b = base()
                    fh.write(json.dumps(b) + '\n'); fh.flush()
                    print(f'base: {b.get("load")} (frames {b.get("frames")})' + (f' error: {b["error"][:80]}' if 'error' in b else ''), flush=True)
                    if b.get('frames'):
                        break
                else:
                    raise SystemExit(f'stopped after {name}: the base gives no frames any more (unit or audio gone)')
                silent = 0
    finally:
        fh.close()
        try:
            print(ps('write', slot, backup + '.bin', old_name))
            print(ps('load', '1A', check=False))
        except SystemExit as e:
            print(f'COULD NOT RESTORE {slot}: {e} (backup kept at {backup}.bin)')
    print(f'{done} models measured ({len(points)} point{"s" if len(points) > 1 else ""} each); results in {outfile}')


def selftest():
    """The C reference's Probe frames, with an idle word set, through the decoder: the load comes back."""
    sys.path.insert(0, os.path.join(ROOT, 'effects', 'common'))
    import ctypes
    import kernel_rig as kr
    ref = kr.Reference(type('S', (), dict(name='hostprobe', order=['time', 'mode', 'level']))())
    st = ref.new()
    ref.lib.hostprobe_set_host(st, (ctypes.c_uint32 * 4)(0, 0, 0, 0), (ctypes.c_uint32 * 16)(*[0] * 16))
    idle = struct.unpack('<I', struct.pack('<f', 72.5))[0]
    ref.lib.hostprobe_set_idle(st, ctypes.c_uint32(idle))
    n = 16 * (((LPILOT + 32 * LNWORDS + 10) * LSYM * 5) // 16)
    out = np.zeros(n)
    kn = dict(time=0.5, mode=LOAD, level=0.25)   # the C reference keeps Time; the rig's knobs are Mode and Level
    for b in range(0, n, 16):
        y = ref.process(st, kn, [0.0] * 16)
        out[b:b + 16] = [f32(v) for v in y]
    rng = np.random.default_rng(5)
    rec = 0.3 * out + 0.0005 * rng.standard_normal(n)
    res = report(ldecode(rec, 48000))
    ok = len(res) >= 3 and all(abs(a - 27.5) < 1e-3 and abs(b - 27.5) < 1e-3 for a, b in res)
    print('SELFTEST OK' if ok else 'SELFTEST FAILED')
    return ok


def opt(a, name, kind=str, default=None):
    if name in a:
        i = a.index(name)
        v = kind(a[i + 1])
        del a[i:i + 2]
        return v
    return default


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    global LEVEL
    LEVEL = opt(a, '--level', float, LEVEL)
    seconds = opt(a, '--seconds', float, 12.0)
    device = opt(a, '--device', str, DEVICE)
    save = opt(a, '--save')
    cmd = a.pop(0)
    if cmd == 'listen':
        listen(seconds, device, save)
    elif cmd == 'measure' and a:
        silent = '--silent' in a
        a = [x for x in a if x != '--silent']
        measure(a[0], a[1:], seconds, device, save, noise=not silent)
    elif cmd == 'sweep' and a:
        cats = opt(a, '--categories')
        start, limit = opt(a, '--start', int, 0), opt(a, '--limit', int)
        only = opt(a, '--only')
        corners = '--corners' in a
        a = [x for x in a if x != '--corners']
        outfile = opt(a, '--out', str, os.path.join(ROOT, 'build', 'dsp_load', time.strftime('sweep-%Y%m%d-%H%M.jsonl')))
        sweep(a[0], seconds, device, outfile, cats.split(',') if cats else None, start, limit,
              only=set(only.split(',')) if only else None, points=CORNERS if corners else POINTS)
    elif cmd == 'models':
        for k, (n, d, c) in enumerate(sweep_models()):
            print(f'{k:4d} {c:11} {n:40} {d}')
    elif cmd == 'decode' and a:
        x, rate = il.read_wav(a[0])
        report(ldecode(x[:, 0] if x.ndim > 1 else x, rate))
    elif cmd == 'selftest':
        sys.exit(0 if selftest() else 1)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
