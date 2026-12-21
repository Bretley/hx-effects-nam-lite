/* synthguy.c - Synth Guy, the reference (synthguy.h has the design). */
#include "synthguy.h"
#include "../metronome/metronome.h"            /* click_bpm100: Click's tempo, to the bit */

#include <math.h>
#include <string.h>

#define PI 3.14159265358979323846
#define RATE 48000.0

static const FxParamDesc PARAMS[SG_NPARAMS] = {
    { "time",      "Time",      FX_CONTINUOUS, 0.1f, 4.0f,  0.5f, "s (one beat)", "next block (BPM rounded to 0.01)" },
    { "pattern",   "Pattern",   FX_INTEGER,    0.0f, 19.0f, 0.0f, "", "next step" },
    { "cutoff",    "Cutoff",    FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "0.5 = the patch's; +-54 semitones", "next block" },
    { "reso",      "Reso",      FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "0.5 = the patch's", "next block" },
    { "decay",     "Decay",     FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "0.5 = the patch's; +-16 time steps", "next block" },
    { "glide",     "Glide",     FX_CONTINUOUS, 0.0f, 1.0f,  0.0f, "0 = the patch's", "next block" },
    { "transpose", "Transpose", FX_INTEGER,    0.0f, 20.0f, 10.0f, "semitones - 10 (a list of 21: the most a stock list has)", "next block" },
    { "level",     "Level",     FX_CONTINUOUS, 0.0f, 1.0f,  0.5f, "x (shown as %)", "next block" },
    { "patch",     "Patch",     FX_INTEGER,    0.0f, 11.0f, 0.0f, "0 = the pattern's, 1..11 built-in", "next block" },
};

/* ------------------------------------------------------------------ patches */
static const uint8_t SET_MAX[SG_NSET] = {
    3, 4, 48, 100, 127, 1, 127, 127, 127, 127, 127, 127,
    127, 31, 31, 31, 31, 127, 31, 31, 127, 8, 127, 3, 127, 127,
};

/* w1 w2 crs fine pw sync sub noise mix cut res drv env fatt fdec aatt adec sus rel gld acc lfo dep tgt fuzz lev */
static const struct { const char *name; uint8_t v[SG_NSET]; } BUILTIN[SYNTHGUY_BUILTINS] = {
    { "Fat Lead",   { 0, 0, 24, 58,   0, 0,  60, 0,  64,  70,  50,  90,  90,  4, 20,  4, 18, 110, 14, 12,  40, 4,   0, 0,   0,  90 } },
    { "Big Bass",   { 0, 1, 12, 50,   0, 0,  40, 0,  50,  40,  20,  70, 100,  0, 15,  0, 16,  90, 10,  0,  50, 4,   0, 0,   0, 100 } },
    { "Acid",       { 0, 4, 24, 50,   0, 0,   0, 0,   0,  35, 105,  80, 105,  0, 15,  0, 20, 100,  8, 10, 100, 4,   0, 0,   0,  90 } },
    { "Berlin",     { 0, 0, 24, 54,   0, 0,   0, 0,  40,  45,  70,  60, 100,  0, 13,  0, 14,  40, 12,  0,  30, 4,   0, 0,   0,  95 } },
    { "Sync Lead",  { 0, 0, 36, 50,   0, 1,   0, 0, 100,  90,  30,  80,  80,  0, 20,  2, 20, 100, 14,  8,  30, 2,  90, 3,   0,  80 } },
    { "Brass",      { 0, 0, 24, 56,   0, 0,   0, 0,  64,  40,  25,  70,  90, 16, 22, 10, 20, 100, 16,  0,  30, 4,   0, 0,   0,  90 } },
    { "Pluck",      { 2, 0, 36, 50,  40, 0,   0, 0,  30,  50,  70,  60, 110,  0, 11,  0, 13,   0, 10,  0,  40, 4,   0, 0,   0, 100 } },
    { "Reese",      { 0, 0, 24, 62,   0, 0,  60, 0,  64,  55,  20,  90,  64,  0, 20,  2, 20, 120, 14,  6,  30, 4,   0, 0,   0,  95 } },
    { "Wobble",     { 0, 1, 12, 50,   0, 0,  80, 0,  50,  30,  80, 100,  64,  0, 20,  1, 20, 120, 12,  0,  30, 5, 110, 0,   0,  95 } },
    { "Chip",       { 2, 4, 24, 50, 106, 0,   0, 0,   0, 127,   0,  30,  64,  0, 18,  0, 18, 110,  6,  0,  20, 4,   0, 0,   0,  70 } },
    { "Doom Synth", { 0, 1, 12, 52,   0, 0, 100, 0,  60,  35,  30, 110,  70,  0, 22,  1, 22, 120, 14,  0,  30, 4,   0, 0, 110,  80 } },
};

/* the LFO's cycles a sixteenth: 4 bars, 2 bars, a bar, 1/2, 1/4, 1/8, 1/8 triplet, 1/16, 1/16 triplet */
static const double LFO_CPS[SG_LFORATES] = { 1.0 / 64, 1.0 / 32, 1.0 / 16, 1.0 / 8, 1.0 / 4, 1.0 / 2, 3.0 / 4, 1.0, 3.0 / 2 };

/* the tables (synthguy_tables): built-in patches packed (BPACK words each), then the rest */
#define BPACK ((SG_NSET + 3) / 4)
enum { T_BUILT = 0, T_SEMI = T_BUILT + SYNTHGUY_BUILTINS * BPACK, T_RAT = T_SEMI + 12, T_HDR = T_RAT + 49, T_CUTG = T_HDR + 4,
       T_ATT = T_CUTG + SG_NCUT, T_DEC = T_ATT + SG_TIMES, T_GLD = T_DEC + SG_TIMES, T_CPS = T_GLD + SG_TIMES,
       T_SBM = T_CPS + SG_LFORATES, T_WORDS = T_SBM + 3 * SG_NSET };
static uint32_t TAB[T_WORDS];
static float SEMI[12], R12[12], CUTG[SG_NCUT], ATT[SG_TIMES], DEC[SG_TIMES], GLD[SG_TIMES], CPS[SG_LFORATES];
static int built;

const float synthguy_k127 = (float)(1.0 / 127.0);
const float synthguy_kinvp = (float)(1.0 / 288000000.0);
const float synthguy_kcut = (float)(108.0 / 127.0);          /* cutoff setting -> semitones above C1 */
const float synthguy_kcent = (float)(0.000577622650466621);   /* ln 2 / 1200: a cent, near enough (0.4 cent at 50) */
const float synthguy_kres = (float)(4.0 / 127.0);
const float synthguy_kdrv = (float)(3.75 / 127.0);
const float synthguy_kpw = (float)(0.45 / 127.0);
const float synthguy_kacc = (float)(24.0 / 127.0);            /* accent: up to 24 semitones of cutoff */
const float synthguy_kaccl = (float)(0.5 / 127.0);            /* and up to x 1.5 the level */
const float synthguy_kvib = 0.06f;
const float synthguy_kfuz = (float)(30.0 / 127.0);
const float synthguy_off = 1e-6f;

static uint32_t fbits(float f)
{
    uint32_t u;
    memcpy(&u, &f, sizeof u);
    return u;
}

static double etime(int v)                     /* an envelope setting's time: 0.5 ms .. 8.2 s, exponentially */
{
    return 0.0005 * pow(2.0, v * 14.0 / 31.0);
}

static void build(void)
{
    int k, p;
    if (built)
        return;
    for (p = 0; p < SYNTHGUY_BUILTINS; p++)
        for (k = 0; k < SG_NSET; k++)
            TAB[T_BUILT + p * BPACK + k / 4] |= (uint32_t)BUILTIN[p].v[k] << (8 * (k % 4));
    for (k = 0; k < 12; k++) {
        SEMI[k] = (float)(440.0 * pow(2.0, (k - 69) / 12.0) / RATE);
        R12[k] = (float)pow(2.0, k / 12.0);
    }
    for (k = 0; k < SG_NCUT; k++) {           /* 1 - e^-w, w = 2 pi f / 48,000, f every 2 semitones from C1 */
        double f = 440.0 * pow(2.0, (24 + 2 * k - 69) / 12.0);
        CUTG[k] = (float)(1.0 - exp(-2.0 * PI * f / RATE));
    }
    for (k = 0; k < SG_TIMES; k++) {
        double t = etime(k);
        ATT[k] = (float)(1.0 / (t * RATE));                   /* attack: 0 -> 1 in t */
        DEC[k] = (float)exp(-6.907755278982137 / (t * RATE));  /* decay and release: -60 dB in t */
        GLD[k] = k == 0 ? 1.0f : (float)(1.0 - exp(-16.0 / (0.25 * t * RATE)));   /* glide, a block: time constant t / 4 */
    }
    for (k = 0; k < SG_LFORATES; k++)
        CPS[k] = (float)LFO_CPS[k];
    for (k = 0; k < 12; k++) TAB[T_SEMI + k] = fbits(SEMI[k]);
    for (k = 0; k <= 48; k++) {                /* osc 2's coarse interval, as the control update makes it */
        uint32_t q = ((uint32_t)k * 2731u) >> 15;
        float r = R12[k - 12 * (int)q] * (float)(1u << q);
        r = r * 0.25f;
        TAB[T_RAT + k] = fbits(r);
    }
    TAB[T_HDR] = fbits(0.5f); TAB[T_HDR + 1] = fbits(-0.5f); TAB[T_HDR + 2] = fbits(6.0f); TAB[T_HDR + 3] = fbits(1.0f);
    for (k = 0; k < SG_NCUT; k++) TAB[T_CUTG + k] = fbits(CUTG[k]);
    for (k = 0; k < SG_TIMES; k++) { TAB[T_ATT + k] = fbits(ATT[k]); TAB[T_DEC + k] = fbits(DEC[k]); TAB[T_GLD + k] = fbits(GLD[k]); }
    for (k = 0; k < SG_LFORATES; k++) TAB[T_CPS + k] = fbits(CPS[k]);
    /* per setting, as the kernel reads them in turn: its maximum, then the bias and scale that make the float the
       control update uses, (value + bias) x scale: the same float as the reference's (float)value x k (or
       (float)(value - 64), (float)(value - 50) x kcent) */
    for (k = 0; k < SG_NSET; k++) {
        float scale = 1.0f, bias = 0.0f;
        switch (k) {
        case SG_PW: scale = synthguy_kpw; break;
        case SG_SUB: case SG_NOISE: case SG_MIX: case SG_ASUS: case SG_LFODEPTH: case SG_PLEVEL: scale = synthguy_k127; break;
        case SG_CUT: scale = synthguy_kcut; break;
        case SG_RES: scale = synthguy_kres; break;
        case SG_DRIVE: scale = synthguy_kdrv; break;
        case SG_ENVAMT: bias = -64.0f; break;
        case SG_ACCENT: scale = synthguy_kacc; break;
        case SG_FUZZ: scale = synthguy_kfuz; break;
        case SG_FINE: bias = -50.0f; scale = synthguy_kcent; break;
        default: break;
        }
        TAB[T_SBM + 3 * k] = SET_MAX[k];
        TAB[T_SBM + 3 * k + 1] = fbits(bias);
        TAB[T_SBM + 3 * k + 2] = fbits(scale);
    }
    built = 1;
}

const uint32_t *synthguy_tables(uint32_t *nwords) { build(); if (nwords) *nwords = T_WORDS; return TAB; }
int synthguy_set_max(int k) { return k >= 0 && k < SG_NSET ? SET_MAX[k] : 0; }
const uint8_t *synthguy_builtin(int p) { return BUILTIN[p < 0 ? 0 : p >= SYNTHGUY_BUILTINS ? SYNTHGUY_BUILTINS - 1 : p].v; }
const char *synthguy_builtin_name(int p) { return BUILTIN[p < 0 ? 0 : p >= SYNTHGUY_BUILTINS ? SYNTHGUY_BUILTINS - 1 : p].name; }

/* note n (0..127): SEMI[n mod 12] x 2^(n / 12), n / 12 as the kernel takes it (n x 2731 >> 15, exact below 300) */
float synthguy_inc(int n)
{
    uint32_t q = ((uint32_t)n * 2731u) >> 15;
    build();
    return SEMI[n - 12 * (int)q] * (float)(1u << q);
}

static int clampi(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }

/* ------------------------------------------------------------------ the slot */
static float bf(uint32_t u)
{
    float f;
    memcpy(&f, &u, sizeof f);
    return f;
}

/* a sample's value: v x 2^-21 back to v, or -1 if it is not 0 <= x < 8 */
static int32_t uvalue(uint32_t u)
{
    float x = bf(u);
    if (!(x >= 0.0f && x < 8.0f))
        return -1;
    return (int32_t)(x * 2097152.0f);
}

/* the pattern (mod their number) for Pattern p: its directory value (0: the slot plays nothing) and its index */
static uint32_t user_dir(const uint32_t *w, int p, int *index)
{
    float np;
    int32_t n, e;
    uint32_t len, first;
    if (!w || bf(w[0]) != 0.5f || bf(w[1]) != -0.5f || bf(w[2]) != 6.0f || bf(w[3]) != 1.0f)
        return 0;
    np = bf(w[4]) * 2.0f;
    if (!(np >= 1.0f && np <= 20.0f))
        return 0;
    n = (int32_t)np;
    if ((float)n != np)
        return 0;
    while (p >= n) p -= n;
    e = uvalue(w[SG_DIR + p]);
    if (e < 0)
        return 0;
    len = (uint32_t)e & 511u;
    first = (uint32_t)e >> 9;
    if (len < 4u || len > SYNTHGUY_MAX_LEN || (len & 3u) || first + len > (uint32_t)SG_MAX_STEPS)
        return 0;
    *index = p;
    return (uint32_t)e;
}

void synthguy_set_user_slot(void *state, const uint32_t *words)
{
    ((SynthGuyState *)state)->user = words;
}

/* ------------------------------------------------------------------ the algorithm */
static void reset(void *st, float sr)
{
    SynthGuyState *s = st;
    (void)sr;
    build();
    memset(s, 0, sizeof *s);
    s->rnd = SYNTHGUY_SEED;
    s->pend = 1;                                   /* step 0 on the first block */
    s->len = 16;
    s->gthr = SYNTHGUY_NONE;
}

static float wave(uint32_t w, float p, float pw)
{
    float t;
    switch (w) {
    case 0: t = p + p; return t - 1.0f;                        /* saw */
    case 1: return p < 0.5f ? 1.0f : -1.0f;                    /* square */
    case 2: return p < pw ? 1.0f : -1.0f;                      /* pulse */
    case 3: t = p - 0.5f; t = fabsf(t); t = t * 4.0f; return 1.0f - t;   /* triangle */
    default: return 0.0f;                                      /* off */
    }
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

/* the step falls: its sample, then the note it starts, slides to or ends */
static void fire(SynthGuyState *s, uint32_t dir)
{
    uint32_t v, note, first = dir >> 9;
    int32_t e;
    s->len = dir & 511u;
    while (s->step >= s->len) s->step -= s->len;
    e = uvalue(s->user[SG_STEPS + first + s->step]);
    v = e < 0 ? 0u : (uint32_t)e;
    note = v & SG_NOTE_MASK;
    s->fires++;
    s->last_step = s->step;
    s->last_value = v;
    if (note == 0) {                                           /* a rest */
        if (s->stage == 1 || s->stage == 2) { s->stage = 3; s->releases++; }
        s->tied = 0;
        s->gthr = SYNTHGUY_NONE;
        return;
    }
    if (s->tied && (s->stage == 1 || s->stage == 2)) {         /* tied from the step before: slide to it */
        s->glide = 1;
        s->slides++;
    } else {                                                   /* a new note: the envelopes start from where they are */
        s->glide = 0;
        s->jump = 1;
        s->stage = 1;
        s->fstage = 1;
        s->notes++;
    }
    s->note = note;
    s->accent = (v & SG_ACC) ? 1u : 0u;
    s->gthr = (v & SG_TIE) ? SYNTHGUY_NONE : (((v >> SG_GATE_SHIFT) & 15u) + 1u) * SYNTHGUY_GATE_UNIT;
    s->tied = (v & SG_TIE) ? 1u : 0u;
}

/* once every 16 samples: the slot, the clock, the patch and this block's coefficients */
static void control(SynthGuyState *s, const FxParams *pr)
{
    const FxParamDesc *d = PARAMS;
    uint32_t inc16 = click_bpm100(fx_param_clamp(&d[SG_TIME], pr->value[SG_TIME])) * 64u;
    int pattern = (int)fx_param_clamp(&d[SG_PATTERN], pr->value[SG_PATTERN]);
    float kcut = fx_param_clamp(&d[SG_CUTOFF], pr->value[SG_CUTOFF]);
    float kres = fx_param_clamp(&d[SG_RESO], pr->value[SG_RESO]);
    float kdec = fx_param_clamp(&d[SG_DECAY], pr->value[SG_DECAY]);
    float kgld = fx_param_clamp(&d[SG_GLIDE], pr->value[SG_GLIDE]);
    int trans = (int)fx_param_clamp(&d[SG_TRANSPOSE], pr->value[SG_TRANSPOSE]);
    int patch = (int)fx_param_clamp(&d[SG_PATCH], pr->value[SG_PATCH]);
    int index = 0, k, pv[SG_NSET], n1, dk, gi, q, r;
    uint32_t dir = user_dir(s->user, pattern, &index);
    float t, a, lfo, ld, ratio, c, idx, fr, dd;

    s->ok = dir != 0;
    if (!s->ok)
        return;
    /* the patch: the pattern's own, or a built-in one */
    for (k = 0; k < SG_NSET; k++) {
        int v = patch ? BUILTIN[patch - 1].v[k] : (int)uvalue(s->user[SG_PATCH0 + index * SG_NSET + k]);
        pv[k] = clampi(v, 0, SET_MAX[k]);
    }
    /* the clock: the step due, a release due, then 16 samples on */
    if (s->pend) {
        s->pend = 0;
        fire(s, dir);
    }
    if ((s->stage == 1 || s->stage == 2) && s->acc >= s->gthr) {
        s->stage = 3;
        s->gthr = SYNTHGUY_NONE;
        s->releases++;
    }
    s->acc += inc16;
    if (s->acc >= SYNTHGUY_PERIOD) {
        s->acc -= SYNTHGUY_PERIOD;
        s->step = s->step + 1;
        if (s->step >= s->len) s->step = 0;
        s->pend = 1;
    }
    /* the knobs' offsets */
    t = kdec - 0.5f;
    t = t * 32.0f;
    dk = (int)t;
    gi = kgld > 0.0f ? (int)(kgld * 31.0f) : pv[SG_GLIDET];
    /* the filter envelope, a block */
    if (s->fstage == 1) {
        t = ATT[pv[SG_FATT]] * 16.0f;
        s->fenv = s->fenv + t;
        if (s->fenv >= 1.0f) { s->fenv = 1.0f; s->fstage = 2; }
    } else if (s->fstage == 2) {
        dd = DEC[clampi(pv[SG_FDEC] + dk, 0, SG_TIMES - 1)];
        dd = dd * dd;
        dd = dd * dd;
        dd = dd * dd;
        dd = dd * dd;
        s->fenv = s->fenv * dd;
    }
    /* the pitch: a new note jumps, a tied one glides */
    n1 = clampi((int)s->note + trans - 10, 0, 127);
    t = synthguy_inc(n1);
    if (s->jump || !s->glide) {
        s->cur = t;
        s->jump = 0;
    } else {
        t = t - s->cur;
        t = t * GLD[gi];
        s->cur = s->cur + t;
    }
    /* the LFO: a triangle locked to the clock */
    t = (float)(int32_t)s->acc * synthguy_kinvp;
    t = (float)(int32_t)s->step + t;
    t = t * CPS[pv[SG_LFORATE]];
    t = t - (float)(int32_t)t;
    t = t - 0.5f;
    t = fabsf(t);
    t = t * 4.0f;
    lfo = 1.0f - t;
    ld = (float)pv[SG_LFODEPTH] * synthguy_k127;
    ld = ld * lfo;
    /* the oscillators */
    s->inc1 = s->cur;
    if (pv[SG_LFOTARGET] == 1) {
        t = ld * synthguy_kvib;
        t = t + 1.0f;
        s->inc1 = s->inc1 * t;
    }
    q = (int)(((uint32_t)pv[SG_COARSE] * 2731u) >> 15);
    r = pv[SG_COARSE] - 12 * q;
    ratio = R12[r] * (float)(1u << q);
    ratio = ratio * 0.25f;
    t = (float)(pv[SG_FINE] - 50) * synthguy_kcent;
    t = t + 1.0f;
    ratio = ratio * t;
    if (pv[SG_LFOTARGET] == 3) {
        t = lfo + 1.0f;
        t = t * (float)pv[SG_LFODEPTH];
        t = t * synthguy_k127;
        t = t + 1.0f;
        ratio = ratio * t;
    }
    s->inc2 = s->inc1 * ratio;
    if (s->inc2 > 0.5f) s->inc2 = 0.5f;
    s->incs = s->inc1 * 0.5f;
    t = (float)pv[SG_PW] * synthguy_kpw;
    s->pw = 0.5f - t;
    if (pv[SG_LFOTARGET] == 2) {
        t = ld * 0.4f;
        s->pw = s->pw + t;
    }
    if (s->pw < 0.05f) s->pw = 0.05f;
    if (s->pw > 0.95f) s->pw = 0.95f;
    s->w1 = (uint32_t)pv[SG_WAVE1];
    s->w2 = (uint32_t)pv[SG_WAVE2];
    s->sync = (uint32_t)pv[SG_SYNC];
    /* the mixer */
    s->m2 = (float)pv[SG_MIX] * synthguy_k127;
    s->m1 = 1.0f - s->m2;
    s->msub = (float)pv[SG_SUB] * synthguy_k127;
    s->mnoise = (float)pv[SG_NOISE] * synthguy_k127;
    /* the filter */
    t = (float)pv[SG_DRIVE] * synthguy_kdrv;
    s->drive = 0.25f + t;
    a = (float)pv[SG_RES] * synthguy_kres;
    t = kres - 0.5f;
    t = t * 4.0f;
    a = a + t;
    if (a < 0.0f) a = 0.0f;
    if (a > 4.0f) a = 4.0f;
    s->k = a;
    c = (float)pv[SG_CUT] * synthguy_kcut;
    t = kcut - 0.5f;
    t = t * 108.0f;
    c = c + t;
    t = (float)(pv[SG_ENVAMT] - 64) * s->fenv;
    c = c + t;
    if (s->accent) {
        t = (float)pv[SG_ACCENT] * synthguy_kacc;
        c = c + t;
    }
    if (pv[SG_LFOTARGET] == 0) {
        t = ld * 48.0f;
        c = c + t;
    }
    if (c < 0.0f) c = 0.0f;
    if (c > 108.0f) c = 108.0f;
    idx = c * 0.5f;
    k = (int)idx;
    fr = idx - (float)k;
    t = CUTG[k + 1] - CUTG[k];
    t = t * fr;
    s->g = CUTG[k] + t;
    /* the amp envelope, the level */
    s->aa = ATT[pv[SG_AATT]];
    s->ad = DEC[clampi(pv[SG_ADEC] + dk, 0, SG_TIMES - 1)];
    s->sus = (float)pv[SG_ASUS] * synthguy_k127;
    s->ar = DEC[clampi(pv[SG_AREL] + dk, 0, SG_TIMES - 1)];
    s->gain = (float)pv[SG_PLEVEL] * synthguy_k127;
    if (s->accent) {
        t = (float)pv[SG_ACCENT] * synthguy_kaccl;
        t = t + 1.0f;
        s->gain = s->gain * t;
    }
    s->fuzz = (uint32_t)pv[SG_FUZZ];
    t = (float)pv[SG_FUZZ] * synthguy_kfuz;
    s->fgain = 1.0f + t;
}

static void process(void *st, const FxParams *pr, const float *in, float *out, size_t n)
{
    SynthGuyState *s = st;
    float level = fx_param_clamp(&PARAMS[SG_LEVEL], pr->value[SG_LEVEL]);
    size_t i;

    for (i = 0; i < n; i++) {
        float x = in[i], y, t, u, o1, o2, sb, z;
        uint32_t wrap = 0;
        if (s->sub == 0)
            control(s, pr);
        s->sub = (s->sub + 1u) & 15u;
        s->sample++;
        if (!s->ok) {                                      /* no playable pattern: the guitar alone, as it came */
            out[i] = x;
            continue;
        }
        if (!isfinite(x)) x = 0.0f;
        /* the oscillators */
        s->p1 = s->p1 + s->inc1;
        if (s->p1 >= 1.0f) { s->p1 = s->p1 - 1.0f; wrap = 1; }
        s->p2 = s->p2 + s->inc2;
        if (s->p2 >= 1.0f) s->p2 = s->p2 - 1.0f;
        if (wrap && s->sync) s->p2 = 0.0f;
        s->ps = s->ps + s->incs;
        if (s->ps >= 1.0f) s->ps = s->ps - 1.0f;
        o1 = wave(s->w1, s->p1, s->pw);
        o2 = wave(s->w2, s->p2, s->pw);
        sb = s->ps < 0.5f ? 1.0f : -1.0f;
        s->rnd ^= s->rnd << 13;
        s->rnd ^= s->rnd >> 17;
        s->rnd ^= s->rnd << 5;
        z = (float)(s->rnd >> 8) * 1.1920928955078125e-7f - 1.0f;
        y = o1 * s->m1;
        t = o2 * s->m2;
        y = y + t;
        t = sb * s->msub;
        y = y + t;
        t = z * s->mnoise;
        y = y + t;
        /* the ladder */
        u = y * s->drive;
        t = s->y4 * s->k;
        u = u - t;
        u = shape(u);
        t = u - s->y1; t = t * s->g; s->y1 = s->y1 + t;
        t = s->y1 - s->y2; t = t * s->g; s->y2 = s->y2 + t;
        t = s->y2 - s->y3; t = t * s->g; s->y3 = s->y3 + t;
        t = s->y3 - s->y4; t = t * s->g; s->y4 = s->y4 + t;
        /* the amp envelope */
        if (s->stage == 1) {
            s->env = s->env + s->aa;
            if (s->env >= 1.0f) { s->env = 1.0f; s->stage = 2; }
        } else if (s->stage == 2) {
            t = s->env - s->sus;
            t = t * s->ad;
            s->env = s->sus + t;
        } else if (s->stage == 3) {
            s->env = s->env * s->ar;
            if (s->env < synthguy_off) { s->env = 0.0f; s->stage = 0; }
        }
        y = s->y4 * s->env;
        y = y * s->gain;
        if (s->fuzz) {
            y = y * s->fgain;
            y = shape(y);
            y = y * 0.5f;
        }
        y = y * level;
        out[i] = x + y;
    }
}

const FxAlgorithm fx_synthguy = {
    "synthguy", "Synth Guy", sizeof(SynthGuyState), PARAMS, SG_NPARAMS, reset, process,
};
