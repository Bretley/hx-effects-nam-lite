# Twofold fitting: more captures, GPU, better start points

A plan for making Twofold match Line 6's Divided Duo across the knobs, not only at your settings, while keeping its DSP
cost small. Written 2026-12-16.

## Where it stands

**Model.** These stages run in order:

1. Linear voicing per channel (taps, bright shelves, a peak).
2. A soft stage: a one-pole split, then a soft limit on the low part.
3. A clipper mixing hard and soft (`u / sqrt(1 + u²)`), with first-order ADAA (antialiasing).
4. Supply sag: an envelope that lowers the gain.
5. Tone, presence and master.

The parameters live in `twofold.c`. Each fitting stage froze the stages fitted before it.

**Captures** (`E:\Scratch\hx-effects-nam-lite-claude\duo`). These are recordings of the stock Divided Duo:
- A test signal through the pedal's main outs into the IR-2, recorded on sounddevice device 6.
- 6 s each at 44.1 kHz, stereo float32, with `_H.npy` holding the measured response.
- 68 files, about 34 settings:
  - **Level ladder at your settings:** 0.001 to 0.2 (`def_L001` to `def_L200`).
  - **Drive 1 and Drive 2 sweeps:** 0 / 20–30 / 60–85 / 100, at two levels (L030, L100).
  - **Tone, Cut, Presence, Master:** only at 0 and 1, and only at L100.
  - **One reference capture** (`ref_L02`) that the measured responses are scaled against.

**Fit.**
- **Search:** Nelder–Mead from 6–8 starts (`duo/fit/common.py: nm`), run in parallel on the CPU with `multiprocessing.Pool`.
- **Starts:** the current fit, plus a few hand-picked points or Gaussian jitter around it (`fit_x2.py:102`,
  `fit_7k.py:72`).
- **Score:** per capture,
  - the measured response in 11 bands (8 kHz dropped: unreliable in several captures), and
  - the output's band power (shape and level).

**Result.** Cost 2.37 (it was 2.77 before the supply sag). On guitar, the gap per level is within ±0.2 dB at your
settings. Known misses:
- **Drive 2 compression:** too little at low Drive 2, too much at high.
- **Tone, Cut and Presence:** fitted only at their ends.
- **Knobs together:** never tested; every sweep moved one knob alone.
- **No Bias knob.** You found the real amp cleaner at Bias about 6.

## 1. More captures

The model fails where the captures are thin. These cover it.

| Set | What | Count | Why |
|---|---|---|---|
| A | Drive 1 × Drive 2 grid: 0, 0.25, 0.5, 0.75, 1 each, at L030 and L100 | 50 | The two channels interact through the clipper and sag; today each was swept with the other at your setting |
| B | Level ladder (L003, L010, L030, L100) at Drive 2 = 0.2, 0.5, 0.9 | 12 | Measures exactly the "compresses wrong at low/high Drive 2" error |
| C | Tone, Cut, Presence at 0, 0.25, 0.5, 0.75, 1, at L010 (nearly clean) and L100 | 30 | Tone stack shapes across the knob, not just its ends; the low level separates tone shape from clipping |
| D | Master 0.2 / 0.5 / 0.8 × Drive 2 low/high, at L100 | 6 | Whether Master sits after the clipper (it should) |
| E | Bias 0, 3, 6, 10 at L030 and L100 | 8 | For a Bias knob (asymmetry/offset in the clipper) |
| F | 3 guitar DI clips (clean picking, chords, palm mutes) at your settings and 2 other settings | 9 | Held out: never fitted, only scored, to catch overfitting |

That's about 115 captures. At 6 s each plus knob-setting overhead, it's about 30–40 minutes of unattended pedal time.

**How to capture:**
- **Image:** the Probe image (flash, measure, flash the everyday image back).
- **Preset:** one slot holding the Duo; `preset_send.py knob` sets each knob over USB between captures.
- **Recording:** the IR-2 on the main outs.

**Things to do while capturing:**
- **Capture the reference every ~20 captures.** It catches IR-2 gain or USB clock drift. Today a single reference
  calibrates everything.
- **Record at 48 kHz if the IR-2 allows it.** That drops the 44.1 → 48 kHz resample and may fix the unreliable
  8 kHz band.
- **Keep the 2 s silence before the signal.** It shows the noise floor, which is what made 8 kHz unreliable.
- **Write `captures.json` as it goes,** with knobs, level, time and reference gain.

## 2. Parallel fitting, and the GPU

**Where the time goes.** One cost evaluation renders the model over every capture: 6 s × ~35 captures, about
10 million samples, in NumPy. Then it computes the bands. Nelder–Mead needs hundreds to thousands of evaluations per
start. The CPU pool runs 6–8 starts at once on 8 cores.

**What a GPU (your RTX 3080, 10 GB) helps with: many candidates at once.** Most of the model maps well onto the GPU:

- **Linear parts:** for fixed knobs they're linear filters. Do them as one FFT multiply per capture, which is exact
  for their frequency response. The GPU does thousands of these in a batch.
- **Clipper and soft stage:** memoryless, apart from ADAA, which only uses the current and previous sample. That's
  elementwise work, ideal for a GPU.
- **Two parts run sample by sample:**
  - **The sag envelope** (a one-pole on the signal level). Run it on a 16× decimated envelope, as the DSP does once
    per block, or as a parallel prefix scan. Either way it's cheap.
  - **The soft stage's one-pole split.** Same treatment. It can also become an FFT filter, because its input is
    linear (it comes before the clipper).

**Shape of the GPU job.** Use a tensor of `[candidates × captures × samples]`. With 256 candidates × 115 captures ×
2 s windows at 48 kHz, that's about 2.8 billion samples per batch. Split it into chunks of 32–64 candidates to fit in
10 GB. Expect a few hundred to a few thousand candidates scored per second, against a handful per second on the CPU.
That's an estimate: measure one batch first.

**Which search to run on it.**
- **CMA-ES:** a population search that fits the batch naturally (popsize 64–256). It handles 10–30 correlated
  parameters better than Nelder–Mead. Use it for the global search.
- **Gradient methods:** PyTorch can differentiate this model, the FFT filters included. Adam or L-BFGS on the GPU can
  then finish off the best CMA-ES points.
  - The recursive parts (sag, the one-pole) differentiate fine when written as scans.
  - The clipper's `where` branches need a smooth form while fitting (a softplus blend).
- **The final check stays on the CPU:** render the chosen parameters through `twofold.c` (float32, the code the
  pedal runs) and score them again. GPU float differences then can't sneak in.

**Without a GPU:** the same batching on the CPU (NumPy over candidates, 16 threads, `Pool(16)` over captures) gives
maybe 3–5× over today. The GPU's gain is in the tens to hundreds.

**Setup:** PyTorch with CUDA in its own venv on E:. That's a download, so I'll ask first.

## 3. Better start points

**Fit in stages, each starting from the last.** Fit each group of parameters where it alone moves the result:

1. **Linear voicing** (taps, shelves, tone stack per Tone/Cut/Presence) from the quiet captures (L001–L010, set C at
   L010). Nothing clips there, so this is close to a least-squares fit of frequency responses. It's fast and nearly
   unique.
2. **Clip threshold and input gain** from the level ladders (def, set B). The level where the output stops rising
   gives the threshold almost directly.
3. **Per-channel drive mapping** (knee and pre-gain as a function of Drive 1 and Drive 2) from the Drive grid (set A).
4. **Sag** from the dynamic captures (attack and release).
5. **A last joint polish** of everything at once, with small steps.

**Measure starting values instead of guessing them.**
- **Thresholds:** read the compression knee from each level ladder: where the gain curve bends by 1 dB.
- **Filter corners and gains:** read them off the measured responses at low level (the −3 dB points, shelf
  plateaus).
- **Knob tapers:** guess them from the real amp's pot law (audio pots are roughly exponential), then fit a single
  exponent each.

**Cover the space, then refine.**
- **Draw 2,000–10,000 Sobol points** (an even spread) inside physical bounds. Score them cheaply: 0.5 s windows, the
  quiet and loud ends only, 6 bands. This is where the GPU pays off most.
- **Keep the best ~50, pick 8–16 of them that differ** (a distance rule in normalised parameter space), and fully
  refine those.
- **Always include the current fit** as one start.

**Make the parameters easy to search.**
- **Search in natural units:**
  - frequencies as log₂(Hz)
  - gains in dB
  - time constants as log(ms)
  - mixes through a sigmoid, so they stay in 0–1
- **Scale each so a step of 1 means a just-audible change** (about 0.3 dB, a third of an octave). Then one step size
  suits every parameter, and Nelder–Mead or CMA-ES behave.
- **Clamp to physical bounds** (attack 1–500 ms and so on, as `fit_dync.py` already does) so the search never wastes
  time on nonsense.

**Check against unseen settings.**
- **Hold out about 15% of the captures** (set F plus a few grid points). Never fit them; only score them. Stop adding
  model features when the held-out score stops improving.
- **Weight captures by how much they matter to you:** your settings and nearby count double, extreme settings count
  half.

## What it costs on the pedal

**Most of the change is in knob math.** The drive-dependent knee and pre-gain are a few more ops in Twofold's knob
program. That runs only when a knob moves, so it adds ~0 cycles per call.

**The audio path barely grows:**
- **Drive mapping:** reuses today's stages, with new values.
- **Bias:** one small offset/asymmetry step before the clipper, +50–100 cycles a call.
- **Expected total:** Twofold at about 4.1–4.3k cycles on the pedal (2.7–2.9% DSP), against 4.0k now. The real
  Divided Duo is about 18%.

**On the engine it's table changes, not new code,** except possibly one new handler for Bias. The 1,178-instruction
shared kernel stays shared; tables grow by a few dozen words.

## Order of work

1. **Captures A–F:** ~40 min of pedal time.
2. **Stage 1–2 refits** on the CPU (quick), to see how far better data alone gets.
3. **GPU setup** (ask first: PyTorch download), port the renderer, check it against the NumPy renderer.
4. **Stage 3** (drive mapping) with Sobol screening + CMA-ES on the GPU.
5. **Bias,** if set E shows it matters.
6. **Back to `twofold.c` and the engine tables,** bit-exact check, pedal timing, A/B clips for listening.
