"""uareset_count.py - count which path resets the USB core's audio stream (live, RAM only).

    python tools/uareset_count.py install    # while NOT streaming
    python tools/uareset_count.py read
    python tools/uareset_count.py remove     # while NOT streaming

Both reset paths end in the USB core's stream reset 0x200007ec (bl 0x20004f00), called from five sites:
0x200012f2, 0x200019fa, 0x20001b44, 0x20002d24 (I2S error callback: TX FIFO above 7 words) and 0x2000307a
(IN endpoint rate matcher). Hooks:
  A: the I2S driver's error-callback pointer (0x20009b20) -> stub on the dead appUSB.c string; counts, then the
     stock callback 0x20002d11.
  B: the bl at 0x200007ee -> stub on the dead appAudio.c string; counts, logs the caller's return address
     (per site), then 0x20004f00.
0x200007ec is the core's general event post, so B counts per call site: (lr >> 5) & 7 separates the
error-callback, rate-matcher and 0x20001b44 sites (0x200012f2 and 0x200019fa share a counter).
Counters at 0x200067d0 (free RAM after the usbaudio_patch descriptor): [0] error callbacks, [1] event posts,
[4..11] per-site counts. A power cycle restores stock.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw  # noqa: E402
from thumb1 import Asm  # noqa: E402

CNT = 0x200067D0
STUB_A, ROOM_A = 0x20005548, 0x2000555C
STUB_B, ROOM_B = 0x20005500, 0x20005532
ERR_PTR, ERR_STOCK = 0x20009B20, 0x20002D11
BL_AT, RESET_TGT = 0x200007EC, 0x20004F01        # the word holding push {r4,lr} + the first half of the bl
STOCK_RESET = bytes.fromhex('10b504f087fb10bd')
SITES = {0x200012F7: '0x200012f2', 0x200019FF: '0x200019fa', 0x20001B49: '0x20001b44',
         0x20002D29: 'I2S error cb', 0x2000307F: 'rate matcher'}


def stub_a():
    a = Asm(STUB_A)
    a.ldr_lit(1, 'cnt')
    a.mov_from_lr(2)
    a.str(2, 1, 16)               # last caller of the error callback (ring slot 0 is unused by B's sites)
    a.ldr_lit(3, 'stock')
    a.bx(3)
    a.align4()
    a.word('cnt', CNT)
    a.word('stock', ERR_STOCK)
    c = a.bytes()
    assert STUB_A + len(c) <= ROOM_A
    return c


def stub_b():
    a = Asm(STUB_B)
    a.ldr_lit(1, 'cnt')
    a.ldr(2, 1, 4)
    a.adds_i(2, 1)
    a.str(2, 1, 4)
    a.ldr_sp(2, 4)                # caller's lr, pushed by 0x200007ec
    a.lsls_i(3, 2, 24)
    a.lsrs_i(3, 3, 29)            # (lr >> 5) & 7: one counter per call site
    a.lsls_i(3, 3, 2)
    a.adds_r(3, 1, 3)
    a.ldr(2, 3, 16)
    a.adds_i(2, 1)
    a.str(2, 3, 16)
    a.ldr_lit(3, 'tgt')
    a.bx(3)
    a.align4()
    a.word('cnt', CNT)
    a.word('tgt', RESET_TGT)
    c = a.bytes()
    assert STUB_B + len(c) <= ROOM_B
    return c


def hooked_reset():
    a = Asm(BL_AT)
    a.push(4, 'lr')
    a.bl(STUB_B)
    a.pop(4, 'pc')
    a.data(b'\x00\x00')
    c = a.bytes()[:8]
    return c[:6] + STOCK_RESET[6:]


def words(u, addr, n):
    return struct.unpack(f'<{n}I', u.peek_once(addr, 4 * n))


def poke_bytes(u, addr, data):
    for k in range(0, len(data), 4):
        u.poke(addr + k, struct.unpack_from('<I', data, k)[0])


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'read'
    u = mw.Usb()
    try:
        if cmd == 'install':
            assert u.peek_once(STUB_A, 20) == b'./src/app/appUSB.c\x00\x00' or u.peek_once(STUB_A, 2)[1] == 0x49
            assert u.peek_once(STUB_B, 4) == b'./li' or u.peek_once(STUB_B, 2)[1] in (0x48, 0x49), \
                'appAudio.c string area holds neither the string nor one of these stubs'
            cur = u.peek_once(BL_AT, 8)
            assert cur in (STOCK_RESET, hooked_reset()), 'reset routine is not stock'
            assert words(u, ERR_PTR, 1)[0] in (ERR_STOCK, STUB_A | 1), 'error pointer is not stock'
            poke_bytes(u, STUB_A, stub_a())
            poke_bytes(u, STUB_B, stub_b())
            assert u.peek_once(STUB_A, len(stub_a())) == stub_a() and u.peek_once(STUB_B, len(stub_b())) == stub_b()
            for k in range(12):
                u.poke(CNT + 4 * k, 0)
            poke_bytes(u, BL_AT, hooked_reset())
            u.poke(ERR_PTR, STUB_A | 1)
            print('installed; reset fn', u.peek_once(BL_AT, 8).hex(), 'err ptr', hex(words(u, ERR_PTR, 1)[0]))
        elif cmd == 'remove':
            poke_bytes(u, BL_AT, STOCK_RESET)
            u.poke(ERR_PTR, ERR_STOCK)
            print('removed; reset fn', u.peek_once(BL_AT, 8).hex(), 'err ptr', hex(words(u, ERR_PTR, 1)[0]))
        elif cmd == 'zero':
            for k in range(12):
                u.poke(CNT + 4 * k, 0)
        else:
            w = words(u, CNT, 12)
            print('last error-cb caller', hex(w[4]), {0x200045E1: 'marker miss', 0x2000463F: 'TX FIFO full'}.get(w[4], '?'),
                  'event posts', w[1],
                  {name: w[4 + ((lr >> 5) & 7)] for lr, name in SITES.items()})
    finally:
        u.close()


if __name__ == '__main__':
    main()
