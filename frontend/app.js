const API = window.BARF_API || "/api";
const COLORS = { green: "#16a34a", yellow: "#f59e0b", red: "#e0362c", closed: "#334155" };
const ROUTE_BLUE = "#1d6fd8";
const LEVEL_TEXT = { green: "OK", yellow: "Caution", red: "Dangerous", closed: "Closed" };
const STATUS_TEXT = { closed: "Closed", "4x4_only": "4×4 only", open: "Open", caution: "Caution" };
const MODE_HINT = {
  forecast: "One answer for right now. We won't keep checking.",
  replay: "Real weather from a past day, to see what we would have said.",
};
const STATE_UI = {
  clear: ["checkCircle", "Your plan works"], move: ["hourglass", "Change your time"], stop: ["stop", "Not safe right now"],
  on_road: ["route", "On the road"], done: ["flag", "Finished"],
};
const ALERT_IC = {
  closure: "ban", unsafe: "alert", moved: "clock", no_window: "stop", leave_by: "timer", clear: "checkCircle",
  window_open: "checkCircle", sooner: "clock", ahead: "alert", reminder: "bell", blind: "eyeOff", start: "eye", switched: "swap",
};
const QUIET = new Set(["start", "switched"]);   // you did these yourself, so they're logged but not announced
const POLL_SECONDS = 20;
const STALE_MINUTES = 90;

// =============== icons ===============
// Line icons on a 24×24 grid (several adapted from Lucide, ISC licence); vehicles are drawn side-on on a 32×20 grid.
const ICONS = {
  snow: '<path d="M2 12h20M12 2v20m8-6-4-4 4-4M4 8l4 4-4 4M16 4l-4 4-4-4M8 20l4-4 4 4"/>',
  ice: '<path d="M12 21.5a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5S5 12.5 5 14.5a7 7 0 0 0 7 7z"/><path d="M12 11.5v6m-2.6-4.5 5.2 3m0-3-5.2 3"/>',
  fog: '<path d="M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"/><path d="M16 17H7m10 4H9"/>',
  blizzard: '<path d="M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"/><path d="M8 15h.01M8 19h.01M12 17h.01M12 21h.01M16 15h.01M16 19h.01"/>',
  wind: '<path d="M17.7 7.7a2.5 2.5 0 1 1 1.8 4.3H2M9.6 4.6A2 2 0 1 1 11 8H2m10.6 11.4A2 2 0 1 0 14 16H2"/>',
  avalanche: '<path d="m8 3 4 8 5-5 5 15H2L8 3z"/><path d="M4.1 15.1c2.6-1.6 5.2-1.4 7.9.4 2.7 1.9 5.5 2 8.2.2"/>',
  mountain: '<path d="m8 3 4 8 5-5 5 15H2L8 3z"/>',
  cold: '<path d="M12 4v10.5a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/><path d="M18.5 4v6m-2.6-4.5 5.2 3m0-3-5.2 3"/>',
  thermo: '<path d="M14 4v10.5a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/>',
  shield: '<path d="M20 13c0 5-3.5 7.5-7.7 9a1 1 0 0 1-.6 0C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.2-2.7a1.2 1.2 0 0 1 1.6 0C14.5 3.8 17 5 19 5a1 1 0 0 1 1 1z"/><path d="M12 8v4m0 4h.01"/>',
  news: '<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/><path d="M18 14h-8m5 4h-5M10 6h8v4h-8z"/>',
  radio: '<path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9M7.8 16.2a6 6 0 0 1 0-8.5M16.2 7.8a6 6 0 0 1 0 8.5M19.1 4.9C23 8.8 23 15.1 19.1 19"/><circle cx="12" cy="12" r="2"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3m.1 4h.01"/>',
  tunnel: '<path d="M2 21h20M3.5 21v-9a8.5 8.5 0 0 1 17 0v9"/><path d="M8 21v-8a4 4 0 0 1 8 0v8"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  pin: '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
  flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1zM4 22v-7"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  cloud: '<path d="M17.5 19H9a7 7 0 1 1 6.7-9h1.8a4.5 4.5 0 1 1 0 9Z"/>',
  swap: '<path d="m16 3 4 4-4 4M20 7H4m4 14-4-4 4-4M4 17h16"/>',
  route: '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/><circle cx="18" cy="5" r="3"/>',
  road: '<path d="M4 22 9 2m11 20L15 2M12 4v2m0 4v3m0 4v4"/>',
  milestone: '<path d="M18 6H5a2 2 0 0 0-2 2v3a2 2 0 0 0 2 2h13l4-3.5L18 6ZM12 13v8M12 3v3"/>',
  timer: '<path d="M10 2h4m-2 12 3-3"/><circle cx="12" cy="14" r="8"/>',
  alert: '<path d="m21.7 18-8-14a2 2 0 0 0-3.5 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3Z"/><path d="M12 9v4m0 4h.01"/>',
  hourglass: '<path d="M5 22h14M5 2h14m-2 20v-4.2a2 2 0 0 0-.6-1.4L12 12l-4.4 4.4a2 2 0 0 0-.6 1.4V22M7 2v4.2a2 2 0 0 0 .6 1.4L12 12l4.4-4.4a2 2 0 0 0 .6-1.4V2"/>',
  stop: '<path d="M7.9 2h8.2L22 7.9v8.2L16.1 22H7.9L2 16.1V7.9z"/><path d="m15 9-6 6m0-6 6 6"/>',
  checkCircle: '<circle cx="12" cy="12" r="10"/><path d="m8 12 3 3 5-6"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  bulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5M9 18h6m-5 4h4"/>',
  backpack: '<path d="M4 10a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2ZM8 10h8m-8 8h8M8 22v-6a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v6M9 6V4a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2"/>',
  fuel: '<path d="M3 22h12M4 9h10m0 13V4a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v18m10-9h2a2 2 0 0 1 2 2v2a2 2 0 0 0 4 0V9.8a2 2 0 0 0-.6-1.4L18 5"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  shirt: '<path d="M20.4 3.5 16 2a4 4 0 0 1-8 0L3.6 3.5a2 2 0 0 0-1.3 2.2l.6 3.5a1 1 0 0 0 1 .8H6v10c0 1.1.9 2 2 2h8a2 2 0 0 0 2-2V10h2.2a1 1 0 0 0 1-.8l.6-3.5a2 2 0 0 0-1.4-2.2z"/>',
  cup: '<path d="M10 2v2m4-2v2M6 2v2m10 4a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1"/>',
  torch: '<path d="M18 6c0 2-2 2-2 4v10a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2V10c0-2-2-2-2-4V2h12zM6 6h12m-6 6h.01"/>',
  glove: '<path d="M18 11V6a2 2 0 0 0-4 0m0 4V4a2 2 0 0 0-4 0v2m0 4.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.9-6-2.3l-3.6-3.6a2 2 0 0 1 2.8-2.8L7 15"/>',
  phone: '<rect width="14" height="20" x="5" y="2" rx="2"/><path d="M12 18h.01"/>',
  glasses: '<circle cx="6" cy="15" r="4"/><circle cx="18" cy="15" r="4"/><path d="M14 15a2 2 0 0 0-4 0M2.5 13 5 7c.7-1.3 1.4-2 3-2m13.5 8L19 7c-.7-1.3-1.5-2-3-2"/>',
  sos: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4m0-4h.01"/>',
  ext: '<path d="M15 3h6v6M10 14 21 3m-3 10v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.8 9.8 0 0 1 6.7 2.7L21 8m0-5v5h-5m5 4a9 9 0 0 1-9 9 9.8 9.8 0 0 1-6.7-2.7L3 16m5 0H3v5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  plus: '<path d="M5 12h14M12 5v14"/>',
  ban: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M6.3 17.7l-1.4 1.4M19.1 4.9l-1.4 1.4"/>',
  msg: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
  send: '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
  arrow: '<path d="M5 12h14m-7-7 7 7-7 7"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  eyeOff: '<path d="M9.9 4.2A9.1 9.1 0 0 1 12 4c6.5 0 10 8 10 8a13.2 13.2 0 0 1-1.7 2.7M6.6 6.6A13.5 13.5 0 0 0 2 12s3.5 8 10 8a9.7 9.7 0 0 0 5.4-1.6M2 2l20 20M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  play: '<path d="m7 4 13 8-13 8z"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  star: '<path d="M12 2l3.1 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.8 21l1.2-6.8-5-4.9 6.9-1z"/>',
};
const wheels = (r = 2.5, y = 16, extra = "") =>
  `<circle cx="8.5" cy="${y}" r="${r}"${extra}/><circle cx="23.5" cy="${y}" r="${r}"${extra}/>`;
const OFFROAD_BODY = '<path d="M5.5 14.6H4a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h1.3L7 3h11l3.2 3.6 5.3.9c.9.2 1.5.9 1.5 1.8v4.3a1 1 0 0 1-1 1h-1.5m-14 0h9"/><path d="M5.3 8h16M12.5 3v5M6.5 1.2h11M1.5 7.5v5"/>';
const VEHICLE_ART = {
  bike: '<circle cx="6.5" cy="15" r="3.5"/><circle cx="25.5" cy="15" r="3.5"/><path d="M6.5 15 10.5 9H17l5.9-3M19.5 4.5h3l3 10.5M12 15h6l5.7-6.2M9.5 9 8 7.5"/>',
  hatchback: '<path d="M6 16H4.5a1 1 0 0 1-1-1v-4.3L6.2 6H17l5 4.6 4.5.9c.9.2 1.5 1 1.5 1.9V15a1 1 0 0 1-1 1H26m-15 0h10"/><path d="M6.6 10.6H22M12.5 6v4.6"/>' + wheels(),
  sedan: '<path d="M6 16H4a1 1 0 0 1-1-1v-3c0-.6.4-1 1-1.1L8.5 10l3.2-3.4c.4-.4 1-.6 1.5-.6h4.6c.6 0 1.1.2 1.5.6L23 10l4.5.8c.9.2 1.5.9 1.5 1.8V15a1 1 0 0 1-1 1H26m-15 0h10"/><path d="M8.5 10H23m-7.5-4v4"/>' + wheels(),
  suv: '<path d="M6 16H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1h.8L6.5 4H20l3.5 5 4 .8c.9.2 1.5.9 1.5 1.8V15a1 1 0 0 1-1 1H26m-15 0h10"/><path d="M4.5 9h19M13.5 4v5"/>' + wheels(2.6),
  "4x4": OFFROAD_BODY + wheels(3, 15.8),
  "4x4_chains": OFFROAD_BODY + wheels(3, 15.8, ' stroke-dasharray="1.5 1.1" stroke-width="2.3"') +
    '<circle cx="8.5" cy="15.8" r=".9"/><circle cx="23.5" cy="15.8" r=".9"/>',
  tempo: '<path d="M6 16H4a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1h16.6c.5 0 .9.2 1.2.6l3.7 5.2 2.6.6c.8.2 1.4.9 1.4 1.7V15a1 1 0 0 1-1 1H26m-15 0h10"/><path d="M5.5 6h4v3.5h-4zM12 6h4v3.5h-4zm6.5 0h2.8l2.3 3.5h-5.1z"/>' + wheels(),
  heavy: '<path d="M6 16H3.5a1 1 0 0 1-1-1V3.5A1.5 1.5 0 0 1 4 2h23.5A1.5 1.5 0 0 1 29 3.5V15a1 1 0 0 1-1 1h-2m-15 0h10"/><path d="M2.5 9H29M8 2v7m5.5-7v7M19 2v7m5.5-7v7"/>' + wheels(),
  car: "",
};
VEHICLE_ART.car = VEHICLE_ART.hatchback;

function ic(name, cls = "") {
  if (VEHICLE_ART[name]) return `<svg class="ic veh ${cls}" viewBox="0 0 32 20" aria-hidden="true">${VEHICLE_ART[name]}</svg>`;
  return `<svg class="ic ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ICONS.alert}</svg>`;
}
const HAZARD_IC = {
  snow: "snow", snowed_in: "ban", likely_closed: "ban", black_ice: "ice", visibility: "fog", fog: "fog", whiteout: "blizzard", wind: "wind", avalanche: "avalanche",
  cold: "cold", official: "shield", news: "news", report: "users", data: "help", tunnel: "tunnel",
};
const PACK_IC = {
  fuel: "fuel", chains: "link", layers: "shirt", food: "cup", tunnel: "tunnel", light: "torch",
  gloves: "glove", battery: "phone", glasses: "glasses", sos: "sos",
};
const KIND_IC = { snow: "snow", ice: "ice", blocked: "ban", clear: "sun", other: "msg" };
const STATUS_IC = { closed: "ban", "4x4_only": "4x4", open: "checkCircle", caution: "alert" };
document.querySelectorAll("[data-ic]").forEach((el) => (el.outerHTML = ic(el.dataset.ic, el.className)));

// =============== helpers ===============
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pad = (n) => String(n).padStart(2, "0");
const hhmm = (iso) => (iso ? iso.slice(11, 16) : "");
const weekday = (iso) => new Date(iso).toLocaleDateString("en-IN", { weekday: "short" });
const dayTime = (iso) => `${weekday(iso)} ${hhmm(iso)}`;
const duration = (min) => (min >= 60 ? `${Math.floor(min / 60)} h ${pad(min % 60)} min` : `${min} min`);
const ageText = (h) => (h < 1 ? `${Math.max(1, Math.round(h * 60))} min ago` : `${Math.round(h)} h ago`);
const kmText = (a, b) => `km ${Math.round(a)}–${Math.round(b)}`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const localIso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

const state = { tg: { enabled: false }, tgLink: null, watches: [], places: [], vehicles: [], vehicle: null, mode: "forecast", trip: null, result: null, avoid: [], optionKinds: loadOptionKinds(), optionsToken: 0, reportKind: "snow", lines: {} };

// A random id kept in this browser, so you only see your own trips. It isn't linked to who you are.
const WATCHER = (() => {
  try {
    let id = localStorage.getItem("barf.watcher");
    if (!id) {
      id = crypto.randomUUID ? crypto.randomUUID() : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
      localStorage.setItem("barf.watcher", id);
    }
    return id;
  } catch { return "this-browser"; }
})();

// Official notices override the forecast for everyone, so only the team adds them: open the page with #admin.
const ADMIN = location.hash === "#admin";
const adminKey = () => { try { return sessionStorage.getItem("barf.adminKey") || ""; } catch { return ""; } };

async function api(method, path, body) {
  const res = await fetch(API + path, {
    method,
    headers: { "x-watcher": WATCHER, ...(body ? { "content-type": "application/json" } : {}),
      ...(ADMIN && adminKey() ? { "x-admin-key": adminKey() } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 429) throw new Error("Lots of people are checking right now. Please try again in a few seconds.");
  const data = res.status === 204 ? null : await res.json();
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return data;
}

function toast(msg, icon = "checkCircle", ms = 3400) {
  const t = $("toast");
  t.innerHTML = `${ic(icon)}<span>${esc(msg)}</span>`;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), ms);
}

function showError(msg) {
  $("error").textContent = msg;
  $("error").hidden = !msg;
}

// =============== snowfall ===============
(function snow() {
  const canvas = $("snow");
  const ctx = canvas.getContext("2d");
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let flakes = [], w = 0, h = 0, running = true;
  function resize() {
    const r = canvas.getBoundingClientRect();
    w = canvas.width = r.width * devicePixelRatio;
    h = canvas.height = r.height * devicePixelRatio;
    const n = Math.round((r.width * r.height) / 9000);
    flakes = Array.from({ length: n }, () => ({
      x: Math.random() * w, y: Math.random() * h, r: (Math.random() * 2.2 + 0.6) * devicePixelRatio,
      s: Math.random() * 0.6 + 0.25, d: Math.random() * Math.PI * 2, o: Math.random() * 0.5 + 0.35,
    }));
  }
  function frame(t) {
    ctx.clearRect(0, 0, w, h);
    for (const f of flakes) {
      if (!still) {
        f.y += f.s * devicePixelRatio * 1.2;
        f.x += Math.sin(t / 1800 + f.d) * 0.35 * devicePixelRatio;
        if (f.y > h) { f.y = -5; f.x = Math.random() * w; }
      }
      ctx.beginPath();
      ctx.fillStyle = `rgba(255,255,255,${f.o})`;
      ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
      ctx.fill();
    }
    if (running && !still) requestAnimationFrame(frame);
  }
  resize();
  window.addEventListener("resize", resize);
  new IntersectionObserver(([e]) => {
    const was = running;
    running = e.isIntersecting;
    if (running && !was) requestAnimationFrame(frame);
  }).observe(canvas);
  requestAnimationFrame(frame);
})();

// =============== map ===============
const map = L.map("map", { zoomControl: true }).setView([32.4, 77.1], 9);
const baseLayers = {
  Map: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }),
  Terrain: L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
    maxZoom: 17,
    attribution: 'Map data &copy; OpenStreetMap contributors, SRTM · Style &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)',
  }),
  Satellite: L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 18, attribution: "Imagery &copy; Esri",
  }),
};
baseLayers.Map.addTo(map);
L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);
const casingLayer = L.layerGroup().addTo(map);
const routeLayer = L.layerGroup().addTo(map);
const placeLayer = L.layerGroup().addTo(map);

function stretchPopup(s) {
  const hz = (s.hazards || []).filter((h) => h.level !== "green").map((h) => `<li>${esc(h.message)}</li>`).join("");
  return (
    `<strong>${esc(s.name)}</strong>` + (s.rating ? ` <span class="pop-rate ${esc(s.rating)}">${LEVEL_TEXT[s.rating]}</span>` : "") + "<br>" +
    (s.eta ? `You reach it ~${esc(hhmm(s.eta))} · ` : "") +
    `${Math.round(s.elev).toLocaleString()} m` + (s.temperature != null ? ` · ${s.temperature} °C` : "") +
    (hz ? `<ul>${hz}</ul>` : s.rating ? "<br>No hazards found." : "")
  );
}

function drawRoute(stretches) {
  casingLayer.clearLayers();
  routeLayer.clearLayers();
  state.lines = {};
  stretches.forEach((s) => {
    L.polyline(s.coords, { color: "#fff", weight: 11, opacity: 0.9 }).addTo(casingLayer);
    const line = L.polyline(s.coords, {
      color: s.rating ? COLORS[s.rating] : ROUTE_BLUE, weight: 6, opacity: 0.95,
      dashArray: s.tunnel ? "4 9" : null, lineCap: "round",
    }).bindPopup(stretchPopup(s));
    line.addTo(routeLayer);
    state.lines[s.id] = line;
  });
}

function drawPlaces(trip) {
  placeLayer.clearLayers();
  const many = trip.waypoints.length > 10;
  trip.waypoints.forEach((w, i) => {
    const end = i === 0 || i === trip.waypoints.length - 1;
    L.circleMarker([w.lat, w.lon], {
      radius: end ? 7 : 4.5, color: end ? "#fff" : "#24507a", weight: end ? 3 : 2,
      fillColor: end ? "#0b2136" : "#fff", fillOpacity: 1,
    })
      .bindTooltip(`${w.name} · ${w.elev.toLocaleString()} m`, {
        permanent: end || !many, direction: "top", offset: [0, -6], className: `place-label${end ? " end" : ""}`,
      })
      .addTo(placeLayer);
  });
}

function fitTrip() {
  const pts = Object.values(state.lines).flatMap((l) => l.getLatLngs());
  map.invalidateSize();
  if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [36, 36] });
}
// The map's box changes size as fonts load and the layout settles: re-measure and re-fit when it does.
let lastMapSize = "";
new ResizeObserver(() => {
  const r = $("map").getBoundingClientRect();
  const size = `${Math.round(r.width)}x${Math.round(r.height)}`;
  if (size !== lastMapSize && r.width > 0) {
    lastMapSize = size;
    fitTrip();
  }
}).observe($("map"));

function zoomTo(ids) {
  const pts = ids.flatMap((id) => (state.lines[id] ? state.lines[id].getLatLngs() : []));
  if (!pts.length) return;
  map.fitBounds(L.latLngBounds(pts), { padding: [50, 50], maxZoom: 13 });
  if (window.innerWidth < 1100) $("map").scrollIntoView({ behavior: "smooth", block: "center" });
}

function highlight(ids) {
  const on = new Set(ids || []);
  Object.entries(state.lines).forEach(([id, line]) => {
    if (!ids) line.setStyle({ opacity: 0.95, weight: 6 });
    else line.setStyle(on.has(Number(id)) ? { opacity: 1, weight: 10 } : { opacity: 0.25, weight: 5 });
  });
}

// =============== elevation profile ===============
function drawProfile(trip, stretches) {
  const box = $("profile");
  const W = Math.max(320, box.clientWidth), H = 168;
  const pl = 46, pr = 10, pt = 26, pb = 34;
  const prof = trip.profile, total = trip.length_km;
  const elevs = prof.map((p) => p[1]);
  const lo = Math.floor((Math.min(...elevs) - 80) / 100) * 100, hi = Math.ceil((Math.max(...elevs) + 80) / 100) * 100;
  const x = (km) => pl + (km / total) * (W - pl - pr);
  const base = H - pb - 12;
  const y = (e) => pt + (1 - (e - lo) / (hi - lo)) * (base - pt);
  const line = prof.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const area = `${line}L${x(total).toFixed(1)},${base}L${x(0).toFixed(1)},${base}Z`;
  const mid = Math.round((lo + hi) / 200) * 100;

  const band = stretches
    .map((s) => `<rect x="${x(s.km_start)}" y="${base + 4}" width="${Math.max(1, x(s.km_end) - x(s.km_start) - 0.8)}" height="8" rx="2.5" fill="${s.rating ? COLORS[s.rating] : "#9cc7e8"}"/>`)
    .join("");
  const tunnels = trip.tunnels
    .map((t) => {
      const w = x(t.to_km) - x(t.from_km);
      const name = t.name.replace(/ Tunnel$/, "");
      return `<rect x="${x(t.from_km)}" y="${pt - 4}" width="${w}" height="${base - pt + 4}" fill="url(#hatch)" rx="3"/>` +
        (w > 34 ? `<text x="${x(t.from_km) + w / 2}" y="${base - 7}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#334155">${esc(w > 70 ? t.name : name)}</text>` : "");
    })
    .join("");
  // Pick which towns get a name: keep them ~58 px apart, always name the last town, and drop the
  // name before it if the two would print on top of each other (e.g. Tandi and Keylong on a phone).
  const n = trip.waypoints.length;
  const named = new Array(n).fill(false);
  let lastX = -99;
  trip.waypoints.forEach((w, i) => {
    const px = x(w.km);
    if (px - lastX > 58 || i === n - 1) { named[i] = true; lastX = px; }
  });
  const endX = x(trip.waypoints[n - 1].km), endW = trip.waypoints[n - 1].name.length * 6.2;
  for (let i = n - 2; i > 0; i--) {
    if (!named[i]) continue;
    if (endX - endW - x(trip.waypoints[i].km) < trip.waypoints[i].name.length * 3.3) named[i] = false;
    break;
  }
  const places = trip.waypoints
    .map((w, i) => {
      const px = x(w.km);
      const last = i === n - 1;
      const label = named[i];
      return `<line x1="${px}" x2="${px}" y1="${pt - 4}" y2="${base}" stroke="#a9bccd" stroke-dasharray="2 3" stroke-width="1"/>` +
        (label ? `<text x="${px}" y="${pt - 10}" text-anchor="${i === 0 ? "start" : last ? "end" : "middle"}" font-size="10.5" font-weight="600" fill="#24507a">${esc(w.name)}</text>` : "");
    })
    .join("");
  const ticks = [0, total / 2, total]
    .map((k, i) => `<text x="${x(k)}" y="${H - 6}" text-anchor="${["start", "middle", "end"][i]}" font-size="10" fill="#64748b">${Math.round(k)} km</text>`)
    .join("");
  const grid = [hi, mid, lo]
    .map((e) => `<line x1="${pl}" x2="${W - pr}" y1="${y(e)}" y2="${y(e)}" stroke="#e3ecf4"/>` +
      `<text x="${pl - 6}" y="${y(e) + 3.5}" text-anchor="end" font-size="10" fill="#64748b">${e.toLocaleString()} m</text>`)
    .join("");

  box.innerHTML =
    `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Elevation profile of the route">
      <defs>
        <linearGradient id="pf" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5fb0e6" stop-opacity=".55"/><stop offset="1" stop-color="#e6f2fb" stop-opacity=".25"/></linearGradient>
        <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="#e2e8f0" fill-opacity=".55"/><line x1="0" y1="0" x2="0" y2="6" stroke="#a3b3c4" stroke-width="1.4"/></pattern>
      </defs>
      ${grid}${tunnels}
      <path d="${area}" fill="url(#pf)"/>
      <path d="${line}" fill="none" stroke="${ROUTE_BLUE}" stroke-width="2.2" stroke-linejoin="round"/>
      ${places}${band}${ticks}
      <line id="pf-cursor" x1="0" x2="0" y1="${pt - 4}" y2="${base + 12}" stroke="#0b2136" stroke-width="1.2" visibility="hidden"/>
      <circle id="pf-dot" r="4.5" fill="#fff" stroke="${ROUTE_BLUE}" stroke-width="2.2" visibility="hidden"/>
      <rect id="pf-hit" x="${pl}" y="0" width="${W - pl - pr}" height="${H}" fill="transparent" style="cursor:pointer"/>
    </svg><div class="tip" hidden></div>`;

  const hit = box.querySelector("#pf-hit"), cursor = box.querySelector("#pf-cursor"), dot = box.querySelector("#pf-dot"), tip = box.querySelector(".tip");
  const at = (ev) => {
    const r = box.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    const km = Math.min(total, Math.max(0, ((px - pl) / (W - pl - pr)) * total));
    return { px, km, s: stretches.find((s) => km >= s.km_start && km <= s.km_end) || stretches[stretches.length - 1] };
  };
  hit.addEventListener("mousemove", (ev) => {
    const { px, km, s } = at(ev);
    const e = prof.reduce((b, p) => (Math.abs(p[0] - km) < Math.abs(b[0] - km) ? p : b))[1];
    cursor.setAttribute("x1", px); cursor.setAttribute("x2", px); cursor.setAttribute("visibility", "visible");
    dot.setAttribute("cx", px); dot.setAttribute("cy", y(e)); dot.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.style.left = `${Math.min(88, Math.max(12, (px / W) * 100))}%`;
    tip.innerHTML = `<b>${esc(s.name)}</b><br>${Math.round(km)} km · ${Math.round(e).toLocaleString()} m` +
      (s.eta ? ` · ~${hhmm(s.eta)}` : "") + (s.temperature != null ? ` · ${s.temperature} °C` : "") +
      (s.rating ? ` · ${LEVEL_TEXT[s.rating]}` : "");
    highlight([s.id]);
  });
  hit.addEventListener("mouseleave", () => {
    cursor.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tip.hidden = true; highlight(null);
  });
  hit.addEventListener("click", (ev) => { const { s } = at(ev); zoomTo([s.id]); state.lines[s.id]?.openPopup(); });
}
window.addEventListener("resize", () => {
  if (state.trip) drawProfile(state.result ? state.result.trip : state.trip, state.result ? state.result.stretches : state.trip.stretches);
});

// =============== places & trip ===============
function fillPlaceSelect(sel, list, value, network) {
  const regions = [...new Set(list.map((p) => p.region))];
  sel.innerHTML = regions
    .map((r) => `<optgroup label="${esc(r)}">` +
      list.filter((p) => p.region === r)
        .map((p) => `<option value="${esc(p.name)}" ${network != null && p.network !== network ? "disabled" : ""}>${esc(p.name)}</option>`)
        .join("") + "</optgroup>")
    .join("");
  sel.value = value;
  // the search box beside it offers the same towns (only the reachable ones for "To")
  $(`${sel.id}-list`).innerHTML = list.filter((p) => network == null || p.network === network)
    .map((p) => `<option value="${esc(p.name)}">${esc(p.region)}</option>`).join("");
  syncTownFinders();
}

// =============== type-to-search towns ===============
function syncTownFinders() {
  ["from", "to"].forEach((id) => { if (document.activeElement !== $(`${id}-find`)) $(`${id}-find`).value = $(id).value; });
}
["from", "to"].forEach((id) => {
  const box = $(`${id}-find`), sel = $(id);
  const pick = () => {
    const want = box.value.trim().toLowerCase();
    const opt = [...$(`${id}-list`).options].find((o) => o.value.toLowerCase() === want);
    if (opt && opt.value !== sel.value) { sel.value = opt.value; sel.dispatchEvent(new Event("change")); }
    return !!opt;
  };
  box.addEventListener("focus", () => { box.placeholder = sel.value; box.value = ""; });   // empty, so every town is listed
  box.addEventListener("input", pick);
  box.addEventListener("change", pick);
  box.addEventListener("blur", () => { pick(); box.placeholder = ""; box.value = sel.value; });
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === "Escape") box.blur(); });
});

function refreshPlaceSelects(from, to) {
  const net = state.places.find((p) => p.name === from)?.network;
  const sameNet = state.places.filter((p) => p.network === net && p.name !== from);
  if (!sameNet.some((p) => p.name === to)) to = sameNet[sameNet.length - 1]?.name;
  fillPlaceSelect($("from"), state.places, from, null);
  fillPlaceSelect($("to"), state.places.filter((p) => p.name !== from), to, net);
  return to;
}

function showEmpty() {
  $("results").hidden = true;
  $("verdict").hidden = true;
  $("empty-state").hidden = false;
  $("stretches-panel").hidden = true;
}

let tripToken = 0;
async function loadTrip() {
  syncTownFinders();
  const from = $("from").value, to = $("to").value;
  const token = ++tripToken;
  $("trip-line").innerHTML = `<span class="fact">Finding the road…</span>`;
  try {
    const avoid = state.avoid.length ? `&avoid=${encodeURIComponent(state.avoid.join(","))}` : "";
    const trip = await api("GET", `/trip?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}${avoid}`);
    if (token !== tripToken) return;   // the user already picked another trip
    state.trip = trip;
    state.result = null;
    const tunnels = trip.tunnels.length;
    const facts = [
      ["route", `${trip.from} → ${trip.to}`, "main"],
      ["milestone", `${trip.length_km.toFixed(1)} km`],
      trip.via.length ? ["pin", `via ${trip.via.join(", ")}`] : null,
      ["mountain", `up to ${Math.max(...trip.profile.map((p) => p[1])).toLocaleString()} m`],
      tunnels ? ["tunnel", plural(tunnels, "tunnel")] : null,
    ].filter(Boolean);
    $("trip-line").innerHTML = facts.map(([i, t, c]) => `<span class="fact ${c || ""}">${ic(i)}${esc(t)}</span>`).join("");
    $("trip-title").textContent = trip.name;
    $("route-note").textContent = `${trip.note} ${trip.source}`;
    showEmpty();
    drawRoute(trip.stretches);
    drawPlaces(trip);
    fitTrip();
    drawProfile(trip, trip.stretches);
    const opts = [...trip.waypoints.map((w) => w.name), ...trip.tunnels.filter((t) => t.name !== "Tunnel").map((t) => t.name)];
    $("report-place").innerHTML = [...new Set(opts)].map((n) => `<option>${esc(n)}</option>`).join("");
    loadNews();
    loadAdvisories();
    loadReports();
    showError("");
  } catch (err) {
    showError(err.message);
  }
}

$("from").addEventListener("change", () => { state.avoid = [];
  refreshPlaceSelects($("from").value, $("to").value);
  loadTrip();
});
$("to").addEventListener("change", () => { state.avoid = []; loadTrip(); });
$("swap").addEventListener("click", () => {
  const f = $("from").value, t = $("to").value;
  refreshPlaceSelects(t, f);
  loadTrip();
});

// =============== vehicles ===============
function renderVehicles() {
  $("vehicles").innerHTML = state.vehicles
    .map((v) => `<button type="button" class="vehicle" role="radio" aria-checked="${v.id === state.vehicle}" data-id="${esc(v.id)}">
        <span class="v-check">${ic("check")}</span>
        <span class="v-art">${ic(v.id)}</span>
        <span class="v-text"><span class="v-name">${esc(v.label)}</span><span class="v-blurb">${esc(v.blurb)}</span></span></button>`)
    .join("");
  const v = state.vehicles.find((x) => x.id === state.vehicle);
  $("vehicle-tips").innerHTML =
    `<span class="tips-icon">${ic("bulb")}</span><div><div class="tips-title">Snow-country tips for your ${esc(v.noun)}</div>` +
    `<ul class="tips-list">${v.tips.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>`;
  $("vehicles").querySelectorAll(".vehicle").forEach((b) =>
    b.addEventListener("click", () => {
      state.vehicle = b.dataset.id;
      renderVehicles();
      if (state.result) check();
    })
  );
}

// =============== data mode ===============
function setMode(mode) {
  state.mode = mode;
  $("data-mode").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x.dataset.mode === mode));
  $("replay-wrap").hidden = mode !== "replay";
  $("back-live").hidden = mode !== "replay";
  $("check-btn").hidden = mode === "replay";
  $("mode-hint").innerHTML = `${ic("info")}<span>${esc(MODE_HINT[mode])}</span>`;
}
$("data-mode").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));

// =============== check ===============
async function check() {
  const btn = $("check-btn");
  btn.disabled = true;
  btn.querySelector(".check-text").textContent = `Checking ${state.trip ? state.trip.stretches.length : ""} stretches…`;
  showError("");
  try {
    const body = {
      from: $("from").value, to: $("to").value, departure: $("departure").value,
      vehicle: state.vehicle, data: state.mode,
    };
    if (state.avoid.length) body.avoid = state.avoid;
    if (state.mode === "replay") body.replay_date = $("replay-date").value;
    const r = await api("POST", "/assess", body);
    state.result = r;
    renderResult(r);
    loadOptions(body, r);
  } catch (err) {
    showError(err.message);
  } finally {
    btn.disabled = false;
    btn.querySelector(".check-text").textContent = "Check it once";
  }
}
$("check-btn").addEventListener("click", check);

// =============== replay a real storm ===============
// For judges and first visitors on a calm day: the real weather of a day the road really closed, in one click.
document.querySelectorAll(".storm-chip").forEach((b) => b.addEventListener("click", async () => {
  const d = b.dataset;
  setMode("replay");
  $("replay-date").value = d.day;
  $("from").value = d.from;
  $("to").value = d.to;
  state.avoid = [];
  await loadTrip();
  $("departure").value = `${d.day}T${d.time}`;
  await check();
  $("mode-hint").innerHTML = `${ic("info")}<span><b>What really happened:</b> ${esc(d.what)} This check uses only that day's real weather, no news.</span>`;
  $("verdict").scrollIntoView({ behavior: "smooth", block: "start" });
}));

// After a replay, one click returns to planning a real trip (tomorrow 10:00, live forecast).
function backToLive() {
  setMode("forecast");
  $("departure").value = defaultDeparture();
  loadTrip();             // redraws the road without the replayed answer
}
$("back-live").addEventListener("click", () => { backToLive(); toast("Back to the live forecast", "refresh"); });

function joinWords(list) {
  return list.length <= 1 ? list.join("") : `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
}

function leaveAt(time) {
  $("departure").value = time;
  check();
}

function safeWindows(opts) {
  const out = [];
  let start = null;
  opts.forEach((o, i) => {
    if (o.safe && start === null) start = i;
    const last = i === opts.length - 1;
    if (start !== null && (!o.safe || last)) {
      out.push([opts[start].time, opts[o.safe ? i : i - 1].time, start]);
      start = null;
    }
  });
  return out;
}

function renderVerdict(r) {
  const v = r.vehicle, dep = r.departure;
  const bad = r.issues.filter((i) => i.level === "red" || i.level === "closed");
  const cautions = r.issues.filter((i) => i.level === "yellow");
  const badWords = joinWords([...new Set(bad.map((i) => i.title.toLowerCase()))].slice(0, 3));
  let icon, kicker, head, sub, action = "";
  if (r.status === "go") {
    icon = "checkCircle"; kicker = "Verdict · good to go";
    head = cautions.length ? "Go, carefully" : "Good to go";
    sub = cautions.length
      ? `Leaving at ${hhmm(dep)} in your ${v.noun}: no red flags, but ${plural(cautions.length, "thing")} to watch below.`
      : `No red flags for your ${v.noun} if you leave at ${hhmm(dep)}.`;
  } else if (r.status === "wait") {
    const hrs = Math.round((new Date(r.best_departure) - new Date(dep)) / 36e5);
    icon = "hourglass"; kicker = `Verdict · don't leave at ${hhmm(dep)}`;
    head = `Wait. Leave at ${dayTime(r.best_departure)}`;
    sub = `Leaving at ${hhmm(dep)} runs into ${badWords}. Leaving ${hrs} h later avoids every red stretch for your ${v.noun}.`;
    action = `<button type="button" class="verdict-action" data-time="${esc(r.best_departure)}">Check ${esc(hhmm(r.best_departure))} instead ${ic("arrow")}</button>`;
  } else {
    icon = "stop"; kicker = "Verdict · stay put";
    head = "Don't go in the next 24 hours";
    sub = `${badWords.charAt(0).toUpperCase() + badWords.slice(1)} on your route, and no departure time in the next 24 hours avoids them for your ${v.noun}.`;
  }
  $("verdict").className = `verdict ${r.status}`;
  $("verdict").hidden = false;
  $("verdict-icon").innerHTML = ic(icon);
  $("verdict-kicker").textContent = kicker;
  $("verdict-headline").textContent = head;
  $("verdict-sub").textContent = sub;
  const watched = state.watches.some((w) => w.stage === "active" && w.from === r.trip.from && w.to === r.trip.to &&
    (w.avoid || []).join() === [...state.avoid].sort().join() &&
    w.vehicle === v.id && w.departure === dep);
  if (r.data_mode === "forecast" && !watched && new Date(dep) > new Date()) {
    action += `<button type="button" class="verdict-action soft" data-watch="1">${ic("bell")}Watch this trip</button>`;
  }
  $("verdict-actions").innerHTML = action;
  $("verdict-actions").querySelector("[data-time]")?.addEventListener("click", (e) => leaveAt(e.currentTarget.dataset.time));
  $("verdict-actions").querySelector("[data-watch]")?.addEventListener("click", watchTrip);

  const st = r.stats;
  $("stats").innerHTML = [
    ["milestone", `${st.distance_km} km`, "distance"],
    ["timer", duration(st.drive_minutes), `drive time`],
    ["mountain", `${st.max_elev.toLocaleString()} m`, "highest point"],
    ["thermo", st.min_temp != null ? `${Math.round(st.min_temp)} °C` : "–", "coldest on the way"],
    ["alert", `${st.counts.red + st.counts.closed} of ${r.stretches.length}`, "stretches red"],
  ].map(([i, b, s]) => `<div class="stat">${ic(i)}<div><b>${esc(b)}</b><span>${esc(s)}</span></div></div>`).join("");
  renderOvernight(r);
  $("verdict-source").innerHTML = ic("info") + esc(
    `Data: ${r.data_source}` + (r.data_mode === "forecast" ? ` · ${plural(r.news_used, "road news item")} used` : "") +
    (r.uncertain_count ? ` · models disagree on ${plural(r.uncertain_count, "warning")}` : "") +
    (r.news_errors && r.news_errors.length ? ` · ${r.news_errors[0]}` : ""));
}

function renderLeave(r) {
  const opts = r.departure_options;
  const wins = safeWindows(opts);
  // a window that runs into the next day names that day: "Sun 08:00 – Mon 08:00", not "Sun 08:00 – 08:00"
  const span = (w) => (w[0] === w[1] ? dayTime(w[0])
    : `${dayTime(w[0])} – ${w[1].slice(0, 10) !== w[0].slice(0, 10) ? dayTime(w[1]) : hhmm(w[1])}`);
  let cls, icon, text;
  if (!wins.length) {
    cls = "bad"; icon = "stop";
    text = `<b>No safe time to leave in the next 24 hours</b> for your ${esc(r.vehicle.noun)}.`;
  } else if (wins[0][2] === 0) {
    cls = "good"; icon = "checkCircle";
    text = `<b>Your time works.</b> Safe to leave ${esc(span(wins[0]))}` + (wins.length > 1 ? `, and again ${esc(wins.slice(1, 3).map(span).join(", "))}` : "") + ".";
  } else {
    cls = "good"; icon = "clock";
    text = `<b>Safe to leave ${esc(span(wins[0]))}</b>` + (wins.length > 1 ? `, or ${esc(wins.slice(1, 3).map(span).join(", "))}` : "") + ".";
  }
  $("leave-summary").className = `leave-summary ${cls}`;
  $("leave-summary").innerHTML = `${ic(icon)}<span>${text}</span>`;

  const bestIdx = r.best_departure && r.status === "wait" ? opts.findIndex((o) => o.time === r.best_departure) : -1;
  $("leave-strip").innerHTML = opts
    .map((o, i) => {
      const label = i % 3 === 0 ? (hhmm(o.time) === "00:00" ? weekday(o.time) : hhmm(o.time)) : "";
      return `<button type="button" class="slot${i === 0 ? " current" : ""}${i === bestIdx ? " best" : ""}" data-time="${esc(o.time)}"
        title="Leave ${esc(dayTime(o.time))}: ${esc(LEVEL_TEXT[o.level])}${i === 0 ? " (your time)" : ""}">
        ${i === bestIdx ? `<span class="tag">${ic("star")}Best</span>` : ""}<span class="bar ${esc(o.level)}"></span>
        <span class="lbl">${esc(label)}</span></button>`;
    })
    .join("");
  $("leave-strip").querySelectorAll(".slot").forEach((b) => b.addEventListener("click", () => leaveAt(b.dataset.time)));
}

function issueCard(i, n) {
  const where = i.from === i.to ? i.from : `${i.from} → ${i.to}`;
  const when = hhmm(i.eta_from) === hhmm(i.eta_to) ? `~${hhmm(i.eta_from)}` : `${hhmm(i.eta_from)}–${hhmm(i.eta_to)}`;
  const src = i.link
    ? `<div class="issue-src">${ic("news")}<a href="${esc(i.link)}" target="_blank" rel="noopener noreferrer">${esc(i.publisher || "Read the report")}${ic("ext")}</a>${i.published ? `<span>· ${esc(dayTime(i.published))}</span>` : ""}</div>`
    : "";
  return `<article class="issue ${esc(i.level)}" data-n="${n}" title="Click to show on the map">
      <div class="issue-icon">${ic(HAZARD_IC[i.type] || "alert")}</div>
      <div class="issue-body">
        <div class="issue-top"><h4>${esc(i.title)}</h4><span class="pill ${esc(i.level)}">${LEVEL_TEXT[i.level]}</span></div>
        <p class="issue-summary">${esc(i.summary)}</p>
        <div class="issue-meta">
          <span class="meta-chip">${ic("pin")}${esc(where)} <em>${kmText(i.km_from, i.km_to)}</em></span>
          <span class="meta-chip">${ic("clock")}You're there ${esc(when)}</span>
          ${i.uncertain_some ? `<span class="meta-chip unsure" title="The weather models don't agree on this, so it's shown as a caution, not a firm red.">${ic("help")}${i.uncertain ? "Models disagree" : "Models disagree on part"}</span>` : ""}
        </div>
        ${i.advice ? `<div class="issue-advice">${ic("bulb")}<span>${esc(i.advice)}</span></div>` : ""}${src}
      </div></article>`;
}

function renderIssues(r) {
  const real = r.issues.filter((i) => i.level !== "green" || i.type === "news" || i.type === "official");
  $("issue-count").textContent = real.length ? `${plural(real.length, "item")}, most serious first` : "";
  const groups = [
    ["Dangerous", (i) => i.level === "red" || i.level === "closed", "red"],
    ["Be careful", (i) => i.level === "yellow", "yellow"],
    ["Good news", (i) => i.level === "green", "green"],
  ];
  $("issues").innerHTML = real.length
    ? groups.map(([title, test, lvl]) => {
      const items = real.filter(test);
      if (!items.length) return "";
      return `<div class="issue-group"><div class="group-head"><i class="sw ${lvl}"></i>${title}<span class="n">${items.length}</span></div>` +
        items.map((i) => issueCard(i, real.indexOf(i))).join("") + "</div>";
    }).join("")
    : `<div class="all-clear">${ic("checkCircle")}Nothing to flag on any stretch at the times you'll be there.</div>`;
  $("issues").querySelectorAll(".issue").forEach((el) => {
    const iss = real[Number(el.dataset.n)];
    el.addEventListener("mouseenter", () => highlight(iss.stretch_ids));
    el.addEventListener("mouseleave", () => highlight(null));
    el.addEventListener("click", (ev) => { if (!ev.target.closest("a")) zoomTo(iss.stretch_ids); });
  });
}

function renderPack(r) {
  $("pack").innerHTML = r.pack
    .map((p) => `<li><button type="button" aria-pressed="false">
        <span class="box">${ic("check")}</span><span class="p-icon">${ic(PACK_IC[p.id] || "backpack")}</span>
        <span class="p-text"><b>${esc(p.text)}</b><span>${esc(p.detail || "")}</span></span></button></li>`)
    .join("");
  const count = () => {
    const done = $("pack").querySelectorAll(".done").length;
    $("pack-count").textContent = `${done} of ${r.pack.length} ready`;
  };
  $("pack").querySelectorAll("button").forEach((b) =>
    b.addEventListener("click", () => {
      const li = b.parentElement;
      li.classList.toggle("done");
      b.setAttribute("aria-pressed", li.classList.contains("done"));
      count();
    })
  );
  count();
}

function renderStretches(r) {
  $("stretches-panel").hidden = false;
  $("stretch-hint").textContent = `${r.stretches.length} stretches of ~${Math.round(r.stats.distance_km / r.stretches.length)} km, with the time you reach each`;
  $("stretches").innerHTML = r.stretches
    .map((s) => {
      const hz = s.hazards.filter((h) => h.level !== "green");
      const seen = new Set();
      const chips = hz.filter((h) => !seen.has(h.type) && seen.add(h.type))
        .map((h) => `<span class="hz ${esc(h.level)}" title="${esc(h.message)}">${ic(HAZARD_IC[h.type] || "alert")}</span>`).join("");
      const cond = chips || (s.tunnel ? `<span class="cond-tunnel">${ic("tunnel")}Tunnel</span>` : `<span class="cond-clear">Clear</span>`);
      return `<tr data-id="${s.id}">
        <td class="t-time">${esc(hhmm(s.eta))}</td>
        <td><div class="t-name"><span class="dot ${esc(s.rating)}" title="${esc(LEVEL_TEXT[s.rating])}"></span><b>${esc(s.name)}</b><span>${kmText(s.km_start, s.km_end)}</span></div></td>
        <td class="num">${Math.round(s.elev).toLocaleString()} m</td>
        <td class="num">${s.temperature != null ? `${s.temperature} °C` : "–"}</td>
        <td><div class="cond">${cond}</div></td></tr>`;
    })
    .join("");
  $("stretches").querySelectorAll("tr").forEach((tr) =>
    tr.addEventListener("click", () => {
      const id = Number(tr.dataset.id);
      zoomTo([id]);
      state.lines[id]?.openPopup();
    })
  );
}

function renderResult(r) {
  $("empty-state").hidden = true;
  $("results").hidden = false;
  renderVerdict(r);
  renderLeave(r);
  renderWait(r);
  renderAvoidNote(r);
  renderIssues(r);
  renderPack(r);
  drawRoute(r.stretches);
  fitTrip();
  drawProfile(r.trip, r.stretches);
  renderStretches(r);
  const top = $("verdict").getBoundingClientRect().top;
  if (top < 0 || top > window.innerHeight * 0.7) $("verdict").scrollIntoView({ behavior: "smooth", block: "start" });
}

// =============== safer options ===============
function loadOptionKinds() {
  const all = { roads: true, times: true, places: true, wait: true };
  try { return { ...all, ...JSON.parse(localStorage.getItem("barf.optionKinds") || "{}") }; } catch { return all; }
}
function applyOptionKinds() {
  $("option-kinds").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", !!state.optionKinds[b.dataset.kind]));
  $("leave-card").hidden = !state.optionKinds.times;
  $("wait-box").hidden = !state.optionKinds.wait;
}
$("option-kinds").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
  const k = b.dataset.kind;
  state.optionKinds[k] = !state.optionKinds[k];
  localStorage.setItem("barf.optionKinds", JSON.stringify(state.optionKinds));
  applyOptionKinds();
  if ((k === "roads" || k === "places") && state.result) loadOptions(state.lastBody, state.result, true);
}));
applyOptionKinds();

function renderOvernight(r) {
  const halts = r.overnight || [];
  if (!halts.length) { $("overnight").innerHTML = ""; return; }
  const nights = halts.map((h) => `<b>${esc(h.place)}</b> (arrive ${esc(dayTime(h.arrive))}, set off ${esc(dayTime(h.leave))})`);
  $("overnight").innerHTML = `<div class="overnight">${ic("moon")}<span>Too long for one day, so we've planned
    ${halts.length === 1 ? "a night" : `${halts.length} nights`} at ${nights.join(" and ")}. You'd reach
    ${esc(r.trip.to)} about <b>${esc(dayTime(r.arrival))}</b>, and every stretch is checked for the hour you'd really be there.</span></div>`;
}

function renderWait(r) {
  const w = r.wait_at;
  if (!w) { $("wait-box").innerHTML = ""; return; }
  const where = !w.place || w.place === r.trip.from
    ? `<b>Don't set off from ${esc(r.trip.from)} yet.</b> `
    : `If you're already on the road, <b>stop at ${esc(w.place)}</b>${w.eta ? ` (you'd reach it about ${esc(hhmm(w.eta))})` : ""}: it has hotels, food and fuel. `;
  $("wait-box").innerHTML = `<div class="wait-box">${ic("pin")}<span>${where}The road ahead is red at <b>${esc(w.blocked_at)}</b>. Wait there until a later check turns it green.</span></div>`;
}

function renderAvoidNote(r) {
  const note = $("avoid-note");
  if (!state.avoid.length) { note.hidden = true; return; }
  note.hidden = false;
  note.innerHTML = `${ic("route")}<span>Showing another road: ${esc(r.trip.name)}.</span><button type="button" id="avoid-reset">Back to the usual road</button>`;
  $("avoid-reset").addEventListener("click", () => { state.avoid = []; loadTrip().then(check); });
}

function optionCard(o) {
  if (o.error) return `<div class="option"><h5>${esc(o.name)}</h5><p>Couldn't check this one: ${esc(o.error)}</p></div>`;
  const facts = [
    ["milestone", `${Math.round(o.length_km)} km`],
    ["clock", `about ${Math.floor(o.drive_minutes / 60)} h ${String(o.drive_minutes % 60).padStart(2, "0")} min`],
    o.best_departure && o.status === "wait" ? ["star", `safe from ${dayTime(o.best_departure)}`] : null,
    o.top_issues.length ? ["alert", o.top_issues.join(" · ")] : null,
  ].filter(Boolean);
  const level = o.status === "go" ? "green" : o.status === "wait" ? "yellow" : "red";
  const label = o.status === "go" ? "Clear" : o.status === "wait" ? "Wait" : "Not safe";
  return `<div class="option${o.safer ? " safer" : ""}">
      <h5>${esc(o.kind === "place" ? `Go to ${o.to} instead` : o.using && o.using.length ? `Take ${o.using.join(", then ")}` : o.name)}</h5><span class="pill ${level}">${label}</span>
      <p>${esc(o.headline)}${o.safer ? " Safer than your current plan." : ""}</p>
      <div class="opt-facts">${facts.map(([i, t]) => `<span>${ic(i)}${esc(t)}</span>`).join("")}</div>
      <button type="button" class="ghost small" data-opt='${esc(JSON.stringify({ to: o.to, avoid: o.avoid || [] }))}'>${ic("eye")}Check this ${o.kind === "place" ? "trip" : "road"}</button>
    </div>`;
}

async function loadOptions(body, r, force = false) {
  state.lastBody = body;
  const box = $("options-body");
  const wantRoads = state.optionKinds.roads, wantPlaces = state.optionKinds.places;
  if (!wantRoads && !wantPlaces) {
    box.innerHTML = `<div class="options-empty">Switch on <b>Other roads</b> or <b>Nearby places</b> above to see safer choices.</div>`;
    return;
  }
  const kinds = [wantRoads && "roads", wantPlaces && "places"].filter(Boolean);
  if (r.status === "go" && !force) {
    box.innerHTML = `<div class="options-empty">Your road looks fine for this time, so we haven't looked for others.
      <button type="button" class="ghost small" id="options-anyway">${ic("eye")}Compare other roads and places anyway</button></div>`;
    $("options-anyway").addEventListener("click", () => loadOptions(body, r, true));
    return;
  }
  const token = ++state.optionsToken;
  box.innerHTML = `<div class="options-empty">Checking other roads and nearby places…</div>`;
  try {
    const a = await api("POST", "/alternatives", { ...body, kinds, main_status: r.status });
    if (token !== state.optionsToken) return;
    const groups = [];
    if (wantRoads) groups.push(["Other roads to " + a.to, a.roads, `No other road to ${a.to} in our data that isn't far longer.`]);
    if (wantPlaces) groups.push(["Nearby places instead", a.places, `No other place near ${a.to} that we cover.`]);
    box.innerHTML = groups.map(([title, list, none]) => `<div class="options-group"><h4>${esc(title)}</h4>${
      list.length ? list.map(optionCard).join("") : `<div class="options-empty">${esc(none)}</div>`}</div>`).join("");
    box.querySelectorAll("[data-opt]").forEach((b) => b.addEventListener("click", async () => {
      const o = JSON.parse(b.dataset.opt);
      state.avoid = o.avoid;
      if ($("to").value !== o.to) {
        refreshPlaceSelects($("from").value, o.to);
        $("to").value = o.to;
      }
      await loadTrip();
      check();
    }));
  } catch (err) {
    if (token === state.optionsToken) box.innerHTML = `<div class="options-empty">Couldn't check other options: ${esc(err.message)}</div>`;
  }
}

// =============== road status (news) ===============
function rangeText(ranges) {
  return ranges && ranges.length ? ranges.map((r) => kmText(r[0], r[1])).join(", ") : "";
}
function statusBadge(status, label) {
  return `<span class="badge s-${esc(status)}">${ic(STATUS_IC[status] || "alert")}${esc(label || STATUS_TEXT[status] || status)}</span>`;
}

async function loadNews(refresh = false) {
  if (!state.trip) return;
  const q = `/news?from=${encodeURIComponent(state.trip.from)}&to=${encodeURIComponent(state.trip.to)}${refresh ? "&refresh=1" : ""}`;
  $("news").innerHTML = `<li class="empty-row">Reading the latest headlines…</li>`;
  const token = tripToken;
  try {
    const n = await api("GET", q);
    if (token !== tripToken) return;
    const active = n.items.filter((i) => i.active).length;
    $("news-meta").innerHTML = esc(
      `Updated ${n.fetched_at ? n.fetched_at.slice(11) : "just now"} · ${plural(n.items.length, "headline")} about your roads in the last 2 days, ` +
      `${active} recent enough to count`) + (n.errors.length ? ` · <span class="warn">${esc(n.errors[0])}</span>` : "");
    $("news").innerHTML = n.items.length
      ? n.items.map((i) => `<li class="${i.active ? "" : "old"}">
          ${statusBadge(i.status, i.status === "caution" ? i.topic || "Caution" : null)}
          <div><a href="${esc(i.link)}" target="_blank" rel="noopener noreferrer">${esc(i.title)}</a>
            <div class="meta">${esc(i.publisher)} · ${esc(ageText(i.age_h))} · on your route ${esc(rangeText(i.ranges))}${esc(i.places.length ? ` (${i.places.join(", ")})` : "")}${i.active ? "" : `<span class="old-tag">older than ${n.active_hours} h, not used</span>`}</div></div>
          <span></span></li>`).join("")
      : `<li class="empty-row">${ic("checkCircle")}No closures or warnings for these roads in the news in the last 2 days.</li>`;
  } catch (err) {
    $("news").innerHTML = `<li class="empty-row">Couldn't read the news: ${esc(err.message)}</li>`;
  }
}
$("news-refresh").addEventListener("click", () => loadNews(true));

// =============== official notices ===============
async function loadAdvisories() {
  if (!state.trip) return;
  const token = tripToken;
  const items = await api("GET", `/advisories?from=${encodeURIComponent(state.trip.from)}&to=${encodeURIComponent(state.trip.to)}`);
  if (token !== tripToken) return;
  $("advisories").innerHTML = items.length
    ? items.slice().reverse().map((a) => `<li>
        ${statusBadge(a.status)}
        <div>${esc(a.text)}<div class="meta">${a.ranges && a.ranges.length ? `On your route: ${esc(rangeText(a.ranges))}` : esc(a.warning || "Not on this trip")}${a.valid_until ? ` · until ${esc(dayTime(a.valid_until))}` : ""}</div></div>
        ${ADMIN ? `<button class="x" data-id="${esc(a.id)}" title="Remove this notice" aria-label="Remove this notice">${ic("x")}</button>` : ""}</li>`).join("")
    : `<li class="empty-row">No official notices right now. When there are, they override the forecast.</li>`;
  $("advisories").querySelectorAll(".x").forEach((b) =>
    b.addEventListener("click", async () => {
      await api("DELETE", `/advisories/${b.dataset.id}`);
      loadAdvisories();
      loadWatches();
      toast("Notice removed");
      if (state.result) check();
    })
  );
}

$("advisory-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { sessionStorage.setItem("barf.adminKey", $("admin-key").value); } catch {}
  try {
    const a = await api("POST", "/advisories", { text: $("advisory-text").value, valid_until: $("advisory-until").value || null });
    $("advisory-text").value = "";
    toast(a.warning || `Notice added: ${STATUS_TEXT[a.status] || a.status}${a.places.length ? ` · ${a.places.join(", ")}` : ""}`, a.warning ? "alert" : "checkCircle");
    loadAdvisories();
    if (!a.warning) checkAllTrips();
    if (state.result) check();
  } catch (err) {
    toast(err.message, "alert");
  }
});

// =============== traveller reports ===============
$("report-kind").querySelectorAll("button").forEach((b) =>
  b.addEventListener("click", () => {
    state.reportKind = b.dataset.kind;
    $("report-kind").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  })
);

async function loadReports() {
  const items = await api("GET", "/reports");
  const onTrip = new Set([...(state.trip?.waypoints || []).map((w) => w.name), ...(state.trip?.tunnels || []).map((t) => t.name)]);
  const mine = items.filter((r) => onTrip.has(r.place)).slice(-8).reverse();
  const ago = (iso) => ageText((Date.now() - new Date(iso)) / 36e5);
  $("reports").innerHTML = mine.length
    ? mine.map((r) => `<li><span class="badge k-report k-${esc(r.kind)}">${ic(KIND_IC[r.kind] || "msg")}${esc(r.kind)}</span>
        <div><strong>${esc(r.place)}</strong>${r.note ? `: ${esc(r.note)}` : ""}<div class="meta">${esc(ago(r.created_at))}</div></div><span></span></li>`).join("")
    : `<li class="empty-row">No reports on this route yet.</li>`;
}

$("report-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("POST", "/reports", { from: state.trip.from, to: state.trip.to, place: $("report-place").value, kind: state.reportKind, note: $("report-note").value });
    $("report-note").value = "";
    toast("Thanks! Your report is live for the next few hours.");
    loadReports();
    checkAllTrips();
  } catch (err) {
    toast(err.message, "alert");
  }
});

// =============== watched trips ===============
const agoText = (iso) => {
  const min = Math.round((Date.now() - new Date(iso)) / 6e4);
  return min < 1 ? "just now" : min < 60 ? `${min} min ago` : `${Math.round(min / 60)} h ago`;
};
const seen = {
  ids: (() => { try { return new Set(JSON.parse(localStorage.getItem("barf.seen") || "[]")); } catch { return new Set(); } })(),
  add(id) {
    this.ids.add(id);
    try { localStorage.setItem("barf.seen", JSON.stringify([...this.ids].slice(-400))); } catch { /* private mode */ }
  },
};
const freshAlerts = new Set();   // arrived during this visit: marked "New" on the card

const STRIP_WORD = { green: "clear", yellow: "caution", red: "not safe", closed: "closed" };
function roadStrip(ratings) {
  return (ratings || []).map((r) => `<i class="${esc(r)}" title="${esc(STRIP_WORD[r] || r)}"></i>`).join("");
}

function alertRow(a) {
  const link = a.link ? ` <a href="${esc(a.link)}" target="_blank" rel="noopener noreferrer">${esc(a.publisher || "Read the report")}${ic("ext")}</a>` : "";
  return `<li class="alert ${esc(a.level)}">
      <span class="alert-ic">${ic(ALERT_IC[a.kind] || "bell")}</span>
      <div><div class="alert-top"><b>${esc(a.title)}</b>${freshAlerts.has(a.id) ? `<span class="new-tag">New</span>` : ""}<time>${esc(dayTime(a.at))}</time></div>
        <p>${esc(a.body)}${link}</p></div></li>`;
}

function tripCard(w) {
  const [icon, label] = STATE_UI[w.state] || STATE_UI.clear;
  const active = w.stage === "active";
  const stale = active && w.checked_at && Date.now() - new Date(w.checked_at) > STALE_MINUTES * 6e4;
  const [first, rest] = [w.alerts.slice(0, 3), w.alerts.slice(3)];
  let check = `${ic("eye")}Checked <span class="ago" data-at="${esc(w.checked_at)}">${esc(agoText(w.checked_at))}</span>`;
  if (active) check += ` · next ${esc(hhmm(w.next_check_at))} · ${plural(w.checks, "check")} so far`;
  return `<article class="trip-card ${esc(w.state)}" data-id="${esc(w.id)}">
      <div class="trip-now">
        <div class="trip-kicker">${ic(icon)}${esc(label)}</div>
        <h3>${esc(w.headline)}</h3>
        <p class="trip-detail">${esc(w.detail)}</p>
        <div class="trip-what">${ic(w.vehicle)}<span><b>${esc(w.from)} → ${esc(w.to)}</b> · ${esc(dayTime(w.departure))} · ${esc(w.vehicle_label)} · ${Math.round(w.length_km)} km, ${esc(duration(w.drive_minutes))}${(w.avoid || []).length && w.road ? ` · <i>by ${esc(w.road)}</i>` : ""}</span></div>
        <div class="road-strip" title="Your road, ~3 km at a time">${roadStrip(w.ratings)}</div>
        ${w.improving ? `<p class="trip-note">${ic("clock")}Looking better. We'll confirm once it has held for an hour.</p>` : ""}
        ${w.error ? `<p class="trip-note warn">${ic("eyeOff")}Last check failed, trying again at ${esc(hhmm(w.next_check_at))}. ${esc(w.error)}</p>`
          : stale ? `<p class="trip-note warn">${ic("eyeOff")}Not checked for a while, so don't read silence as safe. Tap Check now.</p>` : ""}
        <div class="trip-actions">
          ${active && w.state === "move" && w.leave_at ? `<button type="button" class="trip-main" data-act="move" data-time="${esc(w.leave_at)}">Switch to ${esc(dayTime(w.leave_at))}</button>` : ""}
          ${active ? `<button type="button" data-act="open">See the road</button><button type="button" data-act="check">Check now</button>` : ""}
          <button type="button" data-act="remove">${active ? "Stop watching" : "Remove"}</button>
        </div>
      </div>
      <div class="trip-log">
        <div class="trip-log-head"><span>Messages</span><span class="checked">${check}</span></div>
        <ul class="alerts">${first.map(alertRow).join("")}</ul>
        ${rest.length ? `<details><summary>${plural(rest.length, "earlier message")}</summary><ul class="alerts">${rest.map(alertRow).join("")}</ul></details>` : ""}
      </div></article>`;
}

function renderWatches() {
  const list = state.watches, active = list.filter((w) => w.stage === "active").length;
  $("my-trips").hidden = !list.length;
  $("trips-meta").textContent = active ? `${plural(active, "trip")} · we stay quiet unless something changes` : "";
  $("plan-title").textContent = list.length ? "Watch another trip" : "Which trip should we watch?";
  const open = new Set([...$("trip-cards").querySelectorAll("details[open]")].map((d) => d.closest(".trip-card").dataset.id));
  $("trip-cards").innerHTML = list.map(tripCard).join("");
  $("trip-cards").querySelectorAll(".trip-card").forEach((card) => {
    const w = list.find((x) => x.id === card.dataset.id);
    if (open.has(w.id)) card.querySelector("details")?.setAttribute("open", "");
    card.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => tripAction(w, b)));
  });
}

async function tripAction(w, btn) {
  const act = btn.dataset.act;
  if (act === "open") return openTrip(w);
  btn.disabled = true;
  try {
    if (act === "move") {
      await api("POST", `/watches/${w.id}/move`, { departure: btn.dataset.time });
      toast(`Plan changed to ${dayTime(btn.dataset.time)}. Still watching.`);
    } else if (act === "check") {
      const before = w.alerts.length;
      const now = await api("POST", `/watches/${w.id}/check`, {});
      if (now.error) toast(now.error, "alert");
      else if (now.alerts.length === before) toast("Just checked. Nothing has changed.");
    } else if (act === "remove") {
      await api("DELETE", `/watches/${w.id}`);
      toast("Stopped watching this trip");
    }
  } catch (err) {
    toast(err.message, "alert");
  }
  loadWatches();
}

async function openTrip(w) {
  refreshPlaceSelects(w.from, w.to);
  state.vehicle = w.vehicle;
  renderVehicles();
  $("departure").value = w.departure;
  setMode("forecast");
  await loadTrip();
  check();
}

async function watchTrip() {
  const btn = $("watch-btn"), label = btn.querySelector(".cta-text"), idle = label.innerHTML;
  btn.disabled = true;
  label.innerHTML = `<span class="spinner"></span>First look at your road…`;
  showError("");
  if (state.mode === "replay") {           // a replayed past day can't be watched: plan the real trip instead
    backToLive();
    toast("Switched back to the live forecast for tomorrow 10:00. Pick your time and save again.", "info", 6000);
    btn.disabled = false; label.innerHTML = idle;
    return;
  }
  try {
    await api("POST", "/watches", { from: $("from").value, to: $("to").value, departure: $("departure").value, vehicle: state.vehicle,
      avoid: state.avoid });
    await loadWatches();
    if (state.result) renderVerdict(state.result);
    toast("Saved. We're watching your road.", "bell");
    $("my-trips").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    showError(err.message);
    $("error").scrollIntoView({ behavior: "smooth", block: "center" });
  } finally {
    btn.disabled = false;
    label.innerHTML = idle;
  }
}
$("watch-btn").addEventListener("click", watchTrip);

async function checkAllTrips() {
  await Promise.allSettled(state.watches.filter((w) => w.stage === "active").map((w) => api("POST", `/watches/${w.id}/check`, {})));
  loadWatches();
}

let lastWatches = "";
async function loadWatches() {
  try {
    const r = await api("GET", "/watches");
    state.watches = r.watches;
    $("every-chip").textContent = `Checking every ${r.every_min} min`;
    $("watch-down").hidden = true;
    announce();
    // Rebuild the cards only when something changed, so a click is never lost to a redraw.
    const now = JSON.stringify(r.watches) + [...freshAlerts].join();
    if (now !== lastWatches) {
      lastWatches = now;
      renderWatches();
    }
    document.querySelectorAll(".ago[data-at]").forEach((el) => (el.textContent = agoText(el.dataset.at)));
    if (!state.tgLink) loadTelegram();     // they may have sent /stop to the bot
  } catch (err) {
    if (!state.watches.length) return;
    $("watch-down").innerHTML = `${ic("eyeOff")}<span><b>We can't reach the server, so nobody is watching your road right now.</b> Don't read silence as safe. ${esc(err.message)}</span>`;
    $("watch-down").hidden = false;
  }
}

// =============== telling you ===============
const PAGE_TITLE = document.title;
function announce() {
  const news = state.watches.flatMap((w) => w.alerts.filter((a) => !seen.ids.has(a.id)).map((a) => ({ ...a, trip: `${w.from} → ${w.to}` })));
  news.forEach((a) => seen.add(a.id));
  const loud = news.filter((a) => !QUIET.has(a.kind)).sort((a, b) => a.at.localeCompare(b.at));
  if (!loud.length) return;
  loud.forEach((a) => {
    freshAlerts.add(a.id);
    if ("Notification" in window && Notification.permission === "granted") {
      const n = new Notification(a.title, { body: `${a.trip}: ${a.body}`, tag: a.id });
      n.onclick = () => { window.focus(); $("my-trips").scrollIntoView({ block: "start" }); n.close(); };
    }
  });
  const last = loud[loud.length - 1];
  toast(`${last.trip}: ${last.title}`, ALERT_IC[last.kind] || "bell", 9000);
  if (document.hidden) document.title = `(${freshAlerts.size}) ${PAGE_TITLE}`;
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) { document.title = PAGE_TITLE; loadWatches(); }
});

function renderNotify() {
  const can = "Notification" in window ? Notification.permission : "denied";
  const text = { granted: "Notifications on", denied: "Alerts show on this page", default: "Turn on notifications" }[can];
  $("notify-btn").innerHTML = `${ic("bell")}<span>${text}</span>`;
  $("notify-btn").disabled = can !== "default";
  $("notify-btn").title = can === "denied" ? "This browser is blocking notifications for this site. Allow them in the browser's site settings." : "";
}
$("notify-btn").addEventListener("click", async () => {
  await Notification.requestPermission();
  renderNotify();
});
renderNotify();

// =============== Telegram ===============
const TG_POLL_SECONDS = 3;

let lastTelegram = "";
async function loadTelegram() {
  try {
    state.tg = await api("GET", "/telegram");
  } catch {
    state.tg = { enabled: false };
  }
  if (state.tg.linked && state.tgLink) {
    stopLinking();
    toast(`Telegram connected. Messages will go to ${state.tg.linked.name}.`, "send", 6000);
  }
  const now = JSON.stringify([state.tg, state.watches.length > 0, !!state.tgLink]);
  if (now !== lastTelegram) {      // same as above: don't redraw buttons under someone's finger
    lastTelegram = now;
    renderTelegram();
  }
}

function stopLinking() {
  clearInterval(state.tgLink?.timer);
  state.tgLink = null;
}

function loadQrLibrary() {
  if (window.qrcode) return Promise.resolve();
  return new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = "https://unpkg.com/qrcode-generator@1.4.4/qrcode.js";
    s.onload = ok;
    s.onerror = fail;
    document.head.appendChild(s);
  });
}

async function drawQr(url) {
  try {
    await loadQrLibrary();
    const qr = window.qrcode(0, "M");
    qr.addData(url);
    qr.make();
    const box = $("tg-qr");
    if (box) box.innerHTML = qr.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
  } catch {
    $("tg-qr")?.remove();     // no QR code: the link still works
  }
}

function renderTelegram() {
  const tg = state.tg, box = $("tg-box");
  $("demo-tg-wrap").hidden = !tg.linked;
  box.hidden = !state.watches.length;
  if (!tg.enabled) {
    box.className = "tg-box off";
    box.innerHTML = `${ic("phone")}<span>Want these messages on your phone? Telegram isn't set up on this server yet: add a bot token (README, section Telegram).</span>`;
    return;
  }
  if (tg.error && !tg.linked) {
    box.className = "tg-box warn";
    box.innerHTML = `${ic("alert")}<span>${esc(tg.error)}</span>`;
    return;
  }
  if (tg.linked) {
    box.className = "tg-box on";
    box.innerHTML = `<span class="tg-ic">${ic("send")}</span><span><b>Telegram connected.</b> Messages go to ${esc(tg.linked.name)}'s chat with @${esc(tg.bot)}.</span>
      <span class="tg-actions"><button type="button" class="ghost small" id="tg-test">Send a test</button><button type="button" class="ghost small" id="tg-off">Disconnect</button></span>`;
    $("tg-test").addEventListener("click", async (e) => {
      const btn = e.currentTarget;     // gone from the event once we've awaited
      btn.disabled = true;
      try { await api("POST", "/telegram/test", {}); toast("Test sent. Check Telegram.", "send"); }
      catch (err) { toast(err.message, "alert"); }
      btn.disabled = false;
    });
    $("tg-off").addEventListener("click", async () => {
      await api("DELETE", "/telegram").catch((err) => toast(err.message, "alert"));
      toast("Telegram disconnected");
      loadTelegram();
    });
    return;
  }
  if (state.tgLink) {
    const l = state.tgLink;
    box.className = "tg-box linking";
    box.innerHTML = `<div class="tg-qr" id="tg-qr" aria-label="QR code to open the bot on your phone"></div>
      <div class="tg-steps"><b>Connect Telegram</b>
        <ol><li>Scan the code with your phone's camera, or <a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">open @${esc(tg.bot)}</a>.</li>
          <li>Press <b>Start</b> in Telegram.</li></ol>
        <p class="tg-wait"><span class="spinner dark"></span>Waiting for you to press Start… This link works until ${esc(hhmm(l.expires))}.</p>
        <button type="button" class="ghost small" id="tg-cancel">Cancel</button></div>`;
    drawQr(l.url);
    $("tg-cancel").addEventListener("click", () => { stopLinking(); lastTelegram = ""; loadTelegram(); });
    return;
  }
  box.className = "tg-box";
  box.innerHTML = `<span class="tg-ic">${ic("send")}</span><span><b>Get these messages on your phone.</b> We'll send them to Telegram as well, even when this page is closed.</span>
    <span class="tg-actions"><button type="button" class="btn" id="tg-connect">${ic("send")}Connect Telegram</button></span>`;
  $("tg-connect").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const link = await api("POST", "/telegram/link", {});
      state.tgLink = { ...link, timer: setInterval(() => {
        if (new Date(state.tgLink.expires) < new Date()) { stopLinking(); loadTelegram(); return; }
        loadTelegram();
      }, TG_POLL_SECONDS * 1000) };
      renderTelegram();
    } catch (err) {
      toast(err.message, "alert");
      btn.disabled = false;
    }
  });
}

// =============== storm demo ===============
const demo = { data: null, timer: null, i: 0 };

function demoFrame(i) {
  const { frames } = demo.data, f = frames[i];
  const answer = f.trip, [icon] = STATE_UI[answer.state];
  $("demo-time").textContent = $("phone-time").textContent = hhmm(f.time);
  const h = Number(f.time.slice(11, 13)), eve = f.time.slice(0, 10) !== demo.data.planned.slice(0, 10);
  $("demo-day").textContent = eve ? (h < 21 ? "The evening before" : "You're asleep") : h < 6 ? "You're asleep" : "The day of your trip";
  $("demo-bar").style.width = `${(i / (frames.length - 1)) * 100}%`;
  $("demo-answer").className = `demo-answer ${answer.state}`;
  $("demo-answer").innerHTML = `${ic(icon)}<span>${esc(answer.headline)}</span>`;
  $("demo-strip").innerHTML = roadStrip(answer.ratings);
  if (f.event) {
    $("demo-events").insertAdjacentHTML("afterbegin",
      `<li>${ic(f.event.kind === "news" ? "news" : "cloud")}<time>${hhmm(f.time)}</time><span>${esc(f.event.text)}</span></li>`);
  }
  if (f.alert) {
    if (demo.playing && $("demo-tg").checked && state.tg.linked) {
      const n = frames.slice(0, i).filter((x) => x.alert).length;
      api("POST", "/telegram/demo", { n }).catch((err) => toast(err.message, "alert"));
    }
    $("phone-alerts").querySelector(".phone-quiet")?.remove();
    $("phone-alerts").insertAdjacentHTML("afterbegin",
      `<div class="push ${esc(f.alert.level)}"><div class="push-top"><span class="push-ic">${ic(ALERT_IC[f.alert.kind] || "bell")}</span>Barf-o-Meter<time>${hhmm(f.time)}</time></div>
        <b>${esc(f.alert.title)}</b><p>${esc(f.alert.body)}</p></div>`);
  }
  const sent = frames.slice(0, i + 1).filter((x) => x.alert).length;
  $("demo-count").textContent = `${plural(i + 1, "check")} · ${plural(sent, "message")}`;
}

function demoReset() {
  clearTimeout(demo.timer);
  demo.i = 0;
  $("demo-events").innerHTML = "";
  $("phone-alerts").innerHTML = `<p class="phone-quiet">No messages. Your plan works.</p>`;
  demoFrame(0);
}

function demoStep() {
  const f = demo.data.frames[demo.i];
  if (demo.i >= demo.data.frames.length - 1) {
    $("demo-play").innerHTML = `${ic("refresh")}<span>Play it again</span>`;
    $("demo-count").innerHTML = `<b>${demo.data.checks} checks, ${demo.data.alerts} messages.</b> You never had to open the app.`;
    demo.timer = null;
    demo.playing = false;
    return;
  }
  demo.timer = setTimeout(() => { demoFrame(++demo.i); demoStep(); }, f.alert ? 4200 : f.event ? 2400 : 1300);
}

async function loadDemo() {
  demo.data = await api("GET", "/demo");
  demoReset();
}
$("demo-play").addEventListener("click", async () => {
  try {
    if (demo.timer) {          // playing: jump to the end
      clearTimeout(demo.timer);
      demo.playing = false;    // and don't send the skipped messages to Telegram
      while (demo.i < demo.data.frames.length - 1) demoFrame(++demo.i);
      return demoStep();
    }
    if (!demo.data) await loadDemo();
    demoReset();
    demo.playing = true;
    $("demo-play").innerHTML = `${ic("arrow")}<span>Skip to the end</span>`;
    demoStep();
  } catch (err) {
    toast(err.message, "alert");
  }
});

// =============== start ===============
function defaultDeparture() {
  const start = new Date(Date.now() + 864e5);
  start.setHours(10, 0, 0, 0);
  return localIso(start);
}

(async function init() {
  $("departure").value = defaultDeparture();
  if (ADMIN) { $("add-notice").hidden = false; $("admin-key").value = adminKey(); }
  const lastWeek = new Date(Date.now() - 7 * 864e5);
  $("replay-date").value = localIso(lastWeek).slice(0, 10);
  setMode("forecast");
  loadDemo().catch(() => {});
  try {
    const [p, v] = await Promise.all([api("GET", "/places"), api("GET", "/vehicles")]);
    state.places = p.places;
    state.vehicles = v.vehicles;
    state.vehicle = v.default;
    const regions = new Set(p.places.map((x) => x.region)).size;
    $("road-count").innerHTML = `${ic("route")}${p.places.length} towns · ${regions} regions`;
    const to = refreshPlaceSelects(p.default.from, p.default.to);
    $("to").value = to;
    renderVehicles();
    loadWatches();
    loadTelegram();
    // Only while the page is in front and there's a saved trip to watch: a background tab costs nothing.
    setInterval(() => { if (!document.hidden && state.watches && state.watches.length) loadWatches(); }, POLL_SECONDS * 1000);
    await loadTrip();
  } catch (err) {
    showError(`Could not reach the API at "${API}": ${err.message}`);
  }
})();
