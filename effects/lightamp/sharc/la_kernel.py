#!/usr/bin/env python3
"""la_kernel.py - build and check the light amp engine kernel (lightamp_kernel.asm) with one model's table.

usage: la_kernel.py MODEL [-o out.asm] [--check] [--seconds S] [--place b2]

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
NBUF, TICK, HDR = 3, 16, 22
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
    """The knob cache's test, unrolled: on to k_calc unless KV is set and every knob word is as cached."""
    e = ['    R13 = DM(ST_KV, I3);', '    R13 = PASS R13;', '    IF EQ JUMP k_calc;', '    R12 = 0;']
    for k in range(n):
        e += [f'    R0 = DM({KNOB_WORDS[k]}, I0);', f'    R1 = DM(ST_K{k}, I3);', '    R14 = R0 XOR R1;',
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

    def words(self, base, buf, syms):
        md = self.md
        self.pool, self.arrays = [md.pool[k] for k in range(md.npool)], {}
        self.consts, self.cidx = [], {}
        reset, knobs, tick = self.program(md.reset, syms), self.program(md.knobs, syms), self.program(md.tick, syms)
        chain = self.chain(buf, syms)
        a_reset = base + HDR
        a_knobs = a_reset + len(reset)
        a_tick = a_knobs + len(knobs)
        a_chain = a_tick + len(tick)
        a_pool = a_chain + len(chain)
        a_consts = a_pool + len(self.pool)
        kw = list(KNOB_WORDS[:md.nparams]) + [0] * (12 - md.nparams)
        hdr = [md.nparams, md.nwords] + kw + [a_reset, a_knobs, a_tick, a_chain, buf + BSTRIDE * md.out + 1, a_pool,
                                              len(self.consts), a_consts]
        assert len(hdr) == HDR
        return hdr + reset + knobs + tick + chain + self.pool + self.consts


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

    def layout(self, place, syms):
        code, _, data0 = self.places[place]
        lay, a = [], data0
        lay.append(('SAVE', a, [0] * 21)); a += 21
        lay.append(('G_CALLS', a, [0])); a += 1
        lay.append(('XSAVE', a, [0] * 24)); a += 24
        base = a
        n_model = len(self.tab.words(base, 0, syms))      # (its size does not depend on the addresses)
        buf = base + n_model
        lay.append(('LAMODEL', base, self.tab.words(base, buf, syms))); a = buf
        lay.append(('LABUF', a, [0] * (NBUF * BSTRIDE))); a += NBUF * BSTRIDE
        slots = a + self.nslots
        lay.append(('T_SLOTBASE', a, [slots + self.slotw * k for k in range(self.nslots)])); a += self.nslots
        lay.append(('SLOTS', a, [0] * (self.slotw * self.nslots))); a += self.slotw * self.nslots
        self.extra_writes = [('XSAVE', 24), ('LABUF', NBUF * BSTRIDE)]
        return code, data0, lay, a

    def text(self, place, syms):
        code, data0, lay, a = self.layout(place, syms)
        equ = [f'.equ {k}, {v}' for k, v in self.state.items()]
        equ += ['.equ S_OWNER, 0', '.equ S_LAST, 1', f'.equ P_SLOT, {kr.P_SLOT}', f'.equ NSLOTS, {self.nslots}',
                f'.equ NSTATE, {self.nstate}', f'.equ STALE, {kr.STALE}']
        equ += [f'.equ {name}, {addr:#x}' for name, addr, _ in lay]
        data = [f'.section dm {data0:#x}'] + ['.word ' + ', '.join(f'{w:#010x}' for w in words) for _, _, words in lay]
        src = opv_inline(open(self.asm).read()).replace('    // KNOB_CMP', knob_cmp(self.md.nparams))
        equ.append(f'.equ C_BASE, {self.tab.cbase}')
        assert src.count('// EQUS') == 1 and src.count('.section pm 0x0c4ef8') == 1
        src = src.replace('.section pm 0x0c4ef8', f'.section pm {code:#08x}')
        return src.replace('// EQUS', '\n'.join(equ + data)), (data0, a)

    def source(self, place):
        names = set(OPS.values()) | set(STAGES.values()) | {'K_END', 'S_BQ2', 'S_BQG', 'S_GAIN2', 'G_END'}
        dummy = {n: 0 for n in names}                      # pass 1: the code's addresses (the data's size is the same)
        src, _ = self.text(place, _Lenient(dummy))
        _, syms = sasm.assemble(src, os.path.basename(self.asm))
        return self.text(place, syms)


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
    name = a[0]
    spec = EngineSpec(name)
    import ssim
    ssim.RECIPS_HW = True

    def rnd_knobs(r):
        return {k: r.uniform(0, 1) for k in spec.order}
    if '-o' in a:
        src, *_ = spec.assemble('b2')
        open(a[a.index('-o') + 1], 'w').write(src)
    if '--check' in a:
        secs = float(a[a.index('--seconds') + 1]) if '--seconds' in a else 1.0
        try:
            kr.check(spec, 'b2', cases(spec), rnd_knobs, secs)
        except AssertionError as ex:
            sys.exit(f'la_kernel.py: CHECK FAILED: {ex}')
        print('CHECK OK')


if __name__ == '__main__':
    main()
