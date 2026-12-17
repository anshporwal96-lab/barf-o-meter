const API = window.BARF_API || "/api";
const COLORS = { green: "#2e7d32", yellow: "#e0a800", red: "#c62828", closed: "#212121" };
const ICONS = { go: "🟢", wait: "⏳", no_go: "⛔" };
const STATUS_TEXT = { closed: "Closed", "4x4_only": "4×4 only", caution: "Caution" };

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(method, path, body) {
  const res = await fetch(API + path, {
    method,
    headers: body ? { "content-type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = res.status === 204 ? null : await res.json();
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return data;
}

// ---------- map ----------
const map = L.map("map").setView([32.4, 77.1], 10); // a view must exist before lines are added
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 17,
  attribution: "&copy; OpenStreetMap contributors",
}).addTo(map);
let stretchLayer = L.layerGroup().addTo(map);
let route = null;

function drawStretches(stretches) {
  stretchLayer.clearLayers();
  stretches.forEach((s) => {
    const color = COLORS[s.rating] || "#607d8b";
    const line = L.polyline(s.coords, { color, weight: s.rating ? 8 : 5, opacity: 0.9, dashArray: s.tunnel ? "6 8" : null });
    const hz = (s.hazards || []).filter((h) => h.level !== "green").map((h) => `<li>${esc(h.message)}</li>`).join("");
    line.bindPopup(
      `<strong>${esc(s.name)}</strong><br>` +
        (s.eta ? `You reach it ~${esc(s.eta.slice(11))} · ` : "") +
        `${Math.round(s.elev)} m` + (s.temperature != null ? ` · ${s.temperature} °C` : "") +
        (hz ? `<ul>${hz}</ul>` : s.rating ? "<br>No hazards found." : "")
    );
    line.addTo(stretchLayer);
    s._line = line;
  });
}

function drawPlaces(waypoints) {
  waypoints.forEach((w) =>
    L.circleMarker([w.lat, w.lon], { radius: 5, color: "#0d2b45", fillColor: "#fff", fillOpacity: 1 })
      .bindTooltip(w.name, { permanent: false })
      .addTo(map)
  );
}

// ---------- trip check ----------
function localIso(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

$("data-mode").addEventListener("change", (e) => {
  $("replay-wrap").hidden = e.target.value !== "replay";
});

$("trip-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("check-btn");
  btn.disabled = true;
  btn.textContent = "Checking every stretch…";
  $("error").hidden = true;
  try {
    const body = {
      departure: $("departure").value,
      vehicle: $("vehicle").value,
      data: $("data-mode").value,
    };
    if (body.data === "replay") body.replay_date = $("replay-date").value;
    const r = await api("POST", "/assess", body);
    showVerdict(r);
  } catch (err) {
    $("error").textContent = err.message;
    $("error").hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Check my route";
  }
});

function showVerdict(r) {
  $("verdict").hidden = false;
  $("verdict-card").className = r.status;
  $("verdict-icon").textContent = ICONS[r.status] || "";
  $("verdict-headline").textContent = r.headline;
  $("verdict-source").textContent = `Data: ${r.data_source}`;
  $("verdict-reasons").innerHTML = r.reasons.map((x) => `<li>${esc(x)}</li>`).join("");

  drawStretches(r.stretches);
  $("stretches-panel").hidden = false;
  $("stretches").innerHTML = "";
  r.stretches.forEach((s) => {
    const li = document.createElement("li");
    li.className = s.rating;
    const hz = s.hazards.filter((h) => h.level !== "green");
    li.innerHTML =
      `<strong>${esc(s.name)}</strong> <span class="meta">~${esc(s.eta.slice(11))} · ${Math.round(s.elev)} m` +
      (s.temperature != null ? ` · ${s.temperature} °C` : "") + `</span>` +
      (hz.length ? `<ul>${hz.map((h) => `<li>${esc(h.message)}</li>`).join("")}</ul>` : "");
    li.addEventListener("click", () => {
      map.fitBounds(s._line.getBounds(), { maxZoom: 13 });
      s._line.openPopup();
    });
    $("stretches").appendChild(li);
  });
}

// ---------- advisories ----------
async function loadAdvisories() {
  const items = await api("GET", "/advisories");
  $("advisories").innerHTML = items
    .map(
      (a) =>
        `<li><span><span class="badge s-${esc(a.status)}">${esc(STATUS_TEXT[a.status] || a.status)}</span>` +
        `${esc(a.text)}` +
        (a.from_km != null ? ` <em>(km ${a.from_km}–${a.to_km})</em>` : ` <em>(${esc(a.warning || "not on route")})</em>`) +
        `</span><button data-id="${esc(a.id)}" title="Remove">✕</button></li>`
    )
    .join("");
  $("advisories").querySelectorAll("button").forEach((b) =>
    b.addEventListener("click", async () => {
      await api("DELETE", `/advisories/${b.dataset.id}`);
      loadAdvisories();
    })
  );
}

$("advisory-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("POST", "/advisories", { text: $("advisory-text").value, valid_until: $("advisory-until").value || null });
    $("advisory-text").value = "";
    loadAdvisories();
  } catch (err) {
    alert(err.message);
  }
});

// ---------- reports ----------
async function loadReports() {
  const items = await api("GET", "/reports");
  $("reports").innerHTML = items
    .slice(-10)
    .reverse()
    .map((r) => `<li><span><strong>${esc(r.place)}</strong>: ${esc(r.kind)} ${esc(r.note)}</span><span>${esc(r.created_at.slice(11, 16))}</span></li>`)
    .join("");
}

$("report-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("POST", "/reports", { place: $("report-place").value, kind: $("report-kind").value, note: $("report-note").value });
    $("report-note").value = "";
    loadReports();
  } catch (err) {
    alert(err.message);
  }
});

// ---------- start ----------
(async function init() {
  const now = new Date();
  now.setMinutes(0, 0, 0);
  $("departure").value = localIso(now);
  try {
    route = await api("GET", "/route");
    $("route-name").textContent = route.name;
    $("route-note").textContent = route.note;
    $("report-place").innerHTML = route.waypoints.map((w) => `<option>${esc(w.name)}</option>`).join("");
    drawPlaces(route.waypoints);
    drawStretches(route.stretches);
    map.fitBounds(L.latLngBounds(route.stretches.flatMap((s) => s.coords)), { padding: [30, 30] });
    loadAdvisories();
    loadReports();
  } catch (err) {
    $("error").textContent = `Could not reach the API at "${API}": ${err.message}`;
    $("error").hidden = false;
  }
})();
