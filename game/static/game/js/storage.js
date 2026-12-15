// Обща работа с localStorage (името и токените за повторно свързване).
const PREFIX = "posledna:";

function safe(fn, fallback = null) {
  try { return fn(); } catch { return fallback; }
}

export const store = {
  get name() { return safe(() => localStorage.getItem(PREFIX + "name"), "") || ""; },
  set name(v) { safe(() => localStorage.setItem(PREFIX + "name", v)); },
  token(code) { return safe(() => localStorage.getItem(PREFIX + "token:" + code)); },
  setToken(code, token) { safe(() => localStorage.setItem(PREFIX + "token:" + code, token)); },
  clearToken(code) { safe(() => localStorage.removeItem(PREFIX + "token:" + code)); },
  get sound() { return safe(() => localStorage.getItem(PREFIX + "sound"), "1") !== "0"; },
  set sound(v) { safe(() => localStorage.setItem(PREFIX + "sound", v ? "1" : "0")); },
};
