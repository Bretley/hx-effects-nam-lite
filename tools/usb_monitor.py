"""usb_monitor.py - play the HX Effects' USB mic (shared mode, 2 channels: the main out) to another playback device.

    python tools/usb_monitor.py "MIX IN (IR-2)"

The gain in dB is read from a text file every second (default build/usb_monitor_gain_db.txt, or
USB_MONITOR_GAIN_FILE); with no file it starts at -30 dB. The output side lets Windows convert the sample rate.
Latency is Windows shared mode both ways (tens of milliseconds): fine for listening, not for playing through.
"""
import os, sys, time, numpy as np, sounddevice as sd
GF = os.environ.get('USB_MONITOR_GAIN_FILE', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'build', 'usb_monitor_gain_db.txt'))
def find(part, out):
    for k, x in enumerate(sd.query_devices()):
        if part in x['name'] and 'WASAPI' in sd.query_hostapis(x['hostapi'])['name'] and (x['max_output_channels'] if out else x['max_input_channels']) > 0:
            return k
src, dst = find('Microphone (HX Effects)', False), find(sys.argv[1], True)
try:
    g = [10 ** (float(open(GF).read()) / 20)]
except OSError:
    g = [10 ** (-30 / 20)]                     # no gain file: start quiet
def cb(i, o, frames, t, status):
    o[:] = i * g[0]
with sd.Stream(samplerate=48000, channels=2, dtype='float32', device=(src, dst), callback=cb, latency='low', extra_settings=(sd.WasapiSettings(), sd.WasapiSettings(auto_convert=True))):
    print('monitor running', src, '->', dst, flush=True)
    while True:
        time.sleep(1)
        try: g[0] = 10 ** (float(open(GF).read()) / 20)
        except Exception: pass
