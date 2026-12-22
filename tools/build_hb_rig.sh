#!/bin/bash
# build_hb_rig.sh NAME - a heartbeat test base (Probe heartbeat + USB mailbox + ops 1-7, light amps, no NAM) from a
# custom-amps worktree, then DspWrite, the PC-sampling blob and DspSend: build/NAME_rig_DspWrite_DspSendLA.hxf.
# env: AMPS_WT = the custom-amps worktree (required); PY = python (default .venv); TMP for scratch; logs in build/.
# The reverb chain on top of it: tankfix -> tankdma -> diffdma -> splitdma [-> piececlk] (see hp_reverb_test.sh).
set -e
R=$(cd "$(dirname "$0")/.." && pwd); P=${PY:-$R/.venv/Scripts/python.exe}; N=${1:?usage: build_hb_rig.sh NAME}
: "${AMPS_WT:?set AMPS_WT to the custom-amps worktree}"
export SSIM_GO=${SSIM_GO:-1}
LOG=$R/build/$N.log; mkdir -p $R/build
cd "$AMPS_WT"
LIGHTAMP=claudia,friedegg,twofold HOSTPROBE_MBOX=1 HOSTPROBE_HB=1 $P build.py full --quick --no-nam -- --dsprig \
  --with claudia,friedegg,twofold --check-only lightamp > $LOG 2>&1
cd $R
cp "$AMPS_WT/build/HX_Effects_v3.80.0_Amps_Effects_NoNam_DspRig_Claudia_FriedEgg_Twofold.hxf" build/${N}_rig.hxf
$P tools/dspwrite_patch.py build/${N}_rig.hxf >> $LOG 2>&1
$P tools/pcs_blob.py build/${N}_rig_DspWrite.hxf build/${N}_pcs.bin --json build/${N}_pcs.json >> $LOG 2>&1
$P tools/dspsend_patch.py build/${N}_rig_DspWrite.hxf \
  --lightamp "$AMPS_WT/build/all_claudia_friedegg_twofold_dsprig_nonam_manifest.json" \
  --blob 0x325000:build/${N}_pcs.bin >> $LOG 2>&1
echo "build/${N}_rig_DspWrite_DspSendLA.hxf ($(md5sum build/${N}_rig_DspWrite_DspSendLA.hxf | cut -c1-8)); log $LOG"
