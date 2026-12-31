// The audiobook player. Pages come from the server; this plays the files, keeps his place, and swaps pages without stopping.
(() => {
  "use strict";
  const $ = id => document.getElementById(id), HOME = "/audiobooks";
  const audio = new Audio(), box = $("player"), seek = $("seek"), known = new Map();
  let book = null, track = 0, want = null, saved = 0, asked = 0, nap = 0, napTimer = 0, napped = 0, dragging = false;
  audio.preload = "auto";

  const clock = s => {
    s = Math.max(0, Math.floor(s));
    const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, two = n => String(n).padStart(2, "0");
    return (h ? h + ":" + two(m) : m) + ":" + two(s % 60);
  };
  const span = s => {
    const all = Math.max(1, Math.round(s / 60)), h = Math.floor(all / 60), m = all % 60;
    return [h ? h + " hr" : "", m ? m + " min" : ""].filter(Boolean).join(" ");
  };
  const place = () => want !== null ? want : book ? book.tracks[track].start + audio.currentTime : 0;
  const chapter = at => Math.max(0, book.chapters.findLastIndex(c => c.start <= at + 0.01));
  const say = words => { $("trouble").textContent = words; $("trouble").hidden = !words; };

  // Loaded before he presses play: iPhones only start sound straight from a tap, not after waiting for an answer
  async function learn(id) {
    try {
      const got = await fetch(`${HOME}/state/${id}`);
      if (got.status === 401) return location.reload(), null;
      if (!got.ok) return null;
      const data = await got.json();
      known.set(id, data);
      return data;
    } catch { return null; }
  }
  const learnPage = () => new Set([...document.querySelectorAll("main [data-play]")].map(b => b.dataset.play)).forEach(id => {
    if (!book || book.id !== id) learn(id);
  });

  function go(at, start = !audio.paused) {
    at = Math.min(Math.max(0, at), book.length - 0.5);
    let i = book.tracks.findLastIndex(t => t.start <= at);
    if (i < 0) i = 0;
    const src = `${HOME}/audio/${book.id}/${book.tracks[i].ino}`;
    if (i !== track || !audio.src.endsWith(src)) {
      track = i; want = at; audio.src = src; audio.load();
      audio.playbackRate = audio.defaultPlaybackRate = Number($("speed").value);
    } else if (audio.readyState < 1) want = at;
    else audio.currentTime = at - book.tracks[i].start;
    if (start) audio.play().catch(stuck);
    draw();
  }
  const stuck = e => { if (e.name !== "AbortError") say("Couldn't play that. Press play to try again."); };
  audio.addEventListener("loadedmetadata", () => {
    if (want !== null) { audio.currentTime = want - book.tracks[track].start; want = null; }
  });

  function open(id, at) {
    const data = known.get(id);
    if (!data) return learn(id).then(d => d ? open(id, at) : say("Can't reach the books right now."));
    if (!book || book.id !== id) {
      if (book) save();
      book = data; track = -1; saved = data.updated;
      box.hidden = false; document.body.classList.add("playing");
      $("title").textContent = book.title; $("what").href = `${HOME}/book/${id}`;
      const art = $("art"); art.textContent = "";
      if (book.cover) { const img = new Image(); img.src = book.cover; img.alt = ""; art.append(img); }
    }
    say("");
    go(at === undefined ? (audio.src && track >= 0 ? place() : book.at) : at, true);
  }

  async function save(finished = false) {
    if (!book) return;
    const id = book.id, at = finished ? book.length : place();
    book.at = finished ? 0 : at; asked = Date.now();
    try {
      const got = await fetch(`${HOME}/place`, { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
                                                 body: JSON.stringify({ id, at, finished }) });
      if (!got.ok) throw 0;
      saved = Date.now(); say("");
    } catch { say("Your place isn't being saved right now."); }
  }
  // he may have listened on another device since: after a long pause, move to the newer place
  async function catchUp() {
    const mine = book, before = saved, fresh = await learn(mine.id);
    if (fresh && book === mine && fresh.updated > before + 5000 && Math.abs(fresh.at - place()) > 5) { saved = fresh.updated; go(fresh.at); }
  }

  function draw() {
    if (!book) return;
    const at = place(), i = chapter(at), c = book.chapters[i], length = c.end - c.start;
    if (!dragging) { seek.max = Math.max(1, Math.floor(length)); seek.value = at - c.start; }
    seek.style.setProperty("--at", 100 * seek.value / seek.max + "%");
    $("gone").textContent = clock(dragging ? seek.value : at - c.start);
    $("left").textContent = "-" + clock(length - (dragging ? seek.value : at - c.start));
    if ($("chapter").textContent !== c.title) {
      $("chapter").textContent = c.title;
      if ("mediaSession" in navigator) navigator.mediaSession.metadata = new MediaMetadata({
        title: c.title, artist: book.title, album: book.author, artwork: book.cover ? [{ src: book.cover, sizes: "600x600", type: "image/jpeg" }] : [] });
    }
    if (nap === "end" && !audio.paused && i !== draw.chapter && draw.chapter !== undefined && draw.id === book.id) { napped = Date.now(); audio.pause(); setNap(""); }
    draw.chapter = i; draw.id = book.id;
    const page = document.querySelector(`main [data-book="${book.id}"]`);
    if (page) {
      page.querySelector(".place").hidden = false;
      page.querySelector(".line i").style.width = 100 * at / book.length + "%";
      page.querySelector(".where").textContent = `${c.title}, ${span(book.length - at)} left`;
    }
    if (page) document.querySelectorAll(".chapters li").forEach((li, n) => li.className = n === i ? "now" : n < i ? "past" : "");
  }
  const lock = () => {
    if (!book || !("mediaSession" in navigator) || !navigator.mediaSession.setPositionState || want !== null) return;
    const at = place(), c = book.chapters[chapter(at)], length = c.end - c.start;
    try { navigator.mediaSession.setPositionState({ duration: length, position: Math.min(length, Math.max(0, at - c.start)), playbackRate: audio.playbackRate }); } catch { /* odd lengths */ }
  };

  audio.addEventListener("timeupdate", () => { draw(); if (!audio.paused && Date.now() - asked > 15000) save(); });
  for (const e of ["seeked", "ratechange", "playing"]) audio.addEventListener(e, () => { draw(); lock(); });
  audio.addEventListener("play", () => {
    box.classList.add("on"); $("toggle").setAttribute("aria-label", "Pause");
    if (asked && Date.now() - asked > 60000) catchUp();
    asked = asked || Date.now();
  });
  audio.addEventListener("pause", () => {
    box.classList.remove("on"); $("toggle").setAttribute("aria-label", "Play");
    if (!audio.ended && want === null) save();
  });
  for (const e of ["waiting", "loadstart"]) audio.addEventListener(e, () => { if (!audio.paused) box.classList.add("busy"); });
  for (const e of ["playing", "pause", "error"]) audio.addEventListener(e, () => box.classList.remove("busy"));
  audio.addEventListener("ended", () => {
    if (track + 1 < book.tracks.length) {
      const next = book.tracks[track + 1].start + 0.01, last = nap === "end" && chapter(next) !== draw.chapter;
      if (last) setNap("");
      return go(next, !last && Date.now() - napped > 2000);  // asleep at the end of a file: get the next one ready, but stay quiet
    }
    save(true); setNap("");
  });
  audio.addEventListener("error", () => { if (audio.src) { want = want === null ? place() : want; box.classList.remove("on"); say("The sound stopped loading. Press play to try again."); } });

  const toggle = () => {
    if (!book) return;
    if (!audio.paused) return audio.pause();
    if (audio.error) { const at = place(); audio.removeAttribute("src"); say(""); return go(at, true); }
    if (audio.ended) return go(0, true);
    audio.play().catch(stuck);
  };
  const jump = by => book && go(place() + by);
  const step = by => {
    if (!book) return;
    const at = place(), i = chapter(at);
    const to = by < 0 && at - book.chapters[i].start > 5 ? i : i + by;  // back goes to this chapter's start first
    if (to < book.chapters.length) { draw.chapter = undefined; go(book.chapters[Math.max(0, to)].start); }
  };
  $("toggle").onclick = toggle;
  $("back").onclick = () => jump(-30); $("ahead").onclick = () => jump(30);
  $("prev").onclick = () => step(-1); $("next").onclick = () => step(1);
  seek.oninput = () => { dragging = true; draw(); };
  seek.onchange = () => { const at = book.chapters[chapter(place())].start + Number(seek.value); dragging = false; draw.chapter = undefined; go(at); };

  try { const s = localStorage.getItem("hq-speed"); if (s && [...$("speed").options].some(o => o.value === s)) $("speed").value = s; } catch { /* private window */ }
  $("speed").onchange = () => { audio.playbackRate = audio.defaultPlaybackRate = Number($("speed").value); try { localStorage.setItem("hq-speed", $("speed").value); } catch { /* same */ } };

  function setNap(value) {
    clearInterval(napTimer); $("nap").value = value; $("nap").options[0].textContent = "Sleep";
    nap = value === "end" ? "end" : value ? Date.now() + value * 60000 : 0;
    draw.chapter = undefined;
    if (value && value !== "end") napTimer = setInterval(() => {
      const left = nap - Date.now(), shown = $("nap").selectedOptions[0];
      if (left <= 0) { shown.textContent = shown.dataset.name; audio.pause(); return setNap(""); }
      shown.dataset.name = shown.dataset.name || shown.textContent;
      shown.textContent = Math.ceil(left / 60000) + " min left";
    }, 1000);
  }
  $("nap").onchange = () => {
    for (const o of $("nap").options) if (o.dataset.name) o.textContent = o.dataset.name;
    setNap($("nap").value);
  };

  if ("mediaSession" in navigator) {
    // skip buttons on the lock screen, not next and previous track: a stray tap shouldn't lose a chapter
    const on = (what, f) => { try { navigator.mediaSession.setActionHandler(what, f); } catch { /* not on this browser */ } };
    on("play", toggle); on("pause", toggle);
    on("seekbackward", e => jump(-(e.seekOffset || 30))); on("seekforward", e => jump(e.seekOffset || 30));
    on("seekto", e => book && go(book.chapters[chapter(place())].start + e.seekTime));
  }

  // ---- pages
  const inside = url => url.origin === location.origin && (url.pathname === HOME || url.pathname.startsWith(HOME + "/book/"));
  async function show(url, push, options) {
    let got;
    try { got = await fetch(url, options); } catch { return say("Can't open that right now."); }
    const next = new DOMParser().parseFromString(await got.text(), "text/html");
    if (!next.getElementById("player")) return location.assign(url);  // signed out
    document.querySelector("main").replaceWith(document.adoptNode(next.querySelector("main")));
    if (push) history.pushState(null, "", got.url);
    if (push && !options) scrollTo(0, 0);
    if (book) { draw.chapter = undefined; draw(); }
    learnPage();
  }
  document.addEventListener("click", e => {
    const button = e.target.closest("[data-play]");
    if (button) {
      const at = button.dataset.at === undefined ? undefined : Number(button.dataset.at);
      draw.chapter = undefined;
      return open(button.dataset.play, at);
    }
    const link = e.target.closest("a[href]");
    if (!link || !book || e.metaKey || e.ctrlKey || e.shiftKey || !inside(new URL(link.href))) return;
    e.preventDefault(); show(link.href, true);
  });
  document.addEventListener("submit", e => {
    if (!book || !e.target.closest(".acts")) return;
    e.preventDefault();
    const body = new URLSearchParams(new FormData(e.target, e.submitter));
    if (body.get("id") === book.id) { audio.pause(); audio.removeAttribute("src"); book = null; box.hidden = true; document.body.classList.remove("playing"); known.clear(); }
    show(e.target.action, false, { method: "POST", body });
  });
  addEventListener("popstate", () => show(location.href, false));
  document.addEventListener("input", e => {
    if (e.target.id !== "find") return;
    const words = e.target.value.toLowerCase().split(/\s+/).filter(Boolean);
    let any = false;
    for (const li of document.querySelectorAll(".shelf li")) { li.hidden = !words.every(w => li.dataset.words.includes(w)); any = any || !li.hidden; }
    $("none").hidden = any;
  });
  document.addEventListener("keydown", e => {
    if (!book || e.metaKey || e.ctrlKey || e.altKey || e.target.closest("input,select,textarea,button,a,summary")) return;
    if (e.key === " ") { e.preventDefault(); toggle(); }
    if (e.key === "ArrowLeft") jump(-30);
    if (e.key === "ArrowRight") jump(30);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { if (book && !audio.paused) save(); } else learnPage();
  });
  addEventListener("pagehide", () => { if (book && !audio.paused) save(); });
  learnPage();
})();
