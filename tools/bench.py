#!/usr/bin/env python3
"""bench.py - one command for everything we do to the unit over USB.

usage: python tools/bench.py COMMAND ...      (python tools/bench.py help COMMAND: that tool's own usage)

  status                          does the unit answer: memory window, DSP heartbeat (rate), HardFault record
  log [--follow] [-o FILE]        the ARM app's log (reading it empties it)            -> memwin.py log
  fault                           the HardFault record                                 -> memwin.py fault
  arm peek ADDR [N]               N bytes of ARM memory (USB core's view)              -> memwin.py peek
  arm poke ADDR VALUE             one 32-bit word (careful)                            -> memwin.py poke
  dsp read ADDR [N] [-o FILE]     N DSP words (normal-word address; FILE: raw LE words)
  dsp write ADDR VALUE..          DM(ADDR..) = VALUE.. (careful), read back
  dsp snap|regs|time|stride|endloop ...   the heartbeat's own commands             -> dsp_cmd.py
  load [SECONDS] [--top N]        DSP load: the share of heartbeat samples outside the idle loop, and (--top) the
                                  functions the samples fell in (firmware/dsp_map.json); no table, no flash
  presets baseline|check|accept   the preset guardrail                                 -> preset_health.py
  preset ...                      read / send / list presets                           -> preset_send.py
  ir ...                          User IR slots                                        -> ir_upload.py
  triage record|compare|list      what a boot logged, per build                        -> triage.py
  flash IMAGE                     flash, with the preset check before and after        -> flash.py flash IMAGE -y --check-presets
  hotpatch apply|revert|state     DSP code into the running unit, no flash             -> hotpatch.py
  pcs snap|run|report             PC sampling counters                                 -> pcs_usb.py
  reset [--dry]                   full USB reset of a stuck unit (last resort)         -> hx_reset.py

DSP reads and writes go through the heartbeat interrupt: an image with the resident heartbeat (hbresident_patch.py
on the usb-playback branch) answers with any preset loaded; older HOSTPROBE_HB=1 images only with the Probe loaded.
Close HX Edit first: it holds the unit's USB interface.
"""
import os
import runpy
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, 'sharc'), os.path.join(ROOT, 're')]

FORWARD = {                       # command -> (script, argv prefix)
    'log': ('memwin.py', ['log']),
    'fault': ('memwin.py', ['fault']),
    'presets': ('preset_health.py', []),
    'preset': ('preset_send.py', []),
    'ir': ('ir_upload.py', []),
    'triage': ('triage.py', []),
    'hotpatch': ('hotpatch.py', []),
    'pcs': ('pcs_usb.py', []),
    'reset': ('hx_reset.py', []),
}
DSP_CMD = {'snap', 'regs', 'time', 'stride', 'endloop'}
HB_CNT = 0xE7A11                  # the resident heartbeat's interrupt counter (hbresident_patch.py: HB_DATA + 0x11);
                                  # HB_PC, the interrupted PC, follows it
IDLE = ((0x172769, 0x1729AE),)    # the VISA idle loop: its samples sit on two PCs (0x172996/7), a spin
DISPATCH = (0x8CB37, 0x8CBB8)     # the ISA audio-graph dispatcher: its samples spread over the function, so work
                                  # (docs/dsp-heaps-findings.md counted it with the idle loop)


def run(script, argv):
    sys.argv = [os.path.join(HERE, script)] + argv
    runpy.run_path(sys.argv[0], run_name='__main__')


def num(s):
    return int(s, 0)


def dsp_client():
    import hotpatch
    return hotpatch.Dsp()


def status():
    import memwin as mw
    try:
        u = mw.Usb()
    except SystemExit as e:
        sys.exit(f'status: no unit on USB ({e})')
    except Exception as e:
        sys.exit(f'status: no unit on USB ({type(e).__name__}: {e})')
    try:
        wr, rd = mw.log_channel(u)
        rec = mw.words(u, mw.REC, 6)
        print(f'memory window: answers; log {(wr - rd) % mw.LOG_SIZE} bytes unread; HardFault: '
              + ('none' if rec[0] == 0 else f'RECORDED (frame at {rec[0]:#x}): bench.py fault'))
    finally:
        u.close()
    try:
        d = dsp_client()
    except BaseException as e:
        print(f'DSP heartbeat: no ({e})')
        return
    try:
        a = d.read(HB_CNT, 1)[0]
        t = time.time()
        time.sleep(1)
        b = d.read(HB_CNT, 1)[0]
        rate = (b - a) / (time.time() - t)
        print(f'DSP heartbeat: answers; resident counter {rate:.0f}/s' if rate > 0 else
              'DSP heartbeat: answers; the resident counter is not moving (an older heartbeat image?)')
    except BaseException as e:
        print(f'DSP heartbeat: no answer ({e})')
    finally:
        d.u.close()


def load(argv):
    import collections
    secs = float(argv[0]) if argv and not argv[0].startswith('-') else 10.0
    top = int(argv[argv.index('--top') + 1]) if '--top' in argv else 0
    d = dsp_client()
    pcs, last, t = [], None, time.time()
    try:
        while time.time() - t < secs:
            cnt, pc = d.read(HB_CNT, 2)
            if cnt != last:                              # a new interrupt: a new sample
                last = cnt
                pcs.append(pc & 0x1FFFFFF)               # ISA PCs can carry bit 25
    finally:
        d.u.close()
    n = len(pcs)
    if n < 50 or len(set(pcs)) < 2:
        sys.exit(f'load: {n} samples, {len(set(pcs))} distinct PCs: no resident heartbeat answering?')
    idle = sum(any(a <= p < b for a, b in IDLE) for p in pcs)
    err = 200 * (0.25 / n) ** 0.5
    disp = sum(DISPATCH[0] <= p < DISPATCH[1] for p in pcs)
    print(f'DSP load {100 * (n - idle) / n:.1f}% (+/- {err:.1f}), idle loop {100 * idle / n:.1f}%, of the load the graph '
          f'dispatcher {100 * disp / n:.1f}%: {n} samples in {secs:.0f} s')
    if top:
        import dsp_map
        m = dsp_map.load(missing_ok=True)
        if not m:
            sys.exit('load --top: no firmware/dsp_map.json (tools/dsp_map.py build IMAGE)')
        starts = sorted((f['addr'], f['end'], f) for f in m['functions'].values())
        import bisect
        keys = [a for a, _, _ in starts]
        by = collections.Counter()
        for p in pcs:
            i = bisect.bisect_right(keys, p) - 1
            f = starts[i][2] if i >= 0 and starts[i][0] <= p < starts[i][1] else None
            by[f['addr'] if f else None] += 1
        fns = {f['addr']: f for _, _, f in starts}
        for a, c in by.most_common(top):
            label = dsp_map.short(fns[a]) if a is not None else '(outside every mapped function)'
            print(f'{100 * c / n:5.1f}%  {label}')


def dsp(argv):
    if argv[:1] and argv[0] in DSP_CMD:
        return run('dsp_cmd.py', argv)
    if argv[:1] == ['read'] and len(argv) >= 2:
        a = num(argv[1])
        n = num(argv[2]) if len(argv) > 2 and not argv[2].startswith('-') else 1
        out = argv[argv.index('-o') + 1] if '-o' in argv else None
        d = dsp_client()
        try:
            w = d.read(a, n)
        finally:
            d.u.close()
        if out:
            import struct
            open(out, 'wb').write(struct.pack(f'<{len(w)}I', *w))
            print(f'{len(w)} words from {a:#x} -> {out}')
        else:
            for k in range(0, len(w), 8):
                print(f'{a + k:#08x}: ' + ' '.join(f'{x:08x}' for x in w[k:k + 8]))
        return
    if argv[:1] == ['write'] and len(argv) >= 3:
        a, vals = num(argv[1]), [num(x) & 0xFFFFFFFF for x in argv[2:]]
        d = dsp_client()
        try:
            d.write(a, vals)
            back = d.read(a, len(vals))
        finally:
            d.u.close()
        print(f'wrote {len(vals)} at {a:#x}: ' + ('read back OK' if back == vals else
                                                  'READ BACK DIFFERS: ' + ' '.join(f'{x:08x}' for x in back)))
        return
    sys.exit(__doc__)


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    cmd, rest = a[0], a[1:]
    if cmd == 'help' and rest:
        sub = {'arm': 'memwin.py', 'dsp': 'dsp_cmd.py', 'flash': 'flash.py', **{k: v[0] for k, v in FORWARD.items()}}
        mod = sub.get(rest[0])
        if not mod:
            sys.exit(__doc__)
        import ast
        print(ast.get_docstring(ast.parse(open(os.path.join(HERE, mod), encoding='utf-8').read())))
    elif cmd == 'status':
        status()
    elif cmd == 'load':
        load(rest)
    elif cmd in FORWARD:
        script, pre = FORWARD[cmd]
        run(script, pre + rest)
    elif cmd == 'arm' and rest[:1] and rest[0] in ('peek', 'poke'):
        run('memwin.py', rest)
    elif cmd == 'dsp':
        dsp(rest)
    elif cmd == 'flash' and len(rest) >= 1:
        run('flash.py', ['flash', rest[0], '-y', '--check-presets'] + rest[1:])
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
