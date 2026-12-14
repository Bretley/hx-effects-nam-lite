/* friedegg.h - "Fried Egg": an efficient high-gain amp of our own, voiced by measurement to sit close to a
 * modern hot-rodded British-style lead amp. An original algorithm; no vendor code. Its filters and clips were
 * fitted to the stock amp's measured responses (noise through the unit, 38 captures, 2026-12-14): the tone
 * stack within 0.4 dB, the distorted output spectra within 0.4-0.8 dB over a 40 dB range of input level.
 *
 * Signal path (per sample, 48 kHz):
 *   in -> pre (highpass 383 Hz, shelf +12.5 dB at 3.2 kHz, x 22 dB)
 *   -> clip 1: soft, v / sqrt(1 + v^2), offset 0.24 (antiderivative anti-aliasing: the exact
 *      (u + u1) / (sqrt(1 + u^2) + sqrt(1 + u1^2)), no division by the step)
 *   -> x Drive (-4.9 dB + 67.9 dB x (1 - e^-3d) / (1 - e^-3))
 *   -> interstage (highpass 68 Hz, lowpass 6.9 kHz)
 *   -> clip 2: hard at +-1, offset 0.39 (antiderivative anti-aliasing, first order)
 *   -> fixed voicing (five biquads) -> tone stack (third-order bass/mid/treble network, bass on an
 *      exponential taper; coefficients from the knobs each call)
 *   -> Presence (first-order shelf at 2.8 kHz and a broad peak at 262 Hz, both moving from the default)
 *   -> x Ch Vol x Master x level -> low shelf at 1.4 kHz (Master's body above 0.52; Sag x the clip envelope).
 * The clip envelope: every 16 samples, the fraction of them that clip 2 clipped, smoothed (100 ms); x 2, capped at 1.
 *
 * Bit-exact on the SHARC port: divisions use cf_recip, square roots fe_rsqrt (an integer seed, two Newton
 * steps), geiger_exp the only transcendental, constants rounded once, -ffp-contract=off.
 */
#ifndef FRIEDEGG_H
#define FRIEDEGG_H

#include "../common/fx.h"

enum { FE_DRIVE, FE_BASS, FE_MID, FE_TREBLE, FE_PRESENCE, FE_CHVOL, FE_MASTER, FE_SAG, FE_NPARAMS };

typedef struct {
    float pr1, pr2;                     /* pre biquad (TDF II) */
    float u1, q1, c1;                   /* clip 1: last input, sqrt(1 + u1^2), its output at rest */
    float m1, m2;                       /* interstage biquad */
    float w1, f1;                       /* clip 2: last input, its antiderivative */
    float v[5][2];                      /* the voicing biquads */
    float t1, t2, t3;                   /* tone stack */
    float ps;                           /* presence shelf state */
    float pk1, pk2;                     /* presence peak */
    float ls;                           /* low shelf state */
    float lb0, lb1, lg;                 /* low shelf coefficients and the sag's level (set every 16 samples) */
    float env;                          /* clip 2 envelope */
    int tick, clipped;
} FriedEggState;

float fe_rsqrt(float a);                /* 1 / sqrt(a), a >= 1 */

extern const FxAlgorithm fx_friedegg;

#endif
