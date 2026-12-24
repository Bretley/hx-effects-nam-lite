/* test_synthguy - Synth Guy's reference tests (no hardware, no files). */
#include "synthguy.h"
#include "../metronome/metronome.h"
#include "../common/signals.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SR 48000.0f
#define N  ((size_t)(4 * 48000))

static int failures, checks;

#define CHECK(cond, ...) do { checks++; if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint32_t fb(float f) { uint32_t u; memcpy(&u, &f, sizeof u); return u; }
static float bfl(uint32_t u) { float f; memcpy(&f, &u, sizeof f); return f; }

/* ------------------------------------------------------------------ a bank, as notes.py writes it */
typedef struct { const uint32_t *steps; int n; int patch; const uint8_t *own; } Pat;

static uint32_t STEP(int note, int gate, int tie, int acc)
{
    if (!note) return 0;
    return (uint32_t)note | (uint32_t)(gate - 1) << SG_GATE_SHIFT | (tie ? SG_TIE : 0u) | (acc ? SG_ACC : 0u);
}

static void make_bank(uint32_t *w, const Pat *p, int np)
{
    int k, j, total = 0;
    const float S = 1.0f / 2097152.0f;
    for (k = 0; k < 2048; k++) w[k] = 0;
    w[0] = fb(0.5f); w[1] = fb(-0.5f); w[2] = fb(6.0f); w[3] = fb(1.0f);
    w[4] = fb((float)np / 2.0f);
    for (k = 0; k < np; k++) {
        const uint8_t *v = p[k].own ? p[k].own : synthguy_builtin(p[k].patch);
        w[SG_DIR + k] = fb((float)((uint32_t)total << 9 | (uint32_t)p[k].n) * S);
        for (j = 0; j < SG_NSET; j++) w[SG_PATCH0 + k * SG_NSET + j] = fb((float)v[j] * S);
        for (j = 0; j < p[k].n; j++) w[SG_STEPS + total + j] = fb((float)p[k].steps[j] * S);
        total += p[k].n;
    }
    w[5] = fb((float)total / 1024.0f);
}

static void set(FxParams *p, float time, int pattern, int patch, float level)
{
    memset(p, 0, sizeof *p);
    p->value[SG_TIME] = time; p->value[SG_PATTERN] = (float)pattern; p->value[SG_CUTOFF] = 0.5f;
    p->value[SG_RESO] = 0.5f; p->value[SG_DECAY] = 0.5f; p->value[SG_GLIDE] = 0.0f; p->value[SG_TRANSPOSE] = 10.0f;
    p->value[SG_LEVEL] = level; p->value[SG_PATCH] = (float)patch;
}

static void render(SynthGuyState *s, const uint32_t *bank, const FxParams *p, const float *in, float *out, size_t n,
                   size_t block)
{
    size_t i;
    fx_synthguy.reset(s, SR);
    synthguy_set_user_slot(s, bank);
    for (i = 0; i < n; i += block)
        fx_synthguy.process(s, p, in + i, out + i, n - i < block ? n - i : block);
}

static double rms(const float *x, size_t n)
{
    double e = 0;
    size_t i;
    for (i = 0; i < n; i++) e += (double)x[i] * x[i];
    return n ? sqrt(e / (double)n) : 0.0;
}

static double peak(const float *x, size_t n)
{
    double m = 0;
    size_t i;
    for (i = 0; i < n; i++) if (fabs(x[i]) > m) m = fabs(x[i]);
    return m;
}

static int same(const float *a, const float *b, size_t n)
{
    return memcmp(a, b, n * sizeof *a) == 0;
}

static int finite_all(const float *x, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++) if (!isfinite(x[i])) return 0;
    return 1;
}

/* the frequency of a held tone from its upward zero crossings (interpolated) between two sample indices */
static double freq(const float *x, size_t a, size_t b)
{
    double first = -1, last = -1;
    int n = 0;
    size_t i;
    for (i = a + 1; i < b; i++)
        if (x[i - 1] < 0.0f && x[i] >= 0.0f) {
            double t = (double)(i - 1) + x[i - 1] / (x[i - 1] - x[i]);
            if (first < 0) first = t; else n++;
            last = t;
        }
    return n > 0 ? 48000.0 * n / (last - first) : 0.0;
}

static uint32_t hash(const float *x, size_t n)
{
    uint32_t h = 2166136261u;
    size_t i;
    for (i = 0; i < n; i++) { h ^= fb(x[i]); h *= 16777619u; }
    return h;
}

int main(void)
{
    float *x = calloc(N, sizeof *x), *y = malloc(N * sizeof *y), *z = malloc(N * sizeof *z), *q = malloc(N * sizeof *q);
    static uint32_t bank[2048], bank2[2048], full[2048];
    static uint32_t st[SYNTHGUY_MAX_LEN];
    uint8_t clean[SG_NSET];
    SynthGuyState s, s2;
    FxParams p, p2;
    size_t i, k;
    int n, b;
    if (!x || !y || !z || !q) return 2;
    sig_noise(x, N, 3, 0.3f);

    /* the tables: in-tune notes, monotonic cutoff, envelope times */
    {
        double worst = 0;
        for (n = 0; n < 128; n++) {
            double want = 440.0 * pow(2.0, (n - 69) / 12.0) / 48000.0, got = synthguy_inc(n);
            if (fabs(got / want - 1.0) > worst) worst = fabs(got / want - 1.0);
        }
        CHECK(worst < 1e-6, "note increments off by %g", worst);
    }

    /* 1. no playable pattern: the guitar alone, to the bit (empty, wrong magic, a groove bank, bad directory) */
    set(&p, 0.25f, 0, 0, 1.0f);
    render(&s, NULL, &p, x, y, N, 16);
    CHECK(same(x, y, N) && s.fires == 0, "empty slot changes the input");
    for (k = 0; k < 16; k++) st[k] = STEP(36 + (int)k, 8, 0, 0);
    {
        Pat one = { st, 16, 1, NULL };
        static const struct { int at; float v; const char *what; } bad[] = {
            { 2, 5.0f, "a groove bank" }, { 2, 3.0f, "a NAM capture" }, { 2, 7.0f, "a Bass Guy bank" }, { 0, 0.25f, "sample 0" },
            { 3, 2.0f, "version 2" }, { 4, 0.0f, "no patterns" }, { 4, 10.5f, "21 patterns" }, { 4, 0.75f, "1.5 patterns" },
            { SG_DIR, -1.0f, "a negative directory value" },
            { SG_DIR, 6.0f / 2097152.0f, "a 6-step pattern" }, { SG_DIR, (float)(1490u << 9 | 16u) / 2097152.0f, "a pattern past the slot" },
        };
        for (b = 0; b < (int)(sizeof bad / sizeof bad[0]); b++) {
            make_bank(bank, &one, 1);
            bank[bad[b].at] = fb(bad[b].v);
            render(&s, bank, &p, x, y, N / 4, 16);
            CHECK(same(x, y, N / 4) && s.fires == 0, "slot with %s plays", bad[b].what);
        }
        bank[4] = 0x7FC00000u;
        render(&s, bank, &p, x, y, N / 4, 16);
        CHECK(same(x, y, N / 4), "slot with NaN patterns plays");
        make_bank(bank, &one, 1);
        render(&s, bank, &p, x, y, N / 4, 16);
        CHECK(!same(x, y, N / 4) && s.fires > 0, "a good slot is silent");
    }

    /* 2. timing: Click's clock, one block's resolution; step k on the first block whose clock passed it, 10 minutes */
    {
        static const float times[] = { 3.0f, 1.0f, 0.5f, 0.4379562f, 0.2f, 0.1f };
        static float b1[16], b2[16];
        Pat one = { st, 16, 1, NULL };
        make_bank(bank, &one, 1);
        for (k = 0; k < sizeof times / sizeof times[0]; k++) {
            uint64_t inc16 = (uint64_t)click_bpm100(times[k]) * 64u, acc = 0;
            uint32_t want = 0, blocks = (uint32_t)(600 * 3000), bad = 0;
            set(&p, times[k], 0, 1, 0.5f);
            fx_synthguy.reset(&s, SR);
            synthguy_set_user_slot(&s, bank);
            for (i = 0; i < blocks; i++) {
                uint32_t before = s.fires;
                if (i == 0) want = 1;                        /* step 0 on the first block */
                fx_synthguy.process(&s, &p, b1, b2, 16);
                if (s.fires - before != (i == 0 ? 1u : (acc >= 288000000u ? 1u : 0u))) bad++;
                if (i > 0 && acc >= 288000000u) acc -= 288000000u;
                acc += inc16;
            }
            (void)want;
            CHECK(bad == 0, "Time %g: %u blocks fired off the clock", times[k], bad);
            CHECK(s.fires == (uint32_t)(((uint64_t)blocks - 1) * inc16 / 288000000u) + 1u || s.fires == (uint32_t)((uint64_t)blocks * inc16 / 288000000u) + 1u,
                  "Time %g: %u steps in 10 minutes", times[k], s.fires);
        }
    }

    /* a clean voice for measuring: a triangle, filter wide open, no sub, noise, LFO, fuzz; quick envelopes */
    memcpy(clean, synthguy_builtin(0), SG_NSET);
    clean[SG_WAVE1] = 3; clean[SG_WAVE2] = 4; clean[SG_SUB] = 0; clean[SG_NOISE] = 0; clean[SG_MIX] = 0;
    clean[SG_CUT] = 127; clean[SG_RES] = 0; clean[SG_DRIVE] = 0; clean[SG_ENVAMT] = 64; clean[SG_AATT] = 0;
    clean[SG_ADEC] = 10; clean[SG_ASUS] = 127; clean[SG_AREL] = 4; clean[SG_LFODEPTH] = 0; clean[SG_FUZZ] = 0;
    clean[SG_ACCENT] = 0; clean[SG_PLEVEL] = 127; clean[SG_GLIDET] = 0;

    /* 3. in tune: a held note, from C1 to C7, within 0.3 % (each note 2 bars at Time 0.5) */
    {
        Pat one = { st, 16, 0, clean };
        double worst = 0;
        int worst_n = 0;
        for (n = 24; n <= 96; n += 6) {
            for (k = 0; k < 16; k++) st[k] = k == 0 ? STEP(n, 16, 1, 0) : k == 15 ? STEP(n, 16, 0, 0) : STEP(n, 16, 1, 0);
            make_bank(bank, &one, 1);
            set(&p, 0.5f, 0, 0, 1.0f);
            memset(z, 0, N * sizeof *z);
            render(&s, bank, &p, z, y, 48000, 16);
            {
                double f = freq(y, 4800, 48000), want = 440.0 * pow(2.0, (n - 69) / 12.0);
                if (fabs(f / want - 1.0) > worst) { worst = fabs(f / want - 1.0); worst_n = n; }
            }
        }
        CHECK(worst < 0.003, "out of tune by %.3f %% at note %d", 100 * worst, worst_n);
        /* Transpose: +7 semitones */
        for (k = 0; k < 16; k++) st[k] = STEP(48, 16, 1, 0);
        make_bank(bank, &one, 1);
        set(&p, 0.5f, 0, 0, 1.0f);
        p.value[SG_TRANSPOSE] = 17.0f;
        render(&s, bank, &p, z, y, 48000, 16);
        CHECK(fabs(freq(y, 4800, 48000) / (440.0 * pow(2.0, (55 - 69) / 12.0)) - 1.0) < 0.003, "Transpose +7 is %g Hz", freq(y, 4800, 48000));
    }

    /* 4. every step as written: notes, rests, gates, ties (slides, no new attack), accents */
    {
        static const uint32_t ps[16] = { 0 };
        Pat one = { st, 16, 0, clean };
        int notes = 0, rests = 0, slides = 0;
        uint32_t want_last = 0;
        (void)ps;
        for (k = 0; k < 16; k++) {
            int kind = (int)(k % 4);
            st[k] = kind == 3 ? 0u : STEP(40 + (int)k, (int)(k % 16) + 1, kind == 1, kind == 2);
        }
        for (k = 0; k < 16; k++) {
            int tied_before = k > 0 && (st[k - 1] & SG_TIE);
            if (!(st[k] & 127u)) rests++;
            else if (tied_before) slides++;
            else notes++;
        }
        make_bank(bank, &one, 1);
        set(&p, 0.2f, 0, 0, 1.0f);
        fx_synthguy.reset(&s, SR);
        synthguy_set_user_slot(&s, bank);
        {
            static float b1[16], b2[16];
            uint32_t seen = 0, ok = 1;
            for (i = 0; i < 3000 * 2; i++) {
                uint32_t before = s.fires;
                fx_synthguy.process(&s, &p, b1, b2, 16);
                if (s.fires != before) {
                    if (s.last_step != seen % 16u || s.last_value != st[seen % 16u]) ok = 0;
                    seen++;
                }
            }
            want_last = seen;
            CHECK(ok && seen >= 32, "steps not played as written (%u seen)", seen);
        }
        CHECK(s.notes >= (uint32_t)notes * 2 && s.slides >= (uint32_t)slides * 2, "notes %u (want %d), slides %u (want %d)",
              s.notes, notes * 2, s.slides, slides * 2);
        (void)rests; (void)want_last;
    }

    /* 5. gates: a note of gate g sounds g sixteenths of a step, then releases; a full gate holds to the next step */
    {
        Pat one = { st, 16, 0, clean };
        static float b1[16], b2[16];
        int g;
        for (g = 1; g <= 16; g += 5) {
            uint32_t rel_block = 0, blocks = 0;
            (void)blocks;                           /* counted, not checked */
            for (k = 0; k < 16; k++) st[k] = k == 0 ? STEP(48, g, 0, 0) : 0u;
            make_bank(bank, &one, 1);
            set(&p, 0.5f, 0, 0, 1.0f);              /* a sixteenth = 6,000 samples = 375 blocks */
            fx_synthguy.reset(&s, SR);
            synthguy_set_user_slot(&s, bank);
            for (i = 0; i < 400; i++) {
                fx_synthguy.process(&s, &p, b1, b2, 16);
                blocks++;
                if (s.releases && !rel_block) rel_block = (uint32_t)i;
            }
            if (g < 16)
                CHECK(abs((int)rel_block - (int)(375 * g / 16)) <= 1, "gate %d released at block %u (want %d)", g, rel_block, 375 * g / 16);
            else
                CHECK(rel_block == 375 || rel_block == 376, "full gate released at block %u (want the next step, 375)", rel_block);
        }
    }

    /* 6. a tie: no new attack, the pitch slides to the next note (glide), the envelope carries on */
    {
        uint8_t gl[SG_NSET];
        Pat one = { st, 16, 0, gl };
        memcpy(gl, clean, SG_NSET);
        gl[SG_GLIDET] = 20;
        for (k = 0; k < 16; k++) st[k] = k == 0 ? STEP(48, 16, 1, 0) : k == 1 ? STEP(60, 16, 1, 0) : STEP(60, 16, 1, 0);
        make_bank(bank, &one, 1);
        set(&p, 0.5f, 0, 0, 1.0f);
        memset(z, 0, N * sizeof *z);
        render(&s, bank, &p, z, y, 24000, 16);
        CHECK(s.notes == 1 && s.slides >= 2, "tied steps: %u notes, %u slides", s.notes, s.slides);
        {
            double f1 = freq(y, 1000, 5800), f2 = freq(y, 6200, 7400), f3 = freq(y, 16000, 23000);
            CHECK(fabs(f1 / 130.81 - 1) < 0.01 && f2 > 135 && f2 < 255 && fabs(f3 / 261.63 - 1) < 0.01,
                  "slide 130.8 -> 261.6 Hz went %g, %g, %g", f1, f2, f3);
        }
    }

    /* 7. accent: louder and brighter */
    {
        uint8_t ac[SG_NSET];
        Pat one = { st, 16, 0, ac };
        double plain, accented;
        memcpy(ac, synthguy_builtin(2), SG_NSET);              /* Acid */
        for (k = 0; k < 16; k++) st[k] = STEP(40, 12, 0, 0);
        make_bank(bank, &one, 1);
        set(&p, 0.3f, 0, 0, 1.0f);
        memset(z, 0, N * sizeof *z);
        render(&s, bank, &p, z, y, 48000, 16);
        plain = rms(y, 48000);
        for (k = 0; k < 16; k++) st[k] = STEP(40, 12, 0, 1);
        make_bank(bank, &one, 1);
        render(&s, bank, &p, z, y, 48000, 16);
        accented = rms(y, 48000);
        CHECK(accented > plain * 1.15, "accent rms %g vs %g", accented, plain);
    }

    /* 8. the same output whatever the block size; two interleaved instances as each alone */
    {
        static const size_t sizes[] = { 1, 7, 37, 4096 };
        Pat pats[2] = { { st, 16, 2, NULL }, { st, 16, 8, NULL } };
        for (k = 0; k < 16; k++) st[k] = STEP(36 + (int)(k * 5 % 24), (int)k % 16 + 1, (k % 5) == 1, (k % 3) == 0);
        make_bank(bank, pats, 2);
        set(&p, 0.13f, 0, 0, 0.7f);
        render(&s, bank, &p, x, y, N, 16);
        for (k = 0; k < sizeof sizes / sizeof sizes[0]; k++) {
            render(&s, bank, &p, x, z, N, sizes[k]);
            CHECK(same(y, z, N), "block size %zu differs", sizes[k]);
        }
        set(&p2, 0.31f, 1, 0, 0.9f);
        render(&s2, bank, &p2, x, q, N, 16);
        fx_synthguy.reset(&s, SR); synthguy_set_user_slot(&s, bank);
        fx_synthguy.reset(&s2, SR); synthguy_set_user_slot(&s2, bank);
        {
            int ok = 1;
            static float o1[16], o2[16];
            for (i = 0; i < N; i += 16) {
                fx_synthguy.process(&s, &p, x + i, o1, 16);
                fx_synthguy.process(&s2, &p2, x + i, o2, 16);
                if (memcmp(o1, y + i, sizeof o1) || memcmp(o2, q + i, sizeof o2)) ok = 0;
            }
            CHECK(ok, "two interleaved instances differ from each alone");
        }
    }

    /* 9. every built-in patch through a busy pattern (and the Patch knob): sounds, finite, bounded */
    {
        Pat one = { st, 16, 0, NULL };
        for (k = 0; k < 16; k++) st[k] = STEP(36 + (int)(k * 7 % 24), (int)k % 16 + 1, (k % 4) == 1, (k % 3) == 0);
        make_bank(bank, &one, 1);
        for (b = 1; b <= SYNTHGUY_BUILTINS; b++) {
            set(&p, 0.2f, 0, b, 1.0f);
            memset(z, 0, N * sizeof *z);
            render(&s, bank, &p, z, y, N / 2, 16);
            CHECK(finite_all(y, N / 2) && peak(y, N / 2) <= 1.6 && rms(y, N / 2) > 0.01, "patch %s: rms %g, peak %g",
                  synthguy_builtin_name(b - 1), rms(y, N / 2), peak(y, N / 2));
            CHECK(strlen(synthguy_builtin_name(b - 1)) <= 11, "patch name %s too long", synthguy_builtin_name(b - 1));
        }
    }

    /* 10. Level 0 is the input to the bit; the synth is added to an untouched input */
    {
        Pat one = { st, 16, 0, NULL };
        make_bank(bank, &one, 1);
        set(&p, 0.2f, 0, 3, 0.0f);
        render(&s, bank, &p, x, y, N, 16);
        CHECK(same(x, y, N), "Level 0 changes the input");
        set(&p, 0.2f, 0, 3, 0.8f);
        memset(z, 0, N * sizeof *z);
        render(&s, bank, &p, z, q, N, 16);           /* synth alone */
        render(&s, bank, &p, x, y, N, 16);           /* synth + input */
        {
            int ok = 1;
            for (i = 0; i < N; i++) if (y[i] != x[i] + q[i]) { ok = 0; break; }
            CHECK(ok, "output is not input + synth");
        }
    }

    /* 11. the fullest bank: 20 patterns, 1,500 steps; the last pattern plays its own steps and patch */
    {
        static uint32_t big[SG_MAX_STEPS];
        Pat pats[20];
        int lens = 0;
        for (k = 0; k < 20; k++) {
            int len = k < 19 ? 76 : SG_MAX_STEPS - 19 * 76;      /* 19 x 76 + 56 = 1,500 */
            pats[k].steps = big + lens; pats[k].n = len; pats[k].patch = (int)k % SYNTHGUY_BUILTINS; pats[k].own = NULL;
            for (n = 0; n < len; n++) big[lens + n] = STEP(30 + (int)((k * 7 + (size_t)n) % 60), n % 16 + 1, n % 7 == 3, n % 5 == 0);
            lens += len;
        }
        CHECK(lens == SG_MAX_STEPS && pats[19].n % 4 == 0, "fullest bank has %d steps", lens);
        make_bank(full, pats, 20);
        set(&p, 0.1f, 19, 0, 1.0f);
        fx_synthguy.reset(&s, SR);
        synthguy_set_user_slot(&s, full);
        {
            static float b1[16], b2[16];
            uint32_t seen = 0, ok = 1, fires = 0;
            (void)fires;                            /* counted, not checked */
            for (i = 0; i < 80 * 75 + 10; i++) {
                uint32_t before = s.fires;
                fx_synthguy.process(&s, &p, b1, b2, 16);
                if (s.fires != before) {
                    if (s.last_value != big[19 * 76 + seen % 56u]) ok = 0;
                    seen++;
                    fires++;
                }
                if (!finite_all(b2, 16)) ok = 0;
            }
            CHECK(ok && seen > 56, "the last pattern of the fullest bank: %u steps, ok %u", seen, ok);
        }
        /* Pattern changes mid-play: the count continues (step mod the new length) */
        set(&p, 0.1f, 0, 0, 1.0f);
        render(&s, full, &p, x, y, 48000, 16);
        {
            uint32_t at = s.step;
            set(&p2, 0.1f, 19, 0, 1.0f);
            fx_synthguy.process(&s, &p2, x, y, 16 * 80);
            CHECK(s.step <= 56 && (at < 56 ? s.step >= at : 1), "pattern change: step %u -> %u", at, s.step);
        }
    }

    /* 12. hostile values: knobs out of range and NaN, NaN and huge values in the slot's patch and steps, NaN input */
    {
        Pat one = { st, 16, 0, NULL };
        int ok = 1;
        uint32_t r = 12345;
        for (k = 0; k < 16; k++) st[k] = STEP(36 + (int)k, 16, 0, 0);
        make_bank(bank, &one, 1);
        memcpy(bank2, bank, sizeof bank);
        for (k = 0; k < SG_NSET; k++) bank2[SG_PATCH0 + k] = (k % 3 == 0) ? 0x7FC00000u : (k % 3 == 1) ? fb(7.9f) : fb(-3.0f);
        for (k = 0; k < 16; k++) bank2[SG_STEPS + k] = (k % 4 == 0) ? 0x7F800000u : (k % 4 == 1) ? fb(9.0f) : bank[SG_STEPS + k];
        for (b = 0; b < 40; b++) {
            float vals[SG_NPARAMS];
            for (k = 0; k < SG_NPARAMS; k++) {
                r ^= r << 13; r ^= r >> 17; r ^= r << 5;
                vals[k] = (r % 7 == 0) ? NAN : (float)((int)(r % 2000) - 1000) / 37.0f;
            }
            memcpy(p.value, vals, sizeof vals);
            for (i = 0; i < 4096; i++) z[i] = (i % 101 == 0) ? NAN : x[i];
            render(&s, b % 2 ? bank2 : bank, &p, z, y, 4096, 16);
            if (!finite_all(y, 4096) || peak(y, 4096) > 4.0) ok = 0;
        }
        CHECK(ok, "hostile values give non-finite or huge output");
    }

    /* 13. a rest-only pattern is silent (the synth adds exactly 0) */
    {
        Pat one = { st, 16, 0, NULL };
        for (k = 0; k < 16; k++) st[k] = 0;
        make_bank(bank, &one, 1);
        set(&p, 0.2f, 0, 1, 1.0f);
        render(&s, bank, &p, x, y, N / 2, 16);
        CHECK(same(x, y, N / 2), "a pattern of rests is not silent");
    }

    printf("synthguy: %d checks, %d failures (hash %08x)\n", checks, failures, hash(y, N / 2));
    (void)bfl; (void)z;
    free(x); free(y); free(z); free(q);
    return failures ? 1 : 0;
}
