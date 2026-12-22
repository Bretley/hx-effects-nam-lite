/* demo_bassguy - renders Bass Guy's demo lines and checks its tuning (no hardware). usage: demo_bassguy OUTDIR */
#include "bassguy.h"
#include "../common/wav.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t fb(float f) { uint32_t u; memcpy(&u, &f, sizeof u); return u; }

static uint32_t ST(int note, int gate, int vel, int art)
{
    if (!note) return 0;
    if (art == 8) return ST(note, gate, vel, 0) | BG_TIE;
    if (art == 9) return ST(note, gate, vel, BG_ART_VIBRATO) | BG_TIE;
    return (uint32_t)note | (uint32_t)(gate - 1) << BG_GATE_SHIFT | (uint32_t)vel << BG_VEL_SHIFT | (uint32_t)art << BG_ART_SHIFT;
}

static void bank1(uint32_t *w, const uint32_t *steps, int n, int patch)
{
    const float S = 1.0f / 2097152.0f;
    const uint8_t *v = bassguy_builtin(patch);
    int j;
    memset(w, 0, 2048 * 4);
    w[0] = fb(0.5f); w[1] = fb(-0.5f); w[2] = fb(7.0f); w[3] = fb(1.0f); w[4] = fb(0.5f);
    w[BG_DIR] = fb((float)n * S);
    for (j = 0; j < BG_NSET; j++) w[BG_PATCH0 + j] = fb((float)v[j] * S);
    for (j = 0; j < n; j++) w[BG_STEPS + j] = fb((float)steps[j] * S);
}

static void render(const uint32_t *bank, float bpm, float drive, float *y, size_t n)
{
    static BassGuyState s;
    FxParams p;
    float *x = calloc(n, sizeof *x);
    size_t i;
    fx_defaults(&fx_bassguy, &p);
    p.value[BG_TIME] = 60.0f / bpm;
    p.value[BG_DRIVEK] = drive;
    fx_bassguy.reset(&s, 48000.0f);
    bassguy_set_user_slot(&s, bank);
    for (i = 0; i < n; i += 16) fx_bassguy.process(&s, &p, x + i, y + i, n - i < 16 ? n - i : 16);
    free(x);
}

/* the fundamental by normalised autocorrelation over [a, a + len) (a decaying note biases a plain one sharp) */
static double ncorr(const float *y, size_t a, size_t len, int lag)
{
    double c = 0, e0 = 0, e1 = 0; size_t i;
    for (i = 0; i < len; i++) { double u = y[a + i], v = y[a + i + (size_t)lag]; c += u * v; e0 += u * u; e1 += v * v; }
    return c / sqrt(e0 * e1 + 1e-30);
}

static double pitch(const float *y, size_t a, size_t len, double lo, double hi)
{
    int lag, best = 0, l0 = (int)(48000.0 / hi), l1 = (int)(48000.0 / lo);
    double bv = -2, r0, r1, r2;
    for (lag = l0; lag <= l1; lag++) { double c = ncorr(y, a, len, lag); if (c > bv) { bv = c; best = lag; } }
    r0 = ncorr(y, a, len, best - 1); r1 = bv; r2 = ncorr(y, a, len, best + 1);
    return 48000.0 / (best + 0.5 * (r0 - r2) / (r0 - 2 * r1 + r2));
}

/* fit OUT.wav BPM v0..v15: one C1 held for 1.15 s at 100 BPM, as the clean sample, with a patch */
static int fit(int argc, char **argv)
{
    static uint32_t bank[2048], st[32];
    const float S = 1.0f / 2097152.0f;
    size_t n = (size_t)(48000 * 3);
    float *y = malloc(n * sizeof *y);
    int k;
    if (argc < 4 + BG_NSET) return 2;
    memset(st, 0, sizeof st);
    for (k = 0; k < 7; k++) st[k] = ST(24, 16, 0, 8);    /* one C1 held 1.15 s at 100 BPM, then released */
    st[7] = ST(24, 11, 0, 0);
    bank1(bank, st, 24, 0);
    for (k = 0; k < BG_NSET; k++) bank[BG_PATCH0 + k] = fb((float)atoi(argv[4 + k]) * S);
    render(bank, (float)atof(argv[3]), 0.5f, y, n);
    wav_write(argv[2], y, n, 48000);
    free(y);
    return 0;
}

int main(int argc, char **argv)
{
    static uint32_t bank[2048];
    char path[512];
    const char *dir;
    if (argc > 1 && !strcmp(argv[1], "fit")) return fit(argc, argv);
    dir = argc > 1 ? argv[1] : "out";
    size_t n = (size_t)(48000 * 10);
    float *y = malloc(n * sizeof *y);
    int p, k, bad = 0;
    /* a two-bar line at 100 BPM (32 sixteenths), in notes of (note, sixteenths, velocity, articulation); a note
       longer than a step is held by slides to the same note, and ends at 7/8 of its last step */
    static const int NOTES[][4] = {
        {28,2,0,0},{28,2,1,0},{28,2,0,0},{40,1,2,0},{28,1,0,BG_ART_GHOST},
        {35,2,0,0},{35,2,1,0},{38,1,0,BG_ART_SLIDE},{40,3,2,0},
        {33,2,0,0},{33,2,1,0},{33,1,0,0},{33,1,0,BG_ART_MUTE},{35,1,0,0},{36,1,0,BG_ART_HAMMER},
        {31,4,2,BG_ART_VIBRATO},{30,2,0,0},{31,1,0,BG_ART_SLIDE},{28,1,0,0},
    };
    uint32_t line[32];
    int q = 0, j;
    for (k = 0; k < (int)(sizeof NOTES / sizeof NOTES[0]); k++)
        for (j = 0; j < NOTES[k][1]; j++) {
            int last = j == NOTES[k][1] - 1, art = NOTES[k][3];
            if (!last) line[q++] = ST(NOTES[k][0], 16, NOTES[k][2], art == BG_ART_VIBRATO ? 9 : 8);
            else line[q++] = ST(NOTES[k][0], art == BG_ART_SLIDE ? 16 : 14, NOTES[k][2], art);
        }
    if (q != 32) { printf("the line is %d steps\n", q); return 1; }
    /* held notes for the sound itself: E1, A1, D2 (and a fretted G2) four beats each at 60 BPM */
    uint32_t held[16];
    for (k = 0; k < 16; k++) held[k] = ST(k < 4 ? 28 : k < 8 ? 33 : k < 12 ? 38 : 43, k % 4 == 3 ? 12 : 16, 0, k % 4 == 3 ? 0 : 8);
    for (p = 0; p < BASSGUY_BUILTINS; p++) {
        uint32_t L[64];
        for (k = 0; k < 64; k++) L[k] = line[k % 32];
        bank1(bank, L, 64, p);
        render(bank, 100.0f, 0.5f, y, n);
        snprintf(path, sizeof path, "%s/bassguy_line_%d_%s.wav", dir, p + 1, bassguy_builtin_name(p));
        wav_write(path, y, n, 48000);
        bank1(bank, held, 16, p);
        render(bank, 15.0f, 0.5f, y, (size_t)(48000 * 16));
        snprintf(path, sizeof path, "%s/bassguy_notes_%d_%s.wav", dir, p + 1, bassguy_builtin_name(p));
        wav_write(path, y, (size_t)(48000 * 16), 48000);
        {
            double pk = 0; size_t i; for (i = 0; i < n; i++) if (fabs(y[i]) > pk) pk = fabs(y[i]);
            printf("%-8s peak %.3f\n", bassguy_builtin_name(p), pk);
        }
    }
    /* tuning: a long note each, the Finger patch, after the pluck's pitch settle */
    for (k = 23; k <= 60; k += 3) {
        uint32_t one[8] = { ST(k, 16, 0, 8), ST(k, 16, 0, 8), ST(k, 16, 0, 8), ST(k, 16, 0, 8), ST(k, 16, 0, 8),
                            ST(k, 16, 0, 8), ST(k, 16, 0, 8), ST(k, 16, 0, 0) };
        double f0 = 440.0 * pow(2.0, (k - 69) / 12.0), f, cents;
        bank1(bank, one, 8, 0);
        render(bank, 30.0f, 0.0f, y, 48000 * 4);                 /* held 4 s: measured 2.5 .. 2.7 s in, settled */
        f = pitch(y, 120000, 9600, f0 * 0.8, f0 * 1.25);
        cents = 1200.0 * log2(f / f0);
        printf("note %2d  %7.2f Hz  measured %7.2f  %+.1f cents\n", k, f0, f, cents);
        if (fabs(cents) > 5.0) bad++;
    }
    if (bad) printf("TUNING: %d notes off by more than 5 cents\n", bad); else printf("TUNING ALL OK\n");
    free(y);
    return bad != 0;
}
