"use strict";

// ------------------------------------------------------------ helpers
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const views = ["upload", "setup", "progress", "result"];
const EVENTS = [
  ["lift_start", "Leg lift starts", "front knee starts to rise"],
  ["peak_lift", "Leg lift peak", "front knee at its highest"],
  ["foot_strike", "Foot strike", "front foot lands"],
  ["release", "Release", "ball leaves the hand"],
];
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { localStorage.setItem(k, JSON.stringify(v)); },
};
let current = null;      // analysis being shown
let pollTimer = null;

function show(name) {
  views.forEach((v) => $(`#view-${v}`).classList.toggle("hidden", v !== name));
  window.scrollTo(0, 0);
}

async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    let msg = data.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("; ");
    throw new Error(msg || `Request failed (${res.status})`);
  }
  return data;
}

const fileUrl = (id, name, extra = "") => `/api/analyses/${id}/files/${name}${extra}`;
const fmtDate = (iso) => new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
const fmtHeight = (inches) => `${Math.floor(inches / 12)}'${Math.round(inches % 12)}"`;

function segValue(id) { return $(`#${id} button.on`)?.dataset.v ?? null; }
function setSeg(id, v) { $$(`#${id} button`).forEach((b) => b.classList.toggle("on", b.dataset.v === String(v))); }
$$(".seg").forEach((seg) => seg.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  setSeg(seg.id, b.dataset.v);
  seg.classList.remove("need");
  seg.dispatchEvent(new Event("change"));
}));

function chip(text, hl = false) {
  const s = document.createElement("span");
  s.className = "chip" + (hl ? " hl" : "");
  s.textContent = text;
  return s;
}

// ------------------------------------------------------------ history
async function loadHistory() {
  const items = await api("GET", "/api/analyses").catch(() => []);
  const ul = $("#history");
  ul.innerHTML = "";
  if (!items.length) {
    ul.innerHTML = '<li class="empty">Nothing yet</li>';
  }
  const players = new Set();
  for (const it of items) {
    if (it.player) players.add(it.player);
    const li = document.createElement("li");
    li.dataset.id = it.id;
    li.classList.toggle("active", current && current.id === it.id);
    const status = { uploaded: "Not analyzed", queued: "Waiting", running: "Analyzing…", error: "Error", done: "" }[it.status] || "";
    li.innerHTML = `<img alt="" src="${fileUrl(it.id, "poster.jpg")}"><div style="min-width:0"><div class="h-name"></div><div class="h-sub"></div></div>`;
    li.querySelector(".h-name").textContent = it.player || it.filename || "Pitch";
    li.querySelector(".h-sub").textContent = fmtDate(it.created) + (status ? ` · ${status}` : "");
    li.addEventListener("click", () => { location.hash = `#/a/${it.id}`; });
    ul.appendChild(li);
  }
  $("#players").innerHTML = "";
  players.forEach((p) => { const o = document.createElement("option"); o.value = p; $("#players").appendChild(o); });
}

// ------------------------------------------------------------ upload
const drop = $("#drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => { if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });
$("#file").addEventListener("change", (e) => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; });

function upload(file) {
  const status = $("#upload-status");
  status.classList.remove("hidden");
  status.textContent = `Uploading ${file.name}…`;
  const form = new FormData();
  form.append("file", file);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/analyses");
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const pct = Math.round((100 * e.loaded) / e.total);
    status.textContent = pct < 100 ? `Uploading ${file.name}… ${pct}%` : "Reading the video…";
  };
  xhr.onload = () => {
    let data = {};
    try { data = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status >= 300) {
      status.textContent = data.detail || "Upload failed.";
      return;
    }
    status.classList.add("hidden");
    loadHistory();
    location.hash = `#/a/${data.id}`;
  };
  xhr.onerror = () => { status.textContent = "Upload failed. Is the app still running?"; };
  xhr.send(form);
}

// ------------------------------------------------------------ setup
(function fillHeightSelects() {
  for (let f = 4; f <= 7; f++) $("#h-ft").add(new Option(f, f));
  for (let i = 0; i <= 11; i++) $("#h-in").add(new Option(i, i));
})();
$("#height-unit").addEventListener("change", () => {
  const cm = segValue("height-unit") === "cm";
  const inches = readHeight();
  $("#height-ftin").classList.toggle("hidden", cm);
  $("#height-cm").classList.toggle("hidden", !cm);
  if (inches) writeHeight(inches);
  store.set("pa.unit", cm ? "cm" : "ftin");
});

function readHeight() {
  if (segValue("height-unit") === "cm") {
    const cm = parseFloat($("#h-cm").value);
    return cm ? cm / 2.54 : null;
  }
  return Number($("#h-ft").value) * 12 + Number($("#h-in").value);
}
function writeHeight(inches) {
  let ft = Math.floor(inches / 12), inch = Math.round(inches - ft * 12);
  if (inch === 12) { ft += 1; inch = 0; }
  $("#h-ft").value = Math.min(7, Math.max(4, ft));
  $("#h-in").value = inch;
  $("#h-cm").value = Math.round(inches * 2.54);
}

// Remember each player's height and hand.
$("#player").addEventListener("change", () => {
  const p = store.get("pa.players", {})[$("#player").value.trim()];
  if (p) { writeHeight(p.height_in); setSeg("throws", p.throws); }
});

function openSetup(a, error = null) {
  show("setup");
  const p = a.probe;
  const opts = a.options || {};
  $("#setup-file").textContent = a.filename;
  const v = $("#setup-video");
  v.src = fileUrl(a.id, "preview.mp4");
  const chips = $("#setup-chips");
  chips.innerHTML = "";
  chips.append(chip(`${p.duration_s.toFixed(1)} s`), chip(`${p.frames} frames`), chip(`${Math.round(p.fps)} fps file`),
    chip(p.orientation), ...(p.slow_motion ? [chip("slow motion", true)] : []));

  // Defaults: this analysis's last options, else this player's, else last used.
  const unit = store.get("pa.unit", "ftin");
  setSeg("height-unit", unit);
  $("#height-ftin").classList.toggle("hidden", unit === "cm");
  $("#height-cm").classList.toggle("hidden", unit !== "cm");
  const last = store.get("pa.last", {});
  const player = opts.player ?? a.player ?? "";
  const known = store.get("pa.players", {})[player] || {};
  $("#player").value = player;
  writeHeight(opts.height_in ?? known.height_in ?? last.height_in ?? 72);
  setSeg("throws", opts.throws ?? known.throws ?? "auto");

  let cap = opts.capture_fps;
  if (cap === undefined || cap === null) cap = p.slow_motion ? (last.slowmo_fps ?? null) : "";
  if (a.options && a.options.capture_fps === null) cap = "";
  setSeg("capture", cap === null ? "__none__" : cap === "" ? "" : String(Math.round(cap)));
  $("#capture").classList.remove("need");
  $("#capture-hint").textContent = p.slow_motion
    ? "This is an iPhone slow-motion clip. Check Settings → Camera → Record Slo-mo for 120 or 240."
    : `Plays at normal speed (${Math.round(p.fps)} fps). If it was filmed in slow motion on another phone, pick its rate.`;

  setSeg("speed", opts.speed == null ? "auto" : String(opts.speed));
  $("#freeze").checked = (opts.freeze_s ?? 1) > 0;

  const err = $("#setup-error");
  err.classList.toggle("hidden", !error);
  err.textContent = error || "";
  $("#run-btn").textContent = a.summary ? "Re-run analysis" : "Analyze pitch";
}

$("#setup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const a = current;
  const err = $("#setup-error");
  err.classList.add("hidden");
  const height = readHeight();
  if (!height || height < 36 || height > 96) {
    err.textContent = "Enter the pitcher's height.";
    err.classList.remove("hidden");
    return;
  }
  const cap = segValue("capture");
  if (cap === null) {
    $("#capture").classList.add("need");
    err.textContent = "Pick the slow-motion rate so the timing is right.";
    err.classList.remove("hidden");
    return;
  }
  const speed = segValue("speed");
  const prev = a.options || {};
  const body = {
    player: $("#player").value.trim() || null,
    height_in: Math.round(height * 10) / 10,
    throws: segValue("throws"),
    capture_fps: cap ? Number(cap) : null,
    speed: speed === "auto" ? null : Number(speed),
    freeze_s: $("#freeze").checked ? 1 : 0,
    lift_start: prev.lift_start ?? null,
    peak_lift: prev.peak_lift ?? null,
    foot_strike: prev.foot_strike ?? null,
    release: prev.release ?? null,
  };
  // Remember for next time.
  const last = store.get("pa.last", {});
  store.set("pa.last", { ...last, height_in: body.height_in, ...(cap ? { slowmo_fps: Number(cap) } : {}) });
  if (body.player) {
    const players = store.get("pa.players", {});
    players[body.player] = { height_in: body.height_in, throws: body.throws };
    store.set("pa.players", players);
  }
  await startRun(a.id, body);
});

async function startRun(id, body) {
  try {
    current = await api("POST", `/api/analyses/${id}/run`, body);
    openProgress(current);
    loadHistory();
  } catch (e) {
    const err = $("#setup-error");
    if (!$("#view-setup").classList.contains("hidden")) {
      err.textContent = e.message;
      err.classList.remove("hidden");
    } else {
      alert(e.message);
    }
  }
}

// ------------------------------------------------------------ progress
function openProgress(a) {
  show("progress");
  $("#progress-title").textContent = `Analyzing ${a.player || a.filename}…`;
  updateProgress(a);
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const m = await api("GET", `/api/analyses/${a.id}`);
      current = m;
      if (m.status === "done" || m.status === "error") {
        clearInterval(pollTimer);
        loadHistory();
        route();
      } else {
        updateProgress(m);
      }
    } catch { /* keep trying */ }
  }, 1000);
}

function updateProgress(a) {
  $("#progress-stage").textContent = a.status === "queued" ? "Waiting for another analysis to finish…" : (a.stage || "Starting");
  $("#progress-bar").style.width = `${Math.round((a.progress || 0) * 100)}%`;
}

// ------------------------------------------------------------ results
function openResult(a) {
  show("result");
  const s = a.summary;
  const v = `?v=${encodeURIComponent(a.finished || a.created)}`;
  $("#result-date").textContent = `${fmtDate(a.created)} · ${a.filename}`;
  $("#result-title").textContent = a.player || "Breakdown";
  const chips = $("#result-chips");
  chips.innerHTML = "";
  const hand = s.throws === "R" ? "Right-handed" : "Left-handed";
  const view = { side: "Side view", behind: "Filmed from behind", front: "Filmed from the front", angled: "Angled view" }[s.camera_view];
  chips.append(chip(hand + (s.throws_detected ? " (detected)" : "")), chip(view, s.camera_view !== "side"),
    chip(fmtHeight(s.height_in)), chip(s.capture_fps ? `${s.capture_fps} fps slow-mo` : `${Math.round(s.fps)} fps`));

  const notes = $("#result-notes");
  notes.innerHTML = "";
  for (const n of s.notes) {
    const d = document.createElement("div");
    d.className = "note";
    d.textContent = n;
    notes.appendChild(d);
  }

  $("#result-video").src = fileUrl(a.id, s.files.video) + v;
  $("#key-frames").src = fileUrl(a.id, s.files.key_frames) + v;
  $("#dl-video").href = fileUrl(a.id, s.files.video, "?download=1");
  $("#dl-csv").href = fileUrl(a.id, s.files.frames_csv, "?download=1");
  $("#dl-json").href = fileUrl(a.id, s.files.metrics, "?download=1");

  fillChecks("#checks-fs", s.checks.filter((c) => c.moment === "fs"));
  fillChecks("#checks-rel", s.checks.filter((c) => c.moment === "release"));
  const t = $("#tempo");
  t.innerHTML = "";
  for (const [k, label] of [["lift_to_peak", "Lift to peak"], ["peak_to_foot_strike", "Peak to foot strike"],
    ["foot_strike_to_release", "Foot strike to release"], ["lift_to_release", "Lift to release"]]) {
    const span = s.tempo[k];
    const val = span.seconds != null ? `${span.seconds.toFixed(2)} s` : `${span.frames} frames`;
    const tr = t.insertRow();
    tr.insertCell().textContent = label;
    const c = tr.insertCell(); c.className = "v"; c.textContent = val;
  }
  if (!s.tempo.lift_to_peak.seconds && s.slow_motion) {
    const tr = t.insertRow();
    const c = tr.insertCell(); c.colSpan = 2; c.className = "hint";
    c.textContent = "Set the slow-motion rate (Change options) to see seconds.";
  }

  $("#fix-panel").classList.add("hidden");
  $("#fix-btn").classList.remove("hidden");
}

function fillChecks(sel, checks) {
  const t = $(sel);
  t.innerHTML = "";
  for (const c of checks) {
    const tr = t.insertRow();
    if (c.low_confidence_for_angle) {
      tr.className = "low";
      tr.title = "The camera angle is poor for this measurement. Film from the other angle to trust it.";
    }
    const name = tr.insertCell();
    const dot = document.createElement("span");
    dot.className = "dot " + (c.low_confidence_for_angle ? "" : c.status);
    name.append(dot, c.label);
    const v = tr.insertCell(); v.className = "v"; v.textContent = c.display;
    const g = tr.insertCell(); g.className = "g"; g.textContent = c.guide;
  }
}

$("#edit-btn").addEventListener("click", () => openSetup(current));
$("#delete-btn").addEventListener("click", async () => {
  const name = current.player || current.filename;
  if (!confirm(`Delete this analysis of ${name}? The video and results are removed from this computer.`)) return;
  try {
    await api("DELETE", `/api/analyses/${current.id}`);
    current = null;
    location.hash = "#/";
    loadHistory();
  } catch (e) { alert(e.message); }
});

// ------------------------------------------------------------ fix key moments
const fixVideo = $("#fix-video");
const fixSlider = $("#fix-slider");
let fixFps = 30;

function curFrame() { return Math.max(0, Math.min(Number(fixSlider.max), Math.floor(fixVideo.currentTime * fixFps + 1e-3))); }
function seekFrame(f) {
  f = Math.max(0, Math.min(Number(fixSlider.max), f));
  fixVideo.currentTime = (f + 0.5) / fixFps;
  fixSlider.value = f;
  $("#fix-frame").textContent = f;
}
fixVideo.addEventListener("seeked", () => { const f = curFrame(); fixSlider.value = f; $("#fix-frame").textContent = f; });
fixSlider.addEventListener("input", () => seekFrame(Number(fixSlider.value)));
$$(".scrub button").forEach((b) => b.addEventListener("click", () => seekFrame(curFrame() + Number(b.dataset.step))));

$("#fix-btn").addEventListener("click", () => {
  const a = current, s = a.summary;
  fixFps = a.probe.fps;
  fixSlider.max = s.n_frames - 1;
  fixVideo.src = fileUrl(a.id, "preview.mp4");
  const rows = $("#fix-rows");
  rows.innerHTML = "";
  for (const [key, label, help] of EVENTS) {
    const div = document.createElement("div");
    div.className = "fix-row";
    div.dataset.key = key;
    div.innerHTML = `<div class="name"></div>
      <input type="number" min="0" max="${s.n_frames - 1}" step="1">
      <button type="button" class="btn small use">Use this frame</button>
      <button type="button" class="btn small go">Go to</button>`;
    div.querySelector(".name").innerHTML = `${label}<small>${help}${s.events_auto[key] ? "" : " · set by hand"}</small>`;
    const input = div.querySelector("input");
    input.value = s.events[key];
    const mark = () => div.classList.toggle("changed", Number(input.value) !== s.events[key]);
    input.addEventListener("input", mark);
    div.querySelector(".use").addEventListener("click", () => { input.value = curFrame(); mark(); });
    div.querySelector(".go").addEventListener("click", () => seekFrame(Number(input.value)));
    rows.appendChild(div);
  }
  $("#fix-panel").classList.remove("hidden");
  $("#fix-btn").classList.add("hidden");
  fixVideo.addEventListener("loadedmetadata", () => seekFrame(s.events.foot_strike), { once: true });
});

$("#fix-run").addEventListener("click", () => {
  const a = current, s = a.summary, prev = a.options || {};
  const body = { ...prev };
  for (const row of $$(".fix-row")) {
    const key = row.dataset.key;
    const val = Number(row.querySelector("input").value);
    const changed = val !== s.events[key];
    body[key] = changed || prev[key] != null ? val : null;
  }
  startRun(a.id, body);
});
$("#fix-reset").addEventListener("click", () => {
  const body = { ...(current.options || {}) };
  for (const [key] of EVENTS) body[key] = null;
  startRun(current.id, body);
});

// ------------------------------------------------------------ routing
async function route() {
  clearInterval(pollTimer);
  const m = location.hash.match(/^#\/a\/([0-9a-f]{12})/);
  if (!m) {
    current = null;
    show("upload");
    $$("#history li").forEach((li) => li.classList.remove("active"));
    return;
  }
  try {
    current = await api("GET", `/api/analyses/${m[1]}`);
  } catch {
    location.hash = "#/";
    return;
  }
  $$("#history li").forEach((li) => li.classList.toggle("active", li.dataset.id === current.id));
  const a = current;
  if (a.status === "queued" || a.status === "running") openProgress(a);
  else if (a.status === "done") openResult(a);
  else openSetup(a, a.status === "error" ? `The analysis failed: ${a.error}` : null);
}

$("#new-btn").addEventListener("click", () => { location.hash = "#/"; });
window.addEventListener("hashchange", route);
loadHistory().then(route);
