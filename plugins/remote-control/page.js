"use strict";
// The remote: talks to server.py over one WebSocket (protocol in its docstring) and
// draws what state() says. Effect and every plugin that describes its controls
// ("ui", see plugins/README.md) are drawn by the same code, so a new plugin shows
// up here without a change to this page.

const $ = (id) => document.getElementById(id);
const TOKEN_KEY = "lumea-token", THEME_KEY = "lumea-page-theme";
const GITHUB = "https://github.com/ugurcandede/Lumea";
const EFFECTS_WITH_COLOR = ["breathe"];          // effects that animate the picked colour; the others ignore it
let ws, state = null, info = null, pcName = "", paired = false, retry = 0, retryTimer = null;

// No pinch / double-tap zoom, even where the viewport meta is ignored (iOS).
for (const ev of ["gesturestart", "gesturechange"]) document.addEventListener(ev, (e) => e.preventDefault());
document.addEventListener("touchmove", (e) => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });
document.addEventListener("wheel", (e) => { if (e.ctrlKey) e.preventDefault(); }, { passive: false });

// ---------- helpers ----------

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c != null));
  return node;
}
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
function load(key) { try { return localStorage.getItem(key); } catch { return null; } }
function save(key, v) { try { v ? localStorage.setItem(key, v) : localStorage.removeItem(key); } catch {} }

// Dragging fires far more often than the lights can follow: send the newest value
// at most every `ms`, and always the last one.
function throttled(ms, fn) {
  let last = 0, timer = null, pending = null;
  return (...args) => {
    pending = args;
    const wait = last + ms - Date.now();
    if (wait <= 0) { last = Date.now(); fn(...pending); pending = null; }
    else if (!timer) timer = setTimeout(() => { timer = null; last = Date.now(); if (pending) fn(...pending); pending = null; }, wait);
  };
}

// Controls being dragged: incoming state must not move them under the finger.
const busy = new Set();
function hold(key) { busy.add(key); }
function release(key) { setTimeout(() => busy.delete(key), 300); }   // let the app's echo settle first

let toastTimer;
function toast(text) {
  $("toast").textContent = text; $("toast").classList.add("show");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => $("toast").classList.remove("show"), 2500);
}
function banner(text) { $("banner").hidden = !text; $("banner").textContent = text || ""; }
function show(which) { $("pair").hidden = which !== "pair"; $("app").hidden = which !== "app"; }

// A question in a sheet: resolves to the input's text (or true) on OK, null on cancel.
function ask({ title, text = "", ok, value = null, danger = false }) {
  const dlg = $("ask"), input = $("ask-input");
  $("ask-title").textContent = title; $("ask-text").textContent = text; $("ask-text").hidden = !text;
  $("ask-ok").textContent = ok; $("ask-ok").classList.toggle("danger", danger);
  input.hidden = value === null; input.value = value ?? "";
  dlg.returnValue = "";
  dlg.showModal();
  (value === null ? dlg.querySelector("button[value='']") : input).focus();   // destructive: Cancel first
  if (value !== null) input.select();
  return new Promise((resolve) => dlg.addEventListener("close", () => {
    const yes = dlg.returnValue === "ok"; dlg.returnValue = "";
    resolve(yes ? (value === null ? true : input.value.trim()) : null);
  }, { once: true }));
}
// Enter in the field means OK (the form's default button would be Cancel, the first one).
$("ask-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("ask").close("ok"); } });
// closedby="any" (click outside closes) where the browser doesn't do it yet (Safari).
if (!("closedBy" in HTMLDialogElement.prototype)) {
  for (const dlg of document.querySelectorAll("dialog[closedby='any']")) {
    const outside = (e) => { const r = dlg.getBoundingClientRect(); return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom; };
    let pressedOutside = false;
    dlg.addEventListener("pointerdown", (e) => { pressedOutside = outside(e); });
    dlg.addEventListener("pointerup", (e) => { if (pressedOutside && outside(e)) dlg.close(); });
  }
}

// ---------- connection ----------

function connect(first) {
  clearTimeout(retryTimer);
  ws = new WebSocket(`ws://${location.host}`);            // same port as this page
  ws.onopen = () => { retry = 0; ws.send(JSON.stringify(first)); };
  ws.onmessage = (e) => onMessage(JSON.parse(e.data));
  ws.onclose = () => {
    if (!paired) return;                                   // the pairing screen handles itself
    banner("Connection lost. Reconnecting…");
    retryTimer = setTimeout(reconnect, Math.min(1000 * 2 ** retry++, 10000));
  };
}
function reconnect() { connect({ type: "hello", token: load(TOKEN_KEY) }); }
// A phone suspends the page in the background: on coming back, don't wait out the backoff.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && paired && ws && ws.readyState === WebSocket.CLOSED) { retry = 0; reconnect(); }
});

function onMessage(m) {
  if (m.type === "welcome") {
    if (m.token) save(TOKEN_KEY, m.token);
    paired = true; pcName = m.name;
    $("pc-name").textContent = m.name; document.title = `${m.name} · Lumea`;
    show("app"); banner(null);
  } else if (m.type === "denied") {
    paired = false; save(TOKEN_KEY, null);
    show("pair"); $("pair-msg").textContent = m.reason; $("pin").value = ""; $("pin").focus();
  } else if (m.type === "state") {
    state = m.state; render();
  } else if (m.type === "info") {
    info = m; renderPeers(); if (state) renderSettings();
  } else if (m.type === "frame") {
    // Frames are sent at most every 100 ms: the last can land after the effect ended.
    if (state && (state.effect || state.live)) $("preview").style.background = m.color;
  } else if (m.type === "error") {
    toast(m.message);
  }
}

function cmd(name, ...args) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "cmd", name, args }));
}

// ---------- rendering ----------

// Rebuild a list only when what it shows changed, so focus and scroll survive the
// state that arrives on every change.
const drawn = {};
function changed(key, data) {
  const json = JSON.stringify(data);
  if (drawn[key] === json) return false;
  drawn[key] = json; return true;
}

function chip(label, on, onClick, disabled = false) {
  return el("button", { type: "button", className: "chip", textContent: label, disabled, onclick: onClick,
                        ariaPressed: String(!!on) });
}

function segment(box, current, onPick) {
  box.replaceChildren(...["auto", "light", "dark"].map((m) =>
    el("button", { type: "button", textContent: cap(m), ariaPressed: String(m === current), onclick: () => onPick(m) })));
}

function render() {
  const s = state;
  const sections = [effectSection(s), ...pluginSections(s)];
  const driver = sections.find((x) => x.ui.live);
  $("summary").textContent = s.summary + (s.live ? ` · ${s.live}` : "");
  const p = $("power"); p.ariaPressed = String(s.power); p.querySelector("span").textContent = s.power ? "On" : "Off";
  if (!driver && !s.live) $("preview").style.background = scaled(s.color, s.brightness);
  $("preview").style.opacity = s.power ? 1 : 0.3;          // off: the colour is kept, not shown

  // colour: targets, wheel, presets, brightness
  const live = s.devices.filter((d) => d.kind === "usb" || d.connected);
  if (changed("targets", [s.target, live.map((d) => [d.id, d.name])])) {
    const picked = Array.isArray(s.target) ? s.target : [];   // chips toggle; several devices edit together
    $("targets").replaceChildren(
      chip("All", s.target === "all", () => cmd("set_target", s.target === "all" ? null : "all")),
      ...live.map((d) => chip(d.name, picked.includes(d.id), () =>
        cmd("set_target", picked.includes(d.id) ? picked.filter((id) => id !== d.id) : [...picked, d.id]))));
    targetEdges();
  }
  const wasHidden = $("editor").hidden;
  $("editor").hidden = !s.editable; $("no-editor").hidden = s.editable;
  if (!busy.has("wheel")) wheel.setColor(s.color);
  else if (wasHidden) wheel.redraw();
  // Something drives the lights without the picked colour: say so on the wheel.
  const ignores = (driver && !driver.ui.uses_color) || (!driver && s.live);
  const who = driver ? (driver.key === "effect" ? cap(s.effect) : s.live || driver.ui.label) : s.live;
  $("wheel").classList.toggle("muted", !!ignores);
  $("wheel-note").hidden = !ignores;
  $("wheel-note").textContent = ignores ? `${who} doesn't use the picked color. Turn it off to pick one.` : "";
  presets(s.presets);
  setRange($("brightness"), s.brightness, "%", "brightness");

  renderSections(sections);
  renderDevices(s);
  renderSettings();
}

// One line of chips that scrolls sideways: the mouse wheel scrolls it too (until an
// end, then the page), and its edges fade where more chips hide.
function strip(box) {
  const edges = () => {
    box.classList.toggle("more-left", box.scrollLeft > 1);
    box.classList.toggle("more-right", box.scrollLeft + box.clientWidth < box.scrollWidth - 1);
  };
  box.addEventListener("scroll", edges, { passive: true });
  new ResizeObserver(edges).observe(box);
  box.addEventListener("wheel", (e) => {
    if (e.ctrlKey || !e.deltaY) return;
    const before = box.scrollLeft;
    box.scrollLeft += e.deltaY;
    if (box.scrollLeft !== before) e.preventDefault();
  }, { passive: false });
  return edges;
}
const targetEdges = strip($("targets"));

// ---------- sections: Effect and the plugins, drawn from a "ui" description ----------

function effectSection(s) {
  const controls = [{ type: "choice", command: "set_effect", value: s.effect,
                      options: [[null, "Off"], ...s.effects.map((e) => [e, cap(e)])] }];
  if (s.effect) controls.push({ type: "range", label: "Speed", command: "set_effect_speed", min: 1, max: 100, value: s.effect_speed, unit: "%" });
  return { key: "effect", prefix: "", ui: { label: "Effect", live: !!s.effect, uses_color: EFFECTS_WITH_COLOR.includes(s.effect), controls } };
}

function pluginSections(s) {
  return Object.entries(s.plugins)
    .filter(([, p]) => p && typeof p.ui === "object" && Array.isArray(p.ui.controls))
    .map(([name, p]) => ({ key: "plugin:" + name, prefix: name + ".", ui: p.ui }))
    .sort((a, b) => String(a.ui.label).localeCompare(String(b.ui.label)));
}

const built = new Map();                                    // section key -> {shape, node, updates}
const tuneOpen = new Set();                                 // sections whose Settings are open

function renderSections(sections) {
  const box = $("sections"), keep = new Set();
  sections.forEach((sec, i) => {
    keep.add(sec.key);
    // Its shape: everything but the values. Same shape: update in place (a slider
    // being dragged stays put); another shape: build it anew.
    const shape = JSON.stringify(sec.ui, (k, v) => (["value", "values", "mark"].includes(k) ? undefined : v));
    let b = built.get(sec.key);
    if (!b || b.shape !== shape) {
      const node = buildSection(sec);
      if (b) b.node.replaceWith(node.node);
      b = { shape, ...node }; built.set(sec.key, b);
    }
    if (box.children[i] !== b.node) box.insertBefore(b.node, box.children[i] || null);
    b.node.querySelector(".live-dot").hidden = !sec.ui.live;
    const all = [...sec.ui.controls, ...(sec.ui.settings || [])];
    all.forEach((c, j) => b.updates[j]?.(c));
  });
  for (const [key, b] of built) if (!keep.has(key)) { b.node.remove(); built.delete(key); }
}

function buildSection(sec) {
  const { ui } = sec, updates = [];
  const node = el("section", { className: "section", ariaLabel: ui.label },
    el("div", { className: "section-head" }, el("h2", { textContent: ui.label }), el("span", { className: "live-dot", textContent: "On" })));
  for (const c of ui.controls) { const [n, u] = control(sec, c); node.append(n); updates.push(u); }
  const settings = ui.settings || [];
  if (settings.length) {
    const list = el("div", { className: "ctl-list" });
    for (const c of settings) { const [n, u] = control(sec, c); list.append(n); updates.push(u); }
    const tune = el("details", { className: "tune", open: tuneOpen.has(sec.key) },
      el("summary", {}, "Settings", svgIcon('<path d="m7 10 5 5 5-5"/>')), list);
    tune.addEventListener("toggle", () => { tune.open ? tuneOpen.add(sec.key) : tuneOpen.delete(sec.key); });
    node.append(tune);
  }
  return { node, updates };
}

function svgIcon(paths) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); s.innerHTML = paths;
  return s;
}

const fmt = (v, c) => `${c.signed && v > 0 ? "+" : ""}${v}${c.unit || ""}`;

// One control: [its node, update(c) for a new value]. Types: choice, range, interval,
// stepper, colors, toggle, button, text (plugins/README.md, "Remote control").
function control(sec, c) {
  const name = sec.prefix + c.command, args = c.args || [];
  const key = `${sec.key}:${c.label || c.command}`;
  const row = (cls, ...kids) => el("div", { className: "ctl " + cls, title: c.hint || "" },
                                   c.label ? el("span", { className: "label", textContent: c.label }) : null, ...kids);
  switch (c.type) {
    case "choice": {
      const box = el("div", { className: "chips", role: "group", ariaLabel: c.label || sec.ui.label });
      const chips = c.options.map(([value, text]) => {
        const b = chip(text, false, () => cmd(name, ...args, value));
        b.dataset.value = JSON.stringify(value); return b;
      });
      box.append(...chips);
      const update = (n) => chips.forEach((b) => { b.ariaPressed = String(b.dataset.value === JSON.stringify(n.value)); b.disabled = !!n.disabled; });
      if (!c.label) return [box, update];
      const r = row("choice", box); return [r, update];
    }
    case "range": {
      const input = el("input", { type: "range", min: c.min, max: c.max, step: c.step || 1, ariaLabel: c.label });
      const out = el("output");
      const send = throttled(80, (v) => cmd(name, ...args, v));
      input.addEventListener("input", () => { hold(key); paintRange(input, out, input.value, c.unit); send(Number(input.value)); });
      input.addEventListener("change", () => release(key));
      return [row("range", input, out), (n) => { input.disabled = !!n.disabled; setRange(input, n.value, n.unit, key, out); }];
    }
    case "interval": return interval(c, name, args, key, row);
    case "stepper": {
      const out = el("output");
      let value = c.value;
      const down = el("button", { type: "button", className: "btn small", textContent: "−", ariaLabel: `Less ${c.label || ""}`.trim(),
                                  onclick: () => cmd(name, ...args, value - c.step) });
      const up = el("button", { type: "button", className: "btn small", textContent: "+", ariaLabel: `More ${c.label || ""}`.trim(),
                                onclick: () => cmd(name, ...args, value + c.step) });
      const r = row("stepper", el("div", { className: "stepper" }, down, out, up));
      return [r, (n) => {
        value = n.value; out.textContent = fmt(n.value, n);
        down.disabled = n.disabled || n.value - n.step < n.min; up.disabled = n.disabled || n.value + n.step > n.max;
      }];
    }
    case "colors": {
      const inputs = c.names.map((label, i) => {
        const input = el("input", { type: "color", ariaLabel: `${c.label || ""} ${label}`.trim() });
        const send = throttled(80, (v) => cmd(name, ...args, i, v));
        input.addEventListener("input", () => { hold(`${key}:${i}`); send(input.value); });
        input.addEventListener("change", () => release(`${key}:${i}`));
        return input;
      });
      const r = row("colors-row", el("div", { className: "colors" },
        ...inputs.map((input, i) => el("label", { className: "color-pick" }, input, c.names[i]))));
      return [r, (n) => n.values.forEach((v, i) => { if (inputs[i] && !busy.has(`${key}:${i}`)) inputs[i].value = v; })];
    }
    case "toggle": {
      const input = el("input", { type: "checkbox", ariaLabel: c.label, onchange: () => cmd(name, ...args, input.checked) });
      const r = row("toggle", el("span"), el("label", { className: "switch" }, input, el("span")));
      return [r, (n) => { input.checked = !!n.value; input.disabled = !!n.disabled; }];
    }
    case "button": {
      const b = el("button", { type: "button", className: "btn small", textContent: c.label, onclick: () => cmd(name, ...args) });
      const r = el("div", { className: "ctl button" }, el("span"),
                   el("div", { className: "button-line" }, b, c.hint ? el("span", { className: "note", textContent: c.hint }) : null));
      return [r, (n) => { b.disabled = !!n.disabled; }];
    }
    case "text": {
      const v = el("span", { className: "value" });
      return [row("text", v), (n) => { v.textContent = n.value; }];
    }
    default:                                                // a type this page doesn't know (a newer plugin)
      return [el("span", { hidden: true }), () => {}];
  }
}

// Two handles on one bar, like the app's: two native range inputs laid over one
// track. Dragging one past the other pushes it along, as the plugin does (`gap`).
function interval(c, name, args, key, row) {
  const box = el("div", { className: "interval" });
  const inputs = ["low", "high"].map((which) => {
    const input = el("input", { type: "range", min: c.min, max: c.max, step: c.step || 1,
                                ariaLabel: `${cap(which)} ${(c.label || "limit").toLowerCase()}` });
    const send = throttled(80, (v) => cmd(name, ...args, which, v));
    input.addEventListener("input", () => {
      hold(key);
      const [lo, hi] = inputs, gap = c.gap || 0, min = Number(c.min), max = Number(c.max);
      if (which === "low") { lo.value = Math.min(lo.value, max - gap); hi.value = Math.max(hi.value, Number(lo.value) + gap); }
      else { hi.value = Math.max(hi.value, min + gap); lo.value = Math.min(lo.value, Number(hi.value) - gap); }
      paint(c.unit);
      send(Number(input.value));
    });
    input.addEventListener("change", () => release(key));
    return input;
  });
  const mark = el("span", { className: "mark", title: "Now" });
  const out = el("output");
  box.append(el("span", { className: "bar" }), mark, ...inputs);
  const pct = (v) => (v - c.min) / (c.max - c.min);
  function paint(unit = "") {
    const [lo, hi] = inputs.map((i) => Number(i.value));
    box.style.setProperty("--lo", pct(lo)); box.style.setProperty("--hi", pct(hi));
    inputs[0].style.zIndex = pct(lo) > 0.5 ? 2 : 1;        // the low handle on top once it's pushed right
    inputs.forEach((i) => i.setAttribute("aria-valuetext", `${i.value}${unit}`));
    out.textContent = `${lo}–${hi}${unit}`;
  }
  return [row("range", box, out), (n) => {
    mark.hidden = n.mark == null;
    if (n.mark != null) { box.style.setProperty("--mark", Math.min(1, Math.max(0, pct(n.mark)))); mark.title = `Now ${Math.round(n.mark)}${n.unit || ""}`; }
    inputs.forEach((i) => (i.disabled = !!n.disabled));
    if (busy.has(key)) return;
    inputs[0].value = n.value[0]; inputs[1].value = n.value[1]; paint(n.unit);
  }];
}

function paintRange(input, out, value, unit = "") {
  input.style.setProperty("--attr-min", input.min || 0);
  input.style.setProperty("--attr-max", input.max || 100);
  input.style.setProperty("--control-value", value);
  const text = `${value}${unit}`;
  input.setAttribute("aria-valuetext", text);
  if (out) out.textContent = text;
}

function setRange(input, value, unit, key, out = $(input.id + "-v")) {
  if (busy.has(key)) return;
  input.value = value; paintRange(input, out, value, unit);
}

// ---------- devices ----------

function renderDevices(s) {
  $("scan").disabled = s.scanning; $("scan").textContent = s.scanning ? "Scanning…" : "Scan";
  $("link").disabled = !s.link; $("link").textContent = s.link === "disconnect" ? "Disconnect" : "Connect";
  $("status").textContent = s.status;
  if (!changed("devices", s.devices)) return;
  const usb = s.devices.filter((d) => d.kind === "usb"), ble = s.devices.filter((d) => d.kind !== "usb");
  const group = (title, list, empty) => el("div", {}, el("h2", { textContent: title }),
    el("div", { className: "device-list" }, ...(list.length ? list.map(deviceRow) : [el("p", { className: "empty-row", textContent: empty })])));
  $("devices").replaceChildren(
    group("Bluetooth strips", ble, "No strips yet. Scan to find the ones nearby."),
    usb.length ? group("USB", usb) : null);
}

function deviceRow(d) {
  const check = el("input", { type: "checkbox", checked: d.checked, disabled: !d.selectable,
                              ariaLabel: `Control ${d.name}`, onchange: () => {
                                cmd("set_checked", d.id, check.checked);
                                drawn.devices = null;          // redraw from the next state, even if the app refused
                              } });
  const status = d.kind === "usb" ? "USB" : d.connected ? "Connected" : d.in_range ? "Offline" : "Not in range";
  const row = el("div", { className: "device" + (d.kind === "usb" || d.in_range ? "" : " stale") },
    check,
    el("div", { className: "name" }, el("b", { textContent: d.name }),
       el("small", { className: d.connected && d.kind === "ble" ? "ok" : "", textContent: status })));
  if (d.kind === "ble") {
    row.append(iconBtn('<path d="M4 20h4L19 9l-4-4L4 16z"/>', `Rename ${d.name}`, () => rename(d)),
               iconBtn('<path d="M4 7h16M10 7V4h4v3M6 7l1 13h10l1-13"/>', `Forget ${d.name}`, () => forget(d)));
  }
  return row;
}

function iconBtn(paths, label, onClick) {
  return el("button", { type: "button", className: "icon-btn", ariaLabel: label, title: label, onclick: onClick }, svgIcon(paths));
}

async function rename(d) {
  const name = await ask({ title: `Rename "${d.name}"`, text: "Leave it empty for the strip's own name.", ok: "Save", value: d.name });
  if (name !== null && name !== d.name) cmd("rename", d.id, name);
}

async function forget(d) {
  if (await ask({ title: `Forget "${d.name}"?`, text: "It comes back on the next scan that finds it.", ok: "Forget", danger: true }))
    cmd("forget", d.id);
}

// ---------- settings ----------

function renderSettings() {
  const s = state;
  if (!s) return;
  $("set-pc").textContent = pcName;
  $("set-addr").textContent = location.host;
  $("set-browsers").textContent = info ? info.browsers : "–";
  if (changed("app-theme", s.theme)) segment($("app-theme"), s.theme, (m) => cmd("set_theme", m));
  $("tray-color").checked = !!s.tray_color_icon;
  updateRow(s.update);
  const dev = s.version.startsWith("dev");
  $("version-link").textContent = dev ? s.version : "v" + s.version;
  $("version-link").href = dev ? `${GITHUB}/commits/master` : `${GITHUB}/releases/tag/v${s.version}`;
}

// Settings › About › Updates, as the desktop row shows it (ui.py _render_update_row).
function updateRow(u) {
  let label = "Check now", enabled = true, action = () => cmd("check_updates"), msg = u.note;
  if (u.checking) { msg = "Checking…"; enabled = false; }
  else if (u.latest) {
    const v = u.latest;
    if (u.state === "updating") { msg = `Updating to v${v}… Lumea restarts when it's done.`; label = "Updating…"; enabled = false; }
    else if (u.state === "failed") { msg = `Updating to v${v} failed.`; label = "Retry"; action = () => cmd("install_update"); }
    else if (u.state === "not_in_brew_yet") { msg = `v${v} isn't in Homebrew yet. Try again in a few minutes.`; label = "Retry"; action = () => cmd("install_update"); }
    else if (u.can_install) { msg = `v${v} is available.`; label = "Update now"; action = () => cmd("install_update"); }
    else { msg = `v${v} is available on the release page.`; label = "Open"; action = () => window.open(`${GITHUB}/releases/tag/v${v}`, "_blank"); }
  }
  $("upd-text").textContent = msg; Object.assign($("upd-btn"), { textContent: label, disabled: !enabled, onclick: action });
}

function renderPeers() {
  const peers = (info && info.peers) || [];
  $("pc").disabled = !peers.length; $("switch-pc").hidden = !peers.length;
  const here = el("a", { href: "#", textContent: pcName, onclick: (e) => { e.preventDefault(); $("pcs-dialog").close(); } },
                  el("small", { textContent: "this one" }));
  $("pcs").replaceChildren(here, ...peers.map((p) =>
    el("a", { href: p.url, textContent: p.name }, el("small", { textContent: new URL(p.url).host }))));
}

function applyPageTheme() {
  const t = load(THEME_KEY) || "auto";
  if (t === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  segment($("page-theme"), t, (m) => { save(THEME_KEY, m === "auto" ? null : m); applyPageTheme(); });
}
window.addEventListener("storage", (e) => { if (e.key === THEME_KEY) applyPageTheme(); });

// ---------- presets ----------

function presets(list) {
  const box = $("presets");
  if (box.children.length !== list.length) {
    box.replaceChildren(...list.map((_, i) => {
      const b = el("button", { type: "button", className: "preset" });
      let timer;                                            // hold (or right-click) = save, tap = apply
      const saveHere = () => { cmd("save_preset", i); toast(`Saved to slot ${i + 1}`); navigator.vibrate?.(20); };
      b.onpointerdown = (e) => { if (e.button === 0) timer = setTimeout(() => { timer = null; saveHere(); }, 600); };
      b.onpointerup = (e) => { if (e.button === 0 && timer) { clearTimeout(timer); timer = null; cmd("apply_preset", i); } };
      b.onpointerleave = b.onpointercancel = () => { clearTimeout(timer); timer = null; };
      b.oncontextmenu = (e) => { e.preventDefault(); if (e.pointerType !== "touch") saveHere(); };
      b.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); cmd(e.shiftKey ? "save_preset" : "apply_preset", i); } };
      return b;
    }));
  }
  list.forEach((c, i) => {
    const b = box.children[i];
    b.style.background = c; b.ariaLabel = `Preset ${i + 1}, ${c}`; b.title = c;
  });
}

// ---------- colour maths ----------

function hexToRgb(h) { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; }
function rgbToHex(r, g, b) { return "#" + [r, g, b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join(""); }
function scaled(hex, pct) { return rgbToHex(...hexToRgb(hex).map((c) => c * pct / 100)); }
function hsvToRgb(h, s, v) {                              // h 0..360, s/v 0..1
  const f = (n) => { const k = (n + h / 60) % 6; return v - v * s * Math.max(0, Math.min(k, 4 - k, 1)); };
  return [f(5) * 255, f(3) * 255, f(1) * 255];
}
function rgbToHs(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), d = max - Math.min(r, g, b);
  let h = 0;
  if (d) h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [(h * 60 + 360) % 360, max ? d / max : 0];
}

// ---------- colour wheel: hue round the rim, saturation from the centre out ----------

const wheel = (() => {
  const canvas = $("wheel"), ctx = canvas.getContext("2d");
  let size = 0, image = null, hue = 0, sat = 0;          // full value: darkness is the Brightness slider's job

  function paint() {
    const css = canvas.clientWidth, dpr = window.devicePixelRatio || 1, px = Math.round(css * dpr);
    if (!px) return;                                       // hidden (another tab, or nothing to edit)
    if (px !== size) {                                     // (re)build the wheel image only on resize
      size = canvas.width = canvas.height = px;
      image = ctx.createImageData(px, px);
      const r = px / 2;
      for (let y = 0; y < px; y++) for (let x = 0; x < px; x++) {
        const dx = x - r, dy = y - r, d = Math.hypot(dx, dy), i = (y * px + x) * 4;
        if (d > r) continue;
        const [R, G, B] = hsvToRgb((Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360, d / r, 1);
        image.data.set([R, G, B, d > r - 1 ? (r - d) * 255 : 255], i);
      }
    }
    ctx.putImageData(image, 0, 0);
    const r = size / 2, a = hue * Math.PI / 180, x = r + Math.cos(a) * sat * r, y = r + Math.sin(a) * sat * r;
    ctx.lineWidth = 3 * dpr;
    ctx.beginPath(); ctx.arc(x, y, size * 0.045, 0, 2 * Math.PI);
    ctx.strokeStyle = "#fff"; ctx.stroke();
    ctx.beginPath(); ctx.arc(x, y, size * 0.045 + ctx.lineWidth, 0, 2 * Math.PI);
    ctx.strokeStyle = "rgba(0,0,0,.35)"; ctx.lineWidth /= 2; ctx.stroke();
  }

  const send = throttled(80, (hex) => cmd("set_color", hex));
  function pick(e) {
    const box = canvas.getBoundingClientRect(), r = box.width / 2;
    const dx = e.clientX - box.left - r, dy = e.clientY - box.top - r;
    hue = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360; sat = Math.min(1, Math.hypot(dx, dy) / r);
    paint(); send(rgbToHex(...hsvToRgb(hue, sat, 1)));
  }
  canvas.addEventListener("pointerdown", (e) => { hold("wheel"); canvas.setPointerCapture(e.pointerId); pick(e); });
  canvas.addEventListener("pointermove", (e) => { if (canvas.hasPointerCapture(e.pointerId)) pick(e); });
  canvas.addEventListener("pointerup", () => release("wheel"));
  canvas.addEventListener("pointercancel", () => release("wheel"));
  new ResizeObserver(() => paint()).observe(canvas);

  return {
    redraw: paint,
    setColor(hex) { [hue, sat] = rgbToHs(...hexToRgb(hex)); paint(); },
  };
})();

// ---------- controls ----------

{
  const b = $("brightness"), send = throttled(80, (v) => cmd("set_brightness", v));
  b.addEventListener("input", () => { hold("brightness"); paintRange(b, $("brightness-v"), b.value, "%"); send(Number(b.value)); });
  b.addEventListener("change", () => release("brightness"));
}
$("power").onclick = () => state && cmd("set_power", !state.power);
$("pc").onclick = $("switch-pc").onclick = () => $("pcs-dialog").showModal();
$("scan").onclick = () => cmd("scan");
$("link").onclick = () => cmd("link");
$("tray-color").onchange = (e) => cmd("set_tray_color_icon", e.target.checked);
$("unpair").onclick = async () => {
  if (!await ask({ title: "Unpair this browser?", text: "It will need the PIN again.", ok: "Unpair", danger: true })) return;
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "unpair" }));
  save(TOKEN_KEY, null); paired = false; ws && ws.close(); banner(null);
  show("pair"); $("pair-msg").textContent = "";
};

function goTab(tab) {
  document.querySelectorAll(".tabs button").forEach((x) => {
    if (x.dataset.tab === tab) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current");
  });
  for (const t of ["color", "devices", "settings"]) $("tab-" + t).hidden = t !== tab;
  if (tab === "color") wheel.redraw();
  $("main").scrollTop = 0;
}
document.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => goTab(b.dataset.tab)));
document.querySelectorAll("[data-go]").forEach((b) => (b.onclick = () => goTab(b.dataset.go)));

// What the panel's list of paired browsers calls this one: "Chrome on Android".
function browserName() {
  const ua = navigator.userAgent;
  const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\/|FxiOS/.test(ua) ? "Firefox"
    : /Chrome\/|CriOS/.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "Browser";
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? "Android"
    : /Mac OS X/.test(ua) ? "Mac" : /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}
function pairWith(pin) { $("pair-msg").textContent = ""; connect({ type: "pair", pin: pin.replace(/\D/g, ""), name: browserName() }); }
$("pair-form").onsubmit = (e) => { e.preventDefault(); pairWith($("pin").value); };
$("pin").addEventListener("input", () => { if ($("pin").value.replace(/\D/g, "").length === 6) pairWith($("pin").value); });

// ---------- start ----------

applyPageTheme();
// The QR carries ?pin=…: pair with it, then drop it from the address bar.
const urlPin = new URLSearchParams(location.search).get("pin");
if (urlPin) history.replaceState(null, "", location.pathname);
// A scanned QR wins over a stored token: after "Reset pairings" the old token is void,
// and the new QR is how the browser gets back in.
const token = load(TOKEN_KEY);
if (urlPin) { show("pair"); pairWith(urlPin); }
else if (token) { paired = true; show("app"); banner("Connecting…"); connect({ type: "hello", token }); }
else { show("pair"); $("pin").focus(); }
