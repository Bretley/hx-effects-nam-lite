/* fxrender - offline renderer for the reference effects.
 *
 *   fxrender list
 *   fxrender describe <effect>                   the parameter descriptor as JSON
 *   fxrender fixtures <dir>                      write the generated test signals as WAVs
 *   fxrender <effect> <in.wav> <out.wav> [id=value ...] [--block N]
 *   fxrender serve <effect>                      many renders in one process (for fitting), commands on stdin:
 *       env NAME=VALUE                           set an environment variable (models read theirs at reset)
 *       run <in.wav> <out.wav> [id=value ...]    render as above; replies "ok" or "err <message>" on stdout
 *                                                out.wav "-": replies "ok N" then the N float32 samples (binary)
 *     Inputs are read once and kept.
 *
 * Audio is processed in 16-sample blocks by default, as the unit calls a primitive.
 */
#include "fx.h"
#include "signals.h"
#include "wav.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

static const char *type_name(FxParamType t)
{
    return t == FX_INTEGER ? "integer" : t == FX_TOGGLE ? "toggle" : "continuous";
}

static void describe(const FxAlgorithm *a)
{
    size_t i;
    printf("{\n  \"id\": \"%s\",\n  \"display_name\": \"%s\",\n  \"parameters\": [\n", a->name, a->display_name);
    for (i = 0; i < a->n_params; i++) {
        const FxParamDesc *d = &a->params[i];
        printf("    {\"id\": \"%s\", \"display\": \"%s\", \"type\": \"%s\", \"min\": %g, \"max\": %g, "
               "\"default\": %g, \"unit\": \"%s\", \"smoothing\": \"%s\"}%s\n",
               d->id, d->display, type_name(d->type), d->min, d->max, d->def, d->unit, d->smoothing,
               i + 1 < a->n_params ? "," : "");
    }
    printf("  ]\n}\n");
}

static int fixtures(const char *dir)
{
    const float R = FX_DEVICE_RATE;
    const size_t N = (size_t)(4 * R);
    static const float CHORD[] = { 82.41f, 123.47f, 164.81f, 207.65f, 246.94f, 329.63f };   /* open E */
    float *x = malloc(N * sizeof *x);
    char path[1024];
    int fail = 0;
    if (!x) return 1;
#define OUT(name) do { snprintf(path, sizeof path, "%s/%s.wav", dir, name); fail |= wav_write(path, x, N, (int)R); } while (0)
    sig_silence(x, N); OUT("silence");
    sig_impulse(x, N, 0.5f); OUT("impulse");
    sig_step(x, N, 0.25f); OUT("step");
    sig_sine(x, N, R, 110.0f, 0.5f); OUT("sine_110");
    sig_sine(x, N, R, 1000.0f, 0.5f); OUT("sine_1k");
    sig_sweep(x, N, R, 20.0f, 20000.0f, 0.5f); OUT("sweep");
    sig_noise(x, N, 7, 0.25f); OUT("noise");
    sig_pluck(x, N, R, 82.41f, 0.8f, 1); OUT("pluck_low_e");
    sig_pluck(x, N, R, 329.63f, 0.8f, 2); OUT("pluck_high_e");
    sig_chord(x, N, R, CHORD, 6, 960, 1.6f); OUT("chord_e");
#undef OUT
    free(x);
    if (fail) fprintf(stderr, "fxrender: could not write into %s\n", dir);
    return fail ? 1 : 0;
}

/* render one file: argv[0] input, argv[1] output, then id=value ... [--block N]; 0 on success, message in err */
typedef struct { char *path; Wav w; } Cached;
static Cached cache[512];
static size_t n_cache;

static const Wav *input(const char *path, int keep, Wav *tmp, char *err, size_t errlen)
{
    size_t i;
    if (keep)
        for (i = 0; i < n_cache; i++)
            if (!strcmp(cache[i].path, path)) return &cache[i].w;
    if (wav_read(path, tmp, err, errlen)) return NULL;
    if (keep && n_cache < sizeof cache / sizeof cache[0] && (cache[n_cache].path = malloc(strlen(path) + 1))) {
        strcpy(cache[n_cache].path, path);
        cache[n_cache].w = *tmp;
        return &cache[n_cache++].w;
    }
    return tmp;
}

static int render_one(const FxAlgorithm *a, int argc, char **argv, int keep, char *err, size_t errlen)
{
    FxParams p;
    Wav own = { 0 };
    const Wav *w;
    float *out;
    void *state;
    size_t block = FX_DEVICE_BLOCK, i;
    int k, rc = 0;

    fx_defaults(a, &p);
    for (k = 2; k < argc; k++) {
        char *eq = strchr(argv[k], '=');
        int idx;
        if (!strcmp(argv[k], "--block") && k + 1 < argc) { block = (size_t)atoi(argv[++k]); continue; }
        if (!eq) { snprintf(err, errlen, "expected id=value, got %s", argv[k]); return 2; }
        *eq = 0;
        idx = fx_param_index(a, argv[k]);
        if (idx < 0) { snprintf(err, errlen, "%s has no parameter %s", a->name, argv[k]); *eq = '='; return 2; }
        p.value[idx] = (float)atof(eq + 1);
        *eq = '=';
    }
    if (block < 1) block = 1;
    if (!(w = input(argv[0], keep, &own, err, errlen))) return 1;
    if (!keep && w->rate != (int)FX_DEVICE_RATE)
        fprintf(stderr, "fxrender: note: %s is %d Hz; the unit runs at %d Hz\n", argv[0], w->rate, (int)FX_DEVICE_RATE);
    out = malloc((w->frames ? w->frames : 1) * sizeof *out);
    state = malloc(a->state_bytes);
    if (!out || !state) { snprintf(err, errlen, "out of memory"); rc = 1; goto done; }
    a->reset(state, (float)w->rate);
    for (i = 0; i < w->frames; i += block)
        a->process(state, &p, w->data + i, out + i, w->frames - i < block ? w->frames - i : block);
    if (keep && !strcmp(argv[1], "-")) {                 /* serve mode: the samples back over the pipe */
        printf("ok %lu\n", (unsigned long)w->frames);
        fflush(stdout);
        if (fwrite(out, sizeof *out, w->frames, stdout) != w->frames) rc = 3;
        fflush(stdout);
    } else if (wav_write(argv[1], out, w->frames, w->rate)) { snprintf(err, errlen, "cannot write %s", argv[1]); rc = 1; }
done:
    if (w == &own) wav_free(&own);
    free(out);
    free(state);
    return rc;
}

static int set_env(char *kv)
{
    char *eq = strchr(kv, '=');
    if (!eq) return 1;
    *eq = 0;
#ifdef _WIN32
    return _putenv_s(kv, eq + 1) != 0;
#else
    return setenv(kv, eq + 1, 1) != 0;
#endif
}

static int serve(const FxAlgorithm *a)
{
    static char line[65536];
    char *av[256], err[256];
    int ac, k;
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    while (fgets(line, sizeof line, stdin)) {
        char *t = strtok(line, " \t\r\n");
        if (!t) continue;
        if (!strcmp(t, "env")) {
            char *kv = strtok(NULL, "\r\n");
            if (!kv || set_env(kv)) printf("err env\n");
            fflush(stdout);
            continue;
        }
        if (!strcmp(t, "quit")) break;
        if (strcmp(t, "run")) { printf("err unknown command %s\n", t); fflush(stdout); continue; }
        for (ac = 0; ac < 256 && (av[ac] = strtok(NULL, " \t\r\n")); ac++) ;
        if (ac < 2) printf("err run needs input and output\n");
        else if ((k = render_one(a, ac, av, 1, err, sizeof err)) == 3) return 1;   /* the pipe broke */
        else if (k) printf("err %s\n", err);
        else if (strcmp(av[1], "-")) printf("ok\n");
        fflush(stdout);
    }
    return 0;
}

int main(int argc, char **argv)
{
    const FxAlgorithm *a;
    char err[256];

    if (argc >= 2 && !strcmp(argv[1], "list")) {
        size_t n, j;
        const FxAlgorithm *const *all = fx_all(&n);
        for (j = 0; j < n; j++) printf("%s\t%s\n", all[j]->name, all[j]->display_name);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "describe")) {
        if (!(a = fx_find(argv[2]))) { fprintf(stderr, "fxrender: no effect %s\n", argv[2]); return 1; }
        describe(a);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "fixtures"))
        return fixtures(argv[2]);
    if (argc == 3 && !strcmp(argv[1], "serve")) {
        if (!(a = fx_find(argv[2]))) { fprintf(stderr, "fxrender: no effect %s\n", argv[2]); return 1; }
        return serve(a);
    }
    if (argc < 4) {
        fprintf(stderr, "usage: fxrender list | describe <effect> | fixtures <dir> |\n"
                        "       <effect> <in.wav> <out.wav> [id=value ...] [--block N]\n");
        return 2;
    }
    if (!(a = fx_find(argv[1]))) { fprintf(stderr, "fxrender: no effect %s\n", argv[1]); return 1; }
    if (render_one(a, argc - 2, argv + 2, 0, err, sizeof err)) { fprintf(stderr, "fxrender: %s\n", err); return 1; }
    return 0;
}
