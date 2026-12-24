/* bassguy-core.js - the Bass Guy editor's data and sound: the bass line bank in User IR slot 119 (bassguy.h), and the
 * block itself, a port of effects/bassguy/bassguy.c in float32 arithmetic (Math.fround after every operation) for the
 * page's preview (check_core.py compares it with the C reference sample for sample). A browser global (BASSGUY) and a
 * Node module.
 *
 * A step is note (1..127, 0 a rest) | (gate - 1) << 7 | velocity << 11 (0 medium, 1 soft, 2 hard, 3 hardest) |
 * articulation << 13 (ARTS) | tie << 16 (held into the next step). A patch is NSET settings, each 0..SET_MAX[k]. The
 * bank: 2,048 float samples; 0.5, -0.5, 7.0, 1.0, patterns / 2, steps / 1024, a check, 0; each pattern's directory
 * value (first step << 9 | length) x 2^-21 from sample 8; the patches from sample 28 (NSET values each, x 2^-21); the
 * steps, one a sample, from sample 348. */
(function (root) {
  "use strict";
  var F = Math.fround;
  var MAGIC = 7.0, PATTERNS = 20, NSET = 16, MAX_LEN = 384, DIR = 8, PATCH0 = 28, STEPS = PATCH0 + PATTERNS * NSET;
  var MAX_STEPS = 2048 - STEPS, USER_SLOT = 119, SCALE = Math.pow(2, -21);
  var TIE = 1 << 16, VEL_SHIFT = 11, ART_SHIFT = 13;
  var ARTS = ["Normal", "Mute", "Ghost", "Slide", "Hammer", "Vibrato"];
  var SET_NAMES = ["tech", "pluck", "bright", "sustain", "damp", "human", "slide", "comp", "low", "mid", "midf", "top",
    "drive", "clean", "level", "pickup"];
  var SET_MAX = [1, 127, 31, 31, 31, 127, 31, 127, 127, 127, 31, 31, 127, 127, 127, 127];
  var S = {}; SET_NAMES.forEach(function (n, k) { S[n] = k; });
  // the built-in patches (bassguy.c BUILTIN, in its order: the Patch knob's 1..3)
  var BUILTIN = [
    ["Finger", [0, 41, 14, 31, 21, 30, 12, 104, 0, 127, 0, 31, 0, 0, 100, 61]],
    ["Pick",   [1, 25, 22, 29, 12, 25, 10, 70, 70, 76, 16, 24, 0, 0, 127, 30]],
    ["Driven", [1, 47, 28, 31, 21, 25, 12, 0, 94, 30, 14, 17, 15, 0, 90, 62]],
  ];

  function fail(msg) { var e = new Error(msg); e.bass = true; return e; }

  function step(note, gate, vel, art, tie) {
    if (!note) return 0;
    return note | ((gate || 16) - 1) << 7 | (vel || 0) << VEL_SHIFT | (art || 0) << ART_SHIFT | (tie ? TIE : 0);
  }

  // The 2,048 samples (float bits, Uint32Array) of a bank: patterns = [{steps: [values], patch: [NSET]}].
  function bank(patterns) {
    if (patterns.length < 1 || patterns.length > PATTERNS) throw fail(patterns.length + " patterns: the Pattern knob has " + PATTERNS);
    var steps = [], dirs = [], flat = [];
    patterns.forEach(function (p, k) {
      var st = p.steps;
      if (st.length < 4 || st.length > MAX_LEN || st.length % 4)
        throw fail("pattern " + (k + 1) + ": " + st.length + " sixteenths (4.." + MAX_LEN + ", a multiple of 4)");
      if (p.patch.length !== NSET) throw fail("pattern " + (k + 1) + ": a patch of " + p.patch.length + " settings");
      dirs.push(steps.length * 512 + st.length);
      for (var i = 0; i < st.length; i++) steps.push(st[i] & 0x1FFFF);
      for (var j = 0; j < NSET; j++) flat.push(Math.round(p.patch[j]));
    });
    if (steps.length > MAX_STEPS) throw fail(steps.length + " sixteenths in all: one IR slot holds " + MAX_STEPS);
    var check = 0;
    dirs.concat(flat, steps).forEach(function (x) { check = (check + x) % 2097152; });
    var out = [0.5, -0.5, MAGIC, 1.0, patterns.length / 2, steps.length / 1024, check * SCALE, 0];
    dirs.forEach(function (d) { out.push(d * SCALE); });
    while (out.length < PATCH0) out.push(0);
    flat.forEach(function (x) { out.push(x * SCALE); });
    while (out.length < STEPS) out.push(0);
    steps.forEach(function (x) { out.push(x * SCALE); });
    while (out.length < 2048) out.push(0);
    return new Uint32Array(new Float32Array(out).buffer);
  }

  function readBank(words) {
    var f = new Float32Array(new Uint32Array(words).buffer);
    if (f[0] !== 0.5 || f[1] !== -0.5 || f[2] !== MAGIC || f[3] !== 1) throw fail("not a Bass Guy bank");
    var n = f[4] * 2, out = [];
    if (!(n >= 1 && n <= PATTERNS && n === Math.floor(n))) throw fail("not a Bass Guy bank");
    for (var k = 0; k < n; k++) {
      var d = Math.round(f[DIR + k] / SCALE), len = d & 511, first = d >> 9, st = [], patch = [];
      for (var i = 0; i < len; i++) st.push(Math.round(f[STEPS + first + i] / SCALE));
      for (var j = 0; j < NSET; j++) patch.push(Math.round(f[PATCH0 + k * NSET + j] / SCALE));
      out.push({ steps: st, patch: patch });
    }
    return out;
  }

  function sampleBytes(words) {
    var b = new Uint8Array(words.length * 4), v = new DataView(b.buffer);
    for (var i = 0; i < words.length; i++) v.setUint32(4 * i, words[i], true);
    return b;
  }
  function wavBytes(words) {
    var data = sampleBytes(words), b = new Uint8Array(44 + data.length), v = new DataView(b.buffer);
    var put = function (o, s) { for (var i = 0; i < 4; i++) b[o + i] = s.charCodeAt(i); };
    put(0, "RIFF"); v.setUint32(4, 36 + data.length, true); put(8, "WAVE"); put(12, "fmt ");
    v.setUint32(16, 16, true); v.setUint16(20, 3, true); v.setUint16(22, 1, true); v.setUint32(24, 48000, true);
    v.setUint32(28, 192000, true); v.setUint16(32, 4, true); v.setUint16(34, 32, true); put(36, "data");
    v.setUint32(40, data.length, true); b.set(data, 44);
    return b;
  }

  // ---------------------------------------------------------------- the block (bassguy.c, float32)
  var RATE = 48000, PI = Math.PI, NAPC = 64, LINE = 2048, MASK = LINE - 1;
  var PER = [], INVP = [], BETA = [], IB1 = [], IB2 = [], PKF = [], LOSS = [], SLOSS = [], ODEC = [], GLD = [];
  var LC = [], LD = [], EC = [], MIDF = [], TOPC = [], APC = [], DSA = [], DSD = [], CGT = [];
  var LSC, HPC, DLC, CLC, LCUT;
  function etime(v) { return 0.0005 * Math.pow(2, v * 14 / 31); }
  function onepole(f) { return 1 - Math.exp(-2 * PI * f / RATE); }
  function apdelay(a, w, n) {
    var pn = Math.atan2(-Math.sin(w), a + Math.cos(w)), pd = Math.atan2(-a * Math.sin(w), 1 + a * Math.cos(w));
    return -(pn - pd) * n / w;
  }
  (function build() {
    var k;
    for (k = 0; k < 128; k++) {
      var f = 440 * Math.pow(2, (k - 69) / 12), b = 0.06 + k * 0.36 / 127;
      PER.push(F(RATE / f)); INVP.push(F(f / RATE)); BETA.push(F(b)); IB1.push(F(1 / b)); IB2.push(F(1 / (1 - b)));
      PKF.push(F(0.04 + k * 0.26 / 127));
    }
    for (k = 0; k < 32; k++) {
      var t = etime(k);
      LOSS.push(F(-Math.expm1(-6.907755278982137 / (t * RATE))));
      SLOSS.push(F(-Math.expm1(-6.907755278982137 / (0.1 * Math.pow(2, k * 8 / 31) * RATE))));
      ODEC.push(F(Math.exp(-6.907755278982137 / (t * RATE))));
      GLD.push(k === 0 ? 1 : F(1 - Math.exp(-16 / (0.25 * t * RATE))));
    }
    for (k = 0; k < 32; k++) {
      var c = onepole(300 * Math.pow(2, k * 5.7 / 31));
      LC.push(F(c)); LD.push(F((1 - c) / c));
      EC.push(F(onepole(150 * Math.pow(2, k * 6.5 / 31))));
      MIDF.push(F(2 * Math.sin(PI * 120 * Math.pow(2, k * 4 / 31) / RATE)));
      TOPC.push(F(onepole(250 * Math.pow(2, k * 5.3 / 31))));
    }
    for (k = 0; k <= NAPC; k++) { var d = 0.5 + k / NAPC; APC.push(F((1 - d) / (1 + d))); }
    LSC = F(onepole(110)); HPC = F(onepole(70)); DLC = F(onepole(4000)); CLC = F(onepole(160)); LCUT = F(onepole(48));
    for (k = 0; k < 128; k++) {
      var f0 = 440 * Math.pow(2, (k - 69) / 12), P = RATE / f0, want = 0.0029 * (f0 / 33), lo = -0.97, hi = 0, a = 0,
        w = 2 * PI * 4 * f0 / RATE;
      if (want > 0.008) want = 0.008;
      for (var it = 0; it < 60; it++) {
        a = 0.5 * (lo + hi);
        var d0 = apdelay(a, 1e-5, 4), sx = (d0 - apdelay(a, w, 4)) / P;
        if (sx > want || d0 > 0.5 * P) lo = a; else hi = a;
      }
      DSA.push(F(a)); DSD.push(F(apdelay(a, 2 * PI * 1.5 * f0 / RATE, 4)));
    }
    for (k = 0; k <= 64; k++) {
      var e = k / 32, o = e > 0.15 ? 0.15 * Math.pow(e / 0.15, 0.25) : e, m = 0.4 / (0.15 * Math.pow(0.4 / 0.15, 0.25));
      CGT.push(F(k ? o / e * m : m));
    }
  })();
  var K127 = F(1 / 127), K64 = F(1 / 64), K15 = F(1.5 / 64), PERIOD = 288000000, GATE_UNIT = 18000000, NONE = 0xFFFFFFFF;
  var C = { r: F(1.1920928955078125e-7), sharp: F(0.9885), inv: F(1.0116), settle: F(0.00083), vib: F(16 * 5.5 / RATE),
    v011: F(0.011), c97: F(0.97), c96: F(0.96), dc: F(0.9985), a02: F(0.02), r9997: F(0.9997), c16: F(1.6), c06: F(0.6),
    c01: F(0.1), c08: F(0.8), c012: F(0.12), c07: F(0.7), c045: F(0.45), c025: F(0.25), c015: F(0.15), c035: F(0.35),
    c055: F(0.55), c095: F(0.95), c11: F(1.1), c6399: F(63.99), c03: F(0.3) };
  var VELB = [0, -4, 3, 6], VELA = [C.c08, C.c055, C.c095, C.c11];
  // knobs, as the block's (bassguy.h BG_*): Time s/beat, Pattern 0..19, Tone, Drive, Pluck, Humanise 0..1,
  // Transpose 0..20 (10 = none), Level 0..1, Patch 0..3
  var KNOBS = [["time", 0.1, 4, 0.5, 0], ["pattern", 0, 19, 0, 1], ["tone", 0, 1, 0.5, 0], ["drive", 0, 1, 0.5, 0],
    ["pluck", 0, 1, 0.5, 0], ["humanise", 0, 1, 0.5, 0], ["transpose", 0, 20, 10, 1], ["level", 0, 1, 0.5, 0], ["patch", 0, 3, 0, 1]];

  function knob(k, v) {                         // fx_param_clamp
    var d = KNOBS[k];
    v = F(v);
    if (v !== v) v = F(d[3]);
    if (v < d[1]) v = F(d[1]);
    if (v > d[2]) v = F(d[2]);
    if (d[4]) v = Math.floor(F(v + 0.5));
    return v;
  }
  function bpm100(beat) {                       // effects/metronome click_bpm100
    var p = Math.trunc(F(F(beat * 384000) + 0.5)) >>> 0;
    return Math.floor((2304000000 + (p >>> 1)) / p) >>> 0;
  }
  function clampi(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }
  function shape(u) {
    var a, b;
    if (u > 1) u = 1;
    if (u < -1) u = -1;
    a = F(u * u); a = F(a * u); a = F(a * 0.5); b = F(u * 1.5);
    return F(b - a);
  }
  var SH01 = shape(C.c01), SH012 = shape(C.c012);

  function Bass() { this.reset(); }
  Bass.prototype.reset = function () {
    var z = this;
    z.sub = 0; z.acc = 0; z.step = 0; z.pend = 1; z.len = 16; z.gthr = NONE;
    z.note = 0; z.art = 0; z.vel = 0; z.sliding = 0; z.held = 0; z.glidein = 0; z.ok = 0; z.rnd = 0x7A3D19C5;
    z.sounding = 0; z.damped = 0; z.exn = 0; z.delay = 0; z.settle = 0; z.w = 0; z.n0 = 0;
    z.per = PER[40]; z.tper = PER[40]; z.vph = 0; z.a = 0; z.apx = 0; z.apy = 0; z.ds = 0; z.dx = [0, 0, 0, 0]; z.dy = [0, 0, 0, 0];
    z.lc = 0; z.lf = 0; z.gp = 0; z.ex_amp = 0; z.ex_ib1 = 0; z.ex_ib2 = 0; z.ex_beta = 0; z.ex_pick = 0; z.ex_c = 0;
    z.ex_f = 0; z.ex_inv = 0; z.ex_u = 0; z.ex_click = 0; z.last = 0; z.lastout = 0; z.oenv = 0; z.odec = 1; z.tgp = 0;
    z.pk = 0; z.xo = 0; z.dc_x = 0; z.dc_y = 0; z.hp2 = 0; z.hp3 = 0; z.cg = 1; z.cenv = 0; z.ca = 0;
    z.lsy = 0; z.lsg = 0; z.lsc = 0; z.mlow = 0; z.mband = 0; z.mgain = 0; z.mf = 0; z.t1 = 0; z.t2 = 0; z.t3 = 0; z.tc = 0;
    z.hp = 0; z.hpc = 0; z.dpre = 0; z.dlp = 0; z.dlc = 0; z.cl = 0; z.clc = 0; z.dgain = 0; z.dmix = 0; z.cmix = 0; z.gain = 0;
    z.line = new Float32Array(LINE);
    z.plucks = 0; z.fires = 0;
  };
  Bass.prototype.setSlot = function (words) {
    this.f = words ? new Float32Array(new Uint32Array(words).buffer) : null;
  };
  Bass.prototype.uvalue = function (j) {
    var x = this.f[j];
    if (!(x >= 0 && x < 8)) return -1;
    return Math.trunc(F(x * 2097152));
  };
  Bass.prototype.dir = function (p) {
    var f = this.f, n, e, len, first;
    if (!f || f[0] !== 0.5 || f[1] !== -0.5 || f[2] !== MAGIC || f[3] !== 1) return 0;
    var np = F(f[4] * 2);
    if (!(np >= 1 && np <= 20)) return 0;
    n = Math.trunc(np);
    if (n !== np) return 0;
    while (p >= n) p -= n;
    e = this.uvalue(DIR + p);
    if (e < 0) return 0;
    len = e & 511; first = e >>> 9;
    if (len < 4 || len > MAX_LEN || (len & 3) || first + len > MAX_STEPS) return 0;
    this.index = p;
    return e;
  };
  Bass.prototype.rand = function () {
    var r = this.rnd;
    r = (r ^ (r << 13)) >>> 0; r = (r ^ (r >>> 17)) >>> 0; r = (r ^ (r << 5)) >>> 0;
    this.rnd = r;
    return r;
  };
  Bass.prototype.rnd1 = function () { return F(F((this.rand() >>> 8) * C.r) - 1); };
  Bass.prototype.bright = function (c) {
    var b = c.pv[S.bright] + VELB[this.vel] + Math.trunc(F(F(c.tone - 0.5) * 20));
    if (this.art === 1) b -= 8;
    if (this.art === 2) b -= 10;
    return clampi(b, 0, 31);
  };
  Bass.prototype.pluck = function (c, h) {
    var z = this, n = clampi(z.note + c.trans - 10, 23, 96), b, pk, amp = VELA[z.vel], t, u;
    b = z.bright(c) + Math.trunc(F(F(h * 3) * z.rnd1()));
    b = clampi(b, 0, 31);
    t = F(F(h * C.c015) * z.rnd1()); amp = F(amp * F(1 + t));
    if (z.art === 2) amp = F(amp * C.c035);
    pk = clampi(c.pv[S.pluck] + Math.trunc(F(F(c.pluck - 0.5) * 127)), 0, 127);
    z.tper = PER[n];
    z.per = F(z.tper * C.sharp);
    z.settle = 1;
    z.ex_amp = amp; z.ex_beta = BETA[pk]; z.ex_ib1 = IB1[pk]; z.ex_ib2 = IB2[pk];
    z.ex_pick = c.pv[S.tech] ? C.c045 : 0;
    z.ex_click = c.pv[S.tech] ? F(amp * C.c025) : 0;
    z.ex_c = EC[b];
    t = F(1 - z.ex_pick); t = F(-0.5 * t); u = F(1 - z.ex_beta); u = F(u * z.ex_pick); t = F(t + u);
    z.ex_f = F(t * amp);
    t = F(z.xo + z.lastout); u = F(z.ex_f - z.line[(z.w - Math.trunc(z.pk)) & MASK]); z.xo = F(t - u);
    z.oenv = 1; z.ex_u = 0;
    z.ex_inv = F(INVP[n] * C.inv);
    z.exn = Math.trunc(z.per);
    z.lc = LC[b];
    z.sounding = 1;
    z.damped = z.art === 2 ? 1 : 0;
    z.plucks++;
  };
  Bass.prototype.damp = function () { if (this.sounding && !this.damped) this.damped = 1; };
  Bass.prototype.fire = function (dir, c, h) {
    var z = this, e, v, note, held = z.held, tp, late;
    z.len = dir & 511;
    while (z.step >= z.len) z.step -= z.len;
    e = z.uvalue(STEPS + (dir >>> 9) + z.step);
    v = e < 0 ? 0 : e;
    note = v & 127;
    z.fires++;
    z.held = 0;
    if (!held) z.sliding = 0;
    if (note === 0) { z.damp(); z.gthr = NONE; return; }
    z.note = note;
    z.vel = (v >>> VEL_SHIFT) & 3;
    z.art = (v >>> ART_SHIFT) & 7;
    if (held && z.sounding && !z.damped) {
      tp = PER[clampi(note + c.trans - 10, 23, 96)];
      if (z.glidein) z.sliding = 1;
      else if (tp !== z.tper) { z.per = tp; z.settle = 0; }
      z.tper = tp;
    } else if (z.art === 4 && z.sounding && !z.damped) {
      z.tper = PER[clampi(note + c.trans - 10, 23, 96)];
      z.per = z.tper;
    } else {
      late = Math.trunc(F(h * 12)) >>> 0;
      z.delay = late ? 1 + z.rand() % (late + 1) : 1;
    }
    z.glidein = z.art === 3 ? 1 : 0;
    if (z.glidein || (v & TIE)) { z.held = 1; z.gthr = NONE; }
    else z.gthr = (((v >>> 7) & 15) + 1) * GATE_UNIT;
  };
  Bass.prototype.control = function (kn) {
    var z = this, inc16 = (bpm100(knob(0, kn[0])) * 64) >>> 0, pattern = knob(1, kn[1]), patch = knob(8, kn[8]);
    var kdrv = knob(3, kn[3]), khum = knob(5, kn[5]), dir = z.dir(pattern), k, t, h, pe, dm, af, ai, b, n0, top, nn;
    var c = { pv: [] };
    z.ok = dir !== 0;
    if (!z.ok) return;
    for (k = 0; k < NSET; k++) {
      var v = patch ? BUILTIN[patch - 1][1][k] : z.uvalue(PATCH0 + z.index * NSET + k);
      c.pv.push(clampi(v, 0, SET_MAX[k]));
    }
    c.trans = knob(6, kn[6]); c.tone = knob(2, kn[2]); c.pluck = knob(4, kn[4]);
    h = F(F(F(c.pv[S.human] * K127) * khum) * 2);
    if (h > 1) h = 1;
    if (z.pend) { z.pend = 0; z.fire(dir, c, h); }
    if (z.delay && --z.delay === 0) z.pluck(c, h);
    if (z.acc >= z.gthr) { z.damp(); z.gthr = NONE; }
    z.acc = (z.acc + inc16) >>> 0;
    if (z.acc >= PERIOD) { z.acc -= PERIOD; z.step++; if (z.step >= z.len) z.step = 0; z.pend = 1; }
    if (z.settle && !z.sliding) { t = F(z.tper - z.per); z.per = F(z.per + F(t * C.settle)); }
    if (z.sliding) { t = F(z.tper - z.per); t = F(t * GLD[c.pv[S.slide]]); z.per = F(z.per + t); }
    pe = z.per;
    if (z.art === 5 && z.sounding && !z.damped) {
      z.vph = F(z.vph + C.vib);
      if (z.vph >= 1) z.vph = F(z.vph - 1);
      t = F(z.vph - 0.5); t = F(F(Math.abs(t) * 4) - 1);
      pe = F(pe * F(1 + F(C.v011 * t)));
    }
    b = z.bright(c);
    if (z.damped) b = clampi(b - 8, 0, 31);
    z.lc = LC[b];
    if (z.damped) dm = z.art === 2 ? LOSS[12] : LOSS[c.pv[S.damp]];
    else dm = z.art === 1 ? LOSS[20] : SLOSS[c.pv[S.sustain]];
    t = F(pe * dm); t = F(t * 0.25); t = t < 1 ? F(1 - t) : 0; t = F(t * t); z.tgp = F(t * t);
    z.gp = F(z.gp + F(F(z.tgp - z.gp) * 0.25));
    z.odec = z.damped ? ODEC[z.art === 2 ? 12 : c.pv[S.damp] + 3 > 31 ? 31 : c.pv[S.damp] + 3] : 1;
    nn = clampi(z.note + c.trans - 10, 23, 96);
    z.ds = DSA[nn];
    pe = F(F(pe - LD[b]) - DSD[nn]);
    n0 = Math.trunc(F(pe - 0.5));
    t = F(pe - n0);
    af = F(F(t - 0.5) * NAPC);
    ai = clampi(Math.trunc(af), 0, NAPC - 1);
    af = F(af - ai);
    z.a = F(APC[ai] + F(F(APC[ai + 1] - APC[ai]) * af));
    z.n0 = n0;
    z.pk = F(z.per * PKF[c.pv[S.pickup]]);
    z.ca = F(c.pv[S.comp] * K127);
    z.lsg = F((c.pv[S.low] - 64) * K64); z.lsc = LSC;
    z.mgain = F((c.pv[S.mid] - 64) * K15); z.mf = MIDF[c.pv[S.midf]];
    top = clampi(c.pv[S.top] + Math.trunc(F(F(c.tone - 0.5) * 16)), 0, 31);
    z.tc = TOPC[top];
    t = F(F(c.pv[S.drive] * K127) + F(F(kdrv - 0.5) * 2));
    if (t < 0) t = 0;
    if (t > 1) t = 1;
    z.dmix = t > C.c01 ? 1 : F(t * 10);
    z.dgain = F(1 + F(30 * t));
    z.cmix = F(c.pv[S.clean] * K127);
    z.hpc = HPC; z.dlc = DLC; z.clc = CLC;
    z.gain = F(c.pv[S.level] * K127);
    t = F(z.cenv * 32);
    if (t > C.c6399) t = C.c6399;
    ai = Math.trunc(t);
    t = F(t - ai);
    t = F(CGT[ai] + F(F(CGT[ai + 1] - CGT[ai]) * t));
    t = F(1 + F(F(t - 1) * z.ca));
    z.cg = F(z.cg + F(F(t - z.cg) * C.c03));
  };
  // kn: the nine knob values (KNOBS' order); out[i] = in[i] + the bass (in may be null: silence)
  Bass.prototype.process = function (kn, inp, out, n) {
    var z = this, level = knob(7, kn[7]), line = z.line, i, k, x, v, y, t, u, hi, cl, dr, e;
    for (i = 0; i < n; i++) {
      x = inp ? F(inp[i]) : 0;
      if (z.sub === 0) z.control(kn);
      z.sub = (z.sub + 1) & 15;
      if (!z.ok) { out[i] = x; continue; }
      if (!isFinite(x)) x = 0;
      v = line[(z.w - z.n0) & MASK];
      t = F(z.a * v); t = F(t + z.apx); u = F(z.a * z.apy); y = F(t - u);
      z.apx = v; z.apy = y;
      t = F(y - z.lf); t = F(t * z.lc); z.lf = F(z.lf + t);
      y = F(z.lf * z.gp);
      for (k = 0; k < 4; k++) {
        t = F(z.ds * y); t = F(t + z.dx[k]); u = F(z.ds * z.dy[k]); z.dx[k] = y; y = F(t - u); z.dy[k] = y;
      }
      if (z.exn) {
        var u0 = z.ex_u, tri, pul;
        tri = u0 < z.ex_beta ? F(u0 * z.ex_ib1) : F(F(1 - u0) * z.ex_ib2);
        pul = u0 < z.ex_beta ? F(1 - z.ex_beta) : -z.ex_beta;
        t = F(F(F(tri - 0.5) * F(1 - z.ex_pick)) + F(pul * z.ex_pick));
        t = F(t * z.ex_amp);
        t = F(t + F(z.ex_click * z.rnd1()));
        z.ex_click = F(z.ex_click * C.c97);
        u = F(t - z.ex_f);
        z.ex_f = F(z.ex_f + F(u * z.ex_c));
        y = z.ex_f;
        z.ex_u = F(z.ex_u + z.ex_inv);
        z.exn--;
      }
      line[z.w] = y;
      y = F(y - line[(z.w - Math.trunc(z.pk)) & MASK]);
      z.w = (z.w + 1) & MASK;
      z.oenv = F(z.oenv * z.odec);
      y = F(y * z.oenv);
      y = F(y + z.xo);
      z.xo = F(z.xo * C.c96);
      z.lastout = y;
      t = F(y - z.dc_x); z.dc_x = y; y = F(t + F(C.dc * z.dc_y)); z.dc_y = y;
      z.hp2 = F(z.hp2 + F(F(y - z.hp2) * LCUT)); y = F(y - z.hp2);
      z.hp3 = F(z.hp3 + F(F(y - z.hp3) * LCUT)); y = F(y - z.hp3);
      e = Math.abs(y);
      if (e > z.cenv) z.cenv = F(z.cenv + F(F(e - z.cenv) * C.a02));
      else z.cenv = F(z.cenv * C.r9997);
      y = F(y * z.cg);
      y = F(y * C.c16);
      cl = F(shape(F(F(y * C.c06) + C.c01)) - SH01);
      cl = F(cl * C.c16);
      z.hp = F(z.hp + F(F(y - z.hp) * z.hpc));
      dr = F(y - z.hp);
      z.dpre = F(z.dpre + F(F(dr - z.dpre) * z.dlc));
      dr = F(z.dpre * z.dgain);
      dr = F(shape(F(F(dr * C.c08) + C.c012)) - SH012);
      z.dlp = F(z.dlp + F(F(dr - z.dlp) * z.dlc));
      z.cl = F(z.cl + F(F(y - z.cl) * z.clc));
      dr = F(F(z.dlp * C.c07) + F(z.cl * z.cmix));
      y = F(cl + F(F(dr - cl) * z.dmix));
      z.lsy = F(z.lsy + F(F(y - z.lsy) * z.lsc));
      y = F(y + F(z.lsy * z.lsg));
      z.mlow = F(z.mlow + F(z.mf * z.mband));
      hi = F(F(y - z.mlow) - z.mband);
      z.mband = F(z.mband + F(z.mf * hi));
      y = F(y + F(z.mgain * z.mband));
      z.t1 = F(z.t1 + F(F(y - z.t1) * z.tc));
      z.t2 = F(z.t2 + F(F(z.t1 - z.t2) * z.tc));
      z.t3 = F(z.t3 + F(F(z.t2 - z.t3) * z.tc));
      y = z.t3;
      y = F(F(y * z.gain) * level);
      out[i] = F(x + y);
    }
  };
  // n samples of the bass alone (Float32Array)
  function render(words, kn, n) {
    var s = new Bass(), out = new Float32Array(n);
    s.setSlot(words);
    s.process(kn, null, out, n);
    return out;
  }

  var api = { MAGIC: MAGIC, PATTERNS: PATTERNS, NSET: NSET, MAX_LEN: MAX_LEN, MAX_STEPS: MAX_STEPS, USER_SLOT: USER_SLOT,
    TIE: TIE, VEL_SHIFT: VEL_SHIFT, ART_SHIFT: ART_SHIFT, ARTS: ARTS, SET_NAMES: SET_NAMES, SET_MAX: SET_MAX,
    BUILTIN: BUILTIN, KNOBS: KNOBS, step: step, bank: bank, readBank: readBank, sampleBytes: sampleBytes,
    wavBytes: wavBytes, Bass: Bass, render: render,
    tables: { PER: PER, LOSS: LOSS, SLOSS: SLOSS, LC: LC, LD: LD, EC: EC, MIDF: MIDF, TOPC: TOPC, APC: APC, DSA: DSA, DSD: DSD, CGT: CGT } };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.BASSGUY = api;
})(typeof self !== "undefined" ? self : this);
