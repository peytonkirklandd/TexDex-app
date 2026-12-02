/* TexDex front end. Plain JavaScript, no framework: each tab has a "load"
   function that asks the server for JSON and a "render" function that turns
   it into HTML. All game rules live on the server; this file only draws. */
"use strict";

const $ = (id) => document.getElementById(id);
const TABS = ["camera", "dex", "map", "profile"];
const TIER_LABEL = { common: "Common", uncommon: "Uncommon", rare: "Rare", very_rare: "Very Rare" };
const TIER_SHORT = { common: "C", uncommon: "U", rare: "R", very_rare: "VR" };
// [key, short, full name]. The tables head each column with the full name.
const SEASONS = [["spring", "Sp", "Spring"], ["summer", "Su", "Summer"], ["fall", "Fa", "Fall"], ["winter", "Wi", "Winter"]];

const state = {
  tab: "camera", stream: null, coords: null, busy: false, lastPhotoUrl: null, authMode: "signup",
  // Dex scope: "near" (your region, this season), "region" (one region you
  // picked) or "all". null means "near if we know where you are, else all".
  here: null, season: null,
  dex: { scope: null, region: null, group: null, data: null, search: "", sort: "", desc: false, page: 0 },
  map: { data: null, regions: [], region: null, pin: null, view: null },
};

/* ---------- small helpers ---------- */

// Text from the server is always escaped before it goes into HTML.
function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, options = {}) {
  if (options.json) {
    options.body = JSON.stringify(options.json);
    options.headers = { "Content-Type": "application/json" };
    options.method = options.method || "POST";
  }
  const response = await fetch(path, { credentials: "same-origin", ...options });
  let data = {};
  try { data = await response.json(); } catch (e) { /* empty body */ }
  if (response.status === 401 && path !== "/api/login") showAuth();
  return { ok: response.ok, status: response.status, data };
}

// Most server errors are one sentence. A few (photo problems, journal storage
// unreachable) are a card: {title, message, tip}. This turns either kind into
// a sentence for places that show plain text, so the page never prints
// "[object Object]".
function errorText(error, fallback) {
  if (!error) return fallback;
  if (typeof error === "string") return error;
  return [error.message, error.tip].filter(Boolean).join(" ") || fallback;
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.add("hidden"), 2800);
}

// Animal icons arrive as an emoji (or "ray"). CSS class "ink" prints them in
// one sepia colour, so they read as an ink stamp rather than a sticker.
const RAY_SVG = '<svg viewBox="0 0 100 100"><path d="M50 6 94 44 60 60 52 96 48 96 40 60 6 44z"/></svg>';
const ink = (icon) => `<span class="ink">${icon === "ray" ? RAY_SVG : esc(icon)}</span>`;

// The picture box for a species:
//   photo  = the user's photo, taped in
//   blank  = an empty pencil frame with a faint sketch (not found yet)
//   sketch = just the ink sketch (used in lists)
function artHtml(sp, { photoUrl = null, blank = false } = {}) {
  if (photoUrl) return `<div class="art photo"><img src="${esc(photoUrl)}" alt="" loading="lazy"></div>`;
  if (blank) return `<div class="art blank">${ink(sp.icon)}<span class="q">?</span></div>`;
  return `<div class="art sketch">${ink(sp.icon)}</div>`;
}

const tierHtml = (tier) => `<span class="tier" data-tier="${esc(tier)}">${TIER_LABEL[tier] || ""}</span>`;
const shortDate = (iso) => new Date(iso.length === 10 ? iso + "T12:00:00" : iso)
  .toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
const dexNumber = (n) => "No. " + String(n).padStart(3, "0");

/* ---------- bottom sheet ---------- */

// The sheet is a dialog, so keyboard and screen-reader users need the same
// things a tap user gets for free: focus moves into it, Tab stays inside it,
// Escape closes it, and focus goes back to whatever opened it.
const FOCUSABLE = 'button:not([disabled]), input, [href], [tabindex]:not([tabindex="-1"])';

function openSheet(html, { onClose = null } = {}) {
  const sheet = $("sheet");
  if (sheet.classList.contains("hidden")) openSheet.opener = document.activeElement;
  sheet.innerHTML = html;
  sheet.scrollTop = 0;
  sheet.classList.remove("hidden");
  $("sheet-backdrop").classList.remove("hidden");
  openSheet.onClose = onClose;
  // Name the dialog after its first heading.
  const title = sheet.querySelector("h3");
  if (title) { title.id = "sheet-title"; sheet.setAttribute("aria-labelledby", "sheet-title"); }
  else sheet.removeAttribute("aria-labelledby");
  sheet.focus({ preventScroll: true });
}
function closeSheet() {
  $("sheet").classList.add("hidden");
  $("sheet-backdrop").classList.add("hidden");
  const callback = openSheet.onClose;
  openSheet.onClose = null;
  if (callback) callback();
  // Return focus to the opener, if it is still on screen.
  const opener = openSheet.opener;
  openSheet.opener = null;
  if (opener && opener.isConnected && opener.offsetParent !== null) opener.focus({ preventScroll: true });
}
$("sheet-backdrop").addEventListener("click", closeSheet);
$("sheet").addEventListener("keydown", (event) => {
  if (event.key === "Escape") { event.preventDefault(); closeSheet(); return; }
  if (event.key !== "Tab") return;
  const items = [...$("sheet").querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent !== null);
  if (!items.length) { event.preventDefault(); return; }
  const first = items[0], last = items[items.length - 1];
  if (event.shiftKey && (document.activeElement === first || document.activeElement === $("sheet"))) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault(); first.focus();
  }
});

/* ---------- sign up / log in ---------- */

function showAuth() {
  stopCamera();
  $("auth").classList.remove("hidden");
  $("screens").classList.add("hidden");
  $("tabbar").classList.add("hidden");
}

// Errors go under the field they are about, so the user knows what to fix.
// Each one names the problem and the rule, never just "invalid".
function clearAuthErrors() {
  for (const field of ["username", "password"]) {
    $("err-" + field).textContent = "";
    $("f-" + field).removeAttribute("aria-invalid");
  }
  $("auth-error").textContent = "";
}
function fieldError(field, message) {
  $("err-" + field).textContent = message;
  $("f-" + field).setAttribute("aria-invalid", "true");
}

document.querySelectorAll(".seg button").forEach((button) => button.addEventListener("click", () => {
  state.authMode = button.dataset.mode;
  const signup = state.authMode === "signup";
  document.querySelectorAll(".seg button").forEach((b) => {
    b.classList.toggle("on", b === button);
    b.setAttribute("aria-pressed", String(b === button));
  });
  $("display-row").classList.toggle("hidden", !signup);
  // Returning users don't need the sign-up rules in their way.
  $("hint-username").classList.toggle("hidden", !signup);
  $("hint-password").classList.toggle("hidden", !signup);
  $("auth-submit").textContent = signup ? "Start my journal" : "Open my journal";
  clearAuthErrors();
}));

$("auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  clearAuthErrors();
  const username = $("f-username").value.trim(), password = $("f-password").value;
  // Catch empty fields here; the server still checks every rule.
  if (!username) fieldError("username", "Add a username.");
  if (!password) fieldError("password", "Add a password.");
  if (!username || !password) return;

  let result;
  try {
    result = await api("/api/" + state.authMode, { json: {
      username, password, display_name: $("f-display").value } });
  } catch (e) {
    $("auth-error").textContent = "We couldn't reach TexDex. Check your signal and try again.";
    return;
  }
  if (!result.ok) {
    const message = errorText(result.data.error, "That didn't work. Please try again.");
    // The server's messages start with the field they are about.
    if (/^(usernames|that username is taken)/i.test(message)) fieldError("username", message);
    else if (/^passwords/i.test(message)) fieldError("password", message);
    else $("auth-error").textContent = message;
    return;
  }
  $("f-password").value = "";
  enterApp();
});

function enterApp() {
  $("auth").classList.add("hidden");
  $("screens").classList.remove("hidden");
  $("tabbar").classList.remove("hidden");
  switchTab("camera");
}

/* ---------- tabs ---------- */

function switchTab(name) {
  state.tab = name;
  for (const tab of TABS) $("tab-" + tab).classList.toggle("hidden", tab !== name);
  document.querySelectorAll("#tabbar button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  // The camera only runs while its tab is showing (saves battery).
  if (name === "camera") startCamera(); else stopCamera();
  if (name === "dex") loadDex();
  if (name === "map") loadMap();
  if (name === "profile") loadProfile();
}
document.querySelectorAll("#tabbar button").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

/* ---------- tab 1: camera ----------
   Live photos first. Uploading a file is only offered on the "camera isn't
   available" screen, and the server only accepts an upload that carries a
   camera's own notes (EXIF) dated this week (see app/photo_check.py). */

async function startCamera() {
  watchLocation();
  if (state.stream || state.busy) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return cameraFallback(
    "This browser can't open a camera on this page. Phones only allow the camera on a secure (https) page.");
  try {
    // facingMode "environment" = the rear camera. "ideal" means: use it if
    // the device has one, otherwise any camera (a laptop webcam, say).
    state.stream = await navigator.mediaDevices.getUserMedia({
      audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } } });
  } catch (error) {
    return cameraFallback(error.name === "NotAllowedError"
      ? "Camera access is turned off for this page. Allow it in your browser's settings, then try again."
      : "We couldn't find a camera on this device.");
  }
  if (state.tab !== "camera") return stopCamera();
  $("cam").srcObject = state.stream;
  $("cam-fallback").classList.add("hidden");
  $("tab-camera").classList.remove("no-cam");
  ["reticle", "cam-hint", "shutter"].forEach((id) => $(id).classList.remove("hidden"));
  setupZoom();
}

function stopCamera() {
  if (state.stream) state.stream.getTracks().forEach((track) => track.stop());
  state.stream = null;
  $("cam").srcObject = null;
}

function cameraFallback(message) {
  $("cam-fallback-text").textContent = message;
  $("cam-fallback").classList.remove("hidden");
  $("tab-camera").classList.add("no-cam");
  ["reticle", "cam-hint", "shutter", "btn-zoom"].forEach((id) => $(id).classList.add("hidden"));
}
$("cam-retry").addEventListener("click", startCamera);
// The file goes up exactly as picked (no canvas copy), because a canvas copy
// would throw away the camera notes the server checks.
$("upload-input").addEventListener("change", (event) => {
  const file = event.target.files[0];
  event.target.value = "";  // so picking the same file again still fires "change"
  if (file) askUploadPlace(file);
});

// Before an upload goes off: where was it taken? Three choices:
//   here  - the phone's current position (the default, when we have one)
//   photo - the GPS the camera saved in the file, if it saved any
//   pin   - tap the spot on a map of Texas
// Protected species are blurred the same way whichever is picked.
async function askUploadPlace(file) {
  const here = state.coords;
  openSheet(`
    <h3 class="sheet-title">Where was this photo taken?</h3>
    <p class="sheet-sub">This places its pin on the map and helps the ID.</p>
    <div class="place-pick" role="radiogroup" aria-label="Where it was taken">
      <label class="check"><input type="radio" name="place" value="here"${here ? " checked" : " disabled"}>
        <span>Use my current location<small>${here ? (state.here ? esc(state.here.name) : "Outside Texas") : "Location is off on this device"}</small></span></label>
      <label class="check"><input type="radio" name="place" value="photo"${here ? "" : " checked"}>
        <span>Where the photo says<small>The location your camera saved in the file. If it saved none, there's no pin.</small></span></label>
      <label class="check"><input type="radio" name="place" value="pin">
        <span>Drop a pin on the map<small>Tap the spot where you saw it.</small></span></label>
    </div>
    <div id="pin-map" class="pin-map hidden"></div>
    <p id="pin-where" class="note hidden" aria-live="polite"></p>
    <div class="row"><button class="btn" id="place-cancel">Cancel</button><button class="btn primary" id="place-go">Identify</button></div>`);
  let pin = null;  // {lat, lon} once a pin is dropped
  const choice = () => $("sheet").querySelector('input[name="place"]:checked').value;
  const sync = () => {
    const pinning = choice() === "pin";
    $("pin-map").classList.toggle("hidden", !pinning);
    $("pin-where").classList.toggle("hidden", !pinning);
    $("place-go").disabled = pinning && !pin;
    if (pinning) drawPinMap();
  };
  const drawPinMap = async () => {
    if ($("pin-map").firstChild) return;
    if (!state.map.data) {
      const result = await api("/api/map");
      if (!result.ok) return;
      state.map.data = result.data;
    }
    const m = state.map.data;
    if (!m.available) { $("pin-where").textContent = "The map isn't available right now; pick another option."; return; }
    $("pin-where").textContent = "Tap the map where you saw it.";
    $("pin-map").innerHTML = `<svg viewBox="0 0 ${m.width} ${m.height}" class="tx" role="img" aria-label="Map of Texas: tap to drop a pin">
      <defs><clipPath id="pin-clip"><path d="${m.outline}"/></clipPath></defs>
      <g clip-path="url(#pin-clip)">${m.regions.map((r) => `<path class="rg" d="${r.path}"/>`).join("")}</g>
      <path class="outline" d="${m.outline}"/><circle id="pin-dot" r="9" class="hidden"/></svg>`;
    const svg = $("pin-map").querySelector("svg");
    svg.addEventListener("click", async (event) => {
      // Screen position -> position on the drawing; the server turns that
      // into latitude/longitude and says which region it's in.
      const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
      const result = await api(`/api/region?x=${point.x.toFixed(1)}&y=${point.y.toFixed(1)}`);
      if (!result.ok || result.data.lat === undefined) return;
      const dot = $("pin-dot");
      dot.setAttribute("cx", point.x); dot.setAttribute("cy", point.y); dot.classList.remove("hidden");
      pin = { lat: result.data.lat, lon: result.data.lon };
      $("pin-where").textContent = result.data.region ? `Pin dropped in the ${result.data.region.name}.` : "That's outside Texas. Tap inside the state.";
      if (!result.data.region) pin = null;
      $("place-go").disabled = !pin;
    });
  };
  $("sheet").querySelectorAll('input[name="place"]').forEach((r) => r.addEventListener("change", sync));
  $("place-cancel").addEventListener("click", closeSheet);
  $("place-go").addEventListener("click", () => {
    const where = choice();
    closeSheet();
    sendPhoto(file, "upload", where, where === "here" ? state.coords : where === "pin" ? pin : null);
  });
  sync();
}

// Zoom button: only shown when the phone's camera reports that it can zoom.
function setupZoom() {
  const track = state.stream.getVideoTracks()[0];
  const caps = track.getCapabilities ? track.getCapabilities() : {};
  const button = $("btn-zoom");
  button.classList.toggle("hidden", !caps.zoom);
  $("zoom-space").classList.toggle("hidden", !!caps.zoom);
  if (!caps.zoom) return;
  const steps = [1, 2, 3].filter((z) => z >= caps.zoom.min && z <= caps.zoom.max);
  let index = 0;
  button.textContent = "1×";
  button.onclick = () => {
    index = (index + 1) % steps.length;
    track.applyConstraints({ advanced: [{ zoom: steps[index] }] });
    button.textContent = steps[index] + "×";
  };
}

// The phone's GPS reading. It is sent along with each photo, and that is
// what places the catch's pin on the Map tab.
function watchLocation() {
  if (watchLocation.started) return;
  if (!navigator.geolocation) { $("loc-chip").textContent = "No location on this device"; return; }
  watchLocation.started = true;
  navigator.geolocation.watchPosition(async (position) => {
    state.coords = { lat: position.coords.latitude, lon: position.coords.longitude };
    const result = await api(`/api/region?lat=${state.coords.lat}&lon=${state.coords.lon}`);
    const region = result.data.region;
    $("loc-chip").textContent = region ? region.name : "Outside Texas";
    const firstFix = !state.here && region;
    state.here = region || null;
    // The Dex opens on "near you" once we know where you are.
    if (firstFix && state.tab === "dex" && state.dex.scope === null) loadDex();
  }, () => {
    state.coords = null;
    $("loc-chip").textContent = "Location off: no map pin";
  }, { enableHighAccuracy: true, maximumAge: 60000, timeout: 15000 });
}

$("shutter").addEventListener("click", () => {
  const video = $("cam");
  if (!state.stream || !video.videoWidth || state.busy) return;
  // Copy the current video frame onto a canvas, shrunk to at most 1600 px.
  const scale = Math.min(1, 1600 / Math.max(video.videoWidth, video.videoHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  canvas.toBlob((blob) => sendPhoto(blob), "image/jpeg", 0.92);
});

const SCAN_NOTES = ["comparing against Texas species…", "checking what lives here this month…",
  "looking at shape, pattern and colour…", "weighing the three best matches…"];

async function sendPhoto(blob, source = "camera", place = "here", coords = state.coords) {
  if (state.busy) return;
  state.busy = true;
  if (state.lastPhotoUrl) URL.revokeObjectURL(state.lastPhotoUrl);
  state.lastPhotoUrl = URL.createObjectURL(blob);
  $("frozen").src = state.lastPhotoUrl;
  $("frozen").classList.remove("hidden");
  $("scan").classList.remove("hidden");
  $("shutter").disabled = true;

  const status = (await api("/api/status")).data;
  let note = 0;
  $("scan-fact").textContent = status.model_ready ? SCAN_NOTES[0]
    : "waking up the ID model; the first photo can take about a minute…";
  const ticker = setInterval(() => {
    if (status.model_ready) $("scan-fact").textContent = SCAN_NOTES[++note % SCAN_NOTES.length];
  }, 1800);

  const form = new FormData();
  form.append("photo", blob, "photo.jpg");
  form.append("source", source);
  // A live photo is placed where the phone is now. An upload is placed
  // where the user chose in askUploadPlace(): "photo" lets the server read
  // the location saved in the file instead.
  form.append("location", place);
  if (coords && place !== "photo") { form.append("lat", coords.lat); form.append("lon", coords.lon); }
  let result;
  try {
    result = await api("/api/identify", { method: "POST", body: form });
  } catch (e) {
    result = { ok: false, data: { error: { title: "No connection",
      message: "We couldn't reach TexDex.", tip: "Check your signal and try again." } } };
  }
  clearInterval(ticker);
  $("scan").classList.add("hidden");

  if (result.ok && result.data.ok) showGuesses(result.data);
  else showPhotoError(result.data.error);
}

function resetCamera() {
  state.busy = false;
  $("frozen").classList.add("hidden");
  $("shutter").disabled = false;
  if (state.tab === "camera") startCamera();
}

function showPhotoError(error) {
  // The server sends {title, message, tip} in plain language; we just show it.
  if (!error || typeof error === "string") {
    error = { title: "That didn't work", message: error || "Something went wrong on our side.", tip: "Please try again." };
  }
  openSheet(`
    <h3 class="sheet-title">${esc(error.title)}</h3>
    <p class="sheet-sub">${esc(error.message)}</p>
    <p class="note tip">${esc(error.tip)}</p>
    <div class="row"><button class="btn primary" id="err-retry">Take another</button></div>`, { onClose: resetCamera });
  $("err-retry").addEventListener("click", closeSheet);
}

// Below this match score we don't pre-pick the top guess and we suggest a
// retake. The real model already refuses photos it is very unsure about (on
// the server); this catches the "it might be right" middle ground.
// It MUST be higher than NOT_SURE_CUTOFF in contract/id_contract.py (0.5):
// the server never sends us a result below that, so a value at or under it
// would mean this warning could never show. 0.7 is a judgement call, not a
// tested number: it gives a 0.5-0.7 "shown, but please retake" band.
const LOW_MATCH = 0.7;

const TICK_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7"/></svg>';

// The venomous warning plus first-aid steps, folded shut so it doesn't crowd
// the screen but is one tap away. One constant so the guess sheet, the new
// entry and the species page always say exactly the same thing.
// Why two parts: the real species list flags snakes and the Gila monster
// (venomous families in data_engine/build_tables.py), but the demo list also
// flags the Atlantic Stingray, and snake-bite steps are wrong for a sting.
// Snake steps follow the CDC/NIOSH venomous-snake guidance. Poison Help
// (1-800-222-1222) is the national number; it routes Texas callers to the
// Texas Poison Center Network. Numbers are tel: links so one tap calls.
const VENOM_HTML = `<div class="note warn">Venomous. Keep your distance; never touch, corner or pick it up.
  <details class="first-aid">
    <summary>If someone is bitten or stung</summary>
    <ol>
      <li>Call <a href="tel:911">911</a> now. Don't wait for symptoms: a coral snake bite can look fine for hours.</li>
      <li>Call Poison Help: <a href="tel:18002221222">1-800-222-1222</a>.</li>
      <li>Move away from the animal. Don't try to catch or kill it.</li>
    </ol>
    <p><strong>Snake or lizard bite:</strong> keep the person calm and still, with the bitten arm or leg kept still. Take off rings, watches and tight clothing before it swells. Cover the bite with a clean, dry bandage.
      <strong>Do not</strong> cut the bite, suck out venom, or use a tourniquet or ice. No alcohol or caffeine.</p>
    <p><strong>Stingray sting:</strong> rinse the wound, then soak it in water as hot as the person can stand without scalding. A doctor should check it for pieces of the barb.</p>
  </details></div>`;

// The small "venomous" mark on Dex cards and the species page. The full
// warning with first-aid steps is lower down the species page.
const VENOM_MARK = '<span class="venom-mark" role="img" aria-label="Venomous" title="Venomous">⚠<b>Venomous</b></span>';

// Safety marks shown on a guess *before* the user saves it, because the
// moment that matters is when they are still standing near the animal.
function flagsHtml(sp) {
  return (sp.venomous ? '<span class="flag warn">Venomous</span>' : "")
    + (sp.danger ? `<span class="flag warn">${esc(sp.danger.label)}</span>` : "")
    + (sp.protected ? '<span class="flag shield">Protected</span>' : "");
}

// The safety warning for an animal: the venom one, or the one from the
// server's danger list (alligators, bears, rabies carriers... see
// app/danger.py), with its steps folded underneath. "" if neither applies.
function safetyHtml(sp) {
  if (sp.venomous) return VENOM_HTML;
  if (!sp.danger) return "";
  return `<div class="note warn">${esc(sp.danger.say)}
    <details class="first-aid">
      <summary>Staying safe</summary>
      <ol>${sp.danger.steps.map((step) => `<li>${esc(step)}</li>`).join("")}</ol>
    </details></div>`;
}

function guessHtml(guess, top) {
  const percent = Math.round(guess.confidence * 100);
  return `<button type="button" class="guess${top ? " top" : ""}" data-species="${esc(guess.species_id)}" aria-pressed="false">
    ${artHtml(guess)}
    <div class="guess-text">
      <strong>${esc(guess.common_name)}</strong>
      <em>${esc(guess.scientific_name)}</em>
      <div class="match">${tierHtml(guess.tier)}<span>${percent}% match</span>${flagsHtml(guess)}</div>
    </div>
    <span class="pick">${TICK_SVG}</span></button>`;
}

// The guess sheet works in two steps: tap a row to choose it, then press Save.
// Saving is permanent (XP, stamps, the Dex), so a stray tap with one hand
// should only ever *select*, never save.
function showGuesses(data) {
  const [top, ...others] = data.guesses;
  const unsure = top.confidence < LOW_MATCH;
  const where = data.region ? ` in the ${esc(data.region.name)}` : "";
  const photo = state.lastPhotoUrl
    ? `<div class="sheet-photo"><div class="art photo"><img src="${esc(state.lastPhotoUrl)}" alt="Your photo"></div></div>` : "";
  openSheet(`
    <div class="sheet-head">
      <div>
        <h3 class="sheet-title">Is this what you saw?</h3>
        <p class="sheet-sub">${unsure ? "We're not sure about this one" : "The closest match"}${where}. Pick the animal in your photo, then save it.</p>
      </div>
      ${photo}
    </div>
    ${unsure ? '<p class="note tip">None of these is a strong match. A closer or clearer photo usually helps.</p>' : ""}
    ${guessHtml(top, true)}
    ${others.length ? '<p class="sec">Or possibly</p>' + others.map((g) => guessHtml(g, false)).join("") : ""}
    <div id="pick-note"></div>
    <p class="form-error" id="save-error" role="alert"></p>
    <div class="row sheet-actions">
      <button type="button" class="btn" id="none-btn">Retake</button>
      <button type="button" class="btn primary" id="save-btn" disabled>Save to my Dex</button>
    </div>`, { onClose: resetCamera });

  const rows = [...$("sheet").querySelectorAll(".guess")];
  const saveButton = $("save-btn");
  let chosen = null, saving = false;

  function choose(speciesId) {
    chosen = data.guesses.find((g) => g.species_id === speciesId) || null;
    rows.forEach((row) => {
      const on = row.dataset.species === speciesId;
      row.classList.toggle("sel", on);
      row.setAttribute("aria-pressed", String(on));
    });
    saveButton.disabled = !chosen;
    $("save-error").textContent = "";
    // Repeat the safety note next to the Save button for the chosen animal.
    $("pick-note").innerHTML = !chosen ? ""
      : safetyHtml(chosen)
        + (chosen.protected ? '<p class="note shield">Protected species. Its exact spot will not be saved.</p>' : "");
  }

  rows.forEach((row) => row.addEventListener("click", () => { if (!saving) choose(row.dataset.species); }));
  if (!unsure) choose(top.species_id);
  $("none-btn").addEventListener("click", () => { if (!saving) closeSheet(); });

  saveButton.addEventListener("click", async () => {
    if (!chosen || saving) return;  // guard against a double tap
    saving = true;
    saveButton.disabled = true;
    saveButton.textContent = "Saving…";
    let result;
    try {
      result = await api("/api/catches", { json: { pending_id: data.pending_id, species_id: chosen.species_id } });
    } catch (e) {
      result = { ok: false, data: { error: "We couldn't reach TexDex. Check your signal and try again." } };
    }
    if (result.ok) {
      openSheet.onClose = null;  // don't restart the camera underneath the new entry
      closeSheet();
      showReveal(result.data);
      return;
    }
    // Keep the sheet and the choice so the user can just press Save again.
    saving = false;
    saveButton.disabled = false;
    // The error says what to do next (try again, or retake if the photo expired).
    saveButton.textContent = "Save to my Dex";
    $("save-error").textContent = errorText(result.data.error, "That entry didn't save. Please try again.");
  });
}

/* ---------- the new journal entry shown after a catch ---------- */

function showReveal(r) {
  const sp = r.species, lvl = r.level, el = $("reveal");
  const percent = Math.round(100 * lvl.xp_into_level / lvl.xp_for_level);
  const today = new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
  el.innerHTML = `
    <p class="rv-date">${esc(today)}${r.region ? " · " + esc(r.region.name) : ""}</p>
    <div class="rv-photo">
      ${artHtml(sp, { photoUrl: state.lastPhotoUrl })}
      <span class="rv-stamp${r.is_new_species ? "" : " again"}">${r.is_new_species ? "New species" : "Seen again"}</span>
    </div>
    <div class="rv-name">
      <p class="rv-date">${dexNumber(sp.number)} · ${esc(sp.group_label)}</p>
      <h3>${esc(sp.common_name)}</h3>
      <em>${esc(sp.scientific_name)}</em>
      ${tierHtml(sp.tier)}
    </div>
    ${safetyHtml(sp)}
    ${!sp.protected ? ""
      : r.location_blurred ? '<p class="note shield">Protected species. To keep it safe, only a rough area was saved, not the exact spot.</p>'
      : '<p class="note shield">Protected species. No location was saved with this entry, so it won\'t appear on the map.</p>'}
    ${r.first_in_region ? `<p class="note tip">First ever logged in the ${esc(r.region.name)}! Your name goes in the book for this one.</p>` : ""}
    ${r.bounty_xp ? `<p class="note tip">Bounty claimed! ${r.bounty_xp} bonus XP is included below.</p>` : ""}
    <p class="rv-xp">+${r.xp} XP</p>
    <div class="rank">
      <div class="line"><span>${r.leveled_up ? "Promoted: " : ""}Level ${lvl.level}, ${esc(lvl.title)}</span><span>${lvl.xp_to_next} XP to go</span></div>
      <div class="meter"><i id="rv-bar"></i></div>
    </div>
    ${r.new_badges.length ? `<p class="sec">New stamp${r.new_badges.length > 1 ? "s" : ""}</p>
      <div class="badges">${r.new_badges.map((b) => `<div class="badge earned"><i>${ink(b.icon)}</i><span>${esc(b.name)}</span></div>`).join("")}</div>` : ""}
    <p class="foot-note">${r.species_count} species in your Dex.</p>
    <div class="row">
      <button class="btn" id="rv-dex">Open the Dex</button>
      <button class="btn primary" id="rv-more">Keep exploring</button>
    </div>`;
  el.scrollTop = 0;
  el.classList.remove("hidden");
  setTimeout(() => { const bar = $("rv-bar"); if (bar) bar.style.width = percent + "%"; }, 600);
  const done = (tab) => { el.classList.add("hidden"); el.innerHTML = ""; state.busy = false;
    $("frozen").classList.add("hidden"); $("shutter").disabled = false; switchTab(tab); };
  $("rv-dex").addEventListener("click", () => done("dex"));
  $("rv-more").addEventListener("click", () => done("camera"));
}

/* ---------- region and group tabs (shared by the Dex and the Map) ---------- */

function regionTabsHtml(regions, selected, countOf) {
  return `<button class="tab${selected ? "" : " on"}" data-region="">All Texas</button>` +
    regions.map((r) => `<button class="tab${r.code === selected ? " on" : ""}" data-region="${esc(r.code)}" style="--c:${esc(r.color)}">
      <i class="sw"></i>${esc(r.name)} <small>${esc(countOf(r))}</small></button>`).join("");
}

function wireStrip(stripId, attribute, onPick) {
  const strip = $(stripId);
  strip.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => onPick(b.dataset[attribute] || null)));
  const selected = strip.querySelector(".tab.on");
  if (selected) selected.scrollIntoView({ block: "nearest", inline: "center" });
}

/* ---------- tab 2: the Dex ---------- */

// Which list the Dex shows. "Near you" needs a known region; without one
// the Dex falls back to all of Texas.
function dexScope() {
  const d = state.dex;
  if (d.scope === "region" && d.region) return "region";
  if (d.scope === "all") return "all";
  return state.here ? "near" : "all";
}

async function loadDex() {
  const d = state.dex, scope = dexScope();
  const query = new URLSearchParams();
  if (scope === "near") { query.set("region", state.here.code); query.set("season", "now"); }
  if (scope === "region") query.set("region", d.region);
  if (d.group) query.set("group", d.group);
  const [dex, status, bounties] = await Promise.all([api("/api/dex?" + query), api("/api/status"), api("/api/bounties")]);
  if (!dex.ok) return;
  if (bounties.ok) renderBounties(bounties.data);
  loadStillToFind();
  if (dex.data.season) state.season = dex.data.season;
  $("demo-note").classList.toggle("hidden", !status.data.demo_data);
  renderDex(dex.data, scope);
}

// This month's three bounty species, above the Dex list. Tapping one opens
// its species page, which says where and when to look for it.
function renderBounties(data) {
  const box = $("bounties");
  box.classList.toggle("hidden", !data.bounties.length);
  box.innerHTML = `
    <p class="sec">${esc(data.month)} bounties <small>bonus XP, once each this month</small></p>
    <div class="bounty-row">${data.bounties.map((b) => `
      <button type="button" class="bounty${b.claimed ? " claimed" : ""}" data-species="${esc(b.species_id)}">
        ${artHtml(b)}
        <span class="nm">${esc(b.common_name)}</span>
        ${tierHtml(b.tier)}
        <span class="bonus">${b.claimed ? "Claimed ✓" : `+${b.bonus_xp} XP`}</span>
      </button>`).join("")}</div>`;
  box.querySelectorAll(".bounty").forEach((el) => el.addEventListener("click", () => openSpecies(el.dataset.species)));
}

// "Still to find near you": only when we know which region you're in.
async function loadStillToFind() {
  const box = $("to-find");
  if (!state.here) { box.classList.add("hidden"); return; }
  const result = await api("/api/still-to-find?region=" + encodeURIComponent(state.here.code));
  if (!result.ok || !result.data.species.length) { box.classList.add("hidden"); return; }
  const d = result.data;
  box.classList.remove("hidden");
  box.innerHTML = `
    <p class="sec">Still to find near you <small>commonest in the ${esc(d.region.name)} this ${esc(d.season)}</small></p>
    <div class="find-row">${d.species.map((sp) => `
      <button type="button" class="find" data-species="${esc(sp.species_id)}">
        ${artHtml(sp)}<span class="nm">${esc(sp.common_name)}</span>${tierHtml(sp.tier)}
      </button>`).join("")}</div>`;
  box.querySelectorAll(".find").forEach((el) => el.addEventListener("click", () => openSpecies(el.dataset.species)));
}

function renderDex(data, scope) {
  const d = state.dex;
  $("dex-tally").innerHTML = `<b>${data.caught}</b> / ${data.total}<br>found`;
  $("dex-sub").textContent = "Every Texas animal in the journal";

  const code = scope === "near" ? state.here.code : scope === "region" ? d.region : null;
  const region = data.regions.find((r) => r.code === code);
  const found = data.entries.filter((e) => e.caught).length;
  const shown = data.entries.length;

  // One button says where the list is looking; the full region list lives
  // behind it instead of in a 14-tab strip.
  $("scope-btn").innerHTML = `<span class="scope-label">${scope === "near" ? "Near you" : "Showing"}</span>
    ${region ? `<i class="sw" style="--c:${esc(region.color)}"></i>${esc(region.name)}` : "All of Texas"}
    <span class="scope-change">Change</span>`;

  if (scope === "near") {
    $("region-name").textContent = `Likely near you this ${data.season}`;
    $("region-blurb").textContent = `${shown} animals are recorded in the ${region ? region.name : "area"} in ${data.season}, most common first. You've found ${found}.`;
  } else if (scope === "region") {
    $("region-name").textContent = region ? region.name : "Region";
    $("region-blurb").textContent = `${region && region.blurb ? region.blurb + ". " : ""}You've found ${found} of the ${shown} here.`;
  } else {
    $("region-name").textContent = "All of Texas";
    $("region-blurb").textContent = d.group ? `You've found ${found} of the ${shown} shown here.`
      : state.here ? "Tap any animal to see where and when it lives."
      : "Turn on location to see what lives near you this season.";
  }

  $("group-tabs").innerHTML =
    `<button class="tab${d.group ? "" : " on"}" data-group="">All animals</button>` +
    data.groups.map((g) => `<button class="tab${g.key === d.group ? " on" : ""}" data-group="${esc(g.key)}">
      ${esc(g.label)} <small>${g.caught}/${g.total}</small></button>`).join("");
  wireStrip("group-tabs", "group", (key) => { d.group = key === d.group ? null : key; loadDex(); });

  d.data = data;
  d.page = 0;
  drawDexGrid();
  renderDex.regions = data.regions;
}

// Sorting and searching happen here in the browser, on the list the server
// already sent, so typing in the search box is instant. "Suggested" puts the
// species you have caught first, then everything else in the server's order
// (most common first when looking near you, else by Dex number). Ties in
// every sort fall back to the Dex number, so the order never jumps around.
const RARITY_ORDER = ["common", "uncommon", "rare", "very_rare"];
const DEX_SORTS = {
  name: (a, b) => a.common_name.localeCompare(b.common_name),
  number: (a, b) => a.number - b.number,
  rarity: (a, b) => RARITY_ORDER.indexOf(a.tier) - RARITY_ORDER.indexOf(b.tier),
  type: (a, b) => a.group_label.localeCompare(b.group_label),
};
// What the direction button says for each sort, so "ascending" means
// something concrete.
const DIR_LABEL = {
  "": ["Yours first", "Yours last"], name: ["A→Z", "Z→A"], number: ["1→9", "9→1"],
  rarity: ["Common first", "Rarest first"], type: ["A→Z", "Z→A"],
};

function drawDexGrid() {
  const d = state.dex, data = d.data;
  if (!data) return;
  const q = d.search.trim().toLowerCase();
  let list = q ? data.entries.filter((e) => e.common_name.toLowerCase().includes(q)
    || e.scientific_name.toLowerCase().includes(q)) : [...data.entries];
  if (d.sort) list.sort((a, b) => DEX_SORTS[d.sort](a, b) || a.number - b.number);
  // Suggested: caught species first. filter() keeps the server's order
  // inside each half.
  else list = [...list.filter((e) => e.caught), ...list.filter((e) => !e.caught)];
  if (d.desc) list.reverse();
  // Only one page of cards is drawn at a time. Drawing all ~1,500 at once
  // took a phone 1.5-2 seconds on every search or sort; 100 takes a fraction.
  const pages = Math.max(1, Math.ceil(list.length / DEX_PAGE_SIZE));
  d.page = Math.min(d.page, pages - 1);
  const total = list.length;
  list = list.slice(d.page * DEX_PAGE_SIZE, (d.page + 1) * DEX_PAGE_SIZE);
  const [up, down] = DIR_LABEL[d.sort];
  $("dex-dir").textContent = d.desc ? down : up;
  $("dex-dir").setAttribute("aria-label", `${d.desc ? down : up}. Tap to flip.`);

  // Each tile is the card (opens the species page) plus a small "i" button
  // beside it (a button can't sit inside another button). Only this month's
  // bounty bonus goes on the card face; the normal XP is on the species page.
  $("dex-grid").innerHTML = list.length ? list.map((e) => `
    <div class="card-wrap">
    <button class="card${e.caught ? " caught" : ""}${e.first_region ? " framed" : ""}" data-tier="${esc(e.tier)}" data-species="${esc(e.species_id)}"
      ${e.first_region ? `style="--rc:${esc(e.first_region.color)}" title="First caught in the ${esc(e.first_region.name)}"` : ""}>
      <span class="num"><span>${dexNumber(e.number)}</span><i>${TIER_LABEL[e.tier] || ""}</i></span>
      ${artHtml(e, { photoUrl: e.caught ? "/api/photos/" + e.photo_id : null, blank: true })}
      <span class="nm">${esc(e.common_name)}</span>
      ${e.venomous || e.bonus_xp ? `<span class="card-marks">${e.venomous ? VENOM_MARK : ""}${e.bonus_xp ? `<span class="bonus-tag">+${e.bonus_xp} bonus</span>` : ""}</span>` : ""}
    </button>
    <button type="button" class="info-btn" data-species="${esc(e.species_id)}" aria-label="About the ${esc(e.common_name)}">i</button>
    </div>`).join("")
    : `<p class="empty">${q ? `No animal here matches "${esc(d.search.trim())}".`
      : d.group ? "None of this group here. Try All animals." : "Nothing recorded here yet. Try All of Texas."}</p>`;
  $("dex-grid").querySelectorAll(".card").forEach((c) => c.addEventListener("click", () => openSpecies(c.dataset.species)));
  $("dex-grid").querySelectorAll(".info-btn").forEach(wireInfo);
  drawPager("dex-pager-top", pages, total);
  drawPager("dex-pager", pages, total);
}

// Page controls, above and below the cards: arrows for the next or previous
// page, and a drop-down of every page number to jump straight to, say, page 8.
// Hidden when everything fits on one page.
const DEX_PAGE_SIZE = 100;
function drawPager(id, pages, total) {
  const box = $(id), page = state.dex.page;
  box.classList.toggle("hidden", pages < 2);
  if (pages < 2) return void (box.innerHTML = "");
  const first = page * DEX_PAGE_SIZE + 1, last = Math.min(total, (page + 1) * DEX_PAGE_SIZE);
  box.innerHTML = `
    <button type="button" class="btn page-prev" aria-label="Previous page"${page === 0 ? " disabled" : ""}>‹</button>
    <select class="page-pick" aria-label="Go to page">${Array.from({ length: pages }, (_, i) =>
      `<option value="${i}"${i === page ? " selected" : ""}>Page ${i + 1} of ${pages}</option>`).join("")}</select>
    <button type="button" class="btn page-next" aria-label="Next page"${page === pages - 1 ? " disabled" : ""}>›</button>
    <span class="page-range">${first}–${last} of ${total}</span>`;
  const go = (n) => {
    state.dex.page = n;
    drawDexGrid();
    $("dex-pager-top").scrollIntoView({ block: "start" });  // new page starts at its top
  };
  box.querySelector(".page-prev").addEventListener("click", () => go(page - 1));
  box.querySelector(".page-next").addEventListener("click", () => go(page + 1));
  box.querySelector(".page-pick").addEventListener("change", (event) => go(Number(event.target.value)));
}

// Any change to the search or sort starts again from page 1. Search waits
// until typing pauses for a moment, so the list is redrawn once per word
// instead of once per letter.
let searchTimer = null;
$("dex-search").addEventListener("input", (event) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { state.dex.search = event.target.value; state.dex.page = 0; drawDexGrid(); }, 200);
});
$("dex-sort").addEventListener("change", (event) => { state.dex.sort = event.target.value; state.dex.page = 0; drawDexGrid(); });
$("dex-dir").addEventListener("click", () => { state.dex.desc = !state.dex.desc; state.dex.page = 0; drawDexGrid(); });

// The region picker: "near you", all of Texas, then every region by name.
function openScopePicker() {
  const d = state.dex, scope = dexScope(), regions = renderDex.regions || [];
  const row = (attrs, on, body) => `<button type="button" class="pick-row${on ? " on" : ""}" ${attrs}>${body}</button>`;
  openSheet(`
    <h3 class="sheet-title">Where to look</h3>
    <p class="sheet-sub">Pick a region of Texas, or see everything.</p>
    ${state.here
      ? row('data-scope="near"', scope === "near", `<strong>Near you</strong><small>${esc(state.here.name)}, this season</small>`)
      : row('data-scope="near" disabled', false, `<strong>Near you</strong><small>Turn on location to use this</small>`)}
    ${row('data-scope="all"', scope === "all", `<strong>All of Texas</strong><small>Every animal in the journal</small>`)}
    <p class="sec">Regions</p>
    ${regions.map((r) => row(`data-scope="region" data-region="${esc(r.code)}"`, scope === "region" && d.region === r.code,
      `<i class="sw" style="--c:${esc(r.color)}"></i><strong>${esc(r.name)}</strong><small>${r.blurb ? esc(r.blurb) + " · " : ""}${r.caught} of ${r.total} found</small>`)).join("")}`);
  $("sheet").querySelectorAll(".pick-row:not([disabled])").forEach((b) => b.addEventListener("click", () => {
    d.scope = b.dataset.scope;
    d.region = b.dataset.region || null;
    closeSheet();
    loadDex();
  }));
}
$("scope-btn").addEventListener("click", openScopePicker);

// Personal notes: one box per photo of this species, newest first. Notes
// are private (the server never sends them to anyone else) and are the only
// part of an entry that can be edited.
function notesHtml(sp) {
  return `<p class="sec">Your notes</p>` + sp.catches.map((c) => `
    <div class="entry-note" data-catch="${c.catch_id}">
      <label class="entry-meta" for="note-${c.catch_id}">${shortDate(c.caught_at)}${c.region ? " · " + esc(c.region.name) : ""}</label>
      <textarea id="note-${c.catch_id}" rows="2" maxlength="${sp.notes_max}"
        placeholder="What was it doing? Weather, place, who you were with…">${esc(c.notes)}</textarea>
      <div class="note-actions"><span class="note-status" aria-live="polite"></span>
        <button type="button" class="btn plain del-photo">Delete photo</button>
        <button type="button" class="btn save-note" disabled>Save note</button></div>
    </div>`).join("");
}

function wireNotes() {
  $("sheet").querySelectorAll(".entry-note").forEach((box) => {
    const text = box.querySelector("textarea"), button = box.querySelector(".save-note");
    const status = box.querySelector(".note-status");
    let saved = text.value;
    // Save is only enabled when there is something new to save.
    text.addEventListener("input", () => { button.disabled = text.value.trim() === saved.trim(); status.textContent = ""; });
    // Deleting asks first; XP, badges and the rest then follow from the
    // photos that remain, so the page and profile are simply reloaded.
    box.querySelector(".del-photo").addEventListener("click", async () => {
      if (!window.confirm("Delete this photo and its note? The XP it earned goes too. This can't be undone.")) return;
      const result = await api(`/api/catches/${box.dataset.catch}`, { method: "DELETE" }).catch(() => ({ ok: false, data: {} }));
      if (!result.ok) return void (status.textContent = errorText(result.data.error, "Didn't delete. Try again."));
      toast("Photo deleted.");
      openSpecies(wireNotes.speciesId);
      loadDex();
    });
    button.addEventListener("click", async () => {
      button.disabled = true;
      const result = await api(`/api/catches/${box.dataset.catch}/notes`, { method: "PUT", json: { notes: text.value } })
        .catch(() => ({ ok: false, data: {} }));
      if (result.ok) { saved = result.data.notes; text.value = saved; status.textContent = "Saved"; }
      else { button.disabled = false; status.textContent = errorText(result.data.error, "Didn't save. Try again."); }
    });
  });
}

/* ---------- comparing two species ----------
   Step 1 picks the second animal (search by name; with no search, the same
   animal group, since look-alikes are what people want to compare).
   Step 2 shows both side by side, using /api/compare. */

async function openComparePicker(a) {
  if (!state.allSpecies) {
    const result = await api("/api/dex");  // no filters = every species
    if (!result.ok) return;
    state.allSpecies = result.data.entries;
  }
  openSheet(`
    <h3 class="sheet-title">Compare with…</h3>
    <p class="sheet-sub">Pick an animal to set beside the ${esc(a.common_name)}.</p>
    <input id="cmp-search" type="search" placeholder="Search by name" autocomplete="off" aria-label="Search by name">
    <div id="cmp-list"></div>
    <div class="row"><button class="btn" id="cmp-back">Back</button></div>`);
  const draw = () => {
    const q = $("cmp-search").value.trim().toLowerCase();
    const pool = state.allSpecies.filter((e) => e.species_id !== a.species_id);
    const hits = q
      ? pool.filter((e) => e.common_name.toLowerCase().includes(q) || e.scientific_name.toLowerCase().includes(q))
      : pool.filter((e) => e.group === a.group);
    // At most 40 rows: enough to scroll, few enough to draw instantly.
    $("cmp-list").innerHTML = hits.slice(0, 40).map((e) => `
      <button type="button" class="pick-row" data-species="${esc(e.species_id)}">
        ${ink(e.icon)}<strong>${esc(e.common_name)}</strong>
        <small>${dexNumber(e.number)} · ${esc(e.scientific_name)}</small></button>`).join("")
      || '<p class="muted">No animal matches that name.</p>';
    $("cmp-list").querySelectorAll(".pick-row").forEach((b) =>
      b.addEventListener("click", () => openCompare(a.species_id, b.dataset.species)));
  };
  $("cmp-search").addEventListener("input", draw);
  $("cmp-back").addEventListener("click", () => openSpecies(a.species_id));
  draw();
}

async function openCompare(aId, bId) {
  const result = await api(`/api/compare?a=${encodeURIComponent(aId)}&b=${encodeURIComponent(bId)}`);
  if (!result.ok) return;
  const { a, b, regions, shared_regions: shared } = result.data;
  const side = (sp, mark) => `
    <div class="cmp-side">
      <span class="cmp-mark">${mark}</span>
      ${artHtml(sp, { blank: true })}
      <strong>${esc(sp.common_name)}</strong>
      <em>${esc(sp.scientific_name)}</em>
      ${tierHtml(sp.tier)}
      <small>${esc(sp.group_label)}</small>
      <small>${sp.catch_count ? `You've photographed it ${sp.catch_count}×` : "Not found yet"}</small>
      <div>${flagsHtml(sp)}</div>
    </div>`;
  // Same letters and colours as the species page, so it reads the same way.
  const cells = (seasons) => SEASONS.map(([key, , name]) => seasons[key]
    ? `<i data-tier="${esc(seasons[key])}" role="img" aria-label="${name}: ${TIER_LABEL[seasons[key]]}">${TIER_SHORT[seasons[key]]}</i>`
    : `<i role="img" aria-label="${name}: no records">–</i>`).join("");
  const rows = regions.map((r) => `
    <div class="cmp-region" style="--c:${esc(r.color)}"><i class="sw"></i><span>${esc(r.name)}</span>
      <div class="cmp-pair"><div class="seasons"><b>1</b>${cells(r.a)}</div><div class="seasons"><b>2</b>${cells(r.b)}</div></div>
    </div>`).join("");
  openSheet(`
    <h3 class="sheet-title">Side by side</h3>
    <div class="cmp">${side(a, "1")}${side(b, "2")}</div>
    <p class="note">${a.group === b.group ? "Same animal group. " : ""}${shared
      ? `They share ${shared} region${shared > 1 ? "s" : ""}.` : "They don't share any region."}</p>
    <p class="sec">Where and when</p>
    <div class="where where-head" aria-hidden="true"><i class="sw"></i><span></span>
      <div class="seasons"><b></b>${SEASONS.map(([key, , name]) => `<i${key === state.season ? ' class="now"' : ""}>${name}</i>`).join("")}</div></div>
    ${rows || '<p class="muted">No region records for either.</p>'}
    <div class="row"><button class="btn" id="cmp-other">Pick another</button><button class="btn" id="cmp-close">Close</button></div>`);
  $("cmp-close").addEventListener("click", closeSheet);
  $("cmp-other").addEventListener("click", () => openComparePicker(a));
}

/* ---------- the "i" popover on Dex tiles ----------
   Hover (mouse) or tap (phone) shows the common and Latin names, the group and
   the short description. The text is fetched once per species and kept. */

const infoCache = {};

async function speciesInfo(speciesId) {
  if (!infoCache[speciesId]) {
    const result = await api("/api/species/" + encodeURIComponent(speciesId));
    if (!result.ok) return null;
    infoCache[speciesId] = result.data;
  }
  return infoCache[speciesId];
}

function wireInfo(button) {
  const show = async () => {
    const sp = await speciesInfo(button.dataset.species);
    if (!sp) return;
    const pop = $("info-pop");
    pop.innerHTML = `<strong>${esc(sp.common_name)}</strong>
      <em>${esc(sp.scientific_name)}</em>
      <small>${esc(sp.group_label)}</small>
      ${sp.description ? `<p>${esc(sp.description)}</p>` : ""}`;
    // Place it under the button (or above, if there's no room below),
    // kept inside the screen.
    const box = button.getBoundingClientRect();
    pop.classList.remove("hidden");
    const left = Math.min(Math.max(8, box.right - pop.offsetWidth), window.innerWidth - pop.offsetWidth - 8);
    const below = box.bottom + 6 + pop.offsetHeight <= window.innerHeight - 70;  // 70: the tab bar
    pop.style.left = left + "px";
    pop.style.top = (below ? box.bottom + 6 : Math.max(8, box.top - 6 - pop.offsetHeight)) + "px";
    pop.dataset.for = button.dataset.species;
  };
  const hide = () => $("info-pop").classList.add("hidden");
  button.addEventListener("mouseenter", show);
  button.addEventListener("mouseleave", hide);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    const pop = $("info-pop");
    if (!pop.classList.contains("hidden") && pop.dataset.for === button.dataset.species) hide();
    else show();
  });
}
// Tapping anywhere else, or scrolling, closes it.
document.addEventListener("click", (event) => {
  if (!event.target.closest("#info-pop, .info-btn")) $("info-pop").classList.add("hidden");
});
document.addEventListener("scroll", () => $("info-pop").classList.add("hidden"), true);

async function openSpecies(speciesId) {
  const result = await api("/api/species/" + encodeURIComponent(speciesId));
  if (!result.ok) return;
  const sp = result.data, caught = sp.catches.length > 0;
  // Each season cell shows the tier as letters (C, U, R, VR) as well as its
  // ink colour, so it reads without colour vision and without a hover
  // tooltip (phones have no hover). A dash means no records that season.
  const cell = ([key, , name]) => (tier) => tier
    ? `<i data-tier="${esc(tier)}" role="img" aria-label="${name}: ${TIER_LABEL[tier]}">${TIER_SHORT[tier]}</i>`
    : `<i role="img" aria-label="${name}: no records">–</i>`;
  // Your own region goes first, and this season's column is marked, so the
  // answer to "could I see it here, now?" is the first thing you read.
  const hereCode = state.here ? state.here.code : null;
  const regions = [...sp.regions].sort((a, b) => (b.code === hereCode) - (a.code === hereCode));
  const where = regions.map((r) => `
    <div class="where${r.code === hereCode ? " here" : ""}" style="--c:${esc(r.color)}"><i class="sw"></i><span>${esc(r.name)}${r.code === hereCode ? " <small>(near you)</small>" : ""}</span>
      <div class="seasons">${SEASONS.map((s) => cell(s)(r.seasons[s[0]])).join("")}</div>
    </div>`).join("");
  const seasonHead = `<div class="where where-head" aria-hidden="true"><i class="sw"></i><span></span>
    <div class="seasons">${SEASONS.map(([key, , name]) => `<i${key === state.season ? ' class="now"' : ""}>${name}</i>`).join("")}</div></div>`;
  const seasonKey = `<p class="season-key">${Object.keys(TIER_LABEL).map((t) =>
    `<span><i data-tier="${t}" aria-hidden="true">${TIER_SHORT[t]}</i>${TIER_LABEL[t]}</span>`).join("")}
    <span><i aria-hidden="true">–</i>No records</span></p>`;
  openSheet(`
    <div class="sp-hero">
      ${artHtml(sp, { photoUrl: caught ? "/api/photos/" + sp.catches[0].catch_id : null, blank: true })}
      <div>
        <div class="num">${dexNumber(sp.number)}</div>
        <h3>${esc(sp.common_name)}</h3>
        <em>${esc(sp.scientific_name)}</em>
        <div class="hero-marks">${tierHtml(sp.tier)}${sp.venomous ? VENOM_MARK : ""}</div>
        <p class="facts">${esc(sp.group_label)}</p>
        <p class="xp-line">${sp.xp} XP${sp.bonus_xp ? ` <span class="bonus-tag">+${sp.bonus_xp} bonus this month</span>` : ""}
          <small>${caught ? "for another photo" : "for your first photo"}, at its usual rarity</small></p>
      </div>
    </div>
    ${sp.description ? `<p class="about">${esc(sp.description)}</p>` : ""}
    ${sp.fun_fact ? `<p class="fun-fact"><b>Fun fact</b> ${esc(sp.fun_fact)}</p>` : ""}
    ${safetyHtml(sp)}
    ${sp.protected ? '<p class="note shield">Protected in Texas. Where it was photographed is only ever shown as a rough area.</p>' : ""}
    <p class="note">${caught
      ? `Photographed ${sp.catches.length} time${sp.catches.length > 1 ? "s" : ""}. First on ${shortDate(sp.catches[sp.catches.length - 1].caught_at)}.`
      : "Not found yet. The regions and seasons below say where to look."}</p>
    ${caught ? notesHtml(sp) : ""}
    ${sp.first_logged.length ? `<p class="sec">First logged</p>
      <ul class="firsts">${sp.first_logged.map((f) => `<li><i class="sw" style="--c:${esc(f.region.color)}"></i>
        <span><strong>${esc(f.region.name)}</strong><small>${f.you ? "by you" : "by @" + esc(f.username)}, ${shortDate(f.date)}</small></span></li>`).join("")}</ul>` : ""}
    <p class="sec">Where and when it lives</p>
    ${where ? seasonKey + seasonHead + where : '<p class="muted">No region records yet.</p>'}
    ${sp.related.length ? `<p class="sec">Related species</p>
      <div class="related">${sp.related.map((r) => `<button type="button" class="pick-row" data-species="${esc(r.species_id)}">
        ${ink(r.icon)}<strong>${esc(r.common_name)}</strong><small>${esc(r.why)} · <em>${esc(r.scientific_name)}</em></small></button>`).join("")}</div>` : ""}
    <div class="row"><button class="btn" id="sp-compare">Compare</button><button class="btn" id="sp-close">Close</button></div>`);
  $("sp-close").addEventListener("click", closeSheet);
  $("sp-compare").addEventListener("click", () => openComparePicker(sp));
  $("sheet").querySelectorAll(".related .pick-row").forEach((b) =>
    b.addEventListener("click", () => openSpecies(b.dataset.species)));
  wireNotes.speciesId = sp.species_id;
  wireNotes();
}

/* ---------- tab 3: the map ----------
   Every catch that had a location is a pin. Tap a region (on the map or in
   the tabs) to zoom in and see only the photos taken there. */

async function loadMap() {
  const [map, dex] = await Promise.all([api("/api/map"), api("/api/dex")]);
  if (!map.ok || !dex.ok) return;
  state.map.data = map.data;
  state.map.regions = dex.data.regions;
  renderMap();
}

function pickRegion(code) {
  state.map.region = code === state.map.region ? null : code;
  state.map.pin = null;
  renderMap();
}

// The rectangle of the drawing to show: all of Texas, or one region with a margin.
function mapView(map, regionCode) {
  const whole = [-10, -10, map.width + 20, map.height + 20];
  const shape = map.regions.find((r) => r.code === regionCode);
  if (!shape || !shape.bbox) return whole;
  const [x0, y0, x1, y1] = shape.bbox;
  // Keep at least a quarter of the map in view so tiny regions aren't a blur of pixels.
  let w = Math.max(x1 - x0, map.width / 4) * 1.3, h = Math.max(y1 - y0, map.height / 4) * 1.3;
  // Keep the same shape as the full map, so the map box doesn't change height when zooming.
  const shapeOfMap = whole[2] / whole[3];
  if (w / h > shapeOfMap) h = w / shapeOfMap; else w = h * shapeOfMap;
  return [(x0 + x1) / 2 - w / 2, (y0 + y1) / 2 - h / 2, w, h];
}

function renderMap() {
  const m = state.map, map = m.data, box = $("map-box");
  const info = m.regions.find((r) => r.code === m.region);
  if (!map.available) {
    // Setup steps for developers live in the README, not on screen.
    box.innerHTML = '<p class="map-empty">The map isn\'t ready yet. Your photos are still saved and will appear here once it is.</p>';
    $("map-regions").innerHTML = $("map-list").innerHTML = "";
    return;
  }
  const colour = Object.fromEntries(m.regions.map((r) => [r.code, r.color]));
  const shown = map.pins.map((p, i) => ({ ...p, i })).filter((p) => !m.region || p.region === m.region);
  const view = mapView(map, m.region);
  const r = view[2] * 0.01;  // pin size follows the zoom, so pins look the same size on screen

  // clip-path cuts every region off at the Texas outline, because the EPA
  // shapes carry on into neighbouring states.
  box.innerHTML = `
    <svg viewBox="${(m.view || view).join(" ")}" class="tx${m.region ? " zoomed" : ""}" aria-hidden="true" focusable="false">
      <defs><clipPath id="tx-clip"><path d="${map.outline}"/></clipPath></defs>
      <g clip-path="url(#tx-clip)">
        ${map.regions.map((s) => `<path class="rg${s.code === m.region ? " on" : ""}" data-region="${esc(s.code)}" fill="${esc(colour[s.code] || "#b9a878")}" d="${s.path}"/>`).join("")}
      </g>
      <path class="outline" d="${map.outline}"/>
      ${m.region ? "" : map.regions.filter((s) => s.label).map((s) => `<text class="lbl" x="${s.label[0]}" y="${s.label[1] + 9}" font-size="26">${esc(s.code)}</text>`).join("")}
      ${shown.map((p) => `<g class="pin${p.mine ? " mine" : ""}${p.i === m.pin ? " sel" : ""}" data-pin="${p.i}">
        ${p.approximate ? `<circle class="halo" cx="${p.x}" cy="${p.y}" r="${r * 3.2}"/>` : ""}
        <circle cx="${p.x}" cy="${p.y}" r="${p.mine ? r : r * 0.8}"/></g>`).join("")}
    </svg>
    <svg class="compass" viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="22" r="13" fill="none" stroke="#2b2620"/><path d="M20 9l4 13h-8z" fill="#2b2620"/><path d="M20 35l-4-13h8z" fill="none" stroke="#2b2620"/><text x="20" y="7" font-size="8" text-anchor="middle" font-family="monospace">N</text></svg>
    ${colour.outside_land ? `<button class="gulf-btn${m.region === "outside_land" ? " on" : ""}" data-region="outside_land">Gulf waters</button>` : ""}`;
  // The drawing is hidden from screen readers and skipped by Tab: the region
  // strip above and the photo list below are the same choices as real buttons.
  const svg = box.querySelector("svg.tx");
  zoomTo(svg, view);
  // Pins are drawn about 7 px wide on a phone, far smaller than a fingertip,
  // so a tap aimed at one usually landed on the region under it and zoomed
  // instead. Now any tap on the map first looks for the nearest pin within
  // PIN_REACH screen pixels (a fingertip's radius); only if there is none
  // does it count as a tap on the region. Nearest wins, so pins close
  // together still each get picked.
  svg.addEventListener("click", (event) => {
    const toScreen = svg.getScreenCTM();
    let best = null, bestDist = PIN_REACH;
    for (const p of shown) {
      const s = new DOMPoint(p.x, p.y).matrixTransform(toScreen);
      const dist = Math.hypot(s.x - event.clientX, s.y - event.clientY);
      if (dist <= bestDist) { best = p; bestDist = dist; }
    }
    if (best) return openPin(best.i);
    const region = event.target.closest("[data-region]");
    if (region) pickRegion(region.dataset.region);
  });
  box.querySelectorAll("button[data-region]").forEach((el) => el.addEventListener("click", () => pickRegion(el.dataset.region)));

  const pinsIn = (code) => map.pins.filter((p) => p.region === code).length;
  $("map-regions").innerHTML = regionTabsHtml(m.regions, m.region, (reg) => pinsIn(reg.code) || "");
  wireStrip("map-regions", "region", (code) => { if (code) pickRegion(code); else { m.region = null; m.pin = null; renderMap(); } });

  const mine = shown.filter((p) => p.mine).length;
  $("map-region-name").textContent = info ? info.name : "All of Texas";
  $("map-region-blurb").textContent = (info ? info.blurb + ". " : "Tap a region to see the photos taken there. ") +
    (shown.length ? `${shown.length} photo${shown.length > 1 ? "s" : ""} pinned, ${mine} of them yours.` : "No photos pinned here yet.");

  $("map-list").innerHTML = shown.map((p) => `
    <button class="entry${p.i === m.pin ? " sel" : ""}" data-pin="${p.i}">
      ${artHtml(p, { photoUrl: p.catch_id ? "/api/photos/" + p.catch_id : null })}
      <span><strong>${esc(p.common_name)}</strong><small>${shortDate(p.date)} · ${p.mine ? "your photo" : "another ranger"}${p.approximate ? " · rough area" : ""}</small></span>
      ${tierHtml(p.tier)}
    </button>`).join("");
  $("map-list").querySelectorAll(".entry").forEach((el) => el.addEventListener("click", () => openPin(Number(el.dataset.pin))));
}

// How close (in screen pixels) a tap must be to a pin to pick it: half of
// the 44 px minimum touch target that phone guidelines recommend.
const PIN_REACH = 22;

// Slide the map's view from where it was to the new rectangle (about a third of a second).
function zoomTo(svg, target) {
  const from = state.map.view || target, start = Date.now();
  state.map.view = target;
  clearInterval(zoomTo.timer);
  zoomTo.timer = setInterval(() => {
    const t = Math.min(1, (Date.now() - start) / 320), ease = t * (2 - t);
    svg.setAttribute("viewBox", from.map((v, k) => v + (target[k] - v) * ease).join(" "));
    if (t === 1) clearInterval(zoomTo.timer);
  }, 16);
}

function openPin(index) {
  const m = state.map, p = m.data.pins[index];
  const region = m.regions.find((r) => r.code === p.region);
  m.pin = index;
  renderMap();
  openSheet(`
    <div class="sp-hero">
      ${artHtml(p, { photoUrl: p.catch_id ? "/api/photos/" + p.catch_id : null })}
      <div>
        <div class="num">${shortDate(p.date)}</div>
        <h3>${esc(p.common_name)}</h3>
        ${tierHtml(p.tier)}
        <p class="facts">${region ? esc(region.name) : "Texas"}<br>${p.mine ? "Your photo" : "Logged by another ranger"}</p>
      </div>
    </div>
    ${p.approximate ? '<p class="note shield">Protected species. This pin only marks a rough area about 25 km across, never the exact spot.</p>' : ""}
    <div class="row">
      <button class="btn" id="pin-species">Open in the Dex</button>
      <button class="btn primary" id="pin-close">Back to the map</button>
    </div>`, { onClose: () => { m.pin = null; if (state.tab === "map") renderMap(); } });
  $("pin-close").addEventListener("click", closeSheet);
  $("pin-species").addEventListener("click", () => { closeSheet(); openSpecies(p.species_id); });
}

/* ---------- tab 4: profile ---------- */

async function loadProfile() {
  const [profile, status] = await Promise.all([api("/api/profile"), api("/api/status")]);
  if (profile.ok) renderProfile(profile.data, status.data);
}

function renderProfile(p, status) {
  const lvl = p.level, s = p.stats;
  const percent = Math.round(100 * lvl.xp_into_level / lvl.xp_for_level);
  $("profile-body").innerHTML = `
    <div class="owner">
      <div class="seal">${sealHtml(p.user)}</div>
      <div>
        <small>This journal belongs to</small>
        <h2>${esc(p.user.display_name)}</h2>
        <p>@${esc(p.user.username)} · since ${shortDate(p.user.created_at)}</p>
      </div>
    </div>
    <button type="button" class="btn big" id="open-boards">Leaderboards${p.user.is_public ? "" : " · you're private"}</button>
    <div class="rank">
      <div class="line"><span>Level ${lvl.level}</span><b>${esc(lvl.title)}</b></div>
      <div class="meter"><i style="width:${percent}%"></i></div>
      <small>${lvl.xp} XP · ${lvl.xp_to_next} more to Level ${lvl.level + 1}</small>
    </div>
    <p class="sec">Tally</p>
    <table class="ledger">
      <tr><td>Species found</td><td>${s.species} <small>of ${s.species_total}</small></td></tr>
      <tr><td>Photos logged</td><td>${s.catches}</td></tr>
      <tr><td>Regions explored${s.catches && !s.regions ? '<br><small>Only photos with a location count</small>' : ""}</td><td>${s.regions} <small>of ${s.regions_total}</small></td></tr>
      <tr><td>Rarest find</td><td>${s.rarest ? esc(s.rarest.common_name) : "none yet"}</td></tr>
      <tr><td>Daily streak</td><td>${s.streak.current} day${s.streak.current === 1 ? "" : "s"} <small>best ${s.streak.best}</small></td></tr>
    </table>
    ${streakNudge(s.streak)}
    <p class="sec">By kind of animal</p>
    ${p.groups.map((g) => `<div class="gp">${ink(g.icon)}
      <div>${esc(g.label)}<div class="meter"><i style="width:${100 * g.caught / Math.max(1, g.total)}%"></i></div></div>
      <span>${g.caught}/${g.total}</span></div>`).join("")}
    <p class="sec">Stamps · ${p.badges.filter((b) => b.earned).length} of ${p.badges.length}</p>
    <div class="badges">${p.badges.map((b) => `<button class="badge${b.earned ? " earned" : ""}" data-hint="${esc(b.name + ": " + b.hint)}">
      <i>${ink(b.icon)}</i><span>${esc(b.name)}</span></button>`).join("")}</div>
    <p class="sec">Latest entries</p>
    ${p.recent.length ? `<div class="recent">${p.recent.map((c) => `<div class="rc">
      <div class="art photo"><img src="/api/photos/${c.catch_id}" alt="" loading="lazy"></div>
      <strong>${esc(c.common_name)}</strong><small>${shortDate(c.caught_at)} · +${c.xp} XP</small></div>`).join("")}</div>`
      : '<p class="hand muted">Nothing yet. Take your first photo on the Catch tab.</p>'}
    <div class="foot">
      <p class="foot-note">${status.fake_id ? "Demo mode: the guesses are random, not a real identification." : "Identification: BioCLIP 2, boosted by what lives in your region this month."}
        ${status.demo_data ? " Regions and rarity are illustrative until the real sighting data is in." : ""}
        Species descriptions and fun facts are adapted from Wikipedia
        (<a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noopener">CC BY-SA 4.0</a>),
        with a few from FishBase, NatureServe Explorer and iNaturalist.</p>
      <div class="row" style="margin-top:0"><button class="btn" id="edit-profile">Edit profile</button><button class="btn danger" id="logout">Log out</button></div>
    </div>`;
  $("profile-body").querySelectorAll(".badge").forEach((b) => b.addEventListener("click", () => toast(b.dataset.hint)));
  $("logout").addEventListener("click", async () => { await api("/api/logout", { method: "POST" }); showAuth(); });
  $("edit-profile").addEventListener("click", () => editProfile(p));
  $("open-boards").addEventListener("click", () => openLeaderboard());
}

// A short line under the tally: keep a live streak going, or start one.
function streakNudge(streak) {
  if (streak.today_done) return `<p class="note tip">Logged today: your streak is ${streak.current} day${streak.current === 1 ? "" : "s"}.</p>`;
  if (streak.current) return `<p class="note tip">Log something today to keep your ${streak.current}-day streak going.</p>`;
  return "";
}

// A profile's seal (an emoji stamp, picked in Edit profile).
function sealHtml(person) {
  return ink(person.avatar);
}

function editProfile(p) {
  let avatar = p.user.avatar;
  openSheet(`
    <h3 class="sheet-title">Edit profile</h3>
    <p class="sheet-sub">How the inside cover of your journal reads.</p>
    <label>This journal belongs to<input id="edit-name" maxlength="30" value="${esc(p.user.display_name)}"></label>
    <p class="sec">Seal</p>
    <div class="avatars">${p.avatars.map((a) => `<button class="${a === avatar ? "on" : ""}" data-avatar="${esc(a)}">${ink(a)}</button>`).join("")}</div>
    <p class="sec">Leaderboards</p>
    <label class="check"><input type="checkbox" id="edit-public"${p.user.is_public ? " checked" : ""}>
      <span>Show me on leaderboards<small>Others will see your name, seal, XP, species count and rarest find, overall and per region. Never your photos, notes or locations.</small></span></label>
    <div class="row"><button class="btn primary" id="edit-save">Save</button></div>
    <p class="sec">Account</p>
    <div class="row"><button class="btn" id="edit-password">Change password</button><button class="btn danger" id="edit-delete">Delete account</button></div>`);
  $("edit-password").addEventListener("click", () => changePassword(p));
  $("edit-delete").addEventListener("click", () => deleteAccount(p));
  $("sheet").querySelectorAll(".avatars button").forEach((b) => b.addEventListener("click", () => {
    avatar = b.dataset.avatar;
    $("sheet").querySelectorAll(".avatars button").forEach((x) => x.classList.toggle("on", x === b));
  }));
  $("edit-save").addEventListener("click", async () => {
    const result = await api("/api/profile", { json: { display_name: $("edit-name").value, avatar,
      is_public: $("edit-public").checked } });
    if (!result.ok) return toast(errorText(result.data.error, "Couldn't save."));
    closeSheet();
    loadProfile();
  });
}

// Delete the account and everything in it. The password is asked for, so a
// borrowed phone that's already logged in can't wipe someone's journal.
function deleteAccount(p) {
  openSheet(`
    <h3 class="sheet-title">Delete account</h3>
    <p class="note warn">This deletes @${esc(p.user.username)} for good: every photo, note, XP and badge, and your
      places on the map and leaderboards. It can't be undone.</p>
    <form id="del-form" novalidate>
      <label>Type your password to confirm<input id="del-password" type="password" autocomplete="current-password" required></label>
      <p id="del-error" class="form-error" role="alert"></p>
      <div class="row"><button type="button" class="btn" id="del-back">Keep my account</button><button class="btn danger" id="del-go">Delete everything</button></div>
    </form>`);
  $("del-back").addEventListener("click", () => editProfile(p));
  $("del-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    $("del-go").disabled = true;
    const result = await api("/api/account", { method: "DELETE", json: { password: $("del-password").value } })
      .catch(() => ({ ok: false, data: {} }));
    if (!result.ok) {
      $("del-go").disabled = false;
      return void ($("del-error").textContent = errorText(result.data.error, "Couldn't delete it. Try again."));
    }
    closeSheet();
    showAuth();
    toast("Your account and everything in it were deleted.");
  });
}

// Change password: the current one is asked for again, so someone holding
// a phone that's already logged in can't lock the owner out.
function changePassword(p) {
  openSheet(`
    <h3 class="sheet-title">Change password</h3>
    <form id="pw-form" novalidate>
      <label>Current password<input id="pw-current" type="password" autocomplete="current-password" required></label>
      <label>New password<input id="pw-new" type="password" autocomplete="new-password" minlength="8" required>
        <small class="hint">At least 8 characters. Use a made-up one for this class demo.</small></label>
      <label>New password again<input id="pw-again" type="password" autocomplete="new-password" required></label>
      <p id="pw-error" class="form-error" role="alert"></p>
      <div class="row"><button type="button" class="btn" id="pw-back">Back</button><button class="btn primary" id="pw-save">Change password</button></div>
    </form>`);
  $("pw-back").addEventListener("click", () => editProfile(p));
  $("pw-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const current = $("pw-current").value, fresh = $("pw-new").value;
    // Typos are caught here; every other rule is checked by the server too.
    if (fresh.length < 8) return void ($("pw-error").textContent = "New passwords need at least 8 characters.");
    if (fresh !== $("pw-again").value) return void ($("pw-error").textContent = "The two new passwords don't match.");
    $("pw-save").disabled = true;
    const result = await api("/api/password", { json: { current, new: fresh } }).catch(() => ({ ok: false, data: {} }));
    $("pw-save").disabled = false;
    if (!result.ok) return void ($("pw-error").textContent = errorText(result.data.error, "Couldn't change it. Try again."));
    closeSheet();
    toast("Password changed.");
  });
}

/* ---------- leaderboards ----------
   Overall or one region, ranked by XP, species or rarest find. Only public
   profiles are listed; the server never sends private ones. */

const SORT_LABEL = { xp: "XP", species: "Species", rarest: "Rarest find" };

async function openLeaderboard(region = null, sort = "xp") {
  const query = new URLSearchParams({ sort });
  if (region) query.set("region", region);
  const result = await api("/api/leaderboard?" + query);
  if (!result.ok) return;
  const b = result.data;
  const value = (e) => sort === "species" ? `${e.species} species`
    : sort === "rarest" ? (e.rarest ? `${esc(e.rarest.common_name)} · ${TIER_LABEL[e.rarest.tier]}` : "–")
    : `${e.xp} XP`;
  const row = (e) => `
    <li class="lb-row${e.you ? " you" : ""}">
      <span class="lb-rank">${e.rank}</span>
      <span class="seal tiny">${sealHtml(e)}</span>
      <span class="lb-who"><strong>${esc(e.display_name)}${e.you ? " (you)" : ""}</strong><small>@${esc(e.username)}</small></span>
      <span class="lb-val">${value(e)}</span>
    </li>`;
  const mineBelow = b.mine && b.mine.rank > b.entries.length;
  openSheet(`
    <h3 class="sheet-title">Leaderboard</h3>
    <label class="lb-where">Where
      <select id="lb-region">
        <option value="">All of Texas</option>
        ${b.regions.map((r) => `<option value="${esc(r.code)}"${b.region && b.region.code === r.code ? " selected" : ""}>${esc(r.name)}</option>`).join("")}
      </select></label>
    <div class="strip lb-sorts">${Object.entries(SORT_LABEL).map(([key, label]) =>
      `<button type="button" class="tab${key === sort ? " on" : ""}" data-sort="${key}">${label}</button>`).join("")}</div>
    ${b.region ? `<p class="sheet-sub">Only catches made in the ${esc(b.region.name)} count here.</p>` : ""}
    ${b.you_are_public ? "" : '<p class="note tip">You\'re private, so you\'re not listed. Turn on "Show me on leaderboards" in Edit profile to join.</p>'}
    ${b.entries.length ? `<ol class="lb">${b.entries.map(row).join("")}</ol>` : '<p class="muted">Nobody public has logged anything here yet.</p>'}
    ${mineBelow ? `<p class="sec">Your place</p><ol class="lb">${row(b.mine)}</ol>` : ""}
    <div class="row"><button class="btn" id="lb-close">Close</button></div>`);
  $("lb-close").addEventListener("click", closeSheet);
  $("lb-region").addEventListener("change", (event) => openLeaderboard(event.target.value || null, sort));
  $("sheet").querySelectorAll(".lb-sorts .tab").forEach((t) =>
    t.addEventListener("click", () => openLeaderboard(region, t.dataset.sort)));
}

/* ---------- start ---------- */

// Without this check a failed first request would leave every screen hidden:
// a blank page with nothing to tap.
async function boot() {
  $("boot-error").classList.add("hidden");
  let result;
  try { result = await api("/api/status"); } catch (e) { result = null; }
  if (!result || !result.ok) {
    $("boot-error").classList.remove("hidden");
    $("boot-retry").focus();
    return;
  }
  if (result.data.logged_in) enterApp(); else showAuth();
}
$("boot-retry").addEventListener("click", boot);
boot();
