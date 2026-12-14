"""Run a script with every ssim.Sim it makes replaced by ssim_go.Lockstep (Python and Go compared per instruction).
usage: python tools/sharc/lockstep_run.py SCRIPT.py [args...]"""
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ['SSIM_GO'] = 'lockstep'
import ssim  # noqa: E402
import ssim_go  # noqa: E402

ssim.Sim = ssim_go.Lockstep
script = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
runpy.run_path(script, run_name='__main__')
