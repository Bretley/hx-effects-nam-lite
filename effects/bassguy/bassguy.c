/* bassguy.c - Bass Guy, the reference (bassguy.h has the design). */
#include "bassguy.h"
#include "../metronome/metronome.h"            /* click_bpm100: Click's tempo, to the bit */

#include <math.h>
#include <string.h>

#define PI 3.14159265358979323846
#define RATE 48000.0
#define MASK (BASSGUY_LINE - 1u)
#define NAPC 64

static const FxParamDesc PARAMS[BG_NPARAMS] = {
    { "time",      "Time",      FX_CONTINUOUS, 0.1f, 4.0f,  0.5f, "s (one beat)", "next block (BPM rounded to 0.01)" },
    { "pattern",   "Pattern",   FX_INTEGER,    0.0f, 19.0f, 0.0f, "", "next step" },
    { "tone",      "Tone",      FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "0.5 = the patch's", "next note (string), next block (amp)" },
    { "drive",     "Drive",     FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "0.5 = the patch's; 0 clean, 1 full drive", "next block" },
    { "pluck",     "Pluck",     FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "0.5 = the patch's; 0 bridge, 1 neck", "next note" },
    { "humanise",  "Humanise",  FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "0.5 = the patch's; 0 machine-tight", "next note" },
    { "transpose", "Transpose", FX_INTEGER,    0.0f, 20.0f, 10.0f, "semitones - 10", "next note" },
    { "level",     "Level",     FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "x (shown as %)", "next block" },
    { "patch",     "Patch",     FX_INTEGER,    0.0f, 3.0f,  0.0f, "0 = the pattern's, 1..3 built-in", "next block" },
};

static const uint8_t SET_MAX[BG_NSET] = { 1, 127, 31, 31, 31, 127, 31, 127, 127, 127, 31, 31, 127, 127, 127, 127 };

/* tech pluck bright sustain damp human slide comp low mid midf top drive clean level pickup */
static const struct { const char *name; uint8_t v[BG_NSET]; } BUILTIN[BASSGUY_BUILTINS] = {
    { "Finger",  { 0, 41, 14, 31, 21, 30, 12,104,  0,127,  0, 31,  0,  0, 100, 61 } },
    { "Pick",    { 1, 25, 22, 29, 12, 25, 10, 70, 70, 76, 16, 24,  0,  0, 127, 30 } },
    { "Driven",  { 1, 47, 28, 31, 21, 25, 12,  0, 94, 30, 14, 17, 15,  0,  90, 62 } },
};

static float PER[128], INVP[128], LOSS[BG_TIMES], SLOSS[BG_TIMES], ODEC[BG_TIMES], GLD[BG_TIMES], LC[32], LD[32], EC[32], APC[NAPC + 1];
static float IB1[128], IB2[128], BETA[128], MIDF[32], TOPC[32];
static float DSA[128], DSD[128];
static float LSC, HPC, DLC, CLC, LCUT, PKF[128], CGT[65];
static int built;

/* an n-stage first-order allpass's phase delay at w (radians a sample) */
static double apdelay(double a, double w, int n)
{
    double pn = atan2(-sin(w), a + cos(w)), pd = atan2(-a * sin(w), 1.0 + a * cos(w));
    return -(pn - pd) * n / w;
}

static double etime(int v) { return 0.0005 * pow(2.0, v * 14.0 / 31.0); }
static double onepole(double f) { return 1.0 - exp(-2.0 * PI * f / RATE); }

static void build(void)
{
    int k;
    if (built)
        return;
    for (k = 0; k < 128; k++) {
        double f = 440.0 * pow(2.0, (k - 69) / 12.0), b = 0.06 + k * 0.36 / 127.0;
        PER[k] = (float)(RATE / f);
        INVP[k] = (float)(f / RATE);
        BETA[k] = (float)b;
        IB1[k] = (float)(1.0 / b);
        IB2[k] = (float)(1.0 / (1.0 - b));
        PKF[k] = (float)(0.04 + k * 0.26 / 127.0);                   /* the pickup: 4 .. 30 % of the string */
    }
    for (k = 0; k < BG_TIMES; k++) {
        double t = etime(k);
        LOSS[k] = (float)(-expm1(-6.907755278982137 / (t * RATE)));       /* 1 - the per-sample decay for -60 dB in t */
        SLOSS[k] = (float)(-expm1(-6.907755278982137 / (0.1 * pow(2.0, k * 8.0 / 31.0) * RATE)));   /* sustain: 0.1 .. 26 s */
        ODEC[k] = (float)exp(-6.907755278982137 / (t * RATE));
        GLD[k] = k == 0 ? 1.0f : (float)(1.0 - exp(-16.0 / (0.25 * t * RATE)));
    }
    for (k = 0; k < 32; k++) {
        double c = onepole(300.0 * pow(2.0, k * 5.7 / 31.0));      /* the loop lowpass: 300 Hz .. 16 kHz */
        LC[k] = (float)c;
        LD[k] = (float)((1.0 - c) / c);                            /* its delay at low frequencies, in samples */
        EC[k] = (float)onepole(150.0 * pow(2.0, k * 6.5 / 31.0));   /* the pluck's lowpass: 150 Hz .. 14 kHz */
        MIDF[k] = (float)(2.0 * sin(PI * 120.0 * pow(2.0, k * 4.0 / 31.0) / RATE));   /* 120 Hz .. 1.9 kHz */
        TOPC[k] = (float)onepole(250.0 * pow(2.0, k * 5.3 / 31.0));                     /* 250 Hz .. 10 kHz */
    }
    for (k = 0; k <= NAPC; k++) {                                  /* the allpass for a delay d = 0.5 .. 1.5 */
        double d = 0.5 + (double)k / NAPC;
        APC[k] = (float)((1.0 - d) / (1.0 + d));
    }
    LSC = (float)onepole(110.0);
    HPC = (float)onepole(70.0);
    DLC = (float)onepole(4000.0);
    CLC = (float)onepole(160.0);
    LCUT = (float)onepole(48.0);
    for (k = 0; k < 128; k++) {        /* the stiffness for note k: the 4th partial sharp by 0.29 % x (f0 / 33 Hz)^2
                                          (a wound string's stiffness grows as 1 / length^2), at most 3 %; found by
                                          bisection, as the four allpasses' coefficient, and their delay at DC */
        double f0 = 440.0 * pow(2.0, (k - 69) / 12.0), P = RATE / f0, want = 0.0029 * (f0 / 33.0);
        double lo = -0.97, hi = 0.0, a = 0.0, w = 2.0 * PI * 4.0 * f0 / RATE;
        int it;
        if (want > 0.008) want = 0.008;
        for (it = 0; it < 60; it++) {
            double d0, st;
            a = 0.5 * (lo + hi);
            d0 = apdelay(a, 1e-5, 4);
            st = (d0 - apdelay(a, w, 4)) / P;
            if (st > want || d0 > 0.5 * P) lo = a; else hi = a;
        }
        DSA[k] = (float)a;
        DSD[k] = (float)apdelay(a, 2.0 * PI * 1.5 * f0 / RATE, 4);   /* tuned between the 1st and 2nd partials, as
                                                                          a tuner hears a bass */
    }
    for (k = 0; k <= 64; k++) {                                    /* the compressor: 4:1 above 0.15, gain made up */
        double e = k / 32.0, o = e > 0.15 ? 0.15 * pow(e / 0.15, 0.25) : e, m = 0.4 / (0.15 * pow(0.4 / 0.15, 0.25));
        CGT[k] = (float)(k ? o / e * m : m);
    }
    built = 1;
}

/* ------------------------------------------------------------------ the kernel's read-only tables (bassguy_tables)
   and constants (bassguy_consts): what the SHARC kernel reads, from these same floats. Notes 23..96 only (the voice
   clamps to them), four words a note: period, 1 / period, the stiffness coefficient and its delay; the built-in
   patches one setting a word. */
#define BT_NOTE0 23
#define BT_NNOTE 74
enum { BT_BUILT = 0, BT_HDR = BT_BUILT + BASSGUY_BUILTINS * BG_NSET, BT_SMAX = BT_HDR + 4, BT_NOTE = BT_SMAX + BG_NSET,
       BT_PK = BT_NOTE + 4 * BT_NNOTE, BT_LOSS = BT_PK + 4 * 128, BT_SLOSS = BT_LOSS + BG_TIMES, BT_ODEC = BT_SLOSS + BG_TIMES,
       BT_GLD = BT_ODEC + BG_TIMES, BT_LC = BT_GLD + BG_TIMES, BT_LD = BT_LC + 32, BT_EC = BT_LD + 32, BT_MIDF = BT_EC + 32,
       BT_TOPC = BT_MIDF + 32, BT_APC = BT_TOPC + 32, BT_CGT = BT_APC + NAPC + 1, BT_VELB = BT_CGT + 65, BT_VELA = BT_VELB + 4,
       BT_WORDS = BT_VELA + 4 };
static uint32_t TAB[BT_WORDS];
static const int VELB[4] = { 0, -4, 3, 6 };            /* velocity's brightness steps */
static const float VELA[4] = { 0.8f, 0.55f, 0.95f, 1.1f };   /* and its pluck amplitude */
static float shape(float u);

static uint32_t fbits(float f) { uint32_t u; memcpy(&u, &f, sizeof u); return u; }

const uint32_t *bassguy_tables(uint32_t *nwords)
{
    int k, j;
    static const float HDR[4] = { 0.5f, -0.5f, 7.0f, 1.0f };
    build();
    for (k = 0; k < BASSGUY_BUILTINS; k++)
        for (j = 0; j < BG_NSET; j++)
            TAB[BT_BUILT + k * BG_NSET + j] = BUILTIN[k].v[j];
    for (k = 0; k < 4; k++) TAB[BT_HDR + k] = fbits(HDR[k]);
    for (k = 0; k < BG_NSET; k++) TAB[BT_SMAX + k] = SET_MAX[k];
    for (k = 0; k < BT_NNOTE; k++) {
        TAB[BT_NOTE + 4 * k] = fbits(PER[BT_NOTE0 + k]);
        TAB[BT_NOTE + 4 * k + 1] = fbits(INVP[BT_NOTE0 + k]);
        TAB[BT_NOTE + 4 * k + 2] = fbits(DSA[BT_NOTE0 + k]);
        TAB[BT_NOTE + 4 * k + 3] = fbits(DSD[BT_NOTE0 + k]);
    }
    for (k = 0; k < 128; k++) {
        TAB[BT_PK + 4 * k] = fbits(BETA[k]);
        TAB[BT_PK + 4 * k + 1] = fbits(IB1[k]);
        TAB[BT_PK + 4 * k + 2] = fbits(IB2[k]);
        TAB[BT_PK + 4 * k + 3] = fbits(PKF[k]);
    }
    for (k = 0; k < BG_TIMES; k++) {
        TAB[BT_LOSS + k] = fbits(LOSS[k]);
        TAB[BT_SLOSS + k] = fbits(SLOSS[k]);
        TAB[BT_ODEC + k] = fbits(ODEC[k]);
        TAB[BT_GLD + k] = fbits(GLD[k]);
    }
    for (k = 0; k < 32; k++) {
        TAB[BT_LC + k] = fbits(LC[k]);
        TAB[BT_LD + k] = fbits(LD[k]);
        TAB[BT_EC + k] = fbits(EC[k]);
        TAB[BT_MIDF + k] = fbits(MIDF[k]);
        TAB[BT_TOPC + k] = fbits(TOPC[k]);
    }
    for (k = 0; k <= NAPC; k++) TAB[BT_APC + k] = fbits(APC[k]);
    for (k = 0; k <= 64; k++) TAB[BT_CGT + k] = fbits(CGT[k]);
    for (k = 0; k < 4; k++) {
        TAB[BT_VELB + k] = (uint32_t)VELB[k];
        TAB[BT_VELA + k] = fbits(VELA[k]);
    }
    if (nwords) *nwords = BT_WORDS;
    return TAB;
}

/* the constants the kernel loads as immediates, in this order (bassguy_kernel.py names them) */
const float *bassguy_consts(uint32_t *n)
{
    static float K[29];
    build();
    K[0] = (float)(1.0 / 127.0);  K[1] = 0.00083f;   K[2] = (float)(16.0 * 5.5 / RATE);  K[3] = 0.011f;
    K[4] = 0.9885f;  K[5] = 1.0116f;  K[6] = 0.15f;   K[7] = 0.35f;    K[8] = 0.45f;    K[9] = 0.97f;
    K[10] = 0.96f;   K[11] = 0.9985f; K[12] = LCUT;   K[13] = 0.02f;   K[14] = 0.9997f; K[15] = 1.6f;
    K[16] = 0.6f;    K[17] = 0.1f;    K[18] = shape(0.1f);  K[19] = 0.12f;  K[20] = shape(0.12f);  K[21] = 0.7f;
    K[22] = 63.99f;  K[23] = 0.3f;   K[24] = HPC;     K[25] = DLC;     K[26] = CLC;     K[27] = LSC;     K[28] = 0.8f;
    if (n) *n = 29;
    return K;
}

int bassguy_set_max(int k) { return k >= 0 && k < BG_NSET ? SET_MAX[k] : 0; }
const uint8_t *bassguy_builtin(int p) { return BUILTIN[p < 0 ? 0 : p >= BASSGUY_BUILTINS ? BASSGUY_BUILTINS - 1 : p].v; }
const char *bassguy_builtin_name(int p) { return BUILTIN[p < 0 ? 0 : p >= BASSGUY_BUILTINS ? BASSGUY_BUILTINS - 1 : p].name; }
float bassguy_period(int n) { build(); return PER[n < 0 ? 0 : n > 127 ? 127 : n]; }

static int clampi(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }

/* ------------------------------------------------------------------ the slot (Synth Guy's, magic 7.0) */
static float bf(uint32_t u) { float f; memcpy(&f, &u, sizeof f); return f; }

static int32_t uvalue(uint32_t u)
{
    float x = bf(u);
    if (!(x >= 0.0f && x < 8.0f))
        return -1;
    return (int32_t)(x * 2097152.0f);
}

static uint32_t user_dir(const uint32_t *w, int p, int *index)
{
    float np;
    int32_t n, e;
    uint32_t len, first;
    if (!w || bf(w[0]) != 0.5f || bf(w[1]) != -0.5f || bf(w[2]) != 7.0f || bf(w[3]) != 1.0f)
        return 0;
    np = bf(w[4]) * 2.0f;
    if (!(np >= 1.0f && np <= 20.0f))
        return 0;
    n = (int32_t)np;
    if ((float)n != np)
        return 0;
    while (p >= n) p -= n;
    e = uvalue(w[BG_DIR + p]);
    if (e < 0)
        return 0;
    len = (uint32_t)e & 511u;
    first = (uint32_t)e >> 9;
    if (len < 4u || len > BASSGUY_MAX_LEN || (len & 3u) || first + len > (uint32_t)BG_MAX_STEPS)
        return 0;
    *index = p;
    return (uint32_t)e;
}

void bassguy_set_user_slot(void *state, const uint32_t *words) { ((BassGuyState *)state)->user = words; }

/* ------------------------------------------------------------------ the algorithm */
static void reset(void *st, float sr)
{
    BassGuyState *s = st;
    (void)sr;
    build();
    memset(s, 0, sizeof *s);
    s->rnd = BASSGUY_SEED;
    s->pend = 1;
    s->len = 16;
    s->gthr = BASSGUY_NONE;
    s->per = s->tper = PER[40];
    s->cg = 1.0f;
    s->odec = 1.0f;
}

static uint32_t rnd(BassGuyState *s)
{
    s->rnd ^= s->rnd << 13;
    s->rnd ^= s->rnd >> 17;
    s->rnd ^= s->rnd << 5;
    return s->rnd;
}

static float rnd1(BassGuyState *s)            /* -1 .. 1 */
{
    return (float)(rnd(s) >> 8) * 1.1920928955078125e-7f - 1.0f;
}

static float shape(float u)                    /* clamp to +-1, then 1.5 u - 0.5 u^3 */
{
    float a, b;
    if (u > 1.0f) u = 1.0f;
    if (u < -1.0f) u = -1.0f;
    a = u * u;
    a = a * u;
    a = a * 0.5f;
    b = u * 1.5f;
    return b - a;
}

/* the knobs and patch a note needs, kept from the control update */
typedef struct { int pv[BG_NSET]; int trans; float tone, pluck, human; } Ctl;

static int bright_of(const BassGuyState *s, const Ctl *c)
{
    int b = c->pv[BG_BRIGHT] + VELB[s->vel] + (int)((c->tone - 0.5f) * 20.0f);
    if (s->art == BG_ART_MUTE) b -= 8;
    if (s->art == BG_ART_GHOST) b -= 10;
    return clampi(b, 0, 31);
}

/* a pluck: the string takes the note's period and one period of the pluck's shape */
static void pluck(BassGuyState *s, const Ctl *c, float h)
{
    int n = clampi((int)s->note + c->trans - 10, 23, 96), b, pk;
    float amp = VELA[s->vel];
    b = bright_of(s, c) + (int)(h * 3.0f * rnd1(s));
    b = clampi(b, 0, 31);
    amp = amp * (1.0f + h * 0.15f * rnd1(s));
    if (s->art == BG_ART_GHOST) amp = amp * 0.35f;
    pk = clampi(c->pv[BG_PLUCK] + (int)((c->pluck - 0.5f) * 127.0f), 0, 127);
    s->tper = PER[n];
    s->per = s->tper * 0.9885f;                 /* a hard pluck starts ~20 cents sharp and settles */
    s->settle = 1;
    s->ex_amp = amp;
    s->ex_beta = BETA[pk];
    s->ex_ib1 = IB1[pk];
    s->ex_ib2 = IB2[pk];
    s->ex_pick = c->pv[BG_TECH] ? 0.45f : 0.0f;
    s->ex_click = c->pv[BG_TECH] ? amp * 0.25f : 0.0f;
    s->ex_c = EC[b];
    s->ex_f = (-0.5f * (1.0f - s->ex_pick) + (1.0f - s->ex_beta) * s->ex_pick) * amp;   /* the shape's own start:
                                                    the period joins without a step */
    s->xo = s->xo + s->lastout - (s->ex_f - s->line[(s->w - (uint32_t)(int)s->pk) & MASK]);     /* the old note's last output fades into the new one's start, outside
                                                  the loop, over a millisecond: no click */
    s->oenv = 1.0f;
    s->ex_u = 0.0f;
    s->ex_inv = INVP[n] * 1.0116f;
    s->exn = (uint32_t)s->per;
    s->lc = LC[b];
    s->sounding = 1;
    s->damped = s->art == BG_ART_GHOST;
    s->plucks++;
}

static void damp(BassGuyState *s)
{
    if (s->sounding && !s->damped) { s->damped = 1; s->releases++; }
}

static void fire(BassGuyState *s, uint32_t dir, const Ctl *c, float h)
{
    uint32_t v, note, first = dir >> 9, held = s->held;
    int32_t e;
    s->len = dir & 511u;
    while (s->step >= s->len) s->step -= s->len;
    e = uvalue(s->user[BG_STEPS + first + s->step]);
    v = e < 0 ? 0u : (uint32_t)e;
    note = v & BG_NOTE_MASK;
    s->fires++;
    s->last_value = v;
    s->held = 0;
    if (!held) s->sliding = 0;
    if (note == 0) {
        damp(s);
        s->gthr = BASSGUY_NONE;
        return;
    }
    s->note = note;
    s->vel = (v >> BG_VEL_SHIFT) & 3u;
    s->art = (v >> BG_ART_SHIFT) & 7u;
    if (held && s->sounding && !s->damped) {                  /* held from the step before: no new pluck */
        float tp = PER[clampi((int)note + c->trans - 10, 23, 96)];
        if (s->glidein) {
            s->sliding = 1;
            s->slides++;
        } else if (tp != s->tper) {
            s->per = tp;
            s->settle = 0;
            s->hammers++;
        }
        s->tper = tp;
    } else if (s->art == BG_ART_HAMMER && s->sounding && !s->damped) {   /* hammer-on / pull-off: no new pluck */
        s->tper = PER[clampi((int)note + c->trans - 10, 23, 96)];
        s->per = s->tper;
        s->hammers++;
    } else {
        uint32_t late = (uint32_t)(h * 12.0f);                /* humanise: up to 4 ms late */
        s->delay = late ? 1u + rnd(s) % (late + 1u) : 1u;     /* 1 = now */
    }
    s->glidein = s->art == BG_ART_SLIDE;
    if (s->glidein || (v & BG_TIE)) {
        s->held = 1;
        s->gthr = BASSGUY_NONE;
    } else {
        s->gthr = (((v >> BG_GATE_SHIFT) & 15u) + 1u) * BASSGUY_GATE_UNIT;
    }
}

static void control(BassGuyState *s, const FxParams *pr)
{
    const FxParamDesc *d = PARAMS;
    uint32_t inc16 = click_bpm100(fx_param_clamp(&d[BG_TIME], pr->value[BG_TIME])) * 64u;
    int pattern = (int)fx_param_clamp(&d[BG_PATTERN], pr->value[BG_PATTERN]);
    int patch = (int)fx_param_clamp(&d[BG_PATCH], pr->value[BG_PATCH]);
    float kdrv = fx_param_clamp(&d[BG_DRIVEK], pr->value[BG_DRIVEK]);
    float khum = fx_param_clamp(&d[BG_HUMANK], pr->value[BG_HUMANK]);
    int index = 0, k, top, b, n0, ai;
    uint32_t dir = user_dir(s->user, pattern, &index);
    float t, h, pe, dm, af;
    Ctl c;

    s->ok = dir != 0;
    if (!s->ok)
        return;
    for (k = 0; k < BG_NSET; k++) {
        int v = patch ? BUILTIN[patch - 1].v[k] : (int)uvalue(s->user[BG_PATCH0 + index * BG_NSET + k]);
        c.pv[k] = clampi(v, 0, SET_MAX[k]);
    }
    c.trans = (int)fx_param_clamp(&d[BG_TRANSPOSE], pr->value[BG_TRANSPOSE]);
    c.tone = fx_param_clamp(&d[BG_TONE], pr->value[BG_TONE]);
    c.pluck = fx_param_clamp(&d[BG_PLUCKK], pr->value[BG_PLUCKK]);
    h = (float)c.pv[BG_HUMAN] * (float)(1.0 / 127.0) * khum * 2.0f;
    if (h > 1.0f) h = 1.0f;

    /* the clock */
    if (s->pend) {
        s->pend = 0;
        fire(s, dir, &c, h);
    }
    if (s->delay && --s->delay == 0)
        pluck(s, &c, h);
    if (s->acc >= s->gthr) {
        damp(s);
        s->gthr = BASSGUY_NONE;
    }
    s->acc += inc16;
    if (s->acc >= BASSGUY_PERIOD) {
        s->acc -= BASSGUY_PERIOD;
        s->step = s->step + 1;
        if (s->step >= s->len) s->step = 0;
        s->pend = 1;
    }

    /* the string: its length (slide, vibrato), loop lowpass and gain */
    if (s->settle && !s->sliding) {                            /* the settle: a time constant of ~0.4 s */
        t = s->tper - s->per;
        s->per = s->per + t * 0.00083f;
    }
    if (s->sliding) {
        t = s->tper - s->per;
        t = t * GLD[c.pv[BG_SLIDE]];
        s->per = s->per + t;
    }
    pe = s->per;
    if (s->art == BG_ART_VIBRATO && s->sounding && !s->damped) {
        s->vph = s->vph + (float)(16.0 * 5.5 / RATE);
        if (s->vph >= 1.0f) s->vph = s->vph - 1.0f;
        t = s->vph - 0.5f;
        t = fabsf(t) * 4.0f - 1.0f;
        pe = pe * (1.0f + 0.011f * t);                          /* +-19 cents */
    }
    b = bright_of(s, &c);
    if (s->damped) b = clampi(b - 8, 0, 31);
    s->lc = LC[b];
    if (s->damped)
        dm = s->art == BG_ART_GHOST ? LOSS[12] : LOSS[c.pv[BG_DAMP]];
    else
        dm = s->art == BG_ART_MUTE ? LOSS[20] : SLOSS[c.pv[BG_SUSTAIN]];
    t = pe * dm;                                                /* the loss a pass: e^-t ~ (1 - t/4)^4 */
    t = t * 0.25f;
    t = t < 1.0f ? 1.0f - t : 0.0f;
    t = t * t;
    s->tgp = t * t;
    s->gp = s->gp + (s->tgp - s->gp) * 0.25f;                  /* no step in the loop gain */
    s->odec = s->damped ? ODEC[s->art == BG_ART_GHOST ? 12 : c.pv[BG_DAMP] + 3 > 31 ? 31 : c.pv[BG_DAMP] + 3] : 1.0f;
    { int nn = clampi((int)s->note + c.trans - 10, 23, 96);
      s->ds = DSA[nn];
      pe = pe - LD[b] - DSD[nn]; }
    n0 = (int)(pe - 0.5f);
    t = pe - (float)n0;                                         /* 0.5 .. 1.5 */
    af = (t - 0.5f) * (float)NAPC;
    ai = clampi((int)af, 0, NAPC - 1);
    af = af - (float)ai;
    s->a = APC[ai] + (APC[ai + 1] - APC[ai]) * af;
    s->n0 = (uint32_t)n0;
    s->pk = s->per * PKF[c.pv[BG_PICKUP]];

    /* the amp */
    s->ca = (float)c.pv[BG_COMP] * (float)(1.0 / 127.0);
    s->lsg = (float)(c.pv[BG_LOW] - 64) * (float)(1.0 / 64.0);
    s->lsc = LSC;
    s->mgain = (float)(c.pv[BG_MID] - 64) * (float)(1.5 / 64.0);
    s->mf = MIDF[c.pv[BG_MIDF]];
    top = clampi(c.pv[BG_TOP] + (int)((c.tone - 0.5f) * 16.0f), 0, 31);
    s->tc = TOPC[top];
    t = (float)c.pv[BG_DRIVE] * (float)(1.0 / 127.0) + (kdrv - 0.5f) * 2.0f;
    if (t < 0.0f) t = 0.0f;
    if (t > 1.0f) t = 1.0f;
    s->dmix = t > 0.1f ? 1.0f : t * 10.0f;
    s->dgain = 1.0f + 30.0f * t;
    s->cmix = (float)c.pv[BG_CLEAN] * (float)(1.0 / 127.0);
    s->hpc = HPC;
    s->dlc = DLC;
    s->clc = CLC;
    s->gain = (float)c.pv[BG_PLEVEL] * (float)(1.0 / 127.0);
    /* the compressor (feed-forward): the gain for the envelope, by the amount, glided */
    t = s->cenv * 32.0f;
    if (t > 63.99f) t = 63.99f;
    ai = (int)t;
    t = t - (float)ai;
    t = CGT[ai] + (CGT[ai + 1] - CGT[ai]) * t;
    t = 1.0f + (t - 1.0f) * s->ca;
    s->cg = s->cg + (t - s->cg) * 0.3f;
}

static void process(void *st, const FxParams *pr, const float *in, float *out, size_t n)
{
    BassGuyState *s = st;
    float level = fx_param_clamp(&PARAMS[BG_LEVEL], pr->value[BG_LEVEL]);
    size_t i;

    for (i = 0; i < n; i++) {
        float x = in[i], v, y, t, u, hi, cl, dr, e;
        int k;
        if (s->sub == 0)
            control(s, pr);
        s->sub = (s->sub + 1u) & 15u;
        s->sample++;
        if (!s->ok) {
            out[i] = x;
            continue;
        }
        if (!isfinite(x)) x = 0.0f;
        /* the string */
        v = s->line[(s->w - s->n0) & MASK];
        t = s->a * v;
        t = t + s->apx;
        u = s->a * s->apy;
        y = t - u;
        s->apx = v;
        s->apy = y;
        t = y - s->lf;
        t = t * s->lc;
        s->lf = s->lf + t;
        y = s->lf * s->gp;
        for (k = 0; k < 4; k++) {                           /* the stiffness */
            t = s->ds * y;
            t = t + s->dx[k];
            u = s->ds * s->dy[k];
            s->dx[k] = y;
            y = t - u;
            s->dy[k] = y;
        }
        if (s->exn) {                                       /* the pluck replaces the string over one period */
            float u0 = s->ex_u, tri, pul;
            tri = u0 < s->ex_beta ? u0 * s->ex_ib1 : (1.0f - u0) * s->ex_ib2;
            pul = u0 < s->ex_beta ? 1.0f - s->ex_beta : -s->ex_beta;
            t = (tri - 0.5f) * (1.0f - s->ex_pick) + pul * s->ex_pick;
            t = t * s->ex_amp;
            t = t + s->ex_click * rnd1(s);
            s->ex_click = s->ex_click * 0.97f;
            u = t - s->ex_f;
            s->ex_f = s->ex_f + u * s->ex_c;
            y = s->ex_f;
            s->ex_u = s->ex_u + s->ex_inv;
            s->exn--;
        }
        s->line[s->w] = y;
        /* the pickup: the string here minus the string a pickup's distance along */
        y = y - s->line[(s->w - (uint32_t)(int)s->pk) & MASK];
        s->w = (s->w + 1u) & MASK;
        s->oenv = s->oenv * s->odec;
        y = y * s->oenv;
        y = y + s->xo;
        s->xo = s->xo * 0.96f;
        s->lastout = y;
        /* the amp: DC block, compressor */
        t = y - s->dc_x;
        s->dc_x = y;
        y = t + 0.9985f * s->dc_y;
        s->dc_y = y;
        s->hp2 = s->hp2 + (y - s->hp2) * LCUT;        /* the low cut: two poles at 48 Hz (a cab's) */
        y = y - s->hp2;
        s->hp3 = s->hp3 + (y - s->hp3) * LCUT;
        y = y - s->hp3;
        e = fabsf(y);
        if (e > s->cenv) s->cenv = s->cenv + (e - s->cenv) * 0.02f;    /* attack ~1 ms, release ~70 ms */
        else s->cenv = s->cenv * 0.9997f;
        y = y * s->cg;
        y = y * 1.6f;
        /* clean: a gentle asymmetric soft clip */
        cl = shape(y * 0.6f + 0.1f) - shape(0.1f);
        cl = cl * 1.6f;
        /* drive (a TS50B-style preamp): a light low cut, low-passed first (less to alias), gain, a soft asymmetric
           clip, low-passed again; the clean lows kept under it */
        s->hp = s->hp + (y - s->hp) * s->hpc;
        dr = y - s->hp;
        s->dpre = s->dpre + (dr - s->dpre) * s->dlc;
        dr = s->dpre * s->dgain;
        dr = shape(dr * 0.8f + 0.12f) - shape(0.12f);
        s->dlp = s->dlp + (dr - s->dlp) * s->dlc;
        s->cl = s->cl + (y - s->cl) * s->clc;
        dr = s->dlp * 0.7f + s->cl * s->cmix;
        y = cl + (dr - cl) * s->dmix;
        /* the tone stack, after the preamp as on an amp: low shelf, mid band, top */
        s->lsy = s->lsy + (y - s->lsy) * s->lsc;
        y = y + s->lsy * s->lsg;
        s->mlow = s->mlow + s->mf * s->mband;
        hi = y - s->mlow - s->mband;
        s->mband = s->mband + s->mf * hi;
        y = y + s->mgain * s->mband;
        s->t1 = s->t1 + (y - s->t1) * s->tc;
        s->t2 = s->t2 + (s->t1 - s->t2) * s->tc;
        s->t3 = s->t3 + (s->t2 - s->t3) * s->tc;      /* top: three poles */
        y = s->t3;
        y = y * s->gain * level;
        out[i] = x + y;
    }
}

const FxAlgorithm fx_bassguy = {
    "bassguy", "Bass Guy", sizeof(BassGuyState), PARAMS, BG_NPARAMS, reset, process,
};
