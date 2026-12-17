# ampfit

Fits an amp model's parameters to captures of the real amp. The C model in the loop is the code the pedal runs.

- `sig.py`: the signal helpers (Probe noise, resampling, bands, response, frames).
- `captures.py`: captures and their measured features, cached beside the captures (`.ampfit_cache.pkl`).
- `render.py`: the C renderer on a thread pool, at idle priority.
- `score.py`: the cost.
- `search.py`: CMA-ES and Nelder–Mead, with state saved after every batch.
- `fit.py`, `__main__.py`: the glue and the command line.

```
cd tools
python -m ampfit time   ampfit/amps/twofold.py tone              # one evaluation, timed
python -m ampfit report ampfit/amps/twofold.py                   # every model in the config, every capture set
python -m ampfit run    ampfit/amps/twofold.py tone --deadline 20:40
python -m ampfit run    ampfit/amps/twofold.py tone --resume     # continue a stopped run
python -m ampfit report ampfit/amps/twofold.py --params DATA/runs/tone
```

**A new amp:** copy `amps/twofold.py` and change the following.

- `DATA`, `EXE`, `MODEL`: where the captures are, which renderer, which model.
- `captures(lib)`: which captures go in which set (`fit`, `hold` and any reported sets), plus the guitar takes.
- `knob_args`: how a capture's knobs become the renderer's arguments.
- `env`: how a parameter set becomes the model's `TF_FIT*`-style environment.
- `MODELS`: named parameter sets, the pedal's first.
- `STAGES`: which parameters move, from which model, with which steps.

The captures come from `duo/duo_capture.py`-style runs; their `_H.npy` comes from `duo/twin_analyse.py`.

**Check first:** `report` on the pedal's model must give the numbers you expect before you trust a run.

**Parallelism:**
- `--workers` processes each render (`--threads`) and score one candidate. A CMA-ES generation (`--lam`) is evaluated together.
- Keep workers × threads at about the machine's thread count, and `--lam` a multiple of `--workers`.
