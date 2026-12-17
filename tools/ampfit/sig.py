"""Signal helpers shared by every amp fit: the Probe's noise, resampling to 48 kHz, band spectra, response, frames.
These are the definitions the Twofold fits used (duo/twin_analyse.py, duo/fit/fit_nl.py, fit_x2.py, fit_dyn.py,
fit_7k.py), gathered in one place so every fit scores the same way."""
import os
import struct
import wave

import numpy as np

FS = 48000
SEED = 0x2545F491
HB = np.array([80, 120, 200, 300, 500, 800, 1200, 2000, 3000, 5000, 8000])          # response bands
BANDS = np.array([63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150,
                  4000, 5000, 6300, 8000, 10000, 12500])                                   # spectrum bands
FR = 2048                                                                                 # level frames (43 ms)


def probe_noise(n, level=1.0, cache_dir=None):
    """The Probe's Noise mode (xorshift32, as hostprobe_kernel.asm), n samples at `level`; cached as noise_{n}.npy."""
    p = os.path.join(cache_dir, f'noise_{n}.npy') if cache_dir else None
    if p and os.path.exists(p):
        x = np.load(p)
    else:
        x = np.empty(n, np.float32)
        r = SEED
        for k in range(n):
            r ^= (r << 13) & 0xFFFFFFFF
            r ^= r >> 17
            r ^= (r << 5) & 0xFFFFFFFF
            x[k] = np.float32((r >> 8) * 1.1920928955078125e-07 - 1.0)
        if p:
            np.save(p, x)
    return x * np.float32(level)


def sinc_at(x, pos, cutoff=0.45, taps=48):
    out = np.empty(len(pos))
    k = np.arange(-taps, taps + 1)
    for s in range(0, len(pos), 20000):
        p = pos[s:s + 20000]
        i0 = np.floor(p).astype(int)
        fr = p - i0
        idx = np.clip(i0[:, None] + k[None, :], 0, len(x) - 1)
        d = k[None, :] - fr[:, None]
        w = 2 * cutoff * np.sinc(2 * cutoff * d) * (0.5 + 0.5 * np.cos(np.pi * d / (taps + 1)))
        out[s:s + 20000] = np.sum(x[idx] * w, axis=1)
    return out


def to48(x, rate, ppm=0.0):
    if rate == FS and not ppm:
        return np.asarray(x, float)
    n = int(len(x) * FS / rate)
    return sinc_at(x, np.arange(n) * (rate / FS) * (1 + ppm * 1e-6), cutoff=0.45 * min(1, FS / rate))


def _segs(y, n, hop, start=0):
    """The Welch segments y[i:i+n] for i in range(start, len(y) - n, hop), as a 2-D view."""
    k = len(range(start, len(y) - n, hop))
    return np.lib.stride_tricks.sliding_window_view(y[start:], n)[::hop][:k]


def _band_matrix(n, bands, width):
    """Columns that average an n-point rfft's bins over each band (b / width .. b * width)."""
    ff = np.fft.rfftfreq(n, 1 / FS)
    M = np.zeros((len(ff), len(bands)))
    for j, b in enumerate(bands):
        m = (ff > b / width) & (ff < b * width)
        M[m, j] = 1 / m.sum()
    return M


_W4096 = np.hanning(4096)
_BP = _band_matrix(4096, BANDS, 1.12)


def bandpsd(y):
    """Band levels (dB) of y's Welch spectrum (4096 Hann, half overlap) in BANDS."""
    S = np.mean(np.abs(np.fft.rfft(_segs(y, 4096, 2048) * _W4096, axis=1)) ** 2, 0)
    return 10 * np.log10(S @ _BP + 1e-30)


def lvl(ps):
    return 10 * np.log10(np.sum(10 ** (ps / 10)))


def band_means_db(f, h, bands=HB):
    return np.array([20 * np.log10(np.mean(h[(f > b / 1.15) & (f < b * 1.15)])) for b in bands])


_W8192 = np.hanning(8192)
_HBM = _band_matrix(8192, HB, 1.15)


def response_db(x, y):
    """H1 (Welch, 8192 Hann, half overlap, from 0.25 s) of y against x, in the response bands, dB."""
    return Response(x).db(y)


class Response:
    """response_db against one fixed input x: its segments' spectra computed once. db(y, scale) is the response of y
    against x * scale."""
    def __init__(self, x):
        self.Xc = np.conj(np.fft.rfft(_segs(np.asarray(x, float), 8192, 4096, FS // 4) * _W8192, axis=1))
        self.Sxx = np.sum(np.abs(self.Xc) ** 2, 0)
        self.k = len(self.Xc)

    def db(self, y, scale=1.0):
        Y = np.fft.rfft(_segs(y, 8192, 4096, FS // 4)[:self.k] * _W8192, axis=1)
        return 20 * np.log10(np.abs(np.sum(self.Xc * Y, 0) / (self.Sxx * scale)) @ _HBM)


def frames(y):
    n = len(y) // FR
    return 10 * np.log10(np.mean(y[:n * FR].reshape(n, FR) ** 2, 1) + 1e-20)


_FRQ = np.fft.rfftfreq(FR, 1 / FS)


def high_share(y, lo=1500, hi=7000):
    """Per frame: dB of the lo..hi band's share of 80 Hz..hi (brightness, level-free)."""
    k = len(y) // FR
    Y = np.abs(np.fft.rfft(y[:k * FR].reshape(k, FR) * np.hanning(FR), axis=1)) ** 2
    return 10 * np.log10(Y[:, (_FRQ > lo) & (_FRQ < hi)].sum(1) / (Y[:, (_FRQ > 80) & (_FRQ < hi)].sum(1) + 1e-20) + 1e-12)


def write_wav_f32(path, y):
    d = np.asarray(y, '<f4').tobytes()
    open(path, 'wb').write(b'RIFF' + struct.pack('<I', 36 + len(d)) + b'WAVEfmt ' +
                           struct.pack('<IHHIIHH', 16, 3, 1, FS, FS * 4, 4, 32) + b'data' + struct.pack('<I', len(d)) + d)


def read_wav_f32(path):
    """Channel 0 of a float32 WAV, as float64."""
    b = open(path, 'rb').read()
    i, ch = 12, 1
    while i < len(b):
        cid = b[i:i + 4]
        m = struct.unpack('<I', b[i + 4:i + 8])[0]
        if cid == b'fmt ':
            ch = struct.unpack('<HH', b[i + 8:i + 12])[1]
        if cid == b'data':
            return np.frombuffer(b[i + 8:i + 8 + m], '<f4').astype(float)[::ch]
        i += 8 + m + (m & 1)
    raise ValueError(f'{path}: no data chunk')


def read_wav_i16_stereo(path):
    """(left, right, rate) of a 16-bit stereo WAV, as floats."""
    w = wave.open(path)
    r = w.getframerate()
    x = np.frombuffer(w.readframes(w.getnframes()), '<i2').reshape(-1, 2) / 32768.
    return x[:, 0], x[:, 1], r
