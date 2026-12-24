/* test_cleanface - Cleanface's reference tests (no hardware, no files). The match to the measured amp is
 * checked offline (validate.py against the captures); these check the rules every effect keeps. */
#include "cleanface.h"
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
    fx_cleanface.reset(st, SR);
    for (i = 0; i < n; i += block)
        fx_cleanface.process(st, p, in + i, out + i, n - i < block ? n - i : block);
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

    CHECK(sizeof(CleanfaceState) <= sizeof st, "state too big");
    fx_set_ftz(1);
    fx_defaults(&fx_cleanface, &p);

    for (k = 0; k < 2000; k++) {                       /* cf_recip: close to 1/x over a wide range */
        float x = (k & 1 ? -1.0f : 1.0f) * powf(10.0f, -6.0f + 12.0f * (float)k / 2000.0f);
        float r = cf_recip(x);
        CHECK(fabsf(r * x - 1.0f) < 1e-6f, "cf_recip(%g) = %g", (double)x, (double)r);
    }

    for (i = 0; i < N; i++) in[i] = 0.0f;                /* silence in, silence out */
    render(&p, in, a, N, 16);
    CHECK(rms(a, N) == 0.0, "silence gives %g", rms(a, N));

    for (i = 0; i < N; i++) in[i] = 0.3f * noise();      /* any block size, the same output */
    render(&p, in, a, N, 16);
    for (k = 0; k < 5; k++) {
        render(&p, in, b, N, blocks[k]);
        CHECK(memcmp(a, b, sizeof a) == 0, "block size %u differs", (unsigned)blocks[k]);
    }

    for (k = 0; k < 64; k++) {                           /* random knobs, loud input: finite, bounded */
        int j;
        for (j = 0; j < CF_NPARAMS; j++) p.value[j] = (float)((k * 7 + j * 3) % 11) / 10.0f;
        for (i = 0; i < N / 4; i++) in[i] = (k & 1 ? 1.0f : 0.05f) * noise();
        render(&p, in, a, N / 4, 16);
        for (i = 0; i < N / 4; i++) if (!isfinite(a[i]) || fabsf(a[i]) > 4.0f) break;
        CHECK(i == N / 4, "knob set %d: sample %u is %g", k, (unsigned)i, (double)a[i]);
    }

    fx_defaults(&fx_cleanface, &p);                      /* Drive turns the level up, Ch Vol 0 is near silent */
    for (i = 0; i < N; i++) in[i] = 0.005f * noise();
    render(&p, in, a, N, 16);
    p.value[CF_DRIVE] = 0.0f;
    render(&p, in, b, N, 16);
    CHECK(20.0 * log10(rms(a, N) / rms(b, N)) > 15.0, "Drive 0 only %.1f dB down", 20.0 * log10(rms(a, N) / rms(b, N)));
    fx_defaults(&fx_cleanface, &p);
    p.value[CF_CHVOL] = 0.0f;
    render(&p, in, b, N, 16);
    CHECK(rms(b, N) < 1e-6, "Ch Vol 0 gives %g", rms(b, N));

    printf("cleanface: %d checks, %d failures\n", checks, failures);
    return failures != 0;
}
