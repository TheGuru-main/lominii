// ========== LOMINII Search, Telemetry, Home Insights, Map & Phone Memory ==========
function cleanNewsNoise(str) {
  return String(str || "")
    .replace(/NEWSLETTERS?\s+Emailed\s+Daily[^.!?]*[.!?]?|Always\s+Free!|MY\s+FAVORITES|Add\s+Sports\/Teams|Home\s+Quizzes\s+My\s+Quiz\s+Activity/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function escapeSearchHtml(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

function resultThumb(item) {
  const src = (item && (item.image || item.image_url || item.thumbnail || item.thumbnail_url)) || "";
  if (!src) return { cls: "result-card no-thumb", img: "" };
  return {
    cls: "result-card",
    img: '<img class="result-thumb" src="' + escapeSearchHtml(String(src)) +
      '" alt="" loading="lazy" onerror="this.parentNode.classList.add(\'no-thumb\');this.remove()">'
  };
}

function searchResultLink(item) {
  const title = escapeSearchHtml((item && (item.title || item.url)) || "Result");
  try {
    const parsed = new URL(String((item && item.url) || ""));
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return title;
    return `<a href="${escapeSearchHtml(parsed.href)}" target="_blank" rel="noopener noreferrer" data-track-link="${escapeSearchHtml(item.title || parsed.hostname)}">${title}</a>`;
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
    if (this.queue.length >= 5) this.flush();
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

document.addEventListener("click", (e) => {
  const link = e.target.closest("[data-track-link]");
  if (link) LominiiTelemetry.track("link_tap", { topic: link.dataset.trackLink });
});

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
let currentSearchMode = "all";

function setSearchBusy(busy) {
  ["btnSearch", "btnResultsSearch"].forEach(id => {
    const b = document.getElementById(id);
    if (b) { b.disabled = busy; b.setAttribute("aria-busy", busy ? "true" : "false"); }
  });
}

function showSearchError(resultsDiv, message, canRetry) {
  resultsDiv.innerHTML = '<div class="error-state" role="alert">⚠️ ' + escapeSearchHtml(message) +
    (canRetry ? '<br><button type="button" class="search-retry" data-search-retry>Try again</button>' : "") + "</div>";
  resultsDiv.querySelector("[data-search-retry]")?.addEventListener("click", () => performSearch());
}

function searchLanguageFor(input) {
  const control = document.querySelector('[name="language"], #searchLanguage, #languageSelect');
  if (control && control.value) return control.value;
  const keyboard = window.LOMINIIKeyboard;
  return (keyboard && typeof keyboard.languageFor === "function" && keyboard.languageFor(input)) || "";
}

function detectQuerySignal(query) {
  const q = (query || "").trim().toLowerCase();
  if (!q) return "general";
  if (/^(what time|time in|timezone|today'?s date)/.test(q)) return "time";
  if (/^(where is|where are|how do i get|directions? to|map of)/.test(q)) return "directions";
  if (/^(who is|who was|who are)/.test(q)) return "who";
  if (/^(what is|what are|define|meaning of|definition of)/.test(q)) return "what";
  if (/^(why |how come)/.test(q)) return "why";
  if (/^(when |how long)/.test(q)) return "when";
  if (/^(how to|how do|how can)/.test(q)) return "how";
  if (/(analyze|research|go deep|teach me)/.test(q)) return "research";
  if (/^(which|whom|from)/.test(q)) return "which";
  return "general";
}

function renderSearchResults(resultsDiv, query, data) {
  if (window.LominiiTelemetry && typeof LominiiTelemetry.startTopic === "function") {
    LominiiTelemetry.startTopic(query);
  }

  const list = (v) => (Array.isArray(v) ? v : []);
  const news = list(data.news);
  const wikipedia = list(data.wikipedia);
  const webResults = list(data.web_results);
  const crawlerResults = list(data.crawler_results);
  const videos = list(data.videos);
  const related = list(data.related_questions);
  const entityCtx = (data.entity_context && typeof data.entity_context === "object") ? data.entity_context : {};
  const person = entityCtx.person_details || null;
  const place = entityCtx.place_details || null;
  const showDict = Boolean(
    (typeof data.definition === "string" && data.definition.trim()) ||
    (data.dictionary && (data.dictionary.definition || data.dictionary.word)) ||
    (entityCtx.show_dictionary && data.definition)
  );
  const dictionaryMatches = list(data.dictionary_matches).filter((i) => i && typeof i.word === "string" && i.word.trim());
  const didYouMean = typeof data.did_you_mean === "string" ? data.did_you_mean.trim() : "";
  const aiText = (typeof data.ai_summary === "string" ? data.ai_summary.trim() : "");
  const hasRealSynthesis = aiText && !/temporarily unavailable|try again shortly/i.test(aiText);
  const combinedWeb = [...crawlerResults, ...webResults];
  const hasSources = wikipedia.length > 0 || combinedWeb.length > 0;
  const cog = (data.cognition && typeof data.cognition === "object") ? data.cognition : {};
  const clientSignal = detectQuerySignal(query);
  const intent = cog.intent || data.intent || "search";
  const domain = cog.domain || data.domain || "general";
  const signal = cog.query_signal || clientSignal;

  const tabs = ['<button type="button" class="mini-pill active" data-constituent="all">All</button>'];
  if (hasRealSynthesis || (wikipedia[0] && (wikipedia[0].extract || wikipedia[0].snippet))) {
    tabs.push('<button type="button" class="mini-pill" data-constituent="synthesis">Synthesis</button>');
  }
  if (news.length) tabs.push('<button type="button" class="mini-pill" data-constituent="news">News</button>');
  if (hasSources) tabs.push('<button type="button" class="mini-pill" data-constituent="sources">Sources</button>');
  if (place) tabs.push('<button type="button" class="mini-pill" data-constituent="places">Places</button>');
  if (person) tabs.push('<button type="button" class="mini-pill" data-constituent="people">People</button>');
  if (videos.length) tabs.push('<button type="button" class="mini-pill" data-constituent="videos">Videos</button>');
  if (showDict) tabs.push('<button type="button" class="mini-pill" data-constituent="dictionary">Dictionary</button>');

  function band(group, title, inner) {
    if (!inner) return "";
    return '<div class="result-band" data-group="' + group + '">' +
      (title ? '<h4 class="result-section-title">' + title + "</h4>" : "") +
      inner + '<hr class="reco-rule" />' + "</div>";
  }
  function card(item, extraHtml) {
    const th = resultThumb(item);
    return '<div class="' + th.cls + '">' + th.img + "<div>" + searchResultLink(item) +
      (extraHtml || "") + "</div></div>";
  }

  let html = "";
  html += '<div class="cognition-chip">signal: ' + escapeSearchHtml(signal) + "</div>";
  html += '<div class="cognition-chip">intent: ' + escapeSearchHtml(intent) + "</div>";
  html += '<div class="cognition-chip">domain: ' + escapeSearchHtml(domain) + "</div>";

  if (didYouMean) {
    html += band("all", "",
      'Did you mean: <button type="button" class="search-query-action" data-search-query="' +
      escapeSearchHtml(didYouMean) + '">' + escapeSearchHtml(didYouMean) + "</button>?");
  }
  html += '<div class="result-constituent-tabs">' + tabs.join("") + "</div>";
  const hitlPrompts = list(data.hitl_prompts || (data.serp_plan && data.serp_plan.hitl_prompts));
  if (hitlPrompts.length) {
    html += '<div class="hitl-refine-bar" style="display:flex;flex-wrap:wrap;gap:0.4rem;margin:0.55rem 0 0.75rem;">' +
      hitlPrompts.map((h) => '<button type="button" class="mini-pill search-query-action" data-search-query="' +
        escapeSearchHtml(h.query || h.label || "") + '">✨ ' + escapeSearchHtml(h.label || h.query || "") + "</button>").join("") +
      "</div>";
  }

  // --- Production band order: definition → explain → news → sources → place/people → videos → related ---

  // 1) Dictionary / definition FIRST when present
  if (showDict) {
    const def = data.definition || (data.dictionary && data.dictionary.definition) || "";
    const word = (data.dictionary && data.dictionary.word) || query;
    const src = (data.dictionary && data.dictionary.source) ? String(data.dictionary.source) : "";
    html += band("dictionary", "Definition",
      '<div class="result-card no-thumb result-band-dict"><div><strong>' + escapeSearchHtml(word) +
      "</strong>" + (src ? '<span class="src-tag">' + escapeSearchHtml(src) + "</span>" : "") +
      "<p>" + escapeSearchHtml(def) + "</p></div></div>");
  }

  // 2) Synthesis / explanation
  if (hasRealSynthesis) {
    html += band("synthesis", "Synthesis",
      '<div class="ai-summary-card"><div class="ai-badge">LOMINII Synthesis</div><p>' +
      escapeSearchHtml(aiText) + "</p></div>");
  } else if (wikipedia[0] && (wikipedia[0].extract || wikipedia[0].snippet)) {
    const w0 = wikipedia[0];
    const blurb = w0.extract || w0.snippet || "";
    html += band("synthesis", "Explanation",
      card(w0, "<p>" + escapeSearchHtml(blurb) + "</p>"));
  }

  // 3) News (with thumbs)
  if (news.length) {
    let inner = "";
    news.forEach((n) => {
      inner += card(n, n.source ? "<p>" + escapeSearchHtml(n.source) + "</p>" : "");
    });
    html += band("news", "News", inner);
  }

  // 4) Knowledge + web sources
  if (wikipedia.length) {
    let inner = "";
    wikipedia.forEach((i) => {
      inner += card(i, i.extract ? "<p>" + escapeSearchHtml(i.extract) + "</p>" : "");
    });
    html += band("sources", "Knowledge", inner);
  }
  if (combinedWeb.length) {
    let inner = "";
    combinedWeb.forEach((i) => {
      inner += card(i, i.snippet ? "<p>" + escapeSearchHtml(cleanNewsNoise(i.snippet)) + "</p>" : "");
    });
    html += band("sources", "Web & index", inner);
  }

  // 5) Live Time / Places / Human Portfolio / Relevant Apps & Sites
  const timeCard = entityCtx.time_details || null;
  if (timeCard) {
    html += band("synthesis", escapeSearchHtml(timeCard.label || "Current Time"),
      '<div class="result-card no-thumb"><div><strong style="font-size:1.25rem;color:#38bdf8;">🕒 ' +
      escapeSearchHtml(timeCard.formatted_time || "") + '</strong><p style="margin-top:0.25rem;">' +
      escapeSearchHtml(timeCard.utc_time || "") + "</p></div></div>");
  }
  if (place) {
    html += band("places", "Place & Map",
      '<div class="result-card no-thumb"><div><h3>📍 ' + escapeSearchHtml(place.name) +
      (place.description ? ' <span class="src-tag">' + escapeSearchHtml(place.description) + "</span>" : "") +
      '</h3><p>' + escapeSearchHtml(place.summary || "") +
      '</p><button type="button" class="segment-action-btn" data-open-place-map="' +
      escapeSearchHtml(place.query || place.name) + '">Open Full Map →</button>' +
      '<div id="inlineSearchPlaceMap" class="full-map-canvas" style="height:220px;margin-top:0.5rem;border-radius:12px;"></div></div></div>');
  }
  if (person) {
    const pImg = person.image
      ? '<img class="result-thumb" src="' + escapeSearchHtml(person.image) + '" alt="" loading="lazy" style="border-radius:12px;object-fit:cover;">'
      : "";
    html += band("people", "Profile & Portfolio",
      '<div class="' + (pImg ? "result-card" : "result-card no-thumb") + '">' + pImg +
      '<div><h3>👤 ' + escapeSearchHtml(person.name || "Profile") +
      (person.role ? ' <span class="src-tag">' + escapeSearchHtml(person.role) + "</span>" : "") +
      '</h3><p>' + escapeSearchHtml(person.summary || person.bio || "") + "</p>" +
      (person.url ? '<a href="' + escapeSearchHtml(person.url) + '" target="_blank" rel="noopener noreferrer" class="mini-pill" style="display:inline-block;margin-top:0.4rem;">Read Full Bio →</a>' : "") +
      "</div></div>");
  }
  const appsSites = list(data.apps_and_sites);
  if (appsSites.length) {
    let appInner = "";
    appsSites.forEach((a) => {
      appInner += '<div class="result-card no-thumb"><div><a href="' + escapeSearchHtml(a.url) +
        '" target="_blank" rel="noopener noreferrer"><strong>' + escapeSearchHtml(a.name) +
        '</strong></a> <span class="src-tag">' + escapeSearchHtml(a.tag || "Site") + '</span>' +
        (a.description ? "<p>" + escapeSearchHtml(cleanNewsNoise(a.description)) + "</p>" : "") +
        "</div></div>";
    });
    html += band("sources", "Relevant Apps & Websites", appInner);
  }

  // 6) Videos
  if (videos.length) {
    let inner = "";
    videos.forEach((v) => {
      inner += card(v, v.author ? "<p>" + escapeSearchHtml(v.author) + "</p>" : "");
    });
    inner += '<button type="button" class="segment-action-btn" data-launch-mode="videos">Open Videos →</button>';
    html += band("videos", "Videos", inner);
  }

  // 7) Related dictionary matches — only if token-related to query
  const qTokens = new Set(String(query || "").toLowerCase().match(/[a-z0-9]{3,}/g) || []);
  const relatedDict = dictionaryMatches.filter((d) => {
    const w = String(d.word || "").toLowerCase();
    if (!w) return false;
    if (qTokens.has(w)) return true;
    for (const t of qTokens) {
      if (w.indexOf(t) >= 0 || t.indexOf(w) >= 0) return true;
    }
    return false;
  });
  if (relatedDict.length) {
    let inner = "";
    relatedDict.forEach((d) => {
      inner += '<div class="result-card no-thumb"><div><strong>' + escapeSearchHtml(d.word) +
        "</strong>" + (d.definition ? "<p>" + escapeSearchHtml(d.definition) + "</p>" : "") + "</div></div>";
    });
    html += band("dictionary", "Related words", inner);
  }

  // 8) Continue exploring — Google-like linked follow-up searches
  const relatedFiltered = related.filter((q) => typeof q === "string" && q.trim().length > 1);
  if (relatedFiltered.length) {
    let inner = "";
    relatedFiltered.forEach((q) => {
      inner += '<button type="button" class="related-q search-query-action" data-search-query="' +
        escapeSearchHtml(q) + '" style="display:block;width:100%;text-align:left;margin-bottom:0.4rem;">' +
        escapeSearchHtml(q) + "</button>";
    });
    html += band("all", "Continue exploring", inner);
  }

  resultsDiv.innerHTML = html || ('<div class="no-results">No results found for “' + escapeSearchHtml(query) + '”.</div>');

  // Default tab from cognition/signal — definitional queries open Dictionary first
  let prefer = "all";
  if (signal === "directions" && place) prefer = "places";
  else if (signal === "who" && person) prefer = "people";
  else if (showDict && (signal === "what" || /^(what is|what are|define|meaning of)/i.test(query || ""))) prefer = "dictionary";
  else if ((signal === "what" || domain === "education") && (hasRealSynthesis || wikipedia.length)) prefer = "synthesis";
  else if (domain === "news" && news.length) prefer = "news";

  resultsDiv.querySelectorAll("[data-constituent]").forEach((tab) => {
    tab.addEventListener("click", () => {
      resultsDiv.querySelectorAll("[data-constituent]").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      const target = tab.dataset.constituent;
      resultsDiv.querySelectorAll("[data-group]").forEach((el) => {
        el.style.display = (target === "all" || el.dataset.group === target) ? "" : "none";
      });
    });
  });
  const preferBtn = resultsDiv.querySelector('[data-constituent="' + prefer + '"]');
  if (preferBtn && prefer !== "all") preferBtn.click();

  resultsDiv.querySelectorAll("[data-search-query]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (window.LominiiTelemetry && typeof LominiiTelemetry.track === "function") {
        LominiiTelemetry.track("tap", { topic: btn.dataset.searchQuery });
      }
      performSearch(btn.dataset.searchQuery || "");
    });
  });

  if (place && typeof L !== "undefined" && document.getElementById("inlineSearchPlaceMap")) {
    if (typeof place.lat === "number" && typeof place.lon === "number") {
      const mEl = document.getElementById("inlineSearchPlaceMap");
      if (mEl._leafletMap) mEl._leafletMap.remove();
      const mp = L.map("inlineSearchPlaceMap").setView([place.lat, place.lon], 13);
      mEl._leafletMap = mp;
      L.tileLayer("https://openstreetmap.org{z}/{x}/{y}.png", { maxZoom: 19, attribution: "&copy; OpenStreetMap" }).addTo(mp);
      L.marker([place.lat, place.lon]).addTo(mp).bindPopup(escapeSearchHtml(place.name)).openPopup();
      setTimeout(() => mp.invalidateSize(), 150);
    } else {
      _geocodeAndRenderMap("inlineSearchPlaceMap", place.query || place.name, 12);
    }
  }
  resultsDiv.querySelector("[data-open-place-map]")?.addEventListener("click", (e) => {
    const pName = e.currentTarget.dataset.openPlaceMap;
    if (typeof switchToWorkspace === "function") switchToWorkspace("map");
    setTimeout(() => {
      const mInp = document.getElementById("mapPlaceInput");
      if (mInp) {
        mInp.value = pName;
        document.getElementById("btnMapPlaceSearch")?.click();
      }
    }, 200);
  });
  resultsDiv.querySelector("[data-launch-mode='videos']")?.addEventListener("click", () => {
    if (typeof switchToWorkspace === "function") switchToWorkspace("videos");
  });
}

async function performSearch(overrideQuery = null) {
  const homeInp = document.getElementById("searchInput"), resInp = document.getElementById("resultsSearchInput"), resultsDiv = document.getElementById("searchResults");
  const rawQuery = (overrideQuery != null ? String(overrideQuery) : (homeInp?.value || resInp?.value || "")).replace(/\s+/g, " ").trim();
  if (!rawQuery || !resultsDiv || searchBlockedUntil > Date.now()) return;
  if (homeInp) homeInp.value = rawQuery;
  if (resInp) resInp.value = rawQuery;
  if (typeof switchToWorkspace === "function") switchToWorkspace("results");
  const sequence = ++searchSequence;
  if (searchController) searchController.abort();
  const controller = new AbortController();
  searchController = controller;
  const timer = setTimeout(() => controller.abort(), 30000);
  setSearchBusy(true);
  resultsDiv.innerHTML = '<div class="loading-pulse" role="status">✨ LOMINII is researching…</div>';
  try {
    const payload = { q: rawQuery, mode: currentSearchMode };
    const language = searchLanguageFor(homeInp || resInp);
    if (language) payload.language = language;
    const response = await apiFetch("/api/search", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal: controller.signal });
    const data = await response.json();
    if (sequence === searchSequence) renderSearchResults(resultsDiv, rawQuery, data);
  } catch (_) {
    if (sequence === searchSequence) showSearchError(resultsDiv, "Could not complete search right now. Please try again.", true);
  } finally {
    clearTimeout(timer);
    if (sequence === searchSequence && !(searchBlockedUntil > Date.now())) setSearchBusy(false);
  }
}

async function _geocodeAndRenderMap(elementId, placeQuery, zoom = 13) {
  try {
    const nominatimUrl = "https://nominatim.openstreetmap.org/search?format=json&limit=1&q=" + encodeURIComponent(placeQuery);
    const res = await fetch(nominatimUrl, { headers: { "Accept": "application/json" } });
    const items = await res.json();
    if (!items || !items.length) return null;
    const lat = parseFloat(items[0].lat), lon = parseFloat(items[0].lon);
    const displayName = items[0].display_name || placeQuery;
    const el = document.getElementById(elementId);
    if (!el || typeof L === "undefined") return { lat, lon, display: displayName };
    el.innerHTML = "";
    if (el._leafletMap) el._leafletMap.remove();
    const map = L.map(elementId).setView([lat, lon], zoom);
    el._leafletMap = map;
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors"
    }).addTo(map);
    L.marker([lat, lon]).addTo(map).bindPopup(escapeSearchHtml(displayName)).openPopup();
    setTimeout(() => map.invalidateSize(), 120);
    return { lat, lon, display: displayName };
  } catch (_) {
    return null;
  }
}

async function _reverseGeocodeOSM(lat, lon) {
  try {
    const url = "https://nominatim.openstreetmap.org/reverse?format=json&lat=" + encodeURIComponent(lat) + "&lon=" + encodeURIComponent(lon);
    const data = await (await fetch(url, { headers: { "Accept": "application/json" } })).json();
    return data.display_name || `${lat.toFixed(4)}, ${lon.toFixed(4)}`;
  } catch (_) {
    return `${lat.toFixed(4)}, ${lon.toFixed(4)}`;
  }
}

function _renderNewsComments(aid, comments) {
  const list = Array.isArray(comments) ? comments : [];
  if (!list.length) return "";
  return '<div class="news-comments-box" style="margin-top:0.45rem;padding-left:0.55rem;border-left:2px solid rgba(56,189,248,0.35);">' +
    list.map((c) => {
      const replies = Array.isArray(c.replies) ? c.replies : [];
      const repHtml = replies.map((r) =>
        '<div style="font-size:0.78rem;color:#cbd5e1;margin:0.2rem 0 0 0.65rem;">↳ <strong>' +
        escapeSearchHtml(r.author || "Reader") + ":</strong> " + escapeSearchHtml(r.text || "") + "</div>"
      ).join("");
      return '<div style="font-size:0.8rem;margin:0.25rem 0;"><strong>' + escapeSearchHtml(c.author || "Reader") +
        ":</strong> " + escapeSearchHtml(c.text || "") +
        ' <button type="button" class="mini-pill" style="padding:1px 6px;font-size:0.72rem;" data-news-reply="' +
        escapeSearchHtml(aid) + '" data-comment-id="' + escapeSearchHtml(c.id || "") + '">Reply</button>' +
        repHtml + "</div>";
    }).join("") +
    "</div>";
}

function _bindNewsSocialActions(container) {
  if (!container) return;
  container.querySelectorAll("[data-news-react]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const aid = btn.dataset.newsReact;
      const kind = btn.dataset.reactKind || "like";
      try {
        const res = await (await apiFetch("/api/news/react", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ article_id: aid, kind }),
        })).json();
        if (res.reactions) {
          btn.textContent = (kind === "fire" ? "🔥 " : "👍 ") + (res.reactions[kind] || 0);
        }
      } catch (_) {}
    });
  });
  container.querySelectorAll("[data-news-comment]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const aid = btn.dataset.newsComment;
      const txt = window.prompt("Add your comment on this headline:");
      if (!txt || !txt.trim()) return;
      try {
        const res = await (await apiFetch("/api/news/comment", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ article_id: aid, text: txt.trim() }),
        })).json();
        const box = container.querySelector('[data-comments-for="' + aid + '"]');
        if (box && res.comments) box.innerHTML = _renderNewsComments(aid, res.comments);
        _bindNewsSocialActions(container);
      } catch (_) {}
    });
  });
  container.querySelectorAll("[data-news-reply]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const aid = btn.dataset.newsReply;
      const cid = btn.dataset.commentId;
      const txt = window.prompt("Write your reply:");
      if (!txt || !txt.trim()) return;
      try {
        const res = await (await apiFetch("/api/news/reply", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ article_id: aid, comment_id: cid, text: txt.trim() }),
        })).json();
        const box = container.querySelector('[data-comments-for="' + aid + '"]');
        if (box && res.comments) box.innerHTML = _renderNewsComments(aid, res.comments);
        _bindNewsSocialActions(container);
      } catch (_) {}
    });
  });
  container.querySelectorAll("[data-news-save]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await apiFetch("/api/news/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            article_id: btn.dataset.newsSave,
            title: btn.dataset.newsTitle || "",
            url: btn.dataset.newsUrl || "",
          }),
        });
        btn.textContent = "🔖 Saved";
      } catch (_) {}
    });
  });
}

async function loadNewsBucket(category, targetId) {
  const list = document.getElementById(targetId), badge = document.getElementById("masteryBadge");
  if (!list) return;
  try {
    const data = await (await apiFetch("/api/news?category=" + encodeURIComponent(category))).json();
    if (badge && data.mastery_level) badge.textContent = data.mastery_level.replace("_", " ");
    const limit = category === "hot" ? 10 : 8;
    const arts = (data.articles && data.articles.length) ? data.articles.slice(0, limit) : [];
    if (!arts.length) {
      list.innerHTML = "No briefings available yet.";
      return;
    }
    list.innerHTML = arts.map(function (a) {
      const cleanTitle = cleanNewsNoise(a.title || "");
      const item = Object.assign({}, a, { title: cleanTitle });
      const aid = a.article_id || "";
      const rx = a.reactions || { like: 0, fire: 0 };
      const img = a.image || a.image_url || a.thumbnail || "";
      const imgHtml = img ? '<img class="home-news-thumb" src="' + escapeSearchHtml(String(img)) + '" alt="" loading="lazy" onerror="this.remove()">' : "";
      const note = a.context_note ? '<span class="news-context-tag">' + escapeSearchHtml(a.context_note) + "</span>" : "";
      const actions = aid
        ? '<div class="news-social-bar" style="display:flex;flex-wrap:wrap;gap:0.35rem;margin-top:0.35rem;">' +
          '<button type="button" class="mini-pill" data-news-react="' + escapeSearchHtml(aid) + '" data-react-kind="like">👍 ' + (rx.like || 0) + "</button>" +
          '<button type="button" class="mini-pill" data-news-react="' + escapeSearchHtml(aid) + '" data-react-kind="fire">🔥 ' + (rx.fire || 0) + "</button>" +
          '<button type="button" class="mini-pill" data-news-comment="' + escapeSearchHtml(aid) + '">💬 Comment</button>' +
          '<button type="button" class="mini-pill" data-news-save="' + escapeSearchHtml(aid) + '" data-news-title="' + escapeSearchHtml(cleanTitle) + '" data-news-url="' + escapeSearchHtml(a.url || "") + '">🔖 Save</button>' +
          '</div><div data-comments-for="' + escapeSearchHtml(aid) + '">' + _renderNewsComments(aid, a.comments) + "</div>"
        : "";
      return '<div class="news-headline home-news-row">' + imgHtml + '<div class="home-news-body"><div>' + searchResultLink(item) + "</div>" + note + actions + "</div></div>";
    }).join("");
    _bindNewsSocialActions(list);
  } catch (_) { list.innerHTML = "Feed unavailable right now."; }
}

async function loadHomePrayerTimes() {
  const grid = document.getElementById("homePrayerGrid");
  const cityLabel = document.getElementById("prayerCityLabel");
  if (!grid) return;
  try {
    const country = document.getElementById("settingCountry")?.value || "Nigeria";
    const city = country === "Nigeria" ? "Port Harcourt" : country;
    const res = await (await apiFetch("/api/home/prayer-times?city=" + encodeURIComponent(city) + "&country=" + encodeURIComponent(country))).json();
    if (cityLabel && res.city) cityLabel.textContent = res.city;
    const t = res.timings || {};
    const names = ["Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"];
    grid.innerHTML = names.map((n) =>
      '<span class="mini-pill" style="cursor:default;">🕌 <strong>' + n + ":</strong> " + escapeSearchHtml(String(t[n] || "--:--").split(" ")[0]) + "</span>"
    ).join("");
  } catch (_) {
    grid.textContent = "Fajr 05:24 · Dhuhr 12:38 · Asr 15:56 · Maghrib 18:36 · Isha 19:46";
  }
}

async function loadHomeCards() {
  loadNewsBucket("hot", "hotNewsList");
  loadNewsBucket("general", "newsList");
  loadHomePrayerTimes();
  try {
    const trends = await (await apiFetch("/api/trending")).json();
    const tList = document.getElementById("trendingList");
    if (tList && Array.isArray(trends)) tList.innerHTML = trends.slice(0, 4).map(t => `<button type="button" class="trend-chip" data-q="${escapeSearchHtml(t)}">${escapeSearchHtml(t)}</button>`).join("");
  } catch (_) {}
  try {
    const ins = await (await apiFetch("/api/home/insights")).json();
    const cDiv = document.getElementById("careerList"), dDiv = document.getElementById("doYouKnowList"), vDiv = document.getElementById("homeVideoList");
    if (cDiv && ins.career) cDiv.innerHTML = ins.career.map(c => `<div style="padding:0.55rem 0;border-bottom:1px solid rgba(148,163,184,0.16);"><strong>${escapeSearchHtml(c.title)}</strong><p class="segment-subtext" style="margin:0.25rem 0;">${escapeSearchHtml(c.summary)}</p><button type="button" class="mini-pill" data-q="${escapeSearchHtml(c.query)}">Explore Path →</button></div>`).join("");
    if (dDiv && ins.do_you_know) dDiv.innerHTML = ins.do_you_know.map(d => `<div style="padding:0.55rem 0;border-bottom:1px solid rgba(148,163,184,0.16);"><p style="margin:0 0 0.35rem;font-size:0.86rem;">${escapeSearchHtml(d.fact)}</p><button type="button" class="mini-pill" data-q="${escapeSearchHtml(d.query)}">Learn More</button></div>`).join("");
    if (vDiv && ins.videos) vDiv.innerHTML = ins.videos.map(v => `<div class="video-tile" data-q="${escapeSearchHtml(v.query)}"><div class="video-thumb"><span>▶</span></div><div><strong style="display:block;font-size:0.86rem;">${escapeSearchHtml(v.title)}</strong><small class="segment-subtext">${escapeSearchHtml(v.tag)}</small></div></div>`).join("");
    document.querySelectorAll("#homeCards [data-q]").forEach(el => el.addEventListener("click", () => performSearch(el.dataset.q)));
  } catch (_) {}
}

window.initResearchLearnStudio = function () {
  const out = document.getElementById("studioOutput");
  if (!out || out.dataset.loaded) return;
  out.dataset.loaded = "1";
  out.innerHTML = `<div class="segment-container tone-career"><h3>🎓 Guided Study &amp; Career Tracks</h3><p class="segment-subtext">Pick a track to synthesize key concepts, career skills, and deep references.</p><button type="button" class="trend-chip" data-studio-q="Artificial Intelligence Engineering Roadmap">AI Engineering</button><button type="button" class="trend-chip" data-studio-q="Renewable Energy and Power Systems in Nigeria">Clean Energy</button><button type="button" class="trend-chip" data-studio-q="Full-Stack Software Architecture">Software Systems</button></div><div class="segment-container tone-dyk"><h3>🔬 Deep Research Synthesis</h3><p class="segment-subtext">Enter any question above to run multi-source research across crawled web pages, encyclopedias, and news.</p></div>`;
  out.querySelectorAll("[data-studio-q]").forEach(b => b.addEventListener("click", () => performSearch(b.dataset.studioQ)));
};

window.initFullMapWorkspace = function () {
  const mapEl = document.getElementById("fullInteractiveMap"), summary = document.getElementById("mapCoordSummary"), regionsDiv = document.getElementById("mapNearbyRegions");
  if (!mapEl || typeof L === "undefined") return;
  const renderAt = async (lat, lon, fallbackLabel) => {
    if (mapEl._leafletMap) mapEl._leafletMap.remove();
    const map = L.map("fullInteractiveMap").setView([lat, lon], 13);
    mapEl._leafletMap = map;
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors"
    }).addTo(map);
    const resolvedName = await _reverseGeocodeOSM(lat, lon);
    const label = resolvedName || fallbackLabel;
    L.marker([lat, lon]).addTo(map).bindPopup(escapeSearchHtml(label)).openPopup();
    setTimeout(() => map.invalidateSize(), 120);
    if (summary) summary.textContent = `${label} (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
    try {
      const info = await (await apiFetch("/api/places/nearby?lat=" + lat + "&lon=" + lon)).json();
      if (regionsDiv && info.regions) {
        regionsDiv.innerHTML = info.regions.map(reg => `<button type="button" class="trend-chip" data-map-region="${escapeSearchHtml(reg.name)}">📍 ${escapeSearchHtml(reg.name)}</button>`).join(" ");
        regionsDiv.querySelectorAll("[data-map-region]").forEach(b => b.addEventListener("click", () => { const i = document.getElementById("mapPlaceInput"); if (i) { i.value = b.dataset.mapRegion + ", Nigeria"; document.getElementById("btnMapPlaceSearch")?.click(); } }));
      }
    } catch (_) {}
  };
  if ("geolocation" in navigator) navigator.geolocation.getCurrentPosition(p => renderAt(p.coords.latitude, p.coords.longitude, "Your Current Location"), () => renderAt(4.8156, 7.0498, "Port Harcourt, Nigeria"));
  else renderAt(4.8156, 7.0498, "Port Harcourt, Nigeria");
};

let _vaultEntries = [];
function _classifyVaultItem(name, type, isDir = false) {
  if (isDir) return "folder";
  const t = (type || "").toLowerCase(), n = (name || "").toLowerCase();
  if (t.startsWith("image/") || /\.(png|jpg|jpeg|gif|webp|svg)$/.test(n)) return "image";
  if (t.startsWith("video/") || t.startsWith("audio/") || /\.(mp4|mkv|webm|mp3|wav|m4a|ogg)$/.test(n)) return "media";
  return "document";
}

async function _scanDirectoryRecursive(dirHandle, prefix = "", depth = 0) {
  if (depth > 3) return;
  for await (const [name, handle] of dirHandle.entries()) {
    const fullPath = prefix ? `${prefix}/${name}` : name;
    if (handle.kind === "directory") {
      _vaultEntries.push({ name, size: 0, kind: "folder", path: prefix || "Phone Storage", handle });
      await _scanDirectoryRecursive(handle, fullPath, depth + 1);
    } else if (handle.kind === "file") {
      const f = await handle.getFile();
      _vaultEntries.push({ name, size: f.size, kind: _classifyVaultItem(name, f.type), path: prefix || dirHandle.name, handle });
    }
  }
}

function _renderVaultFiles() {
  const listEl = document.getElementById("vaultFileList");
  if (!listEl) return;
  const activeType = document.querySelector("[data-vault-type].active")?.dataset.vaultType || "all";
  const term = (document.getElementById("vaultSearchInput")?.value || "").trim().toLowerCase();
  document.getElementById("countAll").textContent = String(_vaultEntries.length);
  document.getElementById("countFolders").textContent = String(_vaultEntries.filter(f => f.kind === "folder").length);
  document.getElementById("countDoc").textContent = String(_vaultEntries.filter(f => f.kind === "document").length);
  document.getElementById("countMedia").textContent = String(_vaultEntries.filter(f => f.kind === "media").length);
  document.getElementById("countImg").textContent = String(_vaultEntries.filter(f => f.kind === "image").length);
  const filtered = _vaultEntries.filter(f => (activeType === "all" || f.kind === activeType) && (!term || f.name.toLowerCase().includes(term)));
  if (!filtered.length) {
    listEl.innerHTML = '<div class="placeholder">No matching items in this folder view.</div>';
    return;
  }
  listEl.innerHTML = filtered.slice(0, 150).map((f, idx) => `<div class="vault-file-card" data-vault-idx="${idx}"><div style="min-width:0;overflow:hidden;"><strong style="display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${f.kind === "folder" ? "📁" : f.kind === "image" ? "🖼️" : f.kind === "media" ? "🎬" : "📄"} ${escapeSearchHtml(f.name)}</strong><small style="color:var(--text-secondary);">${f.kind === "folder" ? "Directory" : Math.max(1, Math.round((f.size || 0) / 1024)) + " KB"} • ${escapeSearchHtml(f.path)}</small></div><span class="mini-pill">${f.kind === "folder" ? "Browse" : "Open"}</span></div>`).join("");
}

window.initDeviceVaultWorkspace = function () {
  const promptCard = document.getElementById("vaultPermissionPrompt"), body = document.getElementById("vaultExplorerBody");
  if (_vaultEntries.length && promptCard && body) { promptCard.style.display = "none"; body.style.display = "block"; _renderVaultFiles(); }
};

document.getElementById("vaultFileList")?.addEventListener("click", async (e) => {
  const card = e.target.closest("[data-vault-idx]");
  if (!card) return;
  const activeType = document.querySelector("[data-vault-type].active")?.dataset.vaultType || "all";
  const term = (document.getElementById("vaultSearchInput")?.value || "").trim().toLowerCase();
  const filtered = _vaultEntries.filter(f => (activeType === "all" || f.kind === activeType) && (!term || f.name.toLowerCase().includes(term)));
  const item = filtered[Number(card.dataset.vaultIdx)], pane = document.getElementById("vaultPreviewPane");
  if (!item || !pane) return;
  if (item.kind === "folder" && item.handle) { _vaultEntries = []; await _scanDirectoryRecursive(item.handle, item.name, 0); _renderVaultFiles(); return; }
  const fileObj = item.handle ? await item.handle.getFile() : item.file;
  if (!fileObj) return;
  const url = URL.createObjectURL(fileObj);
  pane.style.display = "block";
  const hdr = `<div style="display:flex;justify-content:space-between;margin-bottom:0.5rem;"><strong>${escapeSearchHtml(item.name)}</strong><button type="button" class="mini-pill" onclick="this.closest('#vaultPreviewPane').style.display='none'">Close</button></div>`;
  if (item.kind === "image") pane.innerHTML = hdr + `<img src="${url}" style="max-width:100%;max-height:320px;border-radius:12px;">`;
  else if (item.kind === "media") pane.innerHTML = hdr + ((fileObj.type || "").startsWith("audio/") ? `<audio controls src="${url}" style="width:100%;"></audio>` : `<video controls src="${url}" style="width:100%;max-height:320px;border-radius:12px;"></video>`);
  else pane.innerHTML = hdr + `<a href="${url}" download="${escapeSearchHtml(item.name)}" class="mini-pill">Open / Download</a><pre style="white-space:pre-wrap;max-height:240px;overflow:auto;font-size:0.82rem;color:#cbd5e1;margin-top:0.5rem;">${escapeSearchHtml((await fileObj.text().catch(() => "")).slice(0, 4000) || "File ready.")}</pre>`;
});

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("btnSearch")?.addEventListener("click", () => performSearch());
  document.getElementById("btnResultsSearch")?.addEventListener("click", () => performSearch(document.getElementById("resultsSearchInput")?.value));
  document.getElementById("btnStudioExplore")?.addEventListener("click", () => performSearch(document.getElementById("studioTopicInput")?.value));
  ["searchInput", "resultsSearchInput", "studioTopicInput"].forEach(id => { const el = document.getElementById(id); if (el) el.addEventListener("keypress", e => { if (e.key === "Enter" && !e.isComposing) performSearch(el.value); }); });
  document.querySelectorAll("[data-search-mode]").forEach(p => p.addEventListener("click", () => {
    document.querySelectorAll("[data-search-mode]").forEach(x => x.classList.remove("active"));
    p.classList.add("active");
    currentSearchMode = p.dataset.searchMode || "all";
    if (window.LominiiTelemetry) LominiiTelemetry.track("mode_switch", { topic: currentSearchMode });
    // Real switches — not decoration
    if (currentSearchMode === "news") {
      if (typeof switchToWorkspace === "function") switchToWorkspace("news");
    } else if (currentSearchMode === "research" || currentSearchMode === "learn") {
      if (typeof switchToWorkspace === "function") switchToWorkspace("researchLearn");
    } else {
      if (typeof switchToWorkspace === "function") switchToWorkspace("home");
      document.getElementById("searchInput")?.focus();
    }
  }));
  document.querySelectorAll("[data-news-cat]").forEach(p => p.addEventListener("click", () => {
    document.querySelectorAll("[data-news-cat]").forEach(x => x.classList.remove("active"));
    p.classList.add("active");
    loadNewsBucket(p.dataset.newsCat || "general", "newsList");
  }));
  document.querySelectorAll("[data-hot-cat]").forEach(p => p.addEventListener("click", () => {
    document.querySelectorAll("[data-hot-cat]").forEach(x => x.classList.remove("active"));
    p.classList.add("active");
    loadNewsBucket(p.dataset.hotCat || "hot", "hotNewsList");
  }));
  document.getElementById("btnHomeNewsSearch")?.addEventListener("click", () => {
    const q = (document.getElementById("homeNewsQuery")?.value || "").trim();
    if (!q) return;
    if (typeof switchToWorkspace === "function") switchToWorkspace("news");
    setTimeout(() => {
      if (typeof performSearch === "function") performSearch(q + " news");
    }, 200);
  });
  document.getElementById("homeNewsQuery")?.addEventListener("keypress", (e) => {
    if (e.key === "Enter") document.getElementById("btnHomeNewsSearch")?.click();
  });
  document.getElementById("btnMapPlaceSearch")?.addEventListener("click", async () => { const q = (document.getElementById("mapPlaceInput")?.value || "").trim(); if (!q) return; const hit = await _geocodeAndRenderMap("fullInteractiveMap", q, 13); const s = document.getElementById("mapCoordSummary"); if (s && hit) s.textContent = `${hit.display} (${hit.lat.toFixed(4)}, ${hit.lon.toFixed(4)})`; });
  document.getElementById("btnGrantFolderAccess")?.addEventListener("click", async () => {
    if (typeof window.showDirectoryPicker === "function") { try { const dir = await window.showDirectoryPicker(); _vaultEntries = []; await _scanDirectoryRecursive(dir, dir.name, 0); document.getElementById("vaultPermissionPrompt").style.display = "none"; document.getElementById("vaultExplorerBody").style.display = "block"; _renderVaultFiles(); return; } catch (_) {} }
    document.getElementById("fallbackFolderInput")?.click();
  });
  document.getElementById("fallbackFolderInput")?.addEventListener("change", e => {
    const files = Array.from(e.target.files || []), folders = new Set(); _vaultEntries = [];
    files.forEach(f => { const rel = f.webkitRelativePath || "", folder = rel.includes("/") ? rel.split("/")[0] : "Phone Storage"; if (!folders.has(folder)) { folders.add(folder); _vaultEntries.push({ name: folder, size: 0, kind: "folder", path: "Device Memory" }); } _vaultEntries.push({ name: f.name, size: f.size, kind: _classifyVaultItem(f.name, f.type), path: folder, file: f }); });
    document.getElementById("vaultPermissionPrompt").style.display = "none"; document.getElementById("vaultExplorerBody").style.display = "block"; _renderVaultFiles();
  });
  document.querySelectorAll("[data-vault-type]").forEach(b => b.addEventListener("click", () => { document.querySelectorAll("[data-vault-type]").forEach(x => x.classList.remove("active")); b.classList.add("active"); _renderVaultFiles(); }));
  document.getElementById("vaultSearchInput")?.addEventListener("input", _renderVaultFiles);
});

/* ---- News screen (20 stacked) ---- */
window._newsScreenCat = window._newsScreenCat || "general";

function renderNewsStack(articles) {
  const stack = document.getElementById("newsScreenStack");
  if (!stack) return;
  const list = Array.isArray(articles) ? articles.slice(0, 20) : [];
  if (!list.length) {
    stack.innerHTML = '<div class="loading-text">No news in this category yet.</div>';
    return;
  }
  stack.innerHTML = list.map((a) => {
    const title = escapeSearchHtml(a.title || "Untitled");
    const url = a.url || "#";
    const source = escapeSearchHtml(a.source || "");
    const when = escapeSearchHtml(a.published_at || a.publishedAt || "");
    const img = a.image || a.image_url || a.thumbnail || "";
    const imgTag = img
      ? `<img src="${escapeSearchHtml(img)}" alt="" loading="lazy" onerror="this.style.display='none'">`
      : "";
    const safeHref = escapeSearchHtml(url);
    return `<article class="news-stack-card">
      ${imgTag}
      <div class="news-stack-body">
        <a href="${safeHref}" target="_blank" rel="noopener noreferrer">${title}</a>
        <div class="news-stack-meta">${source}${when ? " · " + when : ""}</div>
      </div>
    </article>`;
  }).join("");
}

async function loadNewsScreen(category) {
  const cat = (category || window._newsScreenCat || "general").toLowerCase();
  window._newsScreenCat = cat;
  const stack = document.getElementById("newsScreenStack");
  if (stack) stack.innerHTML = '<div class="loading-text">Loading news…</div>';
  document.querySelectorAll("[data-news-screen-cat]").forEach((btn) => {
    btn.classList.toggle("active", (btn.dataset.newsScreenCat || "") === cat);
  });
  try {
    const res = await apiFetch("/api/news?category=" + encodeURIComponent(cat));
    const data = await res.json();
    const articles = data.articles || data || [];
    renderNewsStack(articles);
  } catch (_) {
    if (stack) stack.innerHTML = '<div class="loading-text">News unavailable right now.</div>';
  }
}

window.initNewsScreen = function initNewsScreen() {
  document.querySelectorAll("[data-news-screen-cat]").forEach((btn) => {
    if (btn.dataset.boundNewsCat) return;
    btn.dataset.boundNewsCat = "1";
    btn.addEventListener("click", () => loadNewsScreen(btn.dataset.newsScreenCat));
  });
  loadNewsScreen(window._newsScreenCat || "general");
};


window.initFullMapWorkspace = async function initFullMapWorkspace() {
  const summary = document.getElementById("mapCoordSummary");
  const mapEl = document.getElementById("fullInteractiveMap");
  if (!mapEl) return;

  if (summary) summary.textContent = "Requesting location (for map only)…";

  const paint = async (lat, lon, label) => {
    if (typeof L === "undefined") {
      if (summary) summary.textContent = "Map library not loaded.";
      return;
    }
    mapEl.innerHTML = "";
    if (mapEl._leafletMap) {
      try { mapEl._leafletMap.remove(); } catch (_) {}
    }
    const map = L.map(mapEl).setView([lat, lon], 12);
    mapEl._leafletMap = map;
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap"
    }).addTo(map);
    L.marker([lat, lon]).addTo(map).bindPopup(label || "Location").openPopup();
    setTimeout(function(){ try{ map.invalidateSize(true);}catch(e){} }, 100);
    setTimeout(function(){ try{ map.invalidateSize(true);}catch(e){} }, 400);
    setTimeout(function(){ try{ map.invalidateSize(true);}catch(e){} }, 1000);
    if (summary) summary.textContent = (label || "Location") + " (" + lat.toFixed(4) + ", " + lon.toFixed(4) + ")";
  };

  // Place search button
  const btn = document.getElementById("btnMapPlaceSearch");
  if (btn && !btn.dataset.mapBound) {
    btn.dataset.mapBound = "1";
    btn.addEventListener("click", async () => {
      const q = (document.getElementById("mapPlaceInput")?.value || "").trim();
      if (!q) return;
      if (summary) summary.textContent = "Searching place…";
      const hit = await _geocodeAndRenderMap("fullInteractiveMap", q, 13);
      if (summary) {
        summary.textContent = hit
          ? (hit.display + " (" + hit.lat.toFixed(4) + ", " + hit.lon.toFixed(4) + ")")
          : "Place not found. Try another name.";
      }
    });
  }

  // Geolocation with visible fallback
  if (!navigator.geolocation) {
    if (summary) summary.textContent = "Geolocation unavailable. Showing default map — search a city above.";
    paint(9.0820, 8.6753, "Nigeria (default)");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const lat = pos.coords.latitude;
      const lon = pos.coords.longitude;
      let label = lat.toFixed(4) + ", " + lon.toFixed(4);
      try {
        const url = "https://nominatim.openstreetmap.org/reverse?format=json&lat=" +
          encodeURIComponent(lat) + "&lon=" + encodeURIComponent(lon);
        const data = await (await fetch(url, { headers: { "Accept": "application/json" } })).json();
        if (data && data.display_name) label = data.display_name;
      } catch (_) {}
      await paint(lat, lon, label);
    },
    (err) => {
      if (summary) {
        summary.textContent = "Location permission denied or failed. Search a city or place above.";
      }
      console.warn("geolocation", err && err.message);
      if (summary) summary.textContent = "Location denied or failed. Showing default map — search a place above.";
      paint(9.0820, 8.6753, "Nigeria (default)");
    },
    { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 }
  );
};


const HOT_NEWS_REFRESH_MS = 120000;
if (!window._hotNewsTimer) {
  window._hotNewsTimer = setInterval(function () {
    if (document.getElementById("homeView") && document.getElementById("homeView").style.display !== "none") {
      if (typeof loadNewsBucket === "function") {
        loadNewsBucket("hot", "hotNewsList");
        loadNewsBucket("general", "newsList");
      }
    }
  }, HOT_NEWS_REFRESH_MS);
}
