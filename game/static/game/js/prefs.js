// Лични настройки: регистрираните ги пазят на сървъра, гостите - в localStorage.
const KEY = "posledna:prefs";

export const DEFAULTS = {
  theme: "dark", card_size: "m", card_back: "classic", table: "teal", high_contrast: false,
  volume: 70, sound_play: true, sound_turn: true, sound_chat: true, animations: "normal",
  sort_hand: "color", confirm_play: false, auto_shout: false,
};

function readServer() {
  const el = document.getElementById("server-prefs");
  if (!el) return null;
  try { return JSON.parse(el.textContent); } catch { return null; }
}

function readLocal() {
  try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch { return null; }
}

const server = readServer();
export const loggedIn = server !== null;
let current = { ...DEFAULTS, ...(server || readLocal() || {}) };

export function get() { return current; }

export function apply(p = current) {
  const root = document.documentElement;
  const theme = p.theme === "auto" ? (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark") : p.theme;
  root.dataset.theme = theme;
  root.dataset.size = p.card_size;
  root.dataset.table = p.table;
  root.dataset.back = p.card_back;
  root.dataset.anim = p.animations;
  root.toggleAttribute("data-contrast", !!p.high_contrast);
}

function csrf() {
  return document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] || "";
}

export async function save(next) {
  current = { ...current, ...next };
  apply();
  try { localStorage.setItem(KEY, JSON.stringify(current)); } catch { /* частен режим */ }
  if (!loggedIn) return { ok: true, where: "local" };
  const res = await fetch("/api/prefs/", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
    body: JSON.stringify(current),
  });
  if (!res.ok) throw new Error("Настройките не се записаха. Опитай пак.");
  const data = await res.json();
  current = { ...DEFAULTS, ...data.prefs };
  return { ok: true, where: "server" };
}

apply();
