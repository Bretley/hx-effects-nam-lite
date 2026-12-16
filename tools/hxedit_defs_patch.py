#!/usr/bin/env python3
"""hxedit_defs_patch.py - make HX Edit's model definitions agree with a built HX Effects image, so HX Edit knows the
knobs of the blocks this firmware takes over (NAM on Regal Bass DI, Click on Mod/Chorus Echo, the added effects, the
FX Loop gate's knobs, the amps and cabs). Findings and the test plan: docs/hxedit-8200-findings.md.

HX Edit 3.82 for Windows reads its model knowledge from its own res folder (next to "HX Edit.exe"):
  HelixModelDefs.bin    every model's knobs (names, types, ranges, display types): msgpack of the *.models files,
                        which HX Edit only reads if the .bin fails to load. Both are written, kept the same.
  Helix.sym             per model (Mono/Stereo spelled out), the knob order a preset stores on the unit.
  HelixControls.json    display types: how a knob's value is shown (lists, dB, %...). New ones are added for our lists.
  HX_ModelCatalog.bin/.json   the model browser: names and knob labels. Both are written, kept the same.

What changes, for each model the image lists whose knobs or name differ from stock 3.80 (or that stock lacks):
  - if HX Edit's knob order (Helix.sym) or knob types differ from the image's: the model's definition gets the image's
    knobs (names, types, ranges, defaults, labels and value lists from the firmware's own tables), Helix.sym the
    image's order. HX Edit keeps one definition for a model's Mono and Stereo versions; where only one version is taken
    over, the other is turned off in HX Edit (it no longer offers it), so it can't show the wrong knobs.
  - the name becomes the image's (e.g. "NAM A2 Lite"), in the definition and the browser.
  - a model whose definition lists devices without HX Effects gets HX Effects added (22 of the Stomp's amps).
No Line 6 file is copied into this repo: everything is read from the HX Edit install at run time.

usage (Windows; .venv/Scripts/python):
  tools/hxedit_defs_patch.py plan IMAGE.hxf               what would change; writes nothing
  tools/hxedit_defs_patch.py portable IMAGE.hxf DEST      copy the HX Edit folder to DEST and patch the copy's res
                                                          (no admin; run DEST/HX Edit.exe; delete DEST to undo)
  tools/hxedit_defs_patch.py install IMAGE.hxf            patch the installed HX Edit (admin shell), originals backed
                                                          up once to res/nam-lite-backup/ with their SHA-256
  tools/hxedit_defs_patch.py restore                      put the originals back (admin shell), checked by SHA-256
  --hxedit DIR   the HX Edit folder (default: C:/Program Files (x86)/Line6/HX Edit)
  --stock HXF    the stock 3.80 image (default: the one in firmware/)
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import sys

import msgpack

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

DEFAULT_HXEDIT = r"C:/Program Files (x86)/Line6/HX Edit"
HX_EFFECTS = 2162693                      # HX Edit's device id for HX Effects
BACKUP = "nam-lite-backup"
CONTROL_PREFIX = "namlite_"               # display types this tool adds to HelixControls.json
FILES = ["HelixModelDefs.bin", "Helix.sym", "HelixControls.json", "HX_ModelCatalog.bin", "HX_ModelCatalog.json"]

# the firmware's display types -> HX Edit's (HelixControls.json keys)
FW_DISPLAY = {"knob": "generic_knob", "percent": "percent", "db": "volume", "hz": "frequency", "pan": "pan",
              "inches": "cab_mic_distance", "time": "time_ms", "micPosition": "CabMicIr_Position",
              "micAngle": "CabMicIrs_Angle"}
FW_TO_HX_TYPE = {1: 2, 2: 0, 3: 1}        # firmware 1 bool, 2 int, 3 float -> HX Edit valueType 2 bool, 0 int, 1 float


# ---------------------------------------------------------------- HX Edit files

def strip(x):
    """msgpack from HX Edit (strings carry their NUL) -> plain Python."""
    if isinstance(x, bytes):
        return x[:-1].decode("utf-8") if x.endswith(b"\0") else x.decode("utf-8")
    if isinstance(x, list):
        return [strip(i) for i in x]
    if isinstance(x, dict):
        return {strip(k): strip(v) for k, v in x.items()}
    return x


def nul(x):
    """plain Python -> HX Edit's msgpack form: every string NUL-terminated, floats single precision."""
    if isinstance(x, str):
        return x.encode("utf-8") + b"\0"
    if isinstance(x, list):
        return [nul(i) for i in x]
    if isinstance(x, dict):
        return {nul(k): nul(v) for k, v in x.items()}
    return x


def read_bin(path):
    raw = open(path, "rb").read()
    obj = msgpack.unpackb(raw, raw=True, strict_map_key=False)
    assert msgpack.packb(obj, use_bin_type=False, use_single_float=True) == raw, f"{path}: not the expected msgpack"
    return strip(obj)


def write_bin(obj):
    return msgpack.packb(nul(obj), use_bin_type=False, use_single_float=True)


def f32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0] if isinstance(v, float) else v


def same(a, b):
    """equal after rounding floats to single precision (the .bin holds float32, the .models text doubles)"""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return f32(a) == f32(b)


class HXEdit:
    def __init__(self, res):
        self.res = res
        self.defs = read_bin(os.path.join(res, "HelixModelDefs.bin"))
        self.by_id = {m["symbolicID"]: m for m in self.defs}
        self.models_files = {}                     # base id -> the *.models file that holds it
        for f in sorted(glob.glob(os.path.join(res, "*.models"))):
            for m in json.load(open(f, encoding="utf-8")):
                self.models_files[m["symbolicID"]] = os.path.basename(f)
        self.sym = json.load(open(os.path.join(res, "Helix.sym"), encoding="utf-8"))
        self.sym_by = {e["symbol"]: e for e in self.sym}
        self.controls = json.load(open(os.path.join(res, "HelixControls.json"), encoding="utf-8"))
        self.catalog = read_bin(os.path.join(res, "HX_ModelCatalog.bin"))
        cj = json.load(open(os.path.join(res, "HX_ModelCatalog.json"), encoding="utf-8"))
        if not same(self.catalog, cj):
            print("warning: HX_ModelCatalog.bin and .json differ; both are written from the .bin")

    def base(self, name):
        """the definition a firmware model name falls under: X, XMono -> X, XMono1 -> X1 (Mono/Stereo spelled out)"""
        if name in self.by_id:
            return name, None
        for suf in ("Mono", "Stereo"):
            if name.endswith(suf) and name[: -len(suf)] in self.by_id:
                return name[: -len(suf)], suf
        m = re.match(r"(.*?)(Mono|Stereo)(\d.*)$", name)
        if m and m.group(1) + m.group(3) in self.by_id:
            return m.group(1) + m.group(3), m.group(2)
        return None, None

    def catalog_entries(self, base_id):
        """(subcategory name, subcategory model list, entry) for every browser entry of a model"""
        out = []
        for cat in self.catalog["categories"]:
            groups = [(cat.get("name"), cat)] if "models" in cat else []
            groups += [(s.get("name"), s) for s in cat.get("subcategories", [])]
            for gname, g in groups:
                for e in g.get("models", []):
                    if e.get("id") == base_id:
                        out.append((gname, g["models"], e))
        return out


# ---------------------------------------------------------------- the firmware's models

def image_models(path):
    """{name: {display, params: [{name, type, min, max, default, label, short, meta}]}} from an image's Entry 3"""
    import patch_amp as pa
    import preset_send as ps
    arc, _ = pa.load_l6ia_from_any(path)
    info = pa.parse_entry3_full(bytes(pa.get_entry_swapped(arc, 3)))
    by_name, _ = ps.model_table(path)
    out = {}
    for m in info["models"]:
        if m["name"] not in by_name:
            continue                      # not listed on the unit
        params = []
        for raw, k in zip(m["params"], by_name[m["name"]]["params"]):
            meta = raw.get("meta") or {}
            params.append(dict(k, label=raw.get("displayName") or meta.get("displayName") or "",
                               short=raw.get("displayNameShort") or "", meta=meta))
        out[m["name"]] = {"display": m.get("displayName") or m["name"], "params": params}
    return out


def knob_key(params):
    return [(p["name"], p["type"], f32(p["min"]), f32(p["max"])) for p in params]


# ---------------------------------------------------------------- the patch

def control_for(hx, model, p, stock_param):
    """the HelixControls.json key a knob is shown with; adds a list control where the firmware names the values"""
    meta = p["meta"]
    t = FW_TO_HX_TYPE.get(p["type"], 1)
    if stock_param is not None and stock_param.get("valueType") == t and stock_param.get("displayType") and \
            f32(stock_param.get("min")) == f32(p["min"]) and f32(stock_param.get("max")) == f32(p["max"]):
        return stock_param["displayType"]           # HX Edit already shows this knob this way
    if p["type"] == 1:
        lo, hi = meta.get("false"), meta.get("true")
        if not (lo or hi):
            return "off_on"
        key = f"{CONTROL_PREFIX}{lo or 'Off'}_{hi or 'On'}".replace(" ", "_")
        hx.new_controls[key] = {"isDiscrete": True, "controlType": "segmented", "format": [lo or "Off", hi or "On"]}
        return key
    if p["type"] == 2:
        labels = [meta.get(str(v)) for v in range(int(p["min"]), int(p["max"]) + 1)]
        if all(labels):
            key = f"{CONTROL_PREFIX}{model}_{p['name']}"
            hx.new_controls[key] = {"isDiscrete": True, "format": labels}
            return key
        return "integer_slider"
    dt = meta.get("displayType")
    if dt == "time" and stock_param is not None and str(stock_param.get("displayType", "")).startswith("time_ms"):
        return stock_param["displayType"]
    if dt in FW_DISPLAY:
        return FW_DISPLAY[dt]
    key = f"{CONTROL_PREFIX}plain"
    hx.new_controls[key] = {"format": "%.2f", "step": {"fine": 0.01, "coarse": 0.1}}
    return key


def new_def_params(hx, model, base_def, fw_params):
    stock = {q["symbolicID"]: q for q in base_def["params"]}
    out = []
    for p in fw_params:
        t = FW_TO_HX_TYPE.get(p["type"], 1)
        if t == 2:
            lo, hi, dflt = False, True, bool(p["default"])
        elif t == 0:
            lo, hi, dflt = int(p["min"]), int(p["max"]), int(p["default"])
        else:
            d = p["default"]
            lo, hi, dflt = float(p["min"]), float(p["max"]), float(p["min"] if d != d else d)   # NaN default -> min
        q = {"symbolicID": p["name"], "name": p["label"] or p["name"], "valueType": t,
             "displayType": control_for(hx, model, p, stock.get(p["name"])), "min": lo, "max": hi, "default": dflt}
        out.append(q)
    # HX Edit's own block switches (@enabled, @stereo, @trails, ...) stay as they were
    out += [q for q in base_def["params"] if q["symbolicID"].startswith("@")]
    return out


def plan(hx, stock, image):
    """-> list of changes, each {name, base, variant, kind: set(...), ...}; also fills hx.new_controls"""
    hx.new_controls = {}
    changes, skipped = [], []
    for name, m in image.items():
        s = stock.get(name)
        if s is not None and knob_key(s["params"]) == knob_key(m["params"]) and s["display"] == m["display"]:
            continue                                        # a stock model, unchanged
        base, variant = hx.base(name)
        if base is None:
            skipped.append(name)
            continue
        d = hx.by_id[base]
        fw_names = [p["name"] for p in m["params"]]
        sym_names = hx.sym_by.get(name, {}).get("parameters")
        hx_knobs = {q["symbolicID"]: q for q in d["params"]}
        # a preset stores knobs by position: HX Edit's order must have as many knobs, each of the same type (its own
        # spelling of a name, e.g. "Early Reflections", is fine)
        types_ok = sym_names is not None and len(sym_names) == len(fw_names) and all(
            n in hx_knobs and hx_knobs[n]["valueType"] == FW_TO_HX_TYPE.get(p["type"])
            for n, p in zip(sym_names, m["params"]))
        c = {"name": name, "base": base, "variant": variant, "kind": set(), "fw": m, "sym_was": sym_names}
        if not types_ok:
            c["kind"].add("knobs")
        if s is not None and s["display"] != m["display"]:
            c["kind"].add("name")
        devs = d.get("devices")
        if devs is not None and not any(x.get("id") == HX_EFFECTS for x in devs):
            c["kind"].add("devices")
        if c["kind"]:
            changes.append(c)
    return changes, skipped


def apply(hx, changes):
    """patch hx's data in place; returns the names of the *.models files touched"""
    touched = set()
    by_base = {}
    for c in changes:
        by_base.setdefault(c["base"], []).append(c)
    for base, cs in by_base.items():
        d = hx.by_id[base]
        knob_cs = [c for c in cs if "knobs" in c["kind"]]
        if knob_cs:
            first = knob_cs[0]
            for c in knob_cs[1:]:
                if knob_key(c["fw"]["params"]) != knob_key(first["fw"]["params"]):
                    print(f"warning: {c['name']} and {first['name']} share HX Edit's {base} but have different knobs;"
                          f" HX Edit gets {first['name']}'s")
            d["params"] = new_def_params(hx, base, d, first["fw"]["params"])
            for c in knob_cs:
                names = [p["name"] for p in first["fw"]["params"]]
                if c["name"] in hx.sym_by:
                    hx.sym_by[c["name"]]["parameters"] = names
                else:
                    e = {"symbol": c["name"], "parameters": names}
                    hx.sym.append(e)
                    hx.sym_by[c["name"]] = e
            variants = {c["variant"] for c in knob_cs}
            if None not in variants and d.get("mono") and d.get("stereo") and len(variants) == 1:
                off = "stereo" if variants == {"Mono"} else "mono"
                d[off] = False                       # the other version would show the wrong knobs
                first["turned_off"] = off
        for c in cs:
            if "name" in c["kind"]:
                d["name"] = c["fw"]["display"]
            if "devices" in c["kind"]:
                d["devices"].append({"version": "0x03690000", "id": HX_EFFECTS})
        # the browser
        for gname, glist, e in hx.catalog_entries(base):
            for c in cs:
                if "name" in c["kind"] and c.get("variant") != "Stereo":
                    e["name"] = c["fw"]["display"]
            if knob_cs:
                e["params"] = [{p["name"]: (p["label"] if p["label"] and p["label"] != p["name"] else None)}
                               for p in knob_cs[0]["fw"]["params"]]
                off = knob_cs[0].get("turned_off")
                if off and (gname or "").lower() == off:
                    glist.remove(e)
        if base in hx.models_files:
            touched.add(hx.models_files[base])
    hx.controls.update(hx.new_controls)
    return touched


def render(hx, touched):
    """-> {file name: bytes} for every file the patch writes"""
    out = {"HelixModelDefs.bin": write_bin(hx.defs),
           "Helix.sym": json.dumps(hx.sym, indent="\t", ensure_ascii=False).encode("utf-8"),
           "HelixControls.json": json.dumps(hx.controls, indent=2, ensure_ascii=False).encode("utf-8"),
           "HX_ModelCatalog.bin": write_bin(hx.catalog),
           "HX_ModelCatalog.json": json.dumps(hx.catalog, indent=1, ensure_ascii=False).encode("utf-8")}
    for f in sorted(touched):                       # the text twins of the .bin, for HX Edit's fallback
        ids = [m["symbolicID"] for m in json.load(open(os.path.join(hx.res, f), encoding="utf-8"))]
        out[f] = json.dumps([hx.by_id[i] for i in ids], indent=2, ensure_ascii=False).encode("utf-8")
    return out


def check(res_files, hx, changes):
    """read the rendered files back the way HX Edit would and check every change landed"""
    defs = strip(msgpack.unpackb(res_files["HelixModelDefs.bin"], raw=True, strict_map_key=False))
    by_id = {m["symbolicID"]: m for m in defs}
    sym = {e["symbol"]: e["parameters"] for e in json.loads(res_files["Helix.sym"])}
    controls = json.loads(res_files["HelixControls.json"])
    cat = strip(msgpack.unpackb(res_files["HX_ModelCatalog.bin"], raw=True, strict_map_key=False))
    assert same(cat, json.loads(res_files["HX_ModelCatalog.json"]))
    for f, raw in res_files.items():
        if f.endswith(".models"):
            for m in json.loads(raw):
                assert same(m, by_id[m["symbolicID"]]), (f, m["symbolicID"])
    for c in changes:
        d = by_id[c["base"]]
        if "knobs" in c["kind"]:
            names = [p["name"] for p in c["fw"]["params"]]
            assert sym[c["name"]] == names, c["name"]
            knobs = [q for q in d["params"] if not q["symbolicID"].startswith("@")]
            assert [q["symbolicID"] for q in knobs] == names, c["name"]
            for q in knobs:
                assert q["displayType"] in controls, (c["name"], q["displayType"])
        if "devices" in c["kind"]:
            assert any(x["id"] == HX_EFFECTS for x in d["devices"]), c["name"]
    for q in (q for m in defs for q in m["params"]):
        assert q.get("displayType") is None or q["displayType"] in controls or not q["displayType"].startswith(
            CONTROL_PREFIX), q


# ---------------------------------------------------------------- commands

def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def originals_dir(hxedit):
    """where the untouched files are: the backup if there is one, else res itself"""
    res = os.path.join(hxedit, "res")
    b = os.path.join(res, BACKUP)
    return (b if os.path.isfile(os.path.join(b, "manifest.json")) else res), res


def build(hxedit, stock_path, image_path, verbose=True):
    src, _ = originals_dir(hxedit)
    hx = HXEdit(src)
    stock = image_models(stock_path)
    image = image_models(image_path)
    changes, skipped = plan(hx, stock, image)
    touched = apply(hx, changes)
    if verbose:
        summary(changes, skipped)
    files = render(hx, touched)
    check(files, hx, changes)
    return src, files


def summary(changes, skipped):
    from collections import Counter
    print(f"{len(changes)} models to change: " +
          ", ".join(f"{k} {n}" for k, n in sorted(Counter(k for c in changes for k in c["kind"]).items())))
    for c in changes:
        if "knobs" in c["kind"] or "name" in c["kind"]:
            off = f"  ({c['turned_off']} version turned off)" if c.get("turned_off") else ""
            print(f"  {c['name']:34} {c['fw']['display']:22} {len(c['sym_was'] or [])} -> {len(c['fw']['params'])} "
                  f"knobs  [{', '.join(sorted(c['kind']))}]{off}")
    devs = [c["name"] for c in changes if c["kind"] == {"devices"}]
    if devs:
        print(f"  HX Effects added to the devices of {len(devs)} more: {', '.join(devs)}")
    if skipped:
        print(f"  no HX Edit definition (left alone): {', '.join(skipped)}")


def write_files(res, files):
    for f, data in files.items():
        with open(os.path.join(res, f), "wb") as fh:
            fh.write(data)


def cmd_install(hxedit, stock_path, image_path):
    src, res = originals_dir(hxedit)
    _, files = build(hxedit, stock_path, image_path)
    b = os.path.join(res, BACKUP)
    try:
        if src == res:                             # first install: back up every file this tool can write
            os.makedirs(b, exist_ok=True)
            names = FILES + sorted(os.path.basename(f) for f in glob.glob(os.path.join(res, "*.models")))
            man = {}
            for f in names:
                shutil.copy2(os.path.join(res, f), os.path.join(b, f))
                man[f] = sha(os.path.join(res, f))
            json.dump(man, open(os.path.join(b, "manifest.json"), "w"), indent=1)
            print(f"originals backed up to {b}")
        write_files(res, files)
    except PermissionError as e:
        sys.exit(f"{e}\nWriting to {res} needs an administrator shell. Nothing was changed"
                 + (" (a partial backup folder may remain; it is not used until it has manifest.json)" if src == res else ""))
    print(f"installed: {', '.join(sorted(files))}. Restart HX Edit. Undo: tools/hxedit_defs_patch.py restore")


def cmd_restore(hxedit):
    res = os.path.join(hxedit, "res")
    b = os.path.join(res, BACKUP)
    man_path = os.path.join(b, "manifest.json")
    if not os.path.isfile(man_path):
        sys.exit(f"no backup in {b}: nothing to restore")
    man = json.load(open(man_path))
    for f, h in man.items():
        if sha(os.path.join(b, f)) != h:
            sys.exit(f"backup {f} does not match its SHA-256: not restoring")
    try:
        for f in man:
            shutil.copy2(os.path.join(b, f), os.path.join(res, f))
        for f, h in man.items():
            assert sha(os.path.join(res, f)) == h, f
        shutil.rmtree(b)
    except PermissionError as e:
        sys.exit(f"{e}\nRestoring needs an administrator shell.")
    print(f"restored {len(man)} files in {res}; backup removed")


def cmd_portable(hxedit, stock_path, image_path, dest):
    if os.path.exists(dest) and os.listdir(dest):
        sys.exit(f"{dest} exists and is not empty")
    _, files = build(hxedit, stock_path, image_path)
    shutil.copytree(hxedit, dest, ignore=shutil.ignore_patterns(BACKUP, "*.pdf"), dirs_exist_ok=True)
    src, _ = originals_dir(hxedit)
    if src != os.path.join(hxedit, "res"):         # the install is patched: start the copy from the originals
        for f in os.listdir(src):
            if f != "manifest.json":
                shutil.copy2(os.path.join(src, f), os.path.join(dest, "res", f))
    write_files(os.path.join(dest, "res"), files)
    print(f"patched copy in {dest}: run \"{os.path.join(dest, 'HX Edit.exe')}\"; delete the folder to undo")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hxedit", default=DEFAULT_HXEDIT)
    ap.add_argument("--stock", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("plan", "install"):
        sub.add_parser(c).add_argument("image")
    p = sub.add_parser("portable")
    p.add_argument("image")
    p.add_argument("dest")
    sub.add_parser("restore")
    a = ap.parse_args()
    stock = a.stock or next(iter(sorted(glob.glob(os.path.join(REPO, "firmware", "*.hxf")))), None)
    if a.cmd != "restore" and not stock:
        sys.exit("no stock image: put HX Effects 3.80's .hxf in firmware/ or pass --stock")
    if a.cmd == "plan":
        build(a.hxedit, stock, a.image)
    elif a.cmd == "install":
        cmd_install(a.hxedit, stock, a.image)
    elif a.cmd == "portable":
        cmd_portable(a.hxedit, stock, a.image, a.dest)
    else:
        cmd_restore(a.hxedit)


if __name__ == "__main__":
    main()
