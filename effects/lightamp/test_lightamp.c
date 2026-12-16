/* test_lightamp - the light amp engine against the amps it hosts: Claudia, Fried Egg and Twofold on the engine must
 * give their own code's output to the bit, at any block size, with the knobs moving. */
#include "lightamp.h"
#include "../cleanface/cleanface.h"
#include "../friedegg/friedegg.h"
#include "../twofold/twofold.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#define SR 48000.0f
#define N  ((size_t)(3 * 48000))
#define SEG 1777                      /* the knobs move every SEG samples */

static int failures, checks;

#define CHECK(cond, ...) do { checks++; if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static unsigned rnd;
static float urand(void)               /* 0 .. 1 */
{
    rnd ^= rnd << 13; rnd ^= rnd >> 17; rnd ^= rnd << 5;
    return (float)(rnd >> 8) * 5.96046448e-8f;
}

static float sta[1024], stb[1024];

/* render n samples through a, in blocks of `block`, the knobs set from kn (a new set every SEG samples) */
static void render(const FxAlgorithm *a, void *st, const float *in, float *out, size_t n, size_t block,
                   const FxParams *kn)
{
    size_t i = 0;
    a->reset(st, SR);
    while (i < n) {
        size_t seg = i / SEG, end = (seg + 1) * SEG, m = block;
        if (m > n - i) m = n - i;
        if (i + m > end) m = end - i;
        a->process(st, &kn[seg], in + i, out + i, m);
        i += m;
    }
}

static void compare(const FxAlgorithm *eng, const FxAlgorithm *ref, const char *what, const float *in,
                    const FxParams *kn, size_t block)
{
    static float a[N], b[N];
    size_t i, bad = 0, first = 0;
    render(eng, sta, in, a, N, block, kn);
    render(ref, stb, in, b, N, block, kn);
    for (i = 0; i < N; i++)
        if (memcmp(&a[i], &b[i], 4) != 0) {
            if (!bad) first = i;
            bad++;
        }
    CHECK(bad == 0, "%s, %s, blocks of %zu: %zu of %zu samples differ, the first at %zu (%.9g vs %.9g)",
          eng->display_name, what, block, bad, (size_t)N, first, bad ? (double)a[first] : 0.0,
          bad ? (double)b[first] : 0.0);
}

int main(void)
{
    static float in[N];
    static FxParams kn[N / SEG + 2];
    const FxAlgorithm *pairs[3][2] = { { &fx_la_claudia, &fx_cleanface }, { &fx_la_friedegg, &fx_friedegg },
                                       { &fx_la_twofold, &fx_twofold } };
    const float levels[] = { 0.0f, 0.003f, 0.05f, 0.5f, 2.0f };
    const size_t blocks[] = { 16, 1, 7, 64, 1000 };
    size_t i, s;
    int p, l, b, k;

    fx_set_ftz(1);
    CHECK(sizeof(LaInst) <= sizeof sta, "instance too big");
    CHECK(sizeof(CleanfaceState) <= sizeof stb && sizeof(FriedEggState) <= sizeof stb
          && sizeof(TwofoldState) <= sizeof stb, "reference state too big");

    for (p = 0; p < 3; p++) {
        const FxAlgorithm *eng = pairs[p][0], *ref = pairs[p][1];
        CHECK(eng->n_params == ref->n_params, "%s: parameter count", eng->display_name);
        for (k = 0; k < (int)ref->n_params; k++)
            CHECK(strcmp(eng->params[k].id, ref->params[k].id) == 0 && eng->params[k].def == ref->params[k].def,
                  "%s: parameter %d", eng->display_name, k);
        for (l = 0; l < (int)(sizeof levels / sizeof levels[0]); l++) {
            char what[64];
            rnd = 1234567u + (unsigned)(77 * l + 1000 * p);
            for (i = 0; i < N; i++)            /* noise with a slow sine under it, at this level */
                in[i] = levels[l] * (0.7f * (2.0f * urand() - 1.0f) + 0.3f * sinf(0.0007f * (float)i));
            for (s = 0; s < N / SEG + 2; s++) {          /* the defaults first, then knobs anywhere (some out of range) */
                fx_defaults(ref, &kn[s]);
                if (s > 0)
                    for (k = 0; k < (int)ref->n_params; k++) kn[s].value[k] = 1.2f * urand() - 0.1f;
            }
            snprintf(what, sizeof what, "level %g", (double)levels[l]);
            for (b = 0; b < (int)(sizeof blocks / sizeof blocks[0]); b++) compare(eng, ref, what, in, kn, blocks[b]);
        }
    }
    printf("%s: %d checks, %d failures\n", failures ? "FAILED" : "ok", checks, failures);
    return failures ? 1 : 0;
}
