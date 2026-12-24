"""i2sirq_count.py - count the USB core's I2S interrupts and the receive-FIFO level each one finds (live, RAM only).

    python tools/i2sirq_count.py install     # stub into dead assert strings, I2S vector -> stub
    python tools/i2sirq_count.py read        # total and histogram of FIFO level at entry (0..8)
    python tools/i2sirq_count.py remove      # vector back to the stock handler

The stub sits on the USB core's dead appAudio.c file-name string (0x20005500..0x20005532; it only feeds the empty
assert routine; the hex-digit table and the stack's jump table follow it). Counters at 0x200067d0, after the
usbaudio_patch descriptor:
word 0 = interrupts, words 1..9 = FIFO level 0..8 at entry. A level of 8 at entry means the FIFO had filled:
any word arriving then is lost. A power cycle restores stock.
"""
import struct
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw  # noqa: E402
from thumb1 import Asm  # noqa: E402

STUB = 0x20005500
CNT = 0x200067D0                 # after the UsbAudio descriptor (0x20006680, 333 B), below the zeroed data (0x20006800)
VEC = 0x200000B0                 # M0 vector 44: I2S0/I2S1
STOCK = 0x20004561
I2S_STATE = 0x400A2010


def stub():
    a = Asm(STUB)
    a.ldr_lit(0, 'state')
    a.ldr(1, 0, 0)
    a.lsls_i(1, 1, 19)           # rx level (bits 12..8) -> 31..27
    a.lsrs_i(1, 1, 27)
    a.cmp_i(1, 8)
    a.bcc('ls', 'ok')
    a.movs_i(1, 8)
    a.label('ok')
    a.lsls_i(1, 1, 2)
    a.ldr_lit(0, 'cnt')
    a.adds_r(1, 0, 1)
    a.ldr(2, 1, 4)
    a.adds_i(2, 1)
    a.str(2, 1, 4)
    a.ldr(2, 0, 0)
    a.adds_i(2, 1)
    a.str(2, 0, 0)
    a.ldr_lit(0, 'stock')
    a.bx(0)
    a.align4()
    a.word('state', I2S_STATE)
    a.word('cnt', CNT)
    a.word('stock', STOCK)
    code = a.bytes()
    assert STUB + len(code) <= 0x20005532 and len(code) % 4 == 0     # inside the dead appAudio.c string
    return code


def words(u, addr, n):
    return struct.unpack(f'<{n}I', u.peek_once(addr, 4 * n))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'read'
    u = mw.Usb()
    try:
        if cmd == 'install':
            assert words(u, VEC, 1)[0] in (STOCK, STUB | 1), 'unexpected I2S vector'
            assert u.peek_once(STUB, 4) == b'./li' or u.peek_once(STUB, len(stub())) == stub(), 'stub area is not the appAudio.c string'
            # counter area: never written since power-up (random RAM contents), below the zeroed data
            code = stub()
            for k in range(0, len(code), 4):
                u.poke(STUB + k, struct.unpack_from('<I', code, k)[0])
            assert u.peek_once(STUB, len(code)) == code
            for k in range(10):
                u.poke(CNT + 4 * k, 0)
            u.poke(VEC, STUB | 1)
            print('installed; vector', hex(words(u, VEC, 1)[0]))
        elif cmd == 'remove':
            u.poke(VEC, STOCK)
            print('vector', hex(words(u, VEC, 1)[0]))
        elif cmd == 'zero':
            for k in range(10):
                u.poke(CNT + 4 * k, 0)
        else:
            w = words(u, CNT, 10)
            tot = w[0]
            print('interrupts', tot, 'level at entry 0..8:', list(w[1:]))
    finally:
        u.close()


if __name__ == '__main__':
    main()
