/* lightamp.c - the light amp engine (reference): the programs' interpreter and the stages. See lightamp.h. */
#include "lightamp.h"
#include "../cleanface/cleanface.h"           /* cf_recip */
#include "../geiger/geiger.h"                 /* geiger_exp */

#include <string.h>

float la_rsqrt(float a)                       /* integer seed, two Newton steps (as fe_rsqrt and Twofold's) */
{
    uint32_t b;
    float r, h = 0.5f * a;
    memcpy(&b, &a, 4);
    b = 0x5F3759DFu - (b >> 1);
    memcpy(&r, &b, 4);
    r = r * (1.5f - h * (r * r));
    r = r * (1.5f - h * (r * r));
    return r;
}

static float anti(float u, float k, float h)  /* the hard clip's antiderivative: clip level k, h = 0.5 k k */
{
    float a = u < 0.0f ? -u : u;
    return a <= k ? 0.5f * u * u : k * a - h;
}

/* ---------------------------------------------------------------- the programs */

#define V(x) ((x) >= 0 ? m[(x)] : pool[-1 - (x)])

static void run(const LaOp *o, float *m, const float *pool)
{
    for (; o->op != LA_END; o++) {
        float a = o->op == LA_TONE3 ? 0.0f : V(o->a);
        switch (o->op) {
        case LA_MOV: m[o->d] = a; break;
        case LA_ADD: m[o->d] = a + V(o->b); break;
        case LA_SUB: m[o->d] = a - V(o->b); break;
        case LA_MUL: m[o->d] = a * V(o->b); break;
        case LA_EXP: m[o->d] = geiger_exp(a); break;
        case LA_RCP: m[o->d] = cf_recip(a); break;
        case LA_RSQ: m[o->d] = la_rsqrt(a); break;
        case LA_CL01: m[o->d] = a < 0.0001f ? 0.0001f : a > 0.9999f ? 0.9999f : a; break;
        case LA_MINC: { float b = V(o->b); m[o->d] = a > b ? b : a; break; }
        case LA_SGT: m[o->d] = a > V(o->b) ? V(o->c) : V(o->e); break;
        case LA_SLT: m[o->d] = a < V(o->b) ? V(o->c) : V(o->e); break;
        case LA_ANTI: m[o->d] = anti(a, V(o->b), V(o->c)); break;
        case LA_POLY8: {
            const float *k = o->p;
            float t = a, mm = V(o->b), l = V(o->c);
            m[o->d] = k[0] + k[1] * t + k[2] * mm + k[3] * l + k[4] * (mm * mm) + k[5] * (l * mm) + k[6] * (t * mm)
                      + k[7] * (t * l);
            break;
        }
        case LA_PW7: {
            const float *c = o->p;
            float d = a;
            m[o->d] = c[0] + d * (c[1] + d * (c[2] + d * (c[3] + d * (c[4] + d * (c[5] + d * c[6])))));
            break;
        }
        case LA_TONE3: {
            const float *s = m + o->a;
            float b1 = s[0], b2 = s[1], b3 = s[2], a1 = s[3], a2 = s[4], a3 = s[5], ra, *r = m + o->d;
            ra = cf_recip(1.0f + a1 + a2 + a3);
            r[0] = (b1 + b2 + b3) * ra;
            r[1] = (b1 - b2 - 3.0f * b3) * ra;
            r[2] = (-b1 - b2 + 3.0f * b3) * ra;
            r[3] = (-b1 + b2 - b3) * ra;
            r[4] = (3.0f + a1 - a2 - 3.0f * a3) * ra;
            r[5] = (3.0f - a1 - a2 + 3.0f * a3) * ra;
            r[6] = (1.0f - a1 + a2 - a3) * ra;
            break;
        }
        case LA_SHELF: {
            float g = a, c = V(o->b), s = V(o->c), *r = m + o->d;
            float A = geiger_exp(g), sq = geiger_exp(0.5f * g) * s, pp = A + 1.0f, mm = A - 1.0f, rr;
            rr = cf_recip(pp - mm * c + sq);
            r[0] = A * (pp + mm * c + sq) * rr;
            r[1] = -2.0f * A * (mm + pp * c) * rr;
            r[2] = A * (pp + mm * c - sq) * rr;
            r[3] = 2.0f * (mm - pp * c) * rr;
            r[4] = (pp - mm * c - sq) * rr;
            break;
        }
        case LA_PEAK: {
            float A = a, al0 = V(o->b), m2c = V(o->c), *r = m + o->d;
            float ia = cf_recip(A), al = al0 * A, bl = al0 * ia, r0 = cf_recip(1.0f + bl);
            r[0] = (1.0f + al) * r0;
            r[1] = m2c * r0;
            r[2] = (1.0f - al) * r0;
            r[3] = r[1];
            r[4] = (1.0f - bl) * r0;
            break;
        }
        default: break;
        }
    }
}

/* ---------------------------------------------------------------- the stages */

static void stage(const LaStage *g, float *m, const float *pool, float (*buf)[LA_TICK], size_t n)
{
    const float *x = buf[g->src];
    float *y = buf[g->dst], *s = m + g->st;
    size_t i;
    switch (g->kind) {
    case LA_S_GAIN: {
        float k = V(g->o[0]);
        for (i = 0; i < n; i++) y[i] = x[i] * k;
        break;
    }
    case LA_S_ADD: {
        const float *x2 = buf[g->src2];
        for (i = 0; i < n; i++) y[i] = x[i] + x2[i];
        break;
    }
    case LA_S_TDF1: {
        float b0 = g->cb ? g->cb[0] : V(g->o[0]), b1 = g->cb ? g->cb[1] : V(g->o[1]), a1 = g->ca ? g->ca[0] : V(g->o[2]);
        for (i = 0; i < n; i++) {
            float u = x[i], v = b0 * u + s[0];
            s[0] = b1 * u - a1 * v;
            y[i] = v;
        }
        break;
    }
    case LA_S_DF1: {
        float b0 = V(g->o[0]), b1 = V(g->o[1]), a1 = V(g->o[2]);
        for (i = 0; i < n; i++) {
            float u = x[i], v = b0 * u + b1 * s[0] - a1 * s[1];
            s[0] = u;
            s[1] = v;
            y[i] = v;
        }
        break;
    }
    case LA_S_BQ:
    case LA_S_BLENDBQ: {
        float k[5], ga = 0.0f, gb = 0.0f;
        int j;
        for (j = 0; j < 5; j++)
            k[j] = g->cb ? (j < 3 ? g->cb[j] : g->ca[j - 3]) : m[g->o[0] + j];
        if (g->kind == LA_S_BLENDBQ) {
            ga = V(g->o[0]);
            gb = V(g->o[1]);
        }
        for (i = 0; i < n; i++) {
            float u = x[i], v = k[0] * u + s[0];
            s[0] = k[1] * u - k[3] * v + s[1];
            s[1] = k[2] * u - k[4] * v;
            y[i] = g->kind == LA_S_BQ ? v : ga * u + gb * v;
        }
        break;
    }
    case LA_S_TDF3: {
        const float *k = m + g->o[0];
        for (i = 0; i < n; i++) {
            float u = x[i], v = k[0] * u + s[0];
            s[0] = k[1] * u - k[4] * v + s[1];
            s[1] = k[2] * u - k[5] * v + s[2];
            s[2] = k[3] * u - k[6] * v;
            y[i] = v;
        }
        break;
    }
    case LA_S_HCLIP: {
        float kl = V(g->o[0]), h = V(g->o[1]), off = V(g->o[2]), *cnt = m + g->o[3], *sum = m + g->o[4];
        for (i = 0; i < n; i++) {
            float u = x[i] + off, f = anti(u, kl, h), d = u - s[0], v;
            if (d > LA_EPS || d < -LA_EPS) {
                v = (f - s[1]) * cf_recip(d);
            } else {
                v = 0.5f * (u + s[0]);
                v = v > kl ? kl : v < -kl ? -kl : v;
            }
            if (u > kl || u < -kl) *cnt += 1.0f;
            s[0] = u;
            s[1] = f;
            v = v - off;
            *sum += v < 0.0f ? -v : v;
            y[i] = v;
        }
        break;
    }
    case LA_S_SOFTQ: {
        float off = V(g->o[0]);
        for (i = 0; i < n; i++) {
            float u = x[i] + off, a = 1.0f + u * u, q = a * la_rsqrt(a);
            y[i] = (u + s[0]) * cf_recip(q + s[1]) - s[2];
            s[0] = u;
            s[1] = q;
        }
        break;
    }
    case LA_S_SOFTLO: {
        float b0 = V(g->o[0]), b1 = V(g->o[1]), p = V(g->o[2]), it = V(g->o[3]);
        for (i = 0; i < n; i++) {
            float u = x[i], lo = b0 * u + b1 * s[0] + p * s[1], w;
            s[0] = u;
            s[1] = lo;
            w = lo * it;
            y[i] = (u - lo) + lo * la_rsqrt(1.0f + w * w);
        }
        break;
    }
    case LA_S_DELAY1:
        for (i = 0; i < n; i++) {
            float t = s[0];
            s[0] = x[i];
            y[i] = t;
        }
        break;
    default:
        break;
    }
}

/* ---------------------------------------------------------------- the model's entry points */

void la_reset(const LaModel *md, void *state)
{
    LaInst *in = state;
    memset(in, 0, sizeof *in);
    run(md->reset, in->m, md->pool);
}

void la_process(const LaModel *md, void *state, const FxParams *p, const float *in, float *out, size_t frames)
{
    LaInst *s = state;
    float buf[LA_NBUF][LA_TICK];
    size_t i = 0;
    int k;
    for (k = 0; k < md->nparams; k++) s->m[k] = fx_param_clamp(&md->params[k], p->value[k]);
    run(md->knobs, s->m, md->pool);
    while (i < frames) {
        size_t n = (size_t)(LA_TICK - s->tick), j;
        const LaStage *g;
        if (n > frames - i) n = frames - i;
        for (j = 0; j < n; j++) buf[0][j] = in[i + j];
        for (g = md->chain; g->kind != LA_S_END; g++) stage(g, s->m, md->pool, buf, n);
        for (j = 0; j < n; j++) out[i + j] = buf[md->out][j];
        s->tick += (int)n;
        if (s->tick == LA_TICK) {
            s->tick = 0;
            run(md->tick, s->m, md->pool);
        }
        i += n;
    }
}
