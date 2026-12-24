#!/usr/bin/env python3
"""check.py - build the effects and run every check, in one command.

usage: python tools/check.py [--jobs N] [--only WORD] [--no-sharc]

  1. make all out/libfx.so in effects/ (the C reference, its tests' programs, the library the SHARC checks load)
  2. make test (the C tests)
  3. every line of the Makefile's sharc-check recipe (each kernel against the C reference in ssim, and the heartbeat's
     simulator checks), N at a time (default: half the CPU threads), each with its own log in build/check/

Prints one line per step and a last line: ALL OK, or what failed (its log's path). --only WORD runs only the SHARC
checks whose line contains WORD.

Toolchain: make and a gcc that builds the Makefile's strict flags (-Werror -Wconversion ...). If make is not on PATH,
or gcc is older than 9, the first of $W64DEVKIT/bin, E:/Tools/w64devkit/bin, C:/w64devkit/bin that has both is put
first on PATH (w64devkit: a portable 64-bit gcc + make for Windows, https://github.com/skeeto/w64devkit).
The Go simulator (build/ssimgo/ssimgo.dll, tools/sharc/ssim_go.py --build) is used when it is built (SSIM_GO=1),
unless SSIM_GO is set already.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
FX = os.path.join(ROOT, 'effects')
LOGS = os.path.join(ROOT, 'build', 'check')


def gcc_major(env):
    gcc = shutil.which('gcc', path=env['PATH'])
    if not gcc:
        return 0
    try:
        out = subprocess.run([gcc, '-dumpversion'], capture_output=True, text=True, env=env).stdout.strip()
        return int(out.split('.')[0])
    except (OSError, ValueError):
        return 0


def toolchain(env):
    if shutil.which('make', path=env['PATH']) and gcc_major(env) >= 9:
        return 'PATH'
    dirs = ([os.path.join(os.environ['W64DEVKIT'], 'bin')] if os.environ.get('W64DEVKIT') else []) + \
        ['E:/Tools/w64devkit/bin', 'C:/w64devkit/bin']
    for d in dirs:
        if os.path.isfile(os.path.join(d, 'make.exe')) and os.path.isfile(os.path.join(d, 'gcc.exe')):
            env['PATH'] = d + os.pathsep + env['PATH']
            return d
    sys.exit('check.py: no make and gcc >= 9 found (put them on PATH, or set W64DEVKIT to a w64devkit folder)')


def sharc_lines():
    mk = open(os.path.join(FX, 'Makefile'), encoding='utf-8').read()
    body = mk.split('\nsharc-check:', 1)[1].split('\n\n', 1)[0]
    return [ln.strip()[len('$(PY) '):] for ln in body.splitlines()[1:] if ln.strip().startswith('$(PY) ')]


def run_step(name, cmd, env, cwd=FX):
    cmd = [shutil.which(cmd[0], path=env['PATH']) or cmd[0]] + cmd[1:]   # Windows looks a bare name up on our own PATH
    log = os.path.join(LOGS, re.sub(r'[^A-Za-z0-9_.-]+', '_', name)[:80] + '.log')
    t = time.time()
    with open(log, 'w', encoding='utf-8', errors='replace') as f:
        rc = subprocess.run(cmd, cwd=cwd, env=env, stdout=f, stderr=subprocess.STDOUT).returncode
    return name, rc, time.time() - t, log


def main():
    a = sys.argv[1:]
    jobs = int(a[a.index('--jobs') + 1]) if '--jobs' in a else max(1, (os.cpu_count() or 2) // 2)
    only = a[a.index('--only') + 1] if '--only' in a else None
    os.makedirs(LOGS, exist_ok=True)
    env = dict(os.environ)
    where = toolchain(env)
    env['CC'] = 'gcc'
    if 'SSIM_GO' not in env and os.path.isfile(os.path.join(ROOT, 'build', 'ssimgo', 'ssimgo.dll')):
        env['SSIM_GO'] = '1'
    py = sys.executable
    print(f'toolchain: {where} (gcc {gcc_major(env)}); simulator: {"Go" if env.get("SSIM_GO") else "Python"}; jobs {jobs}')
    failed = []
    for name, cmd in (('make all', ['make', '-s', f'-j{jobs}', 'all', 'out/libfx.so', f'PY={py}']),
                      ('make test', ['make', '-s', 'test', f'PY={py}'])):
        n, rc, dt, log = run_step(name, cmd, env)
        print(f'  {"ok  " if rc == 0 else "FAIL"} {n} ({dt:.0f} s)' + ('' if rc == 0 else f': {log}'))
        if rc:
            sys.exit(f'FAILED: {n} (see {log})')
    if '--no-sharc' not in a:
        lines = [ln for ln in sharc_lines() if not only or only in ln]
        t = time.time()
        with ThreadPoolExecutor(jobs) as ex:
            for n, rc, dt, log in ex.map(lambda ln: run_step(ln, [py] + ln.split(), env), lines):
                print(f'  {"ok  " if rc == 0 else "FAIL"} {n} ({dt:.0f} s)' + ('' if rc == 0 else f': {log}'))
                if rc:
                    failed.append(n)
        print(f'  {len(lines)} SHARC checks in {time.time() - t:.0f} s')
    print('ALL OK' if not failed else f'FAILED: {len(failed)}: ' + '; '.join(failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
