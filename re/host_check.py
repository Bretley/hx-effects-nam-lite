"""Study helper: can a stock block host a new effect? (Synth Guy on Dig w/Mod, Bass Guy on Phaze Eko)

For each model name: its Entry 3 record (name index, model id, knobs, sync knobs, metadata such as followEnable), any
other model with the same display name (a stereo twin), its browser items (list slot and block type byte, 0x08 =
an ordinary delay), Entry 0's Table 2 followEnable byte, and whether its name index appears as a movw immediate
followed by a cmp anywhere in Entry 0's code (the app's hard-coded special-delay lists, tools/special_delay_patch.py).
Also which build_all.py EFFECTS already take it over.

    .venv/bin/python re/host_check.py HD2_DL4DigDelayWithMod L6PhazeEko
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.path.insert(0, ROOT)
import capstone  # noqa: E402
from fw import effects as e, entry, pa  # noqa: E402


def movw_cmp_sites(imm):
    """Thumb-2 movw rX, #imm followed (within 2 instructions) by a cmp using rX, anywhere in Entry 0's code."""
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    out = []
    for off, n, base in e.segs:
        if not (0x28000000 <= base < 0x29000000):
            continue
        b = e.b[off:off + n]
        for k in range(0, n - 8, 2):
            h1, h2 = b[k] | b[k + 1] << 8, b[k + 2] | b[k + 3] << 8
            if (h1 & 0xFBF0) != 0xF240 or (h2 & 0x8000):
                continue
            v = ((h1 & 0xF) << 12) | ((h1 >> 10) & 1) << 11 | ((h2 >> 12) & 7) << 8 | (h2 & 0xFF)
            if v != imm:
                continue
            rd = (h2 >> 8) & 0xF
            nxt = list(md.disasm(bytes(b[k + 4:k + 12]), base + k + 4))[:2]
            if any(i.mnemonic.startswith('cmp') and re.search(rf'\br{rd}\b', i.op_str) for i in nxt):
                out.append(base + k)
    return out


def main():
    info = pa.parse_entry3_full(entry(e.img, 3))
    A = pa.EFFECTS_E0
    u = lambda va: e.u32(va)
    items_by_name = {}
    for slot in range(52):
        lp, lc = u(A.BLIST_PTR_TAB + 4 * slot), u(A.BLIST_CNT_TAB + 4 * slot)
        for k in range(lc if lp else 0):
            it = lp + 48 * k
            items_by_name.setdefault(u(it + 4), []).append((slot, it, e.bytes(it, 1)[0]))
    ba = open(os.path.join(ROOT, 'build_all.py')).read()
    for q in sys.argv[1:]:
        m = pa.find_model(info, q)
        ni = m['words'][2]
        twins = [x['name'] for x in info['models'] if x['displayName'] == m['displayName'] and x['name'] != m['name']]
        knobs = [p['name'] for p in m['params']]
        print(f"== {m['name']}  display {m['displayName']!r}  model id {m['model_id']}  name index {ni:#x}  blob {m['blob_index']}")
        print(f"   knobs: {', '.join(knobs)}")
        print(f"   tempo sync knobs: {[k for k in knobs if k in ('Time', 'SyncSelect1', 'TempoSync1')]}")
        print(f"   metadata: { {k: v for k, v in m['meta'].items() if k in ('followEnable', 'loadBypassed', 'type', 'category', 'displayName', 'stereo', 'mono')} }")
        print(f"   other models with the same display name (stereo twin?): {twins or 'none'}")
        print(f"   name ends Mono/Stereo: {bool(re.search(r'(Mono|Stereo)$', m['name']))}")
        its = items_by_name.get(ni, [])
        print(f"   browser items: {[(s, hex(it), hex(t)) for s, it, t in its] or 'none'}")
        print(f"   movw #{ni:#x} + cmp sites in Entry 0 (special lists): {[hex(x) for x in movw_cmp_sites(ni)] or 'none'}")
        users = re.findall(rf"'(\w+)':\s*dict\(takeover='{re.escape(m['name'])}'", ba)
        print(f"   build_all EFFECTS taking it over: {users or 'none'}")


if __name__ == '__main__':
    main()
