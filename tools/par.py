"""par.py - run independent simulator check cases in parallel processes (spawn: safe on Windows).

pmap(fn, jobs): fn must be a module-level function; each job is picklable. PAR_JOBS=1 runs them in this process.
image(path): dsp_opt_port.Image, loaded once per worker process.
"""
import multiprocessing as mp
import os

_IMAGES = {}


def image(path):
    if path not in _IMAGES:
        import dsp_opt_port as dop
        _IMAGES[path] = dop.Image(path)
    return _IMAGES[path]


def pmap(fn, jobs):
    n = int(os.environ.get('PAR_JOBS', min(16, os.cpu_count() or 1)))
    if n <= 1 or len(jobs) <= 1:
        return [fn(j) for j in jobs]
    with mp.get_context('spawn').Pool(min(n, len(jobs))) as pool:
        return pool.map(fn, jobs, chunksize=1)
