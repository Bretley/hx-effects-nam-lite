"""Rendering candidates through the amp's C model (the code the pedal runs, float32): fxrender_fit.exe MODEL IN OUT
knob=value ..., the candidate's parameters in environment variables (the model's TF_FIT* hooks).

A Renderer has its jobs (name, input WAV, knob args) written once; render(env, names) runs them on a thread pool
and returns {name: output}. With serve=True (the default) each thread has its own long-running renderer
(`fxrender serve MODEL`: commands over a pipe, inputs read once, samples back over the pipe), which avoids a
process start and two files per job; otherwise
each job is its own process. Renders run at idle priority on Windows so a fit gives way to everything else."""
import atexit
import os

import numpy as np
import queue
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from . import sig

IDLE = 0x00000040 if sys.platform == 'win32' else 0          # IDLE_PRIORITY_CLASS


class Renderer:
    def __init__(self, exe, model, tmp, threads=3, idle=True, serve=True):
        self.exe, self.model, self.tmp, self.threads = exe, model, tmp, threads
        self.flags = IDLE if idle else 0
        self.jobs = {}                                       # name -> (input path, [knob args])
        self.n = 0
        self.serve = serve
        self.servers = None
        os.makedirs(tmp, exist_ok=True)

    def _start(self):
        self.servers = [subprocess.Popen([self.exe, 'serve', self.model], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         creationflags=self.flags) for _ in range(self.threads)]
        atexit.register(self.close)

    def close(self):
        for p in self.servers or []:
            try:
                p.stdin.write(b'quit\n')
                p.stdin.flush()
                p.wait(5)
            except Exception:
                p.kill()
        self.servers = None

    def add(self, name, x, knob_args):
        f = os.path.join(self.tmp, f'in_{name}.wav')
        if not os.path.exists(f):
            sig.write_wav_f32(f, x)
        self.jobs[name] = (f, list(knob_args))

    def add_file(self, name, path, knob_args=()):
        self.jobs[name] = (path, list(knob_args))

    def render(self, env, names=None, post=None):
        """{name: output}, or {name: post(name, output)}: post runs on the render threads as each render finishes."""
        names = list(self.jobs) if names is None else list(names)
        self.n += 1
        tag = f'{os.getpid()}_{self.n}'
        if self.serve:
            return self._render_served(env, names, tag, post)
        full = dict(os.environ, **env)

        def one(nm):
            f, args = self.jobs[nm]
            o = os.path.join(self.tmp, f'out_{tag}_{nm}.wav')
            subprocess.run([self.exe, self.model, f, o] + args, env=full, check=True, capture_output=True,
                           creationflags=self.flags)
            y = sig.read_wav_f32(o)
            os.remove(o)
            return nm, (post(nm, y) if post else y)
        with ThreadPoolExecutor(self.threads) as ex:
            return dict(ex.map(one, names))

    def _render_served(self, env, names, tag, post=None):
        if self.servers is None:
            self._start()
        cmd = ''.join(f'env {k}={v}\n' for k, v in env.items()).encode()
        for p in self.servers:                               # the same parameters on every server
            p.stdin.write(cmd)
            p.stdin.flush()
        free = queue.Queue()
        for p in self.servers:
            free.put(p)

        def one(nm):
            f, args = self.jobs[nm]
            p = free.get()
            try:
                p.stdin.write((' '.join(['run', f, '-'] + args) + '\n').encode())
                p.stdin.flush()
                r = p.stdout.readline().decode().split()
                if len(r) != 2 or r[0] != 'ok':
                    raise RuntimeError(f'render {nm}: {" ".join(r) or "renderer exited"}')
                n = int(r[1])
                y = np.frombuffer(p.stdout.read(4 * n), '<f4').astype(float)
            finally:
                free.put(p)
            return nm, (post(nm, y) if post else y)
        with ThreadPoolExecutor(self.threads) as ex:
            return dict(ex.map(one, names))
