"""Searches over a fit's parameter vector, with evaluations in batches on a pool of worker processes.

Parameters are searched in scaled units: x = x0 + z * step (step: each parameter's typical move), so one sigma fits
all. Every evaluation is logged; the run's state is saved to RUN_DIR/state.json after each batch, so a stopped run
(Ctrl-C, --deadline, a crash) resumes where it was (--resume).

cmaes: CMA-ES (Hansen's (mu/mu_w, lambda) with rank-one and rank-mu updates), lambda candidates per generation, all
       evaluated at once. The global search.
nm:    Nelder-Mead from the best point so far; each step evaluates reflection, expansion and both contractions
       together (4 at once), a shrink evaluates all n. The polish.

Both stop early: CMA-ES once its generations' best costs have stayed within `ftol` of each other, and the best so
far improved by less than `ftol`, over the last `window` generations (the population has settled; best-so-far alone
would stop a run started near the optimum before it explores); Nelder-Mead once the best improved by less than
`ftol` over `window` steps. gens / iters are upper limits. A stopped search stays stopped on --resume."""
import json
import math
import os
import time

import numpy as np


class Deadline(Exception):
    pass


class Run:
    """The state of one fit run: every evaluation, the best point, the search's own state."""

    def __init__(self, run_dir, x0, step, deadline=None, resume=False):
        self.dir = run_dir
        os.makedirs(run_dir, exist_ok=True)
        self.x0, self.step = np.asarray(x0, float), np.asarray(step, float)
        self.deadline = deadline
        self.state = {'evals': 0, 'best': None, 'searches': {}, 'started': time.time()}
        p = os.path.join(run_dir, 'state.json')
        if resume and os.path.exists(p):
            self.state = json.load(open(p))
        self.log = open(os.path.join(run_dir, 'evals.jsonl'), 'a')

    def x(self, z):
        return self.x0 + np.asarray(z) * self.step

    def z(self, x):
        return (np.asarray(x, float) - self.x0) / self.step

    def batch(self, evaluate, zs):
        """Costs of the points zs (scaled), all at once; logs them and keeps the best."""
        if self.deadline and time.time() > self.deadline:
            raise Deadline
        xs = [self.x(z) for z in zs]
        cs = evaluate([list(map(float, x)) for x in xs])
        for x, c in zip(xs, cs):
            self.state['evals'] += 1
            self.log.write(json.dumps({'x': list(map(float, x)), 'cost': c, 't': time.time()}) + '\n')
            if self.state['best'] is None or c < self.state['best']['cost']:
                self.state['best'] = {'x': list(map(float, x)), 'cost': c, 'eval': self.state['evals']}
        self.log.flush()
        return np.array(cs)

    def save(self):
        p = os.path.join(self.dir, 'state.json')
        json.dump(self.state, open(p + '.tmp', 'w'), indent=1)
        os.replace(p + '.tmp', p)


def stalled(hist, window, ftol):
    """True when the best-so-far history improved by less than ftol over its last `window` entries."""
    return len(hist) > window and hist[-window - 1] - hist[-1] < ftol


def cmaes(run, evaluate, gens=60, lam=16, sigma=0.5, name='cmaes', seed=1, say=print, ftol=1e-3, window=10, m0=None):
    """CMA-ES in scaled units, starting at m0 (default z = 0, x0) or its saved state."""
    n = len(run.x0)
    st = run.state['searches'].get(name)
    mu = lam // 2
    w = np.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
    w /= w.sum()
    mueff = 1 / np.sum(w ** 2)
    cc = (4 + mueff / n) / (n + 4 + 2 * mueff / n)
    cs = (mueff + 2) / (n + mueff + 5)
    c1 = 2 / ((n + 1.3) ** 2 + mueff)
    cmu = min(1 - c1, 2 * (mueff - 2 + 1 / mueff) / ((n + 2) ** 2 + mueff))
    damps = 1 + 2 * max(0, math.sqrt((mueff - 1) / (n + 1)) - 1) + cs
    chin = math.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
    if st and st.get('stopped'):
        return np.array(run.state['best']['x']), run.state['best']['cost']
    hist = list(st.get('hist', [])) if st else []
    bgs = list(st.get('bgs', [])) if st else []
    if st:
        m, sg, C = np.array(st['m']), st['sigma'], np.array(st['C'])
        pc, ps, g0 = np.array(st['pc']), np.array(st['ps']), st['gen']
        rng = np.random.default_rng([seed, g0])
    else:
        m, sg, C, pc, ps, g0 = (np.zeros(n) if m0 is None else np.asarray(m0, float)), sigma, np.eye(n), np.zeros(n), np.zeros(n), 0
        rng = np.random.default_rng(seed)
    for g in range(g0, gens):
        Cs = (C + C.T) / 2
        D2, B = np.linalg.eigh(Cs)
        D = np.sqrt(np.maximum(D2, 1e-20))
        arz = rng.standard_normal((lam, n))
        ary = arz * D @ B.T
        zs = m + sg * ary
        f = run.batch(evaluate, zs)
        o = np.argsort(f)
        mold = m
        m = w @ zs[o[:mu]]
        y = (m - mold) / sg
        invsq = B @ np.diag(1 / D) @ B.T
        ps = (1 - cs) * ps + math.sqrt(cs * (2 - cs) * mueff) * invsq @ y
        hs = np.linalg.norm(ps) / math.sqrt(1 - (1 - cs) ** (2 * (g + 1))) / chin < 1.4 + 2 / (n + 1)
        pc = (1 - cc) * pc + hs * math.sqrt(cc * (2 - cc) * mueff) * y
        yk = ary[o[:mu]]
        C = ((1 - c1 - cmu) * C + c1 * (np.outer(pc, pc) + (not hs) * cc * (2 - cc) * C)
             + cmu * (yk.T * w) @ yk)
        sg *= math.exp((cs / damps) * (np.linalg.norm(ps) / chin - 1))
        hist.append(run.state['best']['cost'])
        bgs.append(float(f[o[0]]))
        flat = len(bgs) >= window and max(bgs[-window:]) - min(bgs[-window:]) < ftol
        why = ('stalled' if flat and stalled(hist, window - 1, ftol) else 'converged' if sg * np.max(D) < 1e-3 else None)
        run.state['searches'][name] = dict(m=m.tolist(), sigma=sg, C=C.tolist(), pc=pc.tolist(), ps=ps.tolist(),
                                           gen=g + 1, best_gen=bgs[-1], hist=hist, bgs=bgs, stopped=bool(why))
        run.save()
        say(f'  {name} gen {g + 1}/{gens}: best of gen {f[o[0]]:.4f}, median {np.median(f):.4f}, sigma {sg:.3f}, '
            f'best so far {run.state["best"]["cost"]:.4f} ({run.state["evals"]} evals)')
        if why:
            say(f"  {name}: {why} at gen {g + 1} (each generation's best within {ftol} over {window} gens)" if why == 'stalled'
                else f'  {name}: converged at gen {g + 1}')
            break
    return np.array(run.state['best']['x']), run.state['best']['cost']


def nm(run, evaluate, iters=80, scale=0.3, name='nm', say=print, tol=1e-5, ftol=1e-3, window=10):
    """Nelder-Mead from the best point, steps of `scale` (scaled units); its moves for a step evaluated together."""
    n = len(run.x0)
    st = run.state['searches'].get(name)
    if st and st.get('stopped'):
        return np.array(run.state['best']['x']), run.state['best']['cost']
    hist = list(st.get('hist', [])) if st else []
    if st:
        S, V, it0 = [np.array(s) for s in st['S']], list(st['V']), st['it']
    else:
        z0 = run.z(run.state['best']['x'])
        S = [z0] + [z0 + np.eye(n)[i] * scale for i in range(n)]
        V = list(run.batch(evaluate, S))
        it0 = 0
    for it in range(it0, iters):
        o = np.argsort(V)
        S, V = [S[i] for i in o], [V[i] for i in o]
        if abs(V[-1] - V[0]) < tol or stalled(hist, window, ftol):
            say(f'  {name}: stopped at step {it} ({"simplex flat" if abs(V[-1] - V[0]) < tol else "stalled"})')
            run.state['searches'][name] = dict(S=[s.tolist() for s in S], V=list(map(float, V)), it=it, hist=hist,
                                               stopped=True)
            run.save()
            break
        c = np.mean(S[:-1], axis=0)
        cand = [c + (c - S[-1]), c + 2 * (c - S[-1]), c + 0.5 * (c - S[-1]), c + 0.5 * (S[-1] - c)]
        fr, fe, foc, fic = run.batch(evaluate, cand)
        xr, xe, xoc, xic = cand
        if fr < V[0]:
            S[-1], V[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < V[-2]:
            S[-1], V[-1] = xr, fr
        elif fr < V[-1] and foc <= fr:
            S[-1], V[-1] = xoc, foc
        elif fic < V[-1]:
            S[-1], V[-1] = xic, fic
        else:
            S = [S[0]] + [S[0] + 0.5 * (s - S[0]) for s in S[1:]]
            V = [V[0]] + list(run.batch(evaluate, S[1:]))
        hist.append(run.state['best']['cost'])
        run.state['searches'][name] = dict(S=[s.tolist() for s in S], V=list(map(float, V)), it=it + 1, hist=hist)
        run.save()
        if (it + 1) % 5 == 0:
            say(f'  {name} step {it + 1}/{iters}: best {min(V):.4f} ({run.state["evals"]} evals)')
    return np.array(run.state['best']['x']), run.state['best']['cost']
