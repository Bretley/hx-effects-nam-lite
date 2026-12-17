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
EXE = f'{ROOT}/wt-amps/effects/out/fxrender_fit6n.exe'
MODEL = 'twofold'
TMP = f'{ROOT}/tmp/ampfit_twofold'
IR = f'{ROOT}/dv77_57_421_cnt.wav'
SCORE = dict(sign=-1.0, trim_db=0.65, resp_max=5000, level_w=0.5, bright_w=0.25, guitar_w=2.0)
FS = 48000.0
GSHIFT = 8.8297114
f32 = lambda v: float(np.float32(v))                      # noqa: E731

BREAK = ['Gin', 'lfc', 'T_db', 'lfs', 'Dlo', 'Dhi', 'DH', 'lHA', 'lHR']
INPUT = ['it1', 'it2']   # per-channel input stage thresholds, dBFS (absent = off)
DRIVE = ['a1', 'le1', 'a2', 'le2', 'b1', 'b2', 'g2db', 'Gin']   # Drive tapers, floors (log10), bright-shelf depths (dB), channel 2 gain (dB)
TONE = ['tn_f', 'tn_q', 'tn_g', 'tn_a', 'ct_f', 'ct_k', 'ct_a', 'pr_f', 'pr_q', 'pr_g0', 'pr_g1', 'pr_a']
KID = {'d1': 'drive1', 'd2': 'drive2', 'tone': 'tone', 'cut': 'cut', 'pres': 'presence', 'master': 'master'}


# ---- captures
GUITAR_FIT = os.environ.get('AMPFIT_GUITAR', '1') == '1'   # reamps in the fit (AMPFIT_GUITAR=0: noise + 2 takes only)
REAMP_FIT = ['ra_' + n for n in ('U', 'D1_0_D2_50', 'D1_50_D2_0', 'D1_25_D2_25', 'D1_100_D2_100', 'D1_75_D2_25',
                                 'Tone_100', 'Cut_100', 'Presence_100')]   # every other setting, in capture order; not M_80: its
# 2 dB miss is structural (Master), and squared it outweighed every other take (runs/breakup_p1)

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
    out = {'fit': fit, 'hold': hold, 'tone': tone,
           'takes': [lib.guitar('dyn_dd_noir'), lib.guitar('dyn', IR)]}
    rp = f'{DATA}/ra_captures.json'                        # reamps (duo/reamp_capture.py): reported, not fitted
    if os.path.exists(rp):
        hx = {'Drive 1': 'd1', 'Drive 2': 'd2', 'Tone': 'tone', 'Cut': 'cut', 'Presence': 'pres', 'Master': 'master'}
        ra = {r['name']: lib.guitar(r['name'], knobs={hx[k]: v for k, v in r['knobs'].items() if k in hx})
              for r in json.load(open(rp)) if os.path.exists(f"{DATA}/{r['name']}.wav")}
        if GUITAR_FIT:                                     # half the reamps fitted, the rest held out
            out['takes'] += [ra[n] for n in REAMP_FIT if n in ra]
            ra = {n: g for n, g in ra.items() if n not in REAMP_FIT}
        out['gsets'] = {'reamp': list(ra.values())}
    hx = {'Drive 1': 'd1', 'Drive 2': 'd2', 'Tone': 'tone', 'Cut': 'cut', 'Presence': 'pres', 'Master': 'master'}
    live = [lib.guitar(n) for n in ('gt_new2', 'gt_neck1') if os.path.exists(f'{DATA}/{n}.wav')]   # live guitar, 2026-12-16
    lp = f'{DATA}/gl_captures.json'
    if os.path.exists(lp):
        live += [lib.guitar(r['name'], knobs={hx[k]: v for k, v in r['knobs'].items() if k in hx})
                 for r in json.load(open(lp)) if os.path.exists(f"{DATA}/{r['name']}.wav")]
    if live:
        out.setdefault('gsets', {})['live'] = live
    return out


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


def env_drive(P):
    v = [P['a1'], 1 / (math.exp(P['a1']) - 1), 10 ** P['le1'], P['a2'], 1 / (math.exp(P['a2']) - 1), 10 ** P['le2'],
         P['b1'] * math.log(10) / 40, P['b2'] * math.log(10) / 40, 10 ** (P['g2db'] / 20)]
    return ','.join(repr(f32(x)) for x in v)


def env(P):
    e = env_break(P)
    e['TF_FIT3'] = env_tone(P)
    e['TF_FIT4'] = env_drive(P)
    if 'it1' in P:
        e['TF_FIT5'] = f"{repr(f32(10 ** (-P['it1'] / 20)))},{repr(f32(10 ** (-P['it2'] / 20)))}"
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
_ch = json.load(open(f'{_F}/ch.json'))
DRV = dict(a1=_ch['a1'], le1=math.log10(_ch['e1']), a2=_ch['a2'], le2=math.log10(_ch['e2']), b1=_ch['b1'], b2=_ch['b2'],
           g2db=0.0)
MODELS = {'pedal': {**B7, **TONE_TCP},                       # the 7 kHz fit, as on the pedal (2026-12-16)
          'fit8': {**B8, **TONE_TCP}}
if os.path.exists(f'{_F}/fit9.json'):
    MODELS['fit9'] = {**B8, **json.load(open(f'{_F}/fit9.json'))['tone']}
_TR = f'{DATA}/runs/tone_par1/state.json'
if os.path.exists(_TR):
    MODELS['tone_par1'] = {**B8, **dict(zip(TONE, json.load(open(_TR))['best']['x']))}
for _m in MODELS.values():
    for _k, _v in DRV.items():
        _m.setdefault(_k, _v)
_DR = f'{DATA}/runs/drive2/state.json'
if 'tone_par1' in MODELS and os.path.exists(_DR):
    MODELS['drive2'] = {**MODELS['tone_par1'], **dict(zip(DRIVE, json.load(open(_DR))['best']['x']))}
_BR = f'{DATA}/runs/breakup2/state.json'
if 'drive2' in MODELS and os.path.exists(_BR):
    MODELS['breakup2'] = {**MODELS['drive2'], **dict(zip(BREAK, json.load(open(_BR))['best']['x']))}
LATEST = 'drive2' if 'drive2' in MODELS else list(MODELS)[-1]     # the best on held-out captures
if 'drive2' in MODELS:
    MODELS['drive2_in'] = {**MODELS['drive2'], 'it1': -6.0, 'it2': -6.0}     # the input stages' starting point

STAGES = {
    'breakup_p': Stage(BREAK, 'pedal', dict(zip(BREAK, [1.0, 0.1, 2.0, 0.1, 2.0, 2.0, 0.3, 0.2, 0.3])), None,
                       "the breakup on the pedal's tone and drive curves"),
    'input': Stage(BREAK + INPUT, 'drive2_in' if 'drive2_in' in MODELS else 'pedal',
                   {**dict(zip(BREAK, [1.0, 0.1, 2.0, 0.1, 2.0, 2.0, 0.3, 0.2, 0.3])), 'it1': 6.0, 'it2': 6.0},
                   lambda P: -40 < P['it1'] < 40 and -40 < P['it2'] < 40,
                   'per-channel input stages (before the Drive controls) with the breakup'),
    'drive': Stage(DRIVE, 'tone_par1' if 'tone_par1' in MODELS else 'pedal',
                   dict(a1=0.6, le1=0.3, a2=0.6, le2=0.3, b1=3.0, b2=3.0, g2db=1.5, Gin=1.0),
                   lambda P: 0.05 < P['a1'] < 12 and 0.05 < P['a2'] < 12 and P['le1'] < -0.5 and P['le2'] < -0.5,
                   'the Drive knobs: tapers, floors, bright-shelf depths, channel balance and input gain'),
    'tone': Stage(TONE, 'fit8', dict(zip(TONE, [200, 0.08, 1.5, 0.6, 80, 0.3, 0.6, 400, 0.02, 0.8, 0.8, 0.5])),
                  valid_tone, 'the tone stage, breakup as fit_8'),
    'breakup': Stage(BREAK, LATEST,
                     dict(zip(BREAK, [1.0, 0.1, 2.0, 0.1, 2.0, 2.0, 0.3, 0.2, 0.3])), None, 'the breakup, tone fixed'),
    'all': Stage(BREAK + TONE, LATEST,
                 {**dict(zip(BREAK, [1.0, 0.1, 2.0, 0.1, 2.0, 2.0, 0.3, 0.2, 0.3])),
                  **dict(zip(TONE, [200, 0.08, 1.5, 0.6, 80, 0.3, 0.6, 400, 0.02, 0.8, 0.8, 0.5]))}, valid_tone,
                 'everything at once (CMA-ES handles the correlations)'),
}
