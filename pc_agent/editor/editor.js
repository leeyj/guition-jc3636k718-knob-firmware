// Settings editor for desk_agent config.json. Plain JS; talks to the host through `api`
// (pywebview js_api today; the same calls can be provided by the Rust host later).
"use strict";

let api = null;            // window.pywebview.api
let cfg = null;            // config object being edited (unknown fields are kept as-is)
let info = {};             // glyphs, defaults, limits from the host
let curSet = 0;            // set shown in the main panel
let curSlot = 0;           // slot shown selected in the preview
let dirty = false;
let iconTarget = null;     // slot object the icon dialog edits

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const c of kids) if (c != null) e.append(c);
  return e;
};
const glyph = (code) => {
  const n = parseInt(code || "", 16);
  return Number.isFinite(n) ? String.fromCodePoint(n) : "";
};

const FAV = [
  ["E7A7", "실행 취소"], ["E7A6", "다시 실행"], ["E8C8", "복사"], ["E77F", "붙여넣기"], ["E8C6", "자르기"],
  ["E74E", "저장"], ["E722", "카메라"], ["E721", "찾기"], ["E8DD", "굵게"], ["E8D2", "글꼴"],
  ["E710", "더하기"], ["E738", "빼기"], ["E74D", "삭제"], ["E71C", "필터"], ["E790", "팔레트"],
  ["E713", "설정"], ["E720", "마이크"], ["E74F", "음소거"], ["E768", "재생"], ["E72B", "뒤로"],
  ["E72A", "앞으로"], ["E8A7", "새 창"], ["E7C3", "페이지"], ["E8A5", "문서"], ["E70F", "편집"],
  ["E77B", "사람"], ["E715", "메일"], ["E787", "달력"], ["E8B3", "전체 선택"], ["E8E4", "왼쪽 정렬"],
  ["E8E3", "가운데 정렬"], ["E8E2", "오른쪽 정렬"], ["E70E", "위"], ["E70D", "아래"], ["E8A9", "간격"],
];

// ---------- status / dirty ----------
function setStatus(text, kind = "") {
  const s = $("status");
  s.textContent = text;
  s.className = "status " + kind;
}
function markDirty() {
  if (!dirty) { dirty = true; api.set_dirty(true); }
  $("btn-save").disabled = false;
  setStatus("저장 안 함");
  validateSoon();
  previewSoon();
}
function debounce(fn, ms) {
  let t = 0;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
const validateSoon = debounce(async () => {
  const err = await api.check(cfg);
  if (err) setStatus(err, "bad");
  else if (dirty) setStatus("저장 안 함");
}, 250);
const previewSoon = debounce(renderPreview, 250);

// ---------- number fields: empty = inherit ----------
function bindNum(input, obj, key, inherit) {
  input.value = obj && obj[key] !== undefined ? obj[key] : "";
  input.placeholder = inherit === undefined ? "" : String(inherit);
  input.max = String(info.ms_max);
}

// timing that a level inherits from above
function topTiming() {
  const kt = cfg.key_timing || {};
  return { hold_ms: kt.hold_ms ?? info.defaults.hold_ms, gap_ms: kt.gap_ms ?? info.defaults.gap_ms };
}
function setTiming(st) {
  const t = topTiming(), kt = st.key_timing || {};
  return { hold_ms: kt.hold_ms ?? t.hold_ms, gap_ms: kt.gap_ms ?? t.gap_ms };
}

// ---------- global ----------
function renderGlobal() {
  $("g-hotkey").value = cfg.hotkey || "";
  $("g-hotkey").oninput = () => { cfg.hotkey = $("g-hotkey").value.trim(); checkHotkey(); markDirty(); };
  $("g-idle").value = cfg.idle_close_s ?? 3;
  $("g-idle").oninput = () => { cfg.idle_close_s = Number($("g-idle").value); markDirty(); };
  $("g-size").value = cfg.size_px ?? 300;
  $("g-size").oninput = () => { cfg.size_px = Number($("g-size").value); markDirty(); };
  const kt = () => (cfg.key_timing ||= {});
  const tidy = () => { if (cfg.key_timing && !Object.keys(cfg.key_timing).length) delete cfg.key_timing; };
  bindNum($("g-hold"), cfg.key_timing, "hold_ms", info.defaults.hold_ms);
  $("g-hold").oninput = wrapObj($("g-hold"), kt, "hold_ms", tidy);
  bindNum($("g-gap"), cfg.key_timing, "gap_ms", info.defaults.gap_ms);
  $("g-gap").oninput = wrapObj($("g-gap"), kt, "gap_ms", tidy);
  checkHotkey();
}
// oninput for timing fields: getObj creates the key_timing object on first use
function wrapObj(input, getObj, key, tidy) {
  return () => {
    const o = getObj();
    const v = input.value.trim();
    if (v === "") delete o[key]; else o[key] = Number(v);
    tidy && tidy();
    markDirty();
    renderInherit();
  };
}
async function checkHotkey() {
  const err = await api.check_hotkey($("g-hotkey").value.trim());
  $("g-hotkey-err").textContent = err;
  $("g-hotkey").classList.toggle("bad", !!err);
}

// ---------- sets ----------
function renderSets() {
  const ol = $("sets");
  ol.replaceChildren();
  cfg.sets.forEach((st, i) => {
    const li = el("li", { class: i === curSet ? "cur" : "", onclick: () => { curSet = i; curSlot = 0; renderAll(); } },
      el("span", { class: "name", text: st.name || "(이름 없음)" }),
      i === 0 ? el("span", { class: "tag", text: "처음" }) : null,
      el("span", { class: "count", text: String((st.slots || []).length) }),
      el("button", { class: "icon-only", title: "위로", text: "▲", onclick: (e) => { e.stopPropagation(); moveSet(i, -1); } }),
      el("button", { class: "icon-only", title: "아래로", text: "▼", onclick: (e) => { e.stopPropagation(); moveSet(i, 1); } }),
      el("button", { class: "icon-only danger", title: "세트 삭제", text: "✕", onclick: (e) => { e.stopPropagation(); delSet(i); } }),
    );
    ol.append(li);
  });
}
function moveSet(i, d) {
  const j = i + d;
  if (j < 0 || j >= cfg.sets.length) return;
  [cfg.sets[i], cfg.sets[j]] = [cfg.sets[j], cfg.sets[i]];
  if (curSet === i) curSet = j; else if (curSet === j) curSet = i;
  markDirty(); renderAll();
}
function delSet(i) {
  if (cfg.sets.length <= 1) { setStatus("세트는 하나 이상 있어야 함", "bad"); return; }
  if (!confirm(`'${cfg.sets[i].name}' 세트를 지울까요?`)) return;
  cfg.sets.splice(i, 1);
  curSet = Math.min(curSet, cfg.sets.length - 1);
  curSlot = 0;
  markDirty(); renderAll();
}
function addSet() {
  cfg.sets.push({ name: "새 세트", slots: [{ label: "실행 취소", icon: "E7A7", keys: "ctrl+z" }] });
  curSet = cfg.sets.length - 1; curSlot = 0;
  markDirty(); renderAll();
  $("s-name").select();
}

// ---------- set panel ----------
function renderSetHead() {
  const st = cfg.sets[curSet];
  $("s-name").value = st.name || "";
  $("s-name").oninput = () => { st.name = $("s-name").value; markDirty(); renderSets(); };
  const kt = () => (st.key_timing ||= {});
  const tidy = () => { if (st.key_timing && !Object.keys(st.key_timing).length) delete st.key_timing; };
  const t = topTiming();
  bindNum($("s-hold"), st.key_timing, "hold_ms", t.hold_ms);
  $("s-hold").oninput = wrapObj($("s-hold"), kt, "hold_ms", tidy);
  bindNum($("s-gap"), st.key_timing, "gap_ms", t.gap_ms);
  $("s-gap").oninput = wrapObj($("s-gap"), kt, "gap_ms", tidy);
}
// placeholders show what an empty field inherits
function renderInherit() {
  const t = topTiming();
  $("g-hold").placeholder = String(info.defaults.hold_ms);
  $("g-gap").placeholder = String(info.defaults.gap_ms);
  $("s-hold").placeholder = String(t.hold_ms);
  $("s-gap").placeholder = String(t.gap_ms);
  const st = cfg.sets[curSet], s = setTiming(st);
  document.querySelectorAll("#slots input[data-k=hold_ms]").forEach((i) => (i.placeholder = String(s.hold_ms)));
  document.querySelectorAll("#slots input[data-k=gap_ms]").forEach((i) => (i.placeholder = String(s.gap_ms)));
}

function renderSlots() {
  const st = cfg.sets[curSet];
  const ol = $("slots");
  ol.replaceChildren();
  st.slots.forEach((s, i) => {
    const keyIn = el("input", { class: "mono", spellcheck: "false" });
    keyIn.value = s.keys || "";
    const keyErr = el("small", { class: "err" });
    const checkKeys = debounce(async () => {
      const err = await api.check_keys(keyIn.value);
      keyErr.textContent = err;
      keyIn.classList.toggle("bad", !!err);
    }, 200);
    keyIn.oninput = () => { s.keys = keyIn.value.trim(); checkKeys(); markDirty(); };
    checkKeys();

    const label = el("input");
    label.value = s.label || "";
    label.oninput = () => { s.label = label.value; markDirty(); };

    const num = (k) => {
      const n = el("input", { type: "number", min: "0", max: String(info.ms_max), step: "10", "data-k": k });
      n.value = s[k] !== undefined ? s[k] : "";
      n.oninput = () => {
        const v = n.value.trim();
        if (v === "") delete s[k]; else s[k] = Number(v);
        markDirty();
      };
      return n;
    };

    const li = el("li", { class: i === curSlot ? "sel" : "" },
      el("div", { class: "order" },
        el("button", { class: "icon-only", title: "위로", text: "▲", onclick: () => moveSlot(i, -1) }),
        el("button", { class: "icon-only", title: "아래로", text: "▼", onclick: () => moveSlot(i, 1) })),
      el("button", { class: "glyph-btn", title: s.icon ? s.icon : "아이콘 고르기", text: glyph(s.icon) || "·",
        onclick: () => openIcons(s) }),
      label,
      el("div", { class: "keycell" },
        el("div", { class: "keyrow" }, keyIn,
          el("button", { class: "rec", title: "눌러서 녹화, 끝 = 다시 누름", text: "녹화",
            onclick: (e) => toggleRec(e.currentTarget, keyIn, false) })),
        keyErr),
      num("hold_ms"),
      num("gap_ms"),
      el("button", { class: "icon-only danger", title: "칸 삭제", text: "✕", onclick: () => delSlot(i) }),
    );
    li.addEventListener("focusin", () => selectSlot(i));
    li.addEventListener("click", () => selectSlot(i));
    ol.append(li);
  });
  $("btn-add-slot").disabled = st.slots.length >= info.slots_max;
  renderInherit();
}
function selectSlot(i) {
  if (curSlot === i) return;
  curSlot = i;
  document.querySelectorAll("#slots li").forEach((li, j) => li.classList.toggle("sel", j === i));
  previewSoon();
}
function moveSlot(i, d) {
  const sl = cfg.sets[curSet].slots, j = i + d;
  if (j < 0 || j >= sl.length) return;
  [sl[i], sl[j]] = [sl[j], sl[i]];
  curSlot = j;
  markDirty(); renderSlots();
}
function delSlot(i) {
  const sl = cfg.sets[curSet].slots;
  if (sl.length <= 1) { setStatus("칸은 하나 이상 있어야 함", "bad"); return; }
  sl.splice(i, 1);
  curSlot = Math.min(curSlot, sl.length - 1);
  markDirty(); renderSlots(); renderSets();
}
function addSlot() {
  const sl = cfg.sets[curSet].slots;
  if (sl.length >= info.slots_max) return;
  sl.push({ label: "새 칸", icon: "", keys: "" });
  curSlot = sl.length - 1;
  markDirty(); renderSlots(); renderSets();
  const inputs = $("slots").lastElementChild.querySelectorAll("input");
  inputs[0].select();
}

// ---------- key recording ----------
const MOD_CODES = { ControlLeft: "ctrl", ControlRight: "ctrl", ShiftLeft: "shift", ShiftRight: "shift",
  AltLeft: "alt", AltRight: "alt", MetaLeft: "win", MetaRight: "win" };
const NAMED = { Space: "space", Enter: "enter", NumpadEnter: "enter", Tab: "tab", Escape: "esc",
  Backspace: "backspace", Delete: "delete", Insert: "insert", Home: "home", End: "end",
  PageUp: "pgup", PageDown: "pgdn", ArrowLeft: "left", ArrowUp: "up", ArrowRight: "right", ArrowDown: "down",
  ContextMenu: "apps", Equal: "=", Minus: "-", Comma: "comma", Period: ".", Slash: "/", Semicolon: ";",
  Quote: "'", BracketLeft: "[", BracketRight: "]", Backslash: "\\", Backquote: "`" };
function keyName(code) {
  if (NAMED[code]) return NAMED[code];
  let m = /^Key([A-Z])$/.exec(code); if (m) return m[1].toLowerCase();
  m = /^Digit(\d)$/.exec(code); if (m) return m[1];
  m = /^F(\d{1,2})$/.exec(code); if (m && +m[1] <= 24) return "f" + m[1];
  return null;
}
let rec = null; // {btn, input, single, chords, lone}
function toggleRec(btn, input, single) {
  if (rec) { const same = rec.btn === btn; stopRec(); if (same) return; }
  rec = { btn, input, single, chords: [], lone: null };
  btn.classList.add("on"); btn.textContent = "끝";
  input.value = ""; input.placeholder = single ? "단축키를 누르세요" : "키를 차례로 누르고 '끝'";
}
function stopRec() {
  if (!rec) return;
  const r = rec; rec = null;
  r.btn.classList.remove("on"); r.btn.textContent = "녹화"; r.input.placeholder = "";
  if (r.chords.length) {
    r.input.value = r.single ? r.chords[0] : r.chords.join(",");
    r.input.dispatchEvent(new Event("input"));
  } else {
    r.input.dispatchEvent(new Event("input"));
  }
}
function heldMods(e) {
  const m = [];
  if (e.ctrlKey) m.push("ctrl");
  if (e.shiftKey) m.push("shift");
  if (e.altKey) m.push("alt");
  if (e.metaKey) m.push("win");
  return m;
}
window.addEventListener("keydown", (e) => {
  if (!rec) return;
  e.preventDefault(); e.stopPropagation();
  if (e.repeat) return;
  const mod = MOD_CODES[e.code];
  if (mod) {
    rec.lone = heldMods(e).length === 1 ? mod : null; // only this modifier is down
    return;
  }
  rec.lone = null;
  const name = keyName(e.code);
  if (!name) { setStatus(`지원 안 하는 키: ${e.code}`, "bad"); return; }
  const chord = [...heldMods(e), name].join("+");
  rec.chords.push(chord);
  rec.input.value = rec.chords.join(",");
  if (rec.single) stopRec();
}, true);
window.addEventListener("keyup", (e) => {
  if (!rec) return;
  e.preventDefault(); e.stopPropagation();
  const mod = MOD_CODES[e.code];
  if (mod && rec.lone === mod && !rec.single) { // modifier pressed and released alone, e.g. ribbon "alt"
    rec.chords.push(mod);
    rec.input.value = rec.chords.join(",");
  }
  rec.lone = null;
}, true);

// ---------- icon dialog ----------
function glyphButton(code, name) {
  return el("button", { type: "button", title: code, "data-code": code, onclick: () => pickIcon(code) },
    el("span", { class: "g", text: glyph(code) }),
    name ? el("span", { class: "n", text: name }) : el("span", { class: "c", text: code }));
}
function buildIcons() {
  $("icon-fav").replaceChildren(...FAV.map(([c, n]) => glyphButton(c, n)));
  $("icon-all").replaceChildren(...info.glyphs.map((c) => glyphButton(c)));
  $("icon-count").textContent = `(${info.glyphs.length})`;
  $("icon-q").oninput = () => {
    const q = $("icon-q").value.trim().toUpperCase();
    for (const b of $("icon-all").children) b.hidden = q && !b.dataset.code.includes(q);
  };
  $("icon-dlg").addEventListener("close", () => {
    if ($("icon-dlg").returnValue === "none" && iconTarget) { iconTarget.icon = ""; markDirty(); renderSlots(); }
    iconTarget = null;
  });
}
function openIcons(slot) {
  iconTarget = slot;
  document.querySelectorAll(".glyphs button").forEach((b) => b.classList.toggle("cur", b.dataset.code === slot.icon));
  $("icon-q").value = "";
  $("icon-q").dispatchEvent(new Event("input"));
  $("icon-dlg").returnValue = "";
  $("icon-dlg").showModal();
  $("icon-q").focus();
}
function pickIcon(code) {
  if (iconTarget) { iconTarget.icon = code; markDirty(); renderSlots(); }
  $("icon-dlg").close("picked");
}

// ---------- preview ----------
async function renderPreview() {
  const r = await api.preview(cfg, curSet, curSlot);
  if (r.ok) { $("pv").src = r.url; $("pv-err").textContent = ""; }
  else { $("pv").removeAttribute("src"); $("pv-err").textContent = r.error; }
}

// ---------- load / save ----------
function renderAll() {
  renderGlobal(); renderSets(); renderSetHead(); renderSlots(); previewSoon();
}
async function load() {
  const r = await api.get();
  if (!r.ok) { setStatus("불러오기 실패: " + r.error, "bad"); return; }
  cfg = r.cfg;
  info = { glyphs: r.glyphs, defaults: r.defaults, slots_max: r.slots_max, ms_max: r.ms_max };
  curSet = Math.min(curSet, cfg.sets.length - 1);
  curSlot = 0;
  dirty = false; api.set_dirty(false);
  $("btn-save").disabled = true;
  renderAll();
  if (r.error) setStatus("지금 파일에 문제: " + r.error, "bad");
  else setStatus("불러옴");
  $("status").title = r.path;
}
async function save() {
  stopRec();
  const err = await api.check(cfg);
  if (err) { setStatus(err, "bad"); return; }
  const r = await api.save(cfg);
  if (!r.ok) { setStatus(r.error, "bad"); return; }
  dirty = false;
  $("btn-save").disabled = true;
  setStatus("저장함 — 실행 중인 agent 에 1초 안에 반영", "ok");
}

window.addEventListener("pywebviewready", async () => {
  api = window.pywebview.api;
  $("btn-save").onclick = save;
  $("btn-reload").onclick = () => { if (!dirty || confirm("고친 것을 버리고 다시 불러올까요?")) load(); };
  $("btn-add-set").onclick = addSet;
  $("btn-add-slot").onclick = addSlot;
  document.querySelector("[data-rec=hotkey]").onclick = (e) => toggleRec(e.currentTarget, $("g-hotkey"), true);
  document.addEventListener("keydown", (e) => {
    if (!rec && e.ctrlKey && e.code === "KeyS") { e.preventDefault(); if (!$("btn-save").disabled) save(); }
  });
  await load();
  buildIcons();
});
