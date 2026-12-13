/* QazaqGeo Quest — интерфейс в браузере.
 * Вся логика (вопросы, проверка ответов, баллы, статистика) выполняется на Python.
 * Этот файл только показывает данные и отправляет действия пользователя на сервер.
 */
"use strict";

const app = document.getElementById("app");
const state = { boot: null, map: null, game: null, result: null, lastPlaceId: null, bootAt: 0 };
const CAT_COLORS = { nature: "var(--c-nature)", history: "var(--c-history)", culture: "var(--c-culture)",
  economy: "var(--c-economy)", space: "var(--c-space)", geography: "var(--c-geography)" };

// Значки тем для маркеров на карте (рисуются в квадрате 12×12 с центром в 0,0)
const CAT_GLYPHS = {
  nature: "M-5 4L-1.5-3.2L.9 .8L2.6-1.4L5 4Z",                                                   // горы
  history: "M-5-1.8L0-5L5-1.8ZM-4.2-.9h1.8v4h-1.8ZM-.9-.9h1.8v4h-1.8ZM2.4-.9h1.8v4h-1.8ZM-5 3.6h10V5h-10Z", // колонны
  culture: "M0-5.2L1.5-1.5L5.2 0L1.5 1.5L0 5.2L-1.5 1.5L-5.2 0L-1.5-1.5Z",                   // орнамент-звезда
  economy: "M-5 5V-.6L-2 1.4V-.6L1 1.4V-4.4h2.6V5Z",                                             // завод
  space: "M0-5.6C2.6-3.2 2.6 0 1.6 2.6H-1.6C-2.6 0-2.6-3.2 0-5.6ZM-1.6 2.6L-3.4 4.8H-.8ZM1.6 2.6L3.4 4.8H.8Z", // ракета
  geography: "M0-5A5 5 0 1 1 0 5A5 5 0 1 1 0-5ZM0-2.4A2.4 2.4 0 1 0 0 2.4A2.4 2.4 0 1 0 0-2.4Z", // точка-кольцо
};
// Булавка: остриё в точке (0,0), головка — круг радиусом 9 над ней
const PIN_PATH = "M0 0C-2.6-5.6-9-8.6-9-14.6A9 9 0 1 1 9-14.6C9-8.6 2.6-5.6 0 0Z";
const pinDefs = () => `<defs>${Object.entries(CAT_GLYPHS).map(([k, d]) => `<symbol id="glyph-${k}" viewBox="-6 -6 12 12" overflow="visible"><path d="${d}"/></symbol>`).join("")}</defs>`;
const pinIcon = cat => `<svg class="pin-icon" viewBox="-10 -25 20 26" aria-hidden="true">${pinDefs()}<path d="${PIN_PATH}" fill="${CAT_COLORS[cat]}"/><use href="#glyph-${cat}" x="-5.5" y="-20.1" width="11" height="11" fill="#fff"/></svg>`;

// ---------- утилиты ----------
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function h(html) { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content; }
function pct(x) { return Math.round((x || 0) * 100) + "%"; }

// Каждое устройство помнит своего игрока: так в режиме класса на разных
// телефонах можно играть за разных людей. Имя уходит на сервер в заголовке.
const store = {
  get() { try { return localStorage.getItem("qg.player") || ""; } catch (e) { return ""; } },
  set(name) { try { name ? localStorage.setItem("qg.player", name) : localStorage.removeItem("qg.player"); } catch (e) { /* приватный режим */ } },
};
// Ключ учителя (только для программы на сервере): хранится в этом браузере, уходит в заголовке X-Admin-Key
const adminKey = {
  get() { try { return localStorage.getItem("qg.admin") || ""; } catch (e) { return ""; } },
  set(k) { try { k ? localStorage.setItem("qg.admin", k) : localStorage.removeItem("qg.admin"); } catch (e) { /* приватный режим */ } },
};
// Тема оформления (v1.8): светлая, тёмная или как в системе; запоминается на этом устройстве
const theme = {
  get() { try { return localStorage.getItem("qg.theme") || "light"; } catch (e) { return "light"; } },
  set(v) { try { localStorage.setItem("qg.theme", v); } catch (e) { /* приватный режим */ } theme.apply(); },
  apply() {
    const v = theme.get(), dark = v === "dark" || (v === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#0b4552" : "#00a3c4");
  },
};
theme.apply();
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => theme.apply());
const authHeaders = () => {
  const h = { "X-Player": encodeURIComponent(store.get()), "X-Lang": lang.get() };   // язык: Python переведёт свои подписи
  if (adminKey.get()) h["X-Admin-Key"] = encodeURIComponent(adminKey.get());   // в заголовке — только латиница
  return h;
};

async function api(path, body) {
  const headers = authHeaders();
  const opts = body === undefined ? { headers } : { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let res;
  try { res = await fetch(path, opts); } catch (e) {
    throw new Error(state.boot?.host?.server
      ? t("err.no_server") : t("err.no_program"));
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const err = new Error(data.error || t("err.code", { code: res.status })); err.status = res.status; throw err; }
  return data;
}

function toast(text, kind = "") {
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.textContent = text;
  document.getElementById("toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "gold" ? 5000 : 3500);
}

function modal(title, bodyHtml, buttons = [{ text: t("btn.ok"), primary: true }]) {
  return new Promise(resolve => {
    const m = document.getElementById("modal");
    document.getElementById("modalTitle").textContent = title;
    document.getElementById("modalBody").innerHTML = bodyHtml;
    const actions = document.getElementById("modalActions");
    actions.innerHTML = "";
    const close = v => { m.hidden = true; document.removeEventListener("keydown", onKey); resolve(v); };
    const onKey = e => { if (e.key === "Escape") close(null); };
    buttons.forEach(b => {
      const btn = document.createElement("button");
      btn.className = "btn " + (b.primary ? "primary" : b.danger ? "danger" : "");
      btn.textContent = b.text;
      btn.onclick = () => close(b.value ?? true);
      actions.appendChild(btn);
    });
    document.addEventListener("keydown", onKey);
    // Кнопки внутри текста окна (например, выбор темы) тоже закрывают его со своим значением
    document.getElementById("modalBody").onclick = e => {
      const el = e.target.closest("[data-modal-value]");
      if (el) close(el.dataset.modalValue);
    };
    m.hidden = false;
    actions.lastChild?.focus();
  });
}
const confirmBox = (title, text, okText = t("btn.yes")) =>
  modal(title, `<p>${esc(text)}</p>`, [{ text: t("btn.cancel"), value: false }, { text: okText, danger: true, value: true }]);

function showAchievements(list) {
  (list || []).forEach(a => toast(`${a.icon} ${t("ach.new", { title: a.title })}`, "gold"));
}

// Короткие звуки через Web Audio — без файлов
let audioCtx = null;
function beep(ok) {
  if (!state.boot?.settings?.sound) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const notes = ok ? [660, 880] : [300, 220];
    notes.forEach((f, i) => {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.frequency.value = f; o.type = "sine";
      const at = audioCtx.currentTime + i * 0.11;
      g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(0.15, at + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, at + 0.16);
      o.connect(g).connect(audioCtx.destination); o.start(at); o.stop(at + 0.18);
    });
  } catch (e) { /* звук необязателен */ }
}

// Справка: тексты на выбранном языке берутся из словаря (i18n.js)
const KBD = k => `<span class="kbd">${k}</span>`;
const helpHtml = () => `<div class="help"><ol>
${["help.map", "help.reference", "help.quiz", "help.find", "help.timed", "help.duel", "help.review", "help.travel", "help.points"]
  .map(k => `<li>${t(k, { k1: KBD("1"), k4: KBD("4"), enter: KBD("Enter") })}</li>`).join("\n")}
</ol><p class="muted small" style="margin-top:12px">${t("help.f1", { f1: KBD("F1") })}</p></div>`;

// ---------- шапка и маршрутизация ----------
function updateHeader() {
  const b = state.boot;
  const logged = !!b?.player;
  document.getElementById("topnav").hidden = !logged;
  const chip = document.getElementById("playerChip");
  chip.hidden = !logged;
  if (logged) chip.innerHTML = `${avaHtml(b.player, b.avatar)}<span class="name">${esc(b.player)}</span>`;
  chip.href = logged ? "#/profile" : "#/login";
  chip.title = t("prof.my");
  chip.setAttribute("aria-label", logged ? `${t("prof.my")}: ${b.player}` : t("player.change"));   // имя видно и там, где оно скрыто (узкий телефон)
  // «Учитель» в меню — на компьютере учителя, когда учеников несколько (или включён режим класса)
  document.getElementById("teacherLink").hidden = !(logged && b.host.is_host && (b.host.lan || b.players.length > 1));
  const route = location.hash.split("?")[0];
  document.querySelectorAll(".topnav a").forEach(a => a.classList.toggle("active", a.getAttribute("href") === route));
}

const routes = {
  "#/login": viewLogin, "#/menu": viewMenu, "#/map": viewMap, "#/reference": viewReference,
  "#/quiz": viewQuiz, "#/results": viewResults, "#/stats": viewStats, "#/settings": viewSettings,
  "#/profile": viewProfile, "#/teacher": viewTeacher,
};

let leaveHook = null;   // остановка таймеров при уходе со страницы
async function router() {
  if (leaveHook) { leaveHook(); leaveHook = null; }
  const route = location.hash.split("?")[0] || "#/menu";
  if (!state.boot?.player && route !== "#/login") { location.hash = "#/login"; return; }
  updateHeader();
  const view = routes[route] || viewMenu;
  app.innerHTML = `<div class="loading">${t("loading")}</div>`;
  try { await view(); } catch (e) {
    if (e.status === 401) { forgetPlayer(); return; }
    app.innerHTML = `<div class="card empty"><h2>${t("err.open")}</h2><p>${esc(e.message)}</p>
      <a class="btn" href="#/menu">${t("btn.menu")}</a></div>`;
  }
  window.scrollTo(0, 0);
  app.focus({ preventScroll: true });
}

async function refreshBoot() {
  state.boot = await api("/api/bootstrap");
  state.bootAt = Date.now();
  store.set(state.boot.player);   // сервер подтвердил игрока (или профиль удалили на другом устройстве)
  updateHeader();
}
function forgetPlayer() { store.set(""); state.boot.player = ""; location.hash = "#/login"; }

// ---------- вход ----------
async function viewLogin() {
  await refreshBoot();
  const players = state.boot.players;
  app.innerHTML = `<div class="login card">
    <div class="lang-row">${langSwitch()}</div>
    <h1>${t("login.title")}</h1>
    <p class="muted">${t("login.text")}</p>
    ${players.length ? `<h3>${t("login.choose")}</h3><div class="profiles">${players.map(p =>
      `<button class="profile-btn" data-name="${esc(p)}">${avaHtml(p, state.boot.avatars?.[p])}${esc(p)}</button>`).join("")}</div>` : ""}
    <h3>${players.length ? t("login.or_new") : t("login.new")}</h3>
    <form class="row" id="newPlayer" autocomplete="off">
      <input class="input grow" id="playerName" maxlength="20" placeholder="${t("login.name")}" aria-label="${t("login.name_aria")}">
      <button class="btn primary" type="submit">${t("btn.start")}</button>
    </form>
    <div class="error-text" id="loginError"></div>
  </div>`;
  const login = async name => {
    try {
      const r = await api("/api/login", { name });
      store.set(r.player);
      await refreshBoot();
      location.hash = "#/menu";
    } catch (e) { document.getElementById("loginError").textContent = e.message; }
  };
  app.querySelectorAll(".profile-btn").forEach(b => b.onclick = () => login(b.dataset.name));
  bindLangSwitch();
  document.getElementById("newPlayer").onsubmit = e => { e.preventDefault(); login(document.getElementById("playerName").value); };
  if (!players.length) document.getElementById("playerName").focus();
}

// ---------- меню ----------
async function viewMenu() {
  // Сразу после запуска данные уже свежие — второй раз не запрашиваем; три запроса идут параллельно
  const fresh = Date.now() - state.bootAt < 1000;
  const [, stats, photos] = await Promise.all([fresh ? null : refreshBoot(), api("/api/stats"), api("/api/photos")]);
  const b = state.boot, tot = stats.totals;
  const tile = (href, ico, key, gold = false, attrs = "") =>
    `<a class="tile ${gold ? "gold" : ""}" href="${href}" ${attrs}><span class="ico">${ico}</span><span><b>${t(key)}</b><small>${t(key + ".text")}</small></span></a>`;
  app.innerHTML = `
  <section class="hero">
    <div>
      <h1>Сәлем, <span>${esc(b.player)}</span>!</h1>
      <p class="muted">${t("menu.counts", { regions: b.counts.regions, places: b.counts.places, questions: b.counts.questions })}${b.counts.all > b.counts.places
        ? " " + t("menu.counts_extra", { n: fmtNum(b.counts.all - b.counts.places) }) : ""}
        ${t("menu.counts_auto")}</p>
      <div class="install-slot"></div>
    </div>
    <div class="stats-strip">
      <div class="stat"><b>${tot.games}</b><span>${t("kpi.games")}</span></div>
      <div class="stat"><b>${tot.best_score}</b><span>${t("kpi.best")}</span></div>
      <div class="stat"><b>${pct(tot.accuracy)}</b><span>${t("kpi.accuracy")}</span></div>
    </div>
  </section>
  ${photos.have < photos.total ? `<div class="notice">📷 <span class="grow">${t("menu.photos", { have: photos.have, total: photos.total })}</span>
    <a class="btn" href="#/settings">${t("btn.download")}</a></div>` : ""}
  <div class="menu-section"><h2>${t("menu.learn")}</h2><div class="tiles">
    ${tile("#/map", "🗺️", "tile.map")}
    ${tile("#/reference", "📖", "tile.reference")}
  </div></div>
  <div class="menu-section"><h2>${t("menu.quizzes")}</h2><div class="tiles">
    ${tile("#", "🎲", "tile.mixed", false, 'data-mode="mixed"')}
    ${tile("#", "📚", "tile.category", false, 'data-mode="category"')}
    ${tile("#", "📍", "tile.map_quiz", false, 'data-mode="map"')}
    ${tile("#", "📷", "tile.photo", false, 'data-mode="photo"')}
    ${tile("#", "🧭", "tile.travel", false, 'data-mode="travel"')}
  </div></div>
  <div class="menu-section"><h2>${t("menu.compete")}</h2><div class="tiles">
    ${tile("#", "⏱️", "tile.timed", true, 'data-mode="timed"')}
    ${tile("#", "⚔️", "tile.duel", true, 'data-mode="duel"')}
    ${tile("#", "📅", "tile.daily", true, 'data-mode="daily"')}
    ${tile("#", "🔁", "tile.review", true, 'data-mode="review"')}
    ${tile("#/stats", "📊", "tile.stats", true)}
  </div></div>`;
  app.querySelectorAll("[data-mode]").forEach(el => el.onclick = e => { e.preventDefault(); chooseGame(el.dataset.mode); });
  renderInstall();
}

// ---------- выбор параметров перед игрой ----------
// Оставшееся время: «4:59» для минут, «45 с» под конец
const clock = sec => { const s = Math.max(0, Math.ceil(sec)); return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${s} ${t("unit.sec")}`; };
const fmtMinutes = m => m ? `${m} ${t("unit.min")}` : t("time.unlimited");
const fmtSeconds = sec => sec % 60 ? `${sec} ${t("unit.sec")}` : `${sec / 60} ${t("unit.min")}`;

// Группа «таблеток» с одним выбранным вариантом (обычные радиокнопки — работают с клавиатуры)
function chips(name, values, current, label) {
  return `<div class="chips" role="radiogroup" aria-label="${esc(name)}">${values.map(v =>
    `<label class="chip"><input type="radio" name="${name}" value="${v}" ${v === current ? "checked" : ""}><span>${esc(label(v))}</span></label>`).join("")}</div>`;
}
const chosen = name => +document.querySelector(`#modalBody input[name="${name}"]:checked`).value;

async function chooseGame(mode) {
  if (mode === "daily") return startGame("daily");         // одинаковые 15 вопросов для всех
  if (mode === "travel") return startGame("travel");       // маршрут: 5 остановок × 3 задания
  const st = state.boot.settings, ch = st.choices;
  let body = "";
  if (mode === "category") {
    const cats = Object.entries(state.boot.categories);
    body += `<h3 class="setup-h">${t("setup.topic")}</h3>${chips("cat", cats.map(([k]) => k), state.lastCategory || cats[0][0], k => state.boot.categories[k])}`;
  }
  if (mode === "duel") {
    body += `<form id="duelForm" class="grid-2" autocomplete="off" onsubmit="return false">
      <label>${t("setup.player", { n: 1 })}<input class="input" id="p1" style="width:100%" maxlength="20" value="${esc(state.boot.player)}"></label>
      <label>${t("setup.player", { n: 2 })}<input class="input" id="p2" style="width:100%" maxlength="20" placeholder="${t("setup.rival")}"></label></form>`;
  }
  if (mode === "timed") {
    body += `<h3 class="setup-h">${t("setup.how_long")}</h3>${chips("sec", ch.timed_seconds, st.timed_seconds, fmtSeconds)}
      <p class="muted small">${t("setup.timed_note")}</p>`;
  } else {
    body += `<h3 class="setup-h">${t("setup.how_many")}</h3>${chips("count", ch.quiz_length, st.quiz_length, v => v)}
      <h3 class="setup-h">${t("setup.time")}</h3>${chips("min", ch.time_limit, st.time_limit, fmtMinutes)}`;
    if (mode === "duel") body += `<p class="muted small">${t("setup.duel_note")}</p>`;
    if (mode === "review") body += `<p class="muted small">${t("setup.review_note")}</p>`;
  }
  const extraCount = state.boot.counts.extra;
  if (extraCount && mode !== "duel") {
    body += `<h3 class="setup-h">${t("setup.places")}</h3>${chips("ext", [0, 1], state.lastExt || 0,
      v => v ? t("scope.all") : t("scope.main"))}
      <p class="muted small">${t("setup.ext_note", { n: fmtNum(extraCount) })}</p>`;
  }
  const res = await modal(state.boot.modes[mode] || t("setup.new_game"), `<div class="setup">${body}</div>`,
    [{ text: t("btn.cancel"), value: null }, { text: t("btn.start"), primary: true, value: "go" }]);
  if (res !== "go") return;
  const opts = mode === "timed" ? { seconds: chosen("sec") } : { count: chosen("count"), minutes: chosen("min") };
  if (document.querySelector('#modalBody input[name="ext"]')) { opts.extended = chosen("ext") === 1; state.lastExt = +opts.extended; }
  let category = null, players = null;
  if (mode === "category") { category = document.querySelector('#modalBody input[name="cat"]:checked').value; state.lastCategory = category; }
  if (mode === "duel") players = [document.getElementById("p1").value, document.getElementById("p2").value];
  return startGame(mode, category, players, opts);
}

async function startGame(mode, category = null, players = null, opts = {}) {
  try {
    state.game = await api("/api/game/start", { mode, category, players, ...opts });
    state.marks = [];
    state.result = null;
    state.lastOpts = opts;
    location.hash = "#/quiz";
  } catch (e) {
    if (mode === "duel" && e.status === 400) { await modal(state.boot.modes.duel, `<p class="error-text">${esc(e.message)}</p>`); return chooseGame("duel"); }
    modal(t("err.start"), `<p>${esc(e.message)}</p>`);
  }
}

// ---------- карта (SVG) ----------
async function loadMap() {
  if (!state.map) state.map = await api("/api/map");
  return state.map;
}

/** Рисует карту. opts: labels, places, onRegion(id), onPlace(id). Возвращает объект управления. */
function createMap(container, opts) {
  const m = state.map, W = m.width, H = m.height;
  const wrap = document.createElement("div");
  wrap.className = "map-wrap";
  let placeById = {};       // id → {id, x, y, category, name, region_id} для текущего слоя
  const regions = m.regions.map(r => `<path class="region ${r.city ? "city" : ""}" data-id="${r.id}" d="${r.d}"><title>${esc(r.name)}</title></path>`).join("");
  const cities = m.regions.filter(r => r.city).map(r =>
    `<circle class="city-dot" data-id="${r.id}" cx="${r.center[0]}" cy="${r.center[1]}" r="5"><title>${esc(r.name)}</title></circle>`).join("");
  const labels = opts.labels ? m.regions.map(r => r.city
    ? `<text class="map-label city" x="${r.center[0] + 8}" y="${r.center[1]}">${esc(r.name)}</text>`
    : `<text class="map-label" x="${r.label[0]}" y="${r.label[1]}">${esc(r.short)}</text>`).join("") : "";
  wrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t("map.title")}">
      ${pinDefs()}<g class="regions">${regions}</g><g class="cities">${cities}</g><g class="labels">${labels}</g><g class="places"></g></svg>
    <div class="map-controls"><button title="${t("map.zoom_in")}" data-z="1.4">+</button><button title="${t("map.zoom_out")}" data-z="0.7">−</button><button title="${t("map.reset")}" data-z="0">⟲</button></div>
    <div class="map-hint" hidden></div><div class="map-attr">${esc(m.attribution)}</div>`;
  container.appendChild(wrap);
  const svg = wrap.querySelector("svg"), hint = wrap.querySelector(".map-hint");
  let vb = { x: 0, y: 0, w: W, h: H }, locked = false;
  // Перерисовка не чаще одного раза за кадр экрана: при перетаскивании браузер присылает
  // pointermove чаще, чем успевает рисовать. Размеры тысяч точек пересчитываем только
  // при смене масштаба (sizedFor), а не при каждом сдвиге карты.
  let frame = 0, sizedFor = 0;
  const apply = (force = false) => {
    if (force === true) sizedFor = 0;
    if (!frame) frame = requestAnimationFrame(draw);
  };
  const draw = () => {
    frame = 0;
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
    const k = W / vb.w;                      // размеры точек и подписей не растут при увеличении
    if (k === sizedFor) return;
    sizedFor = k;
    if (wrap.classList.contains("dense")) {               // тысячи сёл — простые мелкие точки
      // радиус задаёт одна CSS-переменная: браузер не перебирает тысячи элементов из JavaScript
      wrap.style.setProperty("--dot-r", `${1.8 / Math.sqrt(k)}px`);
    } else {                                              // булавки: масштаб, а не радиус
      const sc = 0.85 / Math.sqrt(k);
      svg.querySelectorAll(".place-dot").forEach(g => g.setAttribute("transform",
        `translate(${g.dataset.x} ${g.dataset.y}) scale(${g.classList.contains("active") ? sc * 1.35 : sc})`));
    }
    svg.querySelectorAll(".city-dot").forEach(c => c.setAttribute("r", 5.5 / Math.sqrt(k)));
    svg.querySelectorAll(".map-label").forEach(t => t.style.fontSize = (13 / Math.sqrt(k)) + "px");
  };
  const zoom = (factor, cx = vb.x + vb.w / 2, cy = vb.y + vb.h / 2) => {
    if (factor === 0) { vb = { x: 0, y: 0, w: W, h: H }; return apply(); }
    const nw = Math.min(W, Math.max(W / 8, vb.w / factor)), k = nw / vb.w;
    vb = { x: cx - (cx - vb.x) * k, y: cy - (cy - vb.y) * k, w: nw, h: nw * H / W };
    if (nw === W) vb.x = vb.y = 0;
    apply();
  };
  const toSvg = e => { const r = svg.getBoundingClientRect(); return [vb.x + (e.clientX - r.left) / r.width * vb.w, vb.y + (e.clientY - r.top) / r.height * vb.h]; };
  wrap.querySelectorAll("[data-z]").forEach(b => b.onclick = () => zoom(+b.dataset.z));
  svg.addEventListener("wheel", e => { e.preventDefault(); const [x, y] = toSvg(e); zoom(e.deltaY < 0 ? 1.25 : 0.8, x, y); }, { passive: false });

  // Перетаскивание одним пальцем или мышью (сдвиг больше 5 px — это не щелчок)
  // и масштаб двумя пальцами на телефоне или планшете (pinch).
  const pointers = new Map();
  let drag = null, moved = false, pinch = null;
  const dist = () => { const [a, b] = [...pointers.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const mid = () => { const [a, b] = [...pointers.values()]; return { clientX: (a.x + b.x) / 2, clientY: (a.y + b.y) / 2 }; };
  svg.addEventListener("pointerdown", e => {
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) { pinch = { d: dist() }; drag = null; moved = true; }
    else { drag = { x: e.clientX, y: e.clientY, vb: { ...vb } }; moved = false; }
  });
  window.addEventListener("pointermove", e => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && pointers.size === 2) {
      const d = dist();
      if (d > 0 && Math.abs(d / pinch.d - 1) > 0.02) { const [x, y] = toSvg(mid()); zoom(d / pinch.d, x, y); pinch.d = d; }
      return;
    }
    if (!drag || vb.w === W) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!moved && Math.abs(dx) + Math.abs(dy) < 5) return;
    moved = true; wrap.classList.add("dragging");
    const r = svg.getBoundingClientRect();
    vb.x = drag.vb.x - dx / r.width * vb.w; vb.y = drag.vb.y - dy / r.height * vb.h; apply();
  });
  const release = e => {
    pointers.delete(e.pointerId);
    if (pointers.size < 2) pinch = null;
    if (!pointers.size) { drag = null; wrap.classList.remove("dragging"); }
  };
  window.addEventListener("pointerup", release);
  window.addEventListener("pointercancel", release);
  svg.addEventListener("click", e => {
    if (moved || locked) return;
    const place = e.target.closest(".place-dot"), region = e.target.closest("[data-id]");
    if (place && opts.onPlace) opts.onPlace(place.dataset.place);
    else if (region && opts.onRegion) opts.onRegion(region.dataset.id);
  });
  svg.addEventListener("pointermove", e => {
    if (e.pointerType !== "mouse") return;
    const el = e.target.closest(".place-dot,[data-id]");
    if (!opts.hover || !el) { hint.hidden = true; return; }
    hint.hidden = false;
    hint.textContent = el.dataset.place ? placeById[el.dataset.place].name : m.regions.find(r => r.id === el.dataset.id).name;
  });
  svg.addEventListener("mouseleave", () => hint.hidden = true);

  const ctl = {
    setPlaces(items) {
      placeById = Object.fromEntries(items.map(p => [p.id, p]));
      // тысячи точек рисуем мельче, чтобы карта оставалась читаемой
      const dense = items.length > 300;
      wrap.classList.toggle("dense", dense);
      // южные точки рисуем последними, чтобы булавки не закрывали друг друга остриём
      const sorted = dense ? items : [...items].sort((a, b) => a.y - b.y);
      svg.querySelector(".places").innerHTML = sorted.map(p => dense
        ? `<circle class="place-dot" data-place="${p.id}" cx="${p.x}" cy="${p.y}" r="2" style="fill:${CAT_COLORS[p.category]}"><title>${esc(p.name)}</title></circle>`
        : `<g class="place-dot pin" data-place="${p.id}" data-x="${p.x}" data-y="${p.y}" style="color:${CAT_COLORS[p.category]}"><title>${esc(p.name)}</title>
            <path class="pin-body" d="${PIN_PATH}"/><use href="#glyph-${p.category}" x="-5.5" y="-20.1" width="11" height="11" class="pin-glyph"/></g>`).join("");
      apply(true);
    },
    item(id) { return placeById[id]; },
    select(id) { svg.querySelectorAll(".region").forEach(p => p.classList.toggle("selected", p.dataset.id === id)); },
    activePlace(id) {
      svg.querySelectorAll(".place-dot").forEach(c => c.classList.toggle("active", c.dataset.place === id));
      const el = svg.querySelector(`.place-dot.active`);
      if (el && el.tagName === "g") el.parentNode.appendChild(el);   // выбранную булавку — поверх остальных
      apply(true);
    },
    mark(id, cls) { svg.querySelector(`.region[data-id="${id}"]`)?.classList.add(cls); },
    /** Раскрасить регионы: values = {id: число от 0 до 1}, color(v) → цвет, text(v) → подсказка. */
    paint(values, color, text) {
      svg.querySelectorAll(".region").forEach(p => {
        const v = values[p.dataset.id];
        p.style.fill = v === undefined ? "" : color(v);
        const name = m.regions.find(r => r.id === p.dataset.id).name;
        p.querySelector("title").textContent = v === undefined ? name : `${name}: ${text(v)}`;
      });
      svg.querySelectorAll(".city-dot").forEach(c => { const v = values[c.dataset.id]; c.style.fill = v === undefined ? "" : color(v); });
    },
    lock() { locked = true; wrap.classList.add("locked"); },
    /** Линия маршрута «Путешествия»: stops = [{number, name, x, y}] в координатах карты. */
    route(stops) {
      svg.querySelector(".route")?.remove();
      if (!stops.length) return;
      const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
      g.setAttribute("class", "route");
      g.innerHTML = (stops.length > 1 ? `<polyline points="${stops.map(s => `${s.x},${s.y}`).join(" ")}"/>` : "") +
        stops.map(s => `<g class="route-stop"><circle cx="${s.x}" cy="${s.y}" r="9"/><text x="${s.x}" y="${s.y + 4}">${s.number}</text><title>${esc(s.name)}</title></g>`).join("");
      svg.appendChild(g);
    },
  };
  ctl.setPlaces(opts.places || []);
  return ctl;
}

// Точки основной базы: координаты из /api/map, названия из bootstrap
function mainPlaces(category = null) {
  const byId = Object.fromEntries(state.boot.places.map(p => [p.id, p]));
  return state.map.places.filter(p => !category || p.category === category)
    .map(p => ({ ...p, name: byId[p.id].name, region_id: byId[p.id].region_id }));
}
// Слой расширенной базы: Python присылает компактные строки [id, x, y, тема, название, регион]
async function layerPlaces(layer, category = "") {
  const rows = await api(`/api/map/layer?layer=${layer}&category=${category}`);
  return rows.map(([id, x, y, cat, name, region_id]) => ({ id, x, y, category: cat, name, region_id }));
}
const fmtNum = v => Number(v).toLocaleString("ru-RU");      // 9 516 — так пишут числа и по-русски, и по-казахски
// На казахском главным показываем казахское название, русское — под ним
const names = (ru, kk) => lang.get() === "kk" && kk ? [kk, ru] : [ru, kk];

// ---------- карточки ----------
function photoBlock(p) {
  const src = p.photo || p.photo_remote;
  if (src) {
    const c = p.credit;
    // Если фото не скачано и нет интернета — вместо картинки появится подсказка
    const fallback = `this.outerHTML='<div class=\\'photo-empty\\'>📷 ${t("photo.offline")}</div>'`;
    return `<img class="photo" src="${src}" alt="${esc(p.name)}" onerror="${fallback}">
      ${c ? `<div class="credit">${t("photo.credit")}: ${esc(c.author || t("photo.no_author"))} · ${esc(c.license)} · <a href="${esc(c.source)}" target="_blank" rel="noopener">${esc(c.site || "Wikimedia Commons")}</a></div>` : ""}`;
  }
  return `<div class="photo-empty">${p.credit ? "📷 " + t("photo.not_loaded") : t("photo.none")}</div>`;
}

async function renderRegionCard(el, id, onPlace) {
  const r = await api("/api/region?id=" + encodeURIComponent(id));
  const [title, subtitle] = names(r.name, r.name_kk), [center, center2] = names(r.center, r.center_kk);
  el.innerHTML = `<div class="region-head">
      <div><div style="font-size:13px" class="muted">${esc(r.type)}</div><h2 style="margin:4px 0">${esc(title)}</h2>
      <div class="kk">${esc(subtitle)}</div></div></div>
    <div class="body">
      <div class="facts"><div>${t("card.center")}<b>${esc(center)}</b>${center2 && center2 !== center ? `<span class="muted">${esc(center2)}</span>` : ""}</div>
        <div>${t("card.area")}<b>~${r.area} ${t("unit.k_km2")}</b></div></div>
      <p>${esc(r.description)}</p>
      <h3>${t("card.nature")}</h3><p>${esc(r.nature)}</p>
      <h3>${t("card.economy")}</h3><p>${esc(r.economy)}</p>
      <h3>${t("card.objects", { n: r.places.length })}</h3>
      <ul>${r.places.map(p => `<li><span class="dot" style="background:${CAT_COLORS[p.category]}"></span><button data-place="${p.id}">${esc(p.name)}</button>${p.has_photo ? "📷" : ""}</li>`).join("")}</ul>
      ${r.extra_total ? `<h3>${t("card.extra", { n: fmtNum(r.extra_total) })}</h3>
        <p class="small muted">${r.extra_kinds.map(([k, n]) => `${esc(k)}: ${n}`).join(", ")}</p>
        <a class="btn" href="#/reference?scope=all&region=${r.id}">${t("card.open_ref")}</a>` : ""}
    </div>`;
  el.querySelectorAll("button[data-place]").forEach(b => b.onclick = () => onPlace(b.dataset.place));
  return r;
}

function placeFacts(p) {
  const f = p.facts || {}, rows = [];
  if (f.elevation_m) rows.push([t("card.elevation"), `${fmtNum(f.elevation_m)} ${t("unit.m")}`]);
  if (f.area_km2) rows.push([t("card.area"), `${fmtNum(f.area_km2)} ${t("unit.km2")}`]);
  if (f.length_km) rows.push([t("card.length"), `${fmtNum(f.length_km)} ${t("unit.km")}`]);
  if (f.population) rows.push([t("card.population"), `${fmtNum(f.population)} ${t("unit.people")}`]);
  return rows.length ? `<div class="facts">${rows.map(([k, v]) => `<div>${k}<b>${v}</b></div>`).join("")}</div>` : "";
}

async function renderPlaceCard(el, id, onRegion) {
  const p = await api("/api/place?id=" + encodeURIComponent(id));
  const [title, subtitle] = names(p.name, p.name_kk);
  el.innerHTML = `${photoBlock(p)}<div class="body">
    <div class="row" style="gap:6px;margin-bottom:6px"><span class="badge" style="background:${CAT_COLORS[p.category]};color:#fff">${esc(p.category_label)}</span>
      <span class="badge">${esc(p.kind)}</span>${p.unesco ? `<span class="badge gold">${t("card.unesco")}</span>` : ""}</div>
    <h2>${esc(title)}</h2>${subtitle && subtitle !== title ? `<div class="kk">${esc(subtitle)}</div>` : ""}
    <p class="muted">📍 ${onRegion ? `<a href="#" id="toRegion">${esc(p.region_name)}</a>` : esc(p.region_name)} · ${p.lat.toFixed(2)}° ${t("card.lat")}, ${p.lon.toFixed(2)}° ${t("card.lon")}</p>
    ${placeFacts(p)}
    <p>${esc(p.description || (p.summary ? p.summary[0].toUpperCase() + p.summary.slice(1) + "." : ""))}</p>
    ${p.source === "wikidata" ? `<p class="small muted source-note">${t("card.from_extra")}
      ${p.description ? `${t("card.text")}: <a href="${p.wiki_url}" target="_blank" rel="noopener">${t("card.wikipedia")}</a> (CC BY-SA 4.0).` : ""}
      ${t("card.data")}: <a href="${p.wikidata_url}" target="_blank" rel="noopener">Wikidata</a>.</p>` : ""}</div>`;
  const link = el.querySelector("#toRegion");
  if (link) link.onclick = e => { e.preventDefault(); onRegion(p.region_id); };
  return p;
}

// ---------- экран карты ----------
async function viewMap() {
  await loadMap();
  const cats = state.boot.categories;
  app.innerHTML = `<div class="page-head"><div><h1>${t("map.title")}</h1>
      <p class="muted">${t("map.hint")} <span class="mouse-only">${t("map.hint_mouse")}</span><span class="touch-only">${t("map.hint_touch")}</span></p></div></div>
    <div class="map-toolbar">
      <select class="input" id="layer" aria-label="${t("map.layer")}">
        <optgroup label="${t("scope.main_base")}"><option value="main:">${t("map.all_objects")} (${state.boot.counts.places})</option>
        ${Object.entries(cats).filter(([k]) => k !== "geography").map(([k, v]) => `<option value="main:${k}">${esc(v)}</option>`).join("")}</optgroup>
        ${state.boot.counts.all > state.boot.counts.places ? `<optgroup label="${t("scope.all")}">
          <option value="extra:">${t("map.notable")} (${fmtNum(state.boot.counts.extra_by_group.notable)})</option>
          ${Object.entries(cats).filter(([k]) => k !== "geography").map(([k, v]) => `<option value="extra:${k}">${esc(v)}</option>`).join("")}
          <option value="towns:">${t("map.towns")} (${fmtNum(state.boot.counts.extra_by_group.town)})</option>
          <option value="districts:">${t("map.districts")} (${fmtNum(state.boot.counts.extra_by_group.district)})</option>
          <option value="villages:">${t("map.villages")} (${fmtNum(state.boot.counts.extra_by_group.village)})</option></optgroup>` : ""}
        <option value="none:">${t("map.hide")}</option></select>
      <div class="legend">${Object.entries(cats).filter(([k]) => k !== "geography").map(([k, v]) => `<span>${pinIcon(k)}${esc(v)}</span>`).join("")}</div>
    </div>
    <div class="map-layout"><div id="mapBox"></div><aside class="card info" id="info">
      <div class="body"><h2>${t("map.choose")}</h2><p class="muted">${t("map.choose_text")}</p>
      <p class="muted small">${t("map.viewed", { n: `<b id="viewedCount">…</b>`, total: state.boot.counts.regions })}</p></div></aside></div>`;
  const info = document.getElementById("info");
  const openPlace = async id => {
    map.select(map.item(id)?.region_id); map.activePlace(id);
    await renderPlaceCard(info, id, openRegion);
  };
  const openRegion = async id => {
    map.select(id); map.activePlace(null);
    await renderRegionCard(info, id, openPlace);
    const res = await api("/api/viewed", { id });
    showAchievements(res.achievements);
  };
  const map = createMap(document.getElementById("mapBox"), {
    labels: state.boot.settings.show_labels, hover: true, onRegion: openRegion, onPlace: openPlace,
    places: mainPlaces(),
  });
  document.getElementById("layer").onchange = async e => {
    const [layer, cat] = e.target.value.split(":");
    if (layer === "none") return map.setPlaces([]);
    if (layer === "main") return map.setPlaces(mainPlaces(cat || null));
    e.target.disabled = true;
    try { map.setPlaces(await layerPlaces(layer, cat)); } finally { e.target.disabled = false; }
  };
  api("/api/stats").then(s => { const el = document.getElementById("viewedCount"); if (el) el.textContent = s.viewed; });
}

// ---------- справочник ----------
async function viewReference() {
  const b = state.boot;
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const hasExtra = b.counts.all > b.counts.places;
  app.innerHTML = `<div class="page-head"><div><h1>${t("nav.reference")}</h1><p class="muted">${t("ref.count", { n: b.counts.places })}${hasExtra ? ", " + t("ref.count_all", { n: fmtNum(b.counts.all) }) : ""}</p></div></div>
    <div class="row" style="margin-bottom:16px">
      <input class="input grow" id="q" placeholder="${t("ref.search")}" maxlength="60" aria-label="${t("ref.search_aria")}">
      ${hasExtra ? `<select class="input" id="scope" aria-label="${t("ref.where")}"><option value="main">${t("scope.main_base")}</option><option value="all">${t("scope.all")}</option></select>` : ""}
      <select class="input" id="cat"><option value="">${t("ref.all_topics")}</option>${Object.entries(b.categories).filter(([k]) => k !== "geography").map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select>
      <select class="input" id="reg"><option value="">${t("ref.all_regions")}</option>${[...b.regions].sort((a, c) => a.name.localeCompare(c.name, "ru")).map(r => `<option value="${r.id}">${esc(r.name)}</option>`).join("")}</select>
      <button class="btn" id="reset">${t("btn.reset")}</button>
    </div>
    <div class="ref-layout"><div><p class="muted small" id="count"></p><div class="ref-list" id="list"></div></div>
      <aside class="card info" id="info"><div class="body"><h2>${t("ref.choose")}</h2><p class="muted">${t("ref.choose_text")}</p></div></aside></div>`;
  const list = document.getElementById("list"), info = document.getElementById("info");
  let timer = null, seq = 0;
  const refresh = async () => {
    if (!document.getElementById("q")) return;          // игрок уже ушёл со страницы
    const my = ++seq;
    const scope = document.getElementById("scope")?.value || "main";
    const q = new URLSearchParams({ q: document.getElementById("q").value, category: document.getElementById("cat").value, region: document.getElementById("reg").value, scope });
    const { items, total } = await api("/api/search?" + q);
    // ответ на старый запрос (например, поиск по всем местам дольше) не должен затирать новый
    if (my !== seq || !document.getElementById("count")) return;
    document.getElementById("count").textContent = !total ? "" : total > items.length
      ? t("ref.found_many", { n: fmtNum(total), shown: items.length }) : t("ref.found", { n: total });
    list.innerHTML = items.length ? items.map(p => `<button class="ref-item" data-id="${p.id}"><b>${esc(p.name)}</b>
      <span class="small muted"><span class="dot" style="background:${CAT_COLORS[p.category]}"></span>${esc(p.source === "main" ? p.category_label : p.kind)} · ${esc(b.regions.find(r => r.id === p.region_id).name)} ${p.has_photo ? "📷" : ""}</span></button>`).join("")
      : `<div class="empty">${t("ref.nothing")}</div>`;
    list.querySelectorAll(".ref-item").forEach(el => el.onclick = () => {
      list.querySelectorAll(".ref-item").forEach(x => x.classList.toggle("active", x === el));
      renderPlaceCard(info, el.dataset.id);
    });
  };
  document.getElementById("q").oninput = () => { clearTimeout(timer); timer = setTimeout(refresh, 150); };
  document.getElementById("cat").onchange = refresh;
  document.getElementById("reg").onchange = refresh;
  const scopeEl = document.getElementById("scope");
  if (scopeEl) { scopeEl.onchange = refresh; if (params.get("scope") === "all") scopeEl.value = "all"; }
  if (params.get("region")) document.getElementById("reg").value = params.get("region");
  document.getElementById("reset").onclick = () => { ["q", "cat", "reg"].forEach(id => document.getElementById(id).value = ""); if (scopeEl) scopeEl.value = "main"; refresh(); };
  document.getElementById("q").focus();
  await refresh();
}

// ---------- HUD игры ----------
/** Кольцо таймера: доля оставшегося времени, текст «4:59», красное в последние 10 секунд. */
function timerRing(left, total) {
  const r = 20, c = 2 * Math.PI * r, part = total ? Math.max(0, Math.min(1, left / total)) : 1;
  return `<div class="hud-timer ${left <= 10 ? "low" : ""}" id="timer" role="timer" aria-label="${t("hud.left", { time: clock(left) })}">
    <svg viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="${r}" class="track"/>
      <circle cx="24" cy="24" r="${r}" class="arc" id="timerArc" stroke-dasharray="${c * part} ${c}" transform="rotate(-90 24 24)"/></svg>
    <span id="timerText">${clock(left)}</span></div>`;
}
function updateTimer(left, total) {
  const el = document.getElementById("timer"); if (!el) return;
  const c = 2 * Math.PI * 20, part = total ? Math.max(0, Math.min(1, left / total)) : 1;
  document.getElementById("timerArc").setAttribute("stroke-dasharray", `${c * part} ${c}`);
  document.getElementById("timerText").textContent = clock(left);
  el.classList.toggle("low", left <= 10);
  el.setAttribute("aria-label", t("hud.left", { time: clock(left) }));
}

/** Полоса прогресса: отрезок на каждый вопрос — зелёный (верно), красный (ошибка), текущий подсвечен. */
function hudTrack(g) {
  const marks = state.marks || [];
  if (!g.total || g.total > 60) {                      // «На время»: просто последние ответы точками
    return `<div class="hud-dots" aria-hidden="true">${marks.slice(-30).map(m => `<i class="${m ? "ok" : "bad"}"></i>`).join("")}</div>`;
  }
  const cells = [];
  for (let i = 0; i < g.total; i++) {
    const cls = i < marks.length ? (marks[i] ? "ok" : "bad") : i === marks.length && !g.finished ? "now" : "";
    cells.push(`<i class="${cls}"></i>`);
  }
  return `<div class="hud-track" role="progressbar" aria-valuemin="0" aria-valuemax="${g.total}" aria-valuenow="${marks.length}"
    aria-label="${t("hud.answered", { n: marks.length, total: g.total })}">${cells.join("")}</div>`;
}

/** Верхняя панель игры. Для дуэли — счёт обоих игроков, иначе баллы и серия. */
function hudHtml(g) {
  const me = g.players[0];
  const count = g.total ? `<b>${Math.min(g.number, g.total)}</b><span>/${g.total}</span>` : `<b>${g.number}</b><span> ${t("hud.question")}</span>`;
  const players = g.players.length > 1
    ? `<div class="hud-duel">${g.players.map(p => `<div class="hud-player ${p.name === g.turn ? "turn" : ""}">
        <span>${p.name === g.turn ? "▶ " : ""}${esc(p.name)}</span><b>${p.score}</b></div>`).join("")}</div>`
    : `<div class="hud-score"><span class="hud-label">${t("hud.points")}</span><b id="hudScore">${me.score}</b><span id="hudFloat"></span></div>
       <div class="hud-streak ${me.streak >= 3 ? "hot" : ""}" title="${t("hud.bonus_hint")}">
         <span class="flame" aria-hidden="true">🔥</span><div><b>${me.streak}</b> ${t("hud.in_row")}
         <small>${me.bonus_next ? t("hud.next_bonus", { n: me.bonus_next }) : me.streak ? t("hud.to_bonus", { n: 3 - me.streak }) : t("hud.streak")}</small></div></div>`;
  return `<div class="hud-row">
      <div class="hud-count"><span class="hud-label">${esc(g.mode_name)}</span><div>${count}</div></div>
      ${players}
      ${g.time_left !== null ? timerRing(g.time_left, g.time_limit) : ""}
      <button class="btn hud-stop" id="stop" title="${t("hud.stop_title")}" aria-label="${t("hud.stop_title")}"><span class="mouse-wide">${t("hud.stop")}</span><span class="icon-only" aria-hidden="true">✕</span></button>
    </div>${hudTrack(g)}`;
}

// HUD прилипает к верху экрана прямо под синей шапкой; её высота разная на телефоне и компьютере
const syncTopbar = () => {
  const bar = document.querySelector(".topbar");
  if (bar) document.documentElement.style.setProperty("--topbar-h", bar.offsetHeight + "px");
};
window.addEventListener("resize", syncTopbar);

/** Подсказка нейросети в карточке вопроса. */
function aiChip(ai) {
  if (!ai) return "";
  if (!ai.ready) return `<span class="ai-chip learning" title="${t("ai.learning_hint", { n: ai.need })}">
      <span aria-hidden="true">🧠</span> ${t("ai.learning", { n: Math.min(ai.learned, ai.need), total: ai.need })}</span>`;
  const p = Math.round(ai.chance * 100), level = p >= 75 ? "easy" : p >= 45 ? "mid" : "hard";
  return `<span class="ai-chip ${level}" title="${t("ai.chance_hint")}">
      <span aria-hidden="true">🧠</span> ${t("ai.chance")} <b>${p}%</b><i class="ai-bar"><i style="width:${p}%"></i></i></span>`;
}

// ---------- викторина ----------
async function viewQuiz() {
  if (!state.game) { location.replace(state.result ? "#/results" : "#/menu"); return; }
  await loadMap();     // нужна для заданий «Найди на карте» (они бывают и в «Работе над ошибками»)
  let answered = false, tick = null, finishing = false;

  const finish = async () => {
    if (finishing) return; finishing = true;
    clearInterval(tick);
    try {
      state.result = await api("/api/game/finish", { game_id: state.game.game_id });
      state.game = null;          // кнопка «Назад» в браузере после итогов не должна открывать законченную игру
      location.replace("#/results");
    } catch (e) { modal(t("err.title"), `<p>${esc(e.message)}</p>`); }
  };
  leaveHook = () => { clearInterval(tick); document.removeEventListener("keydown", onKey); };

  const bindStop = () => {
    document.getElementById("stop").onclick = async () => {
      if (await confirmBox(t("quiz.stop_q"), t("quiz.stop_text"), t("hud.stop"))) finish();
    };
  };

  const render = () => {
    const g = state.game, q = g.question;
    if (!q || g.finished) return finish();
    answered = false;
    syncTopbar();
    app.innerHTML = `<div class="hud" id="hud">${hudHtml(g)}</div>${travelBar(g.travel)}
      <div class="card question">
        <div class="meta"><span><span class="dot" style="background:${CAT_COLORS[q.category]}"></span>${esc(q.category_label)}</span>
          <span class="stars" title="${t("quiz.difficulty", { n: q.difficulty, points: [10, 15, 20][q.difficulty - 1] })}">${"★".repeat(q.difficulty)}${"☆".repeat(3 - q.difficulty)}</span>
          ${aiChip(q.ai)}</div>
        <div class="text">${esc(q.text)}</div>
        ${q.image ? `<img class="qphoto" src="${q.image}" alt="${t("quiz.photo_alt")}"><div class="qcredit">${esc(q.credit || "")}</div>` : ""}
        <div id="answerArea"></div>
        <div id="feedback"></div>
      </div>`;
    bindStop();
    const area = document.getElementById("answerArea");
    if (q.kind === "map") {
      const ctl = createMap(area, { labels: false, onRegion: id => submit(id, { map: ctl }) });
      if (g.travel) ctl.route(g.travel.visited);
      area.insertAdjacentHTML("beforeend", `<p class="muted small" style="margin-top:8px">${t("quiz.map_hint")}</p>`);
    } else {
      area.innerHTML = `<div class="options">${q.options.map((o, i) =>
        `<button class="option" data-value="${esc(o)}"><span class="key">${i + 1}</span><span>${esc(o)}</span></button>`).join("")}</div>`;
      area.querySelectorAll(".option").forEach(b => b.onclick = () => submit(b.dataset.value, {}));
    }
  };

  const submit = async (value, ctx) => {
    if (answered) return;
    answered = true;
    let res;
    try { res = await api("/api/game/answer", { game_id: state.game.game_id, answer: value }); } catch (e) {
      if (e.status === 409) return finish();          // время вышло
      answered = false; toast(e.message, "error"); return;
    }
    beep(res.correct);
    if (ctx.map) { ctx.map.lock(); ctx.map.mark(res.answer, "right"); if (!res.correct) ctx.map.mark(value, "wrong"); }
    document.querySelectorAll(".option").forEach(b => {
      b.disabled = true;
      if (b.dataset.value === res.answer) b.classList.add("right");
      else if (b.dataset.value === value) b.classList.add("wrong");
    });
    state.game = res.state;
    (state.marks = state.marks || []).push(res.correct);
    const timerLeft = document.getElementById("timerText")?.textContent;
    document.getElementById("hud").innerHTML = hudHtml(res.state);
    bindStop();
    if (timerLeft && document.getElementById("timerText")) document.getElementById("timerText").textContent = timerLeft;
    if (res.correct) {
      const fl = document.getElementById("hudFloat");
      if (fl) { fl.textContent = `+${res.points}`; fl.className = "float"; }
      document.getElementById("hudScore")?.classList.add("bump");
    }
    const last = res.state.finished;
    const fb = document.getElementById("feedback");
    const exp = res.expected === null ? "" : `<p class="ai-note"><span aria-hidden="true">🧠</span> ${t("ai.expected", { p: Math.round(res.expected * 100) })} —
      ${res.correct === (res.expected >= 0.5) ? t("ai.match") : res.correct ? t("ai.better") : t("ai.harder")}.</p>`;
    fb.innerHTML = `<div class="feedback ${res.correct ? "ok" : "bad"}"><div class="grow">
        <b>${res.correct ? `✓ ${t("quiz.right")} +${res.base_points}${res.bonus ? " " + t("quiz.bonus", { n: res.bonus, streak: res.streak }) : ""}` : `✗ ${t("quiz.wrong")} ${esc(res.answer_text)}`}</b>
        <p>${esc(res.explanation)}</p>${exp}</div>
        <button class="btn primary" id="next">${last ? t("quiz.results") : t("quiz.next")}</button></div>`;
    document.getElementById("next").onclick = () => last ? finish() : render();
    if (state.game.mode === "timed" && !last) setTimeout(() => { if (location.hash === "#/quiz" && answered) render(); }, 900);
    else document.getElementById("next").focus();
  };

  const onKey = e => {
    if (location.hash !== "#/quiz" || !document.getElementById("modal").hidden) return;
    if (e.key === "Enter" && answered) { e.preventDefault(); document.getElementById("next")?.click(); }
    const n = parseInt(e.key, 10);
    if (!answered && n >= 1 && n <= 4) document.querySelectorAll(".option")[n - 1]?.click();
  };
  document.addEventListener("keydown", onKey);

  if (state.game.time_left !== null) {
    // Время считает сервер; здесь только плавный обратный отсчёт и сверка
    const started = Date.now(), startLeft = state.game.time_left;
    tick = setInterval(() => {
      const left = Math.max(0, startLeft - (Date.now() - started) / 1000);
      updateTimer(left, state.game.time_limit || startLeft);
      if (left <= 0) finish();
    }, 200);
  }
  render();
}

/** Полоса маршрута над вопросом: пройденные остановки по именам, текущая — «?». */
function travelBar(tr) {
  if (!tr) return "";
  const steps = [];
  for (let n = 1; n <= tr.total; n++) {
    const s = tr.visited.find(v => v.number === n);
    steps.push(s ? `<span class="travel-step done" title="${esc(s.name)}">✓ ${esc(s.name)}</span>`
      : `<span class="travel-step ${n === tr.stop ? "now" : ""}">${n === tr.stop ? "📍 " : ""}${n}</span>`);
  }
  return `<div class="travel-bar"><b>🧭 ${t("travel.stop", { n: tr.stop, total: tr.total })}</b><div class="travel-steps">${steps.join("<i>→</i>")}</div></div>`;
}

// ---------- грамота (идея 5 из PLAN.md): SVG в браузере → PNG без сторонних библиотек ----------
const certificateEarned = r => r.players.length === 1 && r.players[0].answered >= 15 && r.players[0].accuracy >= 0.9;

function certificateSvg(r) {
  const p = r.players[0], W = 1200, H = 850;
  const date = new Date().toLocaleDateString(lang.get() === "kk" ? "kk-KZ" : "ru-RU", { day: "numeric", month: "long", year: "numeric" });
  const result = t("cert.result", { mode: r.mode_name, n: p.correct, total: p.answered, p: pct(p.accuracy), score: p.score });
  // Орнамент по углам — простые «рога» (қошқар мүйіз) из кривых Безье
  const horn = (x, y, sx, sy) => `<path transform="translate(${x} ${y}) scale(${sx} ${sy})" d="M0 0 C40 0 60 20 60 50 C60 75 40 85 25 75 C12 66 18 48 32 50" fill="none" stroke="#f2b705" stroke-width="6" stroke-linecap="round"/>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" font-family="Segoe UI, Arial, sans-serif">
  <rect width="${W}" height="${H}" fill="#fffdf6"/>
  <rect x="24" y="24" width="${W - 48}" height="${H - 48}" fill="none" stroke="#00a3c4" stroke-width="10" rx="18"/>
  <rect x="46" y="46" width="${W - 92}" height="${H - 92}" fill="none" stroke="#f2b705" stroke-width="3" rx="12"/>
  ${horn(70, 70, 1, 1)}${horn(W - 70, 70, -1, 1)}${horn(70, H - 70, 1, -1)}${horn(W - 70, H - 70, -1, -1)}
  <circle cx="${W / 2}" cy="150" r="56" fill="#f2b705"/>
  ${Array.from({ length: 32 }, (_, i) => { const a = i * Math.PI / 16; return `<line x1="${W / 2 + 64 * Math.cos(a)}" y1="${150 + 64 * Math.sin(a)}" x2="${W / 2 + 80 * Math.cos(a)}" y2="${150 + 80 * Math.sin(a)}" stroke="#f2b705" stroke-width="4"/>`; }).join("")}
  <text x="${W / 2}" y="310" text-anchor="middle" font-size="76" font-weight="700" fill="#00708a" letter-spacing="8">${esc(t("cert.title"))}</text>
  <text x="${W / 2}" y="375" text-anchor="middle" font-size="28" fill="#5f707a">${esc(t("cert.awarded"))}</text>
  <text x="${W / 2}" y="455" text-anchor="middle" font-size="60" font-weight="700" fill="#17262e">${esc(p.name)}</text>
  <line x1="${W / 2 - 300}" y1="480" x2="${W / 2 + 300}" y2="480" stroke="#dbe5ea" stroke-width="3"/>
  <text x="${W / 2}" y="540" text-anchor="middle" font-size="30" fill="#17262e">${esc(t("cert.for"))}</text>
  <text x="${W / 2}" y="590" text-anchor="middle" font-size="26" fill="#5f707a">${esc(result)}</text>
  <text x="160" y="${H - 125}" font-size="24" fill="#5f707a">${esc(date)}</text>
  <text x="${W - 160}" y="${H - 125}" text-anchor="end" font-size="28" font-weight="700" fill="#00a3c4">QazaqGeo <tspan fill="#f2b705">Quest</tspan></text>
</svg>`;
}

async function showCertificate(r) {
  const svg = certificateSvg(r);
  const url = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  const res = await modal(t("cert.title"), `<img class="cert-img" src="${url}" alt="${t("cert.title")}"><p class="muted small">${t("cert.note")}</p>`,
    [{ text: t("btn.cancel"), value: null }, { text: t("cert.download"), primary: true, value: "png" }]);
  if (res !== "png") return;
  const save = (href, ext) => {
    const a = document.createElement("a");
    a.download = `qazaqgeo-gramota-${r.players[0].name}.${ext}`;
    a.href = href;
    a.click();
  };
  const img = new Image();
  img.onload = () => {
    const c = document.createElement("canvas");
    c.width = 1200; c.height = 850;
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    try { save(c.toDataURL("image/png"), "png"); }
    catch { save(url, "svg"); }            // старый Safari не даёт снять PNG с SVG — отдаём сам SVG
  };
  img.onerror = () => save(url, "svg");
  img.src = url;
}

// ---------- результаты ----------
function ring(value) {
  const r = 62, c = 2 * Math.PI * r;
  return `<svg class="score-ring" viewBox="0 0 150 150"><circle cx="75" cy="75" r="${r}" fill="none" stroke="var(--line)" stroke-width="12"/>
    <circle cx="75" cy="75" r="${r}" fill="none" stroke="var(--sky)" stroke-width="12" stroke-linecap="round"
      stroke-dasharray="${c * value} ${c}" transform="rotate(-90 75 75)"/>
    <text x="75" y="82" text-anchor="middle" font-size="28" font-weight="800" fill="var(--text)">${pct(value)}</text></svg>`;
}
function verdict(a) {
  if (a >= .9) return t("verdict.excellent");
  if (a >= .7) return t("verdict.good");
  if (a >= .4) return t("verdict.ok");
  return t("verdict.weak");
}
async function viewResults() {
  const r = state.result;
  if (!r) { location.hash = "#/menu"; return; }
  showAchievements(r.achievements);
  const p = r.players[0], duel = r.players.length > 1;
  app.innerHTML = `<div class="card"><div class="result-hero">
      ${duel ? `<div style="font-size:64px;text-align:center">${r.winner ? "🏆" : "🤝"}</div>` : ring(p.accuracy)}
      <div><div class="muted">${esc(r.mode_name)} · ${Math.round(r.duration)} ${t("unit.sec")}</div>
        ${duel ? `<h1>${r.winner ? t("res.winner", { name: esc(r.winner) }) : t("res.draw")}</h1>
          <div class="table-wrap"><table class="table" style="max-width:520px"><tr><th>${t("col.player")}</th><th>${t("hud.points")}</th><th>${t("col.correct")}</th><th>${t("hud.streak")}</th></tr>
          ${[...r.players].sort((a, b) => b.score - a.score).map(x => `<tr><td>${esc(x.name)}</td><td><b>${x.score}</b></td><td>${x.correct}/${x.answered}</td><td>${x.best_streak}</td></tr>`).join("")}</table></div>`
        : `<div class="score-big">${p.score} <span style="font-size:20px">${t("res.points", { n: p.score })}</span></div>
          <p style="margin-top:8px">${t("res.summary", { n: p.correct, total: p.answered, streak: p.best_streak })}</p>
          <p>${r.record ? `<span class="badge gold">🏆 ${t("res.record")}</span>` : `<span class="muted">${t("res.your_record", { n: Math.max(r.previous_best, p.score) })}</span>`}</p>
          <p><b>${verdict(p.accuracy)}</b></p>`}
      </div></div>
      <div class="row" style="margin-top:18px"><button class="btn primary" id="again">${t("res.again")}</button>
        ${certificateEarned(r) ? `<button class="btn gold" id="cert">${t("cert.btn")}</button>` : ""}
        <a class="btn" href="#/stats">${t("nav.stats")}</a><a class="btn" href="#/menu">${t("btn.menu")}</a></div></div>
    ${r.travel ? `<h2 style="margin-top:24px">🧭 ${t("travel.route", { km: fmtNum(r.travel.km) })}</h2>
      <p class="muted">${r.travel.route.map(s => esc(s.name)).join(" → ")}</p><div class="card" id="routeMap"></div>` : ""}
    ${r.achievements.length ? `<h2 style="margin-top:24px">${t("res.new_ach")}</h2><div class="ach-list">${r.achievements.map(a =>
      `<div class="ach"><span class="big">${a.icon}</span><div><b>${esc(a.title)}</b><small>${esc(a.description)}</small></div></div>`).join("")}</div>` : ""}
    <h2 style="margin-top:24px">${r.mistakes.length ? t("res.mistakes", { n: r.mistakes.length }) : t("res.no_mistakes") + " 🎉"}</h2>
    ${r.mistakes.length ? `<div class="card table-wrap" style="padding:6px 10px"><table class="table">
      <tr>${duel ? `<th>${t("col.player")}</th>` : ""}<th>${t("col.question")}</th><th>${t("col.given")}</th><th>${t("col.answer")}</th></tr>
      ${r.mistakes.map(m => `<tr>${duel ? `<td>${esc(m.player)}</td>` : ""}<td>${esc(m.question)}<div class="muted small">${esc(m.explanation)}</div></td>
        <td style="color:var(--bad)">${esc(m.given)}</td><td style="color:var(--ok)"><b>${esc(m.answer)}</b></td></tr>`).join("")}</table></div>` : ""}`;
  document.getElementById("cert")?.addEventListener("click", () => showCertificate(r));
  document.getElementById("again").onclick = () => startGame(r.mode, r.category, duel ? r.players.map(x => x.name) : null, state.lastOpts || {});
  if (r.travel) {
    await loadMap();
    const ctl = createMap(document.getElementById("routeMap"), { labels: true });
    ctl.lock();
    ctl.route(r.travel.route);
  }
}

// ---------- статистика ----------
function lineChart(points) {
  const W = 420, H = 190, L = 34, R = 10, T = 12, B = 26;
  if (!points.length) return `<div class="empty">${t("stats.no_data")}</div>`;
  const step = points.length > 1 ? (W - L - R) / (points.length - 1) : 0;
  const xy = points.map((p, i) => [points.length > 1 ? L + i * step : (W + L - R) / 2, H - B - (H - T - B) * p.accuracy]);
  const grid = [0, .5, 1].map(v => { const y = H - B - (H - T - B) * v; return `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="var(--line)"/><text x="${L - 6}" y="${y + 4}" text-anchor="end">${v * 100}%</text>`; }).join("");
  const labels = points.map((p, i) => `<text x="${xy[i][0]}" y="${H - 8}" text-anchor="middle">${p.day.slice(8, 10)}.${p.day.slice(5, 7)}</text>`).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" width="100%">${grid}
    ${xy.length > 1 ? `<polyline fill="none" stroke="var(--sky)" stroke-width="2.5" points="${xy.map(p => p.join(",")).join(" ")}"/>` : ""}
    ${xy.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="4" fill="var(--sky-dark)"><title>${pct(points[i].accuracy)}, ${t("stats.answers", { n: points[i].answers })}</title></circle>`).join("")}${labels}</svg>`;
}

// ---------- нейросеть: карта знаний ----------
/** Цвет шанса: красный (≤30 %) → золотой (60 %) → зелёный (≥90 %). */
function chanceColor(v) {
  const stops = [[0.3, [207, 63, 53]], [0.6, [242, 183, 5]], [0.9, [35, 144, 90]]];
  if (v <= stops[0][0]) return `rgb(${stops[0][1]})`;
  for (let i = 1; i < stops.length; i++) {
    const [x1, c1] = stops[i - 1], [x2, c2] = stops[i];
    if (v <= x2) { const k = (v - x1) / (x2 - x1); return `rgb(${c1.map((c, j) => Math.round(c + (c2[j] - c) * k))})`; }
  }
  return `rgb(${stops[2][1]})`;
}
function aiTab(ai) {
  const m = ai.metrics || {};
  const hostBtn = state.boot.host.is_host ? `<button class="btn" id="retrain" ${ai.running ? "disabled" : ""}>${ai.running ? t("ai.training") : t("ai.retrain")}</button>` : "";
  if (!ai.ready) {
    return `<div class="card ai-intro"><h2>🧠 ${t("ai.still_learning")}</h2>
      <p>${t("ai.still_text", { n: ai.trained_on, total: ai.need })}</p>
      <div class="bar" style="max-width:360px"><div style="width:${Math.min(100, ai.trained_on / ai.need * 100)}%;background:var(--sky)"></div></div>
      ${hostBtn ? `<p style="margin-top:14px">${hostBtn}</p>` : ""}</div>`;
  }
  return `<div class="grid-ai">
    <div class="card"><h2>${t("ai.kmap")}</h2>
      <p class="muted small">${t("ai.kmap_text")}</p>
      <div id="kmap"></div>
      <div class="kscale"><span>30 %</span><i></i><span>90 %</span></div></div>
    <div class="card"><h2>${t("ai.how")}</h2>
      <p>${t("ai.how_text")}</p>
      <div class="kpis small-kpis">
        <div class="stat"><b>${fmtNum(ai.trained_on)}</b><span>${t("ai.learned")}</span></div>
        ${m.accuracy !== undefined ? `<div class="stat"><b>${pct(m.accuracy)}</b><span>${t("ai.guesses")}</span></div>
        <div class="stat"><b>${pct(m.baseline_accuracy)}</b><span>${t("ai.baseline")}</span></div>` : ""}</div>
      ${m.accuracy !== undefined ? `<p class="muted small">${t("ai.check", { n: m.samples })}</p>` : `<p class="muted small">${t("ai.check_later")}</p>`}
      <h3 style="margin-top:14px">${t("ai.attention")}</h3>
      ${ai.importance.map(([name, w]) => `<div class="bar-row"><span>${esc(name)}</span><div class="bar"><div style="width:${Math.min(100, w * 250)}%;background:var(--sky)"></div></div>
        <span class="muted small">${pct(w)}</span></div>`).join("")}
      ${hostBtn ? `<p style="margin-top:14px">${hostBtn}</p>` : ""}</div></div>`;
}
async function aiTabMounted(ai) {
  document.getElementById("retrain")?.addEventListener("click", async () => {
    const st = await api("/api/ai/retrain", {});
    toast(st.running ? t("ai.training_toast") : t("done"));
    setTimeout(() => location.hash === "#/stats" && viewStats("ai"), 4000);
  });
  if (!ai.ready) return;
  await loadMap();
  const ctl = createMap(document.getElementById("kmap"), { labels: true, hover: true });
  ctl.paint(ai.knowledge, chanceColor, v => t("ai.chance_short", { p: pct(v) }));
}

async function viewStats(tab = "overview") {
  const s = await api("/api/stats"), tot = s.totals, modes = state.boot.modes;
  const kpi = (v, l) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`;
  app.innerHTML = `<div class="page-head"><div><h1>${t("nav.stats")}</h1><p class="muted">${t("col.player")}: ${esc(s.player)}</p></div>
      <button class="btn danger" id="reset">${t("stats.reset")}</button></div>
    <div class="kpis">${kpi(tot.games, t("kpi.games"))}${kpi(`${tot.correct}/${tot.total}`, t("kpi.correct"))}${kpi(pct(tot.accuracy), t("kpi.accuracy"))}
      ${kpi(tot.best_score, t("kpi.best"))}${kpi(tot.best_streak, t("kpi.best_streak"))}${kpi(`${s.viewed}/${s.regions_total}`, t("kpi.viewed"))}</div>
    <div class="tabs" role="tablist"><button class="active" data-tab="overview">${t("stats.overview")}</button><button data-tab="ai">${t("stats.ai")}</button><button data-tab="board">${t("stats.board")}</button><button data-tab="history">${t("stats.history")}</button></div>
    <div id="tab"></div>`;
  const tabs = {
    overview: () => `<div class="grid-3">
        <div class="card"><h2>${t("stats.by_topic")}</h2>${Object.entries(s.categories).map(([k, c]) => `<div class="bar-row"><span>${esc(c.label)}</span>
          <div class="bar"><div style="width:${c.total ? c.correct / c.total * 100 : 0}%;background:${CAT_COLORS[k]}"></div></div>
          <span class="muted small">${c.total ? `${pct(c.correct / c.total)} (${c.correct}/${c.total})` : "—"}</span></div>`).join("")}</div>
        <div class="card"><h2>${t("stats.by_day")}</h2>${lineChart(s.progress)}</div>
        <div class="card"><h2>${t("stats.weak")}</h2>${s.weak.length ? `<table class="table">${s.weak.map(w =>
          `<tr><td>${esc(w.name)}</td><td style="color:var(--bad)">${t("stats.errors", { p: pct(w.error_rate) })}</td></tr>`).join("")}</table>
          <button class="btn" style="margin-top:12px" id="review">🔁 ${esc(modes.review)}</button>` : `<p class="muted">${t("stats.not_enough")}</p>`}</div></div>
      <h2 style="margin-top:22px">${t("stats.achievements", { n: s.achievements.filter(a => a.unlocked).length, total: s.achievements.length })}</h2>
      <div class="ach-list">${s.achievements.map(a => `<div class="ach ${a.unlocked ? "" : "locked"}"><span class="big">${a.unlocked ? a.icon : "🔒"}</span>
        <div><b>${esc(a.title)}</b><small>${esc(a.description)}</small>${a.unlocked ? `<small>${t("stats.unlocked", { date: esc(a.unlocked.slice(0, 10)) })}</small>` : ""}</div></div>`).join("")}</div>`,
    board: () => `<div class="row" style="margin-bottom:12px"><label>${t("col.mode")}: <select class="input" id="boardMode"><option value="">${t("stats.all_modes")}</option>
        ${Object.entries(modes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label></div><div class="card table-wrap" id="board"></div>`,
    ai: () => aiTab(s.ai),
    history: () => `<div class="card table-wrap">${s.history.length ? `<table class="table"><tr><th>${t("col.date")}</th><th>${t("col.mode")}</th><th>${t("col.player")}</th><th>${t("hud.points")}</th><th>${t("col.correct")}</th></tr>
      ${s.history.map(x => `<tr><td>${fmtDate(x.played_at)} ${esc(x.played_at.slice(11, 16))}</td><td>${esc(x.mode_name)}</td><td>${esc(x.player)}</td><td><b>${x.score}</b></td><td>${x.correct}/${x.total}</td></tr>`).join("")}</table>`
      : `<div class="empty">${t("stats.no_games")}</div>`}</div>`,
  };
  const loadBoard = async () => {
    const rows = await api("/api/leaderboard?mode=" + document.getElementById("boardMode").value);
    const medal = i => ["🥇", "🥈", "🥉"][i] || i + 1;
    document.getElementById("board").innerHTML = rows.length ? `<table class="table"><tr><th>${t("col.place")}</th><th>${t("col.player")}</th><th>${t("col.best")}</th><th>${t("col.games")}</th><th>${t("col.accuracy")}</th></tr>
      ${rows.map((r, i) => `<tr class="${r.me ? "me" : ""}"><td>${medal(i)}</td><td>${esc(r.player)}</td><td><b>${r.score}</b></td><td>${r.games}</td><td>${r.total ? pct(r.correct / r.total) : "—"}</td></tr>`).join("")}</table>`
      : `<div class="empty">${t("stats.nobody")}</div>`;
  };
  const show = name => {
    app.querySelectorAll(".tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
    document.getElementById("tab").innerHTML = tabs[name]();
    if (name === "board") { document.getElementById("boardMode").onchange = loadBoard; loadBoard(); }
    if (name === "ai") aiTabMounted(s.ai);
    document.getElementById("review")?.addEventListener("click", () => startGame("review"));
  };
  app.querySelectorAll(".tabs button").forEach(b => b.onclick = () => show(b.dataset.tab));
  show(tabs[tab] ? tab : "overview");
  document.getElementById("reset").onclick = async () => {
    if (!await confirmBox(t("stats.reset_q"), t("stats.reset_text"), t("btn.reset"))) return;
    await api("/api/stats/reset", {}); toast(t("stats.reset_done")); viewStats();
  };
}

// ---------- настройки ----------
async function viewSettings() {
  await refreshBoot();
  const st = state.boot.settings, b = state.boot, host = b.host.is_host;
  const lock = host ? "" : "disabled";
  const hostNote = host ? "" : b.host.server
    ? `<p class="note">${t("set.teacher_note")}</p>`
    : `<p class="note">${t("set.host_note")}</p>`;
  const photos = await api("/api/photos");
  const credits = await api("/api/credits");
  app.innerHTML = `<div class="page-head"><div><h1>${t("nav.settings")}</h1><p class="muted">${t("col.player")}: ${esc(b.player)}</p></div></div>
  <div class="grid-2">
    <div class="card span-2"><h2>${t("set.lang")}</h2>
      <p class="muted small">${t("set.lang_note")}</p>${langSwitch()}
      <h3 class="setup-h" style="margin-top:16px">${t("set.theme")}</h3>
      <div class="chips theme-choice" role="radiogroup" aria-label="${t("set.theme")}">${[["light", "set.theme_light"], ["dark", "set.theme_dark"], ["auto", "set.theme_auto"]]
        .map(([v, key]) => `<label class="chip"><input type="radio" name="theme" value="${v}" ${v === theme.get() ? "checked" : ""}><span>${t(key)}</span></label>`).join("")}</div></div>
    ${b.host.server ? `<div class="card span-2 lan"><h2>${t("set.server")}</h2>
      <p>${t("set.server_text")}</p>
      <p class="lan-url">${esc(b.host.public_url || location.origin)}</p>
      <p class="muted small">${t("set.server_note")}</p></div>` : ""}
    ${b.host.lan && !b.host.server && host ? `<div class="card span-2 lan"><h2>${t("set.lan")}</h2>
      <p>${t("set.lan_text")}</p>
      ${b.host.urls.length ? b.host.urls.map(u => `<p class="lan-url">${esc(u)}</p>`).join("") : `<p class="error-text">${t("set.lan_error")}</p>`}</div>` : ""}
    <div class="card"><h2>${t("set.game")}</h2>${hostNote}
      <p class="muted small">${t("set.game_note")}</p>
      <div class="field"><span>${t("set.len")}</span><select class="input" id="len" ${lock}>${st.choices.quiz_length.map(v => `<option value="${v}" ${v === st.quiz_length ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><span>${t("set.time")}</span><select class="input" id="lim" ${lock}>${st.choices.time_limit.map(v => `<option value="${v}" ${v === st.time_limit ? "selected" : ""}>${fmtMinutes(v)}</option>`).join("")}</select></div>
      <div class="field"><span>${t("set.timed")}</span><select class="input" id="sec" ${lock}>${st.choices.timed_seconds.map(v => `<option value="${v}" ${v === st.timed_seconds ? "selected" : ""}>${fmtSeconds(v)}</option>`).join("")}</select></div>
      <div class="field"><span>${t("set.sound")}</span><label class="switch"><input type="checkbox" id="snd" ${st.sound ? "checked" : ""} ${lock}><span></span></label></div>
      <div class="field"><span>${t("set.labels")}</span><label class="switch"><input type="checkbox" id="lbl" ${st.show_labels ? "checked" : ""} ${lock}><span></span></label></div>
    </div>
    <div class="card"><h2>${t("set.photos")}</h2>
      <p id="photoStatus"></p>
      <div class="progress"><div id="photoBar"></div></div>
      <p class="muted small">${t("set.photos_note")}</p>${hostNote}
      <button class="btn primary" id="dl" ${lock}>${t("set.dl")}</button>
      ${photos.extra_total ? `<p class="small" id="extraStatus"></p>
        <button class="btn" id="dlAll" ${lock}>${t("set.dl_all", { n: fmtNum(photos.extra_total), mb: Math.round(photos.extra_total * 0.12) })}</button>` : ""}</div>
    <div class="card"><h2>${t("set.results")}</h2>
      <p class="muted">${t("set.results_note")}</p>
      <div class="row">${host ? `<button class="btn" data-csv="1">${t("set.csv_all")}</button><a class="btn" href="#/teacher">🧑‍🏫 ${t("nav.teacher")}</a>` : ""}<button class="btn" data-csv="0">${t("set.csv_me")}</button></div>
      <hr style="border:0;border-top:1px solid var(--line);margin:18px 0">
      <div class="row"><button class="btn" id="logout">${t("player.change")}</button>${!b.host.server || host ? `<button class="btn danger" id="del">${t("set.delete")}</button>` : ""}</div></div>
    ${b.host.server && b.host.admin ? `<div class="card"><h2>${t("set.key")}</h2>
      ${host ? `<p>✓ ${t("set.key_in")}</p>
        <button class="btn" id="adminOut">${t("set.key_out")}</button>`
      : `<p class="muted">${t("set.key_note")}</p>
        <div class="row"><input class="input grow" id="adminKey" type="password" autocomplete="current-password" placeholder="${t("set.key")}" aria-label="${t("set.key")}">
        <button class="btn primary" id="adminIn">${t("set.key_enter")}</button></div>`}</div>` : ""}
    <div class="card"><h2>${t("set.about")}</h2>
      <p><b>${esc(b.app.name)} ${esc(b.app.version)}</b> — ${t("set.about_text")}</p>
      <div class="install-slot"></div>
      <p class="muted small">${t("set.sources")}</p>
      <details><summary>${t("set.photo_authors", { n: credits.length })}</summary><div class="credits">${credits.map(c =>
        `<div>• ${esc(c.name)}: ${esc(c.author || t("photo.no_author"))}, ${esc(c.license)} — <a href="${esc(c.source)}" target="_blank" rel="noopener">${t("set.source")}</a></div>`).join("")}</div></details></div>
  </div>`;
  app.querySelectorAll("[data-csv]").forEach(btn => btn.onclick = () =>
    downloadFile(`/api/export.csv?all=${btn.dataset.csv}&p=${encodeURIComponent(b.player)}`, "qazaqgeo_results.csv"));
  const adminIn = document.getElementById("adminIn");
  if (adminIn) {
    const tryKey = async () => {
      const key = document.getElementById("adminKey").value.trim();
      if (!key) return toast(t("set.key_empty"), "error");
      adminKey.set(key);
      await refreshBoot();
      if (state.boot.host.is_host) { toast(t("set.key_ok")); viewSettings(); }
      else { adminKey.set(""); toast(t("set.key_bad"), "error"); }
    };
    adminIn.onclick = tryKey;
    document.getElementById("adminKey").onkeydown = e => { if (e.key === "Enter") tryKey(); };
  }
  document.getElementById("adminOut")?.addEventListener("click", () => { adminKey.set(""); viewSettings(); });
  const save = async () => {
    try {
      state.boot.settings = await api("/api/settings", { quiz_length: +len.value, time_limit: +lim.value, timed_seconds: +sec.value, sound: snd.checked, show_labels: lbl.checked });
      toast(t("set.saved"));
    } catch (e) { toast(e.message, "error"); }
  };
  const [len, lim, sec, snd, lbl] = ["len", "lim", "sec", "snd", "lbl"].map(id => document.getElementById(id));
  [len, lim, sec, snd, lbl].forEach(el => el.onchange = save);

  let poll = null;
  const showPhotos = p => {
    const done = p.running ? t("set.dl_progress", { n: p.done, total: p.todo, name: p.current }) : t("set.dl_have", { n: p.have, total: p.total });
    document.getElementById("photoStatus").textContent = done;
    document.getElementById("photoBar").style.width = (p.running ? (p.todo ? p.done / p.todo : 0) : p.have / p.total) * 100 + "%";
    const btn = document.getElementById("dl");
    btn.disabled = !host || p.running || p.have === p.total;
    btn.textContent = p.have === p.total ? t("set.dl_done") + " ✓" : p.running ? t("set.dl_running") : t("set.dl");
    const all = document.getElementById("dlAll"), extra = document.getElementById("extraStatus");
    if (extra) extra.textContent = t("set.dl_extra", { n: fmtNum(p.extra_have), total: fmtNum(p.extra_total) });
    if (all) all.disabled = !host || p.running || p.extra_have === p.extra_total;
  };
  showPhotos(photos);
  const watch = () => {
    poll = setInterval(async () => {
      const p = await api("/api/photos").catch(() => null);
      if (!p) return;
      showPhotos(p);
      if (!p.running) {
        clearInterval(poll); poll = null; state.boot = null; await refreshBoot();
        if (p.report) {
          if (p.report.failed.length) modal(t("set.photos"), `<p>${t("set.dl_report", { n: p.report.downloaded, failed: p.report.failed.length })}</p><p class="muted">${t("set.dl_retry")}</p>`);
          else toast(t("set.dl_ok", { n: p.report.downloaded }));
        }
      }
    }, 500);
  };
  if (photos.running) watch();
  document.getElementById("dl").onclick = async () => { showPhotos(await api("/api/photos/download", {})); watch(); };
  const dlAll = document.getElementById("dlAll");
  if (dlAll) dlAll.onclick = async () => { showPhotos(await api("/api/photos/download", { extended: true })); watch(); };
  leaveHook = () => poll && clearInterval(poll);

  bindLangSwitch();
  app.querySelectorAll('input[name="theme"]').forEach(el => el.onchange = () => theme.set(el.value));
  document.getElementById("logout").onclick = async () => { await api("/api/logout", {}); forgetPlayer(); };
  renderInstall();
  if (document.getElementById("del")) document.getElementById("del").onclick = async () => {
    if (!await confirmBox(t("set.delete_q"), t("set.delete_text", { name: b.player }), t("btn.delete"))) return;
    await api("/api/player/delete", {}); forgetPlayer();
  };
}

// ---------- профиль ученика (v1.8) ----------
// Аватар: эмодзи из профиля или первая буква имени
const avaHtml = (name, avatar, cls = "ava") => `<span class="${cls}${avatar ? " emoji" : ""}" aria-hidden="true">${avatar ? esc(avatar) : esc((name || "?")[0].toUpperCase())}</span>`;
const LEVEL_KEYS = ["level.1", "level.2", "level.3", "level.4", "level.5", "level.6"];   // звания по уровням
const levelTitle = n => t(LEVEL_KEYS[Math.min(n, LEVEL_KEYS.length) - 1]);
const fmtDate = s => s ? esc(s.slice(0, 10).split("-").reverse().join(".")) : "—";

async function downloadFile(url, filename) {
  try {
    const res = await fetch(url, { headers: authHeaders() });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || t("err.code", { code: res.status }));
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: filename });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 2000);
  } catch (e) { toast(e.message, "error"); }
}

function topicBars(topics) {
  return topics.map(c => `<div class="bar-row"><span>${esc(c.label)}</span>
    <div class="bar"><div style="width:${c.total ? c.correct / c.total * 100 : 0}%;background:${CAT_COLORS[c.code]}"></div></div>
    <span class="muted small">${c.total ? `${pct(c.correct / c.total)} (${c.correct}/${c.total})` : "—"}</span></div>`).join("");
}

function profileKpis(p) {
  const kpi = (v, l, cls = "") => `<div class="stat ${cls}"><b>${v}</b><span>${l}</span></div>`;
  return `<div class="kpis">${kpi(p.totals.games, t("kpi.games"))}${kpi(pct(p.totals.accuracy), t("kpi.accuracy"))}
    ${kpi(p.totals.best_score, t("kpi.best"))}${kpi(`🔥 ${p.days.streak}`, t("prof.days_streak"), p.days.streak ? "hot" : "")}
    ${kpi(p.rank ? `#${p.rank}` : "—", p.rank ? t("prof.rank", { n: p.players_total }) : t("prof.rank_none"))}${kpi(`${p.achievements}/${p.achievements_total}`, t("prof.achievements"))}</div>`;
}

function levelCard(p) {
  const lv = p.level;
  return `<div class="level"><div class="level-top"><span class="badge gold">${t("prof.level", { n: lv.level })}</span>
      <b>${levelTitle(lv.level)}</b><span class="muted small">${t("prof.xp", { xp: fmtNum(lv.xp), next: fmtNum(lv.to) })}</span></div>
    <div class="bar level-bar"><div style="width:${lv.progress * 100}%"></div></div></div>`;
}

function insightsHtml(p) {
  const item = (ico, label, value) => `<div class="insight"><span>${ico}</span><div><small>${label}</small><b>${value ? esc(value) : "—"}</b></div></div>`;
  return `<div class="insights">${item("💪", t("prof.strong"), p.strong_topic)}${item("🎯", t("prof.weak"), p.weak_topic)}
    ${item("❤️", t("prof.fav_mode"), p.favourite_mode)}${item("🗺️", t("kpi.viewed"), `${p.viewed}/${p.regions_total}`)}
    ${item("📅", t("prof.days"), String(p.days.days))}${item("🕒", t("prof.since"), p.created_at && p.created_at.slice(0, 10).split("-").reverse().join("."))}</div>`;
}

async function viewProfile() {
  await refreshBoot();
  const p = await api("/api/profile"), b = state.boot;
  if (location.hash.split("?")[0] !== "#/profile") return;   // пока ждали ответ, ушли на другой экран
  app.innerHTML = `<section class="card profile-hero">
      <div class="profile-ava">${avaHtml(p.player, p.avatar, "ava big")}</div>
      <div class="grow"><h1>${esc(p.player)}</h1>
        <p class="muted">${p.group ? `${t("prof.group")}: <b>${esc(p.group)}</b>` : t("prof.no_group")}</p>
        ${levelCard(p)}</div>
      <div class="profile-actions"><a class="btn" href="#/stats">📊 ${t("nav.stats")}</a>
        ${b.host.is_host && (b.host.lan || b.players.length > 1) ? `<a class="btn" href="#/teacher">🧑‍🏫 ${t("nav.teacher")}</a>` : ""}
        <button class="btn" id="switch">${t("player.change")}</button></div>
    </section>
    ${profileKpis(p)}
    <div class="grid-2">
      <div class="card"><h2>${t("prof.about")}</h2>${insightsHtml(p)}</div>
      <div class="card"><h2>${t("stats.by_topic")}</h2>${topicBars(p.topics)}</div>
      <div class="card span-2"><h2>${t("prof.edit")}</h2>
        <form id="profForm" autocomplete="off">
          <h3 class="setup-h">${t("prof.avatar")}</h3>
          <div class="avatars" role="radiogroup" aria-label="${t("prof.avatar")}">
            <label class="ava-pick"><input type="radio" name="ava" value="" ${p.avatar ? "" : "checked"}><span>${esc(p.player[0].toUpperCase())}</span></label>
            ${p.avatars.map(a => `<label class="ava-pick"><input type="radio" name="ava" value="${esc(a)}" ${a === p.avatar ? "checked" : ""}><span>${esc(a)}</span></label>`).join("")}</div>
          <div class="grid-2 prof-fields">
            <label class="lbl">${t("prof.name")}<input class="input" id="profName" maxlength="20" value="${esc(p.player)}"></label>
            <label class="lbl">${t("prof.group")}<input class="input" id="profGroup" maxlength="20" value="${esc(p.group)}" placeholder="${t("prof.group_ph")}"></label>
          </div>
          <div class="error-text" id="profError"></div>
          <button class="btn primary" type="submit">${t("prof.save")}</button>
        </form></div>
    </div>`;
  document.getElementById("switch").onclick = async () => { await api("/api/logout", {}); forgetPlayer(); };
  document.getElementById("profForm").onsubmit = async e => {
    e.preventDefault();
    const avatar = app.querySelector('input[name="ava"]:checked')?.value ?? "";
    try {
      const r = await api("/api/profile", { avatar, group: document.getElementById("profGroup").value, name: document.getElementById("profName").value });
      store.set(r.player);
      toast(t("prof.saved"));
      await viewProfile();
      window.scrollTo(0, 0);
    } catch (err) { document.getElementById("profError").textContent = err.message; }
  };
}

// ---------- панель учителя (v1.8) ----------
const kb = n => n >= 1048576 ? `${(n / 1048576).toFixed(1)} ${t("unit.mb")}` : `${Math.max(1, Math.round(n / 1024))} ${t("unit.kb")}`;
const accCell = a => a === null || a === undefined ? `<span class="muted">—</span>`
  : `<span class="acc ${a >= .8 ? "good" : a >= .5 ? "mid" : "low"}">${pct(a)}</span>`;

async function viewTeacher() {
  await refreshBoot();
  const b = state.boot;
  if (!b.host.is_host) {
    app.innerHTML = `<div class="card empty"><h2>🧑‍🏫 ${t("nav.teacher")}</h2>
      <p>${b.host.server ? t("set.teacher_note") : t("set.host_note")}</p><a class="btn" href="#/settings">${t("nav.settings")}</a></div>`;
    return;
  }
  const o = await api("/api/admin/overview");
  if (location.hash.split("?")[0] !== "#/teacher") return;   // пока ждали ответ, ушли на другой экран
  const sum = o.summary, db = o.db;
  const kpi = (v, l) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`;
  app.innerHTML = `<div class="page-head"><div><h1>🧑‍🏫 ${t("nav.teacher")}</h1><p class="muted">${t("adm.subtitle")}</p></div>
      <div class="row"><button class="btn" id="csvAll">⬇ ${t("set.csv_all")}</button></div></div>
    <div class="kpis kpis-4">${kpi(sum.players, t("adm.players"))}${kpi(sum.active, t("adm.active"))}${kpi(sum.games, t("kpi.games"))}${kpi(sum.accuracy === null ? "—" : pct(sum.accuracy), t("kpi.accuracy"))}</div>
    <div class="card">
      <div class="row adm-tools">
        <input class="input grow" id="admSearch" type="search" placeholder="${t("adm.search")}" aria-label="${t("adm.search")}">
        <select class="input" id="admGroup" aria-label="${t("prof.group")}"><option value="">${t("adm.all_groups")}</option>
          ${o.groups.map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join("")}<option value="-">${t("adm.no_group")}</option></select>
        <select class="input" id="admSort" aria-label="${t("adm.sort")}">
          ${[["name", "adm.sort_name"], ["last", "adm.sort_last"], ["games", "adm.sort_games"], ["accuracy", "adm.sort_accuracy"], ["best", "adm.sort_best"]]
            .map(([k, key]) => `<option value="${k}">${t(key)}</option>`).join("")}</select>
      </div>
      <div class="table-wrap"><table class="table adm-table" id="admTable"></table></div>
    </div>
    <div class="card db-card"><h2>🗄️ ${t("adm.db")}</h2>
      <div class="db-grid">
        <div><small>${t("adm.db_state")}</small><b class="${db.integrity === "ok" ? "ok-text" : "bad-text"}">${db.integrity === "ok" ? "✓ " + t("adm.db_ok") : "⚠ " + esc(db.integrity)}</b></div>
        <div><small>${t("adm.db_schema")}</small><b>v${db.schema}</b></div>
        <div><small>${t("adm.db_size")}</small><b>${db.size ? kb(db.size) : "—"}</b></div>
        <div><small>${t("adm.db_rows")}</small><b>${fmtNum(db.sessions)} / ${fmtNum(db.answers)}</b></div>
      </div>
      <p class="muted small">${t("adm.db_note")}</p>
      ${db.backups.length ? `<details><summary>${t("adm.backups", { n: db.backups.length })}</summary><ul class="backups">${db.backups.map(x => `<li>${esc(x.file)} <span class="muted">${kb(x.size)}</span></li>`).join("")}</ul></details>` : ""}
      <div class="row" style="margin-top:12px"><button class="btn" id="backupNow">💾 ${t("adm.backup_now")}</button>
        <button class="btn" id="dbDownload">⬇ ${t("adm.db_download")}</button></div></div>`;

  const rows = o.players;
  const render = () => {
    const q = document.getElementById("admSearch").value.trim().toLowerCase();
    const g = document.getElementById("admGroup").value, sort = document.getElementById("admSort").value;
    const list = rows.filter(r => (!q || r.player.toLowerCase().includes(q)) && (!g || (g === "-" ? !r.group : r.group === g)));
    const by = {
      name: (a, c) => a.player.localeCompare(c.player, "ru"), games: (a, c) => c.games - a.games,
      last: (a, c) => (c.last_played || c.last_seen || "").localeCompare(a.last_played || a.last_seen || ""),
      accuracy: (a, c) => (c.accuracy ?? -1) - (a.accuracy ?? -1), best: (a, c) => c.best_score - a.best_score,
    };
    list.sort(by[sort]);
    document.getElementById("admTable").innerHTML = list.length ? `<thead><tr><th>${t("col.player")}</th><th>${t("prof.group")}</th><th>${t("adm.level")}</th>
        <th>${t("col.games")}</th><th>${t("col.accuracy")}</th><th>${t("col.best")}</th><th>${t("adm.last")}</th><th></th></tr></thead><tbody>
      ${list.map(r => `<tr><td><span class="who">${avaHtml(r.player, r.avatar)}<b>${esc(r.player)}</b></span></td><td>${r.group ? `<span class="badge">${esc(r.group)}</span>` : `<span class="muted">—</span>`}</td>
        <td>${r.level}</td><td>${r.games}</td><td>${accCell(r.accuracy)}</td><td>${r.best_score}</td><td>${fmtDate(r.last_played || r.last_seen)}</td>
        <td><button class="btn small-btn" data-open="${esc(r.player)}">${t("adm.open")}</button></td></tr>`).join("")}</tbody>`
      : `<tr><td class="empty">${t("adm.nobody")}</td></tr>`;
    app.querySelectorAll("[data-open]").forEach(btn => btn.onclick = () => openStudent(btn.dataset.open));
  };
  ["admSearch", "admGroup", "admSort"].forEach(id => document.getElementById(id).oninput = render);
  render();
  document.getElementById("csvAll").onclick = () => downloadFile(`/api/export.csv?all=1&p=${encodeURIComponent(b.player)}`, "qazaqgeo_results.csv");
  document.getElementById("dbDownload").onclick = () => downloadFile("/api/admin/stats.db", "qazaqgeo_stats.db");
  document.getElementById("backupNow").onclick = async () => {
    try { await api("/api/admin/backup", {}); toast(t("adm.backup_done")); viewTeacher(); } catch (e) { toast(e.message, "error"); }
  };
}

async function openStudent(name) {
  let p;
  try { p = await api("/api/admin/player?name=" + encodeURIComponent(name)); } catch (e) { return toast(e.message, "error"); }
  const body = `<div class="student-head">${avaHtml(p.player, p.avatar, "ava big")}<div><b>${esc(p.player)}</b>
      <div class="muted small">${p.group ? esc(p.group) + " · " : ""}${t("prof.level", { n: p.level.level })} · ${t("adm.last")}: ${fmtDate(p.last_seen)}</div></div></div>
    ${profileKpis(p)}
    <h3>${t("stats.by_topic")}</h3>${topicBars(p.topics)}
    ${p.weak_regions.length ? `<h3>${t("stats.weak")}</h3><p>${p.weak_regions.map(w => `${esc(w.name)} <span class="muted small">(${t("stats.errors", { p: pct(w.error_rate) })})</span>`).join(", ")}</p>` : ""}
    ${p.history.length ? `<h3>${t("stats.history")}</h3><div class="table-wrap"><table class="table">${p.history.map(x => `<tr><td>${fmtDate(x.played_at)}</td><td>${esc(x.mode_name)}</td><td><b>${x.score}</b></td><td>${x.correct}/${x.total}</td></tr>`).join("")}</table></div>` : `<p class="muted">${t("stats.no_games")}</p>`}`;
  const act = await modal(t("adm.student"), body, [
    { text: t("adm.set_group"), value: "group" }, { text: t("adm.rename"), value: "rename" },
    { text: t("btn.reset"), danger: true, value: "reset" }, { text: t("btn.delete"), danger: true, value: "delete" },
    { text: t("btn.ok"), primary: true, value: null }]);
  const run = async (action, value) => {
    try { await api("/api/admin/player", { name: p.player, action, value }); toast(t("adm.done")); } catch (e) { toast(e.message, "error"); }
    if (action === "delete" && p.player === state.boot.player) { forgetPlayer(); return; }
    if (action === "rename" && p.player === state.boot.player) store.set(value);
    viewTeacher();
  };
  if (act === "group" || act === "rename") {
    const cur = act === "group" ? p.group : p.player;
    const v = await modal(act === "group" ? t("adm.set_group") : t("adm.rename"),
      `<input class="input" id="admValue" maxlength="20" style="width:100%" value="${esc(cur)}" aria-label="${act === "group" ? t("prof.group") : t("prof.name")}">`,
      [{ text: t("btn.cancel"), value: false }, { text: t("prof.save"), primary: true, value: true }]);
    const input = document.getElementById("admValue");
    if (v) run(act, input.value);
  } else if (act === "reset") {
    if (await confirmBox(t("stats.reset_q"), t("adm.reset_text", { name: p.player }), t("btn.reset"))) run("reset");
  } else if (act === "delete") {
    if (await confirmBox(t("set.delete_q"), t("set.delete_text", { name: p.player }), t("btn.delete"))) run("delete");
  }
}

// ---------- установка как приложение (PWA) ----------
// Браузер разрешает установку только по https или на localhost; в режиме класса (http в Wi‑Fi)
// кнопки не будет — тренажёр просто открывается в браузере.
const pwa = { prompt: null };
const isStandalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("/sw.js").catch(() => { /* без service worker всё работает, только без установки */ });
}
window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); pwa.prompt = e; renderInstall(); });
window.addEventListener("appinstalled", () => { pwa.prompt = null; renderInstall(); toast(t("pwa.installed")); });

function renderInstall() {
  let html = "";
  if (!isStandalone()) {
    if (pwa.prompt) html = `<button class="btn install-btn"><span aria-hidden="true">📲</span> ${t("pwa.install")}</button>`;
    else if (isIOS() && window.isSecureContext) html = `<button class="btn install-btn"><span aria-hidden="true">📲</span> ${t("pwa.ios")}</button>`;
  }
  document.querySelectorAll(".install-slot").forEach(el => { el.innerHTML = html; });
  document.querySelectorAll(".install-btn").forEach(btn => btn.onclick = async () => {
    if (pwa.prompt) {
      pwa.prompt.prompt();
      await pwa.prompt.userChoice;
      pwa.prompt = null;
      renderInstall();
      return;
    }
    modal(t("pwa.ios_title"), `<ol class="steps"><li>${t("pwa.ios_1")}</li>
      <li>${t("pwa.ios_2")}</li><li>${t("pwa.ios_3")}</li></ol>
      <p class="muted">${t("pwa.ios_note")}</p>`);
  });
}

// ---------- язык интерфейса ----------
// Кнопки «Қазақша / Русский». Язык хранится на этом устройстве (localStorage),
// поэтому в классе каждый телефон может быть на своём языке.
function langSwitch() {
  return `<div class="chips lang-switch" role="radiogroup" aria-label="${t("set.lang")}">${LANGS.map(([code, name]) =>
    `<label class="chip"><input type="radio" name="lang" value="${code}" ${code === lang.get() ? "checked" : ""}><span>${name}</span></label>`).join("")}</div>`;
}
function bindLangSwitch() {
  app.querySelectorAll('.lang-switch input[name="lang"]').forEach(el => el.onchange = () => setLanguage(el.value));
}
async function setLanguage(code) {
  if (code === lang.get()) return;
  lang.set(code);
  translatePage();                     // шапка из index.html
  updateLangButton();
  state.map = null;                    // подписи карты заново придут с сервера
  if (state.boot) { try { await refreshBoot(); } catch (e) { /* покажет router */ } }
  if (state.boot?.player || location.hash === "#/login") await router();   // перерисовать текущий экран
}
function updateLangButton() {
  const btn = document.getElementById("langBtn");
  btn.textContent = LANGS.find(([code]) => code !== lang.get())[2];   // кнопка показывает, на какой язык переключит
  btn.title = t("set.lang_toggle");
}

// ---------- запуск ----------
translatePage();
updateLangButton();
document.getElementById("langBtn").onclick = () => setLanguage(LANGS.find(([code]) => code !== lang.get())[0]);
document.getElementById("helpBtn").onclick = () => modal(t("help.title"), helpHtml());
document.addEventListener("keydown", e => { if (e.key === "F1") { e.preventDefault(); modal(t("help.title"), helpHtml()); } });
window.addEventListener("hashchange", router);
(async () => {
  try { await refreshBoot(); } catch (e) {
    app.innerHTML = `<div class="card empty"><h2>${t("err.not_running")}</h2><p>${esc(e.message)}</p></div>`; return;
  }
  if (!location.hash || location.hash === "#/") location.hash = state.boot.player ? "#/menu" : "#/login";
  else router();
})();
