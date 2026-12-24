#!/usr/bin/env python3
"""preset_health.py: a guardrail for the presets around flashes, hot patches and preset writes.

    python tools/preset_health.py baseline          read every slot; save names, data hashes and the data itself
    python tools/preset_health.py check             read every slot and compare with the baseline
    python tools/preset_health.py accept 15A 15B    take these slots' current contents into the baseline

`check` prints one verdict line and exits 0 (healthy), 1 (slots changed) or 2 (storage looks broken):
- broken: several slots that held different presets in the baseline now hold the same data, or a slot that had data
  reads as empty. On 2026-12-23 every slot's entry in the setlist's file list (slot -> file id + name, rJFS) got one
  file id: each slot kept its name but all showed the same preset, and any write then landed on every slot.
- changed: a slot's name or data differs from the baseline (expected after a preset write: `accept` it).
The baseline and the preset data go to build/preset_health/ of the main checkout (git-ignored: they are the user's
presets; PRESET_HEALTH_DIR overrides it).
`tools/flash.py flash IMAGE -y --check-presets` runs a check before flashing (and refuses on a broken one) and after
the unit boots.
"""
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flash  # noqa: E402
import preset_send as ps  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))


def _main_root(root):
    """The main checkout, so every git worktree shares one baseline."""
    g = os.path.join(root, '.git')
    if os.path.isfile(g):       # a worktree: "gitdir: <main>/.git/worktrees/<name>"
        d = open(g).read().split('gitdir:', 1)[-1].strip()
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(d))))
    return root


DIR = os.environ.get('PRESET_HEALTH_DIR') or os.path.join(_main_root(ROOT), 'build', 'preset_health')
BASE = os.path.join(DIR, 'baseline.json')
SLOTS = 128


def read_all(save=False):
    """{slot: [name, md5 or None]} for every slot; with save, the data goes to DIR/slots/."""
    def go(api):
        names = api.preset_list()
        out = {}
        for n in range(SLOTS):
            s = ps.slot_name(n)
            try:
                b = api.preset_read(n)
            except flash.FlashError:
                out[s] = [names[n][1], None]
                continue
            out[s] = [names[n][1], hashlib.md5(b).hexdigest()]
            if save:
                os.makedirs(os.path.join(DIR, 'slots'), exist_ok=True)
                open(os.path.join(DIR, 'slots', s + '.bin'), 'wb').write(b)
        return out
    return ps.session(go)


def judge(base, now):
    """(code, verdict): 0 healthy, 1 changed, 2 broken."""
    changed = [s for s in base if now.get(s) != base[s]]
    emptied = [s for s in base if base[s][1] and not now[s][1]]
    groups = {}
    for s, (_, h) in now.items():
        if h:
            groups.setdefault(h, []).append(s)
    merged = []     # slots now sharing data that held different data in the baseline
    for h, ss in groups.items():
        before = {base[s][1] for s in ss if s in base}
        if len(ss) >= 3 and len(before) >= 3:
            merged.append(ss)
    distinct = (len({v[1] for v in base.values() if v[1]}), len(groups))
    tail = f'{distinct[1]} distinct presets (baseline {distinct[0]})'
    if merged or emptied:
        worst = max(merged, key=len) if merged else []
        why = []
        if worst:
            why.append(f'{len(worst)} slots now hold one preset ({", ".join(worst[:6])}{"..." if len(worst) > 6 else ""})')
        if emptied:
            why.append(f'{len(emptied)} slots lost their data ({", ".join(emptied[:6])})')
        return 2, 'BROKEN: ' + '; '.join(why) + f'; {tail}. Do not write presets; restore from a backup.'
    if changed:
        return 1, f'CHANGED: {len(changed)} slots differ from the baseline ({", ".join(changed[:8])}' \
                  f'{"..." if len(changed) > 8 else ""}); {tail}. If intended: preset_health.py accept SLOT...'
    return 0, f'HEALTHY: all {len(base)} slots match the baseline; {tail}'


def load_base():
    if not os.path.exists(BASE):
        raise SystemExit(f'preset_health: no baseline yet ({BASE}); run "preset_health.py baseline" first')
    return json.load(open(BASE))


def check(tries=1):
    """(code, verdict) against the baseline; tries > 1 waits for the unit (after a boot)."""
    base = load_base()
    for k in range(tries):
        try:
            return judge(base, read_all())
        except flash.FlashError as ex:
            if k == tries - 1:
                return 3, f'NO CHECK: {ex}'
            time.sleep(10)


def main():
    a = sys.argv[1:]
    try:
        if a[:1] == ['baseline']:
            m = read_all(save=True)
            os.makedirs(DIR, exist_ok=True)
            json.dump(m, open(BASE, 'w'), indent=0)
            print(f'baseline: {len(m)} slots, {sum(1 for v in m.values() if v[1])} with data, '
                  f'{len({v[1] for v in m.values() if v[1]})} distinct -> {BASE}')
        elif a[:1] == ['check']:
            code, verdict = check()
            print(verdict)
            sys.exit(code)
        elif a[:1] == ['accept'] and len(a) > 1:
            base = load_base()
            now = read_all()
            for s in a[1:]:
                s = s.upper().lstrip('0')
                if s not in now:
                    raise SystemExit(f'preset_health: no slot {s}')
                base[s] = now[s]
            json.dump(base, open(BASE, 'w'), indent=0)
            code, verdict = judge(base, now)
            print(f'accepted {", ".join(a[1:])}; {verdict}')
        else:
            sys.exit(__doc__)
    except flash.FlashError as ex:
        sys.exit(f'preset_health: {ex}')


if __name__ == '__main__':
    main()
