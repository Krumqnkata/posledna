// Картите са SVG, вдъхновени от шевиците: ромб с бод в центъра,
// собствена шарка (бод) за всеки цвят и осмолъчка за картите „Смяна на цвят“.
// Шарката и символът в ъгъла правят цветовете различими и без цветно зрение.

export const COLORS = ["red", "yellow", "green", "blue"];
export const COLOR_NAMES = { red: "червено", yellow: "жълто", green: "зелено", blue: "синьо" };
export const KIND_NAMES = {
  skip: "Пропусни",
  reverse: "Обърни",
  draw2: "+2",
  wild: "Смяна на цвят",
  wild4: "+4 и смяна на цвят",
};

const NS = "http://www.w3.org/2000/svg";
const DYE = {
  red: ["#e0484d", "#a61f2b", "#7d1220"],
  yellow: ["#f7c04a", "#d98a0c", "#9a5a00"],
  green: ["#3cb06d", "#1d7a45", "#0f5530"],
  blue: ["#4a80e6", "#2350b4", "#173782"],
};
const LINEN = "#f6f0e3";

// Символ за всеки цвят (цветна слепота)
const SHAPES = {
  red: '<circle cx="12" cy="12" r="8"/>',
  yellow: '<path d="M12 3.2 21.2 19.6H2.8z"/>',
  green: '<rect x="4.2" y="4.2" width="15.6" height="15.6" rx="2"/>',
  blue: '<path d="m12 2.5 2.8 6 6.5.7-4.9 4.4 1.4 6.4L12 16.8 6.2 20l1.4-6.4-4.9-4.4 6.5-.7z"/>',
};

const ICONS = {
  skip: '<g fill="none" stroke="currentColor" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 6.2 9.3 12l-5.8 5.8"/><path d="M10.2 6.2 16 12l-5.8 5.8"/><path d="M20.3 4.8v14.4"/></g>',
  reverse: '<g fill="none" stroke="currentColor" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"><path d="M19.6 12a7.6 7.6 0 1 1-2.2-5.4"/><path d="M20 3.6v4.6h-4.6"/></g>',
  draw2: '<g stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"><rect x="3.4" y="6.4" width="10" height="14" rx="2" fill="none"/><rect x="10.4" y="3.2" width="10" height="14" rx="2" fill="currentColor"/></g>',
};

// ------------------------------------------------------------------ общи дефиниции
function defsMarkup() {
  let out = "";
  for (const [color, [light, mid, dark]] of Object.entries(DYE)) {
    out += `<linearGradient id="dye-${color}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${light}"/><stop offset=".55" stop-color="${mid}"/><stop offset="1" stop-color="${dark}"/></linearGradient>`;
  }
  out += '<linearGradient id="dye-wild" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2c3166"/><stop offset="1" stop-color="#11132b"/></linearGradient>';
  out += '<linearGradient id="dye-back" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#262b5c"/><stop offset="1" stop-color="#14173a"/></linearGradient>';
  const ink = "rgba(255,255,255,.17)";
  // Бодове: ромбчета (червено), зигзаг (жълто), кръстат бод (зелено), точки (синьо)
  out += `<pattern id="stitch-red" width="10" height="10" patternUnits="userSpaceOnUse"><path d="M5 1.6 8.4 5 5 8.4 1.6 5z" fill="none" stroke="${ink}" stroke-width="1"/></pattern>`;
  out += `<pattern id="stitch-yellow" width="10" height="8" patternUnits="userSpaceOnUse"><path d="M0 6 2.5 2 5 6 7.5 2 10 6" fill="none" stroke="rgba(255,255,255,.22)" stroke-width="1.1"/></pattern>`;
  out += `<pattern id="stitch-green" width="9" height="9" patternUnits="userSpaceOnUse"><path d="M2.8 2.8l3.4 3.4M6.2 2.8 2.8 6.2" stroke="${ink}" stroke-width="1.1" stroke-linecap="round"/></pattern>`;
  out += `<pattern id="stitch-blue" width="9" height="9" patternUnits="userSpaceOnUse"><circle cx="4.5" cy="4.5" r="1.25" fill="${ink}"/></pattern>`;
  out += '<pattern id="stitch-wild" width="12" height="12" patternUnits="userSpaceOnUse"><path d="M6 2 10 6 6 10 2 6z" fill="none" stroke="rgba(255,255,255,.07)" stroke-width="1"/></pattern>';
  // Гърбове
  out += '<pattern id="back-classic" width="16" height="16" patternUnits="userSpaceOnUse"><path d="M8 1.5 14.5 8 8 14.5 1.5 8z" fill="none" stroke="rgba(246,240,227,.16)" stroke-width="1"/><circle cx="8" cy="8" r="1.3" fill="rgba(242,177,52,.45)"/></pattern>';
  out += '<pattern id="back-waves" width="20" height="10" patternUnits="userSpaceOnUse"><path d="M0 5c5-5 5 5 10 0s5 5 10 0" fill="none" stroke="rgba(246,240,227,.18)" stroke-width="1.2"/></pattern>';
  out += '<pattern id="back-stars" width="18" height="18" patternUnits="userSpaceOnUse"><path d="M9 4.5 10.2 7.8 13.5 9 10.2 10.2 9 13.5 7.8 10.2 4.5 9 7.8 7.8z" fill="rgba(246,240,227,.2)"/></pattern>';
  out += '<pattern id="back-mono" width="6" height="6" patternUnits="userSpaceOnUse"><path d="M0 6 6 0" stroke="rgba(246,240,227,.08)" stroke-width="1"/></pattern>';
  // Осмолъчка: осем ромба в четирите цвята
  let star = "";
  const order = ["red", "yellow", "green", "blue", "red", "yellow", "green", "blue"];
  order.forEach((c, i) => {
    star += `<path d="M0 0 L6 -9 L0 -24 L-6 -9Z" fill="${DYE[c][0]}" stroke="#11132b" stroke-width=".8" transform="rotate(${i * 45})"/>`;
  });
  star += `<circle r="4" fill="${LINEN}" stroke="#11132b" stroke-width=".8"/>`;
  out += `<g id="rosette">${star}</g>`;
  for (const [name, path] of Object.entries(ICONS)) out += `<symbol id="ico-${name}" viewBox="0 0 24 24">${path}</symbol>`;
  for (const [name, path] of Object.entries(SHAPES)) out += `<symbol id="shape-${name}" viewBox="0 0 24 24">${path}</symbol>`;
  return out;
}

function ensureDefs() {
  if (document.getElementById("card-defs")) return;
  const holder = document.createElementNS(NS, "svg");
  holder.id = "card-defs";
  holder.setAttribute("aria-hidden", "true");
  holder.setAttribute("width", "0");
  holder.setAttribute("height", "0");
  holder.style.position = "absolute";
  holder.innerHTML = `<defs>${defsMarkup()}</defs>`;
  document.body.prepend(holder);
}
ensureDefs();

// ------------------------------------------------------------------ помощни
export function svg(inner, viewBox = "0 0 24 24", cls = "") {
  const el = document.createElementNS(NS, "svg");
  el.setAttribute("viewBox", viewBox);
  el.setAttribute("aria-hidden", "true");
  if (cls) el.setAttribute("class", cls);
  el.innerHTML = inner;
  return el;
}

export function shapeIcon(color) {
  return svg(`<use href="#shape-${color}" fill="currentColor"/>`);
}

export function cardLabel(card) {
  if (!card) return "";
  const name = card.kind === "number" ? String(card.value) : KIND_NAMES[card.kind];
  return card.color ? `${name} (${COLOR_NAMES[card.color]})` : name;
}

function glyphMarkup(card, size, color) {
  // Връща SVG маркиране за знака, центрирано в (0,0)
  if (card.kind === "number") {
    const underline = card.value === 6 || card.value === 9
      ? `<rect x="${-size * 0.2}" y="${size * 0.47}" width="${size * 0.4}" height="${size * 0.07}" rx="${size * 0.03}" fill="${color}"/>`
      : "";
    return `<text class="num" x="0" y="${size * 0.36}" font-size="${size}" text-anchor="middle" fill="${color}">${card.value}</text>${underline}`;
  }
  if (card.kind === "draw2") {
    return `<text class="num" x="0" y="${size * 0.3}" font-size="${size * 0.78}" text-anchor="middle" fill="${color}">+2</text>`;
  }
  const s = size * 0.95;
  return `<use href="#ico-${card.kind}" x="${-s / 2}" y="${-s / 2}" width="${s}" height="${s}" style="color:${color}"/>`;
}

function cornerMarkup(card, x, y, rotate) {
  const ink = LINEN;
  let mark;
  if (card.kind === "number") {
    mark = `<text class="num" x="0" y="0" font-size="17" text-anchor="middle" fill="${ink}">${card.value}</text>`;
    if (card.value === 6 || card.value === 9) mark += `<rect x="-4" y="3" width="8" height="1.8" rx=".9" fill="${ink}"/>`;
  } else if (card.kind === "draw2" || card.kind === "wild4") {
    mark = `<text class="num" x="0" y="0" font-size="13" text-anchor="middle" fill="${ink}">${card.kind === "draw2" ? "+2" : "+4"}</text>`;
  } else if (card.kind === "wild") {
    mark = '<use href="#rosette" transform="translate(0 -5) scale(.34)"/>';
  } else {
    mark = `<use href="#ico-${card.kind}" x="-7" y="-13" width="14" height="14" style="color:${ink}"/>`;
  }
  const shape = card.color
    ? `<use class="corner-shape" href="#shape-${card.color}" x="-4.5" y="5" width="9" height="9" fill="${ink}"/>`
    : "";
  return `<g transform="translate(${x} ${y}) rotate(${rotate})">${mark}${shape}</g>`;
}

function faceMarkup(card) {
  const wild = !card.color;
  const fill = wild ? "url(#dye-wild)" : `url(#dye-${card.color})`;
  const stitch = wild ? "url(#stitch-wild)" : `url(#stitch-${card.color})`;
  const deep = wild ? "#11132b" : DYE[card.color][2];
  let center;
  if (wild) {
    center = '<use href="#rosette" transform="scale(1.3)"/>';
    if (card.kind === "wild4") {
      center += `<g transform="translate(0 46)"><rect x="-17" y="-11" width="34" height="20" rx="10" fill="${LINEN}"/><text class="num" x="0" y="5" font-size="14" text-anchor="middle" fill="#11132b">+4</text></g>`;
    }
  } else {
    center =
      `<rect x="-30" y="-30" width="60" height="60" rx="10" transform="rotate(45)" fill="${LINEN}"/>` +
      `<rect x="-25" y="-25" width="50" height="50" rx="7" transform="rotate(45)" fill="none" stroke="${deep}" stroke-width="1.6" stroke-dasharray="3.4 2.5" stroke-linecap="round"/>` +
      glyphMarkup(card, 42, deep);
    if (card.color) {
      center += `<use class="center-shape" href="#shape-${card.color}" x="-7" y="44" width="14" height="14" fill="${LINEN}" stroke="${deep}" stroke-width="2"/>`;
    }
  }
  return (
    `<rect x="1" y="1" width="98" height="148" rx="12" fill="${LINEN}"/>` +
    `<rect x="6" y="6" width="88" height="138" rx="8" fill="${fill}"/>` +
    `<rect x="6" y="6" width="88" height="138" rx="8" fill="${stitch}"/>` +
    `<rect x="9.5" y="9.5" width="81" height="131" rx="6" fill="none" stroke="rgba(246,240,227,.35)" stroke-width=".9" stroke-dasharray="2.6 2"/>` +
    `<g transform="translate(50 75)">${center}</g>` +
    cornerMarkup(card, 18, 26, 0) +
    cornerMarkup(card, 82, 124, 180)
  );
}

export function cardEl(card, { tag = "div" } = {}) {
  const el = document.createElement(tag);
  el.className = `card c-${card.color || "wild"} k-${card.kind}`;
  el.dataset.id = card.id;
  el.setAttribute("aria-label", cardLabel(card));
  if (tag === "div") el.setAttribute("role", "img");
  const face = svg(faceMarkup(card), "0 0 100 150", "card-svg");
  el.append(face);
  return el;
}

export function backEl(style) {
  const el = document.createElement("div");
  el.className = "card back";
  el.setAttribute("aria-hidden", "true");
  const pattern = style || document.documentElement.dataset.back || "classic";
  el.append(
    svg(
      `<rect x="1" y="1" width="98" height="148" rx="12" fill="${LINEN}"/>` +
        '<rect x="6" y="6" width="88" height="138" rx="8" fill="url(#dye-back)"/>' +
        `<rect x="6" y="6" width="88" height="138" rx="8" fill="url(#back-${pattern})"/>` +
        '<rect x="10" y="10" width="80" height="130" rx="6" fill="none" stroke="rgba(246,240,227,.4)" stroke-width="1" stroke-dasharray="3 2.2"/>' +
        '<g transform="translate(50 75)">' +
        '<rect x="-24" y="-24" width="48" height="48" rx="8" transform="rotate(45)" fill="#14173a" stroke="#f2b134" stroke-width="2"/>' +
        `<text class="num" x="0" y="8" font-size="22" text-anchor="middle" fill="${LINEN}">П!</text>` +
        "</g>",
      "0 0 100 150",
      "card-svg",
    ),
  );
  return el;
}
