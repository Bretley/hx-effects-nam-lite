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
HB_CNT = 0xE7A11                  # the resident heartbeat's interrupt counter (hbresident_patch.py: HB_DATA + 0x11)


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
