/* la_twofold.c - Twofold (effects/twofold, the product build) on the light amp engine: the same output to the bit.
 *
 * Path: channel 1 (highpass, shelf, peak, bright shelf following Drive 1, x Drive 1) + channel 2 (bright shelf
 * following Drive 2, x Drive 2) -> Tone (a blend with a notch) -> Cut -> x Master x the sag's gain -> bass shelf
 * -> x the supply ceiling's inverse -> the lows squashed -> hard clip at +-1 (antiderivative anti-aliasing) -> x the
 * ceiling -> the bass shelf's inverse -> presence peak -> voicing (three biquads, a sample's delay, three more) ->
 * first-order lowpass -> x Ch Vol. Tick: the clip output's mean size sets the sag's gain and the supply ceiling.
 */
#include "lightamp.h"
#include "../twofold/twofold_consts.h"

/* as twofold.c has them (its product build: no TF_FIT) */
#define K_LC_B0  0.2531352639198303f
#define K_LC_B1  0.05567239597439766f
#define K_LC_P   0.6911923289299011f
#define K_LC_IT  0.1699923872947693f
#define K_BS_T   0.12159401178359985f
#define K_BS_DLO -0.13629284501075745f
#define K_BS_DHI -1.0356723070144653f
#define K_BS_R1  0.8915882110595703f
#define K_BS_A1  -0.7831764221191406f
#define K_BS_T1P 1.121593952178955f
#define K_BS_T1M -0.8784059882164001f
#define K_DH   0.3255058526992798f
#define K_HA   0.00021738445502705872f
#define K_HR   0.06449301540851593f
#define K_GINF 1.0697839260101318f

static const FxParamDesc PARAMS[] = {
    { "drive1",   "Drive 1",  FX_CONTINUOUS, 0.0f, 1.0f, 0.42f, "the darker channel", "immediate" },
    { "drive2",   "Drive 2",  FX_CONTINUOUS, 0.0f, 1.0f, 0.65f, "the brighter channel", "immediate" },
    { "tone",     "Tone",     FX_CONTINUOUS, 0.0f, 1.0f, 0.62f, "", "immediate" },
    { "cut",      "Cut",      FX_CONTINUOUS, 0.0f, 1.0f, 0.70f, "treble cut", "immediate" },
    { "presence", "Presence", FX_CONTINUOUS, 0.0f, 1.0f, 0.50f, "", "immediate" },
    { "chvol",    "Ch Vol",   FX_CONTINUOUS, 0.0f, 1.0f, 0.58f, "", "immediate" },
    { "master",   "Master",   FX_CONTINUOUS, 0.0f, 1.0f, 0.38f, "", "immediate" },
    { "sag",      "Sag",      FX_CONTINUOUS, 0.0f, 1.0f, 0.0f,  "", "immediate" },
};

enum {                                /* the pool */
    ONE, HALF, ZERO, N16, S1DB, S1C, S1S, S2DB, S2C, S2S, D1A, D1R, D1E, D1E1, D2A, D2R, D2E, D2E1, TNA, TNR, CTA, CTR,
    CTK, CTKC, PRA, PRR, PRG0, PRG1, PRAL, PRM2C, MSA, MSR, MSE, MSE1, MSU, GIN, GINF, CVA, CVR, CVE, CVE1, CVU, GOUT,
    IGINF, SAGK, BSDLO, BSDD, BST, BSR1, BSA1, BST1P, BST1M, LCB0, LCB1, LCP, LCIT, B, ENVK, DH, HA, HR
};
static const float POOL[] = {
    1.0f, 0.5f, 0.0f, 0.0625f, K_S1_DB, K_S1_C, K_S1_S, K_S2_DB, K_S2_C, K_S2_S, K_D1_A, K_D1_R, K_D1_E,
    1.0f - K_D1_E, K_D2_A, K_D2_R, K_D2_E, 1.0f - K_D2_E, K_TN_A, K_TN_R, K_CT_A, K_CT_R, K_CT_K, K_CT_KC, K_PR_A,
    K_PR_R, K_PR_G0, K_PR_G1, K_PR_AL, -2.0f * K_PR_C, K_MS_A, K_MS_R, K_MS_E, 1.0f - K_MS_E, K_MS_U, K_GIN, K_GINF,
    K_CV_A, K_CV_R, K_CV_E, 1.0f - K_CV_E, K_CV_U, K_GOUT, 1.0f / K_GINF, K_SAG_K, K_BS_DLO, K_BS_DHI - K_BS_DLO,
    K_BS_T, K_BS_R1, K_BS_A1, K_BS_T1P, K_BS_T1M, K_LC_B0, K_LC_B1, K_LC_P, K_LC_IT, K_B, K_ENV, K_DH, K_HA, K_HR
};

enum {                                /* the instance words */
    DRIVE1, DRIVE2, TONE, CUT, PRES, CHVOL, MASTER, SAG,
    S1, S2 = S1 + 5, G1 = S2 + 5, G2, TT, TT1, CB0, CB1, CA1, PKA, PB, GM = PB + 5, GC, SAGV, AT, SB0, SB1, R2, IB0,
    IB1, IA1, X0, X1, X2, X3, A,
    Z, VD = Z + 26, VLP, CT, LX, LY, SX, SY, IX, IY, W1, F1, ENV, SUM, GS, EH, IH, H, CNT,
    NWORDS
};
typedef char la_twofold_fits[NWORDS <= LA_M ? 1 : -1];

#define K(i) LA_K(i)
#define TAPER(dst, knob, a, r)                                                                  \
    { LA_MUL, X0, K(a), knob, 0, 0, 0 }, { LA_EXP, X0, X0, 0, 0, 0, 0 },                        \
    { LA_SUB, X0, X0, K(ONE), 0, 0, 0 }, { LA_MUL, dst, X0, K(r), 0, 0, 0 }

static const LaOp RESET[] = {
    { LA_MOV, W1, K(B), 0, 0, 0, 0 },
    { LA_ANTI, F1, K(B), K(ONE), K(HALF), 0, 0 },
    { LA_MOV, GS, K(ONE), 0, 0, 0, 0 }, { LA_MOV, IH, K(ONE), 0, 0, 0, 0 }, { LA_MOV, H, K(ONE), 0, 0, 0, 0 },
    { LA_END, 0, 0, 0, 0, 0, 0 }
};

static const LaOp KNOBS[] = {
    { LA_PW7, X0, DRIVE1, 0, 0, 0, K_PW1 }, { LA_MUL, X0, K(S1DB), X0, 0, 0, 0 },  /* the bright shelves */
    { LA_SHELF, S1, X0, K(S1C), K(S1S), 0, 0 },
    { LA_PW7, X0, DRIVE2, 0, 0, 0, K_PW2 }, { LA_MUL, X0, K(S2DB), X0, 0, 0, 0 },
    { LA_SHELF, S2, X0, K(S2C), K(S2S), 0, 0 },
    TAPER(X1, DRIVE1, D1A, D1R), { LA_MUL, X1, K(D1E1), X1, 0, 0, 0 }, { LA_ADD, G1, K(D1E), X1, 0, 0, 0 },
    TAPER(X1, DRIVE2, D2A, D2R), { LA_MUL, X1, K(D2E1), X1, 0, 0, 0 }, { LA_ADD, G2, K(D2E), X1, 0, 0, 0 },
    TAPER(TT, TONE, TNA, TNR), { LA_SUB, TT1, K(ONE), TT, 0, 0, 0 },               /* Tone */
    TAPER(X1, CUT, CTA, CTR), { LA_SUB, X1, K(ONE), X1, 0, 0, 0 },                 /* Cut */
    { LA_MUL, X1, K(CTK), X1, 0, 0, 0 },                                            /* rr */
    { LA_MUL, X2, K(CTKC), X1, 0, 0, 0 },                                           /* kz */
    { LA_ADD, X3, K(ONE), X1, 0, 0, 0 }, { LA_MUL, X3, K(CTKC), X3, 0, 0, 0 },     /* kp */
    { LA_ADD, X0, K(ONE), X3, 0, 0, 0 }, { LA_RCP, X0, X0, 0, 0, 0, 0 },           /* r */
    { LA_ADD, X1, K(ONE), X2, 0, 0, 0 }, { LA_MUL, CB0, X1, X0, 0, 0, 0 },
    { LA_SUB, X1, K(ONE), X2, 0, 0, 0 }, { LA_MUL, CB1, X1, X0, 0, 0, 0 },
    { LA_SUB, X1, K(ONE), X3, 0, 0, 0 }, { LA_MUL, CA1, X1, X0, 0, 0, 0 },
    TAPER(X1, PRES, PRA, PRR), { LA_MUL, X1, K(PRG1), X1, 0, 0, 0 },               /* the presence peak */
    { LA_ADD, X1, K(PRG0), X1, 0, 0, 0 }, { LA_EXP, PKA, X1, 0, 0, 0, 0 },
    { LA_PEAK, PB, PKA, K(PRAL), K(PRM2C), 0, 0 },
    TAPER(X1, MASTER, MSA, MSR), { LA_MUL, X1, K(MSE1), X1, 0, 0, 0 },             /* Master */
    { LA_ADD, X1, K(MSE), X1, 0, 0, 0 }, { LA_MUL, X1, X1, K(MSU), 0, 0, 0 },
    { LA_MUL, X1, X1, K(GIN), 0, 0, 0 }, { LA_MUL, GM, X1, K(GINF), 0, 0, 0 },
    TAPER(X1, CHVOL, CVA, CVR), { LA_MUL, X1, K(CVE1), X1, 0, 0, 0 },              /* Ch Vol */
    { LA_ADD, X1, K(CVE), X1, 0, 0, 0 }, { LA_MUL, X1, X1, K(CVU), 0, 0, 0 },
    { LA_MUL, X1, X1, K(GOUT), 0, 0, 0 }, { LA_MUL, GC, X1, K(IGINF), 0, 0, 0 },
    { LA_MUL, SAGV, K(SAGK), SAG, 0, 0, 0 },                                        /* Sag */
    { LA_MUL, X0, K(BSDD), DRIVE2, 0, 0, 0 }, { LA_ADD, X0, K(BSDLO), X0, 0, 0, 0 },   /* the bass shelf: A t */
    { LA_EXP, X0, X0, 0, 0, 0, 0 }, { LA_MUL, AT, X0, K(BST), 0, 0, 0 },
    { LA_ADD, X0, AT, K(ONE), 0, 0, 0 }, { LA_MUL, SB0, X0, K(BSR1), 0, 0, 0 },
    { LA_SUB, X1, AT, K(ONE), 0, 0, 0 }, { LA_MUL, SB1, X1, K(BSR1), 0, 0, 0 },
    { LA_RCP, R2, X0, 0, 0, 0, 0 },
    { LA_MUL, IB0, K(BST1P), R2, 0, 0, 0 }, { LA_MUL, IB1, K(BST1M), R2, 0, 0, 0 },
    { LA_MUL, IA1, X1, R2, 0, 0, 0 },
    { LA_END, 0, 0, 0, 0, 0, 0 }
};

static const LaOp TICK[] = {
    { LA_MUL, A, SUM, K(N16), 0, 0, 0 },
    { LA_SUB, X0, A, ENV, 0, 0, 0 }, { LA_MUL, X0, K(ENVK), X0, 0, 0, 0 }, { LA_ADD, ENV, ENV, X0, 0, 0, 0 },
    { LA_SGT, X1, A, EH, K(HA), K(HR), 0 },                                         /* supply sag */
    { LA_SUB, X0, A, EH, 0, 0, 0 }, { LA_MUL, X0, X1, X0, 0, 0, 0 }, { LA_ADD, EH, EH, X0, 0, 0, 0 },
    { LA_MOV, SUM, K(ZERO), 0, 0, 0, 0 },
    { LA_MUL, X0, SAGV, ENV, 0, 0, 0 }, { LA_ADD, X0, K(ONE), X0, 0, 0, 0 }, { LA_RCP, GS, X0, 0, 0, 0, 0 },
    { LA_MUL, X0, K(DH), EH, 0, 0, 0 }, { LA_ADD, IH, K(ONE), X0, 0, 0, 0 }, { LA_RCP, H, IH, 0, 0, 0, 0 },
    { LA_END, 0, 0, 0, 0, 0, 0 }
};

static const LaStage CHAIN[] = {
    { LA_S_BQ, 0, 0, 1, K_C1HP_B, K_C1HP_A, Z + 0, { 0, 0, 0, 0, 0, 0 } },        /* channel 1 */
    { LA_S_BQ, 1, 0, 1, K_C1HS_B, K_C1HS_A, Z + 2, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 1, 0, 1, K_C1PK_B, K_C1PK_A, Z + 4, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 1, 0, 1, 0, 0, Z + 6, { S1, 0, 0, 0, 0, 0 } },
    { LA_S_GAIN, 1, 0, 1, 0, 0, 0, { G1, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 2, 0, 0, Z + 8, { S2, 0, 0, 0, 0, 0 } },                     /* channel 2 */
    { LA_S_GAIN, 2, 0, 2, 0, 0, 0, { G2, 0, 0, 0, 0, 0 } },
    { LA_S_ADD, 1, 2, 0, 0, 0, 0, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BLENDBQ, 0, 0, 0, K_TONE_B, K_TONE_A, Z + 10, { TT, TT1, 0, 0, 0, 0 } },  /* Tone */
    { LA_S_TDF1, 0, 0, 0, 0, 0, CT, { CB0, CB1, CA1, 0, 0, 0 } },                 /* Cut */
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { GM, 0, 0, 0, 0, 0 } },
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { GS, 0, 0, 0, 0, 0 } },
    { LA_S_DF1, 0, 0, 0, 0, 0, SX, { SB0, SB1, K(BSA1), 0, 0, 0 } },              /* the bass shelf */
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { IH, 0, 0, 0, 0, 0 } },
    { LA_S_SOFTLO, 0, 0, 0, 0, 0, LX, { K(LCB0), K(LCB1), K(LCP), K(LCIT), 0, 0 } },
    { LA_S_HCLIP, 0, 0, 0, 0, 0, W1, { K(ONE), K(HALF), K(B), CNT, SUM, 0 } },
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { H, 0, 0, 0, 0, 0 } },                         /* the ceiling */
    { LA_S_DF1, 0, 0, 0, 0, 0, IX, { IB0, IB1, IA1, 0, 0, 0 } },                  /* the shelf's inverse */
    { LA_S_BQ, 0, 0, 0, 0, 0, Z + 12, { PB, 0, 0, 0, 0, 0 } },                    /* Presence */
    { LA_S_BQ, 0, 0, 0, K_P0_B, K_P0_A, Z + 14, { 0, 0, 0, 0, 0, 0 } },           /* voicing */
    { LA_S_BQ, 0, 0, 0, K_P1_B, K_P1_A, Z + 16, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_P2_B, K_P2_A, Z + 18, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_DELAY1, 0, 0, 0, 0, 0, VD, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_P3_B, K_P3_A, Z + 20, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_P4_B, K_P4_A, Z + 22, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_P5_B, K_P5_A, Z + 24, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_TDF1, 0, 0, 0, K_P6_B, K_P6_A, VLP, { 0, 0, 0, 0, 0, 0 } },            /* its lowpass */
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { GC, 0, 0, 0, 0, 0 } },
    { LA_S_END, 0, 0, 0, 0, 0, 0, { 0, 0, 0, 0, 0, 0 } }
};

static const LaModel MODEL = { PARAMS, 8, POOL, RESET, KNOBS, TICK, CHAIN, 0, NWORDS, (int)(sizeof POOL / sizeof POOL[0]) };
LA_ALGORITHM(fx_la_twofold, "la_twofold", "Twofold (engine)", MODEL, PARAMS, 8);
