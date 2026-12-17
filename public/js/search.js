// ========== LOMINII Search, Behavioral Telemetry, Map & Phone Vault ==========
function escapeSearchHtml(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

function searchResultLink(item) {
  const title = escapeSearchHtml((item && (item.title || item.url)) || "Result");
  try {
    const parsed = new URL(String((item && item.url) || ""));
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return title;
    return `<a href="${escapeSearchHtml(parsed.href)}" target="_blank" rel="noopener noreferrer">${title}</a>`;
  } catch (_) {
    return title;
  }
}

const LominiiTelemetry = {
  queue: [],
  activeTopic: "",
  activeStart: 0,
  maxScroll: 0,

  track(type, extra = {}) {
    this.queue.push({ type, ts: Date.now(), ...extra });
    if (this.queue.length >= 6) this.flush();
  },

  startTopic(topic) {
    this.commitTopic();
    this.activeTopic = String(topic || "").trim();
    this.activeStart = Date.now();
    this.maxScroll = 0;
  },

  commitTopic() {
    if (!this.activeTopic || !this.activeStart) return;
    const dwell = Date.now() - this.activeStart;
    if (dwell > 800) {
      this.queue.push({ type: "dwell", topic: this.activeTopic, dwell_ms: dwell, scroll_pct: this.maxScroll });
    }
    this.activeTopic = "";
    this.activeStart = 0;
  },

  flush() {
    this.commitTopic();
    if (!this.queue.length) return;
    const batch = this.queue.splice(0, this.queue.length);
    const token = localStorage.getItem("lominii_token") || "";
    try {
      fetch("/api/search/telemetry", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
        body: JSON.stringify({ events: batch }),
        keepalive: true,
      }).catch(() => {});
    } catch (_) {}
  },
};

window.addEventListener("scroll", () => {
  const doc = document.documentElement;
  const total = Math.max(1, doc.scrollHeight - window.innerHeight);
  const pct = Math.min(100, Math.round((window.scrollY / total) * 100));
  if (pct > LominiiTelemetry.maxScroll) LominiiTelemetry.maxScroll = pct;
}, { passive: true });

window.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") LominiiTelemetry.flush();
});

const SEARCH_MAX_QUERY = 300;
let searchSequence = 0;
let searchController = null;
let searchBlockedUntil = 0;
let searchCooldownTimer = null;
let currentSearchMode = "all";

function setSearchBusy(busy) {
  const button = document.getElementById("btnSearch");
  if (!button) return;
  button.disabled = busy;
  button.setAttribute("aria-busy", busy ? "true" : "false");
}

function showSearchError(resultsDiv, message, canRetry) {
  resultsDiv.innerHTML = '<div class="error-state" role="alert">⚠️ ' + escapeSearchHtml(message) +
    (canRetry ? '<br><button type="button" class="search-retry" data-search-retry>Try again</button>' : "") + "</div>";
  resultsDiv.querySelector("[data-search-retry]")?.addEventListener("click", performSearch);
}

function searchLanguageFor(input) {
  const control = document.querySelector('[name="language"], #searchLanguage, #languageSelect');
  if (control && control.value) return control.value;
  const keyboard = window.LOMINIIKeyboard;
  return (keyboard && typeof keyboard.languageFor === "function" && keyboard.languageFor(input)) || "";
}

function renderSearchResults(resultsDiv, query, data) {
  LominiiTelemetry.startTopic(query);
  const list = v => (Array.isArray(v) ? v : []);
  const news = list(data.news);
  const wikipedia = list(data.wikipedia);
  const webResults = list(data.web_results);
  const crawlerResults = list(data.crawler_results);
  const related = list(data.related_questions);
  const entityCtx = (data.entity_context && typeof data.entity_context === "object") ? data.entity_context : {};
  const person = entityCtx.person_details || null;
  const place = entityCtx.place_details || null;
  const showDict = Boolean(entityCtx.show_dictionary && data.definition);
  const dictionaryMatches = list(data.dictionary_matches).filter(i => i && typeof i.word === "string" && i.word.trim());
  const didYouMean = typeof data.did_you_mean === "string" ? data.did_you_mean.trim() : "";

  let html = "";
  if (didYouMean) {
    const s = escapeSearchHtml(didYouMean);
    html += `<div class="did-you-mean">Did you mean: <button type="button" class="search-query-action" data-search-query="${s}">${s}</button>?</div>`;
  }

  html += `<div class="result-constituent-tabs">
    <button type="button" class="mini-pill active" data-constituent="all">All</button>
    ${data.ai_summary ? '<button type="button" class="mini-pill" data-constituent="synthesis">Synthesis</button>' : ""}
    ${person || place ? '<button type="button" class="mini-pill" data-constituent="entities">People & Places</button>' : ""}
    ${showDict ? '<button type="button" class="mini-pill" data-constituent="dictionary">Dictionary</button>' : ""}
    ${webResults.length || crawlerResults.length || wikipedia.length ? '<button type="button" class="mini-pill" data-constituent="sources">Sources</button>' : ""}
    ${news.length ? '<button type="button" class="mini-pill" data-constituent="news">News</button>' : ""}
  </div>`;

  if (person) {
    html += `👤 Person Profile</div><h3>${escapeSearchHtml(person.name)}</h3><p>${escapeSearchHtml(person.summary)}</p>${person.url ? searchResultLink({ title: "Read full biography →", url: person.url }) : ""}</div>`;
  }

  if (place) {
    html += `📍 Place & Location Details</div><div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;"><h3>${escapeSearchHtml(place.name)}</h3><button type="button" class="segment-action-btn" data-open-place-map="${escapeSearchHtml(place.name)}">Open Full Map</button></div><p>${escapeSearchHtml(place.summary)}</p><div id="inlineSearchPlaceMap" class="inline-result-map"></div></div>`;
  }

  if (data.ai_summary) {
    html += `<div class="ai-summary-card" data-group="synthesis"><div class="ai-badge">🧠 LOMINII Synthesis</div><p>${escapeSearchHtml(data.ai_summary)}</p><div class="socratic-actions"><button type="button" class="mini-pill" data-search-query="Explain ${escapeSearchHtml(query)} simply">Explain Simply</button><button type="button" class="mini-pill" data-search-query="Deep technical analysis of ${escapeSearchHtml(query)}">Go Deeper</button><button type="button" class="mini-pill" data-search-query="Key facts and history of ${escapeSearchHtml(query)}">Background</button></div></div>`;
  }

  if (showDict) {
    html += `<div class="definition-card" data-group="dictionary"><div class="def-badge">📖 Dictionary Meaning</div>${data.dictionary?.word ? `<strong>${escapeSearchHtml(data.dictionary.word)}</strong> ` : ""}${data.dictionary?.part_of_speech ? `<em>(${escapeSearchHtml(data.dictionary.part_of_speech)})</em>` : ""}<p>${escapeSearchHtml(data.definition)}</p></div>`;
    dictionaryMatches.slice(0, 2).forEach(item => {
      const w = escapeSearchHtml(item.word.trim());
      html += `<div class="source-item" data-group="dictionary"><button type="button" class="search-query-action dict-match" data-search-query="define ${w}">${w}</button>${item.definition ? `<p>${escapeSearchHtml(item.definition)}</p>` : ""}</div>`;
    });
  }

  if (wikipedia.length > 0) {
    html += '<div data-group="sources"><h4 style="margin:1rem 0 0.5rem;">📚 Knowledge Base</h4>' + wikipedia.map(i => `<div class="source-item">${searchResultLink(i)}${i.extract ? `<p>${escapeSearchHtml(i.extract)}</p>` : ""}</div>`).join("") + "</div>";
  }

  const combinedWeb = [...crawlerResults, ...webResults];
  if (combinedWeb.length > 0) {
    html += '<div data-group="sources"><h4 style="margin:1rem 0 0.5rem;">🌐 Deep Web Results</h4>' + combinedWeb.map(i => `<div class="source-item">${searchResultLink(i)}${i.snippet ? `<p>${escapeSearchHtml(i.snippet)}</p>` : ""}</div>`).join("") + "</div>";
  }

  if (news.length > 0) {
    html += '<div data-group="news"><h4 style="margin:1rem 0 0.5rem;">📰 News</h4>' + news.map(n => `<div class="news-item">📌 ${searchResultLink(n)}</div>`).join("") + "</div>";
  }

  if (related.length > 0) {
    html += '<div data-group="synthesis"><h4 style="margin:1rem 0 0.5rem;">🤔 Continue Exploring</h4>' + related.map(q => `<button type="button" class="related-q search-query-action" data-search-query="${escapeSearchHtml(q)}" style="display:block;width:100%;text-align:left;margin-bottom:0.4rem;">${escapeSearchHtml(q)}</button>`).join("") + "</div>";
  }

  resultsDiv.innerHTML = html || `<div class="no-results">No results found for “${escapeSearchHtml(query)}”.</div>`;

  resultsDiv.querySelectorAll("[data-constituent]").forEach(tab => {
    tab.addEventListener("click", () => {
      resultsDiv.querySelectorAll("[data-constituent]").forEach(t => t.classList.remove("active"));
      tab.classList.add("active");
      const target = tab.dataset.constituent;
      resultsDiv.querySelectorAll("[data-group]").forEach(el => { el.style.display = (target === "all" || el.dataset.group === target) ? "" : "none"; });
    });
  });

  resultsDiv.querySelectorAll("[data-search-query]").forEach(btn => {
    btn.addEventListener("click", () => {
      const inp = document.getElementById("searchInput");
      if (!inp) return;
      LominiiTelemetry.track("tap", { topic: btn.dataset.searchQuery });
      inp.value = btn.dataset.searchQuery || "";
      performSearch();
    });
  });

  if (place && typeof L !== "undefined" && document.getElementById("inlineSearchPlaceMap")) {
    _geocodeAndRenderMap("inlineSearchPlaceMap", place.name, 11);
  }

  resultsDiv.querySelector("[data-open-place-map]")?.addEventListener("click", e => {
    const pName = e.currentTarget.dataset.openPlaceMap;
    switchToWorkspace("map");
    setTimeout(() => { const mInp = document.getElementById("mapPlaceInput"); if (mInp) { mInp.value = pName; document.getElementById("btnMapPlaceSearch")?.click(); } }, 200);
  });
}

async function _geocodeAndRenderMap(elementId, placeQuery, zoom = 12) {
  try {
    const res = await fetch(`https://openstreetmap.org{encodeURIComponent(placeQuery)}`);
    const items = await res.json();
    if (!items || !items.length) return null;
    const lat = parseFloat(items[0].lat), lon = parseFloat(items[0].lon);
    const el = document.getElementById(elementId);
    if (!el || typeof L === "undefined") return { lat, lon, display: items[0].display_name };
    el.innerHTML = "";
    if (el._leafletMap) el._leafletMap.remove();
    const map = L.map(elementId).setView([lat, lon], zoom);
    el._leafletMap = map;
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "&copy; OpenStreetMap" }).addTo(map);
    L.marker([lat, lon]).addTo(map).bindPopup(escapeSearchHtml(items[0].display_name)).openPopup();
    return { lat, lon, display: items[0].display_name };
  } catch (_) { return null; }
}

async function performSearch() {
  const input = document.getElementById("searchInput"), resultsDiv = document.getElementById("searchResults");
  if (!input || !resultsDiv) return;
  const rawQuery = input.value.replace(/\s+/g, " ").trim();
  if (!rawQuery || searchBlockedUntil > Date.now()) return;
  const sequence = ++searchSequence;
  if (searchController) searchController.abort();
  const controller = new AbortController();
  searchController = controller;
  const timer = setTimeout(() => controller.abort(), 30000);
  setSearchBusy(true);
  resultsDiv.innerHTML = '<div class="loading-pulse" role="status">✨ LOMINII is researching…</div>';
  try {
    const payload = { q: rawQuery, mode: currentSearchMode };
    const language = searchLanguageFor(input);
    if (language) payload.language = language;
    const response = await apiFetch("/api/search", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal: controller.signal });
    const data = await response.json();
    if (sequence === searchSequence) renderSearchResults(resultsDiv, rawQuery, data);
  } catch (err) {
    if (sequence === searchSequence) showSearchError(resultsDiv, "Could not complete search right now. Please try again.", true);
  } finally {
    clearTimeout(timer);
    if (sequence === searchSequence && !(searchBlockedUntil > Date.now())) setSearchBusy(false);
  }
}

async function loadSensibleNews(category = "general") {
  const list = document.getElementById("newsList"), badge = document.getElementById("masteryBadge");
  if (!list) return;
  try {
    const nw = await apiFetch(`/api/news?category=${encodeURIComponent(category)}`);
    const data = await nw.json();
    if (badge && data.mastery_level) badge.textContent = data.mastery_level.replace("_", " ");
    list.innerHTML = (data.articles && data.articles.length)
      ? data.articles.slice(0, 4).map(a => `<div class="news-headline" style="padding:0.55rem 0;border-bottom:1px solid rgba(148,163,184,0.16);"><div>📌 ${searchResultLink(a)}</div>${a.context_note ? `<span class="news-context-tag">✨ ${escapeSearchHtml(a.context_note)}</span>` : ""}</div>`).join("")
      : "No news briefings cached yet.";
  } catch (_) { list.innerHTML = "News unavailable right now."; }
}

async function loadHomeCards() {
  try {
    const tr = await apiFetch("/api/trending");
    const trends = await tr.json();
    const list = document.getElementById("trendingList");
    if (list) {
      list.innerHTML = (trends && trends.length) ? trends.map(term => `<button type="button" class="trend-chip" data-trend-term="${escapeSearchHtml(term)}">${escapeSearchHtml(term)}</button>`).join(" ") : "Start searching to build your adaptive topic graph.";
      list.querySelectorAll("[data-trend-term]").forEach(btn => btn.addEventListener("click", () => { const i = document.getElementById("searchInput"); if (i) { i.value = btn.dataset.trendTerm; performSearch(); } }));
    }
  } catch (_) {}
  loadSensibleNews("general");
  if ("geolocation" in navigator && document.getElementById("prayerList")) {
    navigator.geolocation.getCurrentPosition(async pos => {
      try {
        const resp = await fetch(`https://aladhan.com{pos.coords.latitude}&longitude=${pos.coords.longitude}&method=2`);
        const t = (await resp.json()).data.timings;
        document.getElementById("prayerList").innerHTML = `🕌 Fajr ${t.Fajr} · Dhuhr ${t.Dhuhr} · Asr ${t.Asr} · Maghrib ${t.Maghrib} · Isha ${t.Isha}`;
      } catch (_) {}
    }, () => { document.getElementById("prayerList").textContent = "Enable location for local prayer times."; });
  }
}

window.initFullMapWorkspace = function () {
  const mapEl = document.getElementById("fullInteractiveMap"), summary = document.getElementById("mapCoordSummary"), regionsDiv = document.getElementById("mapNearbyRegions");
  if (!mapEl || typeof L === "undefined") return;
  const renderAt = async (lat, lon, label) => {
    if (mapEl._leafletMap) mapEl._leafletMap.remove();
    const map = L.map("fullInteractiveMap").setView([lat, lon], 13);
    mapEl._leafletMap = map;
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "&copy; OpenStreetMap" }).addTo(map);
    L.marker([lat, lon]).addTo(map).bindPopup(escapeSearchHtml(label)).openPopup();
    if (summary) summary.textContent = `${label} (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
    try {
      const info = await (await apiFetch(`/api/places/nearby?lat=${lat}&lon=${lon}`)).json();
      if (regionsDiv && info.regions) {
        regionsDiv.innerHTML = info.regions.map(reg => `<button type="button" class="trend-chip" data-map-region="${escapeSearchHtml(reg.name)}">📍 ${escapeSearchHtml(reg.name)}</button>`).join(" ");
        regionsDiv.querySelectorAll("[data-map-region]").forEach(b => b.addEventListener("click", () => { const i = document.getElementById("mapPlaceInput"); if (i) { i.value = b.dataset.mapRegion + ", Nigeria"; document.getElementById("btnMapPlaceSearch")?.click(); } }));
      }
    } catch (_) {}
  };
  if ("geolocation" in navigator) navigator.geolocation.getCurrentPosition(p => renderAt(p.coords.latitude, p.coords.longitude, "Your Current Location"), () => renderAt(4.8156, 7.0498, "Port Harcourt, Nigeria"));
  else renderAt(4.8156, 7.0498, "Port Harcourt, Nigeria");
};

let _vaultFiles = [];
function _classifyFile(file) {
  const t = (file.type || "").toLowerCase(), n = (file.name || "").toLowerCase();
  if (t.startsWith("image/") || /\.(png|jpg|jpeg|gif|webp|svg)$/.test(n)) return "image";
  if (t.startsWith("video/") || t.startsWith("audio/") || /\.(mp4|mkv|webm|mp3|wav|m4a|ogg)$/.test(n)) return "media";
  return "document";
}
function _renderVaultFiles() {
  const listEl = document.getElementById("vaultFileList");
  if (!listEl) return;
  const activeType = document.querySelector("[data-vault-type].active")?.dataset.vaultType || "all";
  const term = (document.getElementById("vaultSearchInput")?.value || "").trim().toLowerCase();
  document.getElementById("countAll").textContent = String(_vaultFiles.length);
  document.getElementById("countDoc").textContent = String(_vaultFiles.filter(f => f.kind === "document").length);
  document.getElementById("countMedia").textContent = String(_vaultFiles.filter(f => f.kind === "media").length);
  document.getElementById("countImg").textContent = String(_vaultFiles.filter(f => f.kind === "image").length);
  const filtered = _vaultFiles.filter(f => (activeType === "all" || f.kind === activeType) && (!term || f.name.toLowerCase().includes(term)));
  if (!filtered.length) { listEl.innerHTML = '<div class="placeholder">Tap <strong>Open Phone Directory</strong> or <strong>Select Files / Folder</strong> above to browse local files.</div>'; return; }
  listEl.innerHTML = filtered.slice(0, 120).map((f, idx) => `<div class="vault-file-card" data-vault-idx="${idx}"><div style="min-width:0;overflow:hidden;"><strong style="display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${f.kind === "image" ? "🖼️" : f.kind === "media" ? "🎬" : "📄"} ${escapeSearchHtml(f.name)}</strong><small style="color:var(--text-secondary);">${Math.max(1, Math.round((f.size || 0) / 1024))} KB • ${escapeSearchHtml(f.path || "Phone Storage")}</small></div><span class="mini-pill">Open</span></div>`).join("");
  listEl.querySelectorAll("[data-vault-idx]").forEach(card => card.addEventListener("click", async () => {
    const item = filtered[Number(card.dataset.vaultIdx)], pane = document.getElementById("vaultPreviewPane");
    const fileObj = item?.handle ? await item.handle.getFile() : item?.file;
    if (!fileObj || !pane) return;
    const url = URL.createObjectURL(fileObj);
    pane.style.display = "block";
    const hdr = `<div style="display:flex;justify-content:space-between;margin-bottom:0.5rem;"><strong>${escapeSearchHtml(item.name)}</strong><button type="button" class="mini-pill" onclick="this.closest('#vaultPreviewPane').style.display='none'">Close</button></div>`;
    if (item.kind === "image") pane.innerHTML = hdr + `<img src="${url}" style="max-width:100%;max-height:320px;border-radius:12px;">`;
    else if (item.kind === "media") pane.innerHTML = hdr + ((fileObj.type || "").startsWith("audio/") ? `<audio controls src="${url}" style="width:100%;"></audio>` : `<video controls src="${url}" style="width:100%;max-height:320px;border-radius:12px;"></video>`);
    else pane.innerHTML = hdr + `<a href="${url}" download="${escapeSearchHtml(item.name)}" class="mini-pill">Download / Open</a><pre style="white-space:pre-wrap;max-height:240px;overflow:auto;font-size:0.82rem;color:#cbd5e1;margin-top:0.5rem;">${escapeSearchHtml((await fileObj.text().catch(() => "")).slice(0, 4000) || "File ready.")}</pre>`;
  }));
}
window.initDeviceVaultWorkspace = function () {
  if (window._vaultInitialFilter) { document.querySelectorAll("[data-vault-type]").forEach(b => b.classList.toggle("active", b.dataset.vaultType === window._vaultInitialFilter)); window._vaultInitialFilter = null; }
  _renderVaultFiles();
};
document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("btnSearch")?.addEventListener("click", performSearch);
  const searchInput = document.getElementById("searchInput");
  if (searchInput) { searchInput.maxLength = SEARCH_MAX_QUERY; searchInput.addEventListener("keypress", e => { if (e.key === "Enter" && !e.isComposing) performSearch(); }); }
  document.querySelectorAll("[data-search-mode]").forEach(p => p.addEventListener("click", () => { document.querySelectorAll("[data-search-mode]").forEach(x => x.classList.remove("active")); p.classList.add("active"); currentSearchMode = p.dataset.searchMode || "all"; LominiiTelemetry.track("mode_switch", { topic: currentSearchMode }); }));
  document.querySelectorAll("[data-news-cat]").forEach(p => p.addEventListener("click", () => { document.querySelectorAll("[data-news-cat]").forEach(x => x.classList.remove("active")); p.classList.add("active"); loadSensibleNews(p.dataset.newsCat || "general"); }));
  document.querySelectorAll("[data-video-query]").forEach(t => t.addEventListener("click", () => { const i = document.getElementById("searchInput"); if (i && t.dataset.videoQuery) { i.value = t.dataset.videoQuery; performSearch(); window.scrollTo({ top: 0, behavior: "smooth" }); } }));
  document.getElementById("btnMapPlaceSearch")?.addEventListener("click", async () => { const q = (document.getElementById("mapPlaceInput")?.value || "").trim(); if (!q) return; const hit = await _geocodeAndRenderMap("fullInteractiveMap", q, 13); const s = document.getElementById("mapCoordSummary"); if (s && hit) s.textContent = `${hit.display} (${hit.lat.toFixed(4)}, ${hit.lon.toFixed(4)})`; });
  document.getElementById("btnPickDirectory")?.addEventListener("click", async () => { if (typeof window.showDirectoryPicker === "function") { try { const dir = await window.showDirectoryPicker(), out = []; for await (const [name, h] of dir.entries()) { if (h.kind === "file") { const f = await h.getFile(); out.push({ name, size: f.size, kind: _classifyFile(f), path: dir.name, handle: h }); } } _vaultFiles = out; _renderVaultFiles(); return; } catch (_) {} } document.getElementById("fallbackFolderInput")?.click(); });
  document.getElementById("fallbackFolderInput")?.addEventListener("change", e => { _vaultFiles = Array.from(e.target.files || []).map(f => ({ name: f.name, size: f.size, kind: _classifyFile(f), path: f.webkitRelativePath || "Device Storage", file: f })); _renderVaultFiles(); });
  document.querySelectorAll("[data-vault-type]").forEach(b => b.addEventListener("click", () => { document.querySelectorAll("[data-vault-type]").forEach(x => x.classList.remove("active")); b.classList.add("active"); _renderVaultFiles(); }));
  document.getElementById("vaultSearchInput")?.addEventListener("input", _renderVaultFiles);
});
