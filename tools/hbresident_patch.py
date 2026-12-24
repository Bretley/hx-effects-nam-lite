#!/usr/bin/env python3
"""hbresident_patch.py - the DSP heartbeat (USB memory reads, commands, hot patches) resident in any image.

usage: python tools/hbresident_patch.py IMAGE.hxf      -> build/<IMAGE>_HB.hxf

The heartbeat (effects/hostprobe/sharc/hostprobe_hb.asm + hostprobe_mbox.asm, on main and custom-amps) was built
into the Probe block, which installed it on its first call: without a Probe in some preset there were no DSP reads
and no hot patches. Here it is placed on its own:

- code: one ISA record at 48-bit HB_AT (Block 3, normal words 0xe6c00..; free in v3.80 and in our builds: checked
  against every loader record), hb_install first, so HB_AT is its address;
- data: its tables at normal HB_DATA (zeroed, the PC-sampling seed set);
- installed by the USB tap's frame hook (tools/usbtap_patch.py with USBTAP_HB=1: the hook calls HB_AT while
  DM(HB_ON) is 0, once after boot). The image must have been built that way: this patch checks the call is there.

Then tools/hotpatch.py's Dsp client reads and writes DSP memory with whatever preset is loaded. HBSRC (default
effects/hostprobe/sharc, as on main; custom-amps has the version with ops 4-7) is the folder with the two .asm files.
"""
import os
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'sharc'), os.path.join(ROOT, 're')]
STOCK = os.path.join(ROOT, 'firmware', 'HX_Effects_v3.80.0_0xd97239907.hxf')
HBSRC = os.environ.get('HBSRC', os.path.join(ROOT, 'effects', 'hostprobe', 'sharc'))

HB_AT = 0xE4800                  # 48-bit; normal words 0xe6c00..
HB_TOP = 0xE5000                 # 48-bit; normal 0xe7800, where the USB tap's stub starts
HB_DATA, HB_DATA_END = 0xE7980, 0xE7B00     # between the tap's stub and its data
HB_DIV = 64
MB = dict(MB_RXA=0xC45A7, MB_RXB=0xC45AB, MB_RXLEN=0xC45BA, MB_TXA=0xC45B3, MB_TXB=0xC45B7, MB_TXLEN=0xC45BB,
          MB_FRAME=256, MB_RQ=200, MB_RP=128, MB_MAXN=100, MB_RP_SUM=103, MB_KEY=0x4D424F58)
HBC = dict(PEYEN=0x200000, BDCST9=0x400000, HB_PERIOD=45_000_000 // HB_DIV, HB_W=252, HB_SNAPW=236, CMD_RQ=208, CMD_ACK=248, CMD_KEY=0x434D4421,
           HB_PTAB=0x325000, HB_PD=0x325800, HB_PMAGIC=0x50435354)
TABLES = (('MB_S', 9), ('MB_LAST', 1), ('MB_POLLS', 1), ('MB_DONE', 1), ('HB_S', 4), ('HB_ON', 1), ('HB_CNT', 1),
          ('HB_PC', 1), ('HB_SNAP', 8), ('CMD_S', 6), ('CMD_LAST', 1), ('HB_E', 6), ('CMD_T', 2), ('REG_DUMP', 121),
          ('HB_PS', 3), ('HB_PX', 1))
INIT = {'HB_PX': 0x9E3779B9}


def layout():
    out, a = {}, HB_DATA
    for name, n in TABLES:
        out[name] = (a, n)
        a += n
    assert a <= HB_DATA_END, hex(a)
    return out


def source():
    tab = layout()
    equ = [f'.equ {k}, {v:#x}' for k, v in {**MB, **HBC}.items()] + [f'.equ {k}, {a:#x}' for k, (a, _) in tab.items()]
    hb = open(os.path.join(HBSRC, 'hostprobe_hb.asm')).read()
    mb = open(os.path.join(HBSRC, 'hostprobe_mbox.asm')).read()
    assert hb.lstrip().startswith('//') and 'hb_install:' in hb
    return '\n'.join(equ) + f'\n.section pm {HB_AT:#x}\n' + hb + '\n' + mb + '\n'


def data_words():
    tab = layout()
    w = [0] * (HB_DATA_END - HB_DATA)
    for k, v in INIT.items():
        w[tab[k][0] - HB_DATA] = v
    return w


def assemble():
    import sasm
    secs, syms = sasm.assemble(source(), 'hb_resident')
    pm = [s for s in secs if s.kind == 'pm']
    assert len(pm) == 1 and not [s for s in secs if s.kind != 'pm'], [s.kind for s in secs]
    code = pm[0].words
    assert syms['HB_INSTALL'] == HB_AT, hex(syms['HB_INSTALL'])
    assert HB_AT + len(code) <= HB_TOP, f'{len(code)} instructions: past {HB_TOP:#x}'
    return code, syms


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    import patch_amp as pa, l6ia, dsp_opt_port as dop
    import usbtap_patch as ut
    base = os.path.abspath(a[0])
    code, syms = assemble()
    arc, _ = pa.load_l6ia_from_any(base)
    ents = l6ia.parse(arc)
    e2 = bytes(arc[ents[2]['payload_off']:ents[2]['payload_off'] + ents[2]['payload_len']])
    nlo, nhi = dop.pm_parcel(HB_AT) // 2, dop.pm_parcel(HB_AT + len(code) + (len(code) & 1)) // 2 + 1
    for i, tag, cnt, addr in ut.ldr_records(e2):
        if tag in (5, 2):
            lo, hi = dop.pm_parcel(addr) // 2, dop.pm_parcel(addr + cnt) // 2 + 1
        elif tag == 3 or (tag == 1 and addr >= 0x100000):
            lo, hi = addr // 2, (addr + cnt) // 2 + 1
        elif tag == 10:
            continue
        else:
            lo, hi = addr, addr + cnt
        for a0, a1 in ((nlo, nhi), (HB_DATA, HB_DATA_END)):
            if lo < a1 and a0 < hi:
                raise SystemExit(f'hbresident_patch: loader record {i} (tag {tag}, {addr:#x}+{cnt}) meets {a0:#x}..{a1:#x}')
    ut.HB = True
    stub = ut.parcels_of(base, ut.STUB, len(ut.stub_parcels())) or []
    call = ut.asm48(f'IF EQ CALL {HB_AT:#x}', ut.STUB)
    if not any(stub[k:k + 3] == call for k in range(0, len(stub) - 2, 3)):
        raise SystemExit('hbresident_patch: the image\'s USB tap stub has no install call (build it with USBTAP_HB=1)')
    code_e = code + [0] * (len(code) & 1)
    e2n = pa.inject_sharc_ldr_blocks(e2, pa.pack_init_l48(HB_AT, code_e) + pa.pack_init_l32(HB_DATA, data_words()))
    new, _, _ = l6ia.rebuild_archive(arc, {2: l6ia.swap32(e2n)})
    stem = os.path.splitext(os.path.basename(base))[0] + '_HB'
    image, out = os.path.join(ROOT, 'build', stem + '.l6ia'), os.path.join(ROOT, 'build', stem + '.hxf')
    open(image, 'wb').write(new)
    subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'hxf.py'), 'pack', image, out, '--donor', STOCK],
                   check=True, capture_output=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'l6ia_verify.py'), image], capture_output=True,
                       text=True)
    print(f'hbresident: {len(code)} instructions at 48-bit {HB_AT:#x} (normal {nlo:#x}..{nhi:#x}), data '
          f'{HB_DATA:#x}..{HB_DATA_END:#x}; HB_ON {layout()["HB_ON"][0]:#x}')
    ok = 'ALL OK' in r.stdout
    print(('  ok   ' if ok else '  FAIL ') + 'every archive checksum holds (l6ia_verify)')
    print(out)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
