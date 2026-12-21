/* synthguy.h - "Synth Guy": a synth step-sequencer block. An original algorithm; no vendor code, tables or patches.
 *
 * The guitar passes through at exactly unity (a non-finite input sample is replaced by 0); a mono synth line is
 * added, played from the user's note bank in User IR slot SYNTHGUY_USER_SLOT (written by the Synth Guy editor or
 * notes.py), in time with tap tempo. No pitch tracking, no MIDI. docs/synthguy-plan.md has the design.
 *
 * Control rate: everything but the audio itself runs once every 16 samples (one block on the unit, 1/3 ms): the
 * clock, the steps (a note starts or ends on the first 16-sample block at or after its exact time), the patch, the
 * envelopes' filter half, glide, the LFO and the filter's coefficient. The reference keeps a sample count so its
 * output does not depend on how process() is called.
 *
 * Clock (Click's, effects/metronome): Time is one beat in seconds (0.1 .. 4.0, the host delay's Time knob, tap
 * tempo) -> BPM x 100 (click_bpm100); an integer accumulator gains BPM x 100 x 4 a sample (x 16 a block) and a
 * sixteenth falls when it reaches SYNTHGUY_PERIOD. The step counter wraps at the pattern's length.
 *
 * The note bank (User IR slot 120, 2,048 float samples; every value v x 2^-21, exact and under 8):
 *   0..3   0.5, -0.5, 6.0 (a note bank; grooves 5.0, NAM captures 3.0, Bass Guy 7.0), 1.0 (version)
 *   4      the patterns (1..20) / 2        5  the steps in all / 1024 (unused)     6  a check (unused)  7  0
 *   8..27  each pattern's directory value: first step << 9 | length (4..384, a multiple of 4)
 *   28..   20 patches, SG_NSET values each (pattern k's at 28 + k x SG_NSET; SG_* below, each 0..its maximum)
 *   SG_STEPS..  the steps, one a sample: note (bits 0-6; 0 = a rest) | gate - 1 (bits 7-10: 1..16 sixteenths of a
 *          step) << 7 | tie (bit 11: hold into the next step, which slides to its note) | accent (bit 12)
 * Pattern picks the pattern (mod their number) and its patch; the Patch knob, when not 0, plays built-in patch
 * Patch - 1 instead (synthguy_builtin). An empty slot, another header, or a pattern whose directory value is not a
 * length of 4..384 (a multiple of 4) ending inside the slot (first + length <= SG_MAX_STEPS) plays NOTHING (the guitar alone); a step sample that is not a
 * value 0 <= v < 8 is a rest; a patch value is clamped to its range.
 *
 * The voice (mono): osc 1 (saw, square, pulse, triangle) and osc 2 (the same, or off) a coarse and fine interval
 * above it, hard sync (osc 1's wrap restarts osc 2), a square an octave down, noise; -> x drive -> a 4-pole ladder
 * lowpass with a soft clip (1.5 u - 0.5 u^3 of u clamped to +-1) inside its feedback loop -> x the amp envelope
 * (ADSR) x accent x the patch's level -> an optional fuzz (the same shaper) -> x Level, added to the guitar.
 * The filter's cutoff (in semitones above C1) is the patch's + the Cutoff knob + the filter envelope (AD) x its
 * amount + accent + the LFO; the LFO is a triangle locked to the step clock (a note value of the tempo), to the
 * cutoff, the pitch, the pulse width or osc 2's pitch (a sync sweep). Glide (per block) on tied notes only.
 *
 * Nine parameters (the host's knob words 5..11, 13, 14). Bit-exact on the SHARC port: no division, no
 * transcendental at run time; tables built once in double and rounded once; -ffp-contract=off.
 */
#ifndef SYNTHGUY_H
#define SYNTHGUY_H

#include "../common/fx.h"

enum { SG_TIME, SG_PATTERN, SG_CUTOFF, SG_RESO, SG_DECAY, SG_GLIDE, SG_TRANSPOSE, SG_LEVEL, SG_PATCH, SG_NPARAMS };

/* a patch's settings, in the slot's (and the built-in table's) order; each 0..synthguy_set_max(k) */
enum { SG_WAVE1, SG_WAVE2, SG_COARSE, SG_FINE, SG_PW, SG_SYNC, SG_SUB, SG_NOISE, SG_MIX, SG_CUT, SG_RES, SG_DRIVE,
       SG_ENVAMT, SG_FATT, SG_FDEC, SG_AATT, SG_ADEC, SG_ASUS, SG_AREL, SG_GLIDET, SG_ACCENT, SG_LFORATE, SG_LFODEPTH,
       SG_LFOTARGET, SG_FUZZ, SG_PLEVEL, SG_NSET };

#define SYNTHGUY_USER_SLOT 120
#define SYNTHGUY_PATTERNS 20
#define SYNTHGUY_BUILTINS 11
#define SYNTHGUY_MAX_LEN 384
#define SYNTHGUY_PERIOD 288000000u          /* 48,000 x 60 x 100: a sixteenth, in BPM x 100 x 4 per sample */
#define SYNTHGUY_GATE_UNIT 18000000u        /* a sixteenth of a step */
#define SYNTHGUY_NONE 0xFFFFFFFFu
#define SYNTHGUY_SEED 0x2545F491u
#define SG_DIR 8
#define SG_PATCH0 28
#define SG_STEPS (SG_PATCH0 + SYNTHGUY_PATTERNS * SG_NSET)   /* 548 */
#define SG_MAX_STEPS (2048 - SG_STEPS)                       /* 1,500 */
#define SG_TIMES 32                                          /* the envelope and glide time settings: 0..31 */
#define SG_NCUT 56                                           /* the cutoff table: every 2 semitones from C1 */
#define SG_LFORATES 9

/* a step sample's fields */
#define SG_NOTE_MASK 127u
#define SG_GATE_SHIFT 7
#define SG_TIE (1u << 11)
#define SG_ACC (1u << 12)

typedef struct {
    uint32_t sub;                          /* the sample in the block (0..15): the control update falls at 0 */
    uint32_t acc, step, pend, len;         /* the clock */
    uint32_t gthr;                         /* the note releases when acc reaches it (SYNTHGUY_NONE: held) */
    uint32_t note, tied, accent, glide, jump;   /* the note; the step before was tied; accent; gliding; a new note */
    uint32_t stage, fstage, rnd, ok;       /* amp envelope stage (0 off, 1 attack, 2 decay/sustain, 3 release), filter
                                              envelope stage (0 off, 1 attack, 2 decay), noise, the slot is playing */
    float env, fenv, cur;                  /* amp and filter envelopes; the pitch (osc 1's cycles a sample), gliding */
    float p1, p2, ps, y1, y2, y3, y4;      /* oscillator phases (0..1), the ladder's four poles */
    /* this block's coefficients (the control update's) */
    float inc1, inc2, incs, pw, m1, m2, msub, mnoise, drive, k, g, aa, ad, sus, ar, gain, fgain, lvl;
    uint32_t w1, w2, sync, fuzz;
    const uint32_t *user;                  /* the slot's 2,048 samples (float bits), 0 if empty: the host's IR store */
    /* bookkeeping the tests read (not in the SHARC port's state) */
    uint32_t fires, last_step, last_value, notes, slides, releases;
    uint64_t sample;
} SynthGuyState;

extern const FxAlgorithm fx_synthguy;

void synthguy_set_user_slot(void *state, const uint32_t *words);
int synthguy_set_max(int k);
const uint8_t *synthguy_builtin(int p);                     /* built-in patch p (0..10): SG_NSET values */
const char *synthguy_builtin_name(int p);
/* the read-only tables the kernel reads from DDR2 (SG_NSET built-in patches packed four values a word, then the
   rest), and their parts, for the checks */
const uint32_t *synthguy_tables(uint32_t *nwords);
float synthguy_inc(int note);                               /* a note's increment (cycles a sample), 0..127 */
extern const float synthguy_k127, synthguy_kinvp, synthguy_kcut, synthguy_kcent, synthguy_kres, synthguy_kdrv,
                   synthguy_kpw, synthguy_kacc, synthguy_kaccl, synthguy_kvib, synthguy_kfuz, synthguy_off;

#endif
