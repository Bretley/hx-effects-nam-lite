#!/usr/bin/env python3
"""dsp_opt_port.py - carry nocaseguy's bit-exact DSP rewrites (HX Stomp 3.80.0) to the HX Effects 3.80.0.

His patch list (patch.json, from the dsp-opt-patch-list branch of github.com/nocaseguy/hx-stomp-nam-lite,
GPL-3.0-or-later) gives, per group, a stock HX Stomp routine's range, a hash of it, and the units his rewrite
sets. It is read here as data, never copied into this repo. The loader-stream reader below follows his
tools/dsp_opt/apply.py (GPL-3.0-or-later).

For each group this tool:
  1. finds the routine in the HX Effects' Entry 2: the same units at one shift, or the same units but for a few
     instructions that differ only in an absolute-address field (the two firmwares lay memory out a little
     differently);
  2. turns every such difference into a verified pair (HX Stomp address -> HX Effects address);
  3. moves his new units by the shift and relocates every absolute-address field in them: a direct jump or call
     (opcode 0x06), a DM(address) move (0x10..0x13), an immediate load into an I or B register (0x0F); and
     checks that relative branches and loop ends still land where they should. An address is relocated only
     when it is verified: a pair seen in step 2, inside the group itself, or a place whose code or data is the
     same in both firmwares at a known offset. Anything else refuses the group;
  4. leaves 16-bit VISA groups (and the DDR2 one) for review: there is no VISA decoder here, so their
     addresses can't be checked.

usage: python tools/dsp_opt_port.py PATCH.json STOMP.hxf EFFECTS.hxf [--report OUT.json] [--verbose NAME]
"""
import argparse
import collections
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import l6ia            # noqa: E402
import patch_amp as pa  # noqa: E402

M32, M24 = 0xFFFFFFFF, 0xFFFFFF
FORM = {3: 16, 5: 48, 2: 48, 4: 32, 1: 32, 10: 32}


# ---- the loader stream (after nocaseguy's apply.py) --------------------------------------------------------------

def nwords(tag, cnt):
    return {5: ((cnt + 1) & ~1) * 3 // 2, 4: cnt, 3: (cnt + 1) // 2, 6: cnt * 2, 10: cnt, 9: cnt}.get(tag, 0)


def stream_blocks(e2):
    w = list(struct.unpack("<%dI" % (len(e2) // 4), e2))
    out, i = [], 384
    while i + 3 <= len(w):
        tag, cnt, addr = w[i:i + 3]
        if tag > 12:
            raise SystemExit(f"loader stream: no block at word {i} (tag {tag:#x})")
        out.append((i, tag, cnt, addr))
        if tag == 0:
            return w, out
        i += 3 + nwords(tag, cnt)
    raise SystemExit("loader stream: FINAL_INIT not found")


def pm_parcel(a):
    base = a & ~0x1FFFF
    return 0x100000 + 2 * (base - 0x80000) + 3 * (a - base)


def block_units(w, blk):
    i, tag, cnt, addr = blk
    if tag == 3:
        return [(addr + j, w[i + 3 + j // 2] >> (16 * (1 - (j & 1))) & 0xFFFF) for j in range(cnt)]
    if tag == 5:
        n = ((cnt + 1) & ~1) * 3 // 2
        raw = struct.pack("<%dI" % n, *w[i + 3:i + 3 + n])
        return [(addr + j, int.from_bytes(raw[6 * j:6 * j + 6], "little")) for j in range(cnt)]
    if tag in (4, 10):
        return [(addr + j, w[i + 3 + j]) for j in range(cnt)]
    if tag in (1, 2):
        return [(addr + j, 0) for j in range(cnt)]
    return []


class Image:
    """One firmware's Entry 2 as memory: parcels (internal), and per form the units by address."""

    def __init__(self, path):
        data, _ = pa.load_l6ia_from_any(path)
        self.e2 = l6ia.swap32(pa.get_entry_swapped(data, 2))
        w, blocks = stream_blocks(self.e2)
        self.parcel, self.code, self.data, self.ext, self.short = {}, {}, {}, {}, {}
        for blk in blocks:
            tag = blk[1]
            if tag == 0:
                break
            for a, v in block_units(w, blk):
                if tag == 3:
                    self.parcel[a] = (16, a, v, 0)
                    self.short[a] = v
                elif tag in (5, 2):
                    p = pm_parcel(a)
                    for k in range(3):
                        self.parcel[p + k] = (48, a, v, k)
                    self.code[a] = v
                elif tag in (4, 1, 10):
                    if a >= 0x200000:
                        self.ext[a] = v
                    else:
                        p = 0x100000 + 2 * (a - 0x80000)
                        for k in range(2):
                            self.parcel[p + k] = (32, a, v, k)
                        self.data[a] = v
        try:                                    # Blob 0 (Entry 4), as the ARM loads it into DDR2 at boot
            e4 = pa.get_entry_swapped(data, 4)
            w4 = struct.unpack('<%dI' % (len(e4) // 4), e4)
            d = w4[3]
            for k, v in enumerate(w4[w4[d + 1]: w4[d + 1] + w4[d]]):
                self.ext.setdefault(pa.SHARC_BLOB0_BASE + k, v)
        except Exception:
            pass


# ---- address fields -----------------------------------------------------------------------------------------------

def sx(v, bits):
    return v - (1 << bits) if v >> (bits - 1) & 1 else v


def fields(w):
    """The address-bearing fields of a 48-bit instruction: [(kind, value)]. kind 'abs24' (direct jump/call),
    'rel24' (relative jump/call, loop end), 'rel6' (short relative), 'dm32' (DM(address)), 'imm32' (an immediate
    into an I or B register), 'const32' (any other 32-bit immediate: only flagged when it looks like an address)."""
    op8, top = w >> 40, w >> 45
    if not top and op8 not in KNOWN_OPS:
        return [("unknown", op8)]
    if top:
        if top == 4 and w >> 44 & 1 or top == 5:  # memory = constant; ureg <-> DM(offset, I)
            return [("const32", w & M32)]
        return []
    if op8 in (0x06, 0x18):                       # direct jump/call; CJUMP
        return [("abs24", w & M24)]
    if op8 in (0x07, 0x0C, 0x0D):                 # relative jump/call; loop ends
        return [("rel24", sx(w & M24, 24))]
    if op8 == 0x09:
        return [("rel6", sx(w >> 27 & 0x3F, 6))]
    if op8 == 0x0F:
        ur = w >> 32 & 0x7F
        return [("imm32" if 0x10 <= ur < 0x20 or 0x40 <= ur < 0x50 else "const32", w & M32)]   # I or B
    if 0x10 <= op8 <= 0x13:
        return [("dm32", w & M32)]
    if op8 in (0x14, 0x16):
        return [("const32", w & M32)]
    return []


KNOWN_OPS = {0x00, 0x01, 0x02, 0x04, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0F, 0x10, 0x11, 0x12, 0x13,
             0x14, 0x16, 0x17, 0x18, 0x19}


def put_field(w, kind, v):
    if kind in ("abs24", "rel24"):
        return w & ~M24 | v & M24
    if kind == "rel6":
        return w & ~(0x3F << 27) | (v & 0x3F) << 27
    return w & ~M32 | v & M32


# ---- verifying addresses -----------------------------------------------------------------------------------------

class Mapper:
    def __init__(self, st, fx):
        self.st, self.fx = st, fx
        self.pairs = {}                     # ("code"|"data", stomp address) -> effects address
        self.deltas = {"code": collections.Counter(), "data": collections.Counter()}

    def add(self, space, a, b):
        old = self.pairs.get((space, a))
        if old is not None and old != b:
            raise ValueError(f"{space} {a:#x} maps to both {old:#x} and {b:#x}")
        self.pairs[(space, a)] = b
        self.deltas[space][b - a] += 1

    def _same(self, mem_s, mem_f, a, d, n=8, need=7):
        hit = tot = 0
        for k in range(n):
            x, y = mem_s.get(a + k), mem_f.get(a + d + k)
            if x is None or y is None:
                continue
            tot += 1
            hit += x == y
        return tot >= need and hit >= need

    def code(self, a):
        """The HX Effects address of HX Stomp code address a, or None."""
        if ("code", a) in self.pairs:
            return self.pairs[("code", a)]
        for d in [0] + [d for d, _ in self.deltas["code"].most_common()]:
            if self._same(self.st.code, self.fx.code, a, d):
                return a + d
        return None

    def datum(self, a):
        if ("data", a) in self.pairs:
            return self.pairs[("data", a)]
        mem_s, mem_f = (self.st.ext, self.fx.ext) if a >= 0x200000 else (self.st.data, self.fx.data)
        for d in [0] + [d for d, _ in self.deltas["data"].most_common()]:
            if self._same(mem_s, mem_f, a, d):
                return a + d
        return None


def looks_like_address(v, img):
    return v in img.code or v in img.data or (0x200000 <= v < 0x4000000 and v in img.ext)


# ---- one group ----------------------------------------------------------------------------------------------------

def stock_units(img, g):
    """The 48-bit units in a group's stock parcel range: {address: value}."""
    out = {}
    for q in range(g["first"], g["end"]):
        v = img.parcel.get(q)
        if v and v[0] == 48:
            out[v[1]] = v[2]
    return out


def find_shift(st, fx, g, units):
    """Best unit shift of the group's 48-bit stock code in the HX Effects: (shift, [(address, stomp, effects)])."""
    addrs = sorted(units)
    cands = collections.Counter()
    vals = collections.defaultdict(list)
    for a, v in fx.code.items():
        vals[v].append(a)
    for a in addrs:
        for b in vals.get(units[a], ())[:50]:
            cands[b - a] += 1
    best = None
    for d, _ in cands.most_common(8):
        diff = [(a, units[a], fx.code.get(a + d)) for a in addrs if fx.code.get(a + d) != units[a]]
        if any(x[2] is None for x in diff):
            continue
        if best is None or len(diff) < len(best[1]):
            best = (d, diff)
    return best


def port_group(st, fx, mp, g, log):
    tags = {t for t, _, _ in g["set"]}
    if g["space"] != "internal" or tags != {5}:
        kind = "VISA" if 3 in tags else "DDR2" if 10 in tags else str(sorted(tags))
        return dict(status="review", why=f"{kind} code: no decoder here, its addresses can't be checked")
    units = stock_units(st, g)
    found = find_shift(st, fx, g, units)
    if found is None:
        return dict(status="refused", why="not found in the HX Effects")
    d, diff = found
    if len(diff) > max(3, len(units) // 4):
        return dict(status="refused", why=f"best shift {d:+d} leaves {len(diff)} of {len(units)} instructions different")
    for a, vs, vf in diff:                       # every difference must be an address field, nothing else
        fs, ff = fields(vs), fields(vf)
        if len(fs) != 1 or len(ff) != 1 or fs[0][0] != ff[0][0] or put_field(vs, fs[0][0], ff[0][1]) != vf:
            return dict(status="refused", why=f"stock {a:#x}: {vs:012x} vs {vf:012x} differ outside an address field")
        kind, x, y = fs[0][0], fs[0][1], ff[0][1]
        if kind == "abs24":
            mp.add("code", x, y)
        elif kind in ("dm32", "imm32"):
            mp.add("data" if not (x in st.code) else "code", x, y)
        elif kind in ("rel24", "rel6"):
            mp.add("code", a + x, a + d + y)
        elif mp.pairs.get(("data", x)) == y or mp.datum(x) == y:
            mp.add("data", x, y)                 # a constant that is a verified address (loaded into R, then used)
        else:
            return dict(status="refused", why=f"stock {a:#x}: a constant differs ({x:#x} vs {y:#x})")
    lo, hi = min(units), max(units) + 1
    same = {a for a, _, _ in diff}
    for a, v in units.items():                   # identical stock instructions prove their addresses too
        if a in same:
            continue
        for kind, x in fields(v):
            if kind == "abs24" and not lo <= x < hi:
                mp.add("code", x, x)
            elif kind in ("dm32", "imm32") and not lo <= x < hi and looks_like_address(x, st):
                mp.add("code" if x in st.code else "data", x, x)
    return dict(status="matched", shift=d, differing=len(diff), lo=lo, hi=hi)


def relocate(st, fx, mp, g, m, log):
    """g's new units for the HX Effects, or a reason why not."""
    d, lo, hi = m["shift"], m["lo"], m["hi"]
    out, moved, flags = [], 0, []
    for tag, a, v in g["set"]:
        if not lo <= a < hi:
            return None, f"unit {a:#x} is outside the stock routine ({lo:#x}..{hi:#x})"
        nv = v
        for kind, x in fields(v):
            if kind == "unknown":
                return None, f"{a:#x}: opcode {x:#04x} is not decoded here; port it by hand"
            if kind == "abs24":
                t = x + d if lo <= x < hi else mp.code(x)
                if t is None:
                    return None, f"{a:#x}: jump/call to {x:#x}, which can't be placed in the HX Effects"
                nv = put_field(nv, kind, t)
            elif kind in ("rel24", "rel6"):
                t = a + x
                if not lo <= t < hi:
                    tf = mp.code(t)
                    if tf is None or tf != t + d:
                        return None, f"{a:#x}: relative branch to {t:#x}, outside the routine and not moved by {d:+d}"
            elif kind in ("dm32", "imm32"):
                if lo <= x < hi:
                    t = x + d
                elif x in st.code:
                    t = mp.code(x)
                else:
                    t = mp.datum(x)
                if t is None:
                    if kind == "imm32" and not looks_like_address(x, st):
                        flags.append(f"{a:#x}: I/B = {x:#x} (not an address in either firmware: kept)")
                        continue
                    return None, f"{a:#x}: address {x:#x} can't be verified in the HX Effects"
                nv = put_field(nv, kind, t)
            elif kind == "const32" and ("data", x) in mp.pairs:
                nv = put_field(nv, kind, mp.pairs[("data", x)])     # the stock code uses it as an address
            elif kind == "const32" and looks_like_address(x, st) and (mp.datum(x) or x) != x:
                return None, f"{a:#x}: a constant {x:#x} looks like an address that moves; port it by hand"
        moved += nv != v
        out.append((tag, a + d, nv))
    log.append(f"  {moved} of {len(out)} units relocated" + (f"; {len(flags)} flags" if flags else ""))
    return out, flags


def port_all(p, st, fx):
    """Port every group of patch list p from Image st (HX Stomp) to Image fx (HX Effects): (report, mapper, found)."""
    mp = Mapper(st, fx)
    found = {}
    for rnd in range(2):                         # pass 1 (twice: a pair one group proves can clear another)
        for g in p["groups"]:                    # find every group; collect the address pairs
            if rnd and found[g["name"]][0]["status"] != "refused":
                continue
            log = []
            found[g["name"]] = (port_group(st, fx, mp, g, log), log)
    report = {}
    for g in p["groups"]:                        # pass 2: relocate the new units
        m, log = found[g["name"]]
        r = dict(m, engine=g["engine"], about=g["about"], units=len(g["set"]))
        if m["status"] == "matched":
            units, why = relocate(st, fx, mp, g, m, log)
            if units is None:
                r.update(status="refused", why=why)
            else:
                r.update(status="ported", flags=why, set=units)
        report[g["name"]] = r
    for x, y in p.get("together", []):
        if (report[x]["status"] == "ported") != (report[y]["status"] == "ported"):
            for n in (x, y):
                if report[n]["status"] == "ported":
                    report[n].update(status="refused", why=f"{x} and {y} go together")
    return report, mp, found


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("patch")
    ap.add_argument("stomp")
    ap.add_argument("effects")
    ap.add_argument("--report")
    ap.add_argument("--verbose")
    ap.add_argument("--selftest", action="store_true",
                    help="relocate each group's HX Stomp stock code the same way; it must give the HX Effects' own stock code")
    a = ap.parse_args()
    p = json.load(open(a.patch))
    st, fx = Image(a.stomp), Image(a.effects)
    report, mp, found = port_all(p, st, fx)
    if a.selftest:                               # the relocation, on code whose answer is known
        bad = 0
        for g in p["groups"]:
            m = found[g["name"]][0]
            if m["status"] != "matched" and report[g["name"]]["status"] != "ported":
                continue
            m = dict(found[g["name"]][0]) if "shift" in found[g["name"]][0] else None
            if not m or "shift" not in m:
                continue
            fake = dict(g, set=[(5, x, v) for x, v in sorted(stock_units(st, g).items())])
            units, why = relocate(st, fx, mp, fake, m, [])
            if units is None:
                print(f"selftest {g['name']}: refused: {why}"); bad += 1; continue
            wrong = [(x, v, fx.code.get(x)) for _, x, v in units if fx.code.get(x) != v]
            if wrong:
                bad += 1
                print(f"selftest {g['name']}: {len(wrong)} of {len(units)} differ, first {wrong[0][0]:#x}: "
                      f"{wrong[0][1]:012x} vs {wrong[0][2]:012x}")
        print(f"selftest: {'ALL OK' if not bad else f'{bad} groups FAILED'}")
    c = collections.Counter(r["status"] for r in report.values())
    print(f"{len(report)} groups: " + ", ".join(f"{k} {v}" for k, v in c.most_common()))
    print(f"address pairs: {len(mp.pairs)}; code deltas {dict(mp.deltas['code'])}; data deltas {dict(mp.deltas['data'])}")
    for n, r in report.items():
        extra = (f"shift {r['shift']:+d}, {r['differing']} differ" if "shift" in r else "")
        print(f"{n:16s} {r['engine']:10s} {r['status']:8s} {extra:24s} {r.get('why', '')}")
        if r.get("flags"):
            for f in r["flags"]:
                print(f"{'':28s}flag: {f}")
    if a.report:
        json.dump(report, open(a.report, "w"), indent=1)


if __name__ == "__main__":
    main()
