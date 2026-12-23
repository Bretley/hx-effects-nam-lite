#!/usr/bin/env python3
"""la_kernel.py - build and check the light amp engine kernel (lightamp_kernel.asm) with one model's table.

usage: la_kernel.py MODEL[,MODEL...] [-o out.asm] [--check] [--seconds S] [--place b2]

  MODEL     la_claudia (la_friedegg and la_twofold once the kernel has their stages)
  --check   run it in ssim against the C engine (effects/lightamp, fx_<MODEL>), every output word identical, with the
            register contract, the memory it may write and a cycle budget (effects/common/kernel_rig.py).

The model's table comes from the compiled C engine itself (effects/out/libfx.so, through ctypes): its constant pool,
programs and chain, exactly as the reference runs them. The kernel is shared: a model is only its table.
"""
import ctypes
import os
import re
import struct
import sys

os.environ['SSIM_RECIPS_HW'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'common'))
import kernel_rig as kr  # noqa: E402
import sasm  # noqa: E402

ASM = os.path.join(HERE, 'lightamp_kernel.asm')
NBUF, TICK, HDR = 3, 16, 29
BSTRIDE = TICK + 1                 # each buffer has a guard word before it (stores that run a sample behind start there)
OP_SIZE, ST_SIZE = 8, 12
OPS = {1: 'H_MOV', 2: 'H_ADD', 3: 'H_SUB', 4: 'H_MUL', 5: 'H_EXP', 6: 'H_RCP', 7: 'H_RSQ', 8: 'H_CL01', 9: 'H_MINC',
       10: 'H_SGT', 11: 'H_SLT', 12: 'H_ANTI', 13: 'H_POLY8', 14: 'H_PW7', 15: 'H_TONE3', 16: 'H_SHELF', 17: 'H_PEAK'}
ARRAY = {13: 8, 14: 7}                                   # ops whose p is a constant array, and its length
STAGES = {1: 'S_GAIN', 2: 'S_ADD', 3: 'S_TDF1', 4: 'S_DF1', 5: 'S_BQ', 6: 'S_TDF3', 7: 'S_BLENDBQ', 8: 'S_HCLIP',
          9: 'S_SOFTQ', 10: 'S_SOFTLO', 11: 'S_DELAY1'}                       # (sasm keeps labels upper-case)
KNOB_WORDS = (5, 6, 7, 8, 9, 10, 11, 13)                 # the eight knobs' DM words, as the other amps' kernels


# ------------------------------------------------------------------ the C model, through ctypes

class LaOp(ctypes.Structure):
    _fields_ = [('op', ctypes.c_int), ('d', ctypes.c_int), ('a', ctypes.c_int), ('b', ctypes.c_int),
                ('c', ctypes.c_int), ('e', ctypes.c_int), ('p', ctypes.POINTER(ctypes.c_uint32))]


class LaStage(ctypes.Structure):
    _fields_ = [('kind', ctypes.c_int), ('src', ctypes.c_int), ('src2', ctypes.c_int), ('dst', ctypes.c_int),
                ('cb', ctypes.POINTER(ctypes.c_uint32)), ('ca', ctypes.POINTER(ctypes.c_uint32)), ('st', ctypes.c_int),
                ('o', ctypes.c_int * 6)]


class FxParamDesc(ctypes.Structure):
    _fields_ = [('id', ctypes.c_char_p), ('display', ctypes.c_char_p), ('type', ctypes.c_int),
                ('min', ctypes.c_float), ('max', ctypes.c_float), ('def_', ctypes.c_float),
                ('unit', ctypes.c_char_p), ('smoothing', ctypes.c_char_p)]


class LaModel(ctypes.Structure):
    _fields_ = [('params', ctypes.POINTER(FxParamDesc)), ('nparams', ctypes.c_int),
                ('pool', ctypes.POINTER(ctypes.c_uint32)), ('reset', ctypes.POINTER(LaOp)),
                ('knobs', ctypes.POINTER(LaOp)), ('tick', ctypes.POINTER(LaOp)), ('chain', ctypes.POINTER(LaStage)),
                ('out', ctypes.c_int), ('nwords', ctypes.c_int), ('npool', ctypes.c_int)]


def c_model(name):
    lib = kr.lib()
    return LaModel.from_address(ctypes.c_void_p.in_dll(lib, f'fx_{name}_model').value)


def u32(v):
    return v & 0xFFFFFFFF


def opv_fields(asm_path):
    """For each handler label (upper case), the record words it fetches as operands (R2 = DM(k, I5) then CALL g_opv,
    or through g_ab): the builder turns those into slot offsets, and the kernel fetches them as DM(M4, I3)."""
    lines = [ln.split('//')[0].strip() for ln in open(asm_path).read().split('\n')]
    out, cur, prev = {}, None, ''
    for ln in lines:
        m = re.match(r'^(\w+):', ln)
        if m and not re.search(r'_e$', m.group(1), re.I):
            cur = m.group(1).upper()
            out.setdefault(cur, set())
        if cur is None:
            continue
        if ln.startswith('CALL g_opv'):
            k = re.match(r'R2 = DM\((\d+), I5\);', prev)
            assert k, f'a g_opv call not after R2 = DM(k, I5): {prev}'
            out[cur].add(int(k.group(1)))
        k = re.match(r'M[0234] = DM\((\d+), I5\);', ln)
        if k:
            out[cur].add(int(k.group(1)))
        if ln.startswith('CALL g_ab'):
            out[cur] |= {2, 3}
        if ln:
            prev = ln
    return out


def opv_inline(src):
    """R2 = DM(k, I5); CALL g_opv;  ->  M4 = DM(k, I5); F0 = DM(M4, I3);  (the operand is a slot offset)."""
    src, n = re.subn(r'R2 = DM\((\d+), I5\);(\s*(?://[^\n]*)?\n\s*)CALL g_opv;', r'M4 = DM(\1, I5);\2F0 = DM(M4, I3);', src)
    assert 'CALL g_opv' not in src
    # g_st inline (the same registers: R1, R2, I4)
    src = re.sub(r'(\n\s*)CALL g_st;', r'\1R2 = DM(4, I5);\1R1 = R2 + R4;\1I4 = R1;', src)
    return src


def knob_cmp(n):
    """The knob cache's test, unrolled: on to k_calc unless KV is set and every knob word is as cached. KV is at
    m[nwords] (I4 = R4 + nwords: the model's, from its table), the cached words after it."""
    e = ['    R12 = PM(1, I9);', '    R13 = R4 + R12;', '    I4 = R13;',
         '    R13 = DM(0, I4);', '    R13 = PASS R13;', '    IF EQ JUMP k_calc;', '    R12 = 0;']
    for k in range(n):
        e += [f'    R0 = DM({KNOB_WORDS[k]}, I0);', f'    R1 = DM({1 + k}, I4);', '    R14 = R0 XOR R1;',
              '    R12 = R12 OR R14;']
    e += ['    R12 = PASS R12;', '    IF EQ JUMP k_done;']
    return '\n'.join(e)


PAIR = os.environ.get('LA_PAIR', '1') != '0'          # LA_PAIR=0: no SIMD pairs (for comparison)
_paired = set()


def fuse_with_next(ch, k):
    """The handler that runs stage k together with stage k+1, or None: two biquads in place on one buffer (s_bq2,
    SIMD), two gains in place (s_gain2), a biquad then a gain in place on its output (s_bqg). Not when stage k is
    itself the second of a pair."""
    if k in _paired or not PAIR:
        return None
    a, b = ch[k], ch[k + 1]
    f = None
    if a.kind == 5 and b.kind == 5 and a.src == a.dst == b.src == b.dst and a.st != b.st:
        f = 'S_BQ2'
    elif a.kind == 1 and b.kind == 1 and a.src == a.dst == b.src == b.dst:
        f = 'S_GAIN2'
    elif a.kind == 5 and b.kind == 1 and b.src == b.dst == a.dst:
        f = 'S_BQG'
    if f:
        _paired.add(k + 1)
    return f


class Tables:
    """A model's table words for a layout: LAMODEL at `base`, the buffers at `buf`; handler addresses from syms."""

    def __init__(self, md, fields=None):
        self.md = md
        self.pool = [md.pool[k] for k in range(md.npool)]
        self.arrays = {}
        self.pairs = 0
        self.fields = fields or {}
        self.cbase = 0                                     # the slot offset of the first constant copy
        self.consts = []                                   # their values (bits), in slot order
        self.cidx = {}

    def opnd(self, v):
        """An operand (m index, or -k for pool word k-1) as the slot offset the kernel fetches with DM(M4, I3)."""
        if v >= 0:
            return 2 + v
        bits = struct.unpack('<I', struct.pack('<f', self.pool[-v - 1]))[0]
        if bits not in self.cidx:
            self.cidx[bits] = len(self.consts)
            self.consts.append(self.pool[-v - 1])          # (a float, as the pool's words: the layout converts)
        return self.cbase + self.cidx[bits]

    def resolve(self, rec, label, nxt=None):
        f = self.fields.get(label.upper(), set())
        rec = list(rec)
        for k in f:
            if k < len(rec):
                rec[k] = self.opnd(rec[k])
            elif nxt is not None and k - ST_SIZE < len(nxt):
                nxt[k - ST_SIZE] = self.opnd(nxt[k - ST_SIZE])
        return rec

    def const(self, values):                               # constants appended to the pool: an operand for each
        out = []
        for v in values:
            self.pool.append(v)
            out.append(-len(self.pool))
        return out

    def array(self, ptr, n):
        key = (ctypes.addressof(ptr.contents), n)
        if key not in self.arrays:
            self.arrays[key] = len(self.pool)
            self.pool += [ptr[k] for k in range(n)]
        return self.arrays[key]

    def program(self, ops, syms):
        out, k = [], 0
        while ops[k].op:
            o = ops[k]
            if o.op not in OPS or OPS[o.op] not in syms:
                raise SystemExit(f'la_kernel.py: op {o.op} ({OPS.get(o.op, "?")}) is not in the kernel yet')
            p = self.array(o.p, ARRAY[o.op]) if o.op in ARRAY else 0
            out += self.resolve([syms[OPS[o.op]], o.d, o.a, o.b, o.c, o.e, p, 0], OPS[o.op])
            k += 1
        return [u32(w) for w in out] + [syms['G_END']] + [0] * (OP_SIZE - 1)

    def chain(self, buf, syms):
        out, k, ch = [], 0, self.md.chain
        recs = []
        _paired.clear()
        self.pairs = 0
        while ch[k].kind:
            g = ch[k]
            if g.kind not in STAGES or STAGES[g.kind] not in syms:
                raise SystemExit(f'la_kernel.py: stage {g.kind} ({STAGES.get(g.kind, "?")}) is not in the kernel yet')
            o = list(g.o)
            if g.kind == 3 and g.cb:                         # a fixed first-order filter: its b0 b1 a1 as constants
                o[:3] = self.const([g.cb[0], g.cb[1], g.ca[0]])
            elif g.kind in (5, 7):                           # a biquad: its five coefficients as operands
                if g.cb:
                    ks = self.const([g.cb[0], g.cb[1], g.cb[2], g.ca[0], g.ca[1]])
                else:
                    ks = [o[0] + j for j in range(5)]
                o = ks if g.kind == 5 else o[:2] + ks       # (blend: ga gb first)
            label = STAGES[g.kind] if k not in _paired else '(second of a pair)'   # (the pair resolves its words)
            f = fuse_with_next(ch, k)
            if f:
                label = f
                self.pairs += 1
            rec = [syms[label if label[0] != '(' else STAGES[g.kind]], buf + BSTRIDE * g.src + 1, buf + BSTRIDE * g.src2 + 1, buf + BSTRIDE * g.dst + 1, g.st] + \
                (o[:7] if g.kind == 7 else o[:5])           # (the blend has seven operands: words 5-11)
            recs.append([label, rec + [0] * (ST_SIZE - len(rec))])
            k += 1
        for j, (label, rec) in enumerate(recs):
            nxt = recs[j + 1][1] if j + 1 < len(recs) else None
            recs[j][1] = self.resolve(rec, label, nxt)
        for _, rec in recs:
            out += [u32(w) for w in rec]
        return out + [syms['K_END']] + [0] * (ST_SIZE - 1)

    def words(self, base, buf, syms, ext=(0, 0, 0), ddr=0, cold=None):
        """Header + body at base. With cold (an address, DDR2): the parts read only at the take and on a knob change
        (reset, knob programs, constants) go there instead, as self.cold_words; the body keeps what every call
        reads (tick, chain, pool)."""
        md = self.md
        self.pool, self.arrays = [md.pool[k] for k in range(md.npool)], {}
        self.consts, self.cidx = [], {}
        reset, knobs, tick = self.program(md.reset, syms), self.program(md.knobs, syms), self.program(md.tick, syms)
        chain = self.chain(buf, syms)
        if cold is not None:
            a_tick = base + HDR
            a_chain = a_tick + len(tick)
            a_pool = a_chain + len(chain)
            a_reset = cold
            a_knobs = a_reset + len(reset)
            a_consts = a_knobs + len(knobs)
        else:
            a_reset = base + HDR
            a_knobs = a_reset + len(reset)
            a_tick = a_knobs + len(knobs)
            a_chain = a_tick + len(tick)
            a_pool = a_chain + len(chain)
            a_consts = a_pool + len(self.pool)
        kw = list(KNOB_WORDS[:md.nparams]) + [0] * (12 - md.nparams)
        hdr = [md.nparams, md.nwords] + kw + [a_reset, a_knobs, a_tick, a_chain, buf + BSTRIDE * md.out + 1, a_pool,
                                              len(self.consts), a_consts] + list(ext) + [0]
        if cold is not None:
            body = tick + chain + self.pool
            self.cold_words = reset + knobs + self.consts
        else:
            body = reset + knobs + tick + chain + self.pool + self.consts
            self.cold_words = []
        body += [0] * (len(body) & 1)                     # the load copies pairs (and at least 4 words)
        hdr += [ddr, len(body), 0]
        assert len(hdr) == HDR and len(body) >= 4         # (+22 slot table, +23 NSTATE, +24 C_BASE, +25 call count,
        return hdr + body                                 #  +26 the body's DDR2 copy, +27 its words, +28 loaded)


def _writes(ops):
    w, k = set(), 0
    while ops[k].op:
        o = ops[k]
        n = {15: 7, 16: 5, 17: 5}.get(o.op, 1)              # TONE3, SHELF, PEAK write several words
        w |= set(range(o.d, o.d + n))
        k += 1
    return w


def _reads(ops):
    r, k = set(), 0
    while ops[k].op:
        o = ops[k]
        r |= {x for x in (o.a, o.b, o.c, o.e) if x >= 0} if o.op != 15 else set(range(o.a, o.a + 6))
        k += 1
    return r


def _live_in(ops):
    """Words a program reads before it writes them (its inputs from outside)."""
    seen, live, k = set(), set(), 0
    while ops[k].op:
        o = ops[k]
        rd = set(range(o.a, o.a + 6)) if o.op == 15 else {x for x in (o.a, o.b, o.c, o.e) if x >= 0}
        live |= rd - seen
        n = {15: 7, 16: 5, 17: 5}.get(o.op, 1)
        seen |= set(range(o.d, o.d + n))
        k += 1
    return live


def check_cache(md):
    """The knob cache skips the knob program when the knobs are as last time: sound only if no knob result that
    the chain or the tick program reads is also written by the tick program or a stage. Raise if a model breaks it."""
    kw = _writes(md.knobs)
    other = _writes(md.tick)
    needed = _live_in(md.tick)
    k, ch = 0, md.chain
    while ch[k].kind:
        g = ch[k]
        n = {3: 1, 4: 2, 5: 2, 6: 3, 7: 2, 8: 2, 9: 3, 10: 2, 11: 1}.get(g.kind, 0)
        other |= set(range(g.st, g.st + n))
        if g.kind == 8:
            other |= {g.o[3], g.o[4]}
        needed |= {x for x in g.o if x >= 0}
        if g.kind == 6:                                      # TDF3 reads seven words from o[0]
            needed |= set(range(g.o[0], g.o[0] + 7))
        if g.kind == 5 and not g.cb:
            needed |= set(range(g.o[0], g.o[0] + 5))
        k += 1
    clash = sorted(kw & needed & other)
    if clash:
        raise SystemExit(f'la_kernel.py: the knob program\'s results {clash} are written elsewhere too: the cache '
                         'would be wrong')


# ------------------------------------------------------------------ the kernel's Spec

class EngineSpec(kr.Spec):
    def __init__(self, name):
        self.md = c_model(name)
        md = self.md
        order = [md.params[k].id.decode() for k in range(md.nparams)]
        tab = Tables(md, opv_fields(ASM))
        tab.words(0, 0, _Lenient({}))                     # (how many constants the slot holds)
        nconst = len(tab.consts)
        st = [f'W{k}' for k in range(md.nwords)] + ['KV'] + [f'K{k}' for k in range(md.nparams)]
        tab.cbase = 2 + len(st)
        st += [f'C{k}' for k in range(nconst)]
        super().__init__(name, ASM, 'LIGHTAMP_ENTRY', knobs=dict(zip(order, KNOB_WORDS)), int_knobs=set(),
                         order=order, state=st,
                         constants={}, nslots=2,
                         max_cycles=40000)
        self.defaults = {md.params[k].id.decode(): md.params[k].def_ for k in range(md.nparams)}
        self.tab = tab
        check_cache(md)
        self.places['b2'] = (0xC4EF8, 0xC5A00, 0xE4850)    # a check-only placement (as Cleanface's)



# LA_DEBUG=1 (environment): a 26-word debug area LADBG at the start of the per-sample data (data0) that the Probe's
# Mode Mem can read on the unit, and four hooks in the kernel filling it (otherwise the hooks are comments and the
# image is as before). Words: 0 'LADB' (each call with a slot), 1 calls with a slot, 2 claim attempts, 3 of them with a
# slot word set (a re-claim: the slot word or the slot's owner changed), 4 that slot word, 5 the owner found, 6 the
# model's call count then, 7 slots taken (state reset), 8 the call count then, 9 pass-throughs, 10 the constants' XOR
# (reference), 11 reference valid, 12 its slot, 13 constants changed (count), 14 the call count then, 15 the XOR then,
# 16 the instance (I0) at the last re-claim.
LA_DEBUG = bool(os.environ.get('LA_DEBUG'))
# LA_COLD: DDR2 address for each model's reset, knob programs and constants (read at the take and on a knob change
# only); unset or 'off': everything stays in the table body (Block 3)
LA_COLD = None if os.environ.get('LA_COLD', '0x326000').lower() in ('', 'off', 'none') else int(os.environ.get('LA_COLD', '0x326000'), 0)
DBG_HOOKS = {
    '    // DBG_CLAIM': """    R15 = DM(LADBG + 2);
    R15 = R15 + 1;
    DM(LADBG + 2) = R15;
    R11 = PASS R11;
    IF EQ JUMP dbg_c1;
    R15 = DM(LADBG + 3);
    R15 = R15 + 1;
    DM(LADBG + 3) = R15;
    DM(LADBG + 4) = R11;
    DM(LADBG + 5) = R13;
    DM(LADBG + 6) = R9;
    DM(LADBG + 16) = R10;
dbg_c1:""",
    '    // DBG_TAKE': """    R13 = DM(LADBG + 7);
    R13 = R13 + 1;
    DM(LADBG + 7) = R13;
    DM(LADBG + 8) = R9;
    R13 = 0;
    DM(LADBG + 11) = R13;""",
    '    // DBG_PASS': """    R7 = DM(LADBG + 9);
    R7 = R7 + 1;
    DM(LADBG + 9) = R7;""",
    '    // DBG_HAVE': """    R12 = 0x4C414442;
    DM(LADBG + 0) = R12;
    R12 = DM(LADBG + 1);
    R12 = R12 + 1;
    DM(LADBG + 1) = R12;
    R14 = PM(20, I9);
    R14 = PASS R14;
    IF EQ JUMP dbg_h9;
    R13 = PM(24, I9);
    R12 = I3;
    R12 = R12 + R13;
    I4 = R12;
    R12 = 0;
dbg_h1:
    R15 = DM(I4, 1);
    R12 = R12 XOR R15;
    R14 = R14 - 1;
    IF NE JUMP dbg_h1;
    R13 = DM(LADBG + 11);
    R13 = PASS R13;
    IF EQ JUMP dbg_h2;
    R13 = DM(LADBG + 12);
    R15 = I3;
    COMP(R13, R15);
    IF NE JUMP dbg_h2;
    R13 = DM(LADBG + 10);
    COMP(R12, R13);
    IF EQ JUMP dbg_h9;
    R13 = DM(LADBG + 13);
    R13 = R13 + 1;
    DM(LADBG + 13) = R13;
    DM(LADBG + 14) = R9;
    DM(LADBG + 15) = R12;
dbg_h2:
    DM(LADBG + 10) = R12;
    R15 = I3;
    DM(LADBG + 12) = R15;
    R15 = 1;
    DM(LADBG + 11) = R15;
dbg_h9:
    I4 = MODIFY(I3, 2);""",
}


class SharedEngine:
    """One copy of the kernel for several models: a stub per model (LA_ENTRY_<MODEL>) sets I9 to the model's table;
    SAVE, XSAVE and the buffers are shared (one block runs at a time); each model has its table, slot table, slots."""
    XS = 25

    def __init__(self, names):
        self.models = [EngineSpec(n) for n in names]
        assert len({m.md.nparams for m in self.models}) == 1, 'the knob test is shared: one knob count'
        self.name, self.asm = '+'.join(names), ASM
        self.places = {'b2': (0xC4EF8, 0xC5A00, 0xE4850 - 0x1000)}   # check-only (room for three models' data)
        self._cache, self.tables_at, self.sends = {}, {}, {}
        for m in self.models:
            m.places = self.places
            m.entry = 'LA_ENTRY_' + m.name.upper()
            m.assemble = (lambda place, m=m: self.assemble_for(m, place))

    def layout(self, place, syms):
        """(code, data0, [(name, addr, words)] in sections, end of the first section). The per-sample data (saves,
        buffers, slots) at data0; the tables after it, or at tables_at[place] (Block 3, by the code) if given."""
        code, _, data0 = self.places[place]
        hot, a = [], data0
        if LA_DEBUG:
            hot.append(('LADBG', a, [0] * 26)); a += 26
        hot.append(('SAVE', a, [0] * 21)); a += 21
        hot.append(('XSAVE', a, [0] * self.XS)); a += self.XS
        a += a & 1                                        # R0-R15, S0-S15 as SIMD pairs (even addresses)
        hot.append(('RSAVE', a, [0] * 32)); a += 32
        buf = a
        hot.append(('LABUF', a, [0] * (NBUF * BSTRIDE))); a += NBUF * BSTRIDE
        ts = {}
        for m in self.models:
            u = m.name.upper()
            ts[u] = a
            slots = a + m.nslots
            hot.append((f'T_SLOTBASE_{u}', a, [slots + m.slotw * k for k in range(m.nslots)]))
            hot.append((f'SLOTS_{u}', slots, [0] * (m.slotw * m.nslots)))
            a = slots + m.slotw * m.nslots
        hot_end = a
        t0 = self.tables_at.get(place)
        if t0 is None and data0 < 0xD0000 <= code:       # data in Block 2, code in Block 3: the tables end where
            n_tab = sum(len(m.tab.words(0, 0, _Lenient({}), cold=LA_COLD)) for m in self.models)    # the code starts
            t0 = 0xE0000 + (code - 0xE0000) * 3 // 2 - n_tab
        tabs, a = [], (hot_end if t0 is None else t0)
        sends, colds = [], []                             # [(address, words)]: the bodies, sent by the ARM at start-up
        cold = LA_COLD
        for m in self.models:
            u = m.name.upper()
            base = a
            w = m.tab.words(base, buf, syms, (ts[u], m.nstate, m.tab.cbase), cold=cold)
            sends.append((base + HDR, w[HDR:]))
            if cold is not None:
                colds.append((cold, m.tab.cold_words))
                cold += len(m.tab.cold_words) + (len(m.tab.cold_words) & 1)
            tabs.append((f'LAMODEL_{u}', base, w[:HDR] + [0] * (len(w) - HDR)))    # the body: zeros until loaded
            m.extra_writes = [('XSAVE', self.XS), ('RSAVE', 32), ('LABUF', NBUF * BSTRIDE), (base + 25, base + 26), (base + 28, base + 29),
                              (base + HDR, base + len(w))]
            if LA_DEBUG:
                m.extra_writes.append(('LADBG', 26))
            a += len(w)
        self.cold_end = cold
        self.sends[place] = colds + sends + [(addr - 1, [1]) for addr, _ in sends]     # then each "loaded" word (+28)
        self.tables_end = a
        secs = [hot, tabs] if t0 is not None else [hot + tabs]
        return code, data0, secs, (hot_end if t0 is not None else a)

    def text(self, place, syms):
        code, data0, secs, end = self.layout(place, syms)
        m0 = self.models[0]
        equ = [f'.equ LA_HDR, {HDR}', '.equ S_OWNER, 0', '.equ S_LAST, 1', f'.equ P_SLOT, {kr.P_SLOT}', f'.equ NSLOTS, {m0.nslots}',
               f'.equ STALE, {kr.STALE}']
        equ += [f'.equ {name}, {addr:#x}' for sec in secs for name, addr, _ in sec]
        data = []
        for sec in secs:
            data += [f'.section dm {sec[0][1]:#x}'] + ['.word ' + ', '.join(f'{w:#010x}' for w in words) for _, _, words in sec]
        stubs = []
        for m in self.models:
            stubs += [f'{m.entry}:', '    DM(SAVE + 0) = MODE1;', '    BIT CLR MODE1 PEYEN | BDCST9;',
                      '    JUMP la_go (DB);', f'    DM(XSAVE + {self.XS - 1}) = I9;', f'    I9 = LAMODEL_{m.name.upper()};']
        src = opv_inline(open(self.asm).read()).replace('    // KNOB_CMP', knob_cmp(m0.md.nparams))
        for hook, code_ in DBG_HOOKS.items():
            assert src.count(hook) == 1, hook
            if LA_DEBUG:
                src = src.replace(hook, code_)
        assert src.count('// ENTRIES') == 1 and src.count('// EQUS') == 1 and src.count('.section pm 0x0c4ef8') == 1
        src = src.replace('// ENTRIES', '\n'.join(stubs) + '\n// ENTRIES')
        src = src.replace('.section pm 0x0c4ef8', f'.section pm {code:#08x}')
        return src.replace('// EQUS', '\n'.join(equ + data)), (data0, end)

    def sizes(self):
        """(per-sample data words, table words, instructions): independent of the place."""
        self.places['size'] = (0xE3000, 0xE3800, 0xC6F00)
        self.tables_at['size'] = 0xC0000
        _, _, _, end, data = self.assemble('size')
        return data[1] - data[0], self.tables_end - 0xC0000, end - 0xE3000

    def source(self, place):
        names = set(OPS.values()) | set(STAGES.values()) | {'K_END', 'S_BQ2', 'S_BQG', 'S_GAIN2', 'G_END'}
        src, _ = self.text(place, _Lenient({n: 0 for n in names}))     # pass 1: the code's addresses
        _, syms = sasm.assemble(src, os.path.basename(self.asm))
        return self.text(place, syms)

    def assemble(self, place):
        key = (place, self.places[place], self.tables_at.get(place))
        if key not in self._cache:
            src, data = self.source(place)
            secs, syms = sasm.assemble(src, os.path.basename(self.asm))
            pm = [s for s in secs if s.kind == 'pm']
            end = max(s.addr + len(s.words) for s in pm)
            code, code_end, _ = self.places[place]
            assert min(s.addr for s in pm) == code and end <= code_end, f'{self.name}: code {code:#x}..{end:#x}, past {code_end:#x}'
            base = code & ~0xFFFF
            if data[0] & ~0xFFFF == base:
                assert data[1] <= base + (code - base) * 3 // 2, f'{self.name}: data to {data[1]:#x} runs into the code'
            self._cache[key] = (src, secs, syms, end, data)
        return self._cache[key]

    def assemble_for(self, m, place):
        """The shared image, with the symbols the check reads (SLOTS, G_CALLS) as this model's."""
        src, secs, syms, end, data = self.assemble(place)
        syms = dict(syms)
        u = m.name.upper()
        syms['SLOTS'] = syms[f'SLOTS_{u}']
        syms['G_CALLS'] = syms[f'LAMODEL_{u}'] + 25
        d_secs, _ = sasm.assemble(''.join(f'.section dm {a:#x}\n.word ' + ', '.join(f'{w:#010x}' for w in ws) + '\n'
                                          for a, ws in self.sends[place]), 'sent')     # as the ARM's start-up send leaves them
        return src, list(secs) + list(d_secs), syms, end, data


class _Lenient(dict):
    """Pass 1's symbols: every handler 'present' at 0, so a model's ops lay out before the code is known."""
    def __contains__(self, k):
        return True

    def __getitem__(self, k):
        return 0


# ------------------------------------------------------------------ the check

def cases(spec):
    d = dict(spec.defaults)
    order = spec.order
    return [
        d,
        {k: (1.0 if k in ('drive', 'drive1', 'drive2', 'sag') else v) for k, v in d.items()},   # pushed
        {k: 0.0 for k in order},
        {k: 1.0 for k in order},
        {k: (0.9 if n % 2 else 0.2) for n, k in enumerate(order)},
        {k: 9.0 for k in order},                                                              # out of range
        {k: -9.0 for k in order},
    ]


def main():
    a = sys.argv[1:]
    if not a or a[0].startswith('-'):
        sys.exit(__doc__)
    names = a[0].split(',')
    eng = SharedEngine(names)
    import ssim
    ssim.RECIPS_HW = True
    if '-o' in a:
        src, *_ = eng.assemble('b2')
        open(a[a.index('-o') + 1], 'w').write(src)
    if '--check' in a:
        secs = float(a[a.index('--seconds') + 1]) if '--seconds' in a else 1.0
        for spec in eng.models:
            try:
                kr.check(spec, 'b2', cases(spec), lambda r, spec=spec: {k: r.uniform(0, 1) for k in spec.order}, secs)
            except AssertionError as ex:
                sys.exit(f'la_kernel.py: {spec.name}: CHECK FAILED: {ex}')
        print('CHECK OK')


if __name__ == '__main__':
    main()
