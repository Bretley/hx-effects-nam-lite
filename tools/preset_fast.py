"""preset_fast.py - one USB session for many preset writes / loads / knob moves (preset_send.py's Api, kept open).

    with Fast(image) as f:
        f.build('15B', spec)          # no read-back; base preset and IR list read once
        f.load('15B'); f.knob(1, 0, 0.3); f.bypass(1, False)
    f.pause() / f.resume()           # release the USB interface (for memwin), then take it again
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import msgpack  # noqa: E402
import flash  # noqa: E402
import preset_send as ps  # noqa: E402


class Fast:
    def __init__(self, image, base_slot='15B'):
        self.by_name, _ = ps.model_table(image)
        self.base_slot = base_slot
        self.base = None
        self.irs = None
        self.d = None

    def __enter__(self):
        self.resume()
        return self

    def __exit__(self, *a):
        self.pause()

    def resume(self):
        mode, d = flash.which_mode()
        if mode != 'main':
            raise flash.FlashError(f'unit not in main mode ({mode})')
        flash.claim(d)
        self.d = d
        self.ch = flash.Channel(d)
        self.notes = flash.Channel(d, 0x1002, 0x03f0)
        flash.Channel.link(self.ch, self.notes)
        self.ch.open()
        self.notes.open()
        self.notes.send(bytes.fromhex('010004000100000004'))
        r = self.notes.recv(9)
        if r[:2] != b'\0\0':
            self.pause()
            raise flash.FlashError(f'unexpected notification service answer {r.hex()}')
        self.api = ps.Api(self.ch)
        self.api.notes = self.notes
        self.api.open()
        if self.base is None:
            self.base = self.api.preset_read(ps.slot_index(self.base_slot))

    def pause(self):
        if self.d is None:
            return
        for c in (getattr(self, 'notes', None), getattr(self, 'ch', None)):
            try:
                c and c.close()
            except Exception:
                pass
        try:
            flash.release(self.d)
        except Exception:
            pass
        self.d = None

    def drain(self):
        """read and drop the notifications that came in (so the unit's queue never fills)"""
        ch = self.notes
        for _ in range(50):
            ch._pump(2)
            if len(ch.rx) < 8:
                return
            a, mtyp, n = struct.unpack('<HHI', bytes(ch.rx[:8]))
            if len(ch.rx) < 8 + n:
                ch._pump(20)
                if len(ch.rx) < 8 + n:
                    return
            ch.recv(8 + n, 5.0)

    def build(self, slot, spec):
        if self.irs is None and any(self.by_name.get(b['model'], {}).get('btype') in ps.IR_TYPES for b in spec['blocks']):
            self.irs = {sl: md5 for sl, _, md5 in self.api.ir_list() if md5}
        blob = ps.build_preset(self.base, spec, self.by_name, self.irs or {})
        self.api.preset_write(ps.slot_index(slot), blob, spec.get('name', 'New Preset'))
        self.drain()

    def load(self, slot):
        self.api.load(ps.slot_index(slot))
        self.drain()

    def knob(self, block, k, v):
        self.api.knob(block, k, v)
        self.drain()

    def bypass(self, block, on):
        self.api.bypass(block, on)
        self.drain()

    def current(self):
        return self.api.current()

    def presets(self):
        return self.api.preset_list()

    def value_for(self, model, k):
        """a valid new value for knob k of model: decimals 30% up the range, whole numbers min+1, switches flipped;
        None if the model has no knob k"""
        ps_ = self.by_name.get(model, {}).get('params', [])
        if k >= len(ps_):
            return None
        q = ps.knob(ps_[k])
        if q['type'] == 3:
            return float(q['min'] + 0.3 * (q['max'] - q['min']))
        if q['type'] == 2:
            return int(min(q['max'], q['min'] + 1))
        return not bool(q['default'])

    def wiggle(self, block, model, k=0):
        v = self.value_for(model, k)
        if v is not None:
            self.knob(block, k, v)
        return v
