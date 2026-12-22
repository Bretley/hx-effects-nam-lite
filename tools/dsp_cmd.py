"""dsp_cmd.py - the heartbeat interrupt's state and commands (hostprobe_hb.asm, HOSTPROBE_HB=1), over USB through the
memory window. Works while DSP code is stuck, as long as the SPI runs. Close HX Edit first.

usage: dsp_cmd.py snap [N]               heartbeat (counter, PC, Probe calls) and the interrupted code's registers, N times
       dsp_cmd.py write ADDR VALUE       DSP DM(ADDR) = VALUE (careful)
       dsp_cmd.py endloop LO HI          if the interrupted PC is in LO..HI: end its hardware loop (CURLCNTR = 1)
       dsp_cmd.py regs [-o FILE]         every register of the interrupted code, and its PC stack (FILE: the raw words)
       dsp_cmd.py time ADDR [VALUE] [N]  cycles for 16 back-to-back reads at ADDR, ADDR+1.. (with VALUE: writes of it;
                                         careful), N times (op 4)
       dsp_cmd.py stride ADDR STEP [N]   cycles for 16 reads at ADDR, ADDR+STEP, .. (op 5)
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw  # noqa: E402
import usb_read as ur  # noqa: E402

TX = (0x10088858, 0x10088C58)               # ARM -> DSP frames
RX = (0x10088058, 0x10088458)               # DSP -> ARM frames
HB_W, SNAPW, CMD_RQ, CMD_ACK, CMD_KEY = 252, 236, 208, 248, 0x434D4421     # hostprobe_kernel.py HBC
M32 = 0xFFFFFFFF


def hs(w):
    return ((w << 16) | (w >> 16)) & M32


def words(u, addr, n):
    return [hs(x) for x in struct.unpack(f'<{n}I', mw.peek(u, addr, 4 * n))]


def snap(u):
    b = RX[0]
    cnt, pc, polls = words(u, b + 4 * HB_W, 3)
    i0, i1, i2, i3, i8, r0, cur, lc = words(u, b + 4 * SNAPW, 8)
    return (f'cnt {cnt} pc {pc & 0xFFFFFF:#08x} polls {polls} | I0 {i0:#x} I1 {i1:#x} I2 {i2:#x} I3 {i3:#x} I8 {i8:#x} '
            f'R0 {r0:#x} CURLCNTR {cur} LCNTR {lc}')


def command(u, op, a, b, timeout=1.0):
    tag = int(time.time() * 1000) & 0x3FFFFFFF
    w = [tag, op, a & M32, b & M32, tag ^ op ^ (a & M32) ^ (b & M32) ^ CMD_KEY]
    for f in TX:
        for k in (4, 3, 2, 1, 0):             # the tag last
            u.poke(f + 4 * (CMD_RQ + k), hs(w[k]))
    end = time.time() + timeout
    while time.time() < end:
        for f in RX:
            t, o, r = words(u, f + 4 * CMD_ACK, 3)
            if t == tag:
                return r
    return None


SYS = ('MODE1', 'ASTATX', 'MODE2', 'IMASK', 'IRPTL', 'STKYX', 'LADDR', 'CURLCNTR', 'LCNTR')


def regs(u):
    """Op 3, then the dump read back: the lines to print and the raw words."""
    addr = command(u, 3, 0, 0)
    if addr is None:
        return ['no acknowledgement'], []
    w = ur.Reader(u=u).read(addr, 121)
    out = [f'dump at {addr:#x}, heartbeat {w[0]}']
    for g, b in (('R', 1), ('I', 17), ('M', 33), ('L', 49), ('B', 65)):
        for h in (0, 8):
            out.append('  '.join(f'{g}{k:<2} {w[b + k]:08x}' for k in range(h, h + 8)))
    out.append('  '.join(f'{n} {w[81 + k]:#x}' for k, n in enumerate(SYS)))
    depth = w[90]
    stack = w[91:91 + min(depth, 30)]
    out.append(f'PC stack depth {depth} (the top 3 belong to the dump code): interrupted PC {stack[3] if depth > 3 else 0:#08x}; '
               f'then {" ".join(f"{x:#08x}" for x in stack[4:])}')
    return out, w


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    u = mw.Usb()
    try:
        if a[0] == 'snap':
            for _ in range(int(a[1]) if len(a) > 1 else 1):
                print(snap(u))
                time.sleep(0.3)
        elif a[0] == 'write' and len(a) == 3:
            r = command(u, 1, int(a[1], 16), int(a[2], 0))
            print('no acknowledgement' if r is None else f'written (result {r})')
        elif a[0] == 'endloop' and len(a) == 3:
            r = command(u, 2, int(a[1], 16), int(a[2], 16))
            print('no acknowledgement' if r is None else ('loop ended' if r == 1 else 'PC not in range: nothing done'))
        elif a[0] == 'time' and len(a) >= 2:
            v = int(a[2], 0) if len(a) > 2 else 0
            res = [command(u, 4, int(a[1], 16), v) for _ in range(int(a[3]) if len(a) > 3 else 5)]
            print(f"{a[1]} {'writes' if v else 'reads'}: cycles for 16: {res}")
        elif a[0] == 'stride' and len(a) >= 3:
            res = [command(u, 5, int(a[1], 16), int(a[2], 0)) for _ in range(int(a[3]) if len(a) > 3 else 5)]
            print(f"{a[1]} stride {a[2]}: cycles for 16 reads: {res}")
        elif a[0] == 'regs':
            out, w = regs(u)
            print('\n'.join(out))
            if '-o' in a and w:
                open(a[a.index('-o') + 1], 'wb').write(struct.pack(f'<{len(w)}I', *w))
        else:
            sys.exit(__doc__)
    finally:
        u.close()


if __name__ == '__main__':
    main()
