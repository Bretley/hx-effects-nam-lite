package main

import (
	"fmt"
	"os"
	"sort"
)

// hzLog: per-address cycles of each rule, across every simulator (ssim_hz_log turns it on, ssim_hz_dump writes it)
var hzLog map[int64]*[7]int64

// The SHARC 214xx pipeline stalls of the Programming Reference (rev 2.4, section 4-109 "Instruction Pipeline
// Hazards" and appendix A "Universal Register Effect Latency"), added to cycles when hazOn (ssim_opts bit 4):
//   - multiplier operands: both inputs of a multiply produced by an ALU or multiplier op of the instruction
//     just before: 1 stall
//   - a compute that reads a fixed-point register right after a floating-point multiply: 1 stall
//   - an address-generator register (I, B, L, or the same M) loaded and then used to make an address by the
//     next instruction: 2 stalls, by the one after that: 1 stall
//   - a write to MODE1 or MODE2 (a move, BIT SET/CLR/TGL, PUSH/POP STS): 1 stall
//   - a conditional branch right after a compute, a bit operation or an ASTAT write: 1 stall (2 when it tests
//     a multiplier flag after a multiply)
//   - a counter loop whose body is 1, 2 or 4 instructions: 1 stall after the DO
// Stats 14..19 count the cycles of each rule.

type hzInfo struct {
	valid     bool
	dest      uint16 // registers 0..15 written by an ALU or multiplier op
	fmul      bool
	mul       bool
	flagSet   bool   // a compute, a bit operation, or an ASTAT write
	dagW      uint64 // address-generator registers loaded: I 0..15, M 16..31, L 32..47, B 48..63
}

// computeInfo: what a 23-bit compute field reads and writes
func computeInfo(c uint32, h *hzInfo) (mulIn [2]int, hasMul bool, fixedIn bool) {
	if c == 0 {
		return
	}
	h.flagSet = true
	n, x, y := int(c>>8&15), int(c>>4&15), int(c&15)
	if c>>22 != 0 {
		code := c >> 16 & 0x3F
		if code <= 1 { // MR register moves
			fixedIn = true
			if code == 0 {
				h.dest |= 1 << uint(n)
			}
			return
		}
		m := int(c >> 12 & 15)
		xm, ym := int(c>>6&3), 4+int(c>>4&3)
		mulIn, hasMul = [2]int{xm, ym}, true
		h.mul = true
		h.dest |= 1 << uint(n)
		switch {
		case code >= 0x20: // multiply with dual add/subtract: Rs in bits 19..16
			h.dest |= 1<<uint(m) | 1<<uint(c>>16&15)
			if code&0x10 != 0 {
				h.fmul = true
			} else {
				fixedIn = true
			}
		case code >= 0x18:
			h.dest |= 1 << uint(m)
			h.fmul = true
			if code == 0x1A || code == 0x1B {
				fixedIn = true
			}
		default: // fixed multiply/accumulate
			fixedIn = true
			if !(code >= 0x08 && code <= 0x0A) && !(code >= 0x10 && code <= 0x12) {
				h.dest |= 1 << uint(m)
			}
		}
		return
	}
	op := c >> 12 & 0xFF
	switch c >> 20 & 3 {
	case 0: // ALU
		if c>>16&15 == 7 || c>>16&15 == 0xF { // dual add/subtract
			if op>>4 == 7 || op>>4 == 0xF {
				h.dest |= 1<<uint(n) | 1<<uint(c>>12&15)
				fixedIn = op>>4 == 7
				return
			}
		}
		if op != 0x0A && op != 0x0B && op != 0x8A {
			h.dest |= 1 << uint(n)
		}
		fixedIn = op < 0x80 || op == 0xBD || op == 0xCA || op == 0xD9 || op == 0xDA || op == 0xDD
	case 1: // multiplier
		h.mul = true
		mulIn, hasMul = [2]int{x, y}, true
		if op == 0x30 {
			h.fmul = true
			h.dest |= 1 << uint(n)
		} else {
			fixedIn = true
			if op>>6 != 0 && op>>1&3 == 0 || op>>6 == 0 && op>>1&3 == 0 {
				h.dest |= 1 << uint(n)
			}
		}
	default: // shifter
		fixedIn = true
	}
	return
}

func dagIdxI(i uint32) uint64 { return 1<<i | 1<<(32+i) | 1<<(48+i) }

func (s *Sim) hzStall(rule int, n int64) {
	if n <= 0 {
		return
	}
	s.Stats[14+rule] += n
	if hzLog != nil {
		e := hzLog[s.pc]
		if e == nil {
			e = new([7]int64)
			hzLog[s.pc] = e
		}
		e[rule] += n
	}
	if s.hazOn {
		s.cycles += n
	}
}

// hazards: run at the start of step1 for the instruction word w at pc
func (s *Sim) hazards(w uint64, pc int64) {
	if hzLog != nil {
		e := hzLog[pc]
		if e == nil {
			e = new([7]int64)
			hzLog[pc] = e
		}
		e[6]++
	}
	top, op8, cc, cmp := w>>45, w>>40, uint32(w>>33&31), uint32(w&0x7FFFFF)
	var h hzInfo
	h.valid = true
	var mulIn [2]int
	var hasMul, fixedIn bool
	var use uint64 // address-generator registers read to make an address
	useIM := func(i, m uint32) {
		use |= dagIdxI(i)
		if m < 16 {
			use |= 1 << (16 + m)
		}
	}
	const noM = 99
	ldDest := func(ur uint32) {
		switch {
		case ur >= 0x10 && ur < 0x40:
			h.dagW |= 1 << (ur - 0x10)
			if ur >= 0x30 {
				h.dagW |= 1 << (ur - 0x30) // a B write sets I too
			}
		case ur == uMODE1 || ur == uMODE2:
			s.hzStall(3, 1)
		case ur == uASTATX || ur == uASTATY:
			h.flagSet = true
		}
	}
	condBr := false
	switch {
	case top == 1:
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
		useIM(uint32(w>>41&7), uint32(w>>38&7))
		useIM(8+uint32(w>>30&7), 8+uint32(w>>27&7))
	case top == 2:
		g := uint32(w >> 32 & 1)
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
		useIM(uint32(w>>41&7)+8*g, uint32(w>>38&7)+8*g)
		if w>>31&1 == 0 {
			ldDest(uint32(w >> 23 & 0x7F))
		}
	case top == 3 && w>>44&1 == 0:
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
		useIM(uint32(w>>41&7)+8*uint32(w>>40&1), noM)
	case top == 3:
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
		if w>>43&1 == 0 {
			ldDest(uint32(w >> 23 & 0x7F))
		}
	case top == 4 && w>>44&1 != 0:
		g := uint32(w >> 37 & 1)
		useIM(uint32(w>>41&7)+8*g, uint32(w>>38&7)+8*g)
	case top == 4:
		g := uint32(w >> 32 & 1)
		useIM(uint32(w>>41&7)+8*g, uint32(w>>38&7)+8*g)
		fixedIn, h.flagSet = true, true
	case top == 5:
		useIM(uint32(w>>41&7)+8*uint32(w>>44&1), noM)
		if w>>40&1 == 0 {
			ldDest(uint32(w >> 32 & 0x7F))
		}
	case top != 0:
	case op8 == 0x01:
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
	case op8 == 0x02:
		fixedIn, h.flagSet = true, true
	case op8 == 0x04:
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
		g := 8 * uint32(w>>38&1)
		useIM(g+uint32(w>>30&7), g+uint32(w>>27&7))
	case op8 == 0x06 || op8 == 0x07:
		condBr = true
	case op8 == 0x08 || op8 == 0x09:
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
		condBr = true
		if op8 == 0x08 {
			useIM(8+uint32(w>>30&7), 8+uint32(w>>27&7))
		}
	case op8 == 0x0A || op8 == 0x0B:
		mulIn, hasMul, fixedIn = computeInfo(cmp, &h)
		condBr = true
	case op8 == 0x0C || op8 == 0x0D:
		if d := (sx(int64(w&0xFFFFFF), 24)); d == 1 || d == 2 || d == 4 {
			s.hzStall(5, 1)
		}
	case op8 == 0x0F || (op8 >= 0x10 && op8 <= 0x13 && op8&1 == 0):
		ldDest(uint32(w >> 32 & 0x7F))
	case op8 == 0x14:
		r, bop := 0x70+uint32(w>>32&15), w>>37&7
		h.flagSet = true
		if (r == uMODE1 || r == uMODE2) && bop <= 2 {
			s.hzStall(3, 1)
		}
	case op8 == 0x16 && w>>39&1 == 0:
		useIM(8*uint32(w>>38&1)+uint32(w>>32&7), noM)
	case op8 == 0x17:
		if w>>33&0x18 != 0 {
			s.hzStall(3, 1)
		}
	}
	p := s.hzPrev[0]
	if hasMul && p.valid && p.dest&(1<<uint(mulIn[0])) != 0 && p.dest&(1<<uint(mulIn[1])) != 0 {
		s.hzStall(0, 1)
	}
	if fixedIn && p.valid && p.fmul {
		s.hzStall(1, 1)
	}
	if use&s.hzPrev[0].dagW != 0 {
		s.hzStall(2, 2)
	} else if use&s.hzPrev[1].dagW != 0 {
		s.hzStall(2, 1)
	}
	if condBr && cc != 31 && cc != 15 && p.valid && p.flagSet {
		n := int64(1)
		if p.mul && (cc == 5 || cc == 6 || cc == 21 || cc == 22) {
			n = 2
		}
		s.hzStall(4, n)
	}
	s.hzCur = h
}

// hzEnd: after the instruction; refill: the pipeline was refilled (a taken branch), so nothing is forwarded
func (s *Sim) hzEnd(refill bool) {
	if refill {
		s.hzPrev = [2]hzInfo{}
		return
	}
	s.hzPrev[1], s.hzPrev[0] = s.hzPrev[0], s.hzCur
}

func hzDump(path string) error {
	f, err := os.Create(path)
	if err != nil {
		return err
	}
	defer f.Close()
	pcs := make([]int64, 0, len(hzLog))
	for pc := range hzLog {
		pcs = append(pcs, pc)
	}
	sort.Slice(pcs, func(i, j int) bool { return pcs[i] < pcs[j] })
	fmt.Fprintln(f, "pc mul_operands fixed_after_fmul dag_load mode cond_branch short_loop executed")
	for _, pc := range pcs {
		e := hzLog[pc]
		fmt.Fprintf(f, "%#x %d %d %d %d %d %d %d\n", pc, e[0], e[1], e[2], e[3], e[4], e[5], e[6])
	}
	return nil
}
