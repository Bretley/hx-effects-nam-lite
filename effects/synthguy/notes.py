#!/usr/bin/env python3
"""notes.py - Synth Guy's note bank (User IR slot 120), as synthguy.h describes it.

usage: notes.py demo OUT.wav       a slot .wav with a few demo patterns (import it into User IR slot 120)

The Synth Guy editor (tools/synthguy-editor) writes the same bytes from the browser (check_core.py there compares).

A pattern is (steps, patch): steps a list of step values (note | (gate - 1) << 7 | tie << 11 | accent << 12, 0 a
rest), its length 4..384 (a multiple of 4); patch the SG_NSET settings (synthguy.h's order), or a built-in patch's
number (0..10) to copy its settings.
"""
import ctypes
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MAGIC = 6.0                                   # grooves 5.0, NAM captures 3.0, Bass Guy 7.0
PATTERNS, NSET, MAX_LEN = 20, 26, 384
DIR, PATCH0 = 8, 28
STEPS = PATCH0 + PATTERNS * NSET              # 548
MAX_STEPS = 2048 - STEPS                      # 1,500
SCALE = 2.0 ** -21
SET_NAMES = ['wave1', 'wave2', 'coarse', 'fine', 'pw', 'sync', 'sub', 'noise', 'mix', 'cutoff', 'reso', 'drive',
             'envamt', 'fatt', 'fdec', 'aatt', 'adec', 'asus', 'arel', 'glide', 'accent', 'lforate', 'lfodepth',
             'lfotarget', 'fuzz', 'level']
TIE, ACC = 1 << 11, 1 << 12


def step(note, gate=16, tie=False, accent=False):
    """A step's value: note 1..127 (0 a rest), gate 1..16 sixteenths of the step."""
    if not note:
        return 0
    assert 1 <= note <= 127 and 1 <= gate <= 16
    return note | (gate - 1) << 7 | (TIE if tie else 0) | (ACC if accent else 0)


def _lib():
    sys.path.insert(0, os.path.join(HERE, '..', 'common'))
    import kernel_rig
    return kernel_rig.lib()


def builtin(p):
    """Built-in patch p's settings, from the C reference."""
    lib = _lib()
    lib.synthguy_builtin.restype = ctypes.POINTER(ctypes.c_uint8)
    v = lib.synthguy_builtin(p)
    return [v[k] for k in range(NSET)]


def bank(patterns):
    """The 2,048 float32 samples (as their bits) of a note bank holding `patterns` ((steps, patch) pairs)."""
    if not 1 <= len(patterns) <= PATTERNS:
        raise ValueError(f'{len(patterns)} patterns: the Pattern knob has {PATTERNS}')
    steps, dirs, patches = [], [], []
    for st, patch in patterns:
        if not 4 <= len(st) <= MAX_LEN or len(st) % 4:
            raise ValueError(f'a pattern of {len(st)} steps (4..{MAX_LEN}, a multiple of 4)')
        if isinstance(patch, int):
            patch = builtin(patch)
        if len(patch) != NSET:
            raise ValueError(f'a patch of {len(patch)} settings ({NSET})')
        dirs.append(len(steps) << 9 | len(st))
        steps += [v & 0x1FFF for v in st]
        patches.append([int(v) for v in patch])
    if len(steps) > MAX_STEPS:
        raise ValueError(f'{len(steps)} steps in all: one IR slot holds {MAX_STEPS}')
    flat = [v for p in patches for v in p]
    check = sum(dirs + flat + steps) & 0x1FFFFF
    out = [0.5, -0.5, MAGIC, 1.0, len(patterns) / 2.0, len(steps) / 1024.0, check * SCALE, 0.0]
    out += [d * SCALE for d in dirs] + [0.0] * (PATTERNS - len(dirs))
    out += [v * SCALE for v in flat] + [0.0] * ((PATTERNS - len(patches)) * NSET)
    out += [v * SCALE for v in steps]
    out += [0.0] * (2048 - len(out))
    # every value under 8 but the pattern count / 2 (up to 10): all inside HX Edit's limit (about +-15.8)
    assert len(out) == 2048 and max(abs(x) for k, x in enumerate(out) if k != 4) < 8.0 and out[4] <= 10.0
    return [struct.unpack('<I', struct.pack('<f', x))[0] for x in out]


def write_ir_wav(path, words, rate=48000):
    """A mono 32-bit float .wav of the samples (float bits), as a User IR."""
    data = struct.pack('<%dI' % len(words), *words)
    fmt = struct.pack('<HHIIHH', 3, 1, rate, rate * 4, 4, 32)
    body = b'WAVE' + b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(data)) + data
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', len(body)) + body)


def demo():
    """A few patterns, one per kind of patch."""
    acid = [step(36, 8, accent=True), step(36, 8), step(48, 8, tie=True), step(46, 8), step(0), step(36, 8),
            step(39, 8, accent=True), step(36, 8)] * 2
    berlin = [step(n, 10) for n in (36, 43, 48, 51, 36, 43, 48, 53, 36, 43, 48, 51, 36, 46, 48, 55)]
    lead = [step(60, 16, tie=True), step(0), step(0), step(0), step(62, 16, tie=True), step(64, 16), step(0), step(0),
            step(67, 16, tie=True), step(0), step(0), step(0), step(64, 12), step(0), step(62, 8), step(0)]
    bass = [step(28, 12), step(0), step(28, 6), step(40, 6), step(0), step(28, 12), step(0), step(31, 8)] * 2
    return [(acid, 2), (berlin, 3), (lead, 0), (bass, 1)]


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'demo':
        write_ir_wav(sys.argv[2], bank(demo()))
        print(f'wrote {sys.argv[2]}: {len(demo())} patterns')
    else:
        sys.exit(__doc__)
