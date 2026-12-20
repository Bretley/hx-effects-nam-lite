"""Bank switches as stomp switches (study, docs/bankswitch-findings.md): runs the stock preset view's switch listener
(pstv-sw 0x2807fde0, fsPresetView.c) in unicorn on the stock 3.80 Entry 0, read-only, to check what FS1 and FS4 do.

Every call the listener makes out of a small allow-list is stubbed (returns 0) and logged with r0/r1, so a case shows
which routine a press, hold or release reaches. The globals getter 0x280e98b8 is stubbed to answer from GLOBALS
(type 2 = a list setting, then its value). RAM starts at zero apart from the preset view's state bytes a case sets.

    .venv/bin/python re/bankswitch_study.py        # prints each case and ALL OK / PROBLEMS
"""
import struct
import sys

from fw import effects as e
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

PSTV_SW = 0x2807FDE0        # pstv-sw handler (event, state)
PSTV = 0x2812F5E0           # preset view state
GET_GLOBAL = 0x280E98B8     # (id, out): out[0] type, out[4] value
FS1, FS4, MODE, TAP = 18, 22, 21, 25
PRESS, RELEASE, HOLD = 1, 2, 5
# routines worth naming in the log
NAMES = {0x280A18B4: 'updown', 0x280A1CCC: 'toggle_layout', 0x280A1810: 'select_snapshot',
         0x280A19FC: 'select_preset', 0x2807F988: 'redraw', 0x280A65D8: 'goto_view', 0x280E98D4: 'set_global',
         0x280A1004: 'stomp_toggle'}
STACK, EV, END = 0x20100000, 0x20200000, 0x20300000


class Sim:
    def __init__(self, layout, updown=0, swap=0, snap_latch=1):
        """layout: preset view +0x7e (0 presets, 1 snapshots); updown: global 0x14 (0 Banks, 1 Preset, 2 Snapshot);
        swap: global 0x75 (which of FS1/FS4 is up)."""
        self.globals = {0x14: updown, 0x75: swap, 0x43: snap_latch, 0x12: 1, 0x11: 0, 0x13: 1}
        mu = self.mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for off, n, base in e.segs:
            lo, hi = base & ~0xFFF, (base + n + 0xFFF) & ~0xFFF
            if base < 0x28000000:                              # internal RAM segments: map whole 64 KiB blocks
                lo, hi = base & ~0xFFFF, (base + n + 0xFFFF) & ~0xFFFF
            try:
                mu.mem_map(lo, hi - lo)
            except Exception:
                pass                                           # already mapped by a neighbour
            mu.mem_write(base, e.b[off:off + n])
        mu.mem_map(0x28120000, 0x20000)                        # the app's RAM (view states and globals)
        for a in (STACK - 0x10000, EV, END):
            mu.mem_map(a, 0x10000)
        mu.mem_write(END, struct.pack('<H', 0xE7FE))
        self.calls = []
        mu.hook_add(UC_HOOK_CODE, self._code, begin=0x28000000, end=0x28115670)
        self.b(PSTV + 0x7E, layout)
        self.b(PSTV + 0x58, 1)

    def b(self, off, v=None):
        if v is not None:
            self.mu.mem_write(off, bytes([v]))
        return self.mu.mem_read(off, 1)[0]

    def _code(self, uc, addr, size, _):
        if addr == PSTV_SW or not (addr in NAMES or addr == GET_GLOBAL or self._is_entry(addr)):
            return
        r0, r1 = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        if addr == GET_GLOBAL:
            uc.mem_write(r1, struct.pack('<BxxxI', 2, self.globals.get(r0, 0)))
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            self.calls.append((NAMES.get(addr, hex(addr)), r0, r1 - (1 << 32) if r1 >= 1 << 31 else r1))
            if addr == 0x280A18B4 and self.globals[0x14] == 0:
                self.b(PSTV + 0x7E, 0)                         # as the real one does for Banks (0x280a18e0)
            uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    entries = None

    def _is_entry(self, addr):
        if Sim.entries is None:                                # every bl target the listener can reach directly
            Sim.entries = set()
            for i in e.dis(0x2807F988, 0x2807FDE0 - 0x2807F988) + e.dis(PSTV_SW, 0x280805E4 - PSTV_SW):
                if i.mnemonic in ('bl', 'b.w') and i.op_str.startswith('#'):
                    t = int(i.op_str[1:], 0)
                    if not (0x2807F988 <= t < 0x280805E4) or t == 0x2807F988:
                        Sim.entries.add(t)
        return addr in Sim.entries

    def ev(self, cid, typ):
        self.calls.clear()
        mu = self.mu
        mu.mem_write(EV, struct.pack('<BBxxI', 1, cid, typ))
        mu.reg_write(UC_ARM_REG_SP, STACK)
        mu.reg_write(UC_ARM_REG_R0, EV)
        mu.reg_write(UC_ARM_REG_R1, PSTV)
        mu.reg_write(UC_ARM_REG_LR, END | 1)
        mu.emu_start(PSTV_SW | 1, END, count=5000)
        return [c for c in self.calls if c[0] != 'redraw' or True]


def names(calls):
    return [c[0] + ('' if c[0] in ('redraw', 'toggle_layout') else f'({c[2]})') for c in calls]


def main():
    out = []

    def case(ok, msg):
        out.append(ok)
        print(('  ok   ' if ok else '  FAIL ') + msg)

    # Snapshot layout (+0x7e = 1), Up/Down Switches = Banks
    s = Sim(layout=1)
    p, r = s.ev(FS1, PRESS), s.ev(FS1, RELEASE)
    case(names(p) == [] and names(r) == ['updown(1)'] and s.b(PSTV + 0x90) == 0,
         f'snapshot layout: FS1 does nothing on press and banks up on release {names(p)} {names(r)}')
    s = Sim(layout=1)
    p, r = s.ev(FS4, PRESS), s.ev(FS4, RELEASE)
    case(names(p) == [] and names(r) == ['updown(-1)'], f'snapshot layout: FS4 banks down on release {names(r)}')
    s = Sim(layout=1)
    s.ev(FS1, PRESS)
    h, r = s.ev(FS1, HOLD), s.ev(FS1, RELEASE)
    case(names(h) == ['updown(1)'] and names(r) == [], f'snapshot layout: FS1 held banks up at the hold, nothing on '
                                                       f'release {names(h)} {names(r)}')
    s = Sim(layout=1)
    seq = [s.ev(FS1, PRESS), s.ev(FS4, PRESS), s.ev(FS1, RELEASE), s.ev(FS4, RELEASE)]
    case([names(x) for x in seq] == [[], [], ['toggle_layout'], []],
         f'FS1 + FS4 tapped together: switches the preset/snapshot layout {[names(x) for x in seq]}')
    s = Sim(layout=1)
    seq = [s.ev(FS1, PRESS), s.ev(FS4, PRESS), s.ev(FS1, HOLD)]
    case(any(c[0] == 'set_global' and c[2] == 0x14 for c in seq[2]),
         f'FS1 held with FS4 down: changes global 0x14 (Up/Down Switches) {names(seq[2])}')
    s = Sim(layout=1)
    s.ev(FS4, PRESS)
    h, r = s.ev(FS4, HOLD), s.ev(FS4, RELEASE)
    case(names(h) == ['updown(-1)'] and names(r) == [], f'snapshot layout: FS4 held banks down at the hold {names(h)} {names(r)}')
    for ud in (1, 2):
        s = Sim(layout=1, updown=ud)
        s.ev(FS1, PRESS)
        h = s.ev(FS1, HOLD)
        case(names(h) == [], f'Up/Down = {"Preset" if ud == 1 else "Snapshot"}: holding FS1 does nothing {names(h)}')
    s = Sim(layout=1, swap=1)
    s.ev(FS1, PRESS)
    c = names(s.ev(FS1, RELEASE))
    case(c == ['updown(-1)'], f'global 0x75 set: FS1 goes the other way (the up/down swap) {c}')
    for k, cid in enumerate((23, 24, 19, 20)):
        s = Sim(layout=1)
        c = s.ev(cid, PRESS)
        case(names(c) == [f'select_snapshot({k})'], f'snapshot layout: id {cid} picks snapshot {k + 1} on press {names(c)}')
    for k, cid in enumerate((23, 24, 19, 20)):
        s = Sim(layout=0)
        c = s.ev(cid, PRESS)
        case(names(c) == [f'select_preset({k})'], f'preset layout: id {cid} picks preset {"ABCD"[k]} on press {names(c)}')
    s = Sim(layout=1, updown=2)
    s.ev(FS1, PRESS)
    c = names(s.ev(FS1, RELEASE))
    case(c == ['updown(1)'], f'Up/Down = Snapshot: FS1 still goes through updown (next snapshot) {c}')
    print('ALL OK' if all(out) else 'PROBLEMS')
    sys.exit(0 if all(out) else 1)


if __name__ == '__main__':
    main()
