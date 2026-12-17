"""ampfit: fit an amp model's parameters to captures of the real amp.

usage (from tools/):
  python -m ampfit report CONFIG [--model NAME ...] [--params RUN_DIR]   score models on every capture set
  python -m ampfit run CONFIG STAGE [--run RUN_DIR] [--resume] [--deadline HH:MM] [--workers 8] [--threads 2]
                                    [--gens 60] [--lam 16] [--sigma 0.5] [--nm 80] [--no-cmaes]
                                    [--ftol 0.001] [--window 10] [--coarse 3]
  python -m ampfit time CONFIG STAGE                                     one evaluation, timed

run: CMA-ES (the global search, --lam candidates per generation evaluated together on --workers processes, each
rendering with --threads), then Nelder-Mead from the best point (--nm steps). State saved after every batch in
RUN_DIR (default runs/STAGE beside the config's data); --resume continues it; --deadline stops it cleanly.
--coarse K (default 3; 0 = off): first a CMA-ES on every K-th capture only (RUN_DIR/coarse; K times cheaper per
candidate), then the full CMA-ES starts from its best with a smaller step, then Nelder-Mead.
Each search also stops once the best cost improves by less than --ftol over --window generations (steps). At the
end, RUN_DIR/report.json: every model in the config and the fit's best, on every set.
Renders and workers run at idle priority."""
import datetime
import json
import os
import sys
import time

import numpy as np

from .fit import Fit, fmt, _init, _cost, _cost_coarse
from . import search


def arg(a, k, d=None, f=str):
    return f(a[a.index(k) + 1]) if k in a else d


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] not in ('report', 'run', 'time'):
        sys.exit(__doc__)
    cmd, cfg = a[0], os.path.abspath(a[1])
    if cmd == 'report':
        f = Fit(cfg, threads=arg(a, '--threads', 12, int))
        names = [a[i + 1] for i, v in enumerate(a) if v == '--model'] or list(f.cfg.MODELS)
        for n in names:
            print(fmt(f.report(f.cfg.MODELS[n], n)), flush=True)
        if '--params' in a:
            st = json.load(open(os.path.join(arg(a, '--params'), 'state.json')))
            f.stage = f.cfg.STAGES[st['stage']]
            print(fmt(f.report(f.full(st['best']['x']), 'run best')), flush=True)
        return
    stage = a[2]
    if cmd == 'time':
        f = Fit(cfg, stage, threads=arg(a, '--threads', 12, int))
        x0 = [f.full()[n] for n in f.stage.names]
        t = time.time()
        c = f.cost(x0)
        print(f'{stage}: cost at the base {c:.4f}; one evaluation {time.time() - t:.2f} s '
              f'({len(f.sets["fit"])} captures + {len(f.takes)} takes)')
        return
    from multiprocessing import Pool
    workers, threads = arg(a, '--workers', 8, int), arg(a, '--threads', 2, int)
    f = Fit(cfg, stage, threads)
    base = f.full()
    x0 = [base[n] for n in f.stage.names]
    step = [f.stage.step[n] for n in f.stage.names]
    rd = arg(a, '--run', os.path.join(f.cfg.DATA, 'runs', stage))
    dl = None
    if '--deadline' in a:
        hh, mm = map(int, arg(a, '--deadline').split(':'))
        dl = datetime.datetime.now().replace(hour=hh, minute=mm, second=0).timestamp()
    run = search.Run(rd, x0, step, dl, '--resume' in a)
    run.state['stage'], run.state['config'] = stage, cfg
    print(f'{stage}: {len(f.stage.names)} parameters, {len(f.sets["fit"])} captures + {len(f.takes)} takes; '
          f'{workers} workers x {threads} render threads; run {rd}', flush=True)
    ftol, win = arg(a, '--ftol', 1e-3, float), arg(a, '--window', 10, int)
    k = arg(a, '--coarse', 3, int)
    gens, lam, sigma = arg(a, '--gens', 60, int), arg(a, '--lam', 16, int), arg(a, '--sigma', 0.5, float)
    with Pool(workers, initializer=_init, initargs=(cfg, stage, threads, k)) as pool:
        ev = lambda xs: pool.map(_cost, xs)                   # noqa: E731
        evc = lambda xs: pool.map(_cost_coarse, xs)           # noqa: E731
        try:
            if not run.state['best']:
                run.batch(ev, [np.zeros(len(x0))])
                print(f'  base: {run.state["best"]["cost"]:.4f}', flush=True)
            if '--no-cmaes' not in a:
                m0, s0 = None, sigma
                if k > 1:
                    rc = search.Run(os.path.join(rd, 'coarse'), x0, step, dl, '--resume' in a)
                    if not rc.state['best']:
                        rc.batch(evc, [np.zeros(len(x0))])
                    print(f'  coarse (1 in {k} captures, {len(f.sets["fit"][::k])}): base {rc.state["best"]["cost"]:.4f}',
                          flush=True)
                    search.cmaes(rc, evc, gens, lam, sigma, ftol=ftol, window=win)
                    cs = rc.state['searches']['cmaes']
                    m0, s0 = rc.z(rc.state['best']['x']), max(min(cs['sigma'], sigma) * 0.5, 0.05)
                    print(f'  coarse done: {rc.state["evals"]} evals; full search from its best, sigma {s0:.3f}', flush=True)
                search.cmaes(run, ev, gens, lam, s0, ftol=ftol, window=win, m0=m0)
            search.nm(run, ev, arg(a, '--nm', 80, int), ftol=ftol, window=win)
        except search.Deadline:
            print('deadline: stopped; --resume continues', flush=True)
        run.save()
    best = run.state['best']
    print('best', {n: round(v, 4) for n, v in zip(f.stage.names, best['x'])}, f"cost {best['cost']:.4f}", flush=True)
    rep = [f.report(f.cfg.MODELS[n], n) for n in f.cfg.MODELS] + [f.report(f.full(best['x']), 'run best')]
    for r in rep:
        print(fmt(r), flush=True)
    json.dump(dict(stage=stage, best=dict(zip(f.stage.names, best['x'])), full=f.full(best['x']), env=f.cfg.env(f.full(best['x'])),
                   reports=rep), open(os.path.join(rd, 'report.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()
