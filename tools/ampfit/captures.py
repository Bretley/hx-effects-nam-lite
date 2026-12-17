"""Captures and their measured features, computed once and cached.

NoiseCapture: the Probe's noise at a level through the real amp at some knob settings (NAME.npy, 44.1 kHz stereo
float32 from the IR-2; NAME_H.npy from duo/twin_analyse.py). Features: the response in the HB bands (against a
reference capture of the path without the amp) and the band spectrum + level of 1..6 s.
GuitarTake: a guitar take recorded dry (left) and through the real amp (right). Features: per-frame levels and
brightness of the amp, the dry frames (the mask: frames within 35 dB of the loudest).
Cache: CACHE_FILE beside the captures, keyed by file, size, mtime and reference."""
import os
import pickle

import numpy as np

from . import sig

CACHE_FILE = '.ampfit_cache.pkl'


class NoiseCapture:
    def __init__(self, name, level, knobs, ref, group=''):
        self.name, self.level, self.knobs, self.ref, self.group = name, level, dict(knobs), ref, group
        self.mh = self.mp = self.ml = self.coh = None          # measured: response (HB), spectrum (sel), level
        self.refm = None                                      # the reference path's |H| on the render's FFT grid

    def __repr__(self):
        return f'NoiseCapture({self.name}, L={self.level}, {self.knobs})'


class GuitarTake:
    def __init__(self, name, path, ir=None, dry_gain_db=-3.0, knobs=None):
        self.name, self.path, self.ir, self.dry_gain_db = name, path, ir, dry_gain_db
        self.knobs = dict(knobs or {})                       # the amp's settings, if not the renderer's defaults
        self.amp = self.dry = self.fd = self.fa = self.mask = self.ha = None


def _key(path):
    st = os.stat(path)
    return (os.path.abspath(path), st.st_size, int(st.st_mtime))


class Library:
    """The captures of one amp in `data_dir`, with their features (measured once, then cached)."""

    def __init__(self, data_dir, n_noise=sig.FS * 2, sel_max=6300):
        self.dir = data_dir
        self.n = n_noise
        self.sel = sig.BANDS <= sel_max
        self.freqs = np.fft.rfftfreq(n_noise, 1 / sig.FS)
        cp = os.path.join(data_dir, CACHE_FILE)
        self._cache = pickle.load(open(cp, 'rb')) if os.path.exists(cp) else {}
        self._dirty = False
        self.x0 = sig.probe_noise(sig.FS * 30, 1.0, data_dir)[sig.FS * 3:sig.FS * 3 + n_noise].astype(float)
        self.x0 = np.fft.irfft(np.fft.rfft(self.x0), n_noise)

    def path(self, name, ext='.npy'):
        return os.path.join(self.dir, name + ext)

    def _cached(self, tag, paths, fn):
        k = (tag,) + tuple(_key(p) for p in paths)
        if k not in self._cache:
            self._cache[k] = fn()
            self._dirty = True
        return self._cache[k]

    def save(self):
        if self._dirty:
            pickle.dump(self._cache, open(os.path.join(self.dir, CACHE_FILE), 'wb'))
            self._dirty = False

    def ref_h(self, ref):
        return np.load(self.path(ref + '_H'))

    def noise(self, name, level, knobs, ref, group=''):
        c = NoiseCapture(name, level, knobs, ref, group)
        rf = self.ref_h(ref)
        c.refm = np.interp(self.freqs, rf[0], rf[1])

        def measure():
            a = np.load(self.path(name + '_H'))
            mh = sig.band_means_db(a[0], a[1] / np.interp(a[0], rf[0], rf[1]))
            m = (a[0] > 100) & (a[0] < 5000)
            y = sig.to48(np.load(self.path(name))[:, 0].astype(float), 44100)[sig.FS:sig.FS * 6]
            ps = sig.bandpsd(y)[self.sel]
            return mh, ps, sig.lvl(ps), float(np.mean(a[3][m]))
        c.mh, c.mp, c.ml, c.coh = self._cached(('noise', self.sel.sum()), [self.path(name), self.path(name + '_H'),
                                                                           self.path(ref + '_H')], measure)
        return c

    def guitar(self, name, ir_path=None, dry_gain_db=-3.0, knobs=None):
        g = GuitarTake(name, self.path(name, '.wav'), ir_path, dry_gain_db, knobs)

        def measure():
            l, r, rate = sig.read_wav_i16_stereo(g.path)
            amp, dry = sig.to48(r, rate), sig.to48(l, rate)
            fd = sig.frames(dry)
            return amp, dry, fd, sig.frames(amp), fd > fd.max() - 35, sig.high_share(amp)
        g.amp, g.dry, g.fd, g.fa, g.mask, g.ha = self._cached(('guitar',), [g.path], measure)
        if ir_path:
            g.irv = np.fromfile(ir_path, '<f4', offset=44).astype(float)
        return g

    def noise_input(self, level, pre=sig.FS):
        """The render input of a noise capture: the noise's last `pre` samples, then the noise, at `level`."""
        return np.concatenate([self.x0[-pre:], self.x0]) * level
