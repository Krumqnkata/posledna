import { cardEl } from "./cards.js";
import { store } from "./storage.js";

const nameInput = document.getElementById("name");
const codeInput = document.getElementById("code");
const errorBox = document.getElementById("home-error");
const form = document.getElementById("join-form");
const createBtn = document.getElementById("create-btn");
const quickBtn = document.getElementById("quick-btn");
const roomList = document.getElementById("room-list");
const roomEmpty = document.getElementById("room-empty");
const loggedIn = nameInput.type === "hidden";

if (!loggedIn) nameInput.value = store.name;

// Ветрило от карти: самата игра е най-добрата витрина.
const fan = document.getElementById("hand-fan");
const demo = [
  { id: 1, kind: "number", color: "blue", value: 4 },
  { id: 2, kind: "skip", color: "green" },
  { id: 3, kind: "number", color: "red", value: 7 },
  { id: 4, kind: "wild4", color: null },
  { id: 5, kind: "reverse", color: "yellow" },
];
demo.forEach((c, i) => {
  const el = cardEl(c);
  el.style.transform = `translateX(${(i - 2) * 34}%) rotate(${(i - 2) * 9}deg)`;
  el.style.zIndex = i;
  fan.append(el);
});
for (const holder of document.querySelectorAll("[data-card]")) {
  holder.replaceWith(cardEl(JSON.parse(holder.dataset.card)));
}

function showError(msg) {
  errorBox.textContent = msg;
  errorBox.hidden = !msg;
}

function readName() {
  if (loggedIn) return nameInput.value;
  const name = nameInput.value.trim().replace(/\s+/g, " ");
  if (!name) {
    showError("Първо напиши името си.");
    nameInput.focus();
    return null;
  }
  if (name.length > 16) {
    showError("Името може да е до 16 символа.");
    return null;
  }
  store.name = name;
  return name;
}

function csrf() {
  return form.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
}

async function openRoom(button, url) {
  showError("");
  if (!readName()) return;
  button.disabled = true;
  try {
    const res = await fetch(url, { method: "POST", headers: { "X-CSRFToken": csrf() } });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Стаята не се създаде. Опитай пак.");
    location.href = `/room/${data.code}/`;
  } catch (err) {
    showError(err.message || "Няма връзка със сървъра. Провери интернета и опитай пак.");
    button.disabled = false;
  }
}

createBtn.addEventListener("click", () => openRoom(createBtn, "/api/rooms/"));
quickBtn.addEventListener("click", () => openRoom(quickBtn, "/api/quick/"));

// ------------------------------------------------------------------ отворени стаи
function playersText(r) {
  return `${r.players} от ${r.max} ${r.max === 1 ? "играч" : "играчи"}`;
}

function roomRow(r) {
  const li = document.createElement("li");
  const info = document.createElement("div");
  info.className = "room-info";
  const title = document.createElement("b");
  title.textContent = r.quick ? "Бърза игра" : `Стаята на ${r.host}`;
  info.append(title);
  const facts = [playersText(r), `до ${r.target_score} точки`, r.turn_timer ? `${r.turn_timer} s за ход` : "без таймер"];
  if (r.quick) facts.unshift(`домакин ${r.host}`);
  for (const text of facts) {
    const span = document.createElement("span");
    span.textContent = text;
    info.append(span);
  }
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn small";
  btn.textContent = "Влез";
  btn.setAttribute("aria-label", `Влез в ${title.textContent}`);
  btn.addEventListener("click", () => {
    showError("");
    if (!readName()) return;
    location.href = `/room/${r.code}/`;
  });
  li.append(info, btn);
  return li;
}

let lastRooms = "";
async function refreshRooms() {
  if (document.hidden) return;
  try {
    const res = await fetch("/api/public-rooms/");
    if (!res.ok) return;
    const { rooms } = await res.json();
    const key = JSON.stringify(rooms);
    if (key === lastRooms) return;
    lastRooms = key;
    roomList.replaceChildren(...rooms.map(roomRow));
    roomEmpty.hidden = rooms.length > 0;
  } catch {
    /* без връзка: опитваме пак след малко */
  }
}
refreshRooms();
setInterval(refreshRooms, 5000);
document.addEventListener("visibilitychange", refreshRooms);

codeInput.addEventListener("input", () => {
  codeInput.value = codeInput.value.replace(/[^a-zA-Z]/g, "").toUpperCase().slice(0, 4);
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  showError("");
  if (!readName()) return;
  const code = codeInput.value.trim().toUpperCase();
  if (!/^[A-Z]{4}$/.test(code)) {
    showError("Кодът е от 4 латински букви, например ABCD.");
    codeInput.focus();
    return;
  }
  try {
    const res = await fetch(`/api/rooms/${code}/`);
    const data = await res.json();
    if (!res.ok || !data.exists) throw new Error("Няма стая с този код. Провери буквите.");
    if (data.phase !== "lobby" && !store.token(code) && !loggedIn) throw new Error("Играта в тази стая вече е започнала.");
    location.href = `/room/${code}/`;
  } catch (err) {
    showError(err.message);
  }
});
