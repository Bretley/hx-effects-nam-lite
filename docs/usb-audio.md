# USB audio on the HX Effects

The HX Effects has the same USB core (the LPC43xx M0) and the same 192 kHz DSP-ARM I2S link as the HX Stomp, but its
firmware never offers USB audio. Two patches turn it on with Windows' own UAC2 driver; no Line 6 driver is needed.

## Build and flash

```
python tools/usbaudio_patch.py firmware/HX_Effects_v3.80.0_0xd97239907.hxf   # -> build/<image>_UsbAudio.hxf
python tools/usbtap_patch.py build/HX_Effects_v3.80.0_0xd97239907_UsbAudio.hxf # -> ..._UsbAudio_UsbTapPlay.hxf
python tools/flash.py flash build/HX_Effects_v3.80.0_0xd97239907_UsbAudio_UsbTapPlay.hxf -y
```

Both need v3.80 and check the code they patch; either one runs on top of other patches as long as they leave the
same places alone. Without the tap the USB core streams, but the DSP sends nothing usable and the stream keeps
resetting.

Built with `tools/usbaudio_patch.py` (USB core) and `tools/usbtap_patch.py` (DSP).
Windows' own UAC2 driver (`usbaudio2`) binds it: "Microphone (HX Effects)" and "Speakers (HX Effects)", 8 channels,
48 kHz, 24 bits in 4-byte slots. Discord and other shared-mode apps record the main out; anything played to
"Speakers (HX Effects)" comes out of the main out.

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
- That handler also stopped the whole stream, playback included, whenever IF3 went to alternate 0 (Windows idles
  the mic on its own), and a start while running did nothing, so an endpoint the USB stack had just disabled stayed
  unarmed. At 0x20003648 it now calls a 40-byte stub after the descriptor (0x200067d0): it keeps both interfaces'
  alternates, stops, and starts again if either is open. Opening the mic while playing restarts the stream once
  (a gap of about 90 ms).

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

**Playback (PC to the pedal), same patch:** the frame loop calls the audio graph at 0x175643; that call now goes
through the stub. The SPORT2A buffer (what the PC plays, 8 words a frame) with the index of the link buffer before
SPORT5A's current one is the PC's latest block. Its 8-word frames do not start at word 0: each stream start puts
channel 1 at some word 0..7 (seen 3, 0 and 2), the same in all three buffers. Channel 1 carries a marker, bit 0 (the
24-bit samples leave the low byte 0), so the stub steps to the first word with it and walks the 3-buffer ring
circularly (B1/L1), so a frame that starts late in one buffer ends in the next. Without this the mix read whichever
channels sat at words 0-1: the level changed with every stream start (-76, -82 dBFS, or nothing).
- Before the graph: PC channel 5 is added to the input buffer the graph reads next (SPORT0A, same index as out A's
  previous buffer), and 16 times that to its second slot, the converter 24 dB hotter. That is reamping: play a DI
  track on channel 5 and turn the guitar down. Stereo players leave channel 5 silent, so they never touch the input.
  The input recording (USB channels 5-6) then holds exactly what the blocks were fed: a reference for measuring
  amps. Channel 5, not 3: Line 6's graph takes channels 3-4 itself (below), so a DI there would reach the blocks
  twice (until 2026-12-24 this stub read channel 3).
- After the graph: PC channels 1-2 are added to the buffer it just wrote (out A's previous one: of the three, the
  one SPORT4A sends after the current and the next). Sums are float and `FIX` saturates, so loud signals clip
  instead of wrapping.
- Levels: `USBTAP_MIX_DB` and `USBTAP_REAMP_DB` (default 0 dB) at build time; Windows' volume is the live control.
  The words sit at 0xE7B0D/0xE7B0E (floats, 0 = off) for tools that can write DSP memory.
- Measured on the unit: tones on channels 1 and 2 at -60 dB arrive at the main out at -60 dB (+-0.2) over five
  separate stream starts, every 1 kHz cycle within 10 % of the others.
- PC channels 3-4 also reach the preset through Line 6's own code, not this stub: the stock graph takes them as a
  stereo input ahead of the first block, like the HX Stomp's USB 3/4. Measured 2026-12-24 with both stub gains at 0
  (written live), tones at -60..-40 dBFS, linear:
  - empty preset: ch3 -> left at -6 dB; ch4 -> right at 0 dB and left at -6 dB; channels 1-2 and 5-8: nothing.
  - 1B (one mono block on): ch3 or ch4 -> both sides at -9.6 dB; the same preset with every block bypassed acts
    like the empty one, so the signal runs through the blocks.
  - the preset's input setting (values 0-4) changes nothing.
  So channels 3-4 are a working reamp input of their own, at a fixed level, and the input recording does not show
  it. Stereo players leave 3-4 silent.
- `USBTAP_HB=1`: the hook also installs the resident heartbeat once after boot (`tools/hbresident_patch.py`, run on
  the result). Then `tools/hotpatch.py`'s Dsp client reads and writes DSP memory with any preset, e.g. the two gain
  words while the pedal runs.
- `USBTAP_PLAY=0` builds the recording tap only; `USBTAP_LOOPBACK=1` is a test tap (channel 3 of the mic = what the
  PC plays on channel 1, channel 4 = a frame counter) that proves the path sample by sample.

Windows may make "Speakers (HX Effects)" the default playback device when the pedal is first plugged in. Then
everything the PC plays comes out of the pedal's main out; set your normal device back if that is not wanted.

## The earlier route: audio over the SPI frames (dropped)

Before the I2S link was found, the Probe block captured audio into a ring in its SDRAM and the heartbeat pushed ring
chunks to the PC in the spare words of the ARM-DSP SPI frames ("listen" mode, with an optional 16-bit block-float
packing). It worked, but the SPI frames carry a few hundred words per frame and the ARM rebuilds them every 10-50 ms:
about one channel, never real time, and only while the Probe was loaded. The I2S route carries 8 channels each way
in real time with any preset, so the capture and listen code was removed (2026-12-24). It is in the history at
35d9c40 (custom-amps) if it is ever wanted.
