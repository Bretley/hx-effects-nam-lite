"""usbaudio_patch.py - turn on USB audio in the HX Effects USB core (Cortex-M0), the way the HX Stomp has it.

    python tools/usbaudio_patch.py BASE.hxf        ->  build/BASE_UsbAudio.hxf

The Effects USB core is the Stomp's with the audio functions left out of the USB descriptor; the audio code
itself still runs (usbAudio init 0x20003228 registers the streaming endpoints 0x83/0x03, the UAC2 class-request
handler 0x20003088 and the I2S0 driver). See docs/dsp-to-arm-findings.md. This patch:

1. A new high-speed configuration descriptor, in the free gap between the USB core's image and its zeroed data
   (0x20006680; the zeroing starts at 0x20006800), added as its own Entry 0 segment:
       IF0 vendor bulk (HX Edit) as stock
       IAD 1-4, IF1 UAC2 audio control, IF2 streaming OUT (iso 0x03), IF3 streaming IN (iso 0x83): the Stomp's
       bytes (8 channels each way, 48 kHz, 24 bit in 4-byte slots), but the OUT endpoint adaptive (see below)
       IF4 MIDI (bulk 0x02/0x82): the Stomp's bytes, checked against the Effects' MIDI
       IF5 HID, interrupt IN 0x84: the Effects' HID bytes, renumbered
   The literal the USB stack init loads (0x20000b60, the stock descriptor 0x20005274) points at it.
2. HID back on endpoint 0x84 (movs r1,#0x83 at 0x20003f6a, 0x20004040, 0x200040be): on the Effects the HID
   endpoint 0x83 overwrites the audio IN endpoint's handler.
3. HID class requests answer interface 5 instead of 3 (cmp r3,#3 at 0x20003f64, 0x20003fb6, 0x20003ff0), as on
   the Stomp (cmp r3,#5 at the same places of 0x20004836).

Nothing is sent to the DSP link yet: the PC sees an 8-in/8-out audio device that records silence until the DSP
writes SPORT5A. Recovery from a bad image: update mode, flash the previous image.
"""
import hashlib
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import l6ia  # noqa: E402
import patch_amp as pa  # noqa: E402
from amps_group import add_segment  # noqa: E402

STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
STOMP = os.path.join(ROOT, 'firmware', 'HX_Stomp_v3.80.0_0x103966115.hxf')
SUFFIX = '_UsbAudio'

DESC_VA = 0x20006680               # free: USB core image ends 0x2000667c, its zeroing starts at 0x20006800
DESC_ROOM = 0x20006800 - DESC_VA
# The audio class handler starts streaming on SET_INTERFACE and stops it when the IN interface (IF3) goes to
# alternate 0, playback included; Windows idles the microphone on its own, which killed playback. Starting when
# already running does nothing, so an endpoint the USB stack disabled at alternate 0 stayed unarmed. At HANDLER (the
# interface in r2, the alternate in r3, the usbAudio context in r1) the handler now calls ALT_STUB, which keeps each
# interface's alternate, stops the stream and starts it again if either interface is open.
HANDLER, HANDLER_STOCK = 0x20003648, bytes.fromhex('022a09d0032c01d0')    # cmp r2,#2; beq; cmp r4,#3; beq
START_FN, STOP_FN = 0x20003330, 0x200035a8      # usbAudio start / stop (context in r0)
ALT_STUB = 0x200067d0                           # after the descriptor, below the zeroing
CFG_LIT = 0x20000b60               # literal: high-speed configuration descriptor passed to the stack init
CFG_STOCK = 0x20005274
STOMP_CFG = 0x20006048             # the Stomp's high-speed configuration descriptor (304 bytes)
HID_EP_SITES = (0x20003f6a, 0x20004040, 0x200040be)     # movs r1, #0x83
HID_IF_SITES = (0x20003f64, 0x20003fb6, 0x20003ff0)     # cmp r3, #3
CH_MASK = 0x3                      # channels 1, 2 = front left, right; 3..8 unpositioned. With mask 0 Windows'
#                                    shared-mode mix (what Discord and most apps get) drops every channel: silence.
START_SITE = 0x20003656            # audio class handler 0x20003634: SET_INTERFACE on interface 3 (recording),
START_STOCK = b'\xfb\xd1'          # alternate != 0: `bne return` -> `bne start` (0x20003664), so opening the mic
START_NEW = b'\x05\xd1'            # starts the stream too, not only interface 2 (playback) alternate 1


def descriptors(data, off):
    """[(type, bytes)] of a configuration descriptor at file offset off."""
    total = struct.unpack_from('<H', data, off + 2)[0]
    d, k, out = data[off:off + total], 0, []
    while k < len(d):
        assert d[k] >= 2 and k + d[k] <= len(d), f'bad descriptor length {d[k]} at {k} of {total}'
        out.append((d[k + 1], bytearray(d[k:k + d[k]])))
        k += d[k]
    assert k == total
    return out


def interfaces(ds):
    """{interface number: [descriptors from its first interface descriptor up to the next interface]}"""
    out, cur = {}, None
    for t, b in ds:
        if t == 4:
            cur = b[2]
            out.setdefault(cur, [])
        elif t == 0x0B:
            cur = None
        if cur is not None:
            out[cur].append((t, b))
    return out


def ac_block():
    """UAC2 audio control descriptors with a topology Windows' own driver accepts. The Stomp's has one path, input
    terminal 0x20 (type microphone) -> output terminal 0x40 (type speaker), with the host OUT stream linked to 0x20
    and the IN stream to 0x40: Windows rejects that (event 35). Here, same clock (0x10) and the same two linked
    terminal IDs, each typed USB streaming, plus the physical ends:
        IT 0x20 USB streaming (host OUT stream) -> OT 0x21 speaker
        IT 0x30 microphone                      -> OT 0x40 USB streaming (host IN stream)
    No controls on any terminal, so the host sends requests only to the clock, which the firmware answers
    (handler 0x20003088: entity 0x10, sampling frequency). Its frequency control is declared readable."""
    clock = bytes([8, 0x24, 0x0A, 0x10, 0x01, 0x01, 0x00, 0x00])        # internal fixed, frequency read-only

    def it(tid, ttype):
        return (bytes([17, 0x24, 0x02, tid]) + struct.pack('<H', ttype) + bytes([0, 0x10, 8]) + struct.pack('<I', CH_MASK)
                + bytes([0, 0, 0, 0]))

    def ot(tid, ttype, src):
        return bytes([12, 0x24, 0x03, tid]) + struct.pack('<H', ttype) + bytes([0, src, 0x10, 0, 0, 0])
    assert len(it(0, 0)) == 17 and len(ot(0, 0, 0)) == 12
    units = clock + it(0x20, 0x0101) + ot(0x21, 0x0301, 0x20) + it(0x30, 0x0201) + ot(0x40, 0x0101, 0x30)
    hdr = bytes([9, 0x24, 0x01, 0x00, 0x02, 0x0A]) + struct.pack('<H', 9 + len(units)) + b'\x00'
    return hdr + units


def new_config(e0, segs):
    eo = pa._e0_vaddr_to_foff(segs, CFG_STOCK, 9)
    eff = descriptors(e0, eo)
    sarc, _ = pa.load_l6ia_from_any(STOMP)
    s0 = pa.get_entry_swapped(sarc, 0)
    ss = pa._parse_e0_segments_any(bytearray(s0))
    sto = descriptors(s0, pa._e0_vaddr_to_foff(ss, STOMP_CFG, 9))
    ei, si = interfaces(eff), interfaces(sto)
    assert [b for _, b in ei[0]] == [b for _, b in si[0]], 'vendor interface differs'
    # MIDI: the Stomp's IF4 must equal the Effects' IF2 apart from the interface number
    em = [bytearray(b) for _, b in ei[2]]
    em[0][2] = 4
    assert em == [b for _, b in si[4]], 'MIDI interface differs'
    hid = [bytearray(b) for _, b in ei[3]]
    hid[0][2] = 5
    for b in hid:
        if b[1] == 5:
            assert b[2] == 0x83
            b[2] = 0x84
    assert hid[1] == si[5][1][1], 'HID class descriptor differs'
    # Stomp layout up to the HID interface, then the Effects' HID
    body = bytearray()
    in_ac = False
    for t, b in sto[1:]:
        if t == 4 and b[2] == 5:
            break
        if t == 4:
            in_ac = b[2] == 1
        if in_ac and t == 0x24:
            if b[2] == 0x01:           # AC header: replaced together with the units below
                body += ac_block()
            continue
        if not in_ac and t == 0x24 and b[0] == 16 and b[2] == 0x01:     # AS general: bNrChannels, bmChannelConfig
            assert b[10] == 8
            b = bytearray(b)
            struct.pack_into('<I', b, 11, CH_MASK)
        body += b
    body += b''.join(hid)
    # Windows' own UAC2 driver refuses an asynchronous OUT endpoint without an explicit feedback endpoint (event
    # 37, Code 10); the Stomp's needs Line 6's driver. Declare the OUT endpoint adaptive (0x09) instead.
    k = body.find(bytes([7, 5, 0x03, 0x05]))
    assert k >= 0 and body.count(bytes([7, 5, 0x03, 0x05])) == 1
    body[k + 3] = 0x09
    hdr = bytearray(sto[0][1])
    struct.pack_into('<H', hdr, 2, 9 + len(body))
    cfg = bytes(hdr + body)
    assert cfg[4] == 6 and len(cfg) <= DESC_ROOM, len(cfg)
    return cfg


def bl(at, to):
    """Thumb BL at address at to address to."""
    off = to - (at + 4)
    assert -(1 << 24) <= off < (1 << 24) and not off & 1
    sgn = 1 if off < 0 else 0
    imm = off >> 1 & 0x3FFFFF
    imm10, imm11 = imm >> 11 & 0x3FF, imm & 0x7FF
    u = (off >> 1) & 0xFFFFFF
    i1, i2 = u >> 22 & 1, u >> 21 & 1
    j1, j2 = (~(i1 ^ sgn)) & 1, (~(i2 ^ sgn)) & 1
    return struct.pack('<HH', 0xF000 | sgn << 10 | imm10, 0xD000 | j1 << 13 | j2 << 11 | imm11)


def handler_redirect():
    """At HANDLER: bl ALT_STUB; b +0 (to the handler's own `movs r0,#1; pop {r4,pc}`); nop"""
    return bl(HANDLER, ALT_STUB) + struct.pack('<HH', 0xE000, 0xBF00)


def alt_stub():
    """Thumb (ARMv6-M), at ALT_STUB; r1 = context, r2 = interface, r3 = alternate:
         push {r4,r5,lr}; movs r4,r1; adr r5,state
         subs r2,#2; cmp r2,#1; bhi ret            @ only IF2 (OUT) and IF3 (IN)
         strb r3,[r5,r2]                           @ that interface's alternate
         movs r0,r4; bl STOP_FN                    @ stop (re-arms both endpoints on the start below)
         ldrh r2,[r5,#0]; cmp r2,#0; beq ret
         movs r0,r4; bl START_FN
       ret: pop {r4,r5,pc}
       state: .byte alt(IF2), alt(IF3)"""
    a = ALT_STUB
    h = lambda *v: struct.pack('<%dH' % len(v), *v)
    c = bytearray(h(0xB530, 0x000C, 0xA500, 0x3A02, 0x2A01, 0xD800, 0x54AB, 0x0020))   # 0..15
    c += bl(a + 16, STOP_FN)                                                         # 16
    c += h(0x882A, 0x2A00, 0xD000, 0x0020)                                           # 20..27
    c += bl(a + 28, START_FN)                                                        # 28
    ret = len(c); c += h(0xBD30)                                                     # 32
    c += b'\x00' * (-len(c) & 3)
    state = len(c); c += b'\x00' * 4
    put = lambda o, v: struct.pack_into('<H', c, o, v)
    put(4, 0xA500 | (state - ((4 + 4) & ~3)) // 4)
    put(10, 0xD800 | ((ret - (10 + 4)) // 2 & 0xFF))
    put(24, 0xD000 | ((ret - (24 + 4)) // 2 & 0xFF))
    return bytes(c)


def patch_e0(e0):
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments_any(e0)

    def fo(va, n):
        return pa._e0_vaddr_to_foff(segs, va, n)
    assert struct.unpack_from('<I', e0, fo(CFG_LIT, 4))[0] == CFG_STOCK, 'not the stock descriptor literal'
    for a in HID_EP_SITES:
        assert bytes(e0[fo(a, 2):fo(a, 2) + 2]) == b'\x83\x21', f'{a:#x}: not movs r1,#0x83'
    for a in HID_IF_SITES:
        assert bytes(e0[fo(a, 2):fo(a, 2) + 2]) == b'\x03\x2b', f'{a:#x}: not cmp r3,#3'
    assert bytes(e0[fo(START_SITE, 2):fo(START_SITE, 2) + 2]) == START_STOCK, 'audio class handler differs'
    m0 = [s for s in segs if s[3] == 0x20000000][0]
    assert m0[3] + m0[2] <= DESC_VA
    cfg = new_config(e0, segs)
    struct.pack_into('<I', e0, fo(CFG_LIT, 4), DESC_VA)
    for a in HID_EP_SITES:
        e0[fo(a, 2)] = 0x84
    for a in HID_IF_SITES:
        e0[fo(a, 2)] = 0x05
    e0[fo(START_SITE, 2):fo(START_SITE, 2) + 2] = START_NEW
    assert len(cfg) <= ALT_STUB - DESC_VA, len(cfg)
    assert bytes(e0[fo(HANDLER, 8):fo(HANDLER, 8) + 8]) == HANDLER_STOCK, 'audio class handler differs'
    e0[fo(HANDLER, 8):fo(HANDLER, 8) + 8] = handler_redirect()
    data = cfg + b'\x00' * (ALT_STUB - DESC_VA - len(cfg)) + alt_stub()
    assert DESC_VA + len(data) <= 0x20006800
    return add_segment(bytes(l6ia.fix_internal_crcs(bytes(e0))), DESC_VA, data), cfg


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    base = os.path.abspath(sys.argv[1])
    arc, _ = pa.load_l6ia_from_any(base)
    assert pa.select_device(arc) is pa.EFFECTS_DSP, 'not an HX Effects image'
    e0n, cfg = patch_e0(bytes(pa.get_entry_swapped(arc, 0)))
    out_arc, _, _ = l6ia.rebuild_archive(arc, {0: e0n})
    stem = os.path.splitext(os.path.basename(base))[0]
    image = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.l6ia')
    out = os.path.join(ROOT, 'build', f'{stem}{SUFFIX}.hxf')
    open(image, 'wb').write(out_arc)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True, text=True)
    # read back: the new image's descriptor parses and has the expected interfaces
    e0b = bytearray(pa.get_entry_swapped(pa.load_l6ia_from_any(out)[0], 0))
    sb = pa._parse_e0_segments_any(e0b)
    lit = struct.unpack_from('<I', e0b, pa._e0_vaddr_to_foff(sb, CFG_LIT, 4))[0]
    ifs = interfaces(descriptors(e0b, pa._e0_vaddr_to_foff(sb, lit, 9)))
    ok = 'ALL OK' in r.stdout and lit == DESC_VA and sorted(ifs) == [0, 1, 2, 3, 4, 5]
    print(f'config descriptor {len(cfg)} bytes at {DESC_VA:#x}; interfaces {sorted(ifs)}; checksums '
          + ('ok' if 'ALL OK' in r.stdout else 'FAIL'))
    print(f'{os.path.relpath(out, ROOT)}\nMD5 {hashlib.md5(open(out, "rb").read()).hexdigest()}\n' + ('verified ALL OK' if ok else 'PROBLEMS'))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
