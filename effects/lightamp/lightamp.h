/* lightamp.h - the light amp engine (reference): one engine, many amps, each amp a table.
 *
 * An amp is a model: its knobs, a constant pool, three small programs and a chain of stages.
 *   - the reset program sets the state an instance starts from;
 *   - the knob program turns the knobs into coefficients (each call; the SHARC kernel only when a knob moved);
 *   - the tick program runs every LA_TICK samples (the slow updates: sag envelopes and what they drive);
 *   - the chain runs stage by stage over the samples up to the next tick (at most LA_TICK), each stage over all
 *     of them before the next starts. Per sample, every stage does what the amp's own code does, in the same
 *     order, so an amp moved onto the engine gives the same output to the bit.
 *
 * An instance is a tick counter and LA_M words m[]: the clamped knobs first (m[0 .. nparams-1]), then whatever
 * the model lays out (coefficients, filter states, envelopes, scratch). An operand >= 0 names a word m[i], one
 * < 0 a constant: pool[-1 - i] (LA_K(i)).
 *
 * Bit-exact as the amps it hosts: divisions cf_recip, square roots la_rsqrt (an integer seed, two Newton steps),
 * geiger_exp the only transcendental, -ffp-contract=off.
 */
#ifndef LIGHTAMP_H
#define LIGHTAMP_H

#include "../common/fx.h"

#define LA_M     128                  /* instance words */
#define LA_TICK  16                   /* samples between ticks (the unit's block) */
#define LA_NBUF  3                    /* the chain's sample buffers: buffer 0 starts as the input */
#define LA_EPS   1.0e-5f              /* the hard clip's antiderivative step below this: the midpoint instead */

#define LA_K(i) (-1 - (i))            /* operand: constant i of the pool */

/* program ops: d the destination word; a, b, c, e operands; p a constant array */
enum {
    LA_END,
    LA_MOV,                           /* d = a */
    LA_ADD, LA_SUB, LA_MUL,           /* d = a + b, a - b, a * b */
    LA_EXP,                           /* d = geiger_exp(a) */
    LA_RCP,                           /* d = cf_recip(a) */
    LA_RSQ,                           /* d = la_rsqrt(a) */
    LA_CL01,                          /* d = a clamped to 0.0001 .. 0.9999 */
    LA_MINC,                          /* d = a > b ? b : a */
    LA_SGT,                           /* d = a > b ? c : e */
    LA_SLT,                           /* d = a < b ? c : e */
    LA_ANTI,                          /* d = the hard clip's antiderivative at a: clip level b, c = 0.5 b b */
    LA_POLY8,                         /* d = p0 + p1 t + p2 m + p3 l + p4 m m + p5 l m + p6 t m + p7 t l; a, b, c = t, m, l */
    LA_PW7,                           /* d = p0 + a (p1 + a (p2 + ... a p6)), Horner */
    LA_TONE3,                         /* d .. d+6 = B0 B1 B2 B3 A1 A2 A3: the bilinear 3rd-order tone stack from the
                                         s-domain b1 b2 b3 a1 a2 a3 at words a .. a+5 (2 fs folded in) */
    LA_SHELF,                         /* d .. d+4 = b0 b1 b2 a1 a2: high shelf, gain e^a (nepers), cos b, sin-term c */
    LA_PEAK                           /* d .. d+4 = b0 b1 b2 a1 a2: peak, A = a, alpha b, c = -2 cos */
};

typedef struct {
    int op, d, a, b, c, e;
    const float *p;
} LaOp;

/* stages: each reads buffer src (and src2), writes buffer dst (the same buffer is fine); st the first state word */
enum {
    LA_S_END,
    LA_S_GAIN,                        /* y = x g                                       o: g */
    LA_S_ADD,                         /* y = x + x2 (x2 from src2)                      */
    LA_S_TDF1,                        /* first order, transposed: y = b0 x + s; s = b1 x - a1 y      o: b0 b1 a1 (or cb, ca) */
    LA_S_DF1,                         /* first order, direct: y = b0 x + b1 x1 - a1 y1  o: b0 b1 a1;  st: x1 y1 */
    LA_S_BQ,                          /* biquad, transposed: cb[3], ca[2], or words o[0] .. o[0]+4    st: z0 z1 */
    LA_S_TDF3,                        /* third order, transposed: words o[0] .. +6 = B0 B1 B2 B3 A1 A2 A3; st: t1 t2 t3 */
    LA_S_BLENDBQ,                     /* y = ga x + gb bq(x)                            o: ga gb; cb, ca; st: z0 z1 */
    LA_S_HCLIP,                       /* hard clip at +-K with an offset, first-order antiderivative anti-aliasing
                                         o: K, 0.5 K K, offset, count word (+1 a sample outside +-K), sum word
                                         (+|y| after the offset);                      st: u1 f1 */
    LA_S_SOFTQ,                       /* soft clip v / sqrt(1 + v^2) with an offset, its exact antiderivative form
                                         (u + u1) / (sqrt(1 + u^2) + sqrt(1 + u1^2)) - c1   o: offset; st: u1 q1 c1 */
    LA_S_SOFTLO,                      /* the lows squashed: lo = b0 u + b1 lx + p ly (first-order lowpass);
                                         y = (u - lo) + lo / sqrt(1 + (lo it)^2)       o: b0 b1 p it;  st: lx ly */
    LA_S_DELAY1                       /* y = the last sample's x                        st: the last x */
};

typedef struct {
    int kind, src, src2, dst;
    const float *cb, *ca;             /* fixed coefficients, or NULL: from the operands */
    int st;
    int o[6];
} LaStage;

typedef struct {
    const FxParamDesc *params;
    int nparams;
    const float *pool;
    const LaOp *reset, *knobs, *tick;
    const LaStage *chain;
    int out;                          /* the buffer the chain leaves the output in */
    int nwords;                       /* instance words the model uses (<= LA_M) */
    int npool;                        /* constants in the pool */
} LaModel;

typedef struct {
    int tick;
    float m[LA_M];
} LaInst;

float la_rsqrt(float a);              /* 1 / sqrt(a), a >= 1 */
void la_reset(const LaModel *md, void *state);
void la_process(const LaModel *md, void *state, const FxParams *p, const float *in, float *out, size_t frames);

/* an FxAlgorithm for a model: LA_ALGORITHM(fx_la_claudia, "la_claudia", "Claudia (engine)", MODEL, PARAMS, N) */
#define LA_ALGORITHM(var, id, disp, model, params, n)                                                          \
    static void var##_reset(void *st, float sr) { (void)sr; la_reset(&(model), st); }                          \
    static void var##_process(void *st, const FxParams *p, const float *in, float *out, size_t frames)         \
    { la_process(&(model), st, p, in, out, frames); }                                                          \
    const FxAlgorithm var = { id, disp, sizeof(LaInst), params, n, var##_reset, var##_process };              \
    const LaModel *const var##_model = &(model)

extern const FxAlgorithm fx_la_claudia, fx_la_friedegg, fx_la_twofold;
extern const LaModel *const fx_la_claudia_model, *const fx_la_friedegg_model, *const fx_la_twofold_model;  /* for the
                                                    SHARC kernel's table builder (effects/lightamp/sharc) */

#endif
