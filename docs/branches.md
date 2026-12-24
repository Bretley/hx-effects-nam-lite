# Branches in this fork

| Branch | What it is | Rules |
|---|---|---|
| `main` | a mirror of upstream (scottlynn73/hx-effects-nam-lite `main`) | never commit here; `git branch -f main upstream/main` after each fetch |
| `dev` | upstream + all our work: the branch to work on and build from | merge `upstream/main` into it regularly |
| `usb-audio` | PR #8 to upstream (USB recording) | only what that PR needs; delete once merged upstream |
| `usb-playback` | the next USB PR (playback, resident heartbeat), cut from upstream | same |
| `personal` | local only: the GR meter and the looper-to-RC-5 patch | never push; merge `dev` into it |

**A new PR:** cut a branch from `upstream/main`, bring over only the files it needs (from `dev`), open the PR from
that branch. Keep working on `dev` meanwhile. **When upstream merges it:** fetch, move `main`, merge `upstream/main`
into `dev` (if it was squashed, take upstream's version of those files), delete the PR branch.

**Snapshots:** `snapshot-2026-12-23` (tag) is the old `dirty` branch, main as it was before the USB audio PR split.
The merged feature branches (`custom-amps`, `draw-both`) live on in `dev`'s history.

**Checking a change:** `python tools/check.py`: builds the effects with the Makefile's strict flags, runs the C
tests and every SHARC check (each kernel against the C, the heartbeat's simulator checks) in parallel, about four
minutes; one line per check, then ALL OK. It finds w64devkit's gcc and make by itself (E:/Tools/w64devkit or
$W64DEVKIT) and uses the Go simulator when it is built. On the unit: `python tools/bench.py status`, `triage`, `presets`.
