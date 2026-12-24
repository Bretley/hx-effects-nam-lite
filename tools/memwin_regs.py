"""memwin_regs.py: read ARM peripheral registers over USB, live, without flashing.

The memory window's PEEK hands the address straight to the USB send routine, which only reads RAM: peripheral
registers come back as zeros. This adds a 'PEKW' command that reads the words with the CPU into the received
packet's own buffer first, then sends them.

It works by writing a new memory-window handler into RAM over the existing POKE command and pointing the two
bulk-thread call sites at it. Nothing is flashed: a power cycle restores the stock handler.

The new handler sits on two more of the USB core's source-file-name strings (usbEcom.c at 0x2000565C and
usbMidi.c after it), which, like the ones the memory window already uses, only feed its empty assert routine.

usage: memwin_regs.py install                 write the new handler and switch to it (idempotent)
       memwin_regs.py read ADDR [N]           N words (default 1, at most 64) read by the CPU, as hex
       memwin_regs.py i2s                     LPC43xx pin mux of the I2S0 pins and the I2S0 registers
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw  # noqa: E402
import memwin_patch as mp  # noqa: E402
from thumb1 import Asm, bl_bytes  # noqa: E402

MAGIC_PEKW = struct.unpack('<I', b'PEKW')[0]
NEW = 0x2000565C                     # usbEcom.c + usbMidi.c strings
NEW_ROOM = 0x200056CC - NEW          # up to the HID report descriptor after them


def stub():
    a = Asm(NEW)
    a.push(4, 5, 'lr')
    a.cmp_i(2, 12)
    a.bcc('lo', 'pass')
    a.ldr(4, 3, 0)
    a.ldr_lit(5, 'peek')
    a.cmp_r(4, 5)
    a.bcc('eq', 'do_peek')
    a.ldr_lit(5, 'poke')
    a.cmp_r(4, 5)
    a.bcc('eq', 'do_poke')
    a.ldr_lit(5, 'pekw')
    a.cmp_r(4, 5)
    a.bcc('eq', 'do_pekw')
    a.label('pass')
    a.bl(mp.M0_IPC_SEND)
    a.pop(4, 5, 'pc')
    a.label('do_peek')
    a.ldr(1, 3, 4)
    a.ldr(2, 3, 8)
    a.label('send')
    a.movs_i(0, mp.EP_IN)
    a.bl(mp.M0_USB_WRITE)
    a.movs_i(0, 0)
    a.pop(4, 5, 'pc')
    a.label('do_poke')
    a.ldr(1, 3, 4)
    a.ldr(2, 3, 8)
    a.str(2, 1, 0)
    a.movs_r(1, 3)
    a.movs_i(2, 4)
    a.b('send')
    a.label('do_pekw')                   # r1 = address, r2 = bytes (a multiple of 4, 4..256), copied into the buffer
    a.ldr(1, 3, 4)
    a.ldr(2, 3, 8)
    a.movs_r(4, 3)
    a.lsrs_i(5, 2, 2)
    a.label('copy')
    a.ldr(0, 1, 0)
    a.str(0, 4, 0)
    a.adds_i(1, 4)
    a.adds_i(4, 4)
    a.subs_i(5, 1)
    a.bcc('ne', 'copy')
    a.movs_r(1, 3)
    a.b('send')
    a.align4()
    a.word('peek', mp.MAGIC_PEEK)
    a.word('poke', mp.MAGIC_POKE)
    a.word('pekw', MAGIC_PEKW)
    code = a.bytes()
    assert len(code) <= NEW_ROOM, len(code)
    return code


def install(u):
    code = stub()
    code += bytes(-len(code) % 4)
    sites = [u.peek_once(s, 4) for s in mp.M0_CALL_SITES]
    if all(b == bl_bytes(s, NEW) for b, s in zip(sites, mp.M0_CALL_SITES)) and u.peek_once(NEW, len(code)) == code:
        return 'already installed'
    assert all(b == bl_bytes(s, mp.M0_STUB) for b, s in zip(sites, mp.M0_CALL_SITES)), 'call sites are not the memory window'
    assert u.peek_once(NEW, 8) == b'../../li', 'not the expected strings'
    for k in range(0, len(code), 4):
        u.poke(NEW + k, struct.unpack_from('<I', code, k)[0])
    assert u.peek_once(NEW, len(code)) == code, 'handler did not read back'
    # Our 12-byte commands arrive through the short-packet site (0x200036C8), which is word-aligned: switch it in
    # one poke first. The full-packet site (0x200036AE) straddles two words and so takes two pokes; between them
    # only short packets (ours) come in, and those no longer pass through it.
    for s in sorted(mp.M0_CALL_SITES, key=lambda x: x % 4):
        lo = s & ~3
        old = bytearray(u.peek_once(lo, 8))
        old[s - lo:s - lo + 4] = bl_bytes(s, NEW)
        for k in range(0, 8, 4):
            u.poke(lo + k, struct.unpack_from('<I', old, k)[0])
    return 'installed'


def read(u, addr, n=1):
    assert addr % 4 == 0 and 1 <= n <= 64
    u.dev.write(mw.EP_OUT, struct.pack('<4sII', b'PEKW', addr, 4 * n), timeout=2000)
    b = u._answer(4 * n)
    return list(struct.unpack(f'<{n}I', b[:4 * n]))


def main():
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    u = mw.Usb()
    try:
        if a[0] == 'install':
            print(install(u))
        elif a[0] == 'read':
            print(' '.join(f'{v:08x}' for v in read(u, int(a[1], 16), int(a[2]) if len(a) > 2 else 1)))
        elif a[0] == 'i2s':
            print(install(u))
            scu = lambda p, n: read(u, 0x40086000 + 0x80 * p + 4 * n)[0]
            pins = {'P3_0': (3, 0), 'P3_1': (3, 1), 'P3_2': (3, 2), 'P6_0': (6, 0), 'P6_1': (6, 1), 'P6_2': (6, 2)}
            print('pin mux (function = low 3 bits):', ' '.join(f'{k}={scu(*v):#x}' for k, v in pins.items()))
            # Only registers the firmware itself reads. A 14-word read from 0x400A2000 (which includes the write-only
            # TXFIFO at +8) hung the USB core once and needed a power cycle; clocks were fine (CCU1 0x40051218 = 1,
            # BASE_APB1_CLK on PLL1), so the write-only FIFO is the likely cause. Never read +8 or +0xC here.
            for k, off in (('DAO', 0x00), ('DAI', 0x04), ('STATE', 0x10)):
                v = read(u, 0x400A2000 + off)[0]
                print(f'I2S0 {k} = {v:#x}' + (f'  (stop {v >> 3 & 1}, reset {v >> 4 & 1}, mute {v >> 15 & 1})' if off < 8 else
                                               f'  (rx fifo {v >> 8 & 0x1F}, tx fifo {v >> 16 & 0x1F})'))
    finally:
        u.close()


if __name__ == '__main__':
    main()
