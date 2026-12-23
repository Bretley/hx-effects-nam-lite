"""spack - pack SHARC statements into fewer instructions (VLIW packing) for sasm.

sasm.assemble(src, pack=True) (or SASM_PACK=1 in the environment) runs this on the statement list before encoding.

Each source statement is a unit. Within a straight-line run (between labels, directives, control flow and anything
the pass does not understand) units are scheduled greedily into words: a unit joins the current word when
  - every unit it depends on is already in an earlier word (a write it reads, a register both write, memory where
    one side stores), or in the current word when the only dependence is that it overwrites what that unit reads
    (an instruction reads all its operands before it writes), and
  - sasm can encode the joined text as one instruction (sasm is the judge of what the hardware allows).
Units that never join: control flow, system registers, conditional statements, statements naming symbols (their
values could change what fits), the two delay-slot statements after a (DB) branch and a DO loop's last statement.
Memory is treated as one place: loads may pass loads, nothing passes a store.
"""
import os
import re

import sasm

_DREG = r'\b([RFS])(\d{1,2})\b'
_BARRIER = re.compile(r'\b(JUMP|CALL|RTS|RTI|DO|LCNTR|PUSH|POP|NOP|IDLE|EMUIDLE|BIT|FLUSH|CJUMP|RFRAME|BITREV|'
                      r'LCE|TF|BM|FLAG\d_IN|' + '|'.join(sasm._SREG7 + sasm._MISC6) + r'|ASTAT|STKY)\b')
_OPWORD = re.compile(r'[-+/]|\b(AND|OR|XOR|NOT|PASS|ABS|FLOAT|FIX|TRUNC|RND|SCALB|MANT|LOGB|RECIPS|RSQRTS|COPYSIGN|'
                     r'MIN|MAX|CLIP|LSHIFT|ASHIFT|ROT|BSET|BCLR|BTGL|FDEP|FEXT|EXP|LEFTZ|LEFTO|FPACK|FUNPACK|CI)\b')
_NUM = re.compile(r'(?<![\w.])-?(0X[0-9A-F]+|\d+\.\d*(E[+-]?\d+)?|\d+)(?![\w.])')
_WORD = re.compile(r'\b[A-Z_][A-Z0-9_]*\b')


class Unit:
    __slots__ = ('no', 'text', 'r', 'w', 'mem', 'join', 'mul')


def _regs(s):
    out = set()
    for k, n in re.findall(_DREG, s):
        out.add(f'R{n}')
    for k, n in re.findall(r'\b([IMLB])(\d{1,2})\b', s):
        out.add(f'{k}{n}')
    if re.search(r'\bMR[012]?F\b', s):
        out.add('MRF')
    if re.search(r'\bMR[012]?B\b', s):
        out.add('MRB')
    return out


def _addr(inner, u):
    """Registers of a DM()/PM() address; a post-modify (I first) also writes the I register."""
    a = [x.strip() for x in sasm.split_top(inner)]
    for x in a:
        m = re.fullmatch(r'([IM])(\d{1,2})', x)
        if m:
            u.r.add(x)
            if m.group(1) == 'I':
                u.r |= {f'L{m.group(2)}', f'B{m.group(2)}'}
    if len(a) == 2 and re.fullmatch(r'I\d{1,2}', a[0]):
        u.w.add(a[0])


def _part(p, u):
    """Fill u's reads/writes from one comma part; False if the pass does not understand it."""
    m = re.match(r'^(DM|PM)\((.*)\)\s*=\s*(.+)$', p)
    if m:                                                    # store
        if u.mem:
            u.mem = 'S'
        u.mem = 'S'
        _addr(m.group(2), u)
        u.r |= _regs(m.group(3))
        return True
    m = re.match(r'^([A-Z0-9]+)\s*=\s*(.+)$', p)
    if m:
        lhs, rhs = m.group(1), m.group(2)
        if not re.fullmatch(r'[RFS]\d{1,2}|[IMLB]\d{1,2}|MR[012]?[FB]', lhs):
            return False
        u.w |= _regs(lhs)
        if lhs[0] == 'B':
            u.w.add('I' + lhs[1:])                           # writing B also sets I
        mm = re.match(r'^(DM|PM)\((.*)\)(\s*\(LW\))?$', rhs)
        if mm:                                               # load
            u.mem = u.mem or 'L'
            _addr(mm.group(2), u)
            return True
        if re.search(r'\b(DM|PM)\(', rhs):
            return False
        u.r |= _regs(rhs)
        bare = _NUM.sub('', rhs)
        if '*' in bare:
            u.w.add('AST_M')
            u.mul = True
        elif _OPWORD.search(bare):
            u.w.add('AST_A')
        if re.search(r'\bCI\b', rhs):
            u.r.add('AST_A')
        return True
    m = re.match(r'^(COMPU?|MODIFY)\((.*)\)$', p) or re.match(r'^(BTST) (.*)$', p)
    if m:
        if m.group(1) == 'MODIFY':
            a = [x.strip() for x in sasm.split_top(m.group(2))]
            u.r |= _regs(m.group(2))
            if a and re.fullmatch(r'I\d{1,2}', a[0]):
                u.w.add(a[0])
        else:
            u.r |= _regs(m.group(2))
            u.w.add('AST_A')
        return True
    return False


def _unit(no, text, symbols):
    u = Unit()
    u.no, u.text, u.r, u.w, u.mem, u.join, u.mul = no, text, set(), set(), None, True, False
    t = sasm.canon(text)
    if _BARRIER.search(t) or '(DB)' in t:
        return None
    cond = re.match(r'^IF (NOT )?(\w+) (.*)$', t)
    if cond:
        u.join = False
        u.r |= {'AST_A', 'AST_M'}
        t = cond.group(3)
    for p in sasm.split_top(t):
        p = p.strip()
        if not _part(p, u):
            return None
    if cond:
        u.r |= u.w                                           # a conditional write may keep the old value
    if any(w in symbols for w in _WORD.findall(t)):
        u.join = False
    return u


def _order(units):
    """Multiplies first (sasm wants multifunction as 'mul, alu'), then other compute, then moves."""
    def key(u):
        return (0 if u.mul else 1 if not u.mem else 2)
    return ', '.join(u.text for u in sorted(units, key=key))


_ok = {}


def _fits(units):
    t = _order(units)
    if t not in _ok:
        try:
            sasm.encode(t, sasm.Ctx(0, {}, False))
            _ok[t] = True
        except Exception:
            _ok[t] = False
    return _ok[t]


_runs = [0]


def _schedule(run):
    _runs[0] += 1
    lim = os.environ.get('SPACK_LIMIT')
    if lim is not None and _runs[0] > int(lim):
        return [(u.no, 'stmt', u.text) for u in run]
    n = len(run)
    strict = [set() for _ in range(n)]
    weak = [set() for _ in range(n)]
    for j in range(n):
        b = run[j]
        for i in range(j):
            a = run[i]
            if (a.w & b.r) or (a.w & b.w) or (a.mem and b.mem and 'S' in (a.mem, b.mem)):
                strict[j].add(i)
            elif a.r & b.w:
                weak[j].add(i)
    word_of, words, left = {}, [], list(range(n))
    while left:
        cur = []
        for j in left:
            if any(i not in word_of for i in strict[j]) or any(i not in word_of and i not in cur for i in weak[j]):
                continue
            if not cur:
                cur = [j]
                if not run[j].join:
                    break
                continue
            if run[j].join and run[cur[0]].join and _fits([run[k] for k in cur + [j]]):
                cur.append(j)
        for j in cur:
            word_of[j] = len(words)
        words.append(cur)
        left = [j for j in left if j not in word_of]
    return [(run[ws[0]].no, 'stmt', _order([run[k] for k in ws])) for ws in words]


def pack(stmts, syms=None):
    """sasm's statement list -> packed statement list (labels and directives stay where they are)."""
    symbols = {k.upper() for k in (syms or {})}
    for no, kind, s in stmts:
        if kind == 'label':
            symbols.add(s)
        else:
            m = re.match(r'\.equ\s+(\w+)', s, re.I)
            if m:
                symbols.add(m.group(1).upper())
    loop_ends = {m.group(1).upper() for _, k, s in stmts if k == 'stmt'
                 for m in [re.search(r'\bDO\s+(\w+)\s+UNTIL', s, re.I)] if m}
    _runs[0] = 0
    out, run, freeze = [], [], 0
    pending_end = False

    def flush():
        if run:
            out.extend(_schedule(run))
            run.clear()
    for no, kind, s in stmts:
        if kind == 'label':
            flush()
            out.append((no, kind, s))
            if s in loop_ends:
                pending_end = True
            continue
        if s.startswith('.'):
            flush()
            out.append((no, kind, s))
            continue
        u = None if (freeze or pending_end) else _unit(no, s, symbols)
        if u is None:
            flush()
            out.append((no, kind, s))
            c = sasm.canon(s)
            freeze = 2 if '(DB)' in c else max(0, freeze - 1)
            if re.search(r'\bBIT\b|\b(' + '|'.join(sasm._SREG7) + r')=', c):
                freeze = max(freeze, 1)                      # a mode change takes effect an instruction late
            pending_end = False
            continue
        run.append(u)
    flush()
    return out


def enabled():
    return os.environ.get('SASM_PACK', '') not in ('', '0')
