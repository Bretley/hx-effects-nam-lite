/* test_twofold - Twofold's reference tests (no hardware, no files). The match to the measured amp is
 * checked offline (check_tf.py against the captures); these check the rules every effect keeps. */
#include "twofold.h"
#include "../common/signals.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SR 48000.0f
#define N  ((size_t)(2 * 48000))

static int failures, checks;

#define CHECK(cond, ...) do { checks++; if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static float st[256];

static void render(const FxParams *p, const float *in, float *out, size_t n, size_t block)
{
    size_t i;
    fx_twofold.reset(st, SR);
    for (i = 0; i < n; i += block)
        fx_twofold.process(st, p, in + i, out + i, n - i < block ? n - i : block);
}

static double rms(const float *x, size_t n)
{
    double e = 0;
    size_t i;
    for (i = 0; i < n; i++) e += (double)x[i] * x[i];
    return sqrt(e / (double)n);
}

static unsigned rnd = 12345u;
static float noise(void)
{
    rnd ^= rnd << 13; rnd ^= rnd >> 17; rnd ^= rnd << 5;
    return (float)(rnd >> 8) * 1.1920929e-7f - 1.0f;
}

int main(void)
{
    static float in[N], a[N], b[N];
    FxParams p;
    size_t i, blocks[] = { 1, 7, 16, 64, 1000 };
    int k;

    CHECK(sizeof(TwofoldState) <= sizeof st, "state too big");
    fx_set_ftz(1);
    fx_defaults(&fx_twofold, &p);

    for (i = 0; i < N; i++) in[i] = 0.0f;                /* silence in, silence out */
    render(&p, in, a, N, 16);
    CHECK(rms(a, N) < 1e-7, "silence gives %g", rms(a, N));

    for (i = 0; i < N; i++) in[i] = 0.3f * noise();      /* any block size, the same output */
    render(&p, in, a, N, 16);
    for (k = 0; k < 5; k++) {
        render(&p, in, b, N, blocks[k]);
        CHECK(memcmp(a, b, sizeof a) == 0, "block size %u differs", (unsigned)blocks[k]);
    }

    for (k = 0; k < 64; k++) {                           /* random knobs, loud input: finite, bounded */
        int j;
        for (j = 0; j < TF_NPARAMS; j++) p.value[j] = (float)((k * 7 + j * 3) % 11) / 10.0f;
        for (i = 0; i < N / 4; i++) in[i] = (k & 1 ? 1.0f : 0.05f) * noise();
        render(&p, in, a, N / 4, 16);
        for (i = 0; i < N / 4; i++) if (!isfinite(a[i]) || fabsf(a[i]) > 4.0f) break;
        CHECK(i == N / 4, "knob set %d: sample %u is %g", k, (unsigned)i, (double)a[i]);
    }

    fx_defaults(&fx_twofold, &p);                      /* Drive 2 turns the gain up (white noise: -21 dB low, -8 dB high at 0), Ch Vol 0 is near silent */
    for (i = 0; i < N; i++) in[i] = 0.0005f * noise();
    render(&p, in, a, N, 16);
    p.value[TF_DRIVE2] = 0.0f;
    render(&p, in, b, N, 16);
    CHECK(20.0 * log10(rms(a, N) / rms(b, N)) > 6.0, "Drive 2 at 0 only %.1f dB down", 20.0 * log10(rms(a, N) / rms(b, N)));
    fx_defaults(&fx_twofold, &p);
    p.value[TF_CHVOL] = 0.0f;
    render(&p, in, b, N, 16);
    CHECK(20.0 * log10(rms(a, N) / rms(b, N)) > 50.0, "Ch Vol 0 only %.1f dB down", 20.0 * log10(rms(a, N) / rms(b, N)));

    fx_defaults(&fx_twofold, &p);                        /* Sag: loud input with Sag up comes out quieter */
    for (i = 0; i < N; i++) in[i] = 0.1f * noise();
    render(&p, in, a, N, 16);
    p.value[TF_SAG] = 1.0f;
    render(&p, in, b, N, 16);
    CHECK(rms(b + N / 2, N / 2) < rms(a + N / 2, N / 2), "Sag 1 not quieter (%g vs %g)", rms(b + N / 2, N / 2), rms(a + N / 2, N / 2));

    fx_defaults(&fx_twofold, &p);                        /* polarity: a small positive step gives a negative output */
    for (i = 0; i < N; i++) in[i] = i < 4800 ? 0.0f : 0.0005f;
    render(&p, in, a, N, 16);
    {
        double m = 0; for (i = 4800; i < 4800 + 48; i++) m += a[i];
        CHECK(m < 0, "step response starts %g (inverted expected)", m);
    }

    printf("twofold: %d checks, %d failures\n", checks, failures);
    return failures != 0;
}
