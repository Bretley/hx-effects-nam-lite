"""A fit: one amp's config (tools/ampfit/amps/NAME.py), its captures, renderer and score, and a pool of workers that
evaluate candidates in parallel (each worker renders a candidate's captures on its own threads, then scores them).

The config module defines:
  DATA, EXE, MODEL, TMP          the captures' folder, the C renderer, its model name, a scratch folder for renders
  SCORE                          Score keyword arguments (sign, trim_db, weights)
  def captures(lib):             {'fit': [...], 'hold': [...], 'report': [...]} NoiseCaptures, 'takes': [...] the
                                 fitted guitar takes, and optionally 'gsets': {name: [...]} guitar takes only reported
  def knob_args(capture):        the renderer's knob arguments for a capture, e.g. ['drive1=0.25']
  MODELS                         named full parameter sets (dicts), e.g. the pedal's
  STAGES                         {name: Stage}: which parameters move, from which model, with which steps
  def env(params):               the renderer's environment for a full parameter set
A Stage: Stage(names=[...], base='MODEL', step={name: s}, valid=fn(params) -> bool)."""
import importlib.util
import os
import sys

import numpy as np

from .captures import Library
from .render import Renderer
from .score import Score


class Stage:
    def __init__(self, names, base, step, valid=None, doc=''):
        self.names, self.base, self.step, self.valid, self.doc = list(names), base, dict(step), valid, doc


def load_config(path):
    spec = importlib.util.spec_from_file_location('ampfit_cfg_' + os.path.basename(path)[:-3], path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Fit:
    def __init__(self, cfg_path, stage=None, threads=3, idle=True):
        self.cfg_path = cfg_path
        self.cfg = cfg = load_config(cfg_path)
        self.lib = Library(cfg.DATA)
        self.sets = cfg.captures(self.lib)
        self.lib.save()
        self.takes = self.sets.pop('takes', [])
        self.gsets = self.sets.pop('gsets', {})
        self.score = Score(self.lib, **getattr(cfg, 'SCORE', {}))
        self.rend = Renderer(cfg.EXE, cfg.MODEL, cfg.TMP, threads, idle)
        for caps in self.sets.values():
            for c in caps:
                self.rend.add(c.name, self.lib.noise_input(c.level, self.score.pre), cfg.knob_args(c))
        for g in self.takes + [g for gs in self.gsets.values() for g in gs]:
            self.rend.add(g.name, g.dry * 10 ** (g.dry_gain_db / 20), cfg.knob_args(g) if g.knobs else [])
        self.stage = cfg.STAGES[stage] if stage else None

    def full(self, x=None, base=None):
        """The full parameter set: the stage's base model with the stage's parameters set to x."""
        p = dict(self.cfg.MODELS[base or self.stage.base])
        if x is not None:
            p.update(zip(self.stage.names, map(float, x)))
        return p

    def evaluate(self, params, sets=('fit',), takes=True):
        """Render and score: each capture is scored on its render thread as soon as it is rendered."""
        caps = [c for s in sets for c in self.sets[s]]
        tk = self.takes if takes else []
        by = {c.name: c for c in caps}
        gby = {g.name: g for g in tk}
        post = lambda nm, y: (self.score.noise_parts(by[nm], y) if nm in by     # noqa: E731
                              else self.score.guitar_parts(gby[nm], y))
        res = self.rend.render(self.cfg.env(params), list(gby) + list(by), post)   # the long takes first
        return self.score.combine({n: res[n] for n in by}, {n: res[n] for n in gby})

    def coarse(self, k):
        """A 'coarse' set: every k-th fitted capture (for the first, rough part of a search)."""
        self.sets['coarse'] = self.sets['fit'][::k]

    def cost(self, x, sets=('fit',)):
        p = self.full(x)
        if self.stage.valid and not self.stage.valid(p):
            return 1e3
        return self.evaluate(p, sets)[0]

    def report(self, params, label=''):
        """Fitted, held-out and reported sets, and the guitar takes, for a full parameter set."""
        gall = [g for gs in self.gsets.values() for g in gs]
        names = [c.name for s in self.sets.values() for c in s] + [g.name for g in self.takes + gall]
        outs = self.rend.render(self.cfg.env(params), names)
        r = {'label': label}
        c, nz, gt, parts, gparts = self.score.evaluate(outs, self.sets['fit'], self.takes)
        r.update(cost=c, noise=nz, guitar=gt, takes={k: list(v) for k, v in gparts.items()})
        for s in self.sets:
            if s != 'fit':
                p = {cc.name: self.score.noise_parts(cc, outs[cc.name]) for cc in self.sets[s]}
                r[s] = self.score.noise_term(p)
        r['gtakes'] = {}
        for gs, tk in self.gsets.items():
            gp = {g.name: self.score.guitar_parts(g, outs[g.name]) for g in tk}
            r[gs] = self.score.guitar_term(gp)
            r['gtakes'].update({k: list(v) for k, v in gp.items()})
        r['per'] = {k: [float(np.sqrt(np.mean(d[self.score.hbi] ** 2))), s_, l_] for k, (d, s_, l_) in parts.items()}
        return r


def fmt(r):
    s = f"{r['label']}: cost {r['cost']:.3f}  noise {r['noise']:.3f}  guitar {r['guitar']:.3f}"
    for k in r:
        if k not in ('label', 'cost', 'noise', 'guitar', 'takes', 'per', 'gtakes'):
            s += f'  {k} {r[k]:.3f}'
    return s + '  ' + '  '.join(f'{k}: std {a:.2f} slope {b:+.3f} hi {c:+.2f}' for k, (a, b, c) in r['takes'].items())


# ---- worker processes: each builds the Fit once, then evaluates candidates
_W = None


def _init(cfg_path, stage, threads, coarse=0):
    global _W
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00000040)
    _W = Fit(cfg_path, stage, threads)
    if coarse:
        _W.coarse(coarse)


def _cost(x):
    return _W.cost(x)


def _cost_coarse(x):
    return _W.cost(x, ('coarse',))
