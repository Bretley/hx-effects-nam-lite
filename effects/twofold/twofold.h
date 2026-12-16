/* twofold.h - "Twofold": an efficient two-channel amp of our own, voiced by measurement to sit close to a
 * boutique two-channel American-style combo (Line 6's Divided Duo) at one user's settings. An original
 * algorithm; no vendor code. Its filters and clip were fitted to the stock amp's measured responses (noise
 * through the unit, 40 captures, 2026-12-14): each knob within about 1 dB, levels within about 1 dB.
 *
 * Signal path (per sample, 48 kHz):
 *   in -> channel 1 (highpass 376 Hz, shelf -14 dB at 3.1 kHz, peak -17 dB at 613 Hz, x 10.7 dB; a bright
 *         shelf at 3.3 kHz whose gain falls as Drive 1 rises; x Drive 1 on an exponential taper)
 *       + channel 2 (a bright shelf at 1 kHz whose gain falls as Drive 2 rises; x Drive 2)
 *   -> Tone (a blend between flat and a -6.7 dB notch at 1.9 kHz)
 *   -> Cut (a first-order treble cut whose corner moves with the knob)
 *   -> x Master x 44.3 dB x Sag -> clip: hard at +-1, offset -0.006 (antiderivative anti-aliasing, first order)
 *   -> Presence (a broad peak at 4.5 kHz, -2.6 .. +1.1 dB) -> fixed voicing (seven biquads)
 *   -> x Ch Vol x (-1 / 44.3 dB): the real amp's output is inverted, so this is too.
 * Sag: every 16 samples, the clip output's mean size, smoothed (about 170 ms); the drive into the clip is
 * divided by 1 + 33 x Sag x that.
 *
 * Bit-exact on the SHARC port: divisions use cf_recip, geiger_exp the only transcendental, constants rounded
 * once, -ffp-contract=off.
 */
#ifndef TWOFOLD_H
#define TWOFOLD_H

#include "../common/fx.h"

enum { TF_DRIVE1, TF_DRIVE2, TF_TONE, TF_CUT, TF_PRESENCE, TF_CHVOL, TF_MASTER, TF_SAG, TF_NPARAMS };

typedef struct {
#ifdef TF_FIT
    float zl[2];                        /* the fit build's optional lowpass after the clip */
#endif
    float z[13][2];                     /* biquads: c1 hp, c1 shelf, c1 peak, c1 bright, c2 bright, tone, pres, voicing x 6 */
    float vd;                           /* the voicing's one-sample delay between its halves (the kernel runs them
                                           side by side in SIMD) */
    float vlp;                          /* the voicing's first-order lowpass */
    float ct;                           /* Cut (first order) */
    float lx, ly;                       /* the soft stage's lowpass: last input, last output */
    float sx, sy, ix, iy;               /* the bass shelf and its inverse: last input, last output */
    float w1, f1;                       /* clip: last input, its antiderivative */
    float env, acc, gs;                 /* sag: envelope, this tick's sum, the gain it gives */
    float eh, ih, h;                    /* supply sag: envelope; the ceiling's inverse and the ceiling */
    int tick;
} TwofoldState;

extern const FxAlgorithm fx_twofold;

#endif
