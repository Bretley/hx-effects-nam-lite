/* cleanface.h - "Cleanface": an efficient clean amp of our own, voiced by measurement to sit close to a
 * blackface-style twin clean. An original algorithm; no vendor code. Its filters and clip were fitted to the
 * stock amp's measured responses (noise through the unit, 28 + 4 captures, 2026-12-13): the linear part within
 * about 0.3-0.9 dB, the clip's output spectrum within 0.8 dB over a 32 dB range of input level.
 *
 * Signal path (per sample, 48 kHz):
 *   in x Drive gain (dB = -19.4 + 62.71 d - 20.81 d^2: -19.4 at 0, 0 at 0.35, +22.5 at 1)
 *   -> 20 Hz highpass -> tone stack (a third-order bass/mid/treble network of the classic passive kind,
 *      bilinear, its coefficients worked out each call from the knobs; bass and mid on exponential tapers)
 *   -> fixed voicing (peak +2 dB at 746 Hz, lowpass 16 kHz Q 0.3: with the clip's ADAA droop, the measured top end) x 35.46 dB
 *   -> Presence (first-order high shelf at 3.8 kHz, 0 .. +11 dB)
 *   -> x Ch Vol ((v / 0.85)^2) x Master (exp(4.375 (m - 1)): -38 dB at 0)
 *   -> pre-emphasis (first-order shelf at 1.9 kHz, +8.8 dB) -> hard clip at +-0.360, offset +0.113 of that
 *      (antiderivative anti-aliasing, first order) -> de-emphasis (the same shelf, -8.8 dB)
 *   -> Sag (first-order low shelf at 2.07 kHz, -4.4 dB x (Sag - 0.5) x the clip envelope).
 * The clip envelope: every 16 samples, the fraction of them that clipped, smoothed (100 ms); x 2, capped at 1.
 *
 * Bit-exact on the SHARC port: divisions use cf_recip (the unit's RECIPS seed table, then three Newton steps),
 * geiger_exp the only transcendental, constants rounded once, -ffp-contract=off.
 */
#ifndef CLEANFACE_H
#define CLEANFACE_H

#include "../common/fx.h"

enum { CF_DRIVE, CF_BASS, CF_MID, CF_TREBLE, CF_PRESENCE, CF_CHVOL, CF_MASTER, CF_SAG, CF_NPARAMS };

typedef struct {
    float hp_x, hp_y;                   /* 20 Hz highpass */
    float t1, t2, t3;                   /* tone stack (transposed direct form II) */
    float pk1, pk2, lp1, lp2;           /* voicing biquads (TDF II) */
    float pr;                           /* presence shelf state */
    float it;                           /* pre-emphasis state */
    float u1, f1;                       /* the clip: last input, its antiderivative */
    float tl;                           /* de-emphasis state */
    float sg, sb0, sb1;                 /* sag shelf: state, its coefficients (set every 16 samples) */
    float env;                          /* clip envelope */
    int tick, clipped;                  /* samples into the 16-sample tick, how many of them clipped */
} CleanfaceState;

float cf_recip(float x);                /* 1 / x as the SHARC's RECIPS + three Newton steps give it */

extern const FxAlgorithm fx_cleanface;

#endif
