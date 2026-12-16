package main

/*
#include <stdint.h>
*/
import "C"
import (
	"unsafe"
)

var sims = map[int32]*Sim{}
var nextID int32 = 1
var lastErr = map[int32]string{}

func sim(h C.int32_t) *Sim { return sims[int32(h)] }

func guard(h C.int32_t, f func()) (ok C.int32_t) {
	defer func() {
		if r := recover(); r != nil {
			if e, isSim := r.(simError); isSim {
				lastErr[int32(h)] = e.msg
				ok = -1
				return
			}
			panic(r)
		}
	}()
	f()
	return 0
}

//export ssim_new
func ssim_new(byteMode C.int32_t) C.int32_t {
	id := nextID
	nextID++
	sims[id] = NewSim(byteMode != 0)
	return C.int32_t(id)
}

//export ssim_free
func ssim_free(h C.int32_t) { delete(sims, int32(h)); delete(lastErr, int32(h)) }

//export ssim_recips_table
func ssim_recips_table(t *C.uint32_t) {
	src := unsafe.Slice((*uint32)(unsafe.Pointer(t)), 128)
	copy(recipsT[:], src)
	recipsLoaded = true
}

// opts: bit0 strict_cbufen, bit1 recips_hw, bit2 log writes, bit3 block-conflict stalls, bit4 pipeline hazard stalls
//
//export ssim_opts
func ssim_opts(h C.int32_t, opts C.int32_t) {
	s := sim(h)
	s.strictCbufen, s.recipsHW, s.logWrites, s.stallsOn, s.hazOn = opts&1 != 0, opts&2 != 0, opts&4 != 0, opts&8 != 0, opts&16 != 0
}

//export ssim_stats
func ssim_stats(h C.int32_t, out *C.int64_t, clear C.int32_t) {
	s := sim(h)
	o := unsafe.Slice((*int64)(unsafe.Pointer(out)), len(s.Stats))
	copy(o, s.Stats[:])
	if clear != 0 {
		s.Stats = [len(s.Stats)]int64{}
	}
}

//export ssim_hz_log
func ssim_hz_log() { hzLog = map[int64]*[7]int64{} }

//export ssim_hz_dump
func ssim_hz_dump(path *C.char) C.int32_t {
	if hzDump(C.GoString(path)) != nil {
		return 1
	}
	return 0
}

//export ssim_branch_cost
func ssim_branch_cost(h C.int32_t, costs *C.int64_t) {
	copy(sim(h).brCost[:], unsafe.Slice((*int64)(unsafe.Pointer(costs)), 5))
}

//export ssim_view
func ssim_view(h C.int32_t, code, base, words C.int64_t) {
	s := sim(h)
	s.viewCode, s.viewBase, s.viewWords = int64(code), int64(base), int64(words)
}

//export ssim_err
func ssim_err(h C.int32_t, buf *C.char, n C.int32_t) {
	b := unsafe.Slice((*byte)(unsafe.Pointer(buf)), int(n))
	m := lastErr[int32(h)]
	k := copy(b[:len(b)-1], m)
	b[k] = 0
}

//export ssim_pm_set
func ssim_pm_set(h C.int32_t, addr C.int64_t, w *C.uint64_t, n C.int32_t) {
	s := sim(h)
	src := unsafe.Slice((*uint64)(unsafe.Pointer(w)), int(n))
	for i, v := range src {
		s.pm[int64(addr)+int64(i)] = v
	}
}

// returns 1 and the word if present
//
//export ssim_pm_get
func ssim_pm_get(h C.int32_t, addr C.int64_t, out *C.uint64_t) C.int32_t {
	v, ok := sim(h).pm[int64(addr)]
	*out = C.uint64_t(v)
	if ok {
		return 1
	}
	return 0
}

//export ssim_pm_del
func ssim_pm_del(h C.int32_t, addr C.int64_t) { delete(sim(h).pm, int64(addr)) }

// raw memory (the dict view: no logging, no pm view)
//
//export ssim_dm_set
func ssim_dm_set(h C.int32_t, addr C.uint32_t, w *C.uint32_t, n C.int32_t) {
	s := sim(h)
	src := unsafe.Slice((*uint32)(unsafe.Pointer(w)), int(n))
	for i, v := range src {
		s.dmSet(uint32(addr)+uint32(i), v)
	}
}

//export ssim_dm_get
func ssim_dm_get(h C.int32_t, addr C.uint32_t, w *C.uint32_t, n C.int32_t) {
	s := sim(h)
	dst := unsafe.Slice((*uint32)(unsafe.Pointer(w)), int(n))
	for i := range dst {
		dst[i] = s.dmGet(uint32(addr) + uint32(i))
	}
}

//export ssim_dm_has
func ssim_dm_has(h C.int32_t, addr C.uint32_t) C.int32_t {
	if sim(h).dmHas(uint32(addr)) {
		return 1
	}
	return 0
}

// the program's view (rd / wr: byte mode, logging, pm view)
//
//export ssim_rd
func ssim_rd(h C.int32_t, a C.uint32_t) C.uint32_t { return C.uint32_t(sim(h).rd(uint32(a))) }

//export ssim_wr
func ssim_wr(h C.int32_t, a, v C.uint32_t) { sim(h).wr(uint32(a), uint32(v)) }

// state: u[128], alt[32], mrf[3], mrb[3], flags, srrf, peyEff, peyNext, pendLeft, pendT, pc, cycles (as uint32 words)
const stateWords = 128 + 32 + 3 + 3 + 8 + 4

//export ssim_get_state
func ssim_get_state(h C.int32_t, out *C.uint32_t) {
	s := sim(h)
	o := unsafe.Slice((*uint32)(unsafe.Pointer(out)), stateWords)
	copy(o[0:128], s.u[:])
	copy(o[128:160], s.alt[:])
	copy(o[160:163], s.mrf[:])
	copy(o[163:166], s.mrb[:])
	o[166] = s.packFlags()
	o[167] = s.srrf
	o[168] = uint32(int32(s.peyEff))
	o[169] = uint32(int32(s.peyNext))
	o[170] = uint32(s.pendLeft)
	o[171] = uint32(s.pendT)
	o[172] = uint32(s.pc)
	o[173] = uint32(s.pc >> 32)
	o[174] = uint32(s.cycles)
	o[175] = uint32(s.cycles >> 32)
	o[176] = uint32(len(s.loops))
	o[177] = uint32(len(s.pcstk))
}

//export ssim_set_state
func ssim_set_state(h C.int32_t, in *C.uint32_t) {
	s := sim(h)
	o := unsafe.Slice((*uint32)(unsafe.Pointer(in)), stateWords)
	copy(s.u[:], o[0:128])
	copy(s.alt[:], o[128:160])
	copy(s.mrf[:], o[160:163])
	copy(s.mrb[:], o[163:166])
	s.unpackFlags(o[166])
	s.srrf = o[167]
	s.peyEff = int8(int32(o[168]))
	s.peyNext = int8(int32(o[169]))
	s.pendLeft = int(o[170])
	s.pendT = int64(o[171])
	s.pc = int64(o[172]) | int64(o[173])<<32
	s.cycles = int64(o[174]) | int64(o[175])<<32
}

// stacks: loops (top, end, count as int64 each), pcstk (int64), stsstk (4 x uint32)
//
//export ssim_get_stacks
func ssim_get_stacks(h C.int32_t, loops *C.int64_t, nl C.int32_t, pcs *C.int64_t, np C.int32_t, sts *C.uint32_t, ns C.int32_t, counts *C.int32_t) {
	s := sim(h)
	c := unsafe.Slice((*int32)(unsafe.Pointer(counts)), 3)
	c[0], c[1], c[2] = int32(len(s.loops)), int32(len(s.pcstk)), int32(len(s.stsstk))
	l := unsafe.Slice((*int64)(unsafe.Pointer(loops)), int(nl)*3)
	for i := 0; i < len(s.loops) && i < int(nl); i++ {
		l[3*i], l[3*i+1], l[3*i+2] = s.loops[i].top, s.loops[i].end, s.loops[i].count
	}
	p := unsafe.Slice((*int64)(unsafe.Pointer(pcs)), int(np))
	for i := 0; i < len(s.pcstk) && i < int(np); i++ {
		p[i] = s.pcstk[i]
	}
	t := unsafe.Slice((*uint32)(unsafe.Pointer(sts)), int(ns)*4)
	for i := 0; i < len(s.stsstk) && i < int(ns); i++ {
		e := s.stsstk[i]
		t[4*i], t[4*i+1], t[4*i+2], t[4*i+3] = e.m1, e.ax, e.ay, e.pf
	}
}

//export ssim_set_stacks
func ssim_set_stacks(h C.int32_t, loops *C.int64_t, nl C.int32_t, pcs *C.int64_t, np C.int32_t, sts *C.uint32_t, ns C.int32_t) {
	s := sim(h)
	s.loops = s.loops[:0]
	l := unsafe.Slice((*int64)(unsafe.Pointer(loops)), int(nl)*3)
	for i := 0; i < int(nl); i++ {
		s.loops = append(s.loops, loopT{l[3*i], l[3*i+1], l[3*i+2]})
	}
	s.pcstk = s.pcstk[:0]
	p := unsafe.Slice((*int64)(unsafe.Pointer(pcs)), int(np))
	s.pcstk = append(s.pcstk, p...)
	s.stsstk = s.stsstk[:0]
	t := unsafe.Slice((*uint32)(unsafe.Pointer(sts)), int(ns)*4)
	for i := 0; i < int(ns); i++ {
		s.stsstk = append(s.stsstk, stsT{t[4*i], t[4*i+1], t[4*i+2], t[4*i+3]})
	}
}

//export ssim_take_writes
func ssim_take_writes(h C.int32_t, out *C.uint32_t, n C.int32_t) C.int32_t {
	s := sim(h)
	k := len(s.writes)
	if out != nil {
		copy(unsafe.Slice((*uint32)(unsafe.Pointer(out)), int(n)), s.writes)
		s.writes = s.writes[:0]
	}
	return C.int32_t(k)
}

//export ssim_flag_log
func ssim_flag_log(h C.int32_t, out *C.int64_t, n C.int32_t) C.int32_t {
	s := sim(h)
	if out != nil {
		o := unsafe.Slice((*int64)(unsafe.Pointer(out)), int(n)*2)
		for i := 0; i < len(s.flagLog) && i < int(n); i++ {
			o[2*i], o[2*i+1] = s.flagLog[i][0], s.flagLog[i][1]
		}
	}
	return C.int32_t(len(s.flagLog))
}

// returns 1 (continue), 0 (returned), -1 (error)
//
//export ssim_step
func ssim_step(h C.int32_t) C.int32_t {
	s := sim(h)
	var r bool
	if guard(h, func() { r = s.Step() }) < 0 {
		return -1
	}
	if r {
		return 1
	}
	return 0
}

// returns the instructions executed, or -1 (error: ssim_err)
//
//export ssim_call
func ssim_call(h C.int32_t, entry, limit C.int64_t) C.int64_t {
	s := sim(h)
	var n int64
	if guard(h, func() { n = s.Call(int64(entry), int64(limit)) }) < 0 {
		return -1
	}
	return C.int64_t(n)
}

func main() {}
