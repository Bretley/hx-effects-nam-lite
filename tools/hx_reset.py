"""hx_reset.py - reboot the unit over USB, as the firmware's own clean reboot does (0x1000cf44): the boot pins' pin
configuration (SCU SFSP1_1, P1_2, P2_8, P2_9) back to its reset value 0, then a core reset (RGU RESET_CTRL0 = 1). The
boot ROM reads those pins at reset; left as the app set them, the unit does not boot (blank screen). The writes go
through the memory window (tools/memwin.py), served by the USB core, so this also works while the main core or the
DSP is stuck. The ARM boot pulses the DSP's reset (GPIO7[1]) and reloads it. Close HX Edit first.

usage: hx_reset.py [--dry]     --dry: read the four pin configurations and stop
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw  # noqa: E402

BOOT_PINS = (0x40086124, 0x40086120, 0x40086088, 0x40086084)    # SFSP2_9, P2_8, P1_2, P1_1, in the firmware's order
RESET_CTRL0 = 0x40053100


def main():
    u = mw.Usb()
    cfg = [struct.unpack('<I', mw.peek(u, a, 4))[0] for a in BOOT_PINS]
    print('boot pin configuration before:', ' '.join(f'{a:#x}={v:#x}' for a, v in zip(BOOT_PINS, cfg)))
    if '--dry' in sys.argv:
        u.close()
        return
    for a in BOOT_PINS:
        u.poke(a, 0)
    time.sleep(0.01)
    try:
        u.poke(RESET_CTRL0, 1)
    except Exception as ex:                      # the USB core goes down with the reset
        print('reset sent (no answer, as expected):', type(ex).__name__)
    else:
        print('reset sent')
    try:
        u.close()
    except Exception:
        pass


if __name__ == '__main__':
    main()
