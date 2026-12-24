/* synthguy-core.js - the Synth Guy editor's data and sound: the note bank in User IR slot 120 (as
 * effects/synthguy/notes.py writes it, byte for byte: check_core.py), and the block itself, a port of
 * effects/synthguy/synthguy.c in float32 arithmetic (Math.fround after every operation) for the page's preview
 * (check_core.py compares it with the C reference sample for sample). A browser global (SYNTHGUY) and a Node module.
 *
 * A step is note (1..127, 0 a rest) | (gate - 1) << 7 | tie << 11 | accent << 12. A patch is NSET settings, each
 * 0..SET_MAX[k] (synthguy.h SG_*). The bank (synthguy.h): 2,048 float samples; 0.5, -0.5, 6.0, 1.0, patterns / 2,
 * steps / 1024, a check, 0; each pattern's directory value (first step << 9 | length) x 2^-21 from sample 8; the
 * patches from sample 28 (NSET values each, x 2^-21); the steps, one a sample, from sample 548. */
(function (root) {
  "use strict";
  var F = Math.fround;
  var MAGIC = 6.0, PATTERNS = 20, NSET = 26, MAX_LEN = 384, DIR = 8, PATCH0 = 28, STEPS = PATCH0 + PATTERNS * NSET;
  var MAX_STEPS = 2048 - STEPS, USER_SLOT = 120, SCALE = Math.pow(2, -21);
  var TIE = 1 << 11, ACC = 1 << 12;
  var SET_NAMES = ["wave1", "wave2", "coarse", "fine", "pw", "sync", "sub", "noise", "mix", "cutoff", "reso", "drive",
    "envamt", "fatt", "fdec", "aatt", "adec", "asus", "arel", "glide", "accent", "lforate", "lfodepth", "lfotarget", "fuzz", "level"];
  var SET_MAX = [3, 4, 48, 100, 127, 1, 127, 127, 127, 127, 127, 127, 127, 31, 31, 31, 31, 127, 31, 31, 127, 8, 127, 3, 127, 127];
  var S = {}; SET_NAMES.forEach(function (n, k) { S[n] = k; });
  // the built-in patches (synthguy.c BUILTIN, in its order: the Patch knob's 1..11)
  var BUILTIN = [
    ["Fat Lead",   [0, 0, 24, 58,   0, 0,  60, 0,  64,  70,  50,  90,  90,  4, 20,  4, 18, 110, 14, 12,  40, 4,   0, 0,   0,  90]],
    ["Big Bass",   [0, 1, 12, 50,   0, 0,  40, 0,  50,  40,  20,  70, 100,  0, 15,  0, 16,  90, 10,  0,  50, 4,   0, 0,   0, 100]],
    ["Acid",       [0, 4, 24, 50,   0, 0,   0, 0,   0,  35, 105,  80, 105,  0, 15,  0, 20, 100,  8, 10, 100, 4,   0, 0,   0,  90]],
    ["Berlin",     [0, 0, 24, 54,   0, 0,   0, 0,  40,  45,  70,  60, 100,  0, 13,  0, 14,  40, 12,  0,  30, 4,   0, 0,   0,  95]],
    ["Sync Lead",  [0, 0, 36, 50,   0, 1,   0, 0, 100,  90,  30,  80,  80,  0, 20,  2, 20, 100, 14,  8,  30, 2,  90, 3,   0,  80]],
    ["Brass",      [0, 0, 24, 56,   0, 0,   0, 0,  64,  40,  25,  70,  90, 16, 22, 10, 20, 100, 16,  0,  30, 4,   0, 0,   0,  90]],
    ["Pluck",      [2, 0, 36, 50,  40, 0,   0, 0,  30,  50,  70,  60, 110,  0, 11,  0, 13,   0, 10,  0,  40, 4,   0, 0,   0, 100]],
    ["Reese",      [0, 0, 24, 62,   0, 0,  60, 0,  64,  55,  20,  90,  64,  0, 20,  2, 20, 120, 14,  6,  30, 4,   0, 0,   0,  95]],
    ["Wobble",     [0, 1, 12, 50,   0, 0,  80, 0,  50,  30,  80, 100,  64,  0, 20,  1, 20, 120, 12,  0,  30, 5, 110, 0,   0,  95]],
    ["Chip",       [2, 4, 24, 50, 106, 0,   0, 0,   0, 127,   0,  30,  64,  0, 18,  0, 18, 110,  6,  0,  20, 4,   0, 0,   0,  70]],
    ["Doom Synth", [0, 1, 12, 52,   0, 0, 100, 0,  60,  35,  30, 110,  70,  0, 22,  1, 22, 120, 14,  0,  30, 4,   0, 0, 110,  80]],
  ];
  var LFO_RATES = ["4 bars", "2 bars", "1 bar", "1/2", "1/4", "1/8", "1/8T", "1/16", "1/16T"];
  var LFO_CPS = [1 / 64, 1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2, 3 / 4, 1, 3 / 2];

  function fail(msg) { var e = new Error(msg); e.synth = true; return e; }

  function step(note, gate, tie, accent) {
    if (!note) return 0;
    return note | ((gate || 16) - 1) << 7 | (tie ? TIE : 0) | (accent ? ACC : 0);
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
      for (var i = 0; i < st.length; i++) steps.push(st[i] & 0x1FFF);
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

  // Read a bank back (a slot's samples): [{steps, patch}], or throw.
  function readBank(words) {
    var f = new Float32Array(new Uint32Array(words).buffer);
    if (f[0] !== 0.5 || f[1] !== -0.5 || f[2] !== MAGIC || f[3] !== 1) throw fail("not a Synth Guy note bank");
    var n = f[4] * 2, out = [];
    if (!(n >= 1 && n <= PATTERNS && n === Math.floor(n))) throw fail("not a Synth Guy note bank");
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

  // ---------------------------------------------------------------- the block (synthguy.c, float32)
  var RATE = 48000, PI = Math.PI;
  var SEMI = [], R12 = [], CUTG = [], ATT = [], DEC = [], GLD = [], CPS = [];
  (function build() {
    var k;
    for (k = 0; k < 12; k++) { SEMI.push(F(440 * Math.pow(2, (k - 69) / 12) / RATE)); R12.push(F(Math.pow(2, k / 12))); }
    for (k = 0; k < 56; k++) { var f = 440 * Math.pow(2, (24 + 2 * k - 69) / 12); CUTG.push(F(1 - Math.exp(-2 * PI * f / RATE))); }
    for (k = 0; k < 32; k++) {
      var t = 0.0005 * Math.pow(2, k * 14 / 31);
      ATT.push(F(1 / (t * RATE))); DEC.push(F(Math.exp(-6.907755278982137 / (t * RATE))));
      GLD.push(k === 0 ? 1 : F(1 - Math.exp(-16 / (0.25 * t * RATE))));
    }
    for (k = 0; k < 9; k++) CPS.push(F(LFO_CPS[k]));
  })();
  var K127 = F(1 / 127), KINVP = F(1 / 288000000), KCUT = F(108 / 127), KCENT = F(0.000577622650466621), KRES = F(4 / 127),
    KDRV = F(3.75 / 127), KPW = F(0.45 / 127), KACC = F(24 / 127), KACCL = F(0.5 / 127), KVIB = F(0.06), KFUZ = F(30 / 127),
    OFF = F(1e-6), PERIOD = 288000000, GATE_UNIT = 18000000, NONE = 0xFFFFFFFF;
  // knobs, as the block's (synthguy.h SG_*): Time s/beat, Pattern 0..19, Cutoff, Reso, Decay, Glide 0..1, Transpose 0..20
  // (10 = none), Level 0..1, Patch 0..11
  var KNOBS = [["time", 0.1, 4, 0.5, 0], ["pattern", 0, 19, 0, 1], ["cutoff", 0, 1, 0.5, 0], ["reso", 0, 1, 0.5, 0],
    ["decay", 0, 1, 0.5, 0], ["glide", 0, 1, 0, 0], ["transpose", 0, 20, 10, 1], ["level", 0, 1, 0.5, 0], ["patch", 0, 11, 0, 1]];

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
  function inc(n) {
    var q = (n * 2731) >>> 15;
    return F(SEMI[n - 12 * q] * (1 << q));
  }
  function clampi(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }

  function Synth() { this.reset(); }
  Synth.prototype.reset = function () {
    this.sub = 0; this.acc = 0; this.step = 0; this.pend = 1; this.len = 16; this.gthr = NONE;
    this.note = 0; this.tied = 0; this.accent = 0; this.glide = 0; this.jump = 0;
    this.stage = 0; this.fstage = 0; this.rnd = 0x2545F491; this.ok = 0;
    this.env = 0; this.fenv = 0; this.cur = 0; this.p1 = 0; this.p2 = 0; this.ps = 0; this.y1 = 0; this.y2 = 0; this.y3 = 0; this.y4 = 0;
    this.c = {};
    this.fires = 0;
  };
  // the slot's samples (Uint32Array of float bits; null: empty)
  Synth.prototype.setSlot = function (words) {
    this.w = words; this.f = words ? new Float32Array(new Uint32Array(words).buffer) : null;
  };
  Synth.prototype.uvalue = function (j) {
    var x = this.f[j];
    if (!(x >= 0 && x < 8)) return -1;
    return Math.trunc(F(x * 2097152));
  };
  Synth.prototype.dir = function (p) {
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
  Synth.prototype.fire = function (dir) {
    var e, v, note;
    this.len = dir & 511;
    while (this.step >= this.len) this.step -= this.len;
    e = this.uvalue(STEPS + (dir >>> 9) + this.step);
    v = e < 0 ? 0 : e;
    note = v & 127;
    this.fires++; this.lastStep = this.step;
    if (note === 0) {
      if (this.stage === 1 || this.stage === 2) this.stage = 3;
      this.tied = 0; this.gthr = NONE;
      return;
    }
    if (this.tied && (this.stage === 1 || this.stage === 2)) this.glide = 1;
    else { this.glide = 0; this.jump = 1; this.stage = 1; this.fstage = 1; }
    this.note = note;
    this.accent = v & ACC ? 1 : 0;
    this.gthr = (v & TIE) ? NONE : (((v >>> 7) & 15) + 1) * GATE_UNIT;
    this.tied = v & TIE ? 1 : 0;
  };
  Synth.prototype.control = function (kn) {
    var inc16 = (bpm100(knob(0, kn[0])) * 64) >>> 0, pattern = knob(1, kn[1]), kcut = knob(2, kn[2]), kres = knob(3, kn[3]),
      kdec = knob(4, kn[4]), kgld = knob(5, kn[5]), trans = knob(6, kn[6]), patch = knob(8, kn[8]);
    var dir = this.dir(pattern), pv = [], k, t, a, c, dk, gi, n1, q, ratio, lfo, ld, idx, fr, dd, c0 = this.c;
    this.ok = dir !== 0;
    if (!this.ok) return;
    for (k = 0; k < NSET; k++) {
      var v = patch ? BUILTIN[patch - 1][1][k] : this.uvalue(PATCH0 + this.index * NSET + k);
      pv.push(clampi(v, 0, SET_MAX[k]));
    }
    if (this.pend) { this.pend = 0; this.fire(dir); }
    if ((this.stage === 1 || this.stage === 2) && this.acc >= this.gthr) { this.stage = 3; this.gthr = NONE; }
    this.acc = (this.acc + inc16) >>> 0;
    if (this.acc >= PERIOD) {
      this.acc -= PERIOD; this.step++;
      if (this.step >= this.len) this.step = 0;
      this.pend = 1;
    }
    t = F(kdec - 0.5); t = F(t * 32); dk = Math.trunc(t);
    gi = kgld > 0 ? Math.trunc(F(kgld * 31)) : pv[S.glide];
    if (this.fstage === 1) {
      t = F(ATT[pv[S.fatt]] * 16);
      this.fenv = F(this.fenv + t);
      if (this.fenv >= 1) { this.fenv = 1; this.fstage = 2; }
    } else if (this.fstage === 2) {
      dd = DEC[clampi(pv[S.fdec] + dk, 0, 31)];
      dd = F(dd * dd); dd = F(dd * dd); dd = F(dd * dd); dd = F(dd * dd);
      this.fenv = F(this.fenv * dd);
    }
    n1 = clampi(this.note + trans - 10, 0, 127);
    t = inc(n1);
    if (this.jump || !this.glide) { this.cur = t; this.jump = 0; }
    else { t = F(t - this.cur); t = F(t * GLD[gi]); this.cur = F(this.cur + t); }
    t = F(F(this.acc) * KINVP);
    t = F(this.step + t);
    t = F(t * CPS[pv[S.lforate]]);
    t = F(t - Math.trunc(t));
    t = F(t - 0.5); t = Math.abs(t); t = F(t * 4); lfo = F(1 - t);
    ld = F(pv[S.lfodepth] * K127); ld = F(ld * lfo);
    c0.inc1 = this.cur;
    if (pv[S.lfotarget] === 1) { t = F(ld * KVIB); t = F(t + 1); c0.inc1 = F(c0.inc1 * t); }
    q = (pv[S.coarse] * 2731) >>> 15;
    ratio = F(R12[pv[S.coarse] - 12 * q] * (1 << q)); ratio = F(ratio * 0.25);
    t = F((pv[S.fine] - 50) * KCENT); t = F(t + 1); ratio = F(ratio * t);
    if (pv[S.lfotarget] === 3) { t = F(lfo + 1); t = F(t * pv[S.lfodepth]); t = F(t * K127); t = F(t + 1); ratio = F(ratio * t); }
    c0.inc2 = F(c0.inc1 * ratio); if (c0.inc2 > 0.5) c0.inc2 = 0.5;
    c0.incs = F(c0.inc1 * 0.5);
    t = F(pv[S.pw] * KPW); c0.pw = F(0.5 - t);
    if (pv[S.lfotarget] === 2) { t = F(ld * F(0.4)); c0.pw = F(c0.pw + t); }
    if (c0.pw < F(0.05)) c0.pw = F(0.05);
    if (c0.pw > F(0.95)) c0.pw = F(0.95);
    c0.w1 = pv[S.wave1]; c0.w2 = pv[S.wave2]; c0.sync = pv[S.sync];
    c0.m2 = F(pv[S.mix] * K127); c0.m1 = F(1 - c0.m2); c0.msub = F(pv[S.sub] * K127); c0.mnoise = F(pv[S.noise] * K127);
    t = F(pv[S.drive] * KDRV); c0.drive = F(0.25 + t);
    a = F(pv[S.reso] * KRES); t = F(kres - 0.5); t = F(t * 4); a = F(a + t);
    if (a < 0) a = 0; if (a > 4) a = 4;
    c0.k = a;
    c = F(pv[S.cutoff] * KCUT); t = F(kcut - 0.5); t = F(t * 108); c = F(c + t);
    t = F((pv[S.envamt] - 64) * this.fenv); c = F(c + t);
    if (this.accent) { t = F(pv[S.accent] * KACC); c = F(c + t); }
    if (pv[S.lfotarget] === 0) { t = F(ld * 48); c = F(c + t); }
    if (c < 0) c = 0; if (c > 108) c = 108;
    idx = F(c * 0.5); k = Math.trunc(idx); fr = F(idx - k);
    t = F(CUTG[k + 1] - CUTG[k]); t = F(t * fr); c0.g = F(CUTG[k] + t);
    c0.aa = ATT[pv[S.aatt]]; c0.ad = DEC[clampi(pv[S.adec] + dk, 0, 31)]; c0.sus = F(pv[S.asus] * K127);
    c0.ar = DEC[clampi(pv[S.arel] + dk, 0, 31)];
    c0.gain = F(pv[S.level] * K127);
    if (this.accent) { t = F(pv[S.accent] * KACCL); t = F(t + 1); c0.gain = F(c0.gain * t); }
    c0.fuzz = pv[S.fuzz]; t = F(pv[S.fuzz] * KFUZ); c0.fgain = F(1 + t);
  };
  function wave(w, p, pw) {
    var t;
    switch (w) {
      case 0: t = F(p + p); return F(t - 1);
      case 1: return p < 0.5 ? 1 : -1;
      case 2: return p < pw ? 1 : -1;
      case 3: t = F(p - 0.5); t = Math.abs(t); t = F(t * 4); return F(1 - t);
      default: return 0;
    }
  }
  function shape(u) {
    var a, b;
    if (u > 1) u = 1;
    if (u < -1) u = -1;
    a = F(u * u); a = F(a * u); a = F(a * 0.5); b = F(u * 1.5);
    return F(b - a);
  }
  // kn: the nine knob values (KNOBS' order); out[i] = in[i] + the synth (in may be null: silence)
  Synth.prototype.process = function (kn, inp, out, n) {
    var level = knob(7, kn[7]), c0 = this.c, i, x, y, t, u, o1, o2, sb, z, wrap;
    for (i = 0; i < n; i++) {
      x = inp ? F(inp[i]) : 0;
      wrap = 0;
      if (this.sub === 0) this.control(kn);
      this.sub = (this.sub + 1) & 15;
      if (!this.ok) { out[i] = x; continue; }
      if (!isFinite(x)) x = 0;
      this.p1 = F(this.p1 + c0.inc1);
      if (this.p1 >= 1) { this.p1 = F(this.p1 - 1); wrap = 1; }
      this.p2 = F(this.p2 + c0.inc2);
      if (this.p2 >= 1) this.p2 = F(this.p2 - 1);
      if (wrap && c0.sync) this.p2 = 0;
      this.ps = F(this.ps + c0.incs);
      if (this.ps >= 1) this.ps = F(this.ps - 1);
      o1 = wave(c0.w1, this.p1, c0.pw);
      o2 = wave(c0.w2, this.p2, c0.pw);
      sb = this.ps < 0.5 ? 1 : -1;
      this.rnd = (this.rnd ^ (this.rnd << 13)) >>> 0;
      this.rnd = (this.rnd ^ (this.rnd >>> 17)) >>> 0;
      this.rnd = (this.rnd ^ (this.rnd << 5)) >>> 0;
      z = F(F((this.rnd >>> 8) * 1.1920928955078125e-7) - 1);
      y = F(o1 * c0.m1); t = F(o2 * c0.m2); y = F(y + t); t = F(sb * c0.msub); y = F(y + t); t = F(z * c0.mnoise); y = F(y + t);
      u = F(y * c0.drive); t = F(this.y4 * c0.k); u = F(u - t); u = shape(u);
      t = F(u - this.y1); t = F(t * c0.g); this.y1 = F(this.y1 + t);
      t = F(this.y1 - this.y2); t = F(t * c0.g); this.y2 = F(this.y2 + t);
      t = F(this.y2 - this.y3); t = F(t * c0.g); this.y3 = F(this.y3 + t);
      t = F(this.y3 - this.y4); t = F(t * c0.g); this.y4 = F(this.y4 + t);
      if (this.stage === 1) {
        this.env = F(this.env + c0.aa);
        if (this.env >= 1) { this.env = 1; this.stage = 2; }
      } else if (this.stage === 2) {
        t = F(this.env - c0.sus); t = F(t * c0.ad); this.env = F(c0.sus + t);
      } else if (this.stage === 3) {
        this.env = F(this.env * c0.ar);
        if (this.env < OFF) { this.env = 0; this.stage = 0; }
      }
      y = F(this.y4 * this.env); y = F(y * c0.gain);
      if (c0.fuzz) { y = F(y * c0.fgain); y = shape(y); y = F(y * 0.5); }
      y = F(y * level);
      out[i] = F(x + y);
    }
  };
  // n samples of the synth alone (Float32Array)
  function render(words, kn, n) {
    var s = new Synth(), out = new Float32Array(n);
    s.setSlot(words);
    s.process(kn, null, out, n);
    return out;
  }

  var api = { MAGIC: MAGIC, PATTERNS: PATTERNS, NSET: NSET, MAX_LEN: MAX_LEN, MAX_STEPS: MAX_STEPS, USER_SLOT: USER_SLOT,
    TIE: TIE, ACC: ACC, SET_NAMES: SET_NAMES, SET_MAX: SET_MAX, BUILTIN: BUILTIN, LFO_RATES: LFO_RATES, KNOBS: KNOBS,
    step: step, bank: bank, readBank: readBank, sampleBytes: sampleBytes, wavBytes: wavBytes, Synth: Synth, render: render,
    tables: { SEMI: SEMI, R12: R12, CUTG: CUTG, ATT: ATT, DEC: DEC, GLD: GLD, CPS: CPS } };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SYNTHGUY = api;
})(typeof self !== "undefined" ? self : this);
