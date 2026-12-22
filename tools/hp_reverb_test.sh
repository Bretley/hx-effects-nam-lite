#!/bin/bash
# hp_reverb_test.sh BASE - the reverb prefetch test with hot patches (tools/hotpatch.py), no flashing:
#   diffuser verify (Glitz, Plate, Bloom), split verify (Glitz, Plate, Two, DynHall), then timer tables for the
#   control (TankFix_PieceClk, table 0xC7C00) and production (all prefetches + PieceClk, 0xC7E00) on four models.
# BASE: the flashed heartbeat base without .hxf (e.g. build/hb8_rig_DspWrite_DspSendLA); its patched images built
# beside it. 15A = a Glitz preset with the Probe (Pass); 15B is rebuilt from tools/presets/rev_*.json.
# Swaps happen with the Probe-only preset loaded (no reverb running). env WAIT (s, default 20), PY.
cd "$(dirname "$0")/.."; P=${PY:-.venv/Scripts/python.exe}; B=${1:?usage: hp_reverb_test.sh BASE}; BA=$B.hxf
W=${WAIT:-20}; L=build/hptest; mkdir -p $L; PR=tools/presets
pre() { timeout 120 $P tools/preset_send.py build 15B $PR/rev_$1.json --image $BA > $L/pb.log 2>&1 &&
        timeout 60 $P tools/preset_send.py load 15B >> $L/pb.log 2>&1 || echo "preset $1 FAILED"; sleep 2; }
glitz() { timeout 60 $P tools/preset_send.py load 15A > $L/pb.log 2>&1 || echo "load 15A FAILED"; }
alive() { a=$(timeout 20 $P tools/dsp_cmd.py snap 1 | awk '{print $2}'); sleep 1
          b=$(timeout 20 $P tools/dsp_cmd.py snap 1 | awk '{print $2}'); [ "$a" != "$b" ] || echo "HEARTBEAT STOPPED"; }
swap() { pre probe; [ -n "$CUR" ] && timeout 300 $P tools/hotpatch.py revert $BA $CUR | tail -1
         CUR=${B}_$1.hxf; timeout 300 $P tools/hotpatch.py apply $BA $CUR | tail -1; }
load() { if [ $1 = glitz ]; then glitz; else pre $1; fi; sleep $W; alive; }
T0=$(date +%s); ph() { echo "-- $1 ($(( $(date +%s) - T0 )) s)"; }
ph diffV; swap TankFix_TankDma_DiffDmaV; LAY=${B}_TankFix_TankDma_DiffDmaV.layout.json
for m in glitz plate bloom; do load $m; echo "$m: $(timeout 60 $P tools/diffdma_patch.py --read $LAY 2>&1 | head -1)"; done
ph splitV; swap TankFix_TankDma_DiffDma_SplitDmaV; LAY=${B}_TankFix_TankDma_DiffDma_SplitDmaV.layout.json
for m in glitz plate two dynhall; do load $m; echo "$m: $(timeout 60 $P tools/splitdma_patch.py --read $LAY 2>&1 | head -1)"; done
for img in TankFix_PieceClk:0xC7C00 TankFix_TankDma_DiffDma_SplitDma_PieceClk:0xC7E00; do
  ph ${img%%:*}; swap ${img%%:*}
  for m in glitz plate two dynhall; do load $m; echo "$m: $(timeout 60 $P tools/piececlk_read.py ${img##*:} 2>&1 | tail -1)"; done
done
pre probe; timeout 300 $P tools/hotpatch.py revert $BA $CUR | tail -1; ph done
