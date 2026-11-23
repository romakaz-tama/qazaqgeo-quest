/* QazaqGeo Quest — интерфейс в браузере.
 * Вся логика (вопросы, проверка ответов, баллы, статистика) выполняется на Python.
 * Этот файл только показывает данные и отправляет действия пользователя на сервер.
 */
"use strict";

const app = document.getElementById("app");
const state = { boot: null, map: null, game: null, result: null, lastPlaceId: null };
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
const authHeaders = () => {
  const h = { "X-Player": encodeURIComponent(store.get()) };
  if (adminKey.get()) h["X-Admin-Key"] = encodeURIComponent(adminKey.get());   // в заголовке — только латиница
  return h;
};

async function api(path, body) {
  const headers = authHeaders();
  const opts = body === undefined ? { headers } : { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let res;
  try { res = await fetch(path, opts); } catch (e) {
    throw new Error(state.boot?.host?.server
      ? "Нет связи с сервером. Проверьте интернет и обновите страницу."
      : "Нет связи с программой. Проверьте, что окно QazaqGeo (консоль) не закрыто.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const err = new Error(data.error || "Ошибка " + res.status); err.status = res.status; throw err; }
  return data;
}

function toast(text, kind = "") {
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.textContent = text;
  document.getElementById("toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "gold" ? 5000 : 3500);
}

function modal(title, bodyHtml, buttons = [{ text: "Понятно", primary: true }]) {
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
const confirmBox = (title, text, okText = "Да") =>
  modal(title, `<p>${esc(text)}</p>`, [{ text: "Отмена", value: false }, { text: okText, danger: true, value: true }]);

function showAchievements(list) {
  (list || []).forEach(a => toast(`${a.icon} Новое достижение: ${a.title}`, "gold"));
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
      const t = audioCtx.currentTime + i * 0.11;
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.15, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.16);
      o.connect(g).connect(audioCtx.destination); o.start(t); o.stop(t + 0.18);
    });
  } catch (e) { /* звук необязателен */ }
}

const HELP = `<div class="help"><ol>
<li><b>Карта</b> — нажмите на область или город, чтобы открыть карточку. Цветные точки — достопримечательности.
Колесо мыши, кнопки «+/−» или два пальца на сенсорном экране — масштаб, перетаскивание — сдвиг, «⟲» — исходный вид.</li>
<li><b>Справочник</b> — поиск объектов по названию, теме и региону.</li>
<li><b>Викторины</b> — выберите ответ мышью или клавишами <span class="kbd">1</span>–<span class="kbd">4</span>,
затем <span class="kbd">Enter</span> — следующий вопрос.</li>
<li><b>Найди на карте</b> — щёлкните нужный регион; подписи на карте скрыты.</li>
<li><b>На время</b> — как можно больше верных ответов, пока идёт таймер.</li>
<li><b>Дуэль</b> — два игрока отвечают по очереди за одним компьютером.</li>
<li><b>Работа над ошибками</b> — вопросы по регионам, где вы ошибались.</li>
<li><b>Баллы</b>: 10 / 15 / 20 за лёгкий / средний / сложный вопрос, с 3-го верного ответа подряд — бонус +5…+25.</li>
</ol><p class="muted small" style="margin-top:12px">Справка открывается клавишей <span class="kbd">F1</span>.</p></div>`;

// ---------- шапка и маршрутизация ----------
function updateHeader() {
  const b = state.boot;
  const logged = !!b?.player;
  document.getElementById("topnav").hidden = !logged;
  const chip = document.getElementById("playerChip");
  chip.hidden = !logged;
  if (logged) chip.innerHTML = `<span class="ava">${esc(b.player[0].toUpperCase())}</span><span class="name">${esc(b.player)}</span>`;
  chip.title = "Сменить игрока";
  const route = location.hash.split("?")[0];
  document.querySelectorAll(".topnav a").forEach(a => a.classList.toggle("active", a.getAttribute("href") === route));
}

const routes = {
  "#/login": viewLogin, "#/menu": viewMenu, "#/map": viewMap, "#/reference": viewReference,
  "#/quiz": viewQuiz, "#/results": viewResults, "#/stats": viewStats, "#/settings": viewSettings,
};

let leaveHook = null;   // остановка таймеров при уходе со страницы
async function router() {
  if (leaveHook) { leaveHook(); leaveHook = null; }
  const route = location.hash.split("?")[0] || "#/menu";
  if (!state.boot?.player && route !== "#/login") { location.hash = "#/login"; return; }
  updateHeader();
  const view = routes[route] || viewMenu;
  app.innerHTML = `<div class="loading">Загрузка…</div>`;
  try { await view(); } catch (e) {
    if (e.status === 401) { forgetPlayer(); return; }
    app.innerHTML = `<div class="card empty"><h2>Не удалось открыть раздел</h2><p>${esc(e.message)}</p>
      <a class="btn" href="#/menu">В меню</a></div>`;
  }
  window.scrollTo(0, 0);
  app.focus({ preventScroll: true });
}

async function refreshBoot() {
  state.boot = await api("/api/bootstrap");
  store.set(state.boot.player);   // сервер подтвердил игрока (или профиль удалили на другом устройстве)
  updateHeader();
}
function forgetPlayer() { store.set(""); state.boot.player = ""; location.hash = "#/login"; }

// ---------- вход ----------
async function viewLogin() {
  await refreshBoot();
  const players = state.boot.players;
  app.innerHTML = `<div class="login card">
    <h1>Добро пожаловать!</h1>
    <p class="muted">Изучайте области, города и достопримечательности Казахстана.
      У каждого игрока своя статистика, рекорды и достижения.</p>
    ${players.length ? `<h3>Выберите профиль</h3><div class="profiles">${players.map(p =>
      `<button class="profile-btn" data-name="${esc(p)}"><span class="ava">${esc(p[0].toUpperCase())}</span>${esc(p)}</button>`).join("")}</div>` : ""}
    <h3>${players.length ? "Или создайте новый" : "Создайте профиль"}</h3>
    <form class="row" id="newPlayer" autocomplete="off">
      <input class="input grow" id="playerName" maxlength="40" placeholder="Ваше имя" aria-label="Имя игрока">
      <button class="btn primary" type="submit">Начать</button>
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
  document.getElementById("newPlayer").onsubmit = e => { e.preventDefault(); login(document.getElementById("playerName").value); };
  if (!players.length) document.getElementById("playerName").focus();
}

// ---------- меню ----------
async function viewMenu() {
  await refreshBoot();
  const [stats, photos] = await Promise.all([api("/api/stats"), api("/api/photos")]);
  const b = state.boot, t = stats.totals;
  const tile = (href, ico, title, text, gold = false, attrs = "") =>
    `<a class="tile ${gold ? "gold" : ""}" href="${href}" ${attrs}><span class="ico">${ico}</span><span><b>${title}</b><small>${text}</small></span></a>`;
  app.innerHTML = `
  <section class="hero">
    <div>
      <h1>Сәлем, <span>${esc(b.player)}</span>!</h1>
      <p class="muted">${b.counts.regions} регионов, ${b.counts.places} главных достопримечательностей${b.counts.all > b.counts.places
        ? `, ещё ${fmtNum(b.counts.all - b.counts.places)} мест в расширенной базе` : ""} и ${b.counts.questions} вопросов —
        плюс задания, которые программа составляет сама по карте и фотографиям.</p>
      <div class="install-slot"></div>
    </div>
    <div class="stats-strip">
      <div class="stat"><b>${t.games}</b><span>игр сыграно</span></div>
      <div class="stat"><b>${t.best_score}</b><span>лучший счёт</span></div>
      <div class="stat"><b>${pct(t.accuracy)}</b><span>точность</span></div>
    </div>
  </section>
  ${photos.have < photos.total ? `<div class="notice">📷 <span class="grow">Фото объектов загружены не все (${photos.have} из ${photos.total}).
    Загрузите их один раз — понадобится интернет.</span><a class="btn" href="#/settings">Загрузить</a></div>` : ""}
  <div class="menu-section"><h2>Изучение</h2><div class="tiles">
    ${tile("#/map", "🗺️", "Карта Казахстана", "17 областей и 3 города, слои достопримечательностей")}
    ${tile("#/reference", "📖", "Справочник", "Поиск объектов по названию, теме и региону")}
  </div></div>
  <div class="menu-section"><h2>Викторины</h2><div class="tiles">
    ${tile("#", "🎲", "Всё вперемешку", "Вопросы всех тем, чаще — по вашим слабым регионам", false, 'data-mode="mixed"')}
    ${tile("#", "📚", "Викторина по теме", "Природа, история, культура, экономика…", false, 'data-mode="category"')}
    ${tile("#", "📍", "Найди на карте", "Щёлкните нужный регион", false, 'data-mode="map"')}
    ${tile("#", "📷", "Угадай по фото и описанию", "Что это за место и где оно?", false, 'data-mode="photo"')}
  </div></div>
  <div class="menu-section"><h2>Соревнование</h2><div class="tiles">
    ${tile("#", "⏱️", "На время", "Сколько верных ответов успеете за 1–5 минут?", true, 'data-mode="timed"')}
    ${tile("#", "⚔️", "Дуэль", "Два игрока за одним компьютером", true, 'data-mode="duel"')}
    ${tile("#", "📅", "Ежедневный челлендж", "Одинаковые 15 вопросов для всех сегодня", true, 'data-mode="daily"')}
    ${tile("#", "🔁", "Работа над ошибками", "Только регионы, где были ошибки", true, 'data-mode="review"')}
    ${tile("#/stats", "📊", "Статистика", "Прогресс, рейтинг, достижения", true)}
  </div></div>`;
  app.querySelectorAll("[data-mode]").forEach(el => el.onclick = e => { e.preventDefault(); chooseGame(el.dataset.mode); });
  renderInstall();
}

// ---------- выбор параметров перед игрой ----------
// Оставшееся время: «4:59» для минут, «45 с» под конец
const clock = sec => { const t = Math.max(0, Math.ceil(sec)); return t >= 60 ? `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}` : `${t} с`; };
const fmtMinutes = m => m ? `${m} мин` : "Без ограничения";
const fmtSeconds = sec => sec % 60 ? `${sec} с` : `${sec / 60} мин`;

// Группа «таблеток» с одним выбранным вариантом (обычные радиокнопки — работают с клавиатуры)
function chips(name, values, current, label) {
  return `<div class="chips" role="radiogroup" aria-label="${esc(name)}">${values.map(v =>
    `<label class="chip"><input type="radio" name="${name}" value="${v}" ${v === current ? "checked" : ""}><span>${esc(label(v))}</span></label>`).join("")}</div>`;
}
const chosen = name => +document.querySelector(`#modalBody input[name="${name}"]:checked`).value;

async function chooseGame(mode) {
  if (mode === "daily") return startGame("daily");         // одинаковые 15 вопросов для всех
  const st = state.boot.settings, ch = st.choices;
  const titles = { mixed: "Всё вперемешку", category: "Викторина по теме", map: "Найди на карте",
    photo: "Угадай по фото и описанию", timed: "На время", duel: "Дуэль", review: "Работа над ошибками" };
  let body = "";
  if (mode === "category") {
    const cats = Object.entries(state.boot.categories);
    body += `<h3 class="setup-h">Тема</h3>${chips("cat", cats.map(([k]) => k), state.lastCategory || cats[0][0], k => state.boot.categories[k])}`;
  }
  if (mode === "duel") {
    body += `<form id="duelForm" class="grid-2" autocomplete="off" onsubmit="return false">
      <label>Игрок 1<input class="input" id="p1" style="width:100%" maxlength="40" value="${esc(state.boot.player)}"></label>
      <label>Игрок 2<input class="input" id="p2" style="width:100%" maxlength="40" placeholder="Имя соперника"></label></form>`;
  }
  if (mode === "timed") {
    body += `<h3 class="setup-h">Сколько времени</h3>${chips("sec", ch.timed_seconds, st.timed_seconds, fmtSeconds)}
      <p class="muted small">Вопросы идут без остановки, пока не закончится время.</p>`;
  } else {
    body += `<h3 class="setup-h">Сколько вопросов</h3>${chips("count", ch.quiz_length, st.quiz_length, v => v)}
      <h3 class="setup-h">Время на всю игру</h3>${chips("min", ch.time_limit, st.time_limit, fmtMinutes)}`;
    if (mode === "duel") body += `<p class="muted small">Вопросы делятся поровну, ход переходит по очереди.</p>`;
    if (mode === "review") body += `<p class="muted small">Если ошибок меньше, вопросов будет столько, сколько найдётся.</p>`;
  }
  const extraCount = state.boot.counts.extra;
  if (extraCount && mode !== "duel") {
    body += `<h3 class="setup-h">Какие места</h3>${chips("ext", [0, 1], state.lastExt || 0,
      v => v ? "Все места Казахстана" : "Основные объекты")}
      <p class="muted small">«Все места» добавляют ${fmtNum(extraCount)} озёр, гор, рек, городов и памятников — это сложнее.</p>`;
  }
  const res = await modal(titles[mode] || "Новая игра", `<div class="setup">${body}</div>`,
    [{ text: "Отмена", value: null }, { text: "Начать", primary: true, value: "go" }]);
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
    if (mode === "duel" && e.status === 400) { await modal("Дуэль", `<p class="error-text">${esc(e.message)}</p>`); return chooseGame("duel"); }
    modal("Нельзя начать игру", `<p>${esc(e.message)}</p>`);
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
  wrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Карта Казахстана">
      ${pinDefs()}<g class="regions">${regions}</g><g class="cities">${cities}</g><g class="labels">${labels}</g><g class="places"></g></svg>
    <div class="map-controls"><button title="Приблизить" data-z="1.4">+</button><button title="Отдалить" data-z="0.7">−</button><button title="Исходный вид" data-z="0">⟲</button></div>
    <div class="map-hint" hidden></div><div class="map-attr">${esc(m.attribution)}</div>`;
  container.appendChild(wrap);
  const svg = wrap.querySelector("svg"), hint = wrap.querySelector(".map-hint");
  let vb = { x: 0, y: 0, w: W, h: H }, locked = false;
  const apply = () => {
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
    const k = W / vb.w;                      // размеры точек и подписей не растут при увеличении
    if (wrap.classList.contains("dense")) {               // тысячи сёл — простые мелкие точки
      const dotR = 1.8 / Math.sqrt(k);
      svg.querySelectorAll(".place-dot").forEach(c => c.setAttribute("r", dotR));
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
      apply();
    },
    item(id) { return placeById[id]; },
    select(id) { svg.querySelectorAll(".region").forEach(p => p.classList.toggle("selected", p.dataset.id === id)); },
    activePlace(id) {
      svg.querySelectorAll(".place-dot").forEach(c => c.classList.toggle("active", c.dataset.place === id));
      const el = svg.querySelector(`.place-dot.active`);
      if (el && el.tagName === "g") el.parentNode.appendChild(el);   // выбранную булавку — поверх остальных
      apply();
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
const fmtNum = v => Number(v).toLocaleString("ru-RU");

// ---------- карточки ----------
function photoBlock(p) {
  const src = p.photo || p.photo_remote;
  if (src) {
    const c = p.credit;
    // Если фото не скачано и нет интернета — вместо картинки появится подсказка
    const fallback = "this.outerHTML='<div class=\\'photo-empty\\'>📷 Нет интернета — загрузите фото заранее: «Настройки» → «Загрузить фото»</div>'";
    return `<img class="photo" src="${src}" alt="${esc(p.name)}" onerror="${fallback}">
      ${c ? `<div class="credit">Фото: ${esc(c.author || "автор не указан")} · ${esc(c.license)} · <a href="${esc(c.source)}" target="_blank" rel="noopener">Wikimedia Commons</a></div>` : ""}`;
  }
  return `<div class="photo-empty">${p.credit ? "📷 Фото ещё не загружено — «Настройки» → «Загрузить фото»" : "Для этого объекта фото пока нет"}</div>`;
}

async function renderRegionCard(el, id, onPlace) {
  const r = await api("/api/region?id=" + encodeURIComponent(id));
  el.innerHTML = `<div class="region-head">
      <div><div style="font-size:13px" class="muted">${esc(r.type)}</div><h2 style="margin:4px 0">${esc(r.name)}</h2>
      <div class="kk">${esc(r.name_kk)}</div></div></div>
    <div class="body">
      <div class="facts"><div>Центр<b>${esc(r.center)}</b>${r.center_kk && r.center_kk !== r.center ? `<span class="muted">${esc(r.center_kk)}</span>` : ""}</div>
        <div>Площадь<b>~${r.area} тыс. км²</b></div></div>
      <p>${esc(r.description)}</p>
      <h3>Природа</h3><p>${esc(r.nature)}</p>
      <h3>Экономика</h3><p>${esc(r.economy)}</p>
      <h3>Объекты (${r.places.length})</h3>
      <ul>${r.places.map(p => `<li><span class="dot" style="background:${CAT_COLORS[p.category]}"></span><button data-place="${p.id}">${esc(p.name)}</button>${p.has_photo ? "📷" : ""}</li>`).join("")}</ul>
      ${r.extra_total ? `<h3>Ещё мест в расширенной базе: ${fmtNum(r.extra_total)}</h3>
        <p class="small muted">${r.extra_kinds.map(([k, n]) => `${esc(k)}: ${n}`).join(", ")}</p>
        <a class="btn" href="#/reference?scope=all&region=${r.id}">Открыть в справочнике</a>` : ""}
    </div>`;
  el.querySelectorAll("button[data-place]").forEach(b => b.onclick = () => onPlace(b.dataset.place));
  return r;
}

function placeFacts(p) {
  const f = p.facts || {}, rows = [];
  if (f.elevation_m) rows.push(["Высота", `${fmtNum(f.elevation_m)} м`]);
  if (f.area_km2) rows.push(["Площадь", `${fmtNum(f.area_km2)} км²`]);
  if (f.length_km) rows.push(["Длина", `${fmtNum(f.length_km)} км`]);
  if (f.population) rows.push(["Население", `${fmtNum(f.population)} чел.`]);
  return rows.length ? `<div class="facts">${rows.map(([k, v]) => `<div>${k}<b>${v}</b></div>`).join("")}</div>` : "";
}

async function renderPlaceCard(el, id, onRegion) {
  const p = await api("/api/place?id=" + encodeURIComponent(id));
  el.innerHTML = `${photoBlock(p)}<div class="body">
    <div class="row" style="gap:6px;margin-bottom:6px"><span class="badge" style="background:${CAT_COLORS[p.category]};color:#fff">${esc(p.category_label)}</span>
      <span class="badge">${esc(p.kind)}</span>${p.unesco ? `<span class="badge gold">ЮНЕСКО</span>` : ""}</div>
    <h2>${esc(p.name)}</h2>${p.name_kk && p.name_kk !== p.name ? `<div class="kk">${esc(p.name_kk)}</div>` : ""}
    <p class="muted">📍 ${onRegion ? `<a href="#" id="toRegion">${esc(p.region_name)}</a>` : esc(p.region_name)} · ${p.lat.toFixed(2)}° с. ш., ${p.lon.toFixed(2)}° в. д.</p>
    ${placeFacts(p)}
    <p>${esc(p.description || (p.summary ? p.summary[0].toUpperCase() + p.summary.slice(1) + "." : ""))}</p>
    ${p.source === "wikidata" ? `<p class="small muted source-note">Из расширенной базы мест.
      ${p.description ? `Текст: <a href="${p.wiki_url}" target="_blank" rel="noopener">Википедия</a> (CC BY-SA 4.0).` : ""}
      Данные: <a href="${p.wikidata_url}" target="_blank" rel="noopener">Wikidata</a>.</p>` : ""}</div>`;
  const link = el.querySelector("#toRegion");
  if (link) link.onclick = e => { e.preventDefault(); onRegion(p.region_id); };
  return p;
}

// ---------- экран карты ----------
async function viewMap() {
  await loadMap();
  const cats = state.boot.categories;
  app.innerHTML = `<div class="page-head"><div><h1>Карта Казахстана</h1>
      <p class="muted">Нажмите на регион или точку. <span class="mouse-only">Колесо мыши — масштаб, перетаскивание — сдвиг.</span><span class="touch-only">Двумя пальцами — масштаб, одним — сдвиг.</span></p></div></div>
    <div class="map-toolbar">
      <select class="input" id="layer" aria-label="Слой объектов">
        <optgroup label="Основная база"><option value="main:">Все объекты (${state.boot.counts.places})</option>
        ${Object.entries(cats).filter(([k]) => k !== "geography").map(([k, v]) => `<option value="main:${k}">${esc(v)}</option>`).join("")}</optgroup>
        ${state.boot.counts.all > state.boot.counts.places ? `<optgroup label="Все места Казахстана">
          <option value="extra:">Достопримечательности и природа (${fmtNum(state.boot.counts.extra_by_group.notable)})</option>
          ${Object.entries(cats).filter(([k]) => k !== "geography").map(([k, v]) => `<option value="extra:${k}">${esc(v)}</option>`).join("")}
          <option value="towns:">Города и посёлки (${fmtNum(state.boot.counts.extra_by_group.town)})</option>
          <option value="districts:">Районы (${fmtNum(state.boot.counts.extra_by_group.district)})</option>
          <option value="villages:">Сёла (${fmtNum(state.boot.counts.extra_by_group.village)})</option></optgroup>` : ""}
        <option value="none:">Скрыть объекты</option></select>
      <div class="legend">${Object.entries(cats).filter(([k]) => k !== "geography").map(([k, v]) => `<span>${pinIcon(k)}${esc(v)}</span>`).join("")}</div>
    </div>
    <div class="map-layout"><div id="mapBox"></div><aside class="card info" id="info">
      <div class="body"><h2>Выберите регион</h2><p class="muted">Нажмите на область, город (жёлтая точка) или достопримечательность на карте.</p>
      <p class="muted small">Изучено регионов: <b id="viewedCount">…</b> из ${state.boot.counts.regions}</p></div></aside></div>`;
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
  app.innerHTML = `<div class="page-head"><div><h1>Справочник</h1><p class="muted">${b.counts.places} объектов в основной базе${hasExtra ? `, ${fmtNum(b.counts.all)} мест вместе с расширенной базой` : ""}</p></div></div>
    <div class="row" style="margin-bottom:16px">
      <input class="input grow" id="q" placeholder="Поиск: озеро, мавзолей, Тараз…" maxlength="60" aria-label="Поиск">
      ${hasExtra ? `<select class="input" id="scope" aria-label="Где искать"><option value="main">Основная база</option><option value="all">Все места Казахстана</option></select>` : ""}
      <select class="input" id="cat"><option value="">Все темы</option>${Object.entries(b.categories).filter(([k]) => k !== "geography").map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select>
      <select class="input" id="reg"><option value="">Все регионы</option>${[...b.regions].sort((a, c) => a.name.localeCompare(c.name, "ru")).map(r => `<option value="${r.id}">${esc(r.name)}</option>`).join("")}</select>
      <button class="btn" id="reset">Сбросить</button>
    </div>
    <div class="ref-layout"><div><p class="muted small" id="count"></p><div class="ref-list" id="list"></div></div>
      <aside class="card info" id="info"><div class="body"><h2>Выберите объект</h2><p class="muted">Карточка появится здесь.</p></div></aside></div>`;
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
      ? `Найдено: ${fmtNum(total)}, показаны первые ${items.length} — уточните запрос` : `Найдено: ${total}`;
    list.innerHTML = items.length ? items.map(p => `<button class="ref-item" data-id="${p.id}"><b>${esc(p.name)}</b>
      <span class="small muted"><span class="dot" style="background:${CAT_COLORS[p.category]}"></span>${esc(p.source === "main" ? p.category_label : p.kind)} · ${esc(b.regions.find(r => r.id === p.region_id).name)} ${p.has_photo ? "📷" : ""}</span></button>`).join("")
      : `<div class="empty">Ничего не найдено — измените запрос или фильтры.</div>`;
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
  return `<div class="hud-timer ${left <= 10 ? "low" : ""}" id="timer" role="timer" aria-label="Осталось ${clock(left)}">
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
  el.setAttribute("aria-label", `Осталось ${clock(left)}`);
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
    aria-label="Отвечено ${marks.length} из ${g.total}">${cells.join("")}</div>`;
}

/** Верхняя панель игры. Для дуэли — счёт обоих игроков, иначе баллы и серия. */
function hudHtml(g) {
  const me = g.players[0];
  const count = g.total ? `<b>${Math.min(g.number, g.total)}</b><span>/${g.total}</span>` : `<b>${g.number}</b><span> вопрос</span>`;
  const players = g.players.length > 1
    ? `<div class="hud-duel">${g.players.map(p => `<div class="hud-player ${p.name === g.turn ? "turn" : ""}">
        <span>${p.name === g.turn ? "▶ " : ""}${esc(p.name)}</span><b>${p.score}</b></div>`).join("")}</div>`
    : `<div class="hud-score"><span class="hud-label">Баллы</span><b id="hudScore">${me.score}</b><span id="hudFloat"></span></div>
       <div class="hud-streak ${me.streak >= 3 ? "hot" : ""}" title="Бонус начисляется с 3-го верного ответа подряд">
         <span class="flame" aria-hidden="true">🔥</span><div><b>${me.streak}</b> подряд
         <small>${me.bonus_next ? `следующий +${me.bonus_next} бонус` : me.streak ? `ещё ${3 - me.streak} до бонуса` : "серия"}</small></div></div>`;
  return `<div class="hud-row">
      <div class="hud-count"><span class="hud-label">${esc(g.mode_name)}</span><div>${count}</div></div>
      ${players}
      ${g.time_left !== null ? timerRing(g.time_left, g.time_limit) : ""}
      <button class="btn hud-stop" id="stop" title="Завершить игру" aria-label="Завершить игру"><span class="mouse-wide">Завершить</span><span class="icon-only" aria-hidden="true">✕</span></button>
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
  if (!ai.ready) return `<span class="ai-chip learning" title="Нейросеть начнёт подсказывать, когда изучит ${ai.need} ответов">
      <span aria-hidden="true">🧠</span> Нейросеть учится: ${Math.min(ai.learned, ai.need)} из ${ai.need} ответов</span>`;
  const p = Math.round(ai.chance * 100), level = p >= 75 ? "easy" : p >= 45 ? "mid" : "hard";
  return `<span class="ai-chip ${level}" title="Прогноз нейросети по вашим прошлым ответам: насколько вероятно, что вы ответите верно">
      <span aria-hidden="true">🧠</span> Шанс верного ответа <b>${p}%</b><i class="ai-bar"><i style="width:${p}%"></i></i></span>`;
}

// ---------- викторина ----------
async function viewQuiz() {
  if (!state.game) { location.hash = "#/menu"; return; }
  await loadMap();     // нужна для заданий «Найди на карте» (они бывают и в «Работе над ошибками»)
  let answered = false, tick = null, finishing = false;

  const finish = async () => {
    if (finishing) return; finishing = true;
    clearInterval(tick);
    try {
      state.result = await api("/api/game/finish", { game_id: state.game.game_id });
      location.hash = "#/results";
    } catch (e) { modal("Ошибка", `<p>${esc(e.message)}</p>`); }
  };
  leaveHook = () => { clearInterval(tick); document.removeEventListener("keydown", onKey); };

  const bindStop = () => {
    document.getElementById("stop").onclick = async () => {
      if (await confirmBox("Завершить игру?", "Результат по отвеченным вопросам будет сохранён.", "Завершить")) finish();
    };
  };

  const render = () => {
    const g = state.game, q = g.question;
    if (!q || g.finished) return finish();
    answered = false;
    syncTopbar();
    app.innerHTML = `<div class="hud" id="hud">${hudHtml(g)}</div>
      <div class="card question">
        <div class="meta"><span><span class="dot" style="background:${CAT_COLORS[q.category]}"></span>${esc(q.category_label)}</span>
          <span class="stars" title="Сложность ${q.difficulty} из 3: ${[10, 15, 20][q.difficulty - 1]} баллов">${"★".repeat(q.difficulty)}${"☆".repeat(3 - q.difficulty)}</span>
          ${aiChip(q.ai)}</div>
        <div class="text">${esc(q.text)}</div>
        ${q.image ? `<img class="qphoto" src="${q.image}" alt="Фотография для задания"><div class="qcredit">${esc(q.credit || "")}</div>` : ""}
        <div id="answerArea"></div>
        <div id="feedback"></div>
      </div>`;
    bindStop();
    const area = document.getElementById("answerArea");
    if (q.kind === "map") {
      const ctl = createMap(area, { labels: false, onRegion: id => submit(id, { map: ctl }) });
      area.insertAdjacentHTML("beforeend", `<p class="muted small" style="margin-top:8px">Щёлкните по региону на карте. Подписи скрыты.</p>`);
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
    const exp = res.expected === null ? "" : `<p class="ai-note"><span aria-hidden="true">🧠</span> Нейросеть ожидала ${Math.round(res.expected * 100)}% —
      ${res.correct === (res.expected >= 0.5) ? "прогноз совпал" : res.correct ? "вы справились лучше прогноза" : "этот вопрос оказался труднее, чем она думала"}.</p>`;
    fb.innerHTML = `<div class="feedback ${res.correct ? "ok" : "bad"}"><div class="grow">
        <b>${res.correct ? `✓ Верно! +${res.base_points}${res.bonus ? ` и +${res.bonus} за серию ${res.streak}` : ""}` : `✗ Неверно. Правильный ответ: ${esc(res.answer_text)}`}</b>
        <p>${esc(res.explanation)}</p>${exp}</div>
        <button class="btn primary" id="next">${last ? "Результаты" : "Далее →"}</button></div>`;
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

// ---------- результаты ----------
function ring(value) {
  const r = 62, c = 2 * Math.PI * r;
  return `<svg class="score-ring" viewBox="0 0 150 150"><circle cx="75" cy="75" r="${r}" fill="none" stroke="var(--line)" stroke-width="12"/>
    <circle cx="75" cy="75" r="${r}" fill="none" stroke="var(--sky)" stroke-width="12" stroke-linecap="round"
      stroke-dasharray="${c * value} ${c}" transform="rotate(-90 75 75)"/>
    <text x="75" y="82" text-anchor="middle" font-size="28" font-weight="800" fill="var(--text)">${pct(value)}</text></svg>`;
}
function verdict(a) {
  if (a >= .9) return "Превосходно! Вы отлично знаете Казахстан.";
  if (a >= .7) return "Хороший результат! Ещё немного практики.";
  if (a >= .4) return "Неплохо. Загляните в карту и справочник, чтобы подтянуть знания.";
  return "Стоит повторить материал: откройте карту и режим «Работа над ошибками».";
}
async function viewResults() {
  const r = state.result;
  if (!r) { location.hash = "#/menu"; return; }
  showAchievements(r.achievements);
  const p = r.players[0], duel = r.players.length > 1;
  app.innerHTML = `<div class="card"><div class="result-hero">
      ${duel ? `<div style="font-size:64px;text-align:center">${r.winner ? "🏆" : "🤝"}</div>` : ring(p.accuracy)}
      <div><div class="muted">${esc(r.mode_name)} · ${Math.round(r.duration)} с</div>
        ${duel ? `<h1>${r.winner ? "Победитель: " + esc(r.winner) : "Ничья!"}</h1>
          <table class="table" style="max-width:520px"><tr><th>Игрок</th><th>Баллы</th><th>Верно</th><th>Серия</th></tr>
          ${[...r.players].sort((a, b) => b.score - a.score).map(x => `<tr><td>${esc(x.name)}</td><td><b>${x.score}</b></td><td>${x.correct}/${x.answered}</td><td>${x.best_streak}</td></tr>`).join("")}</table>`
        : `<div class="score-big">${p.score} <span style="font-size:20px">баллов</span></div>
          <p style="margin-top:8px">Верно ${p.correct} из ${p.answered} · лучшая серия ${p.best_streak}</p>
          <p>${r.record ? `<span class="badge gold">🏆 Новый личный рекорд режима!</span>` : `<span class="muted">Ваш рекорд режима: ${Math.max(r.previous_best, p.score)}</span>`}</p>
          <p><b>${verdict(p.accuracy)}</b></p>`}
      </div></div>
      <div class="row" style="margin-top:18px"><button class="btn primary" id="again">Играть ещё раз</button>
        <a class="btn" href="#/stats">Статистика</a><a class="btn" href="#/menu">В меню</a></div></div>
    ${r.achievements.length ? `<h2 style="margin-top:24px">Новые достижения</h2><div class="ach-list">${r.achievements.map(a =>
      `<div class="ach"><span class="big">${a.icon}</span><div><b>${esc(a.title)}</b><small>${esc(a.description)}</small></div></div>`).join("")}</div>` : ""}
    <h2 style="margin-top:24px">${r.mistakes.length ? `Разбор ошибок (${r.mistakes.length})` : "Ошибок нет 🎉"}</h2>
    ${r.mistakes.length ? `<div class="card" style="padding:6px 10px"><table class="table">
      <tr>${duel ? "<th>Игрок</th>" : ""}<th>Вопрос</th><th>Ваш ответ</th><th>Правильно</th></tr>
      ${r.mistakes.map(m => `<tr>${duel ? `<td>${esc(m.player)}</td>` : ""}<td>${esc(m.question)}<div class="muted small">${esc(m.explanation)}</div></td>
        <td style="color:var(--bad)">${esc(m.given)}</td><td style="color:var(--ok)"><b>${esc(m.answer)}</b></td></tr>`).join("")}</table></div>` : ""}`;
  document.getElementById("again").onclick = () => startGame(r.mode, r.category, duel ? r.players.map(x => x.name) : null, state.lastOpts || {});
}

// ---------- статистика ----------
function lineChart(points) {
  const W = 420, H = 190, L = 34, R = 10, T = 12, B = 26;
  if (!points.length) return `<div class="empty">Пока нет данных — сыграйте викторину</div>`;
  const step = points.length > 1 ? (W - L - R) / (points.length - 1) : 0;
  const xy = points.map((p, i) => [points.length > 1 ? L + i * step : (W + L - R) / 2, H - B - (H - T - B) * p.accuracy]);
  const grid = [0, .5, 1].map(v => { const y = H - B - (H - T - B) * v; return `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="var(--line)"/><text x="${L - 6}" y="${y + 4}" text-anchor="end">${v * 100}%</text>`; }).join("");
  const labels = points.map((p, i) => `<text x="${xy[i][0]}" y="${H - 8}" text-anchor="middle">${p.day.slice(8, 10)}.${p.day.slice(5, 7)}</text>`).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" width="100%">${grid}
    ${xy.length > 1 ? `<polyline fill="none" stroke="var(--sky)" stroke-width="2.5" points="${xy.map(p => p.join(",")).join(" ")}"/>` : ""}
    ${xy.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="4" fill="var(--sky-dark)"><title>${pct(points[i].accuracy)}, ответов: ${points[i].answers}</title></circle>`).join("")}${labels}</svg>`;
}

// ---------- нейросеть: карта знаний ----------
/** Цвет шанса: красный (≤30 %) → золотой (60 %) → зелёный (≥90 %). */
function chanceColor(v) {
  const stops = [[0.3, [207, 63, 53]], [0.6, [242, 183, 5]], [0.9, [35, 144, 90]]];
  if (v <= stops[0][0]) return `rgb(${stops[0][1]})`;
  for (let i = 1; i < stops.length; i++) {
    const [x1, c1] = stops[i - 1], [x2, c2] = stops[i];
    if (v <= x2) { const t = (v - x1) / (x2 - x1); return `rgb(${c1.map((c, j) => Math.round(c + (c2[j] - c) * t))})`; }
  }
  return `rgb(${stops[2][1]})`;
}
function aiTab(ai) {
  const m = ai.metrics || {};
  const hostBtn = state.boot.host.is_host ? `<button class="btn" id="retrain" ${ai.running ? "disabled" : ""}>${ai.running ? "Обучается…" : "Переобучить на всех ответах"}</button>` : "";
  if (!ai.ready) {
    return `<div class="card ai-intro"><h2>🧠 Нейросеть ещё учится</h2>
      <p>Она изучила ${ai.trained_on} из ${ai.need} ответов. Сыграйте ещё пару викторин — и она начнёт подбирать вопросы
        «по силам» и покажет, какие регионы вы знаете лучше.</p>
      <div class="bar" style="max-width:360px"><div style="width:${Math.min(100, ai.trained_on / ai.need * 100)}%;background:var(--sky)"></div></div>
      ${hostBtn ? `<p style="margin-top:14px">${hostBtn}</p>` : ""}</div>`;
  }
  return `<div class="grid-ai">
    <div class="card"><h2>Карта знаний</h2>
      <p class="muted small">Шанс ответить верно на вопросы о каждом регионе — так считает нейросеть по вашим ответам.</p>
      <div id="kmap"></div>
      <div class="kscale"><span>30 %</span><i></i><span>90 %</span></div></div>
    <div class="card"><h2>Как она работает</h2>
      <p>Сеть из двух слоёв (18 → 12 → 1) написана на Python без библиотек. По вопросу и вашей истории ответов она
        считает вероятность верного ответа, а тренажёр чаще даёт вопросы с шансом около 65 % — не слишком лёгкие и не слишком трудные.</p>
      <div class="kpis small-kpis">
        <div class="stat"><b>${fmtNum(ai.trained_on)}</b><span>ответов изучено</span></div>
        ${m.accuracy !== undefined ? `<div class="stat"><b>${pct(m.accuracy)}</b><span>угадывает верно</span></div>
        <div class="stat"><b>${pct(m.baseline_accuracy)}</b><span>простое правило</span></div>` : ""}</div>
      ${m.accuracy !== undefined ? `<p class="muted small">Проверка на последних ${m.samples} ответах, которых сеть не видела при обучении.
        «Простое правило» всегда предсказывает самый частый исход.</p>` : `<p class="muted small">Точность проверяется после полного переобучения.</p>`}
      <h3 style="margin-top:14px">На что сеть обращает внимание</h3>
      ${ai.importance.map(([name, w]) => `<div class="bar-row"><span>${esc(name)}</span><div class="bar"><div style="width:${Math.min(100, w * 250)}%;background:var(--sky)"></div></div>
        <span class="muted small">${pct(w)}</span></div>`).join("")}
      ${hostBtn ? `<p style="margin-top:14px">${hostBtn}</p>` : ""}</div></div>`;
}
async function aiTabMounted(ai) {
  document.getElementById("retrain")?.addEventListener("click", async () => {
    const st = await api("/api/ai/retrain", {});
    toast(st.running ? "Нейросеть обучается — это займёт несколько секунд" : "Готово");
    setTimeout(() => location.hash === "#/stats" && viewStats("ai"), 4000);
  });
  if (!ai.ready) return;
  await loadMap();
  const ctl = createMap(document.getElementById("kmap"), { labels: true, hover: true });
  ctl.paint(ai.knowledge, chanceColor, v => `шанс ${pct(v)}`);
}

async function viewStats(tab = "overview") {
  const s = await api("/api/stats"), t = s.totals, modes = state.boot.modes;
  const kpi = (v, l) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`;
  app.innerHTML = `<div class="page-head"><div><h1>Статистика</h1><p class="muted">Игрок: ${esc(s.player)}</p></div>
      <button class="btn danger" id="reset">Сбросить мою статистику</button></div>
    <div class="kpis">${kpi(t.games, "игр сыграно")}${kpi(`${t.correct}/${t.total}`, "верных ответов")}${kpi(pct(t.accuracy), "точность")}
      ${kpi(t.best_score, "лучший счёт")}${kpi(t.best_streak, "лучшая серия")}${kpi(`${s.viewed}/${s.regions_total}`, "изучено регионов")}</div>
    <div class="tabs" role="tablist"><button class="active" data-tab="overview">Обзор</button><button data-tab="ai">Нейросеть</button><button data-tab="board">Рейтинг игроков</button><button data-tab="history">История игр</button></div>
    <div id="tab"></div>`;
  const tabs = {
    overview: () => `<div class="grid-3">
        <div class="card"><h2>Точность по темам</h2>${Object.entries(s.categories).map(([k, c]) => `<div class="bar-row"><span>${esc(c.label)}</span>
          <div class="bar"><div style="width:${c.total ? c.correct / c.total * 100 : 0}%;background:${CAT_COLORS[k]}"></div></div>
          <span class="muted small">${c.total ? `${pct(c.correct / c.total)} (${c.correct}/${c.total})` : "—"}</span></div>`).join("")}</div>
        <div class="card"><h2>Прогресс по дням</h2>${lineChart(s.progress)}</div>
        <div class="card"><h2>Регионы для повторения</h2>${s.weak.length ? `<table class="table">${s.weak.map(w =>
          `<tr><td>${esc(w.name)}</td><td style="color:var(--bad)">ошибок ${pct(w.error_rate)}</td></tr>`).join("")}</table>
          <button class="btn" style="margin-top:12px" id="review">🔁 Работа над ошибками</button>` : `<p class="muted">Пока недостаточно данных. Сыграйте несколько викторин.</p>`}</div></div>
      <h2 style="margin-top:22px">Достижения (${s.achievements.filter(a => a.unlocked).length} из ${s.achievements.length})</h2>
      <div class="ach-list">${s.achievements.map(a => `<div class="ach ${a.unlocked ? "" : "locked"}"><span class="big">${a.unlocked ? a.icon : "🔒"}</span>
        <div><b>${esc(a.title)}</b><small>${esc(a.description)}</small>${a.unlocked ? `<small>получено ${esc(a.unlocked.slice(0, 10))}</small>` : ""}</div></div>`).join("")}</div>`,
    board: () => `<div class="row" style="margin-bottom:12px"><label>Режим: <select class="input" id="boardMode"><option value="">Все режимы</option>
        ${Object.entries(modes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label></div><div class="card" id="board"></div>`,
    ai: () => aiTab(s.ai),
    history: () => `<div class="card">${s.history.length ? `<table class="table"><tr><th>Дата</th><th>Режим</th><th>Игрок</th><th>Баллы</th><th>Верно</th></tr>
      ${s.history.map(x => `<tr><td>${esc(x.played_at.replace("T", " "))}</td><td>${esc(x.mode_name)}</td><td>${esc(x.player)}</td><td><b>${x.score}</b></td><td>${x.correct}/${x.total}</td></tr>`).join("")}</table>`
      : `<div class="empty">Игр пока нет</div>`}</div>`,
  };
  const loadBoard = async () => {
    const rows = await api("/api/leaderboard?mode=" + document.getElementById("boardMode").value);
    const medal = i => ["🥇", "🥈", "🥉"][i] || i + 1;
    document.getElementById("board").innerHTML = rows.length ? `<table class="table"><tr><th>Место</th><th>Игрок</th><th>Лучший счёт</th><th>Игр</th><th>Точность</th></tr>
      ${rows.map((r, i) => `<tr class="${r.me ? "me" : ""}"><td>${medal(i)}</td><td>${esc(r.player)}</td><td><b>${r.score}</b></td><td>${r.games}</td><td>${r.total ? pct(r.correct / r.total) : "—"}</td></tr>`).join("")}</table>`
      : `<div class="empty">В этом режиме ещё никто не играл</div>`;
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
    if (!await confirmBox("Сбросить статистику?", "Будут удалены ваши игры и достижения. Действие необратимо.", "Сбросить")) return;
    await api("/api/stats/reset", {}); toast("Статистика сброшена"); viewStats();
  };
}

// ---------- настройки ----------
async function viewSettings() {
  await refreshBoot();
  const st = state.boot.settings, b = state.boot, host = b.host.is_host;
  const lock = host ? "" : "disabled";
  const hostNote = host ? "" : b.host.server
    ? `<p class="note">Меняет учитель: введите ключ учителя внизу страницы.</p>`
    : `<p class="note">Меняется на компьютере, где запущена программа.</p>`;
  const photos = await api("/api/photos");
  const credits = await api("/api/credits");
  app.innerHTML = `<div class="page-head"><div><h1>Настройки</h1><p class="muted">Игрок: ${esc(b.player)}</p></div></div>
  <div class="grid-2">
    ${b.host.server ? `<div class="card span-2 lan"><h2>Программа работает на сервере</h2>
      <p>Откройте этот адрес на любом устройстве — телефоне, планшете, компьютере. Каждый входит под своим именем
        (лучше — под ником: имена видны в рейтинге), результаты попадают в общий рейтинг.</p>
      <p class="lan-url">${esc(b.host.public_url || location.origin)}</p>
      <p class="muted small">Профили без паролей. Удалить профиль или сбросить статистику может только учитель.</p></div>` : ""}
    ${b.host.lan && !b.host.server && host ? `<div class="card span-2 lan"><h2>Режим класса включён</h2>
      <p>Откройте этот адрес в браузере телефона, планшета или другого компьютера в той же сети Wi‑Fi.
        Каждое устройство входит под своим именем, результаты попадают в общий рейтинг.</p>
      ${b.host.urls.length ? b.host.urls.map(u => `<p class="lan-url">${esc(u)}</p>`).join("") : `<p class="error-text">Не удалось определить адрес в сети. Проверьте подключение к Wi‑Fi.</p>`}</div>` : ""}
    <div class="card"><h2>Игра</h2>${hostNote}
      <p class="muted small">Значения по умолчанию — перед каждой игрой их можно поменять.</p>
      <div class="field"><span>Вопросов в игре</span><select class="input" id="len" ${lock}>${st.choices.quiz_length.map(v => `<option value="${v}" ${v === st.quiz_length ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><span>Время на игру</span><select class="input" id="lim" ${lock}>${st.choices.time_limit.map(v => `<option value="${v}" ${v === st.time_limit ? "selected" : ""}>${fmtMinutes(v)}</option>`).join("")}</select></div>
      <div class="field"><span>Режим «На время»</span><select class="input" id="sec" ${lock}>${st.choices.timed_seconds.map(v => `<option value="${v}" ${v === st.timed_seconds ? "selected" : ""}>${fmtSeconds(v)}</option>`).join("")}</select></div>
      <div class="field"><span>Звук при ответе</span><label class="switch"><input type="checkbox" id="snd" ${st.sound ? "checked" : ""} ${lock}><span></span></label></div>
      <div class="field"><span>Подписи регионов на карте</span><label class="switch"><input type="checkbox" id="lbl" ${st.show_labels ? "checked" : ""} ${lock}><span></span></label></div>
    </div>
    <div class="card"><h2>Фотографии объектов</h2>
      <p id="photoStatus"></p>
      <div class="progress"><div id="photoBar"></div></div>
      <p class="muted small">Фото загружаются один раз с Wikimedia Commons (нужен интернет, около 10 МБ)
        и сохраняются в папку images рядом с программой.</p>${hostNote}
      <button class="btn primary" id="dl" ${lock}>Загрузить фото</button>
      ${photos.extra_total ? `<p class="small" id="extraStatus"></p>
        <button class="btn" id="dlAll" ${lock}>Загрузить и фото всех мест (${fmtNum(photos.extra_total)}, около ${Math.round(photos.extra_total * 0.12)} МБ)</button>` : ""}</div>
    <div class="card"><h2>Результаты для учителя</h2>
      <p class="muted">Выгрузка истории игр в CSV — файл открывается в Excel.</p>
      <div class="row">${host ? `<button class="btn" data-csv="1">Все игроки в CSV</button>` : ""}<button class="btn" data-csv="0">Мои результаты в CSV</button></div>
      <hr style="border:0;border-top:1px solid var(--line);margin:18px 0">
      <div class="row"><button class="btn" id="logout">Сменить игрока</button>${!b.host.server || host ? `<button class="btn danger" id="del">Удалить мой профиль</button>` : ""}</div></div>
    ${b.host.server && b.host.admin ? `<div class="card"><h2>Ключ учителя</h2>
      ${host ? `<p>✓ Вы вошли как учитель: можно менять настройки, загружать фото, выгружать результаты всех игроков.</p>
        <button class="btn" id="adminOut">Выйти из режима учителя</button>`
      : `<p class="muted">Ключ задаётся на сервере (переменная QAZAQGEO_ADMIN_KEY). Он даёт право менять настройки и управлять профилями.</p>
        <div class="row"><input class="input grow" id="adminKey" type="password" autocomplete="current-password" placeholder="Ключ учителя" aria-label="Ключ учителя">
        <button class="btn primary" id="adminIn">Войти</button></div>`}</div>` : ""}
    <div class="card"><h2>О программе</h2>
      <p><b>${esc(b.app.name)} ${esc(b.app.version)}</b> — курсовая работа по дисциплине «Python».
        Логика, проверка ответов и статистика написаны на Python (стандартная библиотека, SQLite), интерфейс — в браузере.</p>
      <div class="install-slot"></div>
      <p class="muted small">Границы: © участники OpenStreetMap (ODbL). Сведения: stat.gov.kz, kazakhstan.travel, whc.unesco.org.</p>
      <details><summary>Авторы фотографий (${credits.length})</summary><div class="credits">${credits.map(c =>
        `<div>• ${esc(c.name)}: ${esc(c.author || "автор не указан")}, ${esc(c.license)} — <a href="${esc(c.source)}" target="_blank" rel="noopener">источник</a></div>`).join("")}</div></details></div>
  </div>`;
  app.querySelectorAll("[data-csv]").forEach(btn => btn.onclick = async () => {
    try {
      const all = btn.dataset.csv;
      const res = await fetch(`/api/export.csv?all=${all}&p=${encodeURIComponent(b.player)}`, { headers: authHeaders() });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "Ошибка " + res.status);
      const url = URL.createObjectURL(await res.blob());
      const a = Object.assign(document.createElement("a"), { href: url, download: "qazaqgeo_results.csv" });
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) { toast(e.message, "error"); }
  });
  const adminIn = document.getElementById("adminIn");
  if (adminIn) {
    const tryKey = async () => {
      const key = document.getElementById("adminKey").value.trim();
      if (!key) return toast("Введите ключ учителя", "error");
      adminKey.set(key);
      await refreshBoot();
      if (state.boot.host.is_host) { toast("Вы вошли как учитель"); viewSettings(); }
      else { adminKey.set(""); toast("Неверный ключ учителя", "error"); }
    };
    adminIn.onclick = tryKey;
    document.getElementById("adminKey").onkeydown = e => { if (e.key === "Enter") tryKey(); };
  }
  document.getElementById("adminOut")?.addEventListener("click", () => { adminKey.set(""); viewSettings(); });
  const save = async () => {
    try {
      state.boot.settings = await api("/api/settings", { quiz_length: +len.value, time_limit: +lim.value, timed_seconds: +sec.value, sound: snd.checked, show_labels: lbl.checked });
      toast("Настройки сохранены");
    } catch (e) { toast(e.message, "error"); }
  };
  const [len, lim, sec, snd, lbl] = ["len", "lim", "sec", "snd", "lbl"].map(id => document.getElementById(id));
  [len, lim, sec, snd, lbl].forEach(el => el.onchange = save);

  let poll = null;
  const showPhotos = p => {
    const done = p.running ? `Загрузка ${p.done} из ${p.todo}: ${p.current}` : `Загружено фото: ${p.have} из ${p.total}`;
    document.getElementById("photoStatus").textContent = done;
    document.getElementById("photoBar").style.width = (p.running ? (p.todo ? p.done / p.todo : 0) : p.have / p.total) * 100 + "%";
    const btn = document.getElementById("dl");
    btn.disabled = !host || p.running || p.have === p.total;
    btn.textContent = p.have === p.total ? "Все фото загружены ✓" : p.running ? "Загрузка…" : "Загрузить фото";
    const all = document.getElementById("dlAll"), extra = document.getElementById("extraStatus");
    if (extra) extra.textContent = `Фото расширенной базы: ${fmtNum(p.extra_have)} из ${fmtNum(p.extra_total)}`;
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
          if (p.report.failed.length) modal("Фото", `<p>Загружено: ${p.report.downloaded}. Не удалось: ${p.report.failed.length}.</p><p class="muted">Проверьте подключение к интернету и нажмите «Загрузить фото» ещё раз — докачаются только недостающие.</p>`);
          else toast(`Загружено фото: ${p.report.downloaded}`);
        }
      }
    }, 500);
  };
  if (photos.running) watch();
  document.getElementById("dl").onclick = async () => { showPhotos(await api("/api/photos/download", {})); watch(); };
  const dlAll = document.getElementById("dlAll");
  if (dlAll) dlAll.onclick = async () => { showPhotos(await api("/api/photos/download", { extended: true })); watch(); };
  leaveHook = () => poll && clearInterval(poll);

  document.getElementById("logout").onclick = async () => { await api("/api/logout", {}); forgetPlayer(); };
  renderInstall();
  if (document.getElementById("del")) document.getElementById("del").onclick = async () => {
    if (!await confirmBox("Удалить профиль?", `Профиль «${b.player}» и вся его статистика будут удалены. Действие необратимо.`, "Удалить")) return;
    await api("/api/player/delete", {}); forgetPlayer();
  };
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
window.addEventListener("appinstalled", () => { pwa.prompt = null; renderInstall(); toast("Приложение установлено"); });

function renderInstall() {
  let html = "";
  if (!isStandalone()) {
    if (pwa.prompt) html = `<button class="btn install-btn"><span aria-hidden="true">📲</span> Установить приложение</button>`;
    else if (isIOS() && window.isSecureContext) html = `<button class="btn install-btn"><span aria-hidden="true">📲</span> Как установить на iPhone</button>`;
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
    modal("Установка на iPhone и iPad", `<ol class="steps"><li>Откройте эту страницу в Safari.</li>
      <li>Нажмите «Поделиться» (квадрат со стрелкой вверх).</li><li>Выберите «На экран „Домой“» и нажмите «Добавить».</li></ol>
      <p class="muted">Значок QazaqGeo появится на рабочем столе, и тренажёр будет открываться как приложение — без адресной строки.</p>`);
  });
}

// ---------- запуск ----------
document.getElementById("helpBtn").onclick = () => modal("Как пользоваться тренажёром", HELP);
document.addEventListener("keydown", e => { if (e.key === "F1") { e.preventDefault(); modal("Как пользоваться тренажёром", HELP); } });
window.addEventListener("hashchange", router);
(async () => {
  try { await refreshBoot(); } catch (e) {
    app.innerHTML = `<div class="card empty"><h2>Программа не запущена</h2><p>${esc(e.message)}</p></div>`; return;
  }
  if (!location.hash || location.hash === "#/") location.hash = state.boot.player ? "#/menu" : "#/login";
  else router();
})();
