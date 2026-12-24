# USB audio on the HX Effects

The HX Effects has the same USB core (the LPC43xx M0) and the same 192 kHz DSP-ARM I2S link as the HX Stomp, but its
firmware never offers USB audio. Two patches turn it on with Windows' own UAC2 driver; no Line 6 driver is needed.

## Build and flash

```
python tools/usbaudio_patch.py firmware/HX_Effects_v3.80.0_0xd97239907.hxf   # -> build/<image>_UsbAudio.hxf
python tools/usbtap_patch.py build/HX_Effects_v3.80.0_0xd97239907_UsbAudio.hxf # -> ..._UsbAudio_UsbTap.hxf
python tools/flash.py flash build/HX_Effects_v3.80.0_0xd97239907_UsbAudio_UsbTap.hxf -y
```

Both need v3.80 and check the code they patch; either one runs on top of other patches as long as they leave the
same places alone. Without the tap the USB core streams, but the DSP sends nothing usable and the stream keeps
resetting.

Built with `tools/usbaudio_patch.py` (USB core) and `tools/usbtap_patch.py` (DSP).
Windows' own UAC2 driver (`usbaudio2`) binds it: "Microphone (HX Effects)" and "Speakers (HX Effects)", 8 channels,
48 kHz, 24 bits in 4-byte slots. Discord and other shared-mode apps record the main out.

## How it works

**USB core (M0) changes, `usbaudio_patch.py`:**
- High-speed configuration rebuilt on the Stomp's layout: vendor IF0, UAC2 AC IF1, OUT stream IF2, IN stream IF3,
  MIDI IF4, the Effects' HID as IF5 (endpoint 0x84). It sits in free RAM after the USB core's image.
- Own AC topology (clock 0x10; IT 0x20 USB streaming -> OT 0x21 speaker; IT 0x30 microphone -> OT 0x40 USB
  streaming). The Stomp's single path makes Windows refuse the device (event 35).
- OUT endpoint declared adaptive: an asynchronous OUT without a feedback endpoint fails (event 37, Code 10).
- Channel mask 0x3 (channels 1-2 = front left/right). With mask 0, Windows' shared-mode mix drops every channel
  (exact silence in 2-channel apps).
- The audio class handler (0x20003634) started streaming only on SET_INTERFACE of IF2 (playback) alternate 1. A
  one-branch patch at 0x20003656 makes IF3 (recording) alternate != 0 start it too, so opening only the mic works.
  (Line 6's own driver starts the Stomp with vendor request bRequest 2, wValue 1; that request also works here.)

**What the USB core needs from the link:** the I2S interrupt (0x20004560) syncs on the first word with bit 0 set,
counts 8 words a frame, and calls the error callback when slot 0 lacks bit 0. That callback posts a stream reset.
So the DSP must set bit 0 of slot 0 in every frame and must fill every buffer it sends.

**DSP side, `usbtap_patch.py`:** every SPORT DMA chain is three buffers (TCBs at 0xE1495..):

| Stream | Buffers | Words |
|---|---|---|
| SP2A link from the ARM | 0xC4620, 0xC46A0, 0xC4720 | 128 |
| SP5A link to the ARM | 0xC47A0, 0xC4820, 0xC48A0 | 128 |
| SP0A / SP0B inputs | 0xC4920.. / 0xC4980.. | 32 |
| SP4A / SP4B outputs | 0xC4A40.. / 0xC4AA0.. | 32 |

An unfilled third link buffer sent zeros, failed the marker check and reset the stream about 1,000 times a second;
that was the last bug. The tap hooks the frame loop's first instruction (0x175584, once per 16-sample block, 3,000
times a second; the loop's last jump at 0x175640 runs only about 24 times a second). Each block it copies the last
finished output and input buffers into the link buffer the DMA just finished:

| USB channel | Source |
|---|---|
| 1-2 | out A (SP4A) = main out: follows the input at exactly the preset's gain, correlation 0.993 |
| 3-4 | out B (SP4B) |
| 5-6 | input SP0A: guitar, and the same signal +24.2 dB (a dual-gain converter; it clips) |
| 7-8 | input SP0B (identical to SP0A on this unit) |

**PC side:** WASAPI shared mode gives the mic as 2 channels (the main out). For all 8 channels, record in exclusive
mode: `tools/wasapi_cap.c` (build with w64devkit gcc). `tools/usb_monitor.py` plays the mic to another output device.
Windows reports about 22 ms for the shared-mode input; the USB core's own buffering is a few milliseconds.

**Tools used to find the stream resets:** `tools/i2sirq_count.py` (I2S interrupts and FIFO level at entry: no
words lost) and `tools/uareset_count.py` (which site calls the error callback and the event post 0x200007ec).

**Not done:** playback from the PC into the DSP. The SP2A buffers are filled from USB, but nothing mixes them into
the outputs yet.
Windows still lists "Speakers (HX Effects)" and may make it the default playback device when the pedal is first
plugged in; anything sent there is silent. Set your normal output device back as the default.
