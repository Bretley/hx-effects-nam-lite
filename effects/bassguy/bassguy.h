/* bassguy.h - "Bass Guy": an electric bass step-sequencer block. An original algorithm; no vendor code, tables or
 * patches.
 *
 * The guitar passes through at exactly unity (a non-finite input sample is replaced by 0); a bass line is added,
 * played from the user's bank in User IR slot BASSGUY_USER_SLOT (written by the Bass Guy editor), in time with tap
 * tempo. docs/bassguy-plan.md has the design. Three voices only (the user's choice): a clean finger bass through an
 * SVT-style amp, a pick bass, and a driven TS50B-style bass.
 *
 * Control rate: as Synth Guy, everything but the audio runs once every 16 samples: the clock, the steps, the patch,
 * the string's length (slides, vibrato) and the coefficients.
 *
 * The bank (User IR slot 119, 2,048 float samples; every value v x 2^-21, exact and under 8):
 *   0..3   0.5, -0.5, 7.0 (Bass Guy; Synth Guy 6.0, grooves 5.0, NAM captures 3.0), 1.0 (version)
 *   4      the patterns (1..20) / 2        5  the steps in all / 1024 (unused)     6, 7  0
 *   8..27  each pattern's directory value: first step << 9 | length (4..384, a multiple of 4)
 *   28..   20 patches, BG_NSET values each (BG_* below, each 0..its maximum)
 *   BG_STEPS..  the steps, one a sample: note (bits 0-6; 0 = a rest) | gate - 1 (bits 7-10) | velocity (bits 11-12:
 *          0 medium, 1 soft, 2 hard, 3 hardest) | articulation (bits 13-15, BG_ART_*) | tie (bit 16: held into the next
 *          step: the same note rings on, another is fretted without a new pluck; a slide glides to it)
 * An empty slot, another header or a bad pattern plays NOTHING (the guitar alone); a bad step is a rest; a patch value
 * is clamped.
 *
 * The voice: a plucked string (Karplus-Strong): a delay line of the note's period, read through a first-order
 * allpass (the fraction: exact tuning, smooth slides), a one-pole loop lowpass and a loop gain (sustain). The
 * pickup hears the string minus itself a pickup's distance along (the comb that shapes an electric bass's tone).
 * Four more allpasses in the loop make the string stiff: its upper partials run sharp of exact multiples, as a
 * real wound string's do (more on shorter, higher notes), which gives the tone its thickness and slow beating. A pluck
 * replaces the line's contents over one period with the pluck's shape: a triangle with its apex at the pluck
 * position (finger) blended with a pulse and a click (pick), low-passed by the brightness. At the note's end the
 * fretting hand damps it. Then the amp: a DC block, a compressor, low shelf / mid band / top, and two paths, clean
 * (a gentle asymmetric soft clip) and drive (high-passed, a hard asymmetric clip, low-passed), with the clean lows
 * kept under the drive.
 */
#ifndef BASSGUY_H
#define BASSGUY_H

#include "../common/fx.h"

enum { BG_TIME, BG_PATTERN, BG_TONE, BG_DRIVEK, BG_PLUCKK, BG_HUMANK, BG_TRANSPOSE, BG_LEVEL, BG_PATCH, BG_NPARAMS };

/* a patch's settings, in the slot's order; each 0..bassguy_set_max(k) */
enum { BG_TECH, BG_PLUCK, BG_BRIGHT, BG_SUSTAIN, BG_DAMP, BG_HUMAN, BG_SLIDE, BG_COMP, BG_LOW, BG_MID, BG_MIDF,
       BG_TOP, BG_DRIVE, BG_CLEAN, BG_PLEVEL, BG_PICKUP, BG_NSET };

/* articulations */
enum { BG_ART_NORMAL, BG_ART_MUTE, BG_ART_GHOST, BG_ART_SLIDE, BG_ART_HAMMER, BG_ART_VIBRATO };

#define BASSGUY_USER_SLOT 119
#define BASSGUY_PATTERNS 20
#define BASSGUY_BUILTINS 3
#define BASSGUY_MAX_LEN 384
#define BASSGUY_PERIOD 288000000u
#define BASSGUY_GATE_UNIT 18000000u
#define BASSGUY_NONE 0xFFFFFFFFu
#define BASSGUY_SEED 0x7A3D19C5u
#define BASSGUY_LINE 2048                                    /* the string: the longest period is B0's 1,555 */
#define BG_DIR 8
#define BG_PATCH0 28
#define BG_STEPS (BG_PATCH0 + BASSGUY_PATTERNS * BG_NSET)  /* 348 */
#define BG_MAX_STEPS (2048 - BG_STEPS)                      /* 1,700 */
#define BG_TIMES 32

#define BG_NOTE_MASK 127u
#define BG_GATE_SHIFT 7
#define BG_VEL_SHIFT 11
#define BG_ART_SHIFT 13
#define BG_TIE (1u << 16)

typedef struct {
    uint32_t sub;
    uint32_t acc, step, pend, len, gthr;
    uint32_t note, art, vel, sliding, held, glidein, ok, rnd;
    uint32_t sounding, damped, exn, delay, settle;           /* a note rings; damped; samples of pluck left; humanise wait */
    uint32_t w;                                      /* the line's write index */
    uint32_t n0;                                     /* the integer delay this block */
    float per, tper;                                 /* the period now (samples, gliding) and the note's */
    float vph;                                       /* vibrato phase */
    float a, apx, apy;                               /* allpass coefficient and state */
    float ds, dx[4], dy[4];                          /* the stiffness: four allpasses' coefficient and states */
    float lc, lf, gp;                                /* loop lowpass coefficient, its state, the loop gain a pass */
    float ex_amp, ex_ib1, ex_ib2, ex_beta, ex_pick, ex_c, ex_f, ex_inv, ex_u, ex_click;  /* the pluck */
    float last, lastout, oenv, odec, tgp;                     /* the last string sample; the output envelope and its decay; the
                                                        loop gain the block's gp glides to */
    float pk, pkf, xo;                               /* the pickup's distance (samples, its fraction); the old
                                                        note's fade under a new pluck */
    float dc_x, dc_y, hp2, hp3;                           /* the DC block; the low cut (a cab / DI's) */
    float cg, cenv, ca;                              /* compressor gain, its envelope, its amount */
    float lsy, lsg, lsc;                             /* low shelf: state, gain - 1, coefficient */
    float mlow, mband, mgain, mf;                    /* mid band (state-variable): states, gain - 1, frequency */
    float t1, t2, t3, tc;                            /* top: three one-poles */
    float hp, hpc, dpre, dlp, dlc, cl, clc;                /* drive path's high pass, its low pass; the clean lows */
    float dgain, dmix, cmix, gain;                   /* drive gain, drive mix, clean-lows mix, level */
    float line[BASSGUY_LINE];
    const uint32_t *user;
    /* bookkeeping the tests read */
    uint32_t fires, plucks, slides, hammers, releases, last_value;
    uint64_t sample;
} BassGuyState;

extern const FxAlgorithm fx_bassguy;

void bassguy_set_user_slot(void *state, const uint32_t *words);
int bassguy_set_max(int k);
const uint8_t *bassguy_builtin(int p);
const char *bassguy_builtin_name(int p);
float bassguy_period(int note);                     /* the note's period in samples */
const uint32_t *bassguy_tables(uint32_t *nwords);   /* the kernel's read-only tables (bassguy.c has the layout) */
const float *bassguy_consts(uint32_t *n);           /* the kernel's constants, in bassguy_kernel.py's order */

#endif
