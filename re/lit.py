"""Study helper: who loads a literal-pool word (ldr rX, [pc, #n]) and where a function is called (bl)."""
import sys
from fw import effects as e


def loaders(pool_va, back=0x1000):
    out = []
    for i in e.dis(pool_va - back, back):
        if i.mnemonic.startswith('ldr') and 'pc' in i.op_str:
            try:
                imm = int(i.op_str.split('#')[1].rstrip(']'), 0)
            except Exception:
                continue
            if ((i.address + 4) & ~3) + imm == pool_va:
                out.append(i.address)
    return out


def callers(fn, lo=0x28000000, hi=None):
    """bl/blx/b.w sites with target fn, by scanning Entry 0's code segments (slow but simple)."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    out = []
    for off, n, base in e.segs:
        if not (0x28000000 <= base < 0x29000000):
            continue
        b = e.b[off:off + n]
        for k in range(0, n - 4, 2):
            h1, h2 = b[k] | b[k + 1] << 8, b[k + 2] | b[k + 3] << 8
            if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) in (0xD000, 0xC000, 0x9000):
                s = (h1 >> 10) & 1
                j1, j2 = (h2 >> 13) & 1, (h2 >> 11) & 1
                i1, i2 = ~(j1 ^ s) & 1, ~(j2 ^ s) & 1
                imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                if s:
                    imm -= 1 << 25
                pc = base + k + 4
                t = pc + imm
                if (h2 & 0xD000) == 0xC000:
                    t &= ~3
                if t == fn:
                    out.append(base + k)
    return out


if __name__ == '__main__':
    print([hex(x) for x in loaders(int(sys.argv[1], 0))])
