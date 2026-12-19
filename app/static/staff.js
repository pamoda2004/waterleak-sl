// =====================================================================================
// Staff page (staff.html) for officers, repair crews and admins.
// What you can see and do depends on your role (FR-20).
//
//  1. Small helpers          5. Incident detail page (actions)
//  2. Talking to the server  6. Statistics + heatmap
//  3. Login and tabs         7. Admin page
//  4. Fix First queue + map  8. My account (change password)
// =====================================================================================


// ---------------------------------------------------------------- 1. Small helpers

// Short way to get an element by its id
function $(id) {
  return document.getElementById(id);
}

// esc() makes any text safe before it is put into the page.
// Without it, a citizen could type <script> into a report and it would run on the officer's screen (XSS).
function esc(text) {
  if (text === null || text === undefined) return "";
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// One of the line icons from icons.svg
function icon(name, cssClass = "icon") {
  return `<svg class="${cssClass}" aria-hidden="true"><use href="icons.svg#${name}"/></svg>`;
}

// Coloured label for a status, e.g. "In Progress" -> class "s-in-progress"
function statusChip(status) {
  const cssName = "s-" + String(status).toLowerCase().replace(/\s+/g, "-");
  return `<span class="status ${cssName}">${esc(status)}</span>`;
}

// Coloured label for a priority band, e.g. "High · 72"
function bandChip(band, score) {
  let text = esc(band);
  if (score !== null && score !== undefined) text += " · " + esc(score);
  return `<span class="band ${esc(band)}">${text}</span>`;
}

// "2026-12-14T08:16:11" -> "2026-12-14 08:16:11"
function niceTime(isoTime) {
  return esc(String(isoTime).replace("T", " "));
}

function isClosed(status) {
  return status === "Resolved" || status === "Rejected";
}

// Map marker colours for each band
const BAND_COLOURS = {Critical: "#d62828", High: "#f77f00", Medium: "#e9b949", Low: "#6a994e"};

// The logged-in user is kept in the browser so a page refresh does not log you out
let user = JSON.parse(localStorage.getItem("wl_user") || "null");
let crews = [];       // list of repair crews for the "Assign crew" dropdown
let incidents = [];   // incidents shown in the queue


// ---------------------------------------------------------------- 2. Talking to the server

// Call one of our /api routes. The login token is sent in the "token" header.
async function api(path, method = "GET", body = null, isFileUpload = false) {
  const options = {method: method, headers: {token: user ? user.token : ""}};
  if (body && isFileUpload) {
    options.body = body;                          // FormData with a photo
  } else if (body) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }

  const response = await fetch("/api" + path, options);
  if (response.status === 401 && path !== "/login") {   // session expired
    logout();
    throw new Error("Please log in");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Error");
  return data;
}

// Photos need the token in the address, because an <img> tag cannot send headers
function photoUrl(fileName) {
  return `/api/photo/${encodeURIComponent(fileName)}?token=${encodeURIComponent(user.token)}`;
}


// ---------------------------------------------------------------- 3. Login and tabs

$("loginBtn").onclick = async function () {
  try {
    user = await api("/login", "POST", {username: $("u").value, password: $("p").value});
    localStorage.setItem("wl_user", JSON.stringify(user));
    start();
  } catch (error) {
    $("err").textContent = error.message;
  }
};

// Pressing Enter in the password box = clicking "Sign in"
$("p").onkeydown = function (event) {
  if (event.key === "Enter") $("loginBtn").click();
};

async function logout() {
  try {
    await fetch("/api/logout", {method: "POST", headers: {token: user ? user.token : ""}});
  } catch (error) { /* server not reachable - log out anyway */ }
  localStorage.removeItem("wl_user");
  location.reload();
}

// Tabs: show one section, hide the others
function openTab(tabId) {
  for (const tabButton of document.querySelectorAll(".tabs button")) {
    tabButton.classList.toggle("active", tabButton.dataset.tab === tabId);
  }
  for (const section of document.querySelectorAll(".tab")) {
    section.hidden = section.id !== tabId;
  }
  if (tabId === "queueTab") setTimeout(() => map.invalidateSize(), 50);
  if (tabId === "statsTab") loadStats();
  if (tabId === "adminTab") loadAdmin();
}

for (const tabButton of document.querySelectorAll(".tabs button")) {
  tabButton.onclick = () => openTab(tabButton.dataset.tab);
}

// Runs after login (or on page load if already logged in)
async function start() {
  if (!user) return;
  $("loginBox").hidden = true;
  $("app").hidden = false;

  // Name, role and "Log out" in the top bar
  $("who").innerHTML = `
    <span class="avatar">${esc(user.name[0] || "?")}</span>
    <span class="who-text">${esc(user.name)}<small>${esc(user.role)}</small></span>
    <button class="btn btn-sm btn-ghost-light" id="logoutLink">${icon("logout")}Log out</button>`;
  $("logoutLink").onclick = logout;

  // Warn users who still sign in with a demo password like "officer123"
  $("demoWarning").hidden = !user.uses_demo_password;
  $("goChangePw").onclick = () => openTab("accountTab");

  // Hide tabs this role may not use (data-roles="officer admin" in staff.html)
  for (const tabButton of document.querySelectorAll("[data-roles]")) {
    const allowedRoles = tabButton.dataset.roles.split(" ");
    tabButton.hidden = !allowedRoles.includes(user.role);
  }

  // Fill the district filter
  const districts = await (await fetch("/api/districts")).json();
  for (const district of districts) {
    $("fDistrict").innerHTML += `<option>${esc(district)}</option>`;
  }

  if (user.role !== "crew") crews = await api("/crews");

  map.invalidateSize();   // the map was created while the page was hidden
  await loadQueue();
  zoomMapToOpenLeaks();
}


// ---------------------------------------------------------------- 4. Fix First queue + map

const map = L.map("bigmap").setView([6.9271, 79.8612], 12);   // Colombo
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {attribution: "© OpenStreetMap"}).addTo(map);
const markerLayer = L.layerGroup().addTo(map);

function zoomMapToOpenLeaks() {
  const points = [];
  for (const incident of incidents) {
    if (!isClosed(incident.status)) points.push([incident.lat, incident.lon]);
  }
  if (points.length) map.fitBounds(points, {padding: [30, 30], maxZoom: 16});
}

// Re-load the queue whenever a filter changes
for (const filterId of ["fStatus", "fBand", "fDistrict", "fType", "fFrom", "fTo"]) {
  $(filterId).onchange = loadQueue;
}

async function loadQueue() {
  const filters = new URLSearchParams({
    status: $("fStatus").value, band: $("fBand").value, district: $("fDistrict").value,
    leak_type: $("fType").value, date_from: $("fFrom").value, date_to: $("fTo").value,
  });
  incidents = await api("/incidents?" + filters);

  $("queueCount").textContent = incidents.length + (incidents.length === 1 ? " incident" : " incidents");

  // Map markers
  markerLayer.clearLayers();
  for (const incident of incidents) addMarker(incident);

  // Table rows
  let rowsHtml = "";
  incidents.forEach((incident, index) => { rowsHtml += queueRow(incident, index + 1); });
  if (!incidents.length) rowsHtml = `<tr><td colspan="6" class="empty">No incidents match these filters.</td></tr>`;

  $("tbl").innerHTML = `
    <thead><tr><th>#</th><th>Priority</th><th>Leak</th><th>Why (reasons)</th><th>Status</th><th></th></tr></thead>
    <tbody>${rowsHtml}</tbody>`;

  // Clicking a row or its "Open" button opens the incident
  for (const element of document.querySelectorAll("[data-open]")) {
    element.onclick = function (event) {
      event.stopPropagation();
      showDetail(Number(element.dataset.open));
    };
  }
}

function addMarker(incident) {
  const marker = L.circleMarker([incident.lat, incident.lon], {
    color: "#fff", weight: 2, radius: 9, fillOpacity: 0.95,
    fillColor: BAND_COLOURS[incident.band] || "#555",
  });
  marker.bindPopup(`${esc(incident.tracking_id)}: ${esc(incident.leak_type)} (${esc(incident.band)})`);
  marker.on("click", () => showDetail(incident.id));
  marker.addTo(markerLayer);
}

function queueRow(incident, number) {
  const mlLine = incident.ml_band ? `<div class="sub">ML suggests ${esc(incident.ml_band)}</div>` : "";
  const reviewLine = incident.needs_review ? `<div class="flag">${icon("alert")}Needs review</div>` : "";
  const crewLine = incident.crew ? `<div class="sub">${esc(incident.crew)} · ${esc(incident.work_order_status)}</div>` : "";
  const rowClass = isClosed(incident.status) ? "row-closed" : "";

  return `
    <tr data-open="${incident.id}" class="${rowClass}">
      <td class="num">${number}</td>
      <td>${bandChip(incident.band, incident.score)}${mlLine}${reviewLine}</td>
      <td><div class="mono">${esc(incident.tracking_id)}</div>
          <div class="cap">${esc(incident.leak_type)}</div>
          <div class="sub">${esc(incident.district)}${incident.ds_division ? " · " + esc(incident.ds_division) : ""}</div></td>
      <td class="reasons">${esc(incident.reasons)}</td>
      <td>${statusChip(incident.status)}${crewLine}</td>
      <td class="right"><button class="btn btn-sm btn-secondary" data-open="${incident.id}">Open</button></td>
    </tr>`;
}


// ---------------------------------------------------------------- 5. Incident detail page

async function showDetail(incidentId, scrollToIt = true) {
  const incident = await api("/incidents/" + incidentId);
  const canManage = user.role !== "crew";   // officers and admins
  const closed = isClosed(incident.status);

  $("detail").hidden = false;
  $("detail").innerHTML = `
    ${detailHeader(incident)}
    <div class="detail-grid">
      <div class="detail-main">
        ${detailFacts(incident, canManage)}
        ${afterRepairPhoto(incident)}
        <h4>Reports <span class="count">${incident.reports.length}</span></h4>
        ${reportList(incident.reports, canManage)}
        <h4>Notes</h4>
        <pre class="notes">${esc(incident.notes) || "No notes yet."}</pre>
        <div class="input-group">
          <input id="noteText" placeholder="Add a note for the team">
          <button class="btn btn-secondary" id="noteBtn">Add note</button>
        </div>
      </div>
      <aside class="detail-side">
        <h4>Work orders</h4>
        ${workOrderList(incident.work_orders)}
        ${closed ? `<p class="sub">This incident is closed.</p>` : actionPanels(incident, canManage)}
        <p id="detailMsg" class="msg"></p>
      </aside>
    </div>`;

  if (scrollToIt) $("detail").scrollIntoView({behavior: "smooth"});
  connectDetailButtons(incident, canManage, closed);
}

function detailHeader(incident) {
  let html = `
    <div class="detail-head">
      <div><div class="eyebrow">Incident</div><h2 class="mono">${esc(incident.tracking_id)}</h2></div>
      <div class="chips">${bandChip(incident.band, incident.score)} ${statusChip(incident.status)}</div>
      <button class="btn btn-ghost btn-sm" id="closeDetail" aria-label="Close">${icon("x")}</button>
    </div>`;
  if (incident.needs_review) {
    html += `<div class="callout warn">${icon("alert")}Needs manual review: ${esc(incident.review_reason)}</div>`;
  }
  return html;
}

function detailFacts(incident, canManage) {
  const place = incident.address || `${incident.lat.toFixed(5)}, ${incident.lon.toFixed(5)}`;
  const accuracy = incident.accuracy_m ? ` (±${Math.round(incident.accuracy_m)} m)` : "";
  const navigateLink = `https://www.google.com/maps/dir/?api=1&destination=${incident.lat},${incident.lon}`;
  const recheckButton = canManage
    ? `<button class="btn btn-sm btn-ghost" id="mapBtn">${icon("refresh")}Re-check map data</button>` : "";
  const repairCheck = incident.verification
    ? `<dt>Repair check</dt><dd>${esc(incident.verification)}</dd>` : "";

  return `
    <dl class="facts">
      <dt>Summary</dt><dd>${esc(incident.summary)}</dd>
      <dt>Why this priority</dt><dd>${esc(incident.reasons)}</dd>
      <dt>ML suggestion</dt><dd>${esc(incident.ml_band)} <span class="sub">(advisory)</span></dd>
      <dt>Location</dt>
      <dd>${esc(place)}
        <div class="sub">${esc(incident.district)} ${esc(incident.ds_division)} · source: ${esc(incident.location_source)}${accuracy}
          · road/school data: ${esc(incident.context_source)}</div>
        <div class="inline-actions">
          <a class="btn btn-sm btn-secondary" target="_blank" href="${navigateLink}">${icon("navigate")}Navigate</a>
          ${recheckButton}
        </div>
      </dd>
      ${repairCheck}
    </dl>`;
}

function afterRepairPhoto(incident) {
  if (!incident.after_photo) return "";
  return `<h4>After-repair photo</h4><img class="after" src="${photoUrl(incident.after_photo)}" alt="after repair">`;
}

function reportList(reports, canManage) {
  let html = "";
  for (const report of reports) {
    html += `
      <div class="report">
        <a href="${photoUrl(report.photo)}" target="_blank"><img src="${photoUrl(report.photo)}" alt="leak photo"></a>
        <div>
          <div class="sub">${niceTime(report.created_at)} · ${esc(report.language)}</div>
          <div>${esc(report.description) || "<i class='sub'>No description</i>"}</div>
          ${canManage && report.contact ? `<div class="sub">Contact: ${esc(report.contact)}</div>` : ""}
          ${aiLine(report.ai_result)}
        </div>
      </div>`;
  }
  return html;
}

// What the AI said about one photo, e.g. "AI: gemini · leak · burst pipe · severity 85 · 90% sure"
function aiLine(savedAiResult) {
  if (!savedAiResult || savedAiResult === "null") {
    return `<div class="ai-line">AI: not available</div>`;
  }
  const ai = JSON.parse(savedAiResult);
  const verdict = ai.is_leak ? "leak" : "not a leak";
  const cssClass = ai.is_leak ? "ai-yes" : "ai-no";
  const percent = Math.round(ai.confidence * 100);
  return `<div class="ai-line ${cssClass}">AI: ${esc(ai.source)} · ${verdict} · ${esc(ai.type)} · ` +
         `severity ${esc(ai.severity)} · ${percent}% sure</div>`;
}

function workOrderList(workOrders) {
  if (!workOrders.length) return `<ul class="timeline"><li class="sub">None yet</li></ul>`;
  let html = `<ul class="timeline">`;
  for (const order of workOrders) {
    html += `<li><b>${esc(order.crew_name)}</b> · ${esc(order.status)}
               <div class="sub">by ${esc(order.assigned_by)}, ${niceTime(order.created_at)}</div></li>`;
  }
  return html + `</ul>`;
}

// The boxes on the right: review, repair status, assign crew, override priority
function actionPanels(incident, canManage) {
  let html = "";

  if (canManage && incident.needs_review) {
    html += `
      <div class="panel"><h5>Review report</h5>
        <div class="btn-row">
          <button class="btn btn-sm btn-success" id="validBtn">${icon("check")}Real leak</button>
          <button class="btn btn-sm btn-danger" id="rejectBtn">${icon("x")}Not a leak</button>
        </div>
      </div>`;
  }

  html += `
    <div class="panel"><h5>Repair status</h5>
      <button class="btn btn-sm btn-secondary btn-block" id="progBtn">Mark In Progress</button>
      <label class="field"><span>After-repair photo</span>
        <input type="file" id="afterPhoto" accept="image/*" capture="environment"></label>
      <button class="btn btn-sm btn-primary btn-block" id="resolveBtn">Mark Resolved</button>
    </div>`;

  if (canManage) {
    let crewOptions = "";
    for (const crew of crews) crewOptions += `<option value="${crew.id}">${esc(crew.name)}</option>`;
    html += `
      <div class="panel"><h5>Assign crew</h5>
        <select id="crewSel"><option value="">Choose a crew…</option>${crewOptions}</select>
      </div>
      <div class="panel"><h5>Override priority</h5>
        <select id="ovBand"><option value="">New band…</option>
          <option>Critical</option><option>High</option><option>Medium</option><option>Low</option></select>
        <input id="ovReason" placeholder="Reason (required)">
        <button class="btn btn-sm btn-secondary btn-block" id="ovBtn">Save override</button>
      </div>`;
  }
  return html;
}

// Give every button on the detail page its job
function connectDetailButtons(incident, canManage, closed) {
  const id = incident.id;

  // Run an action, then reload the queue and this page. Errors are shown in red.
  async function doAction(action) {
    try {
      await action();
      await loadQueue();
      await showDetail(id, false);
    } catch (error) {
      $("detailMsg").textContent = error.message;
    }
  }

  $("closeDetail").onclick = () => { $("detail").hidden = true; };
  $("noteBtn").onclick = () => doAction(() => api(`/incidents/${id}/note`, "POST", {text: $("noteText").value}));

  if (canManage) {
    $("mapBtn").onclick = async function () {
      await api(`/incidents/${id}/refresh-location`, "POST");
      $("detailMsg").textContent = "Checking OpenStreetMap… open this leak again in about a minute.";
    };
  }

  if (closed) return;   // closed incidents have no action buttons

  $("progBtn").onclick = () => doAction(() => api(`/incidents/${id}/status`, "POST", {status: "In Progress"}));

  $("resolveBtn").onclick = () => doAction(async () => {
    const photoFile = $("afterPhoto").files[0];
    if (!photoFile) throw new Error("Please add an after-repair photo first.");
    $("detailMsg").textContent = "Checking the photo…";
    const form = new FormData();
    form.append("after_photo", photoFile);
    await addRepairLocation(form, photoFile);   // used to check the photo was taken at the leak
    return api(`/incidents/${id}/resolve`, "POST", form, true);
  });

  if (!canManage) return;   // the rest is for officers and admins only

  $("crewSel").onchange = function () {
    const crewId = Number($("crewSel").value);
    if (crewId) doAction(() => api(`/incidents/${id}/assign`, "POST", {crew_id: crewId}));
  };

  $("ovBtn").onclick = () => doAction(() =>
    api(`/incidents/${id}/override`, "POST", {band: $("ovBand").value, reason: $("ovReason").value}));

  if (incident.needs_review) {
    $("validBtn").onclick = () => doAction(() => api(`/incidents/${id}/review`, "POST", {valid: true}));
    $("rejectBtn").onclick = () => doAction(() =>
      api(`/incidents/${id}/review`, "POST", {valid: false, reason: "not a leak"}));
  }
}


// Where was the after-repair photo taken? The server compares this with the leak's place.
//  1. GPS saved inside the photo (best)    2. the crew's phone location (only for crews on site)
async function addRepairLocation(form, photoFile) {
  try {
    const photoGps = await exifr.gps(photoFile);
    if (photoGps && photoGps.latitude) {
      form.append("photo_lat", photoGps.latitude);
      form.append("photo_lon", photoGps.longitude);
      return;
    }
  } catch (error) { /* no GPS in the photo - that is fine */ }

  if (user.role !== "crew" || !navigator.geolocation) return;
  const phone = await new Promise(resolve => {
    navigator.geolocation.getCurrentPosition(
      position => resolve(position.coords),
      () => resolve(null),                          // the crew said no, or there is no GPS
      {enableHighAccuracy: true, timeout: 8000});
  });
  if (phone) {
    form.append("phone_lat", phone.latitude);
    form.append("phone_lon", phone.longitude);
  }
}


// ---------------------------------------------------------------- 6. Statistics + heatmap

let heatMap = null;        // created the first time the tab is opened
let heatLayer = null;
let hotspotLayer = null;

async function loadStats() {
  const stats = await api("/stats");

  // Big number cards
  const cards = [
    [stats.total, "Incidents"],
    [stats.by_status["Pending"] || 0, "Pending"],
    [stats.by_status["In Progress"] || 0, "In progress"],
    [stats.by_status["Resolved"] || 0, "Resolved"],
    [stats.avg_resolution_hours ?? "–", "Avg hours to resolve"],
  ];
  let cardsHtml = "";
  for (const [value, label] of cards) {
    cardsHtml += `<div class="stat"><div class="stat-value">${esc(value)}</div><div class="stat-label">${label}</div></div>`;
  }
  $("statCards").innerHTML = cardsHtml;

  // Bar charts
  $("statBars").innerHTML = barChart("By status", stats.by_status) + barChart("By type", stats.by_type) +
                            barChart("By priority", stats.by_band) + barChart("By district", stats.by_district);

  drawHeatmap(stats);
  $("hotspots").innerHTML = hotspotText(stats.hotspots);
  $("audit").innerHTML = auditTable(stats.audit);
}

function barChart(title, counts) {
  const biggest = Math.max(1, ...Object.values(counts));
  let html = `<div class="card"><h4>${esc(title)}</h4>`;
  for (const [name, count] of Object.entries(counts)) {
    const widthPercent = (count / biggest) * 100;
    html += `
      <div class="bar">
        <span class="bar-label">${esc(name)}</span>
        <span class="bar-track"><span class="bar-fill" style="width:${widthPercent}%"></span></span>
        <span class="bar-value">${count}</span>
      </div>`;
  }
  return html + "</div>";
}

function drawHeatmap(stats) {
  if (!heatMap) {
    heatMap = L.map("heatmap").setView([6.9271, 79.8612], 11);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {attribution: "© OpenStreetMap"}).addTo(heatMap);
  }
  setTimeout(() => heatMap.invalidateSize(), 50);

  // Remove the old layers before drawing new ones
  if (heatLayer) heatMap.removeLayer(heatLayer);
  if (hotspotLayer) heatMap.removeLayer(hotspotLayer);

  // Heat points: [lat, lon, strength]. More reports = stronger colour.
  const heatPoints = [];
  const allPoints = [];
  for (const point of stats.heat_points) {
    heatPoints.push([point.lat, point.lon, Math.min(1, 0.5 + point.weight / 4)]);
    allPoints.push([point.lat, point.lon]);
  }
  heatLayer = L.heatLayer(heatPoints, {
    radius: 30, blur: 22, minOpacity: 0.35,
    gradient: {0.3: "#5bc0eb", 0.6: "#f4b400", 0.9: "#e8710a", 1: "#c62828"},
  }).addTo(heatMap);
  if (allPoints.length) heatMap.fitBounds(allPoints, {padding: [40, 40], maxZoom: 14});

  // A red circle around each DBSCAN hotspot
  hotspotLayer = L.layerGroup().addTo(heatMap);
  for (const hotspot of stats.hotspots) {
    L.circle([hotspot.lat, hotspot.lon], {radius: 300, color: "#d62828", fill: false})
      .bindPopup(`Hotspot: ${hotspot.count} leaks`)
      .addTo(hotspotLayer);
  }
}

function hotspotText(hotspots) {
  if (!hotspots.length) return "<span class='muted'>No hotspots yet (needs 3+ leaks close together).</span>";
  const parts = [];
  for (const h of hotspots) parts.push(`${h.count} leaks near ${h.lat.toFixed(4)}, ${h.lon.toFixed(4)}`);
  return "<b>Hotspots (DBSCAN, 3+ leaks within ~300 m):</b> " + parts.join(" · ");
}

function auditTable(auditRows) {
  let html = "<tr><th>Time</th><th>User</th><th>Action</th><th>Detail</th></tr>";
  for (const row of auditRows) {
    html += `<tr><td>${niceTime(row.ts)}</td><td>${esc(row.username)}</td><td>${esc(row.action)}</td><td>${esc(row.detail)}</td></tr>`;
  }
  return html;
}


// ---------------------------------------------------------------- 7. Admin page

// A small "label: value" list
function keyValueList(pairs) {
  let html = `<dl class="kv">`;
  for (const [label, value] of pairs) html += `<dt>${label}</dt><dd>${esc(value)}</dd>`;
  return html + `</dl>`;
}

async function loadAdmin() {
  const overview = await api("/admin/overview");
  const ai = overview.ai;
  const priority = overview.priority;

  $("adminCards").innerHTML = `
    <div class="card"><h4>AI performance</h4>${keyValueList([
      ["Reports", ai.reports],
      ["Analysed by AI", `${ai.analysed_by_ai} (Gemini ${ai.by_source.gemini}, CLIP ${ai.by_source.clip})`],
      ["AI said “not a leak”", ai.said_not_leak],
      ["Average confidence", ai.avg_confidence ?? "–"],
      ["Rejected by officers", ai.rejected_by_officer],
      ["Waiting for review", ai.waiting_manual_review],
    ])}</div>
    <div class="card"><h4>Priority engine</h4>${keyValueList([
      ["Incidents", priority.incidents],
      ["Officer overrides", priority.overrides],
      ["Officer agreement", `${priority.officer_agreement_pct ?? "–"}% (target ≥ 80%)`],
    ])}</div>
    <div class="card"><h4>System</h4>${keyValueList([
      ["Database", overview.database],
      ["Gemini key set", overview.gemini_configured ? "Yes" : "No"],
    ])}</div>`;

  $("feedback").innerHTML = feedbackTable(overview.feedback);
  $("outbox").innerHTML = outboxTable(overview.outbox);
  await loadUsers();
}

function feedbackTable(feedback) {
  let html = "<tr><th>Incident</th><th>Rule band</th><th>Officer band</th><th>Reason</th><th>Time</th></tr>";
  if (!feedback.length) {
    return html + `<tr><td colspan="5" class="empty">No overrides yet. When an officer changes a priority it appears here.</td></tr>`;
  }
  for (const f of feedback) {
    html += `<tr><td>${esc(f.tracking_id)}</td><td>${esc(f.rule_band)}</td><td>${esc(f.officer_band)}</td>
               <td>${esc(f.reason)}</td><td>${niceTime(f.created_at)}</td></tr>`;
  }
  return html;
}

function outboxTable(outbox) {
  let html = "<tr><th>Time</th><th>To</th><th>Channel</th><th>Message</th><th>Sent</th></tr>";
  if (!outbox.length) {
    return html + `<tr><td colspan="5" class="empty">No notifications yet. They are created when a status changes for a report with contact details.</td></tr>`;
  }
  for (const n of outbox) {
    const sent = n.sent ? '<span class="status s-resolved">Sent</span>' : '<span class="status s-pending">Queued</span>';
    html += `<tr><td>${niceTime(n.created_at)}</td><td>${esc(n.contact)}</td><td>${esc(n.channel)}</td>
               <td>${esc(n.message)}</td><td>${sent}</td></tr>`;
  }
  return html;
}

async function loadUsers() {
  const users = await api("/admin/users");
  let html = "<tr><th>User</th><th>Name</th><th>Role</th><th>Active</th></tr>";
  for (const u of users) {
    const statusLabel = u.active ? `<span class="status s-resolved">Active</span>` : `<span class="status s-rejected">Off</span>`;
    const buttonText = u.active ? "Switch off" : "Switch on";
    const newValue = u.active ? 0 : 1;
    html += `<tr><td>${esc(u.username)}</td><td>${esc(u.name)}</td><td>${esc(u.role)}</td>
               <td>${statusLabel} <button class="btn btn-sm btn-ghost" data-user="${u.id}" data-active="${newValue}">${buttonText}</button></td></tr>`;
  }
  $("users").innerHTML = html;

  // The "Reset a password" dropdown
  let options = "";
  for (const u of users) options += `<option value="${u.id}">${esc(u.username)} (${esc(u.role)})</option>`;
  $("rpUser").innerHTML = options;

  for (const button of document.querySelectorAll("[data-user]")) {
    button.onclick = async function () {
      try {
        await api(`/admin/users/${button.dataset.user}/active`, "POST", {active: button.dataset.active === "1"});
        loadAdmin();
      } catch (error) {
        alert(error.message);
      }
    };
  }
}

$("nuBtn").onclick = async function () {
  try {
    await api("/admin/users", "POST", {
      username: $("nuUser").value, password: $("nuPass").value,
      name: $("nuName").value, email: $("nuEmail").value, role: $("nuRole").value,
    });
    $("nuErr").textContent = "";
    loadAdmin();
  } catch (error) {
    $("nuErr").textContent = error.message;
  }
};

$("retrainBtn").onclick = async function () {
  const result = await api("/admin/retrain", "POST");
  $("retrainOut").textContent = `Done: ${result.synthetic_rows} synthetic + ${result.feedback_rows} officer rows, ` +
                                `accuracy ${result.test_accuracy_on_synthetic}`;
};


$("rpBtn").onclick = async function () {
  try {
    await api(`/admin/users/${$("rpUser").value}/password`, "POST", {password: $("rpPass").value});
    $("rpPass").value = "";
    $("nuErr").innerHTML = `<span class="ok-text">Password changed. That user must sign in again.</span>`;
  } catch (error) {
    $("nuErr").textContent = error.message;
  }
};


// ---------------------------------------------------------------- 8. My account (change password)

$("pwBtn").onclick = async function () {
  const message = $("pwMsg");
  message.className = "msg";
  if ($("pwNew").value !== $("pwNew2").value) {
    message.textContent = "The two new passwords are not the same.";
    return;
  }
  try {
    await api("/account/password", "POST", {old_password: $("pwOld").value, new_password: $("pwNew").value});
    for (const id of ["pwOld", "pwNew", "pwNew2"]) $(id).value = "";
    message.className = "msg ok-text";
    message.textContent = "Password changed.";
    user.uses_demo_password = false;               // hide the demo-password warning
    localStorage.setItem("wl_user", JSON.stringify(user));
    $("demoWarning").hidden = true;
  } catch (error) {
    message.textContent = error.message;
  }
};


// ---------------------------------------------------------------- start the page

if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");   // installable app (PWA)
start();
