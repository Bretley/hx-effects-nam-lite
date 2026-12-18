"""hb_watch.py [SECONDS] [EVERY]: the DSP heartbeat (hostprobe_hb.asm) from the ARM's RX frames, via memwin.
Prints counter, interrupted PC, Probe calls per sample, from both RX frames (they alternate)."""
import os, struct, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memwin as mw
hs = lambda w: ((w << 16) | (w >> 16)) & 0xFFFFFFFF
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 3
every = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
u = mw.Usb()
t0 = time.time()
while time.time() - t0 < secs:
    row = []
    for b in (0x10088058, 0x10088458):
        c, pc, polls = (hs(x) for x in struct.unpack('<3I', mw.peek(u, b + 4 * 252, 12)))
        seq = hs(struct.unpack('<I', mw.peek(u, b + 4, 4))[0])
        row.append(f'cnt {c:8d} pc {pc:#09x} polls {polls:8d} seq {seq:08x}')
    print(f'{time.time() - t0:5.1f}s  ' + ' | '.join(row))
    time.sleep(every)
u.close()
