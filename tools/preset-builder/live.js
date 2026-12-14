// live.js - live editing for the preset builder. Loaded after the builder's own script, whose top-level
// names (state, render, save, fwTable, fwValues, loadFromBlob, buildSpec, ...) it uses.
//
// Live on: one USB session stays open. The editor opens the preset running on the unit; after that every knob move and
// block on/off goes to the unit at once as the unit's own "live" requests (type 6: op 30 knob, op 41 on/off;
// docs/hxedit-preset-format.md, "On the wire"). Changes that can't go live (adding, removing, moving or swapping blocks,
// routing, footswitches, controllers, snapshots) wait for "Apply to unit": the preset is written to its slot, read back
// and loaded, as Send does it.
// Changes made on the unit come back into the editor: on/off, block selection and preset changes are announced by the
// unit; knob moves aren't, so the running preset is read once a second while nothing waits to be sent. "Save to slot" keeps the live edits on the unit (op 71, as HX Edit saves).
// While live, the builder's other unit actions (Unit presets, Send, IR list) run inside the open session.
(function init() {
  "use strict";
  // the builder loads flasher.js itself once the page has started: wait for it
  if (!window.FLASHER || !window.PRESET) { setTimeout(init, 100); return; }

  const originalSession = FLASHER.irSession;
  const L = {
    on: false, ready: false, stop: false, api: null,
    jobs: [], pending: new Map(),
    base: null, slot: null, structural: false, outOfSync: false, busy: false, msg: "",
    // following the unit: it announces on/off, block selection and preset changes, but not knob moves, so the running
    // preset is read every pollMs while nothing is queued (reads only; the baseline moves with the editor, so nothing
    // read from the unit is sent back to it)
    follow: true, pollMs: 1000, pollAt: 0, lastBlob: null, editSeq: 0, lastEdit: 0, following: false,
    debug: false,
  };
  window.HXLIVE = L;                                       // for the browser's console

  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const hex = b => Array.from(b.slice(0, 48), x => x.toString(16).padStart(2, "0")).join("") + (b.length > 48 ? "…" : "");
  const show = v => JSON.stringify(v, (k, x) => x instanceof Uint8Array ? (x.length > 40 ? `<${x.length} bytes>` : txtOrHex(x)) : x);
  const txtOrHex = x => /^[\x20-\x7e]*\0?$/.test(String.fromCharCode(...x)) ? String.fromCharCode(...x).replace(/\0$/, "") : hex(x);
  // the wire log: in the browser's console, with HXLIVE.debug = true
  function log(m) { if (L.debug) console.log("[live] " + new Date().toISOString().slice(11, 23) + " " + m); }
  const slotName = n => n == null ? "?" : `${Math.floor(n / 4) + 1}${"ABCD"[n % 4]}`;
  const txt = x => (x instanceof Uint8Array ? new TextDecoder().decode(x) : String(x ?? "")).replace(/\0[\s\S]*$/, "");
  const isPreset = b => b && b.length > 10 && String.fromCharCode(...b.slice(1, 9)) === "l6-helix";

  // ---------- one request with float32 values (flasher.js's encoder takes integers only) ----------
  async function request(api, op, args, typ = 6, acceptWorking = false, quiet = false) {
    const rid = api.id++;
    const body = PRESET.encode(PRESET.M([102, rid], [100, op], [101, args]));
    const msg = new Uint8Array(8 + body.length), v = new DataView(msg.buffer);
    v.setUint16(0, 1, true); v.setUint16(2, typ, true); v.setUint32(4, body.length, true);
    msg.set(body, 8);
    if (!quiet) log(`→ t${typ} op ${op} #${rid} ${hex(body)}`);
    await api.ch.send(msg);
    const end = Date.now() + 15000;
    while (Date.now() < end) {
      const hd = await api.ch.recv(8, 15), hv = new DataView(hd.buffer, hd.byteOffset, 8);
      const t = hv.getUint16(2, true), m = FLASHER.mpDecode(await api.ch.recv(hv.getUint32(4, true), 15));
      if (!quiet || !(m && m[102] === rid)) log(`← t${t} ${show(m)}`);
      if (t !== 4 && m && m[102] === rid) {
        if (m[103] === 1 && !acceptWorking) continue;
        return { status: m[103], result: m[104] };
      }
      if (t === 4 && m && m[106] && m[106][102] === rid) return { status: m[106][103], result: m[106][104] };
    }
    log(`✗ no answer to op ${op} #${rid}`);
    throw new Error(`no answer to live request ${op}`);
  }

  // Notifications (the second connection) pile up while live: take the complete ones off. They go in the debug log
  // (repeats counted, not repeated), which is how changes made on the unit itself were decoded.
  function drainNotes(ch) {
    while (ch && ch.rx.length >= 8) {
      const v = new DataView(ch.rx.buffer, ch.rx.byteOffset, 8), n = v.getUint32(4, true);
      if (ch.rx.length < 8 + n) break;
      let m = null;
      try { m = FLASHER.mpDecode(ch.rx.slice(8, 8 + n)); } catch (e) { /* not msgpack */ }
      const line = `notification t${v.getUint16(2, true)} ${show(m)}`;
      if (line === L.lastNote) L.noteRepeats = (L.noteRepeats || 0) + 1;
      else {
        if (L.noteRepeats) log(`(the notification above came ${L.noteRepeats} more times)`);
        L.noteRepeats = 0; L.lastNote = line; log(line);
      }
      try { onNote(m); } catch (e) { log("notification handling failed: " + e.message); }
      ch.rx = ch.rx.slice(8 + n);
    }
  }

  // ---------- the sessions ----------
  // Live requests run in one long session. Inside it the unit stopped answering ordinary (type 2) requests such as
  // reading a slot (2026-12-08), so the builder's own unit actions and Apply pause it: the live session closes, the
  // action runs in a fresh session exactly as it does without live editing, then the live session opens again.
  function run(fn) {
    return new Promise((resolve, reject) => { L.jobs.push({ fn, resolve, reject }); });
  }
  const usbOpts = () => ({ usb: navigator.usb, log: () => {} });
  // a new session's notification connection can get leftovers of the last session (a notification still on its way
  // when it closed) in place of its open answer: "unexpected notification service answer" (desktop Chrome,
  // 2026-12-12). It fails before anything is sent to the unit, so the session is simply opened again (flasher.js
  // waits 1.5 s between sessions)
  async function session(fn) {
    for (let tries = 1; ; tries++) {
      try { return await originalSession(usbOpts(), fn); }
      catch (e) {
        if (tries >= 3 || !/unexpected notification service answer/.test(e.message)) throw e;
        log(`opening a session: ${e.message}; trying again`);
      }
    }
  }
  function openLive() {
    L.stop = false;
    L.session = session(loop);
    L.session.catch(e => {
      if (L.pausing) return;
      status("Live editing stopped: " + e.message + (typeof usbHint === "function" ? usbHint(e) : ""));
    }).finally(() => { if (!L.pausing) off(true); });
    return L.session;
  }
  let pauseChain = Promise.resolve();
  function paused(fn, what) {
    const go = async () => {
      if (!L.on) return session(fn);
      L.pausing = true; L.ready = false; L.pending.clear(); bar();
      log(`pausing the live session for ${what}`);
      L.stop = true;
      await L.session.catch(() => {});
      let result, error = null;
      try { result = await session(fn); log(`${what}: done`); }
      catch (e) { error = e; log(`${what}: failed: ${e.message}`); }
      L.pausing = false;
      if (L.on) {
        openLive();
        try { await run(afterExternal); }
        catch (e) { status("Couldn't check the unit: " + e.message); }
      }
      if (error) throw error;
      return result;
    };
    const p = pauseChain.then(go, go);
    pauseChain = p.catch(() => {});
    return p;
  }
  async function loop(api) {
    L.api = api;
    try {
      while (!L.stop) {
        const job = L.jobs.shift();
        if (job) {
          try { job.resolve(await job.fn(api)); }
          catch (e) { log("failed: " + e.message); job.reject(e); if (e.code === "gone") throw e; }
          continue;
        }
        if (L.pending.size && L.ready) { await flush(api); continue; }
        if (L.follow && L.ready && !L.structural && Date.now() >= L.pollAt) { L.pollAt = Date.now() + L.pollMs; await follow(api); continue; }
        await api.ch.pump(30);                             // keeps the connection acknowledged and heartbeating
        drainNotes(api.notes);
      }
    } catch (e) {
      log("session ended: " + e.message);
      throw e;
    } finally {
      L.api = null;
      for (const j of L.jobs.splice(0)) j.reject(new Error("Live editing stopped"));
    }
  }

  // what the unit announces (2026-12-08 capture): 39 block selected {98 place}, 49 on/off {59, 98}, 8 then 4 preset
  // selected / loaded {107, 108 index}; 22 with 68:9 a state value {118 id, 119 value} (118:21 edit mode). Knob moves on
  // the unit send nothing, which is why the running preset is also polled.
  function onNote(m) {
    if (!m || !L.follow) return;
    const kind = m[105], d = m[106] && m[106][106];
    if (kind === 49 || kind === 8 || kind === 4) L.pollAt = 0;          // read the unit at once
    if (kind === 39 && d && typeof d[98] === "number" && L.ready && !L.structural) selectPlace(d[98]);
  }
  function selectPlace(pos) {
    const row = pos >= 12 ? 1 : 0, slot = pos - (row ? 12 : 1);
    if (!state.rows[row] || !state.rows[row][slot]) return;
    if (state.sel && state.sel.row === row && state.sel.slot === slot) return;
    state.sel = { row, slot };
    L.following = true;
    try { render(); } finally { L.following = false; }
  }
  const sameVal = (a, b) => typeof a === "number" && typeof b === "number"
    ? Math.fround(a) === Math.fround(b) || (Number.isNaN(a) && Number.isNaN(b)) : JSON.stringify(a) === JSON.stringify(b);
  // what differs between two models' blocks, as log text ([] when they match)
  function blockDiffs(a, b) {
    const out = [];
    for (const [pos, x] of a) {
      const y = b.get(pos);
      if (!y || y.name !== x.name) { out.push(`place ${pos} is ${x.name}`); continue; }
      if (x.on !== y.on) out.push(`place ${pos} ${x.on ? "on" : "off"}`);
      (x.vals || []).forEach((v, i) => { if (!sameVal(v, y.vals[i])) out.push(`place ${pos} knob ${i + 1} ${v}`); });
    }
    for (const pos of b.keys()) if (!a.has(pos)) out.push(`place ${pos} removed`);
    return out;
  }
  // the editor <- changes made on the unit
  async function follow(api) {
    const seq = L.editSeq;
    let cur;
    try { cur = await readCurrent(api, true); } catch (e) { log("following the unit: " + e.message); return; }
    if (!L.ready || L.applying || L.pending.size || seq !== L.editSeq || Date.now() - L.lastEdit < 1500) return;  // try again next time
    const same = L.lastBlob && cur.index === L.slot && cur.blob.length === L.lastBlob.length && cur.blob.every((x, i) => x === L.lastBlob[i]);
    if (same) return;
    L.lastBlob = cur.blob;
    const newPreset = cur.index !== L.slot;
    const u = modelOf(cur.blob);
    const diffs = blockDiffs(u.m.blocks, L.base.blocks);
    if (!newPreset && !u.r.moved && u.m.sig === L.base.sig && !diffs.length) return;   // nothing the editor shows
    if (L.structural || u.r.moved) {
      log(`the unit changed (${newPreset ? "now " + slotName(cur.index) : diffs.join(", ") || "structure"}) while the editor has changes it hasn't applied`);
      L.ready = false; L.outOfSync = true; L.slot = cur.index;
      status(`The unit changed: it runs ${slotName(cur.index)} ${cur.name}. Re-read it, or Apply the editor to it.`);
      return;
    }
    log(newPreset ? `the unit loaded ${slotName(cur.index)} ${cur.name}` : `from the unit: ${diffs.join(", ") || "routing/settings"}`);
    const sel = state.sel, name = state.name;
    L.following = true; L.ready = false;
    try {
      loadFromBlob(cur.blob);
      state.unitSlot = cur.index;
      state.name = newPreset ? cur.name : name;
      if (!newPreset && sel && state.rows[sel.row] && state.rows[sel.row][sel.slot]) state.sel = sel;
      render();
      if (newPreset) ui.cleanSig = editorSig();
      L.base = model(); L.slot = cur.index; L.structural = false; L.why = ""; L.outOfSync = false;
    } finally { L.following = false; L.ready = true; }
    if (newPreset) status(`Live: ${slotName(cur.index)} ${cur.name}`); else bar();
  }

  // ---------- what the editor holds, by unit position (path A 1..9, path B 12..20) ----------
  function model() {
    const t = fwTable(), blocks = new Map();
    state.rows.forEach((row, r) => row.forEach((b, s) => {
      if (!b) return;
      const pos = (r ? 12 : 1) + s, m = byId[b.model], name = fwName(m, b.stereo);
      if (!name || !t || !t[name]) { blocks.set(pos, { name: "?" + b.model }); return; }
      const fwm = t[name];
      blocks.set(pos, { name, vals: fwValues(m, b, fwm), types: fwm[2].map(p => p[1]), n: fwm[2].length,
        on: !!b.enabled, short: isShortLooper(b) });
    }));
    const ctl = b => Object.fromEntries(Object.entries(b.ctl || {}).map(([k, c]) => [k, [c.src, c.min, c.max, c.cc]]));
    const parts = {
      "the blocks": [...blocks].map(([p, x]) => [p, x.name]), "the split": state.split, "the merge": state.merge,
      "the split's settings": state.splitBlock, "the merge's settings": state.mergeBlock,
      "the snapshot": state.snaps.cur, "snapshot names": state.snaps.names, "the firmware choice": state.build,
      "footswitches": state.rows.map(row => row.map(b => b && b.fs)),
      "MIDI bypass": state.rows.map(row => row.map(b => b && b.midiCC)),
      "snapshot bypass": state.rows.map(row => row.map(b => b && b.snapBypass)),
      "controllers": state.rows.map(row => row.map(b => b && ctl(b))),
    };
    const f32 = (k, x) => typeof x === "number" ? Math.fround(x) : x;
    const sigs = Object.fromEntries(Object.entries(parts).map(([k, v]) => [k, JSON.stringify(v, f32)]));
    return { blocks, sig: JSON.stringify(sigs), sigs };
  }
  // the model of a preset blob, without touching the editor: loadFromBlob works on the builder's global state, so it
  // gets a copy for the length of the call (the editor's own objects, which its knobs hold on to, stay as they are)
  function modelOf(blob) {
    const saved = state;
    state = JSON.parse(JSON.stringify(saved));
    try { const r = loadFromBlob(blob); return { m: model(), r }; }
    finally { state = saved; }
  }

  // ---------- editor changes -> the unit ----------
  function onEdit() {
    if (L.following || !L.on || !L.ready || L.applying) return;
    L.editSeq++; L.lastEdit = Date.now();
    const cur = model();
    const notLive = why => { if (!L.structural) log("not live: " + why); L.structural = true; L.why = why; };
    for (const k of Object.keys(cur.sigs)) if (cur.sigs[k] !== L.base.sigs[k]) notLive(`${k} changed`);
    for (const [pos, x] of cur.blocks) {
      const b0 = L.base.blocks.get(pos);
      if (!b0) { notLive(`a block was added at place ${pos}`); continue; }
      if (b0.name !== x.name) { notLive(`the block at place ${pos} is now ${x.name}`); continue; }
      if (x.on !== b0.on) { L.pending.set(pos + ":on", { pos, on: x.on }); b0.on = x.on; log(`queue place ${pos} ${x.on ? "on" : "off"}`); }
      x.vals.forEach((v, i) => {
        const same = typeof v === "number" && typeof b0.vals[i] === "number" ? Math.fround(v) === Math.fround(b0.vals[i]) : v === b0.vals[i];
        if (same || (Number.isNaN(v) && Number.isNaN(b0.vals[i]))) return;
        if (i >= x.n) { notLive(`place ${pos}: its Trails/Mic setting changed`); return; }
        if (x.short) { notLive(`place ${pos}: a looper's knobs`); return; }
        L.pending.set(pos + ":" + i, { pos, i, v, type: x.types[i] });
        b0.vals[i] = v;
      });
    }
    for (const pos of L.base.blocks.keys()) if (!cur.blocks.has(pos)) notLive(`the block at place ${pos} was removed`);
    bar();
  }
  const typed = it => it.type === 1 ? !!it.v : it.type === 2 ? Math.round(+it.v) : PRESET.F(+it.v);
  async function flush(api) {
    const items = [...L.pending.values()];
    L.pending.clear();
    for (const it of items) {
      const r = "on" in it
        ? await request(api, 41, PRESET.M([98, it.pos], [59, !!it.on]))
        : await request(api, 30, PRESET.M([98, it.pos], [29, true], [26, 0], [28, it.i], [119, typed(it)]));
      if (r.status !== 0) { log(`refused: ${show(r)}`); status(`The unit refused a change (place ${it.pos}${"on" in it ? ", on/off" : ", knob " + (it.i + 1)}: ${r.status}).`); }
    }
  }

  // ---------- reading the unit ----------
  async function readCurrent(api, quiet = false) {
    const c = await request(api, 23, null, 6, false, quiet);
    if (c.status !== 0 || !c.result) throw new Error(`the unit didn't say which preset is loaded (${c.status})`);
    const b = await request(api, 22, null, 6, false, quiet);
    if (b.status !== 0 || !isPreset(b.result)) throw new Error(`the unit didn't send its running preset (${b.status})`);
    return { index: c.result[108], name: txt(c.result[109]), blob: b.result };
  }
  // the editor <- the unit's running preset
  async function reread() {
    L.ready = false; L.pending.clear();
    status("Reading the unit…");
    const cur = await run(readCurrent);
    L.lastBlob = cur.blob;
    const r = loadFromBlob(cur.blob);
    if (r.moved) {
      render();
      throw new Error(`${slotName(cur.index)} has blocks in both paths at the same place, which the editor can't show as they are, so it can't be edited live. Send it from the editor once to rearrange it.`);
    }
    state.name = cur.name; state.unitSlot = cur.index;
    L.slot = cur.index;
    render();
    ui.cleanSig = editorSig();
    L.base = model(); L.structural = false; L.why = ""; L.outOfSync = false; L.ready = true;
    log(`baseline ${slotName(cur.index)}: ` + [...L.base.blocks].map(([p, x]) => `${p}:${x.name}${x.on ? "" : "(off)"}`).join(" "));
    status(`Live: ${slotName(cur.index)} ${cur.name}` + (r.unknown ? ` (${r.unknown} block(s) not in the ${BUILDS[state.build]}: check "Your unit runs")` : ""));
  }
  // after Unit presets / Send / IR list ran in the session: does the editor still match what the unit runs?
  async function afterExternal(api) {
    const cur = await readCurrent(api);
    L.lastBlob = cur.blob;
    const u = modelOf(cur.blob);
    const ed = model();
    L.pending.clear();
    if (u.r.moved || cur.index !== state.unitSlot || u.m.sig !== ed.sig) {
      log(`after the builder's action: unit ${slotName(cur.index)}, editor ${slotName(state.unitSlot)}; differs in ` +
          Object.keys(ed.sigs).filter(k => ed.sigs[k] !== u.m.sigs[k]).join(", "));
      L.ready = false; L.outOfSync = true; L.slot = cur.index;
      status(`The unit runs ${slotName(cur.index)} ${cur.name}, not what the editor shows. Re-read it, or Apply the editor to it.`);
      return;
    }
    L.slot = cur.index; L.base = u.m; L.structural = false; L.why = ""; L.outOfSync = false; L.ready = true;
    onEdit();                                              // knob values that differ go over now
    status(`Live: ${slotName(cur.index)} ${cur.name}`);
  }

  // ---------- Apply (structure) and Save ----------
  async function apply() {
    const n = L.slot;
    const r = buildSpec();
    if (!r.spec.blocks.length) { toast("Add at least one block first."); return; }
    if (r.problems.length) { toast(r.problems[0]); return; }
    const all = state.rows.flat().filter(Boolean);
    if (presetLoad(all).load > 100 || all.filter(b => isAmp(byId[b.model])).length > AMP_LIMIT) { toast("Too much for the unit's DSP: take a block out first."); return; }
    if (!await ask(`Write the editor's preset into ${slotName(n)}, replacing what's saved there, and reload it? ` +
                   `The sound stops for a moment. It's built for the ${BUILDS[state.build]}: only do this if your unit runs exactly that.`,
                   APPLY_KEY, "Apply")) return;
    L.applying = true; L.ready = false; L.pending.clear(); bar();
    status(`Writing ${slotName(n)}…`);
    try {
      await paused(async api => {
        let base = await api.presetRead(n);
        if (!isPreset(base)) base = await api.presetRead(0);
        const irs = {};
        if (r.spec.blocks.some(b => fwTable()[b.model][1] === 19)) {
          const l = await api.list();
          for (const e of l) if (e.md5) irs[e.slot] = e.md5;
          keepIrList(l);
        }
        const blob = PRESET.build(base, r.spec, fwTable(), irs);
        let same = false;
        for (let k = 0; k < 3 && !same; k++) {                 // the unit now and then scrambles a write (unitDialog)
          if (k) await sleep(1000);
          await api.presetWrite(n, blob, r.spec.name, sleep);
          const back = await api.presetRead(n);
          same = !!back && back.length === blob.length && back.every((x, i) => x === blob[i]);
        }
        if (!same) throw new Error(`${slotName(n)} read back differently after three writes, so it wasn't loaded. Don't load it on the unit; switch the unit off and on, then try again.`);
        await api.presetLoad(n);
        state.unitSlot = n;                                // before the live session's check of what the unit runs
      }, `writing ${slotName(n)}`);
      ui.cleanSig = editorSig();
      if (L.on) {
        L.base = model(); L.structural = false; L.why = ""; L.outOfSync = false; L.ready = true; L.slot = n;
        status(`Live: ${slotName(n)} ${state.name} (written and reloaded)`);
      }
    } catch (e) {
      status("Apply stopped: " + e.message);
    } finally { L.applying = false; bar(); }
  }
  async function saveSlot() {
    const n = L.slot, name = (state.name || "New Preset").trim();
    const bytes = new TextEncoder().encode(name);
    if (bytes.length > 16) { toast("The preset name can be at most 16 characters."); return; }
    const z = new Uint8Array(bytes.length + 1); z.set(bytes);
    try {
      const r = await run(api => request(api, 71, PRESET.M([107, 0], [108, n], [109, new PRESET.Raw(z)])));
      if (r.status !== 0) throw new Error(`the unit answered ${r.status}`);
      ui.cleanSig = editorSig();
      status(`Saved to ${slotName(n)} ${name}.`);
    } catch (e) { status("Save failed: " + e.message); }
  }

  const APPLY_KEY = "hxlive-apply-noask";
  // A confirm with "Don't show this again" (kept in localStorage under key): resolves true to go ahead
  function ask(text, key, okText) {
    try { if (key && localStorage.getItem(key) === "1") return Promise.resolve(true); } catch (e) { /* no storage */ }
    return new Promise(resolve => {
      const shade = el("div", { id: "hxliveask" });
      const box = el("div", { className: "box" });
      const tick = el("input", { type: "checkbox" });
      const lab = el("label"); lab.append(tick, " Don't show this again");
      const done = ok => {
        if (ok && tick.checked && key) try { localStorage.setItem(key, "1"); } catch (e) { /* no storage */ }
        shade.remove(); document.removeEventListener("keydown", onKey, true); resolve(ok);
      };
      const onKey = e => { if (e.key === "Escape") { e.preventDefault(); done(false); } };
      const no = el("button", { onclick: () => done(false) }, "Cancel");
      const yes = el("button", { className: "warn", onclick: () => done(true) }, okText || "OK");
      const row = el("div", { className: "row" }); row.append(lab, no, yes);
      box.append(el("p", {}, text), row);
      shade.append(box);
      shade.addEventListener("click", e => { if (e.target === shade) done(false); });
      document.addEventListener("keydown", onKey, true);
      document.body.append(shade);
      yes.focus();
    });
  }

  // ---------- on / off ----------
  async function start() {
    if (!fwTable()) { toast(`No model table for the ${BUILDS[state.build]}.`); return; }
    const dirty = state.rows.flat().some(Boolean) && editorSig() !== ui.cleanSig;
    if (dirty && !confirm("Live editing opens the preset running on the unit. What's in the editor now hasn't been sent or saved and will be replaced.")) return;
    L.on = true; L.ready = false; L.jobs.length = 0;
    FLASHER.irSession = (o, fn) => paused(fn, "a builder action");   // the builder's own unit actions
    bar();
    openLive();
    try { await reread(); } catch (e) { status(e.message); if (!L.ready) stop(); }
  }
  function off(ended) {
    L.on = false; L.ready = false; L.stop = true; L.pending.clear();
    FLASHER.irSession = originalSession;
    if (!ended) status("");
    bar();
  }
  function stop() { off(false); }

  // ---------- the bar (outside the builder's #app, which render() replaces) ----------
  const css = document.createElement("style");
  css.textContent = `
  #hxlive { position: fixed; right: 16px; top: 16px; z-index: 50; display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
    max-width: min(760px, calc(100vw - 32px)); padding: 10px 12px; border-radius: 14px; background: rgba(24,26,31,.94); color: #eceef2;
    font: 14px -apple-system, system-ui, sans-serif; box-shadow: 0 8px 28px rgba(0,0,0,.35); }
  #hxlive button { font: inherit; border: 0; border-radius: 9px; padding: 7px 12px; background: #353a45; color: #eceef2; }
  #hxlive button:disabled { opacity: .4; }
  #hxlive .warn { background: #ffb020; color: #1a1205; }
  #hxlive .st { flex: 1 1 220px; min-width: 0; opacity: .9; }
  #hxliveask { position: fixed; inset: 0; z-index: 60; display: flex; align-items: center; justify-content: center; background: rgba(0,0,0,.5); }
  #hxliveask .box { max-width: min(520px, calc(100vw - 32px)); padding: 18px 20px; border-radius: 14px; background: #181a1f; color: #eceef2;
    font: 14px -apple-system, system-ui, sans-serif; box-shadow: 0 8px 28px rgba(0,0,0,.45); }
  #hxliveask p { margin: 0 0 16px; line-height: 1.45; }
  #hxliveask .row { display: flex; gap: 8px; align-items: center; }
  #hxliveask label { flex: 1; opacity: .85; display: flex; gap: 6px; align-items: center; }
  #hxliveask button { font: inherit; border: 0; border-radius: 9px; padding: 7px 14px; background: #353a45; color: #eceef2; }
  #hxliveask .warn { background: #ffb020; color: #1a1205; }
  #hxlive[hidden] { display: none; }
  #hxlive .link { background: none; padding: 7px 4px; text-decoration: underline; opacity: .75; }
  .btn.hxlive-sw.on { background: #ff7a1a; border-color: #ff7a1a; color: #1a1205; font-weight: 700; }`;
  document.head.append(css);
  const el = (tag, attrs, text) => { const e = document.createElement(tag); Object.assign(e, attrs || {}); if (text) e.textContent = text; return e; };
  const root = el("div", { id: "hxlive" });
  // the switch sits in the builder's top bar, beside Send to unit; render() rebuilds the bar, so it's put back each time
  const sw = el("button", { className: "btn hxlive-sw", title: "Edit the preset running on the unit live: knobs and on/off go to the unit as you change them",
    onclick: () => (L.on ? stop() : start()) });
  const st = el("span", { className: "st" });
  const bRe = el("button", { onclick: () => reread().catch(e => status(e.message)) }, "Re-read unit");
  const bApply = el("button", { className: "warn", onclick: apply }, "Apply to unit");
  const bSave = el("button", { onclick: saveSlot });
  const bAsk = el("button", { className: "link", title: "Ask again before Apply to unit writes the slot",
    onclick: () => { try { localStorage.removeItem(APPLY_KEY); } catch (e) { /* no storage */ } bar(); } }, "Show Apply warning again");
  root.append(st, bRe, bApply, bSave, bAsk);
  document.body.append(root);
  function placeSwitch() {
    const tb = document.querySelector("#app .topbar");
    if (tb && sw.parentNode !== tb) tb.append(sw);
  }
  // the bar sits at the top right, just under the builder's top bar (Open, Save, Export): at the bottom it covered some
  // models' knobs (2026-12-12). The top bar's height changes with the window's width and below 980px it scrolls away,
  // so the bar follows its bottom edge
  function placeBar() {
    const tb = document.querySelector("#app .topbar");
    root.style.top = Math.max(0, tb ? tb.getBoundingClientRect().bottom : 0) + 8 + "px";
  }
  addEventListener("scroll", placeBar, { passive: true });
  addEventListener("resize", placeBar);
  function status(m) { L.msg = m; bar(); }
  function bar() {
    sw.textContent = L.on ? "● Live edit" : "○ Live edit";
    sw.classList.toggle("on", L.on);
    let m = L.msg;
    if (L.on && L.ready && L.structural) m = `Not live (${L.why || "structure changed"}): Apply to unit writes and reloads the preset.`;
    st.textContent = m || "";
    root.hidden = !L.on && !m;
    placeBar();
    let skip = false;
    try { skip = localStorage.getItem(APPLY_KEY) === "1"; } catch (e) { /* no storage */ }
    bAsk.hidden = !L.on || !skip;
    const idle = L.on && !L.applying;
    bRe.hidden = !L.on; bRe.disabled = !idle;
    bApply.hidden = !(L.on && (L.structural || L.outOfSync)); bApply.disabled = !idle || L.slot == null;
    bSave.hidden = !L.on; bSave.disabled = !idle || !L.ready || L.structural || L.slot == null;
    bSave.textContent = `Save to ${slotName(L.slot)}`;
  }
  bar();
  placeSwitch();

  // every edit in the builder ends in save(): check it for changes to send
  const builderSave = window.save;
  window.save = function () {
    const r = builderSave.apply(this, arguments);
    try { placeSwitch(); placeBar(); onEdit(); } catch (e) { console.error(e); }
    return r;
  };
})();
