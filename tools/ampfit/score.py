"""The cost: how far a model's renders are from the real amp's captures (the Twofold fits' score, fit_7k.py / fit_8.py
/ fit_9.py, in one place).

Per noise capture (the render's noise part, sign and trim as the amp's config says):
  response error: the H1 response in the HB bands (to `resp_max` Hz) minus the measured one, dB
  shape error:    RMS of the band spectrum's shape (level removed) minus the measured shape, dB
  level error:    the band spectrum's level minus the measured level, dB
noise term = sqrt(mean response err^2 + mean shape^2 + level_w * mean level^2)
Per guitar take (the render through the take's IR, if any): per-frame level error with its median removed (std, and
its slope against the dry level), and the median brightness error (high band's share).
guitar term = sqrt(mean(std^2 + bright_w * bright^2)); cost = sqrt(noise^2 + (guitar_w * guitar)^2)."""
import numpy as np

from . import sig


def fast_len(n):
    """The smallest 2^a 3^b 5^c >= n (a quick FFT length)."""
    best, p5 = 1 << (int(n) - 1).bit_length(), 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            m = p35
            while m < n:
                m *= 2
            best = min(best, m)
            p35 *= 3
        p5 *= 5
    return best


class Score:
    def __init__(self, lib, pre=sig.FS, sign=-1.0, trim_db=0.65, resp_max=5000, level_w=0.5, bright_w=0.25,
                 guitar_w=2.0):
        self.lib, self.pre, self.sign, self.trim = lib, pre, sign, 10 ** (trim_db / 20)
        self.hbi = sig.HB <= resp_max
        self.level_w, self.bright_w, self.guitar_w = level_w, bright_w, guitar_w
        self.resp = sig.Response(lib.x0)                    # the input's spectra, once
        self.irf = {}                                        # a take's IR spectrum, once

    def noise_parts(self, c, out):
        n = self.lib.n
        y = self.sign * out[self.pre:self.pre + n] / self.trim
        dh = self.resp.db(y, c.level) - c.mh
        ps = sig.bandpsd(np.fft.irfft(np.fft.rfft(y) * c.refm, n)[sig.FS // 4:])[self.lib.sel]
        l = sig.lvl(ps)
        return dh, float(np.sqrt(np.mean(((ps - l) - (c.mp - c.ml)) ** 2))), float(l - c.ml)

    def guitar_parts(self, g, out):
        y = out[:len(g.amp)]
        if g.ir:
            if g.name not in self.irf:
                n = fast_len(len(y) + len(g.irv))
                self.irf[g.name] = n, np.fft.rfft(g.irv, n)
            n, H = self.irf[g.name]
            y = np.fft.irfft(np.fft.rfft(y, n) * H, n)[:len(g.amp)]
        e = (sig.frames(y) - g.fa)[g.mask]
        e = e - np.median(e)
        return (float(np.std(e)), float(np.polyfit(g.fd[g.mask], e, 1)[0]),
                float(np.median((sig.high_share(y) - g.ha)[g.mask])))

    def noise_term(self, parts):
        if not parts:
            return float('nan')
        hs = np.mean([np.mean(d[self.hbi] ** 2) for d, _, _ in parts.values()])
        sh = np.mean([s ** 2 for _, s, _ in parts.values()])
        lv = np.mean([l ** 2 for _, _, l in parts.values()])
        return float(np.sqrt(hs + sh + self.level_w * lv))

    def guitar_term(self, gparts):
        if not gparts:
            return 0.0
        return float(np.sqrt(np.mean([s ** 2 + self.bright_w * h ** 2 for s, _, h in gparts.values()])))

    def evaluate(self, outs, caps, takes):
        """(cost, noise term, guitar term, per-capture parts, per-take parts) for renders `outs`."""
        parts = {c.name: self.noise_parts(c, outs[c.name]) for c in caps}
        gparts = {g.name: self.guitar_parts(g, outs[g.name]) for g in takes}
        return self.combine(parts, gparts)

    def combine(self, parts, gparts):
        """evaluate()'s result from per-capture and per-take parts already worked out."""
        nz, gt = self.noise_term(parts), self.guitar_term(gparts)
        return float(np.sqrt(nz ** 2 + (self.guitar_w * gt) ** 2)), nz, gt, parts, gparts
