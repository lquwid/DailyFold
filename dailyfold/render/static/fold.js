/* The Daily Fold: progressive enhancements. The paper reads completely without this file. */
(() => {
  const doc = document.documentElement;
  const paper = document.querySelector(".paper");
  if (!paper) return;
  const edition = paper.dataset.edition || "today";
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const store = {
    get(key, fallback) {
      try { const v = localStorage.getItem("df:" + key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem("df:" + key, JSON.stringify(value)); } catch { /* storage unavailable */ }
    },
  };

  /* ---- theme and text size ---------------------------------------------------------- */
  const themeButtons = document.querySelectorAll("[data-theme-set]");
  function applyTheme(choice) {
    if (choice === "light" || choice === "dark") doc.setAttribute("data-theme", choice);
    else if (themeButtons.length) doc.removeAttribute("data-theme");
    themeButtons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.themeSet === choice)));
  }
  if (themeButtons.length) applyTheme(store.get("theme", "auto"));
  themeButtons.forEach((b) => b.addEventListener("click", () => { store.set("theme", b.dataset.themeSet); applyTheme(b.dataset.themeSet); }));

  let scale = store.get("scale", 1);
  const applyScale = () => doc.style.setProperty("--scale", String(scale));
  applyScale();
  document.querySelectorAll("[data-scale]").forEach((b) => b.addEventListener("click", () => {
    const step = Number(b.dataset.scale);
    scale = step === 0 ? 1 : Math.min(1.35, Math.max(0.85, Math.round((scale + step * 0.075) * 1000) / 1000));
    store.set("scale", scale);
    applyScale();
  }));

  /* ---- folio bar, progress and current section ------------------------------------- */
  const folio = document.querySelector("[data-folio]");
  const mast = document.querySelector(".masthead");
  const label = document.querySelector("[data-folio-label]");
  const stops = [...document.querySelectorAll("[data-stop]")];
  const sections = [...document.querySelectorAll("main > section[id]")];
  let ticking = false;
  function onScroll() {
    ticking = false;
    const y = window.scrollY;
    const max = Math.max(1, doc.scrollHeight - window.innerHeight);
    if (folio) {
      folio.classList.toggle("show", y > (mast ? mast.offsetHeight - 30 : 200));
      folio.style.setProperty("--progress", String(Math.min(1, y / max)));
    }
    let current = null;
    for (const s of sections) if (s.getBoundingClientRect().top < 90) current = s;
    const line = current ? current.dataset.line : "";
    if (folio) { if (line) folio.dataset.line = line; else delete folio.dataset.line; }
    if (label) {
      const heading = current && current.querySelector(".sec-title");
      label.textContent = heading ? heading.textContent : "Front page";
    }
    stops.forEach((a) => a.classList.toggle("on", !!current && a.dataset.stop === current.id));
  }
  addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(onScroll); } }, { passive: true });
  onScroll();

  /* ---- resume where you left off ---------------------------------------------------- */
  const resume = document.querySelector("[data-resume]");
  const saved = store.get("pos:" + edition, 0);
  if (resume && saved > 800 && !location.hash) {
    resume.hidden = false;
    resume.addEventListener("click", () => { window.scrollTo({ top: saved, behavior: reduceMotion ? "auto" : "smooth" }); resume.hidden = true; });
    setTimeout(() => { resume.hidden = true; }, 9000);
  }
  const savePos = () => store.set("pos:" + edition, Math.round(window.scrollY));
  addEventListener("pagehide", savePos);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") savePos(); });

  /* ---- charts replay their draw-in when they scroll into view ---------------------- */
  if (!reduceMotion && "IntersectionObserver" in window) {
    const io = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("replay"); io.unobserve(e.target); }
    }), { threshold: 0.3 });
    document.querySelectorAll(".chart").forEach((c) => io.observe(c));
  }

  /* ---- tabs (radar and satellite) --------------------------------------------------- */
  document.querySelectorAll("[data-tabs]").forEach((list) => {
    const tabs = [...list.querySelectorAll("[role=tab]")];
    const select = (tab) => {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute("aria-selected", String(on));
        const panel = document.getElementById(t.getAttribute("aria-controls"));
        if (panel) panel.hidden = !on;
      });
      if (tab.hasAttribute("data-live")) startLiveRadar(document.getElementById(tab.getAttribute("aria-controls")));
    };
    tabs.forEach((t) => t.addEventListener("click", () => select(t)));
    const first = tabs.find((t) => t.getAttribute("aria-selected") === "true");
    if (first && first.hasAttribute("data-live")) select(first);
  });

  /* ---- front maps: swipe between steps; the close-up turns to the front being read --- */
  const stepTo = (fig, tab) => { if (tab && tab.getAttribute("aria-selected") !== "true") tab.click(); };
  document.querySelectorAll("[data-swipe]").forEach((fig) => {
    const tabs = [...fig.querySelectorAll("[role=tab]")];
    let x0 = null, y0 = null;
    fig.addEventListener("touchstart", (ev) => { x0 = ev.touches[0].clientX; y0 = ev.touches[0].clientY; }, { passive: true });
    fig.addEventListener("touchend", (ev) => {
      if (x0 === null) return;
      const dx = ev.changedTouches[0].clientX - x0, dy = ev.changedTouches[0].clientY - y0;
      x0 = null;
      if (Math.abs(dx) < 50 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
      const i = tabs.findIndex((t) => t.getAttribute("aria-selected") === "true");
      stepTo(fig, tabs[Math.min(tabs.length - 1, Math.max(0, i + (dx < 0 ? 1 : -1)))]);
    });
  });
  const follow = document.querySelector("[data-follow]");
  const items = [...document.querySelectorAll(".fronts [data-map]")];
  if (follow && items.length && "IntersectionObserver" in window) {
    const seen = new IntersectionObserver((entries) => {
      if (!window.matchMedia("(min-width: 760px)").matches) return;
      const hit = entries.filter((en) => en.isIntersecting).map((en) => en.target)[0];
      if (!hit) return;
      items.forEach((li) => li.classList.toggle("fr-here", li === hit));
      stepTo(follow, follow.querySelector(`[aria-controls="p-${hit.dataset.map}"]`));
    }, { rootMargin: "-35% 0px -50% 0px" });
    items.forEach((li) => seen.observe(li));
  }

  function load(tag, attrs) {
    return new Promise((resolve, reject) => {
      const el = document.createElement(tag);
      Object.assign(el, attrs);
      el.onload = resolve; el.onerror = reject;
      document.head.appendChild(el);
    });
  }

  async function startLiveRadar(panel) {
    if (!panel || panel.dataset.ready) return;
    panel.dataset.ready = "1";
    const status = panel.querySelector("[data-live-time]");
    try {
      await load("link", { rel: "stylesheet", href: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" });
      await load("script", { src: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" });
    } catch {
      status.textContent = "The live map needs a connection.";
      return;
    }
    const lat = Number(panel.dataset.lat), lon = Number(panel.dataset.lon);
    const dark = doc.dataset.theme === "dark" || (!doc.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
    // Open on the whole Northeast, a little west of home, where the weather comes from, so the
    // first view shows rain or snow on its way even when it's dry overhead. Pinch to zoom in.
    const map = L.map(panel.querySelector(".live-map"), { zoomControl: false, attributionControl: true }).setView([lat - 1, lon - 4], 5);
    // Esri's gray canvas needs no key (CARTO's basemaps began requiring one). Place names sit in
    // their own pane above the radar. If Esri's tiles fail, fall back to OpenStreetMap's.
    const esri = (name) => `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_${dark ? "Dark" : "Light"}_Gray_${name}/MapServer/tile/{z}/{y}/{x}`;
    map.createPane("labels");
    map.getPane("labels").style.zIndex = 450;
    map.getPane("labels").style.pointerEvents = "none";
    const base = L.tileLayer(esri("Base"), { maxZoom: 10, attribution: "Map © Esri, HERE, Garmin, © OpenStreetMap contributors" }).addTo(map);
    const names = L.tileLayer(esri("Reference"), { maxZoom: 10, pane: "labels" }).addTo(map);
    let failed = 0;
    base.on("tileerror", () => {
      if (++failed !== 4) return;
      map.removeLayer(base);
      map.removeLayer(names);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 10, zIndex: 0, attribution: "© OpenStreetMap contributors" }).addTo(map);
    });
    L.circleMarker([lat, lon], { radius: 5, weight: 2, color: "#fff", fillColor: "#0A4AB0", fillOpacity: 1 }).addTo(map);
    let info;
    try { info = await (await fetch("https://api.rainviewer.com/public/weather-maps.json", { cache: "no-store" })).json(); }
    catch { try { info = JSON.parse(panel.dataset.frames || "{}"); } catch { info = {}; } }
    const host = info.host;
    const frames = ((info.radar && info.radar.past) || info.frames || []).slice(-12);
    if (!host || !frames.length) { status.textContent = "No radar frames available right now."; return; }
    const layers = frames.map((f) => L.tileLayer(`${host}${f.path}/256/{z}/{x}/{y}/2/1_1.png`, {
      opacity: 0, maxNativeZoom: 7, maxZoom: 10, attribution: "Radar: RainViewer",
    }).addTo(map));
    let i = frames.length - 1, playing = !reduceMotion, timer = null;
    const show = (n) => {
      layers.forEach((l, k) => l.setOpacity(k === n ? 0.78 : 0));
      const t = new Date(frames[n].time * 1000);
      status.textContent = t.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) + (n === frames.length - 1 ? " · latest" : "");
    };
    const tick = () => { i = (i + 1) % frames.length; show(i); timer = setTimeout(tick, i === frames.length - 1 ? 1600 : 550); };
    show(i);
    if (playing) timer = setTimeout(tick, 900);
    const play = panel.querySelector("[data-play]");
    play.addEventListener("click", () => {
      playing = !playing;
      play.textContent = playing ? "Pause" : "Play";
      play.setAttribute("aria-pressed", String(playing));
      clearTimeout(timer);
      if (playing) tick();
    });
  }

  /* ---- worked example, one step at a time ------------------------------------------- */
  document.querySelectorAll("[data-steps]").forEach((box) => {
    const steps = [...box.querySelectorAll(".step")];
    const next = box.querySelector("[data-next]");
    const answer = box.querySelector(".answer");
    if (!next || steps.length < 2) return;
    let shown = 1;
    steps.forEach((s, k) => { s.hidden = k >= shown; });
    if (answer) answer.hidden = true;
    next.hidden = false;
    next.addEventListener("click", () => {
      if (shown < steps.length) { steps[shown].hidden = false; shown += 1; }
      else if (answer) { answer.hidden = false; next.hidden = true; }
      if (shown === steps.length && answer && answer.hidden) next.textContent = "Show the answer";
    });
  });

  /* ---- checklists, lesson progress and feedback persist per edition ----------------- */
  document.querySelectorAll("input[data-persist]").forEach((box) => {
    const key = "chk:" + edition + ":" + box.dataset.persist;
    box.checked = !!store.get(key, false);
    box.addEventListener("change", () => store.set(key, box.checked));
  });
  const feedbackUrl = paper.dataset.feedback;
  function send(ref, value, text) {
    if (!feedbackUrl) return;
    const body = { edition, ref, value, at: new Date().toISOString() };
    if (text) body.text = text;
    fetch(feedbackUrl, { method: "POST", body: JSON.stringify(body) }).catch(() => {});
  }
  document.querySelectorAll("[data-fb]").forEach((b) => {
    const key = "fb:" + edition + ":" + b.dataset.fb;
    if (store.get(key, null) === b.dataset.value) b.setAttribute("aria-pressed", "true");
    b.addEventListener("click", () => {
      b.parentElement.querySelectorAll("[data-fb]").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
      store.set(key, b.dataset.value);
      send(b.dataset.fb, b.dataset.value);
    });
  });
  /* ---- notes for the editor: typed or spoken under each article, saved on the phone and
     sent to a Claude Code session as a ready-made request with the article's context ---- */
  const PROMPTS = { front: "prompts/front.md", weather: "prompts/weather_local.md", world: "prompts/weather_world.md",
                    science: "prompts/science.md", lesson: "prompts/lesson.md", ai: "prompts/ai.md" };
  const clean = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");
  function noteContext(box) {
    const section = box.closest("section[id]");
    const article = box.closest("article");
    const scope = article || section || box;
    return {
      section: clean(section && section.querySelector(".sec-title")) || (section ? section.id : ""),
      sectionId: section ? section.id : "",
      headline: article ? clean(article.querySelector(".headline")) : "",
      kicker: article ? clean(article.querySelector(".kicker")) : "",
      sources: [...scope.querySelectorAll(":scope .sources a")].slice(0, 3).map((a) => a.href),
      link: location.origin + location.pathname + "#" + (article && article.id ? article.id : (section ? section.id : "")),
    };
  }
  const allNotes = () => {
    const out = [];
    try {
      for (let i = 0; i < localStorage.length; i += 1) {
        const k = localStorage.key(i);
        if (k && k.startsWith("df:note:")) { const n = JSON.parse(localStorage.getItem(k)); if (n && n.text) out.push(n); }
      }
    } catch { /* storage unavailable */ }
    return out.sort((a, b) => (a.edition + a.order).localeCompare(b.edition + b.order));
  };
  // The panel at the bottom gathers this issue's notes only; notes on other issues stay on those pages.
  const issueNotes = () => allNotes().filter((n) => n.edition === edition);
  function describe(n) {
    const lines = [`Section: ${n.section}${PROMPTS[n.sectionId] ? ` (${PROMPTS[n.sectionId]})` : ""}`];
    if (n.headline) lines.push(`Article: "${n.headline}"${n.kicker ? ` [${n.kicker}]` : ""}`);
    const vote = store.get("fb:" + n.edition + ":" + n.ref, null);
    if (vote) lines.push(`Reaction: ${vote === "more" ? "more like this" : "less of this"}`);
    if (n.sources && n.sources.length) lines.push(`Sources: ${n.sources.join(" ")}`);
    lines.push(`Page: ${n.link}`);
    lines.push(`Note: ${n.text}`);
    return lines.join("\n");
  }
  function request(list) {
    const editions = [...new Set(list.map((n) => n.edition))].join(", ");
    return `Reader feedback on The Daily Fold (edition ${editions}). Please change the paper's prompts, templates or code so future editions reflect it, and explain what you changed.\n\n`
      + list.map(describe).join("\n\n");
  }
  async function deliver(text, status) {
    try {
      if (navigator.share) { await navigator.share({ title: "Daily Fold feedback", text }); status.textContent = "Shared"; return; }
    } catch (err) { if (err && err.name === "AbortError") return; }
    try { await navigator.clipboard.writeText(text); status.textContent = "Copied: paste it into Claude"; }
    catch { window.prompt("Copy this and paste it into Claude:", text); }
  }
  const panel = document.querySelector("[data-notes-panel]");
  function refreshPanel() {
    if (!panel) return;
    const list = issueNotes();
    panel.hidden = list.length === 0;
    const ol = panel.querySelector("[data-notes-list]");
    ol.replaceChildren(...list.map((n) => {
      const li = document.createElement("li");
      const b = document.createElement("b");
      b.textContent = n.headline || n.section;
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = n.headline ? ` ${n.section}` : "";
      const p = document.createElement("p");
      p.textContent = n.text;
      li.append(b, meta, p);
      return li;
    }));
  }
  if (panel) {
    const status = panel.querySelector("[data-notes-status]");
    panel.querySelector("[data-notes-send]").addEventListener("click", () => deliver(request(issueNotes()), status));
    panel.querySelector("[data-notes-clear]").addEventListener("click", () => {
      if (!window.confirm("Clear the notes on this issue?")) return;
      issueNotes().forEach((n) => { try { localStorage.removeItem("df:note:" + n.edition + ":" + n.ref); } catch { /* ignore */ } });
      document.querySelectorAll("[data-note]").forEach((t) => { t.value = ""; t.dispatchEvent(new Event("input")); });
      refreshPanel();
    });
  }
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  let order = 0;
  document.querySelectorAll("[data-fb-box]").forEach((box) => {
    const ref = box.dataset.fbBox;
    const key = "note:" + edition + ":" + ref;
    const area = box.querySelector("[data-note]");
    const actions = box.querySelector(".fb-actions");
    const save = box.querySelector("[data-note-save]");
    const sendBtn = box.querySelector("[data-note-send]");
    const status = box.querySelector(".fb-status");
    const mic = box.querySelector("[data-mic]");
    const myOrder = String(order += 1).padStart(3, "0");
    const grow = () => { area.style.height = "auto"; area.style.height = area.scrollHeight + 2 + "px"; };
    const saved = store.get(key, null);
    if (saved && saved.text) { area.value = saved.text; actions.hidden = false; sendBtn.hidden = false; status.textContent = "Saved"; }
    // Notes save as you type (and when you leave the box or the page), so nothing typed or
    // dictated is lost for want of a tap. The editor's feedback channel gets a note once it settles.
    let timer = null;
    let sent = (saved && saved.text) || "";
    const persist = () => {
      clearTimeout(timer);
      timer = null;
      const text = area.value.trim();
      const current = (store.get(key, null) || {}).text || "";
      if (text === current) return text;
      if (!text) {
        try { localStorage.removeItem("df:" + key); } catch { /* ignore */ }
        status.textContent = current ? "Removed" : "";
        sendBtn.hidden = true;
      } else {
        store.set(key, { ref, edition, order: myOrder, text, at: new Date().toISOString(), ...noteContext(box) });
        status.textContent = "Saved";
        sendBtn.hidden = false;
      }
      refreshPanel();
      return text;
    };
    const settle = () => {
      const text = persist();
      if (text && text !== sent) { sent = text; send(ref, "note", text); }
    };
    area.addEventListener("input", () => {
      grow();
      actions.hidden = !area.value.trim() && !(store.get(key, null) || {}).text;
      clearTimeout(timer);
      timer = setTimeout(persist, 600);
    });
    area.addEventListener("focus", grow);
    area.addEventListener("blur", settle);
    window.addEventListener("pagehide", settle);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") settle(); });
    save.addEventListener("click", settle);
    sendBtn.addEventListener("click", () => {
      const n = store.get(key, null);
      if (n) deliver(request([n]), status);
    });
    if (Speech && mic) {
      mic.hidden = false;
      let rec = null;
      mic.addEventListener("click", () => {
        if (rec) { rec.stop(); return; }
        rec = new Speech();
        rec.lang = document.documentElement.lang || "en-US";
        rec.interimResults = true;
        rec.continuous = true;
        const before = area.value.trim();
        rec.onresult = (ev) => {
          const said = [...ev.results].map((r) => r[0].transcript).join(" ").trim();
          area.value = (before ? before + " " : "") + said;
          area.dispatchEvent(new Event("input"));
        };
        const end = () => { rec = null; mic.setAttribute("aria-pressed", "false"); settle(); };
        rec.onend = end;
        rec.onerror = (ev) => { status.textContent = ev.error === "not-allowed" ? "Microphone blocked: use the keyboard's mic" : ""; end(); };
        mic.setAttribute("aria-pressed", "true");
        status.textContent = "Listening… tap the mic to stop";
        actions.hidden = false;
        rec.start();
      });
    }
  });
  refreshPanel();

  document.querySelectorAll("[data-done]").forEach((b) => {
    const key = "done:" + edition + ":" + b.dataset.done;
    const mark = (on) => { b.setAttribute("aria-pressed", String(on)); b.textContent = on ? "Lesson complete" : "Mark lesson complete"; };
    mark(!!store.get(key, false));
    b.addEventListener("click", () => {
      const on = b.getAttribute("aria-pressed") !== "true";
      store.set(key, on); mark(on);
      if (on) send(b.dataset.done, "complete");
    });
  });

  /* ---- code blocks get a copy button ------------------------------------------------ */
  document.querySelectorAll("pre[data-copy]").forEach((pre) => {
    const button = document.createElement("button");
    button.type = "button"; button.className = "copy"; button.textContent = "Copy";
    button.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(pre.innerText); button.textContent = "Copied"; }
      catch {
        const range = document.createRange(); range.selectNodeContents(pre);
        const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
        button.textContent = "Selected";
      }
      setTimeout(() => { button.textContent = "Copy"; }, 1800);
    });
    pre.parentElement.appendChild(button);
  });

  /* ---- keep the screen on while reading --------------------------------------------- */
  const wakeBtn = document.querySelector("[data-wake]");
  const wakeNote = document.querySelector("[data-wake-note]");
  let lock = null;
  async function setWake(on) {
    try {
      if (on) { lock = await navigator.wakeLock.request("screen"); }
      else if (lock) { await lock.release(); lock = null; }
      wakeBtn.setAttribute("aria-pressed", String(on));
      store.set("wake", on);
    } catch {
      wakeBtn.setAttribute("aria-pressed", "false");
      if (wakeNote) wakeNote.hidden = false;
    }
  }
  if (wakeBtn) {
    if (!("wakeLock" in navigator)) { wakeBtn.disabled = true; if (wakeNote) wakeNote.hidden = false; }
    wakeBtn.addEventListener("click", () => setWake(wakeBtn.getAttribute("aria-pressed") !== "true"));
    if (store.get("wake", false) && "wakeLock" in navigator) setWake(true);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && store.get("wake", false) && "wakeLock" in navigator) setWake(true);
    });
  }

  /* ---- full screen and install (outside the installed app) -------------------------- */
  const standalone = matchMedia("(display-mode: fullscreen), (display-mode: standalone)").matches;
  const fsRow = document.querySelector("[data-needs-fullscreen]");
  if (fsRow && document.fullscreenEnabled && !standalone && paper.dataset.mode !== "fragment") {
    fsRow.hidden = false;
    fsRow.querySelector("[data-fullscreen]").addEventListener("click", () => doc.requestFullscreen({ navigationUI: "hide" }).catch(() => {}));
  }
  const installRow = document.querySelector("[data-needs-install]");
  let deferred = null;
  addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault(); deferred = e;
    if (installRow) installRow.hidden = false;
  });
  if (installRow) installRow.querySelector("[data-install]").addEventListener("click", async () => {
    if (!deferred) return;
    deferred.prompt(); await deferred.userChoice.catch(() => null);
    deferred = null; installRow.hidden = true;
  });

  /* ---- offline reading -------------------------------------------------------------- */
  if (paper.dataset.sw && "serviceWorker" in navigator) {
    navigator.serviceWorker.register(paper.dataset.sw).catch(() => {});
  }
})();
