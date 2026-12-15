// Кратки звуци, генерирани с Web Audio — без външни файлове. Спазват личните настройки.
import * as prefs from "./prefs.js";
import { store } from "./storage.js";

let ctx = null;
let enabled = store.sound;

function audio() {
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
  }
  if (ctx.state === "suspended") ctx.resume();
  return ctx;
}

function tone(freq, duration = 0.08, { type = "sine", gain = 0.08, delay = 0, slide = 0 } = {}) {
  const a = audio();
  if (!a) return;
  const volume = (prefs.get().volume ?? 70) / 100;
  if (volume <= 0) return;
  const t = a.currentTime + delay;
  const osc = a.createOscillator();
  const g = a.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, t);
  if (slide) osc.frequency.exponentialRampToValueAtTime(freq * slide, t + duration);
  g.gain.setValueAtTime(gain * volume * 1.4, t);
  g.gain.exponentialRampToValueAtTime(0.0001, t + duration);
  osc.connect(g).connect(a.destination);
  osc.start(t);
  osc.stop(t + duration + 0.02);
}

const SOUNDS = {
  play: () => { tone(520, 0.06, { type: "triangle" }); tone(780, 0.07, { type: "triangle", delay: 0.04 }); },
  draw: () => tone(300, 0.09, { type: "sine", slide: 1.6 }),
  turn: () => { tone(660, 0.08); tone(990, 0.12, { delay: 0.09 }); },
  shout: () => { tone(880, 0.1, { type: "square", gain: 0.05 }); tone(1180, 0.16, { type: "square", gain: 0.05, delay: 0.1 }); },
  bad: () => tone(180, 0.18, { type: "sawtooth", gain: 0.05, slide: 0.7 }),
  reverse: () => tone(440, 0.25, { type: "triangle", slide: 0.5 }),
  win: () => [523, 659, 784, 1046].forEach((f, i) => tone(f, 0.16, { type: "triangle", delay: i * 0.12 })),
  chat: () => tone(1200, 0.05, { gain: 0.04 }),
};

// Кой звук от коя група настройки зависи
const GROUP = { play: "sound_play", draw: "sound_play", reverse: "sound_play", shout: "sound_play", bad: "sound_play", win: "sound_play", turn: "sound_turn", chat: "sound_chat" };

export function play(name) {
  if (!enabled) return;
  const group = GROUP[name];
  if (group && prefs.get()[group] === false) return;
  try { SOUNDS[name]?.(); } catch { /* браузърът може да откаже звук без жест */ }
}

export function isEnabled() { return enabled; }
export function toggle() {
  enabled = !enabled;
  store.sound = enabled;
  if (enabled) audio();
  return enabled;
}
