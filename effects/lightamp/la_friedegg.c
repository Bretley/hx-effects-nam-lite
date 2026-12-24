/* la_friedegg.c - Fried Egg (effects/friedegg) on the light amp engine: the same output to the bit.
 *
 * Path: pre biquad -> soft clip (exact antiderivative form) -> x Drive -> interstage biquad -> hard clip at +-1
 * (antiderivative anti-aliasing) -> five voicing biquads -> tone stack -> presence shelf -> presence peak -> x Ch Vol
 * x Master x level -> x the sag's level -> low shelf. Tick: the clip envelope sets the low shelf and the level.
 */
#include "lightamp.h"
#include "../friedegg/friedegg_consts.h"

#define K_LN10_20 0.115129255f
#define K_ENV    0.0327839479f

static const FxParamDesc PARAMS[] = {
    { "drive",    "Drive",    FX_CONTINUOUS, 0.0f, 1.0f, 0.53f, "-5 dB .. +63 dB between the clips", "immediate" },
    { "bass",     "Bass",     FX_CONTINUOUS, 0.0f, 1.0f, 0.48f, "", "immediate" },
    { "mid",      "Mid",      FX_CONTINUOUS, 0.0f, 1.0f, 0.55f, "", "immediate" },
    { "treble",   "Treble",   FX_CONTINUOUS, 0.0f, 1.0f, 0.61f, "", "immediate" },
    { "presence", "Presence", FX_CONTINUOUS, 0.0f, 1.0f, 0.58f, "-5 .. +4.5 dB above 2.8 kHz", "immediate" },
    { "chvol",    "Ch Vol",   FX_CONTINUOUS, 0.0f, 1.0f, 0.85f, "", "immediate" },
    { "master",   "Master",   FX_CONTINUOUS, 0.0f, 1.0f, 0.52f, "", "immediate" },
    { "sag",      "Sag",      FX_CONTINUOUS, 0.0f, 1.0f, 0.5f,  "low cut when pushed", "immediate" },
};

enum {                                /* the pool */
    ONE, HALF, ZERO, TWO, N16, TAPM, RAM, TAPL, RAL, DRV0, DRVS, DRVA, DRVR, P58, INV58, INV42, LOS, LOP, LOG_, HIS,
    HIP, HIG, PRSK, PRSR, PRSA1, PPKAL, PPKM2C, OUTN, CHVA, CHVB, CHVK, MSTA, MSTB, MSTK, P52, MLSK, SHS, SHG, SLS, SLG,
    LSK, LSR, LSA1, LB0R, LB1R, B1, B2, ENVK
};
static const float POOL[] = {
    1.0f, 0.5f, 0.0f, 2.0f, 0.0625f, K_TAP_M, K_RA_M, K_TAP_L, K_RA_L, K_DRV0, K_DRVS, K_DRVA, K_DRVR, 0.58f,
    1.72413793f, 2.38095238f, K_PRS_LO_S, K_PRS_LO_P, K_PRS_LO_G, K_PRS_HI_S, K_PRS_HI_P, K_PRS_HI_G, K_PRS_K, K_PRS_R,
    -(K_PRS_R * (K_PRS_K - 1.0f)), K_PPK_AL, -2.0f * K_PPK_C, K_OUT, K_CHV_A, K_CHV_B, K_CHV_K, K_MST_A, K_MST_B,
    K_MST_K, 0.52f, K_MLS, K_SAG_HI_S, K_SAG_HI_G, K_SAG_LO_S, K_SAG_LO_G, K_LS_K, K_LS_R,
    -(K_LS_R * (K_LS_K - 1.0f)), (1.0f + K_LS_K) * K_LS_R, (1.0f - K_LS_K) * K_LS_R, K_B1, K_B2, K_ENV
};

enum {                                /* the instance words */
    DRIVE, BASS, MID, TREBLE, PRES, CHVOL, MASTER, SAG,
    T, MM, LL, TS, TB = TS + 6, GD = TB + 7, ULO, UHI, PS, PP, PG, PB0, PB1, PKA, PK, GC = PK + 5, MLS, SGS, SGG,
    X0, X1, X2, X3, E, G,
    S_PRE, S_U1 = S_PRE + 2, S_Q1, S_C1, S_MID, S_W1 = S_MID + 2, S_F1, S_V, S_T = S_V + 10, S_PS = S_T + 3, S_PK,
    S_LS = S_PK + 2, LB0, LB1, LG, ENV, CNT, SUM,
    NWORDS
};
typedef char la_friedegg_fits[NWORDS <= LA_M ? 1 : -1];

#define K(i) LA_K(i)
static const LaOp RESET[] = {
    { LA_MOV, S_U1, K(B1), 0, 0, 0, 0 },                                    /* clip 1 at rest */
    { LA_MUL, X0, K(B1), K(B1), 0, 0, 0 }, { LA_ADD, X0, K(ONE), X0, 0, 0, 0 },
    { LA_RSQ, X1, X0, 0, 0, 0, 0 }, { LA_MUL, S_Q1, X0, X1, 0, 0, 0 },
    { LA_ADD, X2, K(B1), K(B1), 0, 0, 0 }, { LA_ADD, X3, S_Q1, S_Q1, 0, 0, 0 },
    { LA_RCP, X3, X3, 0, 0, 0, 0 }, { LA_MUL, S_C1, X2, X3, 0, 0, 0 },
    { LA_MOV, S_W1, K(B2), 0, 0, 0, 0 },                                    /* clip 2 at rest */
    { LA_ANTI, S_F1, K(B2), K(ONE), K(HALF), 0, 0 },
    { LA_MOV, LB0, K(LB0R), 0, 0, 0, 0 }, { LA_MOV, LB1, K(LB1R), 0, 0, 0, 0 },   /* a flat low shelf */
    { LA_MOV, LG, K(ONE), 0, 0, 0, 0 },
    { LA_END, 0, 0, 0, 0, 0, 0 }
};

static const LaOp KNOBS[] = {
    { LA_CL01, T, TREBLE, 0, 0, 0, 0 },                                     /* the tone stack */
    { LA_MUL, X0, K(TAPM), MID, 0, 0, 0 }, { LA_EXP, X0, X0, 0, 0, 0, 0 },
    { LA_SUB, X0, X0, K(ONE), 0, 0, 0 }, { LA_MUL, X0, X0, K(RAM), 0, 0, 0 }, { LA_CL01, MM, X0, 0, 0, 0, 0 },
    { LA_MUL, X0, K(TAPL), BASS, 0, 0, 0 }, { LA_EXP, X0, X0, 0, 0, 0, 0 },
    { LA_SUB, X0, X0, K(ONE), 0, 0, 0 }, { LA_MUL, X0, X0, K(RAL), 0, 0, 0 }, { LA_CL01, LL, X0, 0, 0, 0, 0 },
    { LA_POLY8, TS + 0, T, MM, LL, 0, K_T_B1 }, { LA_POLY8, TS + 1, T, MM, LL, 0, K_T_B2 },
    { LA_POLY8, TS + 2, T, MM, LL, 0, K_T_B3 }, { LA_POLY8, TS + 3, T, MM, LL, 0, K_T_A1 },
    { LA_POLY8, TS + 4, T, MM, LL, 0, K_T_A2 }, { LA_POLY8, TS + 5, T, MM, LL, 0, K_T_A3 },
    { LA_TONE3, TB, TS, 0, 0, 0, 0 },
    { LA_MUL, X0, K(DRVA), DRIVE, 0, 0, 0 }, { LA_EXP, X0, X0, 0, 0, 0, 0 },       /* drive */
    { LA_SUB, X0, X0, K(ONE), 0, 0, 0 }, { LA_MUL, X0, X0, K(DRVR), 0, 0, 0 },
    { LA_MUL, X0, K(DRVS), X0, 0, 0, 0 }, { LA_ADD, X0, K(DRV0), X0, 0, 0, 0 }, { LA_EXP, GD, X0, 0, 0, 0, 0 },
    { LA_SUB, X0, K(P58), PRES, 0, 0, 0 }, { LA_MUL, ULO, X0, K(INV58), 0, 0, 0 },  /* presence: from 0.58 each way */
    { LA_SUB, X0, PRES, K(P58), 0, 0, 0 }, { LA_MUL, UHI, X0, K(INV42), 0, 0, 0 },
    { LA_MUL, X0, K(LOS), ULO, 0, 0, 0 }, { LA_MUL, X1, K(HIS), UHI, 0, 0, 0 },
    { LA_SLT, PS, PRES, K(P58), X0, X1, 0 },
    { LA_MUL, X0, K(LOP), ULO, 0, 0, 0 }, { LA_MUL, X1, K(HIP), UHI, 0, 0, 0 },
    { LA_SLT, PP, PRES, K(P58), X0, X1, 0 },
    { LA_MUL, X0, K(LOG_), ULO, 0, 0, 0 }, { LA_MUL, X1, K(HIG), UHI, 0, 0, 0 },
    { LA_SLT, PG, PRES, K(P58), X0, X1, 0 },
    { LA_EXP, X0, PS, 0, 0, 0, 0 }, { LA_MUL, X1, X0, K(PRSK), 0, 0, 0 },          /* its shelf */
    { LA_ADD, X2, K(ONE), X1, 0, 0, 0 }, { LA_MUL, PB0, X2, K(PRSR), 0, 0, 0 },
    { LA_SUB, X2, K(ONE), X1, 0, 0, 0 }, { LA_MUL, PB1, X2, K(PRSR), 0, 0, 0 },
    { LA_EXP, PKA, PP, 0, 0, 0, 0 }, { LA_PEAK, PK, PKA, K(PPKAL), K(PPKM2C), 0, 0 },   /* its peak */
    { LA_MUL, X0, K(CHVK), CHVOL, 0, 0, 0 }, { LA_EXP, X0, X0, 0, 0, 0, 0 },       /* the output level */
    { LA_SUB, X0, K(ONE), X0, 0, 0, 0 }, { LA_MUL, X0, K(CHVB), X0, 0, 0, 0 },
    { LA_MUL, X1, K(MSTK), MASTER, 0, 0, 0 }, { LA_EXP, X1, X1, 0, 0, 0, 0 },
    { LA_SUB, X1, K(ONE), X1, 0, 0, 0 }, { LA_MUL, X1, K(MSTB), X1, 0, 0, 0 },
    { LA_ADD, X2, K(OUTN), PG, 0, 0, 0 }, { LA_ADD, X2, X2, K(CHVA), 0, 0, 0 },
    { LA_ADD, X2, X2, X0, 0, 0, 0 }, { LA_ADD, X2, X2, K(MSTA), 0, 0, 0 },
    { LA_ADD, X2, X2, X1, 0, 0, 0 }, { LA_EXP, GC, X2, 0, 0, 0, 0 },
    { LA_SUB, X0, MASTER, K(P52), 0, 0, 0 }, { LA_MUL, X0, K(MLSK), X0, 0, 0, 0 },  /* Master's body above 0.52 */
    { LA_SGT, MLS, MASTER, K(P52), X0, K(ZERO), 0 },
    { LA_SUB, X0, SAG, K(HALF), 0, 0, 0 }, { LA_SUB, X1, K(HALF), SAG, 0, 0, 0 },  /* Sag: from 0.5 each way */
    { LA_MUL, X2, K(SHS), X0, 0, 0, 0 }, { LA_MUL, X3, K(SLS), X1, 0, 0, 0 },
    { LA_SGT, SGS, SAG, K(HALF), X2, X3, 0 },
    { LA_MUL, X2, K(SHG), X0, 0, 0, 0 }, { LA_MUL, X3, K(SLG), X1, 0, 0, 0 },
    { LA_SGT, SGG, SAG, K(HALF), X2, X3, 0 },
    { LA_END, 0, 0, 0, 0, 0, 0 }
};

static const LaOp TICK[] = {
    { LA_MUL, X0, CNT, K(N16), 0, 0, 0 }, { LA_SUB, X0, X0, ENV, 0, 0, 0 },
    { LA_MUL, X0, K(ENVK), X0, 0, 0, 0 }, { LA_ADD, ENV, ENV, X0, 0, 0, 0 },
    { LA_MOV, CNT, K(ZERO), 0, 0, 0, 0 },
    { LA_MUL, E, ENV, K(TWO), 0, 0, 0 }, { LA_MINC, E, E, K(ONE), 0, 0, 0 },
    { LA_MUL, X0, SGS, E, 0, 0, 0 }, { LA_ADD, X0, MLS, X0, 0, 0, 0 }, { LA_EXP, G, X0, 0, 0, 0, 0 },
    { LA_ADD, X0, G, K(LSK), 0, 0, 0 }, { LA_MUL, LB0, X0, K(LSR), 0, 0, 0 },
    { LA_SUB, X0, G, K(LSK), 0, 0, 0 }, { LA_MUL, LB1, X0, K(LSR), 0, 0, 0 },
    { LA_MUL, X0, SGG, E, 0, 0, 0 }, { LA_EXP, LG, X0, 0, 0, 0, 0 },
    { LA_END, 0, 0, 0, 0, 0, 0 }
};

static const LaStage CHAIN[] = {
    { LA_S_BQ, 0, 0, 0, K_PRE_B, K_PRE_A, S_PRE, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_SOFTQ, 0, 0, 0, 0, 0, S_U1, { K(B1), 0, 0, 0, 0, 0 } },
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { GD, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_MID_B, K_MID_A, S_MID, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_HCLIP, 0, 0, 0, 0, 0, S_W1, { K(ONE), K(HALF), K(B2), CNT, SUM, 0 } },
    { LA_S_BQ, 0, 0, 0, K_V0_B, K_V0_A, S_V + 0, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_V1_B, K_V1_A, S_V + 2, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_V2_B, K_V2_A, S_V + 4, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_V3_B, K_V3_A, S_V + 6, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, K_V4_B, K_V4_A, S_V + 8, { 0, 0, 0, 0, 0, 0 } },
    { LA_S_TDF3, 0, 0, 0, 0, 0, S_T, { TB, 0, 0, 0, 0, 0 } },
    { LA_S_TDF1, 0, 0, 0, 0, 0, S_PS, { PB0, PB1, K(PRSA1), 0, 0, 0 } },
    { LA_S_BQ, 0, 0, 0, 0, 0, S_PK, { PK, 0, 0, 0, 0, 0 } },
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { GC, 0, 0, 0, 0, 0 } },
    { LA_S_GAIN, 0, 0, 0, 0, 0, 0, { LG, 0, 0, 0, 0, 0 } },
    { LA_S_TDF1, 0, 0, 0, 0, 0, S_LS, { LB0, LB1, K(LSA1), 0, 0, 0 } },
    { LA_S_END, 0, 0, 0, 0, 0, 0, { 0, 0, 0, 0, 0, 0 } }
};

static const LaModel MODEL = { PARAMS, 8, POOL, RESET, KNOBS, TICK, CHAIN, 0, NWORDS, (int)(sizeof POOL / sizeof POOL[0]) };
LA_ALGORITHM(fx_la_friedegg, "la_friedegg", "Fried Egg (engine)", MODEL, PARAMS, 8);
