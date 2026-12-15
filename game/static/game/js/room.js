// Клиентът на стаята. Праща само намерения — сървърът решава всичко.
import { COLORS, COLOR_NAMES, backEl, cardEl, cardLabel, shapeIcon } from "./cards.js";
import * as prefs from "./prefs.js";
import * as sound from "./sound.js";
import { store } from "./storage.js";

const meta = JSON.parse(document.getElementById("meta").textContent);
const CODE = meta.code;
const SHOUT = meta.shout;
const $ = (id) => document.getElementById(id);

const ui = {
  app: $("app"), conn: $("conn"), round: $("round-label"), opponents: $("opponents"),
  table: $("table"), lobby: $("lobby"), actions: $("actions"), handWrap: $("hand-wrap"),
  hand: $("hand"), handCount: $("hand-count"), drawPile: $("draw-pile"), drawCount: $("draw-count"),
  discard: $("discard"), colorPill: $("color-pill"), direction: $("direction"), pending: $("pending"),
  turnLine: $("turn-line"), timer: $("timer"), drawer: $("drawer"), chatList: $("chat-list"),
  logList: $("log-list"), chatForm: $("chat-form"), chatInput: $("chat-input"), chatDot: $("chat-dot"),
  toasts: $("toasts"), modalRoot: $("modal-root"), soundBtn: $("sound-btn"),
};

let ws = null;
let me = null;
let state = null;
let lastVersion = -1;
let retry = 0;
let finished = false; // стаята е затворена / играчът е изваден
let joinPending = false;
let reconnectTimer = 0;

// за анимации
let prevHand = new Set();
let prevTopId = null;
let prevCurrent = null;
let prevDirection = null;
let animateTop = false;
let spinDirection = false;
const floats = [];

let lobbyKey = "";
let phaseModalKey = "";
let pickerOpen = false;
let drawerTab = "chat";
let lastChatId = 0;
let timerTotal = 0;
let timerDeadline = 0;
let timerRaf = 0;
let autostartDeadline = null; // бърза игра: кога тръгва сама (performance.now)

// ------------------------------------------------------------------ помощни
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function hue(id) {
  let h = 0;
  for (const ch of String(id)) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

function player(id) {
  return state?.players.find((p) => p.id === id);
}

function nameOf(id) {
  return player(id)?.name ?? "?";
}

function isHost() {
  return state && state.host_id === me;
}

function toast(text, kind = "") {
  const t = el("div", { class: `toast ${kind}`, text });
  ui.toasts.append(t);
  while (ui.toasts.children.length > 4) ui.toasts.firstChild.remove();
  setTimeout(() => t.remove(), kind === "big" ? 2200 : 3200);
}

function avatar(p) {
  let a;
  if (p.is_bot) {
    a = el("span", { class: "avatar bot", "aria-hidden": "true" }, "🤖");
    a.classList.add("emoji");
  } else if (p.avatar) {
    a = el("span", { class: `avatar${p.avatar.emoji ? " emoji" : ""}`, style: `--av:${p.avatar.color}`, "aria-hidden": "true" }, p.avatar.emoji || p.initials);
  } else {
    a = el("span", { class: "avatar", style: `--hue:${hue(p.id)}`, "aria-hidden": "true" }, p.initials);
  }
  if (state && state.host_id === p.id) a.append(el("span", { class: "crown", title: "Домакин" }, "👑"));
  return a;
}

// ------------------------------------------------------------------ връзка
function connect() {
  clearTimeout(reconnectTimer);
  if (finished) return;
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/room/${CODE}/`);
  setConn("Свързване…", false);
  ws.addEventListener("open", () => {
    retry = 0;
    setConn("На линия", true);
    join();
  });
  ws.addEventListener("message", (e) => {
    let msg;
    try { msg = JSON.parse(e.data); } catch { return; }
    onMessage(msg);
  });
  ws.addEventListener("close", () => {
    setConn("Няма връзка", false);
    me = null;
    if (finished) return;
    const delay = Math.min(8000, 500 * 2 ** retry++);
    reconnectTimer = setTimeout(connect, delay);
  });
}

function setConn(text, ok) {
  ui.conn.textContent = text;
  ui.conn.classList.toggle("ok", ok);
}

function send(type, data = {}) {
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    toast("Няма връзка със сървъра.", "error");
    return false;
  }
  ws.send(JSON.stringify({ type, ...data }));
  return true;
}

function join(nameOverride) {
  const token = store.token(CODE);
  const name = nameOverride || store.name;
  if (!token && !name) {
    askName();
    return;
  }
  joinPending = true;
  send("join", { name, token });
}

function onMessage(msg) {
  switch (msg.type) {
    case "joined":
      me = msg.player_id;
      joinPending = false;
      store.setToken(CODE, msg.token);
      if (msg.name) store.name = store.name || msg.name;
      break;
    case "state":
      if (msg.version < lastVersion) return; // старо съобщение
      lastVersion = msg.version;
      state = msg;
      render();
      break;
    case "event":
      onEvent(msg);
      break;
    case "error":
      if (joinPending && !me) return onJoinError(msg.message);
      toast(msg.message, "error");
      sound.play("bad");
      break;
    case "closed":
    case "kicked":
      finished = true;
      store.clearToken(CODE);
      showOverlay(msg.message);
      break;
  }
}

function onJoinError(message) {
  joinPending = false;
  if (/име|Име|Въведи/.test(message)) {
    askName(message);
  } else {
    finished = true;
    showOverlay(message);
    ws?.close();
  }
}

// ------------------------------------------------------------------ събития
function onEvent(ev) {
  const mine = ev.player === me;
  switch (ev.kind) {
    case "play":
      animateTop = true;
      sound.play("play");
      break;
    case "draw":
      sound.play("draw");
      if (ev.count) floats.push({ player: ev.player, text: `+${ev.count}` });
      break;
    case "reverse":
      spinDirection = true;
      sound.play("reverse");
      break;
    case "uno":
      toast(`${nameOf(ev.player)}: „${SHOUT}“`, "big");
      sound.play("shout");
      break;
    case "catch":
    case "challenge":
    case "swap":
    case "rotate":
    case "timeout":
    case "host":
      toast(ev.text);
      if (ev.kind === "catch" && ev.target === me) sound.play("bad");
      break;
    case "round_over":
    case "game_over":
      toast(ev.text, mine ? "big" : "");
      if (mine) sound.play("win");
      break;
    case "system":
      toast(ev.text, "big");
      markChatUnread();
      break;
    case "chat":
      if (!mine) {
        sound.play("chat");
        markChatUnread();
      }
      break;
  }
}

function markChatUnread() {
  const drawerVisible = ui.drawer.classList.contains("open") || window.matchMedia("(min-width: 1100px)").matches;
  if (!(drawerVisible && drawerTab === "chat")) ui.chatDot.hidden = false;
}

// ------------------------------------------------------------------ рендериране
function render() {
  if (!state) return;
  const game = state.game;
  const inGame = state.phase !== "lobby" && game;
  ui.round.textContent = inGame ? `Рунд ${game.round}` : "Лоби";
  renderPlayers();
  ui.lobby.hidden = !!inGame;
  ui.table.hidden = !inGame;
  ui.handWrap.hidden = !inGame;
  if (inGame) {
    lobbyKey = "";
    renderTable();
    renderHand();
    renderActions();
  } else {
    ui.actions.replaceChildren();
    renderLobby();
  }
  renderPhaseModal();
  renderChatAndLog();
  flushFloats();

  // звук при началото на моя ход
  const current = game?.current_id ?? null;
  if (current === me && prevCurrent !== me && state.phase === "playing") sound.play("turn");
  prevCurrent = current;
}

function renderPlayers() {
  const game = state.game;
  const frag = [];
  for (const p of state.players) {
    const turn = game && state.phase === "playing" && game.current_id === p.id;
    const meta = el("span", { class: "opp-meta" });
    if (game && state.phase !== "lobby") {
      meta.append(
        el("span", { class: "count-badge", title: "Брой карти" }, el("span", { class: "mini-card" }), String(p.count)),
        el("span", { title: "Точки" }, `${p.score} т.`),
      );
    }
    if (p.is_bot) meta.append(el("span", { class: "tag" }, p.bot_level === "easy" ? "бот · лесен" : "бот"));
    else if (p.autoplay) meta.append(el("span", { class: "tag warn" }, "бот играе"));
    else if (!p.connected) meta.append(el("span", { class: "tag warn" }, "офлайн"));
    if (game && p.called && p.count <= 2 && state.phase === "playing") meta.append(el("span", { class: "tag shouted" }, SHOUT));

    const chip = el(
      "div",
      {
        class: `opp${turn ? " turn" : ""}${p.id === me ? " me" : ""}${!p.connected ? " offline" : ""}`,
        dataset: { id: p.id },
        "aria-current": turn ? "true" : null,
      },
      avatar(p),
      el("span", { class: "opp-info" }, el("span", { class: "opp-name" }, p.id === me ? `${p.name} (ти)` : p.name), meta),
    );
    if (game && state.phase === "playing" && game.vulnerable_id === p.id && p.id !== me) {
      chip.append(el("button", { class: "btn catch", onclick: () => send("catch", { player_id: p.id }) }, "Хвани!"));
    }
    frag.push(chip);
  }
  ui.opponents.replaceChildren(...frag);
  const active = ui.opponents.querySelector(".turn");
  active?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
}

function renderTable() {
  const g = state.game;
  const myTurn = state.phase === "playing" && g.current_id === me;

  // тесте
  const canDraw = myTurn && g.drawn_card_id === null;
  ui.drawPile.replaceChildren(backEl());
  ui.drawPile.classList.toggle("can", canDraw);
  ui.drawPile.disabled = !canDraw;
  ui.drawCount.textContent = `Тесте: ${g.draw_pile}`;

  // купчина
  if (g.top) {
    const topChanged = g.top.id !== prevTopId;
    const under = ui.discard.querySelector(".card.top");
    const top = cardEl(g.top);
    top.classList.add("top");
    if (topChanged && animateTop && prevTopId !== null) top.classList.add("anim");
    const nodes = [];
    if (topChanged && under) {
      under.classList.remove("top", "anim");
      under.classList.add("under");
      nodes.push(under);
    } else {
      const keep = ui.discard.querySelector(".card.under");
      if (keep) nodes.push(keep);
    }
    nodes.push(top);
    ui.discard.replaceChildren(...nodes);
    prevTopId = g.top.id;
  }
  animateTop = false;

  // текущ цвят
  const color = g.color;
  ui.colorPill.replaceChildren(
    el("span", { class: `swatch sw-${color || "none"}` }, color ? shapeIcon(color) : ""),
    color ? `Цвят: ${COLOR_NAMES[color]}` : "Цвят: по избор",
  );
  ui.colorPill.style.borderColor = color ? `var(--${color})` : "";

  // посока
  ui.direction.classList.toggle("ccw", g.direction < 0);
  ui.direction.setAttribute("aria-label", g.direction > 0 ? "Посока: по часовника" : "Посока: обратно на часовника");
  if (spinDirection || (prevDirection !== null && prevDirection !== g.direction)) {
    ui.direction.classList.remove("spin");
    void ui.direction.getBoundingClientRect();
    ui.direction.classList.add("spin");
  }
  spinDirection = false;
  prevDirection = g.direction;

  ui.pending.hidden = !g.pending_draw;
  ui.pending.textContent = g.pending_draw ? `+${g.pending_draw}` : "";

  // ред
  let line = "";
  if (state.phase === "playing") {
    if (myTurn) {
      if (g.pending_draw) line = `Твой ред! Изтегли ${g.pending_draw}${state.settings.stacking ? " или надгради" : ""}.`;
      else if (g.drawn_card_id !== null) line = "Изиграй изтеглената карта или пропусни.";
      else line = "Твой ред!";
    } else {
      const cur = player(g.current_id);
      line = `Ред на ${cur?.name ?? "?"}${cur?.is_bot || cur?.autoplay ? " (бот)" : ""}`;
    }
  }
  ui.turnLine.textContent = line;
  ui.turnLine.classList.toggle("mine", myTurn);
  setupTimer();
}

function setupTimer() {
  cancelAnimationFrame(timerRaf);
  const ms = state.turn_ms_left;
  const total = (state.settings.turn_timer || 0) * 1000;
  if (ms === null || ms === undefined || !total || state.phase !== "playing") {
    ui.timer.hidden = true;
    return;
  }
  ui.timer.hidden = false;
  timerTotal = total;
  timerDeadline = performance.now() + ms;
  const bar = ui.timer.firstElementChild;
  const tick = () => {
    const left = Math.max(0, timerDeadline - performance.now());
    bar.style.transform = `scaleX(${left / timerTotal})`;
    ui.timer.classList.toggle("low", left < 5000);
    if (left > 0) timerRaf = requestAnimationFrame(tick);
  };
  tick();
}

function renderHand() {
  const g = state.game;
  const playable = new Set(g.playable);
  const myTurn = state.phase === "playing" && g.current_id === me;
  const nodes = [];
  if (selectedId !== null && !playable.has(selectedId)) selectedId = null;
  for (const card of sortHand(g.hand)) {
    const c = cardEl(card, { tag: "button" });
    if (card.id === selectedId) c.classList.add("selected");
    c.removeAttribute("role");
    c.type = "button";
    const can = playable.has(card.id) && state.phase === "playing";
    c.classList.add(can ? "playable" : "dim");
    if (!prevHand.has(card.id) && prevHand.size) c.classList.add("new");
    c.setAttribute("aria-label", `${cardLabel(card)}${can ? " — може да се изиграе" : ""}`);
    c.addEventListener("click", () => onCardClick(card, c, can, myTurn));
    nodes.push(el("div", { class: "slot" }, c));
  }
  ui.hand.replaceChildren(...nodes);
  ui.handCount.textContent = `${g.hand.length} ${g.hand.length === 1 ? "карта" : "карти"}`;
  prevHand = new Set(g.hand.map((c) => c.id));
}

function renderActions() {
  const g = state.game;
  const buttons = [];
  if (state.phase === "playing") {
    const myTurn = g.current_id === me;
    const myCount = g.hand.length;
    if (myTurn && g.drawn_card_id === null) {
      buttons.push(el("button", { class: "btn", onclick: () => send("draw") }, g.pending_draw ? `Тегли ${g.pending_draw}` : "Тегли"));
    }
    if (myTurn && g.drawn_card_id !== null) {
      buttons.push(el("button", { class: "btn", onclick: () => send("pass") }, "Пропусни"));
    }
    if (g.can_challenge) {
      buttons.push(el("button", { class: "btn danger", onclick: () => send("challenge") }, "Оспори +4"));
    }
    if (myCount <= 2 && myCount > 0 && !g.called[me]) {
      buttons.push(el("button", { class: "btn shout", onclick: () => send("call_uno") }, SHOUT));
    }
  }
  ui.actions.replaceChildren(...buttons);
}

const COLOR_ORDER = { red: 0, yellow: 1, green: 2, blue: 3 };
const KIND_ORDER = { number: 0, skip: 1, reverse: 2, draw2: 3, wild: 4, wild4: 5 };
function sortHand(hand) {
  const mode = prefs.get().sort_hand;
  if (mode === "none") return hand;
  const color = (c) => (c.color ? COLOR_ORDER[c.color] : 9);
  const rank = (c) => KIND_ORDER[c.kind] * 10 + (c.value ?? 0);
  return [...hand].sort((a, b) =>
    mode === "color" ? color(a) - color(b) || rank(a) - rank(b) : rank(a) - rank(b) || color(a) - color(b),
  );
}

let selectedId = null;

async function onCardClick(card, node, can, myTurn) {
  if (can && prefs.get().confirm_play && selectedId !== card.id) {
    // първото докосване само избира картата
    selectedId = card.id;
    for (const other of ui.hand.querySelectorAll(".card.selected")) other.classList.remove("selected");
    node.classList.add("selected");
    return;
  }
  selectedId = null;
  if (!can) {
    node.classList.remove("shake");
    void node.offsetWidth;
    node.classList.add("shake");
    if (state.phase === "playing") toast(myTurn ? "Тази карта не може да се изиграе сега." : "Не е твой ред.", "error");
    return;
  }
  const payload = { card_id: card.id };
  if (card.kind === "wild" || card.kind === "wild4") {
    const color = await chooseColor();
    if (!color) return;
    payload.chosen_color = color;
  }
  if (card.kind === "number" && card.value === 7 && state.settings.seven_zero && state.game.hand.length > 1) {
    const target = await chooseTarget();
    if (!target) return;
    payload.target_id = target;
  }
  const g = state.game;
  if (prefs.get().auto_shout && g.hand.length === 2 && !g.called[me]) send("call_uno");
  send("play_card", payload);
}

// ------------------------------------------------------------------ лоби
function updateAutostart() {
  const note = document.getElementById("autostart-note");
  if (!note || autostartDeadline === null) return;
  const left = Math.ceil(Math.max(0, autostartDeadline - performance.now()) / 1000);
  const full = state.players.length >= state.limits.quick;
  if (left <= 0) note.textContent = "Започваме…";
  else if (full) note.textContent = `Масата е пълна. Започваме след ${left} s.`;
  else note.textContent = `Играта тръгва сама след ${left} s. Ако дотогава не дойдат още хора, празните места заемат ботове.`;
}
setInterval(updateAutostart, 250);

function renderLobby() {
  autostartDeadline = state.autostart_ms === null || state.autostart_ms === undefined ? null : performance.now() + state.autostart_ms;
  const key = JSON.stringify([state.players, state.settings, state.host_id, me, state.public, state.quick, autostartDeadline !== null]);
  if (key === lobbyKey) return updateAutostart();
  lobbyKey = key;
  const host = isHost();
  const s = state.settings;
  const count = state.players.length;

  // покана
  const link = `${location.origin}/room/${CODE}/`;
  const share = el(
    "section",
    { class: "panel" },
    el("h2", {}, "Покани приятели"),
    el("div", { class: "big-code", "aria-label": `Код ${CODE.split("").join(" ")}` }, CODE),
    el("p", { class: "muted" }, "Сподели кода или връзката. Играят от 2 до 10 души."),
    el(
      "div",
      { class: "share" },
      el("button", { class: "btn small", onclick: copyLink }, "Копирай връзката"),
      navigator.share ? el("button", { class: "btn small", onclick: () => navigator.share({ title: meta.gameName, text: `Ела да играем! Код: ${CODE}`, url: link }).catch(() => {}) }, "Сподели") : null,
    ),
    visibilityControl(host),
  );

  // играчи
  const list = el("ul", { class: "player-list" });
  for (const p of state.players) {
    const tags = [];
    if (p.id === state.host_id) tags.push(el("span", { class: "tag" }, "домакин"));
    if (p.id === me) tags.push(el("span", { class: "tag" }, "ти"));
    if (p.is_bot) tags.push(el("span", { class: "tag" }, p.bot_level === "easy" ? "бот · лесен" : "бот · нормален"));
    if (!p.connected) tags.push(el("span", { class: "tag warn" }, "офлайн"));
    const remove = host && p.id !== me
      ? el("button", {
          class: "btn small ghost",
          title: p.is_bot ? "Махни бота" : "Извади играча",
          "aria-label": p.is_bot ? `Махни ${p.name}` : `Извади ${p.name}`,
          onclick: () => send(p.is_bot ? "remove_bot" : "kick", { player_id: p.id }),
        }, "✕")
      : null;
    list.append(
      el("li", {}, avatar(p), el("span", { class: "grow" }, el("b", {}, p.name), " ", ...tags), remove),
    );
  }
  const players = el(
    "section",
    { class: "panel" },
    el("h2", {}, `Играчи (${count}/${state.limits.max})`),
    list,
    host
      ? el(
          "div",
          { class: "share", style: "margin-top:.8rem" },
          el("button", { class: "btn small", disabled: count >= state.limits.max, onclick: () => send("add_bot", { level: "normal" }) }, "+ Бот"),
          el("button", { class: "btn small", disabled: count >= state.limits.max, onclick: () => send("add_bot", { level: "easy" }) }, "+ Лесен бот"),
        )
      : null,
  );

  // настройки
  const select = (key, options) => {
    const sel = el("select", { class: "input", id: `set-${key}`, disabled: !host, onchange: (e) => send("settings", { settings: { [key]: Number(e.target.value) } }) });
    for (const [value, label] of options) {
      const opt = el("option", { value }, label);
      if (Number(value) === s[key]) opt.selected = true;
      sel.append(opt);
    }
    if (![...sel.options].some((o) => Number(o.value) === s[key])) {
      sel.prepend(el("option", { value: s[key], selected: true }, String(s[key])));
    }
    return sel;
  };
  const toggle = (key, title, hint) => {
    const input = el("input", { type: "checkbox", id: `set-${key}`, disabled: !host, onchange: (e) => send("settings", { settings: { [key]: e.target.checked } }) });
    input.checked = !!s[key];
    return el(
      "div",
      { class: "toggle" },
      el("label", { for: `set-${key}` }, title, el("small", {}, hint)),
      el("span", { class: "switch" }, input, el("span")),
    );
  };
  const settings = el(
    "section",
    { class: "panel", style: "grid-column: 1 / -1" },
    el("h2", {}, host ? "Настройки" : "Настройки (избира домакинът)"),
    el(
      "div",
      { class: "settings-grid" },
      el("div", { class: "field" }, el("label", { for: "set-target_score" }, "Играе се до"), select("target_score", [[100, "100 точки"], [200, "200 точки"], [300, "300 точки"], [500, "500 точки"], [1000, "1000 точки"]])),
      el("div", { class: "field" }, el("label", { for: "set-turn_timer" }, "Таймер за хода"), select("turn_timer", [[0, "Изключен"], [15, "15 секунди"], [30, "30 секунди"], [60, "60 секунди"]])),
      toggle("challenge", "Оспорване на +4", "Нечестно изиграна +4 може да бъде оспорена."),
      toggle("stacking", "Трупане", "+2 върху +2 и +4 върху +4. Последният тегли сбора."),
      toggle("seven_zero", "7-0", "При 7 разменяш ръката си с избран играч, при 0 всички подават ръцете си."),
      toggle("jump_in", "Скачане извън ред", "Идентична на горната карта може да се изиграе по всяко време."),
      toggle("draw_until_playable", "Теглене до карта", "Тегли, докато не изтеглиш карта, която може да се изиграе."),
    ),
  );

  const start = el(
    "section",
    { class: "panel", style: "grid-column: 1 / -1; text-align:center" },
    autostartDeadline !== null ? el("p", { id: "autostart-note", class: "autostart-note", role: "status" }) : null,
    host
      ? el("button", { class: "btn primary", style: "min-width:220px;font-size:1.1rem", disabled: count < state.limits.min, onclick: () => send("start") }, count < state.limits.min ? "Нужни са поне 2 играчи" : "Започни играта")
      : el("p", { class: "muted", style: "margin:0" }, "Изчакай домакина да започне играта."),
  );

  ui.lobby.replaceChildren(share, players, settings, start);
  updateAutostart();
}

function visibilityControl(host) {
  const hint = "Вижда се в „Отворени стаи“ на началната страница и всеки може да влезе.";
  if (!host) {
    return el("p", { class: "muted visibility-note" }, state.public ? `Публична стая. ${hint}` : "Частна стая: влиза се само с кода.");
  }
  const input = el("input", { type: "checkbox", id: "set-public", onchange: (e) => send("visibility", { public: e.target.checked }) });
  input.checked = !!state.public;
  return el(
    "div",
    { class: "toggle visibility-toggle" },
    el("label", { for: "set-public" }, "Публична стая", el("small", {}, hint)),
    el("span", { class: "switch" }, input, el("span")),
  );
}

// ------------------------------------------------------------------ прозорци
function openModal(content, { onClose } = {}) {
  const back = el("div", { class: "modal-back", role: "dialog", "aria-modal": "true" }, content);
  back.addEventListener("click", (e) => {
    if (e.target === back && onClose) onClose();
  });
  ui.modalRoot.replaceChildren(back);
  const focusable = back.querySelector("button, input, select");
  focusable?.focus();
  return back;
}

function closeModal() {
  ui.modalRoot.replaceChildren();
}

function chooseColor() {
  return new Promise((resolve) => {
    pickerOpen = true;
    const done = (value) => {
      pickerOpen = false;
      closeModal();
      phaseModalKey = "";
      resolve(value);
    };
    const buttons = COLORS.map((c) =>
      el("button", { class: `color-choice sw-${c}`, onclick: () => done(c) }, shapeIcon(c), COLOR_NAMES[c][0].toUpperCase() + COLOR_NAMES[c].slice(1)),
    );
    openModal(
      el(
        "div",
        { class: "modal" },
        el("h2", {}, "Избери цвят"),
        el("div", { class: "color-choices" }, buttons),
        el("div", { class: "modal-actions", style: "margin-top:1rem" }, el("button", { class: "btn ghost", onclick: () => done(null) }, "Откажи")),
      ),
      { onClose: () => done(null) },
    );
  });
}

function chooseTarget() {
  return new Promise((resolve) => {
    pickerOpen = true;
    const done = (value) => {
      pickerOpen = false;
      closeModal();
      phaseModalKey = "";
      resolve(value);
    };
    const others = state.players.filter((p) => p.id !== me);
    openModal(
      el(
        "div",
        { class: "modal" },
        el("h2", {}, "С кого разменяш картите?"),
        el(
          "div",
          { class: "target-list" },
          others.map((p) =>
            el("button", { class: "btn", onclick: () => done(p.id) }, avatar(p), el("span", { style: "flex:1" }, p.name), `${p.count} карти`),
          ),
        ),
        el("div", { class: "modal-actions", style: "margin-top:1rem" }, el("button", { class: "btn ghost", onclick: () => done(null) }, "Откажи")),
      ),
      { onClose: () => done(null) },
    );
  });
}

function renderPhaseModal() {
  const g = state.game;
  const phase = state.phase;
  if (phase !== "round_over" && phase !== "game_over") {
    if (phaseModalKey) {
      phaseModalKey = "";
      if (!pickerOpen) closeModal();
    }
    return;
  }
  const key = `${phase}:${g.round}:${state.host_id}:${JSON.stringify(state.players.map((p) => p.score))}`;
  if (key === phaseModalKey) return;
  phaseModalKey = key;
  pickerOpen = false;

  const result = g.round_result;
  const winner = player(result?.winner_id);
  const rows = (result?.hands || [])
    .slice()
    .sort((a, b) => (a.id === result.winner_id ? -1 : b.id === result.winner_id ? 1 : b.points - a.points))
    .map((h) =>
      el(
        "tr",
        { class: h.id === result.winner_id ? "winner" : "" },
        el("td", {}, h.name, h.cards.length ? el("div", { class: "result-cards" }, h.cards.map((c) => cardEl(c))) : null),
        el("td", { class: "num" }, h.id === result.winner_id ? `+${result.points}` : h.points ? `${h.points}` : "0"),
      ),
    );
  const standings = state.players
    .slice()
    .sort((a, b) => b.score - a.score)
    .map((p, i) => el("tr", { class: i === 0 && phase === "game_over" ? "winner" : "" }, el("td", {}, `${i + 1}. ${p.name}`), el("td", { class: "num" }, p.score)));

  const host = isHost();
  let title;
  let actions;
  if (phase === "game_over") {
    const champ = player(g.winner_id);
    title = el("div", { class: "winner-title" }, `🏆 ${champ?.name ?? "?"} печели играта!`);
    actions = [
      host ? el("button", { class: "btn primary", onclick: () => send("new_game") }, "Нова игра") : el("p", { class: "muted" }, "Домакинът може да започне нова игра."),
      el("a", { class: "btn", href: "/" }, "Към началото"),
    ];
  } else {
    title = el("div", { class: "winner-title" }, `${winner?.name ?? "?"} печели рунд ${g.round}!`);
    actions = [host ? el("button", { class: "btn primary", onclick: () => send("new_round") }, "Нов рунд") : el("p", { class: "muted" }, "Изчакай домакина да започне нов рунд.")];
  }
  openModal(
    el(
      "div",
      { class: "modal" },
      title,
      el("h2", { style: "font-size:1rem;text-align:left" }, "Карти в ръцете"),
      el("table", { class: "results" }, el("tbody", {}, rows)),
      el("h2", { style: "font-size:1rem;text-align:left" }, `Класиране (до ${state.settings.target_score} т.)`),
      el("table", { class: "results" }, el("tbody", {}, standings)),
      el("div", { class: "modal-actions" }, actions),
    ),
  );
}

function askName(error = "") {
  const input = el("input", { class: "input", maxlength: 16, value: store.name, placeholder: "Твоето име", "aria-label": "Име" });
  const submit = (e) => {
    e.preventDefault();
    const name = input.value.trim();
    if (!name) return;
    store.name = name;
    closeModal();
    join(name);
  };
  openModal(
    el(
      "form",
      { class: "modal", onsubmit: submit },
      el("h2", {}, `Влез в стая ${CODE}`),
      error ? el("p", { class: "toast error", style: "position:static" }, error) : null,
      el("div", { class: "field" }, el("label", {}, "Име (до 16 символа)"), input),
      el("div", { class: "modal-actions", style: "margin-top:1rem" }, el("button", { class: "btn primary" }, "Влез")),
    ),
  );
  input.focus();
}

function showOverlay(message) {
  closeModal();
  const box = el(
    "div",
    { class: "overlay-msg" },
    el("div", { class: "panel" }, el("h2", {}, message || "Връзката приключи."), el("a", { class: "btn primary", href: "/" }, "Към началото")),
  );
  document.body.append(box);
}

// ------------------------------------------------------------------ лог и чат
function renderChatAndLog() {
  const atBottom = (box) => box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  const chatStick = atBottom(ui.chatList);
  ui.chatList.replaceChildren(
    ...(state.chat.length
      ? state.chat.map((m) => el("div", { class: `chat-item${m.player ? "" : " system"}` }, el("b", {}, `${m.name}: `), m.text))
      : [el("p", { class: "muted" }, "Още няма съобщения.")]),
  );
  if (chatStick) ui.chatList.scrollTop = ui.chatList.scrollHeight;
  const logStick = atBottom(ui.logList);
  ui.logList.replaceChildren(...state.log.map((t) => el("div", { class: "log-item" }, t)));
  if (logStick) ui.logList.scrollTop = ui.logList.scrollHeight;
  lastChatId = state.chat.at(-1)?.id ?? lastChatId;
}

function flushFloats() {
  while (floats.length) {
    const f = floats.shift();
    const chip = ui.opponents.querySelector(`.opp[data-id="${CSS.escape(f.player)}"]`);
    if (!chip) continue;
    const b = el("span", { class: "float-badge" }, f.text);
    chip.append(b);
    setTimeout(() => b.remove(), 1300);
  }
}

function setTab(tab) {
  drawerTab = tab;
  for (const b of ui.drawer.querySelectorAll(".tab")) b.classList.toggle("active", b.dataset.tab === tab);
  ui.chatList.hidden = tab !== "chat";
  ui.logList.hidden = tab !== "log";
  ui.chatForm.hidden = tab !== "chat";
  if (tab === "chat") ui.chatDot.hidden = true;
  const box = tab === "chat" ? ui.chatList : ui.logList;
  box.scrollTop = box.scrollHeight;
}

async function copyLink() {
  const link = `${location.origin}/room/${CODE}/`;
  try {
    await navigator.clipboard.writeText(link);
    toast("Връзката е копирана.");
  } catch {
    toast(link);
  }
}

// ------------------------------------------------------------------ свързване на бутоните
function renderSoundBtn() {
  const on = sound.isEnabled();
  ui.soundBtn.setAttribute("aria-pressed", String(on));
  ui.soundBtn.title = on ? "Изключи звука" : "Включи звука";
  ui.soundBtn.innerHTML = on
    ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12"/></svg>'
    : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="m17 9 5 6m0-6-5 6"/></svg>';
}

ui.soundBtn.addEventListener("click", () => {
  sound.toggle();
  renderSoundBtn();
});
renderSoundBtn();

$("code-chip").addEventListener("click", copyLink);
ui.drawPile.addEventListener("click", () => send("draw"));
$("open-drawer").addEventListener("click", () => {
  ui.drawer.classList.add("open");
  setTab(drawerTab);
});
$("close-drawer").addEventListener("click", () => ui.drawer.classList.remove("open"));
for (const b of ui.drawer.querySelectorAll(".tab")) b.addEventListener("click", () => setTab(b.dataset.tab));
ui.chatForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = ui.chatInput.value.trim();
  if (!text) return;
  if (send("chat", { text })) ui.chatInput.value = "";
});
$("leave-btn").addEventListener("click", () => {
  if (!confirm("Да напуснеш ли стаята? В игра бот ще играе вместо теб.")) return;
  send("leave");
  finished = true;
  store.clearToken(CODE);
  setTimeout(() => { location.href = "/"; }, 250);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") ui.drawer.classList.remove("open");
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && (!ws || ws.readyState === WebSocket.CLOSED) && !finished) {
    retry = 0;
    connect();
  }
});
setTab("chat");

if (ui.app.dataset.exists === "0") {
  showOverlay("Няма стая с такъв код. Може да е изтекла.");
} else {
  connect();
}
