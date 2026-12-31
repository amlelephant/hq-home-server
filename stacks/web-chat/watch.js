// The movie player. It keeps the place on vault, so any device, or Jellyfin's TV app, carries on from there.
(() => {
  "use strict";
  const $ = id => document.getElementById(id), HOME = "/watch", film = $("film"), box = $("cinema"), seek = $("seek");
  let now = null, about = null, want = null, asked = 0, dragging = false, still = 0, count = 0, changed = false;
  const clock = s => {
    s = Math.max(0, Math.floor(s));
    const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, two = n => String(n).padStart(2, "0");
    return (h ? h + ":" + two(m) : m) + ":" + two(s % 60);
  };
  const say = words => { $("trouble").textContent = words; $("trouble").hidden = !words; };
  const keep = (name, value) => { try { if (value === undefined) return localStorage.getItem(name); localStorage.setItem(name, value); } catch { return null; } };

  // ---- what this browser can't play opens in Jellyfin instead
  const plays = kind => !!kind && film.canPlayType(kind) !== "";
  for (const b of document.querySelectorAll("[data-play]")) {
    if (plays(b.dataset.kind)) continue;
    b.dataset.no = "1";
    const other = b.nextElementSibling;
    if (b.classList.contains("play") && other && other.classList.contains("other")) { b.hidden = true; other.hidden = false; }
    if ("again" in b.dataset) b.hidden = true;
  }

  // ---- starting. The film's address and place are on the button, so play() runs straight from the tap: iPhones insist on that
  function start(id, at) {
    now = { id, length: 0 }; about = null; want = at || null; asked = Date.now();
    clearInterval(count); $("upnext").hidden = true; $("after").hidden = true; $("words").hidden = true; say("");
    $("name").textContent = ""; $("sub").textContent = "";
    film.replaceChildren();
    film.src = `${HOME}/video/${id}` + (at ? `#t=${at}` : "");
    film.playbackRate = film.defaultPlaybackRate = Number($("speed").value);
    film.play().catch(stuck);
    draw(); learn(id);
  }
  const stuck = e => { if (e.name !== "AbortError") { box.classList.remove("busy"); say(e.name === "NotAllowedError" ? "Press play to start." : "Couldn't play that. Press play to try again."); } };
  async function learn(id) {
    let got = null;
    try { got = await fetch(`${HOME}/state/${id}`); } catch { /* the film may still play */ }
    if (!now || now.id !== id || !got) return;
    if (got.status === 401) return location.reload();
    if (!got.ok) return;
    about = await got.json();
    if (!now || now.id !== id) return;
    now.length = about.length;
    $("name").textContent = about.title; $("sub").textContent = about.sub;
    $("after").hidden = !about.next || !plays(about.next.kind);
    if (about.words.length) {
      const wanted = keep("hq-words") || "";
      $("words").replaceChildren(new Option("Subtitles off", ""), ...about.words.map(w => new Option(w.name, w.index)));
      $("words").hidden = false;
      const same = about.words.find(w => w.lang === wanted);
      if (same) { $("words").value = same.index; subtitles(); }
    }
    if ("mediaSession" in navigator) navigator.mediaSession.metadata = new MediaMetadata({ title: about.sub || about.title, artist: about.sub ? about.title : "" });
    draw();
  }
  function subtitles() {
    film.replaceChildren();
    for (const t of film.textTracks) t.mode = "disabled";
    const w = about && about.words.find(x => String(x.index) === $("words").value);
    if (!w) return;
    const track = Object.assign(document.createElement("track"), { kind: "subtitles", label: w.name, srclang: w.lang, src: `${HOME}/words/${now.id}/${w.index}`, default: true });
    film.append(track); track.track.mode = "showing"; track.track.oncuechange = lift;
  }
  // subtitles move up while the controls are showing
  function lift() {
    const up = !box.classList.contains("quiet");
    for (const t of film.textTracks) for (const c of t.activeCues || []) if ((c.line === -4) !== up) c.line = up ? -4 : "auto";
  }
  $("words").onchange = () => { const w = about.words.find(x => String(x.index) === $("words").value); keep("hq-words", w ? w.lang : ""); subtitles(); };

  function open(button) {
    if (!box.hidden) return;
    history.pushState({ film: true }, ""); box.hidden = false; document.documentElement.style.overflow = "hidden";
    start(button.dataset.play, Number(button.dataset.at)); wake(); $("toggle").focus({ preventScroll: true });
  }
  async function close() {
    if (box.hidden) return;
    clearInterval(count);
    const saving = film.ended || !now ? null : save();
    now = null; film.pause(); film.removeAttribute("src"); film.replaceChildren(); film.load();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    box.hidden = true; document.documentElement.style.overflow = "";
    await saving;
    if (changed) location.reload();  // the page shows the new place
  }
  $("shut").onclick = () => history.back();
  addEventListener("popstate", close);

  // ---- the place
  const place = () => want !== null ? want : film.currentTime;
  const length = () => film.duration && isFinite(film.duration) ? film.duration : now ? now.length : 0;
  async function save(finished = false) {
    if (!now || (want !== null && !finished)) return;
    const id = now.id, at = place();
    asked = Date.now(); changed = true;
    finished = finished || (length() > 0 && at > length() * .95);  // the credits don't count
    try {
      const got = await fetch(`${HOME}/place`, { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id, at, finished }) });
      if (!got.ok) throw 0;
      if ($("trouble").dataset.save) { delete $("trouble").dataset.save; say(""); }
    } catch { $("trouble").dataset.save = "1"; say("Your place isn't being saved right now."); }
  }
  function draw() {
    const all = length(), at = dragging ? Number(seek.value) : place();
    if (!dragging) { seek.max = Math.max(1, Math.floor(all)); seek.value = at; }
    seek.style.setProperty("--at", (all ? 100 * at / all : 0) + "%");
    $("gone").textContent = clock(at); $("left").textContent = all ? "-" + clock(all - at) : "";
    seek.setAttribute("aria-valuetext", clock(at));
  }
  function go(at) {
    at = Math.min(Math.max(0, at), Math.max(0, length() - 1));
    if (film.readyState < 1) want = at; else film.currentTime = at;
    clearInterval(count); $("upnext").hidden = true; draw(); wake();
  }
  film.addEventListener("loadedmetadata", () => {
    if (want !== null && Math.abs(film.currentTime - want) > 2) film.currentTime = want;  // browsers that skip the #t= part
    want = null; draw();
  });
  film.addEventListener("timeupdate", () => { draw(); if (!film.paused && Date.now() - asked > 10000) save(); });
  film.addEventListener("play", () => { box.classList.add("going"); $("toggle").setAttribute("aria-label", "Pause"); say(""); wake(); });
  film.addEventListener("pause", () => { box.classList.remove("going"); $("toggle").setAttribute("aria-label", "Play"); wake(); if (now && !film.ended) save(); });
  for (const e of ["waiting", "loadstart"]) film.addEventListener(e, () => { if (now) box.classList.add("busy"); });
  for (const e of ["playing", "pause", "error", "canplay"]) film.addEventListener(e, () => box.classList.remove("busy"));
  film.addEventListener("error", () => {
    if (!now || !film.getAttribute("src")) return;
    if (want === null) want = film.currentTime;
    box.classList.remove("going"); say(film.error && film.error.code > 2 ? "This browser can't play that file. Open it in Jellyfin instead." : "It stopped loading. Press play to try again."); wake();
  });
  film.addEventListener("ended", () => {
    save(true); wake();
    if (document.fullscreenElement !== box && film.webkitDisplayingFullscreen) film.webkitExitFullscreen();
    if (!about || !about.next || !plays(about.next.kind)) return;
    let left = 8;
    const tell = () => { $("nextnow").textContent = `Play now (${left})`; };
    $("nextname").textContent = about.next.name; $("upnext").hidden = false; tell();
    clearInterval(count);
    count = setInterval(() => { left -= 1; if (left <= 0) next(); else tell(); }, 1000);
  });
  const next = () => { const n = about && about.next; if (!n) return; if (!film.ended) save(); start(n.id, n.at); };
  $("nextnow").onclick = next; $("after").onclick = next;
  $("nextno").onclick = () => { clearInterval(count); $("upnext").hidden = true; };

  // ---- controls
  const toggle = () => {
    if (!now) return;
    if (film.error) { const at = want || 0; return start(now.id, at); }
    if (film.paused) film.play().catch(stuck); else film.pause();
  };
  function wake() {
    box.classList.remove("quiet"); lift(); clearTimeout(still);
    still = setTimeout(() => { if (!film.paused && !dragging && !box.querySelector("select:focus")) { box.classList.add("quiet"); lift(); } }, 3000);
  }
  $("toggle").onclick = toggle; $("back").onclick = () => go(place() - 10); $("ahead").onclick = () => go(place() + 10);
  seek.oninput = () => { dragging = true; draw(); wake(); };
  seek.onchange = () => { dragging = false; go(Number(seek.value)); };
  const speed = keep("hq-film-speed");
  if (speed && [...$("speed").options].some(o => o.value === speed)) $("speed").value = speed;
  $("speed").onchange = () => { film.playbackRate = film.defaultPlaybackRate = Number($("speed").value); keep("hq-film-speed", $("speed").value); $("speed").blur(); };
  $("words").addEventListener("change", () => $("words").blur());
  const full = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else if (box.requestFullscreen) box.requestFullscreen().catch(() => {});
    else if (film.webkitEnterFullscreen) film.webkitEnterFullscreen();  // iPhones: only the video itself, with Apple's controls
  };
  $("full").onclick = full;
  box.addEventListener("mousemove", wake);
  // a tap shows or hides the controls, a click with a mouse plays or pauses
  box.addEventListener("click", e => {
    if (e.target !== film && !e.target.classList.contains("over")) return wake();
    if (matchMedia("(hover:hover)").matches) return toggle();
    if (box.classList.contains("quiet") || film.paused) wake(); else { box.classList.add("quiet"); lift(); }
  });
  addEventListener("keydown", e => {
    if (box.hidden || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "Escape") return document.fullscreenElement ? undefined : history.back();
    if (e.target.closest && e.target.closest("select")) return;
    const f = { ArrowLeft: () => go(place() - 10), ArrowRight: () => go(place() + 10), f: full, " ": toggle, k: toggle }[e.key];
    if (!f || (e.key === " " && e.target.closest && e.target.closest("button"))) return wake();
    e.preventDefault(); f(); wake();
  });
  if ("mediaSession" in navigator) {
    const on = (what, f) => { try { navigator.mediaSession.setActionHandler(what, f); } catch { /* not on this browser */ } };
    on("play", toggle); on("pause", toggle); on("seekto", e => go(e.seekTime));
    on("seekbackward", () => go(place() - 10)); on("seekforward", () => go(place() + 10));
  }
  document.addEventListener("visibilitychange", () => { if (document.hidden && now && !film.paused) save(); });
  addEventListener("pagehide", () => { if (now && !film.paused) save(); });

  // ---- pages
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-play]");
    if (!b) return;
    if (!b.dataset.no) return open(b);
    const other = document.querySelector(".play.other"), base = other ? other.href.split("id=")[0] : null;
    location.assign(base ? base + "id=" + b.dataset.play : `${HOME}/title/${b.dataset.play}`);
  });
  if ($("find")) $("find").oninput = () => {
    const words = $("find").value.toLowerCase().split(/\s+/).filter(Boolean);
    let any = false;
    for (const li of document.querySelectorAll(".shelf li")) { li.hidden = !words.every(w => li.dataset.words.includes(w)); any = any || !li.hidden; }
    for (const g of document.querySelectorAll(".group")) g.hidden = !g.querySelector("li:not([hidden])");
    if ($("going")) $("going").hidden = words.length > 0;
    $("none").hidden = any;
  };
  if (history.state && history.state.film) history.replaceState(null, "");
})();
