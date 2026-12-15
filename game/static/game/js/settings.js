import { backEl, cardEl } from "./cards.js";
import * as prefs from "./prefs.js";
import * as sound from "./sound.js";

const form = document.getElementById("prefs-form");
const status = document.getElementById("save-state");
const preview = document.getElementById("preview");

const RULE_DEFAULTS = { target_score: 500, turn_timer: 0, stacking: false, seven_zero: false, jump_in: false, draw_until_playable: false, challenge: true };

function fill() {
  const p = prefs.get();
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === "radio") el.checked = p[el.name] === el.value;
    else if (el.type === "checkbox") el.checked = !!p[el.name];
    else if (el.type === "range") el.value = p[el.name];
  }
  const rules = { ...RULE_DEFAULTS, ...(p.room_rules || {}) };
  for (const el of form.querySelectorAll("[data-rule]")) {
    const key = el.dataset.rule;
    if (el.type === "checkbox") el.checked = !!rules[key];
    else el.value = String(rules[key]);
  }
}

function collect() {
  const p = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === "radio") { if (el.checked) p[el.name] = el.value; }
    else if (el.type === "checkbox") p[el.name] = el.checked;
    else if (el.type === "range") p[el.name] = Number(el.value);
  }
  const ruleEls = form.querySelectorAll("[data-rule]");
  if (ruleEls.length) {
    p.room_rules = {};
    for (const el of ruleEls) p.room_rules[el.dataset.rule] = el.type === "checkbox" ? el.checked : Number(el.value);
  }
  return p;
}

function renderPreview() {
  preview.replaceChildren(
    cardEl({ id: 1, kind: "number", color: "red", value: 9 }),
    cardEl({ id: 2, kind: "wild4", color: null }),
    cardEl({ id: 3, kind: "skip", color: "blue" }),
    backEl(prefs.get().card_back),
  );
  preview.lastChild.style.marginLeft = "1rem";
  for (const span of document.querySelectorAll("#back-choices [data-back]")) {
    span.replaceChildren(backEl(span.dataset.back));
    span.style.display = "contents";
  }
}

let timer = 0;
async function persist() {
  status.className = "save-state";
  status.textContent = "Записване…";
  try {
    const res = await prefs.save(collect());
    status.className = "save-state ok";
    status.textContent = res.where === "server" ? "Запазено в профила ти." : "Запазено в този браузър.";
  } catch (err) {
    status.className = "save-state err";
    status.textContent = err.message;
  }
}

form.addEventListener("change", () => {
  prefs.apply({ ...prefs.get(), ...collect() });
  renderPreview();
  clearTimeout(timer);
  timer = setTimeout(persist, 250);
});
form.addEventListener("input", (e) => {
  if (e.target.type === "range") {
    clearTimeout(timer);
    timer = setTimeout(persist, 400);
  }
});
document.getElementById("test-sound").addEventListener("click", async () => {
  await prefs.save(collect()).catch(() => {});
  if (!sound.isEnabled()) sound.toggle();
  sound.play("win");
});

fill();
renderPreview();
