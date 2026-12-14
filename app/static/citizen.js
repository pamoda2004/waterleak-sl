// =====================================================================================
// Citizen page (index.html):  photo -> AI draft -> location -> details -> send -> tracking ID
// The texts in three languages are in translations.js (T and TYPE_KEY come from there).
//
//  1. Language             4. Photo: compress, EXIF GPS, AI draft
//  2. Map and location     5. Send the report
//  3. Leaks nearby         6. Track a report
// =====================================================================================

// Short way to get an element by its id
function $(id) {
  return document.getElementById(id);
}


// ---------------------------------------------------------------- 1. Language

let lang = "en";   // "en", "si" or "ta"

// Get a text in the current language. t("aiOk", {x: "burst pipe", y: 90}) fills in {x} and {y}.
function t(key, values = {}) {
  let text = T[lang][key];
  for (const name in values) {
    text = text.replace("{" + name + "}", values[name]);
  }
  return text;
}

// The GPS line is remembered so it can be shown again in a new language
let gpsMessage = {key: "gpsWait", values: {}, extra: ""};

function showGps(key, values = {}, extra = "") {
  gpsMessage = {key: key, values: values, extra: extra};
  let text = t(key, values);
  if (extra) text += T[lang][extra] ? t(extra) : extra;   // extra is a text key or plain text
  $("gps").textContent = text;
}

function applyLanguage() {
  // Every element with data-t="key" gets the text for that key
  for (const element of document.querySelectorAll("[data-t]")) {
    element.textContent = t(element.dataset.t);
  }
  // Input boxes with data-tp="key" get a placeholder text
  for (const element of document.querySelectorAll("[data-tp]")) {
    element.placeholder = t(element.dataset.tp);
  }
  document.documentElement.lang = lang;
  showGps(gpsMessage.key, gpsMessage.values, gpsMessage.extra);
}

$("lang").onchange = function () {
  lang = $("lang").value;
  applyLanguage();
};


// ---------------------------------------------------------------- 2. Map and location (FR-03)

let position = [6.9271, 79.8612];   // [lat, lon]. Colombo (the pilot area) until we know better.
let accuracy = null;                // GPS accuracy in metres
let locationSource = "manual";      // "gps", "manual", "search" or "exif"
let photoGps = null;                // [lat, lon] saved inside the photo by the camera (EXIF)
let located = false;                // true once GPS, a search or the citizen has placed the pin

const map = L.map("map").setView(position, 15);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {attribution: "© OpenStreetMap"}).addTo(map);
const pin = L.marker(position, {draggable: true}).addTo(map);
const nearbyLayer = L.layerGroup().addTo(map);
let accuracyCircle = null;

// Move the pin to a new place
function setPosition(latLon, source, accuracyMetres = null) {
  position = latLon;
  locationSource = source;
  accuracy = accuracyMetres;
  if (source !== "exif") located = true;

  pin.setLatLng(position);
  if (accuracyCircle) {
    map.removeLayer(accuracyCircle);
    accuracyCircle = null;
  }
  if (accuracyMetres) {   // blue circle = how accurate the GPS is
    accuracyCircle = L.circle(position, {radius: accuracyMetres, weight: 1, fillOpacity: 0.1}).addTo(map);
  }
  map.setView(position, 17);
  loadNearby();
}

// The citizen drags the pin
pin.on("dragend", function () {
  const point = pin.getLatLng();
  setPosition([point.lat, point.lng], "manual");
  showGps("pinManual");
});

// Ask the phone for GPS
function gpsFound(gps) {
  const metres = Math.round(gps.coords.accuracy);
  setPosition([gps.coords.latitude, gps.coords.longitude], "gps", metres);
  showGps("gpsOk", {x: metres}, metres > 100 ? "gpsWeak" : "");
}

function gpsNotAvailable() {
  showGps("gpsNo");
  loadNearby();
}

if (navigator.geolocation) {
  navigator.geolocation.getCurrentPosition(gpsFound, gpsNotAvailable, {enableHighAccuracy: true, timeout: 15000});
}

// Address search with Nominatim (OpenStreetMap), only inside Sri Lanka
$("searchBtn").onclick = async function () {
  const address = $("search").value.trim();
  if (!address) return;
  const url = "https://nominatim.openstreetmap.org/search?format=json&countrycodes=lk&limit=1&q="
              + encodeURIComponent(address);
  const results = await (await fetch(url)).json();
  if (!results.length) {
    showGps("notFound");
    return;
  }
  setPosition([Number(results[0].lat), Number(results[0].lon)], "search");
  showGps("pinSearch", {}, ": " + results[0].display_name);
};


// ---------------------------------------------------------------- 3. Leaks nearby (FR-23, FR-24)

// If the citizen answers "same leak?", these go to the server with the report
let confirmIncidentId = null;   // "Yes, same leak"
let forceNew = 0;               // "No, a different leak"

async function loadNearby(askSameLeak = true) {
  const leaks = await (await fetch(`/api/nearby?lat=${position[0]}&lon=${position[1]}`)).json();

  // Red dots on the map
  nearbyLayer.clearLayers();
  for (const leak of leaks) {
    const typeText = t(TYPE_KEY[leak.type] || "tSmall");
    const statusText = T[lang][leak.status] || leak.status;
    L.circleMarker([leak.lat, leak.lon], {color: "#d62828", radius: 8})
      .bindPopup(`${typeText} (${statusText})`)
      .addTo(nearbyLayer);
  }

  // Is there a leak within 50 m? Then ask "Is it the same leak?"
  confirmIncidentId = null;
  forceNew = 0;
  const closeLeak = leaks.find(leak => leak.distance_m <= 50);
  const box = $("nearbyBox");
  if (!closeLeak || !askSameLeak) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.textContent = t("same", {x: closeLeak.distance_m}) + " ";

  const yesButton = document.createElement("button");
  yesButton.className = "btn btn-sm btn-primary";
  yesButton.textContent = t("yes");
  yesButton.onclick = function () {
    confirmIncidentId = closeLeak.id;
    forceNew = 0;
    box.hidden = true;
  };

  const noButton = document.createElement("button");
  noButton.className = "btn btn-sm btn-secondary";
  noButton.textContent = t("no");
  noButton.onclick = function () {
    confirmIncidentId = null;
    forceNew = 1;
    box.hidden = true;
  };

  box.append(yesButton, " ", noButton);
}


// ---------------------------------------------------------------- 4. Photo (FR-02, FR-04, FR-06)

let smallPhoto = null;   // the compressed photo that will be sent

// Make the photo smaller than 500 KB (FR-02) so it uploads fast on mobile data
function compressPhoto(file) {
  return new Promise(function (resolve) {
    const image = new Image();
    image.onload = function () {
      // 1. Resize so the longest side is at most 1280 px
      const scale = Math.min(1, 1280 / Math.max(image.width, image.height));
      const canvas = document.createElement("canvas");
      canvas.width = image.width * scale;
      canvas.height = image.height * scale;
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);

      // 2. Save as JPEG. If still bigger than 500 KB, try again with lower quality.
      function saveWithQuality(quality) {
        canvas.toBlob(function (blob) {
          if (blob.size > 500000 && quality > 0.3) {
            saveWithQuality(quality - 0.1);
          } else {
            resolve(blob);
          }
        }, "image/jpeg", quality);
      }
      saveWithQuality(0.8);
    };
    image.src = URL.createObjectURL(file);
  });
}

// Turn the AI severity (0-100) into one of the three "Size" options
function sizeOptionFor(severity) {
  if (severity >= 70) return "90";   // Large / flooding
  if (severity >= 40) return "55";   // Medium
  return "25";                        // Small
}

$("photo").onchange = async function () {
  const file = $("photo").files[0];
  if (!file) return;

  // Show a preview
  $("preview").src = URL.createObjectURL(file);
  $("preview").hidden = false;

  // Read the GPS saved in the photo (EXIF). Used if we have no other location, and to check the pin (FR-27).
  photoGps = null;
  try {
    const exifGps = await exifr.gps(file);
    if (exifGps && exifGps.latitude) {
      photoGps = [exifGps.latitude, exifGps.longitude];
      if (!located) {
        setPosition(photoGps, "exif");
        showGps("pinExif");
      }
    }
  } catch (error) { /* the photo has no GPS - that is fine */ }

  smallPhoto = await compressPhoto(file);
  await askAiAboutPhoto();
};

// The AI looks at the photo and fills in the form. The citizen can change everything.
async function askAiAboutPhoto() {
  const box = $("aiBox");
  box.hidden = false;
  box.className = "callout";
  box.textContent = t("aiWait");

  const form = new FormData();
  form.append("photo", smallPhoto, "leak.jpg");
  try {
    const answer = await (await fetch("/api/analyse", {method: "POST", body: form})).json();
    const ai = answer.result;

    if (!answer.ai_available || !ai) {        // no AI - the citizen fills in the form
      box.className = "callout muted";
      box.textContent = t("aiOff");
      return;
    }
    if (!ai.is_leak) {                        // AI thinks this is not a leak (orange warning)
      box.className = "callout warn";
      box.textContent = t("aiNotLeak");
      return;
    }

    // AI thinks this is a leak: fill in the form (green message)
    $("ltype").value = ai.type;
    $("sev").value = sizeOptionFor(ai.severity);
    if (ai.description && !$("desc").value) $("desc").value = ai.description;
    box.className = "callout ok";
    box.textContent = t("aiOk", {x: t(TYPE_KEY[ai.type]), y: Math.round(ai.confidence * 100)});
  } catch (error) {
    box.textContent = t("aiOff");
  }
}


// ---------------------------------------------------------------- 5. Send the report (FR-01)

$("submit").onclick = async function () {
  if (!smallPhoto) {
    $("result").textContent = t("needPhoto");
    return;
  }
  $("submit").disabled = true;
  $("result").textContent = t("sending");

  // Everything the server needs, as a form
  const form = new FormData();
  form.append("photo", smallPhoto, "leak.jpg");
  form.append("lat", position[0]);
  form.append("lon", position[1]);
  if (accuracy) form.append("accuracy_m", accuracy);
  form.append("location_source", locationSource);
  if (photoGps) {
    form.append("exif_lat", photoGps[0]);
    form.append("exif_lon", photoGps[1]);
  }
  form.append("leak_type", $("ltype").value);
  form.append("severity", $("sev").value);
  form.append("road_type", $("road").value);
  form.append("sensitive", $("sens").value);
  form.append("description", $("desc").value);
  form.append("contact", $("contact").value);
  form.append("language", lang);
  if (confirmIncidentId) form.append("confirm_incident_id", confirmIncidentId);
  form.append("force_new", forceNew);

  try {
    const response = await fetch("/api/reports", {method: "POST", body: form});
    const answer = await response.json();

    if (response.ok) {
      let message = t("thanks", {x: answer.tracking_id});
      if (answer.merged) message += t("merged");
      if (answer.needs_review) message += t("review");
      $("result").className = "result ok";
      $("result").textContent = message;
      clearFormAfterSending(answer.tracking_id);
    } else {
      $("result").className = "result err";
      $("result").textContent = t("error", {x: answer.detail});
    }
  } catch (error) {
    $("result").textContent = t("error", {x: error.message});
  }
  $("submit").disabled = false;
};

function clearFormAfterSending(trackingId) {
  $("tid").value = trackingId;   // ready to track
  smallPhoto = null;
  $("photo").value = "";
  $("preview").hidden = true;
  $("aiBox").hidden = true;
  $("desc").value = "";
  loadNearby(false);   // show the new red dot, without asking "same leak?"
}


// ---------------------------------------------------------------- 6. Track a report (FR-15)

$("trackBtn").onclick = async function () {
  const trackingId = $("tid").value.trim();
  const response = await fetch("/api/track/" + encodeURIComponent(trackingId));
  const report = await response.json();

  if (!response.ok) {
    $("trackResult").textContent = report.detail;
    return;
  }
  let text = t("statusLine", {
    id: report.tracking_id,
    type: t(TYPE_KEY[report.leak_type] || "tSmall"),
    status: T[lang][report.status] || report.status,
    n: report.report_count,
  });
  if (report.verification) text += " - " + report.verification;
  $("trackResult").textContent = text;
};


// ---------------------------------------------------------------- start the page

if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");   // installable app (PWA)
applyLanguage();
