"""ssim_go - the Go port of ssim (tools/sharc/ssimgo), behind ssim.Sim's interface.

    import ssim_go; sim = ssim_go.Sim()          # as ssim.Sim(), much faster
    ssim_go.Lockstep()                          # ssim.Sim run beside the Go port, compared after every instruction

Sim keeps the registers, flags and stacks in Python (as ssim.Sim does, so every helper of ssim.Sim works) and hands
them to Go for call() / step(); memory lives in Go (dm / pm are dict-like views). A program's stores cannot be
wrapped from Python: use watch_writes() / take_writes() and pm_view() instead of replacing sim.wr.
Build the DLL: python tools/sharc/ssim_go.py --build (needs Go and a 64-bit gcc; see BUILD below).
"""
import ctypes
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ssim  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
DLL = os.path.join(ROOT, 'build', 'ssimgo', 'ssimgo.dll')
# SSIM_STALLS=1: add the block-conflict stalls (a data access to the instruction's own block, or a second one to the block
# of the first) to cycles, as the HX Effects unit pays them (Twofold's data in Block 3 vs Block 2, 2026-12-16)
# SSIM_HW=1: both, at the costs fitted to the unit (2026-12-16: Twofold with its data in Block 3 and in Block 2, Fried Egg
# and Claudia timed on the unit; 4 cycles a non-delayed taken branch fits all four to within ~1 %; the DB costs assume
# the two delay slots do useful work; loops are zero-overhead)
# SSIM_HW=2: the block-conflict stalls, the pipeline hazards of the Programming Reference (multiplier operands, fixed
# after a float multiply, address registers used just after a load, MODE1/2 writes, a conditional branch after a compute,
# short counter loops) and its branch costs (3 a taken branch, 1 a delayed one)
# SSIM_HAZARDS=1: the pipeline hazards alone
HW2 = os.environ.get('SSIM_HW') == '2'
HW = bool(os.environ.get('SSIM_HW'))
STALLS = int(HW or bool(os.environ.get('SSIM_STALLS')))
HAZARDS = int(HW2 or bool(os.environ.get('SSIM_HAZARDS')))
# SSIM_BRANCH="jump,jump_db,rts,rts_db,loop": cycles added per taken branch of each kind (default all 0: cycles = instructions)
BRANCH = [int(x) for x in os.environ.get('SSIM_BRANCH', '3,1,3,1,0' if HW2 else '4,2,4,2,0' if HW else '0,0,0,0,0').split(',')]
STAT_NAMES = ('fetch', 'pair', 'b0', 'b1', 'b2', 'b3', 'ext', 'stalls', 'jump', 'jump_db', 'rts', 'rts_db', 'loop', 'branch_cycles',
              'hz_mul_operands', 'hz_fixed_after_fmul', 'hz_dag_load', 'hz_mode', 'hz_cond_branch', 'hz_short_loop')
GO = os.environ.get('SSIM_GO_TOOLCHAIN', 'E:/Tools/go/bin/go.exe')
GCC_DIR = os.environ.get('SSIM_GO_GCC_DIR', 'C:/QMK_MSYS/mingw64/bin')
NSTATE = 178
_lib = None


def build():
    os.makedirs(os.path.dirname(DLL), exist_ok=True)
    env = dict(os.environ, CGO_ENABLED='1', CC='gcc', PATH=GCC_DIR + os.pathsep + os.environ['PATH'])
    for k, sub in (('GOCACHE', 'gocache'), ('GOPATH', 'gopath')):
        env.setdefault(k, os.path.join(os.path.dirname(os.path.dirname(GO)), '..', sub))
    subprocess.run([GO, 'build', '-buildmode=c-shared', '-o', DLL, '.'], cwd=os.path.join(HERE, 'ssimgo'), env=env,
                   check=True)


def lib():
    global _lib
    if _lib is None:
        src = max(os.path.getmtime(os.path.join(HERE, 'ssimgo', f)) for f in os.listdir(os.path.join(HERE, 'ssimgo'))
                  if f.endswith('.go'))
        if not os.path.exists(DLL) or os.path.getmtime(DLL) < src:
            build()
        L = ctypes.CDLL(DLL)
        i32, i64, u32, u64 = ctypes.c_int32, ctypes.c_int64, ctypes.c_uint32, ctypes.c_uint64
        P = ctypes.POINTER
        sig = {'ssim_new': ([i32], i32), 'ssim_free': ([i32], None), 'ssim_recips_table': ([P(u32)], None),
               'ssim_opts': ([i32, i32], None), 'ssim_view': ([i32, i64, i64, i64], None),
               'ssim_err': ([i32, ctypes.c_char_p, i32], None), 'ssim_pm_set': ([i32, i64, P(u64), i32], None),
               'ssim_pm_get': ([i32, i64, P(u64)], i32), 'ssim_pm_del': ([i32, i64], None),
               'ssim_dm_set': ([i32, u32, P(u32), i32], None), 'ssim_dm_get': ([i32, u32, P(u32), i32], None),
               'ssim_dm_has': ([i32, u32], i32), 'ssim_rd': ([i32, u32], u32), 'ssim_wr': ([i32, u32, u32], None),
               'ssim_get_state': ([i32, P(u32)], None), 'ssim_set_state': ([i32, P(u32)], None),
               'ssim_get_stacks': ([i32, P(i64), i32, P(i64), i32, P(u32), i32, P(i32)], None),
               'ssim_set_stacks': ([i32, P(i64), i32, P(i64), i32, P(u32), i32], None),
               'ssim_take_writes': ([i32, P(u32), i32], i32), 'ssim_flag_log': ([i32, P(i64), i32], i32),
               'ssim_step': ([i32], i32), 'ssim_call': ([i32, i64, i64], i64),
               'ssim_stats': ([i32, P(i64), i32], None), 'ssim_branch_cost': ([i32, P(i64)], None)}
        for name, (args, res) in sig.items():
            f = getattr(L, name)
            f.argtypes, f.restype = args, res
        import json
        t = json.load(open(os.path.join(HERE, 'recips_table.json')))
        L.ssim_recips_table((ctypes.c_uint32 * 128)(*t))
        _lib = L
    return _lib


class _Mem:
    """dict-like view of the Go memory: get, [], in, update (raw: no logging, no pm view, as ssim.Sim.dm)."""

    def __init__(self, h, pm):
        self.h, self.isp = h, pm

    def _get(self, a):
        L = lib()
        if self.isp:
            v = ctypes.c_uint64()
            return v.value if L.ssim_pm_get(self.h, a, ctypes.byref(v)) else None
        if not L.ssim_dm_has(self.h, a & 0xFFFFFFFF):
            return None
        v = ctypes.c_uint32()
        L.ssim_dm_get(self.h, a & 0xFFFFFFFF, ctypes.byref(v), 1)
        return v.value

    def get(self, a, default=None):
        v = self._get(a)
        return default if v is None else v

    def __getitem__(self, a):
        v = self._get(a)
        if v is None:
            raise KeyError(a)
        return v

    def __contains__(self, a):
        return self._get(a) is not None

    def __setitem__(self, a, v):
        self.put(a, [v])

    def put(self, a, words):
        L = lib()
        if self.isp:
            L.ssim_pm_set(self.h, a, (ctypes.c_uint64 * len(words))(*[w & 0xFFFFFFFFFFFF for w in words]), len(words))
        else:
            L.ssim_dm_set(self.h, a & 0xFFFFFFFF, (ctypes.c_uint32 * len(words))(*[w & 0xFFFFFFFF for w in words]),
                          len(words))

    def read(self, a, n):
        buf = (ctypes.c_uint32 * n)()
        lib().ssim_dm_get(self.h, a & 0xFFFFFFFF, buf, n)
        return list(buf)

    def update(self, d):
        items = sorted(d.items())
        i = 0
        while i < len(items):                     # contiguous runs in one call each
            j = i + 1
            while j < len(items) and items[j][0] == items[j - 1][0] + 1:
                j += 1
            self.put(items[i][0], [v for _, v in items[i:j]])
            i = j


def push(h, s):
    """ssim.Sim-style Python state (registers, flags, stacks) into Go handle h."""
    L = lib()
    st = (ctypes.c_uint32 * NSTATE)()
    st[0:128] = [v & 0xFFFFFFFF for v in s.u]
    st[128:160] = [v & 0xFFFFFFFF for v in s.alt]
    st[160:163] = s.mrf
    st[163:166] = s.mrb
    st[166] = s._pack_flags()
    st[167] = s.srrf
    st[168] = (-1 if s._pey_eff is None else int(s._pey_eff)) & 0xFFFFFFFF
    st[169] = (-1 if s._pey_next is None else int(s._pey_next)) & 0xFFFFFFFF
    pb = s.pending_branch
    st[170], st[171] = (pb[1], pb[0]) if pb else (0, 0)
    st[172], st[173] = s.pc & 0xFFFFFFFF, s.pc >> 32
    st[174], st[175] = s.cycles & 0xFFFFFFFF, s.cycles >> 32
    L.ssim_set_state(h, st)
    lp = [x for l in s.loops for x in l]
    L.ssim_set_stacks(h, (ctypes.c_int64 * max(1, len(lp)))(*lp), len(s.loops),
                      (ctypes.c_int64 * max(1, len(s.pcstk)))(*s.pcstk), len(s.pcstk),
                      (ctypes.c_uint32 * max(1, 4 * len(s.stsstk)))(*[x for e in s.stsstk for x in e]), len(s.stsstk))


def pull(h, s):
    """Go handle h's state into the ssim.Sim-style object s."""
    L = lib()
    st = (ctypes.c_uint32 * NSTATE)()
    L.ssim_get_state(h, st)
    s.u[:] = st[0:128]
    s.alt[:] = st[128:160]
    s.mrf[:], s.mrb[:] = st[160:163], st[163:166]
    s._unpack_flags(st[166])
    s.srrf = st[167]
    pe, pn = ctypes.c_int32(st[168]).value, ctypes.c_int32(st[169]).value
    s._pey_eff = None if pe < 0 else bool(pe)
    s._pey_next = None if pn < 0 else bool(pn)
    s.pending_branch = (st[171], st[170]) if st[170] else None
    s.pc = st[172] | st[173] << 32
    s.cycles = st[174] | st[175] << 32
    nl, npc = st[176], st[177]
    cnt = (ctypes.c_int32 * 3)()
    L.ssim_get_stacks(h, None, 0, None, 0, None, 0, cnt)
    nl, npc, ns = cnt[0], cnt[1], cnt[2]
    lp, pc, ss = (ctypes.c_int64 * max(1, 3 * nl))(), (ctypes.c_int64 * max(1, npc))(), (ctypes.c_uint32 * max(1, 4 * ns))()
    L.ssim_get_stacks(h, lp, nl, pc, npc, ss, ns, cnt)
    s.loops = [[lp[3 * i], lp[3 * i + 1], lp[3 * i + 2]] for i in range(nl)]
    s.pcstk = list(pc[:npc])
    s.stsstk = [tuple(ss[4 * i:4 * i + 4]) for i in range(ns)]


def _err(h):
    b = ctypes.create_string_buffer(512)
    lib().ssim_err(h, b, 512)
    return b.value.decode()


class Sim(ssim.Sim):
    def __init__(self, byte_mode=False, hle=None):
        if hle:
            raise ssim.SimError('ssim_go: high-level hooks need ssim.Sim')
        super().__init__(byte_mode=byte_mode)
        self.h = lib().ssim_new(int(byte_mode))
        self.dm, self.pm = _Mem(self.h, False), _Mem(self.h, True)
        self.stsstk = []
        self._watch = False

    def __del__(self):
        if _lib is not None and getattr(self, 'h', None):
            _lib.ssim_free(self.h)

    def _opts(self):
        lib().ssim_opts(self.h, int(self.strict_cbufen) | 2 * int(ssim.RECIPS_HW) | 4 * int(self._watch) | 8 * STALLS | 16 * HAZARDS)
        lib().ssim_branch_cost(self.h, (ctypes.c_int64 * 5)(*BRANCH))

    def stats(self, clear=False):
        """The block-conflict counts: {fetch, pair, b0..b3, ext, stalls} (stalls: added to cycles only with SSIM_STALLS=1)."""
        out = (ctypes.c_int64 * len(STAT_NAMES))()
        lib().ssim_stats(self.h, out, int(clear))
        return dict(zip(STAT_NAMES, list(out)))

    def load(self, sections):
        for s in sections:
            (self.pm if s.kind == 'pm' else self.dm).put(s.addr, list(s.words))

    def rd(self, a):
        return lib().ssim_rd(self.h, a & 0xFFFFFFFF)

    def wr(self, a, v):
        self._opts()
        lib().ssim_wr(self.h, a & 0xFFFFFFFF, v & 0xFFFFFFFF)

    def rd8(self, a):
        w = self.dm.get((a >> 2 if self.byte_mode else a) & 0xFFFFFFFF, 0)
        return (w >> ((a & 3) * 8)) & 0xFF

    def wr8(self, a, b):
        wa = (a >> 2 if self.byte_mode else a) & 0xFFFFFFFF
        sh = (a & 3) * 8
        self.dm[wa] = (self.dm.get(wa, 0) & ~(0xFF << sh)) | ((b & 0xFF) << sh)

    def watch_writes(self, on=True):
        self._watch = on
        if on:
            self.take_writes()

    def take_writes(self):
        L = lib()
        n = L.ssim_take_writes(self.h, None, 0)
        buf = (ctypes.c_uint32 * max(1, n))()
        L.ssim_take_writes(self.h, buf, n)
        return list(buf[:n])

    def pm_view(self, code48, base, words):
        lib().ssim_view(self.h, code48, base, words)

    @property
    def flag_log_go(self):
        L = lib()
        n = L.ssim_flag_log(self.h, None, 0)
        buf = (ctypes.c_int64 * max(1, 2 * n))()
        L.ssim_flag_log(self.h, buf, n)
        return [(buf[2 * i], buf[2 * i + 1]) for i in range(n)]

    def step(self):
        if 'wr' in self.__dict__:
            raise ssim.SimError('ssim_go: sim.wr was replaced; use watch_writes() / pm_view()')
        self._opts()
        push(self.h, self)
        r = lib().ssim_step(self.h)
        pull(self.h, self)
        if r < 0:
            raise ssim.SimError(_err(self.h))
        return bool(r)

    def call(self, entry, limit=50_000_000):
        if 'wr' in self.__dict__:
            raise ssim.SimError('ssim_go: sim.wr was replaced; use watch_writes() / pm_view()')
        self._opts()
        self.pc, self.pcstk, self.loops, self.pending_branch = entry, [], [], None
        push(self.h, self)
        n = lib().ssim_call(self.h, entry, limit)
        pull(self.h, self)
        if n < 0:
            raise ssim.SimError(_err(self.h))
        return n


class _LoggedDict(dict):
    """pm for Lockstep: remembers the keys set, so a caller's own writes to it reach the Go copy too."""

    def __init__(self, *a):
        super().__init__(*a)
        self.dirty = set()

    def __setitem__(self, k, v):
        self.dirty.add(k)
        super().__setitem__(k, v)

    def update(self, *a, **kw):
        d = dict(*a, **kw)
        self.dirty.update(d)
        super().update(d)


class Lockstep(ssim.Sim):
    """ssim.Sim (the reference, which callers see and may wrap) with the Go port run beside it on every call():
    after every instruction the registers, flags, stacks and the words written must agree; at the end, all memory."""
    checked = 0

    def __init__(self, byte_mode=False, hle=None):
        if hle:
            raise ssim.SimError('ssim_go.Lockstep: high-level hooks are not ported')
        super().__init__(byte_mode=byte_mode)
        self.stsstk = []
        self.h = lib().ssim_new(int(byte_mode))
        self.gview = None
        self.pm = _LoggedDict()

    def pm_view(self, code48, base, words):
        self.gview = (code48, base, words)

    def _sync_mem(self):
        L = lib()
        gm, gp = _Mem(self.h, False), _Mem(self.h, True)
        gm.update(self.dm)
        gp.update(self.pm)

    def call(self, entry, limit=50_000_000):
        L = lib()
        self.pc, self.pcstk, self.loops, self.pending_branch = entry, [], [], None
        self._sync_mem()
        L.ssim_opts(self.h, int(self.strict_cbufen) | 2 * int(ssim.RECIPS_HW) | 4)
        if self.gview:
            L.ssim_view(self.h, *self.gview)
        push(self.h, self)
        L.ssim_take_writes(self.h, (ctypes.c_uint32 * 1)(), 0)
        py_writes = []
        wr0 = self.wr

        def logged(a, v):
            py_writes.append(a & 0xFFFFFFFF)
            wr0(a, v)
        self.wr = logged
        shadow = ssim.Sim()
        start = self.cycles
        try:
            while True:
                pc0 = self.pc
                if self.pm.dirty:                   # code the caller (or a write hook) changed since the last step
                    _Mem(self.h, True).update({k: self.pm[k] for k in self.pm.dirty})
                    self.pm.dirty.clear()
                try:
                    r = ssim.Sim.step(self)
                except ssim.SimError as e:
                    if L.ssim_step(self.h) >= 0:
                        raise AssertionError(f'Python failed at pc {pc0:#x} ({e}) where Go did not')
                    raise
                g = L.ssim_step(self.h)
                if g < 0:
                    raise AssertionError(f'Go failed at pc {pc0:#x} where Python did not: {_err(self.h)}')
                shadow.u, shadow.alt, shadow.mrf, shadow.mrb = list(self.u), list(self.alt), [0] * 3, [0] * 3
                shadow.stsstk = []
                pull(self.h, shadow)
                diff = self._diff(shadow)
                if bool(g) != r:
                    diff.append(f'continue {r} vs {bool(g)}')
                n = L.ssim_take_writes(self.h, None, 0)
                buf = (ctypes.c_uint32 * max(1, n))()
                L.ssim_take_writes(self.h, buf, n)
                gw = list(buf[:n])
                if gw != py_writes:
                    diff.append(f'writes {[hex(a) for a in py_writes]} vs {[hex(a) for a in gw]}')
                else:
                    for a in set(gw):
                        if L.ssim_rd(self.h, a) != (self.rd(a) & 0xFFFFFFFF):
                            diff.append(f'DM[{a:#x}] {self.rd(a):#x} vs {L.ssim_rd(self.h, a):#x}')
                py_writes.clear()
                Lockstep.checked += 1
                if diff:
                    raise AssertionError(f'lockstep: after pc {pc0:#x} (word {self.pm.get(pc0, 0):012x}): ' + '; '.join(diff[:8]))
                if not r:
                    break
                if self.cycles - start > limit:
                    raise ssim.SimError(f'no return after {limit} instructions (pc {self.pc:#x})')
        finally:
            self.wr = wr0
        gm = _Mem(self.h, False)
        for a, v in self.dm.items():
            if gm.get(a, 0) != v:
                raise AssertionError(f'lockstep: at the end DM[{a:#x}] {v:#x} vs {gm.get(a, 0):#x}')
        for a, v in self.pm.items():
            if _Mem(self.h, True).get(a) != v:
                raise AssertionError(f'lockstep: at the end PM[{a:#x}] differs')
        return self.cycles - start

    def _diff(self, g):
        d = []
        for k in range(128):
            if k == 0x69:
                continue
            if (self.u[k] & 0xFFFFFFFF) != g.u[k]:
                d.append(f'u[{k:#x}] {self.u[k]:#x} vs {g.u[k]:#x}')
        for k in range(32):
            if (self.alt[k] & 0xFFFFFFFF) != g.alt[k]:
                d.append(f'alt[{k}] {self.alt[k]:#x} vs {g.alt[k]:#x}')
        for nm in ('mrf', 'mrb', 'pc', 'cycles', 'srrf', 'pending_branch', '_pey_eff', '_pey_next'):
            a, b = getattr(self, nm), getattr(g, nm)
            if nm == 'pending_branch' and a:
                a = (a[0] & 0xFFFFFFFF, a[1])
            if a != b:
                d.append(f'{nm} {a} vs {b}')
        if self._pack_flags() != g._pack_flags():
            d.append(f'flags {self._pack_flags():#x} vs {g._pack_flags():#x}')
        if [list(l) for l in self.loops] != g.loops:
            d.append(f'loops {self.loops} vs {g.loops}')
        if self.pcstk != g.pcstk:
            d.append(f'pcstk {self.pcstk} vs {g.pcstk}')
        if [tuple(x) for x in self.stsstk] != g.stsstk:
            d.append(f'stsstk {self.stsstk} vs {g.stsstk}')
        return d


if __name__ == '__main__':
    if '--build' in sys.argv:
        build()
        print('built', DLL)


if os.environ.get('SSIM_GO') == 'lockstep':
    import atexit
    atexit.register(lambda: print(f'ssim_go lockstep: {Lockstep.checked} instructions compared, all identical',
                                  file=sys.stderr))
