// Package main: ssimgo, a Go port of tools/sharc/ssim.py (the SHARC simulator), built as a DLL for Python (ctypes).
// It must behave exactly as ssim.py: tools/sharc/ssim_go.py runs both in lockstep (--lockstep) to prove it.
// Floats are computed as ssim.py computes them: float32 operands widened to float64, the result rounded to float32.
package main

import (
	"fmt"
	"math"
	"math/big"
	"math/bits"
)

const (
	M32       = 0xFFFFFFFF
	uPC       = 0x63
	uCURLCNTR = 0x67
	uLCNTR    = 0x68
	uTCOUNT   = 0x6F
	uMODE1    = 0x72
	uMODE2    = 0x74
	uFLAGS    = 0x75
	uASTATX   = 0x76
	uASTATY   = 0x77
	PEYEN     = 1 << 21
	BDCST9    = 1 << 22
	BDCST1    = 1 << 23
	CBUFEN    = 1 << 24
	SRRFL     = 1 << 7
	SRRFH     = 1 << 10
	TRUNC     = 1 << 15
	ASTATMASK = 0x1 | 0x2 | 0x4 | 0x8 | (1 << 11) | (1 << 12) | (1 << 18)
	JUNK      = 0x7FC0DEAD
	TIMEN     = 1 << 5
	EXIT1     = 0x00F8FFFE
	EXIT2     = 0x00F8FFFF
)

type simError struct{ msg string }

func fail(f string, a ...interface{}) { panic(simError{fmt.Sprintf(f, a...)}) }

var recipsT [128]uint32
var recipsLoaded bool

func recipsHW(b uint32) uint32 {
	if !recipsLoaded {
		fail("RECIPS table not loaded")
	}
	s, e, m := b&0x80000000, (b>>23)&0xFF, b&0x7FFFFF
	if e == 255 {
		if m != 0 {
			return 0xFFFFFFFF
		}
		return s
	}
	if e == 0 {
		return s | 0x7F800000
	}
	re := 253 - int(e)
	if re <= 0 {
		return s
	}
	return s | uint32(re)<<23 | recipsT[m>>16]<<15
}

func ftz(b uint32) uint32 {
	if b&0x7F800000 == 0 {
		return b & 0x80000000
	}
	return b
}
func f2b(x float64) uint32  { return math.Float32bits(float32(x)) }
func b2f(b uint32) float64  { return float64(math.Float32frombits(b)) }
func s32(v uint32) int64    { return int64(int32(v)) }
func exp2f(n int64) float64 { return math.Ldexp(1, int(n)) }
func sx(v int64, nb uint) int64 {
	if v>>(nb-1)&1 != 0 {
		return v - (1 << nb)
	}
	return v
}
func clampi(v, lo, hi int64) int64 {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

// Python's max(a, b) / min(a, b) on floats: the first unless the second compares greater / smaller
func pmax(a, b float64) float64 {
	if b > a {
		return b
	}
	return a
}
func pmin(a, b float64) float64 {
	if b < a {
		return b
	}
	return a
}

type loopT struct{ top, end, count int64 }
type stsT struct{ m1, ax, ay, pf uint32 }

const pageBits = 12
const pageSize = 1 << pageBits

type dmPage struct {
	w   [pageSize]uint32
	has [pageSize / 64]uint64
}

type Sim struct {
	byteMode, strictCbufen, recipsHW bool
	u                                [128]uint32
	alt                              [32]uint32
	mrf, mrb                         [3]uint32
	dm                               map[uint32]*dmPage
	lastPN                           uint32
	lastPage                         *dmPage
	pm                               map[int64]uint64
	pc                               int64
	pcstk                            []int64
	loops                            []loopT
	stsstk                           []stsT
	pendT                            int64
	pendLeft                         int // 0: none
	az, an, ac, av, sv, sz, tf       bool
	srrf                             uint32
	peyEff, peyNext                  int8 // -1 none, 0 false, 1 true
	cycles                           int64
	flagLog                          [][2]int64
	logWrites                        bool
	writes                           []uint32
	viewCode, viewBase, viewWords    int64 // pm view: normal words [base, base+words) mirror 48-bit code at viewCode
	// the block-conflict model (ssim_opts bit 8: its stalls are added to cycles; the counts are kept either way):
	// a data access to the internal block the instruction was fetched from costs a cycle, and so does a second data
	// access to the block of the first in the same instruction (the HX Effects unit, 2026-12-16)
	stallsOn  bool
	pairNext  bool // the next data access is the second word of a SIMD pair
	inStep    bool
	fetchBlk  int8
	firstBlk  int8   // the block of this instruction's first data access (-1: none yet)
	nacc      int8
	hazOn     bool
	hzPrev    [2]hzInfo
	hzCur     hzInfo
	Stats     [20]int64 // fetch conflicts, pair conflicts, accesses to block 0..3, external, stalls added; then taken
	//                     jumps/calls (not delayed, delayed), returns (not delayed, delayed), loop wraps, branch cycles added
	// branch costs added to cycles (ssim_branch_cost): taken jump/call not delayed, delayed (DB), return not delayed,
	// delayed, and a loop's wrap from its end back to its top
	brCost [5]int64
}

func (s *Sim) branchCost(kind int) {
	s.Stats[8+kind]++
	if c := s.brCost[kind]; c != 0 {
		s.cycles += c
		s.Stats[13] += c
	}
}

// memBlock: the SHARC's internal block (0..3) of an address in the normal, short, long or 48-bit window; 4 = external
func memBlock(a int64) int8 {
	switch {
	case a >= 0x80000 && a < 0x100000: // normal / 48-bit: 0x80000 + 0x20000 a block
		return int8((a - 0x80000) >> 17)
	case a >= 0x100000 && a < 0x200000: // short words
		return int8((a - 0x100000) >> 18)
	case a >= 0x40000 && a < 0x80000: // long words
		return int8((a - 0x40000) >> 16)
	}
	return 4
}

func (s *Sim) access(a uint32) {
	if !s.inStep || s.pairNext {                   // a SIMD access's second word: the same (64-bit) access
		s.pairNext = false
		return
	}
	b := memBlock(int64(a))
	s.Stats[2+b]++
	if b == 4 {
		return
	}
	stall := int64(0)
	if b == s.fetchBlk {
		s.Stats[0]++
		stall++
	}
	if s.nacc > 0 && b == s.firstBlk {
		s.Stats[1]++
		stall++
	}
	if s.nacc == 0 {
		s.firstBlk = b
	}
	s.nacc++
	if stall > 0 && s.stallsOn {
		s.cycles += stall
		s.Stats[7] += stall
	}
}

func NewSim(byteMode bool) *Sim {
	return &Sim{byteMode: byteMode, dm: map[uint32]*dmPage{}, pm: map[int64]uint64{}, peyEff: -1, peyNext: -1, lastPN: M32}
}

// ---------------------------------------------------------------- memory
func (s *Sim) page(a uint32, make_ bool) *dmPage {
	pn := a >> pageBits
	if pn == s.lastPN && s.lastPage != nil {
		return s.lastPage
	}
	p := s.dm[pn]
	if p == nil {
		if !make_ {
			return nil
		}
		p = &dmPage{}
		s.dm[pn] = p
	}
	s.lastPN, s.lastPage = pn, p
	return p
}
func (s *Sim) dmGet(a uint32) uint32 {
	p := s.page(a, false)
	if p == nil {
		return 0
	}
	return p.w[a&(pageSize-1)]
}
func (s *Sim) dmHas(a uint32) bool {
	p := s.page(a, false)
	if p == nil {
		return false
	}
	o := a & (pageSize - 1)
	return p.has[o>>6]>>(o&63)&1 != 0
}
func (s *Sim) dmSet(a uint32, v uint32) {
	p := s.page(a, true)
	o := a & (pageSize - 1)
	p.w[o] = v
	p.has[o>>6] |= 1 << (o & 63)
}

func (s *Sim) rd(a uint32) uint32 {
	if s.inStep && !s.byteMode {
		s.access(a)
	}
	if s.byteMode {
		if a&3 == 0 {
			return s.dmGet(a >> 2)
		}
		return s.rd8(a) | s.rd8(a+1)<<8 | s.rd8(a+2)<<16 | s.rd8(a+3)<<24
	}
	return s.dmGet(a)
}

// wr: every store the program makes (as ssim.py's wr, which callers may wrap)
func (s *Sim) wr(a uint32, v uint32) {
	if s.inStep && !s.byteMode {
		s.access(a)
	}
	if s.logWrites {
		s.writes = append(s.writes, a)
	}
	s.wrRaw(a, v)
	if s.viewWords > 0 {
		ai := int64(a)
		if s.viewBase <= ai && ai < s.viewBase+s.viewWords {
			pair := (ai - s.viewBase) / 3
			b0 := uint64(s.dmGet(uint32(s.viewBase + 3*pair)))
			b1 := uint64(s.dmGet(uint32(s.viewBase + 3*pair + 1)))
			b2 := uint64(s.dmGet(uint32(s.viewBase + 3*pair + 2)))
			lo := b0 | (b1&0xFFFF)<<32
			hi := b1>>16 | b2<<16
			s.pm[s.viewCode+2*pair] = lo
			s.pm[s.viewCode+2*pair+1] = hi & 0xFFFFFFFFFFFF
		}
	}
}
func (s *Sim) wrRaw(a uint32, v uint32) {
	if s.byteMode {
		if a&3 == 0 {
			s.dmSet(a>>2, v)
		} else {
			s.wr8(a, v&0xFF)
			s.wr8(a+1, v>>8&0xFF)
			s.wr8(a+2, v>>16&0xFF)
			s.wr8(a+3, v>>24&0xFF)
		}
	} else {
		s.dmSet(a, v)
	}
}
func (s *Sim) rd8(a uint32) uint32 {
	wa := a
	if s.byteMode {
		wa = a >> 2
	}
	return s.dmGet(wa) >> ((a & 3) * 8) & 0xFF
}
func (s *Sim) wr8(a uint32, b uint32) {
	wa := a
	if s.byteMode {
		wa = a >> 2
	}
	sh := (a & 3) * 8
	w := s.dmGet(wa)
	s.dmSet(wa, w&^(0xFF<<sh)|(b&0xFF)<<sh)
}

// ---------------------------------------------------------------- flags & registers
func bi(b bool) uint32 {
	if b {
		return 1
	}
	return 0
}
func (s *Sim) packFlags() uint32 {
	return bi(s.az) | bi(s.av)<<1 | bi(s.an)<<2 | bi(s.ac)<<3 | bi(s.sv)<<11 | bi(s.sz)<<12 | bi(s.tf)<<18
}
func (s *Sim) unpackFlags(v uint32) {
	s.az, s.av, s.an, s.ac = v&1 != 0, v&2 != 0, v&4 != 0, v&8 != 0
	s.sv, s.sz, s.tf = v&(1<<11) != 0, v&(1<<12) != 0, v&(1<<18) != 0
}
func (s *Sim) get(code uint32) uint32 {
	switch code {
	case uPC:
		return uint32(s.pc)
	case 0x69:
		return uint32(s.cycles)
	case uCURLCNTR:
		if len(s.loops) > 0 {
			return uint32(s.loops[len(s.loops)-1].count)
		}
		return s.u[uLCNTR]
	case uASTATX:
		return s.u[uASTATX]&^ASTATMASK | s.packFlags()
	}
	return s.u[code]
}
func (s *Sim) set(code uint32, v uint32) {
	s.u[code] = v
	if code >= 0x40 && code < 0x50 {
		s.u[code-0x30] = v
	} else if code == uASTATX {
		s.unpackFlags(v)
	}
}
func (s *Sim) R(n uint32) uint32  { return s.u[n] }
func (s *Sim) F(n uint32) float64 { return b2f(ftz(s.u[n])) }
func (s *Sim) D(n uint32) float64 {
	b := n &^ 1
	return math.Float64frombits(uint64(s.u[b]) | uint64(s.u[b+1])<<32)
}
func (s *Sim) setR(n uint32, v int64) {
	s.u[n] = uint32(v)
	s.az, s.an = s.u[n] == 0, s.u[n]>>31 != 0
}
func (s *Sim) setF(n uint32, x float64) {
	b := ftz(f2b(x))
	s.u[n] = b
	y := b2f(b)
	s.az, s.an = y == 0, y < 0
}
func (s *Sim) setD(n uint32, x float64) {
	b := n &^ 1
	v := math.Float64bits(x)
	s.u[b], s.u[b+1] = uint32(v), uint32(v>>32)
}

// ---------------------------------------------------------------- address generators
func (s *Sim) wrap(i uint32, v int64) uint32 {
	b, ln := int64(s.u[0x40+i]), int64(s.u[0x30+i])
	if ln != 0 && s.strictCbufen {
		if s.u[uMODE1]&CBUFEN != 0 {
			if v >= b+ln {
				v -= ln
			} else if v < b {
				v += ln
			}
		}
		return uint32(v)
	}
	if ln != 0 {
		if s.byteMode && b >= 0x100000 {
			ln *= 4
		}
		if v >= b+ln {
			v = b + (v-b)%ln
		} else if v < b {
			rem := (b - v) % ln
			if rem == 0 {
				v = b
			} else {
				v = b + ln - rem
			}
		}
	}
	return uint32(v)
}
func (s *Sim) scale(sc int64) int64 {
	if sc != 0 {
		return sc
	}
	if s.byteMode {
		return 4
	}
	return 1
}
func (s *Sim) post(i uint32, step uint32, sc int64) uint32 {
	a := s.u[0x10+i]
	s.u[0x10+i] = s.wrap(i, int64(a)+s32(step)*s.scale(sc))
	return a
}
func (s *Sim) pre(i uint32, step uint32, sc int64) uint32 {
	if s.strictCbufen {
		return uint32(int64(s.u[0x10+i]) + s32(step)*s.scale(sc))
	}
	return s.wrap(i, int64(s.u[0x10+i])+s32(step)*s.scale(sc))
}

// ---------------------------------------------------------------- SIMD
func (s *Sim) simd() bool {
	if s.peyEff >= 0 {
		return s.peyEff == 1
	}
	return s.u[uMODE1]&PEYEN != 0
}
func (s *Sim) wstep() uint32 {
	if s.byteMode {
		return 4
	}
	return 1
}

type dval struct {
	n    int
	a, b uint32
}

func (s *Sim) dget(r uint32) dval {
	if s.simd() {
		return dval{2, s.u[r], s.u[r^0x50]}
	}
	return dval{1, s.u[r], 0}
}
func (s *Sim) dload(a uint32, i uint32) dval {
	if !s.simd() {
		return dval{1, s.rd(a), 0}
	}
	if (i == 1 && s.u[uMODE1]&BDCST1 != 0) || (i == 9 && s.u[uMODE1]&BDCST9 != 0) {
		v := s.rd(a)
		return dval{2, v, v}
	}
	v := s.rd(a)
	s.pairNext = s.inStep && !s.byteMode
	return dval{2, v, s.rd(a + s.wstep())}
}
func (s *Sim) dset(r uint32, v dval) {
	s.u[r] = v.a
	if v.n > 1 {
		s.u[r^0x50] = v.b
	}
}
func (s *Sim) dstore(a uint32, v dval) {
	s.wr(a, v.a)
	if v.n > 1 {
		s.pairNext = s.inStep && !s.byteMode
		s.wr(a+s.wstep(), v.b)
	}
}
func (s *Sim) ustore(a uint32, v uint32) {
	s.wr(a, v)
	if s.simd() {
		s.pairNext = s.inStep && !s.byteMode
		if s.byteMode || v == 0 {
			s.wr(a+s.wstep(), v)
		} else {
			s.wr(a+s.wstep(), JUNK)
		}
	}
}
func (s *Sim) swapPE() {
	for k := 0; k < 16; k++ {
		s.u[k], s.u[0x50+k] = s.u[0x50+k], s.u[k]
	}
	s.mrf, s.mrb = s.mrb, s.mrf
}
func (s *Sim) compute(c uint32) {
	s.compute1(c)
	if c != 0 && s.simd() {
		x := s.packFlags()
		s.unpackFlags(s.u[uASTATY])
		s.swapPE()
		s.compute1(c)
		s.u[uASTATY] = s.u[uASTATY]&^ASTATMASK | s.packFlags()
		s.swapPE()
		s.unpackFlags(x)
	}
}

// ---------------------------------------------------------------- conditions
func (s *Sim) condFlags(c uint32, az, an, ac, av, sv, sz, tf bool) bool {
	if c == 31 {
		return true
	}
	neg, base := c >= 16, c&15
	var v bool
	switch base {
	case 0:
		v = az
	case 1, 6:
		v = an
	case 2:
		v = an || az
	case 3:
		v = ac
	case 4:
		v = av
	case 7:
		v = sv
	case 8:
		v = sz
	case 13:
		v = tf
	case 15:
		v = !(len(s.loops) > 0 && s.loops[len(s.loops)-1].count > 1)
	default:
		fail("condition %d is not modelled", c)
	}
	return v != neg
}
func (s *Sim) cond(c uint32) bool { return s.condFlags(c, s.az, s.an, s.ac, s.av, s.sv, s.sz, s.tf) }
func (s *Sim) condPey(c uint32) bool {
	y := s.u[uASTATY]
	return s.condFlags(c, y&1 != 0, y&4 != 0, y&8 != 0, y&2 != 0, y&(1<<11) != 0, y&(1<<12) != 0, y&(1<<18) != 0)
}

// ---------------------------------------------------------------- compute
func (s *Sim) fix(val float64, trunc int) int64 {
	if val != val {
		return -1
	}
	if math.IsInf(val, 1) {
		return (1 << 31) - 1
	}
	if math.IsInf(val, -1) {
		return -1 << 31
	}
	t := false
	if trunc < 0 {
		t = s.u[uMODE1]&TRUNC != 0
	} else {
		t = trunc == 1
	}
	var iv float64
	if t {
		iv = math.Trunc(val)
	} else {
		iv = math.RoundToEven(val)
	}
	if iv >= 2147483647 {
		return 2147483647
	}
	if iv <= -2147483648 {
		return -2147483648
	}
	return int64(iv)
}

var bM32 = big.NewInt(M32)
var b80 = new(big.Int).Sub(new(big.Int).Lsh(big.NewInt(1), 80), big.NewInt(1))

func (s *Sim) mrGet(b bool) *big.Int {
	r := s.mrf
	if b {
		r = s.mrb
	}
	v := new(big.Int).SetUint64(uint64(r[2] & 0xFFFF))
	v.Lsh(v, 64)
	v.Or(v, new(big.Int).SetUint64(uint64(r[1])<<32|uint64(r[0])))
	if v.Bit(79) == 1 {
		v.Sub(v, new(big.Int).Lsh(big.NewInt(1), 80))
	}
	return v
}
func (s *Sim) mrSet(b bool, v *big.Int) {
	w := new(big.Int).And(v, b80)
	lo := new(big.Int).And(w, bM32).Uint64()
	mid := new(big.Int).And(new(big.Int).Rsh(w, 32), bM32).Uint64()
	hi := new(big.Int).Rsh(w, 64).Uint64() & 0xFFFF
	r := [3]uint32{uint32(lo), uint32(mid), uint32(hi)}
	if b {
		s.mrb = r
	} else {
		s.mrf = r
	}
}
func multOK(op uint32) bool {
	hi, dst := op>>6, op>>1&3
	return (hi == 1 || hi == 2 || hi == 3) && !(op&1 != 0 && op>>3&1 == 0) && !(hi == 1 && dst == 1)
}
func (s *Sim) fixedMul(op, n, x, y uint32) {
	hi, dst := op>>6, op>>1&3
	xs, ys, frac, rnd := op>>5&1, op>>4&1, op>>3&1, op&1
	vx, vy := int64(s.R(x)), int64(s.R(y))
	if xs != 0 {
		vx = s32(s.R(x))
	}
	if ys != 0 {
		vy = s32(s.R(y))
	}
	p := new(big.Int).Mul(big.NewInt(vx), big.NewInt(vy))
	if frac != 0 {
		p.Lsh(p, 1)
	}
	accB := dst&1 != 0
	var v *big.Int
	if hi == 1 {
		v = p
	} else if hi == 2 {
		v = new(big.Int).Add(s.mrGet(accB), p)
	} else {
		v = new(big.Int).Sub(s.mrGet(accB), p)
	}
	if rnd != 0 {
		low := new(big.Int).And(v, bM32).Uint64()
		h := new(big.Int).Rsh(v, 32)
		if low > 0x80000000 || (low == 0x80000000 && h.Bit(0) == 1) {
			h.Add(h, big.NewInt(1))
		}
		v = h.Lsh(h, 32)
	}
	if (hi == 1 && dst == 0) || (hi > 1 && dst < 2) {
		var r *big.Int
		if frac != 0 {
			r = new(big.Int).Rsh(v, 32)
		} else {
			r = v
		}
		s.u[n] = uint32(new(big.Int).And(r, bM32).Uint64())
	} else {
		if hi == 1 {
			s.mrSet(dst == 3, v)
		} else {
			s.mrSet(accB, v)
		}
	}
}

func (s *Sim) compute1(c uint32) {
	if c != 0 && c>>22 == 0 && c>>20&3 == 0 {
		op := c >> 12 & 0xFF
		dual := (c>>16&15 == 0x7 || c>>16&15 == 0xF) && (op>>4 == 0x7 || op>>4 == 0xF)
		if !dual && !(op >= 0x11 && op <= 0x1F) {
			rx, ry := s.R(c>>4&15), s.R(c&15)
			s.compute1x(c)
			switch op {
			case 0x01, 0x02, 0x05, 0x06, 0x25, 0x26:
			case 0x29:
				s.ac = rx == M32
			case 0x2A:
				s.ac = rx != 0
			case 0x22:
				s.ac = rx == 0
			case 0x09:
				s.ac = uint64(rx)+uint64(ry) > M32
			default:
				s.ac = false
			}
			return
		}
	}
	s.compute1x(c)
}

func (s *Sim) compute1x(c uint32) {
	if c == 0 {
		return
	}
	n, x, y := c>>8&15, c>>4&15, c&15
	if c>>22 != 0 { // multifunction
		code := c >> 16 & 0x3F
		m, a := c>>12&15, n
		xm, ym, xa, ya := c>>6&3, 4+(c>>4&3), 8+(c>>2&3), 12+(c&3)
		if code == 0x00 {
			if m&4 != 0 {
				s.u[n] = s.mrb[m&3]
			} else {
				s.u[n] = s.mrf[m&3]
			}
			return
		}
		if code == 0x01 {
			if m&4 != 0 {
				s.mrb[m&3] = s.u[n]
			} else {
				s.mrf[m&3] = s.u[n]
			}
			return
		}
		if code == 0x17 {
			p := s.D(xm) * s.D(ym)
			d := s.D(xa) - s.D(ya)
			s.setD(m, p)
			s.setD(a, d)
			s.az, s.an = d == 0, d < 0
			return
		}
		if code >= 0x18 && code <= 0x1F {
			p := ftz(f2b(s.F(xm) * s.F(ym)))
			k := code - 0x18
			fxa, fya := s.F(xa), s.F(ya)
			rxa, rya := s.R(xa), s.R(ya)
			s.u[m] = p
			switch k {
			case 0:
				s.setF(a, fxa+fya)
			case 1:
				s.setF(a, fxa-fya)
			case 2:
				s.setF(a, float64(s32(rxa))*exp2f(clampi(s32(rya), -127, 127)))
			case 3:
				s.setR(a, s.fix(fxa*exp2f(clampi(s32(rya), -127, 127)), -1))
			case 4:
				s.setF(a, (fxa+fya)*0.5)
			case 5:
				s.setF(a, math.Abs(fxa))
				s.an = false
			case 6:
				s.setF(a, pmax(fxa, fya))
			case 7:
				s.setF(a, pmin(fxa, fya))
			}
			return
		}
		if code>>4 == 3 {
			sr := code & 15
			p := ftz(f2b(s.F(xm) * s.F(ym)))
			sm, df := s.F(xa)+s.F(ya), s.F(xa)-s.F(ya)
			s.u[m] = p
			s.setF(sr, df)
			daz, dan := s.az, s.an
			s.setF(a, sm)
			s.az = s.az || daz
			s.an = s.an || dan
			return
		}
		fail("multifunction compute %#x is not modelled", code)
	}
	cu, op := c>>20&3, c>>12&0xFF
	if cu == 0 {
		if (c>>16&15 == 0x7 || c>>16&15 == 0xF) && (op>>4 == 0x7 || op>>4 == 0xF) {
			sr := c >> 12 & 15
			if op>>4 == 0xF {
				ad, d := s.F(x)+s.F(y), s.F(x)-s.F(y)
				s.setF(sr, d)
				daz, dan := s.az, s.an
				s.setF(n, ad)
				s.az = s.az || daz
				s.an = s.an || dan
			} else {
				ad, d := s32(s.R(x))+s32(s.R(y)), s32(s.R(x))-s32(s.R(y))
				s.u[sr] = uint32(d)
				s.setR(n, ad)
				s.az = s.az || uint32(d) == 0
				s.an = s.an || d < 0
			}
			return
		}
		if op >= 0x11 && op <= 0x1F {
			switch op {
			case 0x11:
				v := s.D(x) + s.D(y)
				s.setD(n, v)
				s.az, s.an = v == 0, v < 0
			case 0x12:
				v := s.D(x) - s.D(y)
				s.setD(n, v)
				s.az, s.an = v == 0, v < 0
			case 0x13:
				vx, vy := s.D(x), s.D(y)
				s.az, s.an = vx == vy, vx < vy
			case 0x14:
				v := -s.D(x)
				s.setD(n, v)
				s.az, s.an = v == 0, v < 0
			case 0x15:
				v := math.Abs(s.D(x))
				s.setD(n, v)
				s.az, s.an = v == 0, false
			case 0x19:
				d := s.D(x)
				if d != d || math.IsInf(d, 0) {
					fail("int() of %v", d)
				}
				s.setR(n, pyInt(d))
				s.sv = false
			case 0x1B:
				v := float64(s32(s.R(x)))
				s.setD(n, v)
				s.az, s.an = v == 0, v < 0
			case 0x1D:
				v := s.F(x)
				s.setD(n, v)
				s.az, s.an = v == 0, v < 0
			case 0x1E:
				s.setF(n, s.D(x))
			case 0x1F:
				v := s.D(x) * math.Pow(2, float64(s32(s.R(y))))
				s.setD(n, v)
				s.az, s.an = v == 0, v < 0
			default:
				fail("64-bit ALU operation %#x is not modelled", op)
			}
			return
		}
		rx, ry, fx, fy := s.R(x), s.R(y), s.F(x), s.F(y)
		switch op {
		case 0x01:
			sm := int64(rx) + int64(ry)
			s.ac = sm > M32
			s.setR(n, sm)
		case 0x02:
			s.ac = rx >= ry
			s.setR(n, int64(rx)-int64(ry))
		case 0x05:
			sm := int64(rx) + int64(ry) + int64(bi(s.ac))
			s.ac = sm > M32
			s.setR(n, sm)
		case 0x06:
			sm := int64(rx) + int64(ry^M32) + int64(bi(s.ac))
			s.ac = sm > M32
			s.setR(n, sm)
		case 0x09:
			s.setR(n, (s32(rx)+s32(ry))>>1)
		case 0x0A:
			s.az, s.an = s32(rx) == s32(ry), s32(rx) < s32(ry)
		case 0x0B:
			s.az, s.an = rx == ry, rx < ry
		case 0x25:
			sm := int64(rx) + int64(bi(s.ac))
			s.ac = sm > M32
			s.setR(n, sm)
		case 0x26:
			sm := int64(rx) + M32 + int64(bi(s.ac))
			s.ac = sm > M32
			s.setR(n, sm)
		case 0x29:
			s.setR(n, int64(rx)+1)
		case 0x2A:
			s.setR(n, int64(rx)-1)
		case 0x22:
			s.setR(n, -s32(rx))
		case 0x30:
			v := s32(rx)
			if v < 0 {
				v = -v
			}
			s.setR(n, v)
			s.an = false
		case 0x21:
			s.setR(n, int64(rx))
		case 0x40:
			s.u[n] = rx & ry
			s.az = s.u[n] == 0
		case 0x41:
			s.u[n] = rx | ry
			s.az = s.u[n] == 0
		case 0x42:
			s.u[n] = rx ^ ry
			s.az = s.u[n] == 0
		case 0x43:
			s.u[n] = ^rx
			s.az = s.u[n] == 0
		case 0x61:
			s.setR(n, min64(s32(rx), s32(ry)))
		case 0x62:
			s.setR(n, max64(s32(rx), s32(ry)))
		case 0x63:
			lim := s32(ry)
			if lim < 0 {
				lim = -lim
			}
			s.setR(n, max64(-lim, min64(lim, s32(rx))))
		case 0x81:
			s.setF(n, fx+fy)
		case 0x82:
			s.setF(n, fx-fy)
		case 0x89:
			s.setR(n, int64(ftz(f2b((fx+fy)*0.5))))
		case 0x8A:
			s.az, s.an = fx == fy, fx < fy
		case 0x91:
			s.setF(n, math.Abs(fx+fy))
			s.an = false
		case 0x92:
			s.setF(n, math.Abs(fx-fy))
			s.an = false
		case 0xA2:
			s.setF(n, -fx)
		case 0xB0:
			s.setF(n, math.Abs(fx))
			s.an = false
		case 0xA1:
			s.setF(n, fx)
		case 0xA5:
			s.u[n] = ftz(f2b(fx))
		case 0xBD:
			s.setF(n, fx*exp2f(clampi(s32(ry), -127, 127)))
		case 0xC1:
			s.setR(n, int64((rx>>23)&0xFF)-127)
		case 0xAD:
			h := uint32(0)
			if (rx>>23)&0xFF != 0 {
				h = 1 << 23
			}
			s.setR(n, int64((h|rx&0x7FFFFF)<<8))
			s.an = false
		case 0xC4:
			if s.recipsHW {
				s.u[n] = recipsHW(rx)
				v := b2f(s.u[n])
				s.az, s.an = v == 0, v < 0
			} else if fx == 0 {
				s.setF(n, 0)
			} else {
				s.setF(n, 1.0/fx)
			}
		case 0xCA:
			s.setF(n, float64(s32(rx)))
		case 0xC9:
			s.setR(n, s.fix(fx, -1))
		case 0xCD:
			s.setR(n, s.fix(fx, 1))
		case 0xDA:
			s.setF(n, float64(s32(rx))*exp2f(clampi(s32(ry), -127, 127)))
		case 0xD9:
			s.setR(n, s.fix(fx*exp2f(clampi(s32(ry), -127, 127)), -1))
		case 0xDD:
			s.setR(n, s.fix(fx*exp2f(clampi(s32(ry), -127, 127)), 1))
		case 0xE0:
			res := rx&0x7FFFFFFF | ry&0x80000000
			s.u[n] = res
			s.az, s.an = res&0x7FFFFFFF == 0, res&0x80000000 != 0
		case 0xE1:
			s.setF(n, pmin(fx, fy))
		case 0xE2:
			s.setF(n, pmax(fx, fy))
		case 0xE3:
			lim := math.Abs(fy)
			s.setF(n, pmax(-lim, pmin(lim, fx)))
		default:
			fail("ALU operation %#x is not modelled", op)
		}
	} else if cu == 1 {
		switch {
		case op == 0x30:
			s.u[n] = ftz(f2b(s.F(x) * s.F(y)))
		case op == 0x31:
			s.setD(n, s.D(x)*s.D(y))
		case op == 0x32:
			s.setD(n, s.D(x)*s.F(y))
		case op == 0x33:
			s.setD(n, s.F(x)*s.F(y))
		case op == 0x40:
			s.u[n] = s.R(x) * s.R(y)
		case op == 0x44:
			hi, lo := bits.Mul64(uint64(s.R(x)), uint64(s.R(y)))
			_ = hi
			s.mrf[0], s.mrf[1], s.mrf[2] = uint32(lo), uint32(lo>>32), 0
		case op == 0x70:
			s.u[n] = uint32(s32(s.R(x)) * s32(s.R(y)))
		case op == 0x78:
			p := new(big.Int).Mul(big.NewInt(s32(s.R(x))), big.NewInt(s32(s.R(y))))
			p.Lsh(p, 1)
			p.Rsh(p, 32)
			s.u[n] = uint32(new(big.Int).And(p, bM32).Uint64())
		case op == 0x82:
			acc := uint64(s.mrb[1])<<32 | uint64(s.mrb[0]) // the top 16 bits do not reach the low word
			s.u[n] = uint32(acc + uint64(s.R(x))*uint64(s.R(y)))
		case op == 0xB4:
			acc := new(big.Int).SetInt64(sx(int64(s.mrf[2]&0xFFFF), 16))
			acc.Lsh(acc, 64)
			acc.Or(acc, new(big.Int).SetUint64(uint64(s.mrf[1])<<32|uint64(s.mrf[0])))
			acc.Add(acc, new(big.Int).Mul(big.NewInt(s32(s.R(x))), big.NewInt(s32(s.R(y)))))
			s.mrf[0] = uint32(new(big.Int).And(acc, bM32).Uint64())
			s.mrf[1] = uint32(new(big.Int).And(new(big.Int).Rsh(acc, 32), bM32).Uint64())
			s.mrf[2] = uint32(new(big.Int).And(new(big.Int).Rsh(acc, 64), big.NewInt(0xFFFF)).Uint64())
		case op == 0x14:
			s.mrf = [3]uint32{}
		case op>>6 >= 1 && op>>6 <= 3 && multOK(op):
			s.fixedMul(op, n, x, y)
		default:
			fail("multiplier operation %#x is not modelled", op)
		}
	} else {
		rx, ry := s.R(x), s.R(y)
		k := sx(int64(ry&0xFF), 8)
		switch op {
		case 0x00, 0x20:
			v := lshift(rx, k)
			if op == 0x20 {
				s.u[n] |= v
			} else {
				s.u[n] = v
			}
			s.sz = s.u[n] == 0
		case 0x04, 0x24:
			v := ashift(rx, k)
			if op == 0x24 {
				s.u[n] |= v
			} else {
				s.u[n] = v
			}
			s.sz = s.u[n] == 0
		case 0x88:
			res := uint32(bits.LeadingZeros32(rx))
			s.u[n] = res
			s.sv, s.sz = rx == 0, res == 0
		case 0x8C:
			inv := ^rx
			res := uint32(bits.LeadingZeros32(inv))
			s.u[n] = res
			s.sv, s.sz = inv == 0, res == 0
		case 0xC0:
			s.u[n] = rx | 1<<(ry&31)
			s.sz = s.u[n] == 0
		case 0xC4:
			s.u[n] = rx &^ (1 << (ry & 31))
			s.sz = s.u[n] == 0
		case 0xC8:
			s.u[n] = rx ^ 1<<(ry&31)
			s.sz = s.u[n] == 0
		case 0xCC:
			s.sz = (rx>>(ry&31))&1 == 0
		default:
			fail("shifter operation %#x is not modelled", op)
		}
	}
}

func pyInt(d float64) int64 { // Python int(float): toward zero, any size (masked to 32 bits by setR)
	t := math.Trunc(d)
	if math.Abs(t) < 9e18 {
		return int64(t)
	}
	b, _ := new(big.Float).SetFloat64(t).Int(nil)
	return int64(uint32(new(big.Int).And(b, bM32).Uint64()))
}
func min64(a, b int64) int64 {
	if b < a {
		return b
	}
	return a
}
func max64(a, b int64) int64 {
	if b > a {
		return b
	}
	return a
}
func lshift(rx uint32, k int64) uint32 {
	if k >= 32 || k <= -32 {
		return 0
	}
	if k >= 0 {
		return rx << uint(k)
	}
	return rx >> uint(-k)
}
func ashift(rx uint32, k int64) uint32 {
	srx := s32(rx)
	if k >= 32 {
		return 0
	}
	if k >= 0 {
		return uint32(srx << uint(k))
	}
	if k <= -32 && srx < 0 {
		return M32
	}
	return uint32(srx >> uint(-k))
}

func (s *Sim) shimm1(w uint64) {
	op6 := uint32(w >> 16 & 0x3F)
	raw12 := int64((w>>27&15)<<8 | (w >> 8 & 0xFF))
	k := sx(raw12, 12)
	n, x := uint32(w>>4&15), uint32(w&15)
	rx := s.R(x)
	switch op6 {
	case 0x00, 0x08:
		v := lshift(rx, k)
		if op6 == 0x08 {
			s.u[n] |= v
		} else {
			s.u[n] = v
		}
		s.sz = s.u[n] == 0
		s.az, s.an = s.u[n] == 0, s.u[n]>>31 != 0
	case 0x01, 0x09:
		v := ashift(rx, k)
		if op6 == 0x09 {
			s.u[n] |= v
		} else {
			s.u[n] = v
		}
		s.sz = s.u[n] == 0
		s.az, s.an = s.u[n] == 0, s.u[n]>>31 != 0
	case 0x10, 0x11, 0x18, 0x19:
		pos, ln := uint32(raw12&0x3F), uint32(raw12>>6&0x3F)
		var mask uint32
		if ln >= 32 {
			mask = M32
		} else if ln != 0 {
			mask = 1<<ln - 1
		}
		if op6 == 0x10 {
			s.u[n] = rx >> (pos & 31) & mask
		} else {
			v := (rx & mask) << (pos & 31)
			if op6&8 != 0 {
				s.u[n] |= v
			} else {
				s.u[n] = v
			}
		}
		s.sz = s.u[n] == 0
	case 0x30:
		s.u[n] = rx | 1<<(uint32(k)&31)
		s.sz = s.u[n] == 0
	case 0x31:
		s.u[n] = rx &^ (1 << (uint32(k) & 31))
		s.sz = s.u[n] == 0
	case 0x32:
		s.u[n] = rx ^ 1<<(uint32(k)&31)
		s.sz = s.u[n] == 0
	case 0x33:
		s.sz = (rx>>(uint32(k)&31))&1 == 0
	default:
		fail("immediate shift %#x is not modelled", op6)
	}
}
func (s *Sim) shimm(w uint64) {
	s.shimm1(w)
	if s.simd() {
		x := s.packFlags()
		s.unpackFlags(s.u[uASTATY])
		s.swapPE()
		s.shimm1(w)
		s.u[uASTATY] = s.u[uASTATY]&^ASTATMASK | s.packFlags()
		s.swapPE()
		s.unpackFlags(x)
	}
}

// ---------------------------------------------------------------- one instruction
func (s *Sim) condExec(cc uint32, fn func()) {
	if !s.simd() || cc == 31 {
		if s.cond(cc) {
			fn()
		}
		return
	}
	cx, cy := s.cond(cc), s.condPey(cc)
	if !cx && !cy {
		return
	}
	if cx && cy {
		fn()
	} else if cx {
		m1, eff := s.u[uMODE1], s.peyEff
		s.u[uMODE1] &^= PEYEN
		s.peyEff = -1
		fn()
		s.u[uMODE1] = s.u[uMODE1]&^PEYEN | m1&PEYEN
		s.peyEff = eff
	} else {
		var saved [16]uint32
		copy(saved[:], s.u[0:16])
		smrf := s.mrf
		sf := s.packFlags()
		fn()
		copy(s.u[0:16], saved[:])
		s.mrf = smrf
		s.unpackFlags(sf)
	}
}

func (s *Sim) Step() bool {
	s.peyEff, s.peyNext = s.peyNext, -1
	before := s.u[uMODE1] & PEYEN
	w := s.pm[s.pc]
	pc0, loops0 := s.pc, s.Stats[12]
	r := s.step1()
	s.hzEnd(s.pc != pc0+1 && s.Stats[12] == loops0)
	if w>>40 == 0x14 && s.u[uMODE1]&PEYEN != before {
		s.peyNext = int8(bi(before != 0))
	}
	sel := s.u[uMODE1] & (SRRFL | SRRFH)
	if sel != s.srrf {
		for _, lb := range [2][2]uint32{{0, SRRFL}, {8, SRRFH}} {
			lo, bit := lb[0], lb[1]
			if (sel^s.srrf)&bit != 0 {
				for _, ba := range [2][2]uint32{{lo, lo}, {0x50 + lo, 16 + lo}} {
					base, a := ba[0], ba[1]
					for k := uint32(0); k < 8; k++ {
						s.u[base+k], s.alt[a+k] = s.alt[a+k], s.u[base+k]
					}
				}
			}
		}
		s.srrf = sel
	}
	return r
}

func (s *Sim) step1() bool {
	pc := s.pc
	w, ok := s.pm[pc]
	if !ok {
		fail("no code at %#x", pc)
	}
	s.cycles++
	s.inStep, s.fetchBlk, s.firstBlk, s.nacc = true, memBlock(pc), -1, 0
	defer func() { s.inStep = false }()
	s.hazards(w, pc)
	if s.u[uMODE2]&TIMEN != 0 {
		s.u[uTCOUNT]--
	}
	nxt := pc + 1
	branched := false
	top, op8, cc, cmp := w>>45, w>>40, uint32(w>>33&31), uint32(w&0x7FFFFF)

	branch := func(target int64, call bool, db bool) {
		branched = true
		if db {
			s.branchCost(1)
		} else {
			s.branchCost(0)
		}
		t := target & 0xFFFFFF
		if call {
			for _, lp := range s.loops {
				if d := lp.end - pc; d >= 0 && d < 3 {
					fail("a CALL in the last three instructions of a loop (pc %#x)", pc)
				}
			}
			if db {
				s.pcstk = append(s.pcstk, pc+3)
			} else {
				s.pcstk = append(s.pcstk, pc+1)
			}
		}
		if db {
			s.pendT, s.pendLeft = t, 2
		} else {
			nxt = t
		}
	}

	switch {
	case top == 1:
		di, dmm, dr := uint32(w>>41&7), uint32(w>>38&7), uint32(w>>33&15)
		pi, pmm, pr := 8+uint32(w>>30&7), 8+uint32(w>>27&7), uint32(w>>23&15)
		dst, pst := w>>44&1 != 0, w>>37&1 != 0
		dv, pv := s.dget(dr), s.dget(pr)
		da := s.post(di, s.u[0x20+dmm], 0)
		pa := s.post(pi, s.u[0x20+pmm], 0)
		var dl, pl dval
		if !dst {
			dl = s.dload(da, di)
		}
		if !pst {
			pl = s.dload(pa, pi)
		}
		s.compute(cmp)
		if dst {
			s.dstore(da, dv)
		} else {
			s.dset(dr, dl)
		}
		if pst {
			s.dstore(pa, pv)
		} else {
			s.dset(pr, pl)
		}
	case top == 2:
		s.condExec(cc, func() {
			g := uint32(w >> 32 & 1)
			i, m, ur := uint32(w>>41&7)+8*g, uint32(w>>38&7)+8*g, uint32(w>>23&0x7F)
			lw := w>>30&1 != 0
			bw := s.byteMode && (cmp == 1 || cmp == 2)
			c := cmp
			if bw {
				c = 0
			}
			if ur >= 0x10 && ur < 0x50 && ((ur&15 >= 8) == (g != 0)) && (w>>31&1 != 0 || w>>44&1 != 0) {
				fail("an address-generator register moved through its own generator (pc %#x)", pc)
			}
			var sc int64
			if bw {
				if cmp == 1 {
					sc = 1
				} else {
					sc = 2
				}
			}
			var a uint32
			if w>>44&1 != 0 {
				a = s.post(i, s.u[0x20+m], sc)
			} else {
				a = s.pre(i, s.u[0x20+m], sc)
			}
			if bw {
				if w>>31&1 != 0 {
					v := s.get(ur)
					if cmp == 1 {
						s.wr8(a, v)
					} else {
						s.wr8(a, v&0xFF)
						s.wr8(a+1, v>>8&0xFF)
					}
				} else {
					var v uint32
					if cmp == 1 {
						v = s.rd8(a)
					} else {
						v = s.rd8(a) | s.rd8(a+1)<<8
					}
					s.set(ur, v)
				}
				return
			}
			pair := ur < 16 || (ur >= 0x50 && ur < 0x60)
			if lw {
				ws := s.wstep()
				if w>>31&1 != 0 {
					var lo, hi uint32
					if pair {
						lo, hi = s.u[ur&^1], s.u[ur|1]
					} else {
						lo, hi = s.get(ur), 0
					}
					s.compute(c)
					s.wr(a, lo)
					s.wr(a+ws, hi)
				} else {
					lo, hi := s.rd(a), s.rd(a+ws)
					s.compute(c)
					if pair {
						s.u[ur&^1], s.u[ur|1] = lo, hi
					} else {
						s.set(ur, lo)
					}
				}
				return
			}
			if w>>31&1 != 0 {
				if pair {
					v := s.dget(ur)
					s.compute(c)
					s.dstore(a, v)
				} else {
					v := s.get(ur)
					s.compute(c)
					s.ustore(a, v)
				}
			} else {
				if pair {
					v := s.dload(a, i)
					s.compute(c)
					s.dset(ur, v)
				} else {
					v := s.rd(a)
					s.compute(c)
					s.set(ur, v)
				}
			}
		})
	case top == 3 && w>>44&1 == 0:
		s.condExec(cc, func() {
			i, r, d6 := uint32(w>>41&7)+8*uint32(w>>40&1), uint32(w>>23&15), sx(int64(w>>27&0x3F), 6)
			bw := s.byteMode && cmp == 1
			c := cmp
			var sc int64
			if bw {
				c, sc = 0, 1
			}
			var a uint32
			if w>>38&1 != 0 {
				a = s.post(i, uint32(d6), sc)
			} else {
				a = s.pre(i, uint32(d6), sc)
			}
			if bw {
				if w>>39&1 != 0 {
					s.wr8(a, s.u[r])
				} else {
					s.u[r] = s.rd8(a)
				}
				return
			}
			if w>>39&1 != 0 {
				v := s.dget(r)
				s.compute(c)
				s.dstore(a, v)
			} else {
				v := s.dload(a, i)
				s.compute(c)
				s.dset(r, v)
			}
		})
	case top == 3:
		if w>>43&1 != 0 {
			if s.cond(cc) {
				rx, sy := uint32(w>>23&15), 0x50+uint32(w>>38&15)
				vr, vs := s.u[rx], s.u[sy]
				s.compute(cmp)
				s.u[rx], s.u[sy] = vs, vr
			}
		} else {
			s.condExec(cc, func() {
				src, d := uint32(w>>38&0x1F)<<2|uint32(w>>31&3), uint32(w>>23&0x7F)
				v := s.get(src)
				vs := v
				if s.simd() && src < 16 {
					vs = s.u[0x50+src]
				}
				s.compute(cmp)
				s.set(d, v)
				if s.simd() && d < 16 && !(src >= 0x50 && src < 0x60) {
					s.u[0x50+d] = vs
				}
			})
		}
	case top == 4 && w>>44&1 != 0:
		g := uint32(w >> 37 & 1)
		i := uint32(w>>41&7) + 8*g
		s.wr(s.post(i, s.u[0x20+uint32(w>>38&7)+8*g], 0), uint32(w))
	case top == 4:
		s.condExec(cc, func() {
			g := uint32(w >> 32 & 1)
			i, m, r := uint32(w>>41&7)+8*g, uint32(w>>38&7)+8*g, uint32(w>>23&15)
			a := s.post(i, s.u[0x20+m], 0)
			if w>>31&1 != 0 {
				v := s.dget(r)
				s.shimm(w)
				s.dstore(a, v)
			} else {
				v := s.dload(a, i)
				s.shimm(w)
				s.dset(r, v)
			}
		})
	case top == 5:
		ur := uint32(w >> 32 & 0x7F)
		i := uint32(w>>41&7) + 8*uint32(w>>44&1)
		lw := w>>39&1 != 0
		a := s.pre(i, uint32(w), 0)
		pair := ur < 16 || (ur >= 0x50 && ur < 0x60)
		if lw {
			ws := s.wstep()
			if w>>40&1 != 0 {
				var lo, hi uint32
				if pair {
					lo, hi = s.u[ur&^1], s.u[ur|1]
				} else {
					lo, hi = s.get(ur), 0
				}
				s.wr(a, lo)
				s.wr(a+ws, hi)
			} else {
				lo, hi := s.rd(a), s.rd(a+ws)
				if pair {
					s.u[ur&^1], s.u[ur|1] = lo, hi
				} else {
					s.set(ur, lo)
				}
			}
		} else if pair && s.simd() {
			if w>>40&1 != 0 {
				s.dstore(a, s.dget(ur))
			} else {
				s.dset(ur, s.dload(a, i))
			}
		} else {
			if w>>40&1 != 0 {
				s.ustore(a, s.get(ur))
			} else {
				s.set(ur, s.rd(a))
			}
		}
	case top != 0:
		fail("instruction %012x is not modelled", w)
	case op8 == 0x00:
		if w>>39&1 != 0 {
			fail("IDLE")
		}
	case op8 == 0x01:
		s.condExec(cc, func() { s.compute(cmp) })
	case op8 == 0x02:
		s.condExec(cc, func() { s.shimm(w) })
	case op8 == 0x04:
		s.condExec(cc, func() {
			g := 8 * uint32(w>>38&1)
			src := g + uint32(w>>30&7)
			sc := int64(1)
			if s.byteMode && w>>39&1 != 0 {
				sc = 4
			}
			s.compute(cmp)
			v := s.wrap(src, int64(s.u[0x10+src])+s32(s.u[0x20+g+uint32(w>>27&7)])*sc)
			s.u[0x10+(src^uint32(w>>24&7))] = v
		})
	case op8 == 0x06 || op8 == 0x07:
		if s.cond(cc) {
			if w>>38&1 != 0 && len(s.loops) > 0 {
				s.loops = s.loops[:len(s.loops)-1]
			}
			t := int64(w & 0xFFFFFF)
			if op8&1 != 0 {
				t = pc + sx(t, 24)
			}
			branch(t, w>>39&1 != 0, w>>26&1 != 0)
		}
	case op8 == 0x08 || op8 == 0x09:
		taken := s.cond(cc)
		if taken != (w>>25&1 != 0) {
			s.compute(cmp)
		}
		if taken {
			if w>>38&1 != 0 && len(s.loops) > 0 {
				s.loops = s.loops[:len(s.loops)-1]
			}
			var t int64
			if op8&1 != 0 {
				t = pc + sx(int64(w>>27&0x3F), 6)
			} else {
				t = int64(s.u[0x18+uint32(w>>30&7)]) + s32(s.u[0x28+uint32(w>>27&7)])
			}
			branch(t, w>>39&1 != 0, w>>26&1 != 0)
		}
	case op8 == 0x0A || op8 == 0x0B:
		taken := s.cond(cc)
		if taken != (w>>25&1 != 0) {
			s.compute(cmp)
		}
		if taken {
			db := w>>26&1 != 0
			if len(s.pcstk) == 0 && !db {
				return false
			}
			t := int64(EXIT2)
			if len(s.pcstk) > 0 {
				t = s.pcstk[len(s.pcstk)-1]
				s.pcstk = s.pcstk[:len(s.pcstk)-1]
			}
			k := 0
			if db {
				k = 1
			}
			s.Stats[8+k]--
			s.cycles -= s.brCost[k]
			s.Stats[13] -= s.brCost[k]
			branch(t, false, db)
			s.branchCost(2 + k)
		}
	case op8 == 0x0C || op8 == 0x0D:
		var n int64
		if op8 == 0x0C {
			n = int64(w >> 24 & 0xFFFF)
		} else {
			n = int64(s.get(uint32(w >> 32 & 0x7F)))
		}
		endPC := (pc + sx(int64(w&0xFFFFFF), 24)) & 0xFFFFFF
		if s32(uint32(n)) <= 0 {
			nxt = endPC + 1
			branched = true
		} else {
			s.u[uLCNTR] = uint32(n)
			s.loops = append(s.loops, loopT{pc + 1, endPC, n})
		}
	case op8 == 0x0F:
		ur := uint32(w >> 32 & 0x7F)
		s.set(ur, uint32(w))
		if s.simd() && ur < 16 {
			s.u[0x50+ur] = uint32(w)
		}
	case op8 >= 0x10 && op8 <= 0x13:
		ur := uint32(w >> 32 & 0x7F)
		a := uint32(w)
		pair := ur < 16 || (ur >= 0x50 && ur < 0x60)
		if w>>39&1 != 0 {
			ws := s.wstep()
			if op8&1 != 0 {
				var lo, hi uint32
				if pair {
					lo, hi = s.u[ur&^1], s.u[ur|1]
				} else {
					lo, hi = s.get(ur), 0
				}
				s.wr(a, lo)
				s.wr(a+ws, hi)
			} else {
				lo, hi := s.rd(a), s.rd(a+ws)
				if pair {
					s.u[ur&^1], s.u[ur|1] = lo, hi
				} else {
					s.set(ur, lo)
				}
			}
		} else {
			if op8&1 != 0 {
				s.ustore(a, s.get(ur))
			} else {
				s.set(ur, s.rd(a))
			}
		}
	case op8 == 0x14:
		r, d, bop := 0x70+uint32(w>>32&15), uint32(w), w>>37&7
		v := s.get(r)
		switch bop {
		case 0:
			s.set(r, v|d)
		case 1:
			s.set(r, v&^d)
		case 2:
			s.set(r, v^d)
		case 4:
			s.sz = v&d == 0
			s.tf = v&d != 0
		case 5:
			s.tf = v == d
		}
		if r == uFLAGS && s.u[r] != v {
			s.flagLog = append(s.flagLog, [2]int64{s.cycles, int64(s.u[r])})
		}
	case op8 == 0x16 && w>>39&1 == 0:
		src := 8*uint32(w>>38&1) + uint32(w>>32&7)
		s.u[0x10+(src^uint32(w>>35&7))] = s.wrap(src, int64(s.u[0x10+src])+s32(uint32(w)))
	case op8 == 0x17:
		b := w >> 33 & 0x7F
		if b&0x40 != 0 {
			s.loops = append(s.loops, loopT{M32, M32, int64(s.u[uLCNTR])})
		}
		if b&0x20 != 0 && len(s.loops) > 0 {
			s.loops = s.loops[:len(s.loops)-1]
		}
		if b&0x10 != 0 {
			s.stsstk = append(s.stsstk, stsT{s.u[uMODE1], s.u[uASTATX], s.u[uASTATY], s.packFlags()})
		}
		if b&0x08 != 0 && len(s.stsstk) > 0 {
			e := s.stsstk[len(s.stsstk)-1]
			s.stsstk = s.stsstk[:len(s.stsstk)-1]
			s.u[uMODE1], s.u[uASTATX], s.u[uASTATY] = e.m1, e.ax, e.ay
			s.unpackFlags(e.pf)
		}
		if b&0x04 != 0 {
			s.pcstk = append(s.pcstk, 0)
		}
		if b&0x02 != 0 && len(s.pcstk) > 0 {
			s.pcstk = s.pcstk[:len(s.pcstk)-1]
		}
	case op8 == 0x18:
		t := int64(w & 0xFFFFFF)
		if w>>38&1 != 0 {
			t = (pc + sx(t, 24)) & 0xFFFFFF
		}
		s.u[2] = s.u[0x16]
		s.u[0x16] = s.u[0x17]
		branch(t, false, w>>34&1 != 0 || w>>26&1 != 0)
	case op8 == 0x19:
		oldFP := s.rd(s.u[0x16])
		s.u[0x17] = s.u[0x16]
		s.u[0x16] = oldFP
	default:
		fail("instruction %012x at %#x is not modelled", w, pc)
	}

	for len(s.loops) > 0 && s.loops[len(s.loops)-1].end == pc {
		lp := &s.loops[len(s.loops)-1]
		if lp.count > 1 {
			lp.count--
			nxt = lp.top
			s.branchCost(4)
			break
		}
		s.loops = s.loops[:len(s.loops)-1]
	}

	if !branched && s.pendLeft != 0 {
		if s.pendLeft == 1 {
			t := s.pendT
			s.pendLeft = 0
			if t == EXIT1 || t == EXIT2 {
				s.pc = t
				return false
			}
			nxt = t
		} else {
			s.pendLeft--
		}
	} else if branched && (nxt == EXIT1 || nxt == EXIT2) && s.pendLeft == 0 {
		s.pc = nxt
		return false
	}
	s.pc = nxt
	return true
}

func (s *Sim) Call(entry int64, limit int64) int64 {
	s.pc, s.pcstk, s.loops, s.pendLeft = entry, s.pcstk[:0], s.loops[:0], 0
	s.hzPrev = [2]hzInfo{}
	start := s.cycles
	for s.Step() {
		if s.cycles-start > limit {
			fail("no return after %d instructions (pc %#x)", limit, s.pc)
		}
	}
	return s.cycles - start
}
