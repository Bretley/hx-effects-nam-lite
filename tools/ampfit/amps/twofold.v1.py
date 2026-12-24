"""Twofold (effects/twofold) against Line 6's Divided Duo, at the user's settings and across the knobs.

Captures (duo/): x2_* (2026-12-15: level ladder, Drive sweeps, tone ends) and x3_* (2026-12-16: Drive 1 x Drive 2
grid at L030/L100, Drive 2 level ladders, Tone/Cut/Presence sweeps at L010/L100, Master x Drive 2); the guitar takes
dyn_dd_noir (no IR) and dyn (through the IR dv77_57_421_cnt). Sets as duo/fit/fit_9.py: x3 captures below 0.5
coherence dropped; every 5th x3 drive/master capture and every 5th tone sweep held out; Bias captures unused (no
Bias knob).

Parameters: the breakup (fit_7k.py's 9: input gain, soft stage, bass shelf, supply sag) and the tone stage (tf3:
Tone notch, Cut, Presence; 12). Renderer fxrender_fit3.exe (twofold.c + TF_FIT/TF_FIT2/TF_FIT3): its K_GIN is the
7 kHz fit's, so Gin here is in fit_7k's units, GSHIFT above the renderer's."""
import glob
import json
import math
import os

import numpy as np

from ampfit.fit import Stage

ROOT = 'E:/Scratch/hx-effects-nam-lite-claude'
DATA = f'{ROOT}/duo'
EXE = f'{ROOT}/wt-amps/effects/out/fxrender_fit3.exe'
MODEL = 'twofold'
TMP = f'{ROOT}/tmp/ampfit_twofold'
IR = f'{ROOT}/dv77_57_421_cnt.wav'
SCORE = dict(sign=-1.0, trim_db=0.65, resp_max=5000, level_w=0.5, bright_w=0.25, guitar_w=2.0)
FS = 48000.0
GSHIFT = 8.8297114
f32 = lambda v: float(np.float32(v))                      # noqa: E731

BREAK = ['Gin', 'lfc', 'T_db', 'lfs', 'Dlo', 'Dhi', 'DH', 'lHA', 'lHR']
TONE = ['tn_f', 'tn_q', 'tn_g', 'tn_a', 'ct_f', 'ct_k', 'ct_a', 'pr_f', 'pr_q', 'pr_g0', 'pr_g1', 'pr_a']
KID = {'d1': 'drive1', 'd2': 'drive2', 'tone': 'tone', 'cut': 'cut', 'pres': 'presence', 'master': 'master'}


# ---- captures
def lvl_of(nm):
    return int(nm.split('_L')[-1]) / 1000


def knobs_x2(nm):
    p = nm[3:].split('_')
    if p[0] == 'def':
        return {}
    v = float(p[1])
    v = v / 100 if v > 1 or p[0].startswith('Drive') else v
    return {{'Drive1': 'd1', 'Drive2': 'd2', 'Tone': 'tone', 'Cut': 'cut', 'Presence': 'pres', 'Master': 'master'}[p[0]]: v}


def knobs_x3(nm):
    p = nm[3:].split('_')
    m = {'D1': 'd1', 'D2': 'd2', 'M': 'master', 'Tone': 'tone', 'Cut': 'cut', 'Presence': 'pres', 'Bias': 'bias'}
    return {m[p[i]]: int(p[i + 1]) / 100 for i in range(0, len(p) - 1, 2)}


def names(prefix):
    return sorted(os.path.basename(p)[:-6] for p in glob.glob(f'{DATA}/{prefix}_*_H.npy') if 'ref_' not in p)


def captures(lib):
    x2 = [lib.noise(n, lvl_of(n), knobs_x2(n), 'x2_ref_L02', 'x2') for n in names('x2')]
    x3 = [lib.noise(n, lvl_of(n), knobs_x3(n), 'x3_ref_L02_0', 'x3') for n in names('x3')]
    x3 = [c for c in x3 if c.coh >= 0.5 and 'bias' not in c.knobs]
    drive = [c for c in x3 if not set(c.knobs) & {'tone', 'cut', 'pres'}]
    tone = [c for c in x3 if set(c.knobs) & {'tone', 'cut', 'pres'}]
    hold = drive[2::5] + tone[2::5]
    fit = x2 + [c for c in drive + tone if c not in hold]
    return {'fit': fit, 'hold': hold, 'tone': tone,
            'takes': [lib.guitar('dyn_dd_noir'), lib.guitar('dyn', IR)]}


def knob_args(c):
    return [f'{KID[k]}={v}' for k, v in c.knobs.items()]


# ---- parameters -> the renderer's environment
def env_break(P):
    c = lambda lt: 1 - np.exp(-16 / (10 ** lt * FS))      # noqa: E731
    la = min(max(P['lHA'], np.log10(0.005)), np.log10(3))
    lr = max(la - abs(P['lHR']), np.log10(0.005))
    fc = 10 ** P['lfc']
    T = 10 ** (P['T_db'] / 20)
    pp = np.exp(-2 * np.pi * fc / FS)
    m = 1 / abs(1 + 1j * (FS / 2) / fc)
    b0 = 0.5 * ((1 - pp) + m * (1 + pp))
    b1 = 0.5 * ((1 - pp) - m * (1 + pp))
    t = f32(np.tan(np.pi * 10 ** P['lfs'] / FS))
    lc = [f32(b0), f32(b1), f32(pp), f32(1 / T)]
    bs = [t, f32(P['Dlo'] * np.log(10) / 20), f32(P['Dhi'] * np.log(10) / 20), f32(1 / (t + 1)), f32((t - 1) / (t + 1)),
          f32(t + 1), f32(t - 1)]
    return dict(TF_FIT=f"{abs(P['DH'])},{c(la)},{c(lr)},{10 ** ((P['Gin'] - GSHIFT) / 20)}",
                TF_FIT2=','.join(repr(v) for v in lc + bs))


def env_tone(P):
    A = 10 ** (P['tn_g'] / 40)
    w = 2 * math.pi * P['tn_f'] / FS
    al = math.sin(w) / (2 * P['tn_q'])
    c = math.cos(w)
    b = [1 + al * A, -2 * c, 1 - al * A]
    a = [1 + al / A, -2 * c, 1 - al / A]
    tap = lambda k: (f32(k), f32(1 / (math.exp(k) - 1)))  # noqa: E731
    wp = 2 * math.pi * P['pr_f'] / FS
    LN10 = math.log(10)
    v = ([f32(x / a[0]) for x in b] + [f32(a[1] / a[0]), f32(a[2] / a[0])]
         + [*tap(P['tn_a']), *tap(P['ct_a']), f32(P['ct_k']), f32(FS / (math.pi * P['ct_f'])), f32(math.cos(wp)),
            f32(math.sin(wp) / (2 * P['pr_q'])), f32(P['pr_g0'] * LN10 / 40), f32(P['pr_g1'] * LN10 / 40), *tap(P['pr_a'])])
    return ','.join(repr(x) for x in v)


def env(P):
    e = env_break(P)
    e['TF_FIT3'] = env_tone(P)
    return e


def valid_tone(P):
    return (100 < P['tn_f'] < 12000 and 0.05 < P['tn_q'] < 5 and 30 < P['ct_f'] < 15000 and P['ct_k'] > 0.01
            and 300 < P['pr_f'] < 15000 and 0.02 < P['pr_q'] < 5)


# ---- models
_F = f'{DATA}/fit'
_tcp = json.load(open(f'{_F}/tcp.json'))
TONE_TCP = dict(zip(TONE, list(_tcp['Tone']) + list(_tcp['Cut']) + list(_tcp['Presence'])))
B7 = {k: json.load(open(f'{_F}/fit7_nolp.json'))[k] for k in BREAK}
B8 = {k: json.load(open(f'{_F}/fit8.json'))[k] for k in BREAK}
MODELS = {'pedal': {**B7, **TONE_TCP},                       # the 7 kHz fit, as on the pedal (2026-12-16)
          'fit8': {**B8, **TONE_TCP}}
if os.path.exists(f'{_F}/fit9.json'):
    MODELS['fit9'] = {**B8, **json.load(open(f'{_F}/fit9.json'))['tone']}

STAGES = {
    'tone': Stage(TONE, 'fit8', dict(zip(TONE, [200, 0.08, 1.5, 0.6, 80, 0.3, 0.6, 400, 0.02, 0.8, 0.8, 0.5])),
                  valid_tone, 'the tone stage, breakup as fit_8'),
    'breakup': Stage(BREAK, 'fit9' if 'fit9' in MODELS else 'pedal',
                     dict(zip(BREAK, [1.0, 0.1, 2.0, 0.1, 2.0, 2.0, 0.3, 0.2, 0.3])), None, 'the breakup, tone fixed'),
    'all': Stage(BREAK + TONE, 'fit9' if 'fit9' in MODELS else 'pedal',
                 {**dict(zip(BREAK, [1.0, 0.1, 2.0, 0.1, 2.0, 2.0, 0.3, 0.2, 0.3])),
                  **dict(zip(TONE, [200, 0.08, 1.5, 0.6, 80, 0.3, 0.6, 400, 0.02, 0.8, 0.8, 0.5]))}, valid_tone,
                 'everything at once (CMA-ES handles the correlations)'),
}
