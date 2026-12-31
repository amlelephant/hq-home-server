// The photo grid, the full-screen view, and downloads. Pages come from the server with an empty box for each month.
(() => {
  "use strict";
  const $ = id => document.getElementById(id), HOME = "/photos", body = document.body;
  const make = (tag, set, ...kids) => { const e = Object.assign(document.createElement(tag), set); e.append(...kids); return e; };
  let hush = 0;
  const say = (words, stay) => { $("trouble").textContent = words; $("trouble").hidden = !words; clearTimeout(hush); if (words && !stay) hush = setTimeout(() => say(""), 5000); };
  const length = ms => { const s = Math.round(ms / 1000); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };

  // ---- the grid: each month is filled when it comes near the screen and emptied when it's far, so years of photos stay light
  const groups = [...document.querySelectorAll(".month")].map(el => ({
    el, box: el.querySelector(".grid"), count: Number(el.dataset.count), items: el.dataset.items ? JSON.parse(el.dataset.items) : null, asked: null }));
  groups.forEach((g, i) => { g.at = i; g.el.group = g; });

  function load(g) {
    if (g.items) return Promise.resolve(g.items);
    return g.asked = g.asked || fetch(`${HOME}/month/${g.el.dataset.month}?${g.el.dataset.ask}`).then(got => {
      if (got.status === 401) location.reload();
      if (!got.ok) throw 0;
      return got.json();
    }).then(items => g.items = items).catch(() => { g.asked = null; say("Can't reach the photos right now."); return null; });
  }
  function size(g) {  // the box keeps its height while it's empty, so the page never jumps
    const style = getComputedStyle(g.box), n = Number(style.getPropertyValue("--n")), gap = parseFloat(style.columnGap) || 0;
    const side = (g.box.clientWidth - gap * (n - 1)) / n, rows = Math.ceil(g.count / n);
    g.box.style.minHeight = rows * side + (rows - 1) * gap + "px";
  }
  async function fill(g) {
    g.near = true;
    const items = await load(g);
    if (!items || !g.near || g.box.firstChild) return;
    if (items.length !== g.count) { g.count = items.length; size(g); }  // some came in since the page opened
    g.box.append(...items.map(([id, ms, taken], i) => {
      const img = make("img", { loading: "lazy", decoding: "async", alt: "", src: `${HOME}/small/${id}` });
      img.onerror = () => img.remove();
      const tile = make("a", { className: "tile", href: `${HOME}/original/${id}` }, img);
      tile.at = i;
      tile.setAttribute("aria-label", (ms ? "Video, " : "Photo, ") + new Date(taken).toLocaleString([], { dateStyle: "long", timeStyle: "short" }));
      if (ms) tile.append(make("span", { textContent: length(ms) }));
      if (picked.has(id)) tile.setAttribute("aria-pressed", "true");
      return tile;
    }));
  }
  const watch = new IntersectionObserver(seen => {
    for (const s of seen) {
      const g = s.target.group;
      if (s.isIntersecting) fill(g); else { g.near = false; g.box.textContent = ""; }
    }
  }, { rootMargin: "1200px 0px" });
  const picked = new Set();
  groups.forEach(g => { size(g); watch.observe(g.el); });
  let wide = innerWidth;
  addEventListener("resize", () => { if (innerWidth !== wide) { wide = innerWidth; groups.forEach(size); } });
  if ($("jump")) $("jump").onchange = e => { if (e.target.value) $("m" + e.target.value).scrollIntoView(); e.target.value = ""; };

  // ---- one photo, full screen
  let open = null, turn = 0;  // {items, i, group}: group is null for "On this day", which doesn't run on into the next month
  const stage = $("stage");
  function show() {
    const [id, ms, taken] = open.items[open.i], mine = ++turn;
    stage.querySelector("video")?.pause();
    if (ms) {
      stage.replaceChildren(make("video", { src: `${HOME}/video/${id}`, poster: `${HOME}/large/${id}`, controls: true, autoplay: true, playsInline: true }));
    } else {
      const img = make("img", { src: `${HOME}/small/${id}`, alt: "", draggable: false }), big = new Image();
      big.src = `${HOME}/large/${id}`;
      big.onload = () => { if (mine === turn) img.src = big.src; };  // the small one at once, the sharp one when it's here
      stage.replaceChildren(img);
    }
    $("when").textContent = new Date(taken).toLocaleString([], { dateStyle: "long", timeStyle: "short" });
    $("saving").textContent = ""; ready = null;
    if (!$("facts").hidden) facts();
    history.replaceState({ photo: true }, "", "#" + id);
    for (const d of [1, -1]) { const near = open.items[open.i + d]; if (near && !near[1]) new Image().src = `${HOME}/large/${near[0]}`; }
    $("before").hidden = !open.i && !(open.group && open.group.at);
    $("after").hidden = open.i === open.items.length - 1 && !(open.group && open.group.at < groups.length - 1);
  }
  function view(items, i, group) {
    history.pushState({ photo: true }, "");
    open = { items, i, group, from: document.activeElement }; $("viewer").hidden = false; document.documentElement.style.overflow = "hidden";
    show(); $("shut").focus({ preventScroll: true });
  }
  async function step(by) {
    if (!open) return;
    const was = open, i = open.i + by;
    if (i >= 0 && i < open.items.length) { open.i = i; return show(); }
    let g = open.group && groups[open.group.at + by];
    while (g) {
      const items = await load(g);
      if (open !== was || !items) return;
      if (items.length) { open.items = items; open.group = g; open.i = by > 0 ? 0 : items.length - 1; return show(); }
      g = groups[g.at + by];
    }
  }
  function close() {
    if (!open) return;
    const { group, i, from } = open;
    open = null; turn++; stage.replaceChildren(); $("viewer").hidden = true; $("facts").hidden = true; $("info").setAttribute("aria-expanded", "false");
    document.documentElement.style.overflow = "";
    if (group) {  // back in the grid, at the last photo shown
      const box = group.box.getBoundingClientRect(), n = Number(getComputedStyle(group.box).getPropertyValue("--n"));
      const y = box.top + Math.floor(i / n) * box.width / n;
      if (y < 0 || y + box.width / n > innerHeight) scrollBy(0, y - innerHeight / 3);
      (group.box.children[i] || from)?.focus({ preventScroll: true });
    } else from?.focus({ preventScroll: true });
  }
  addEventListener("popstate", () => close());
  $("shut").onclick = () => history.back();
  $("before").onclick = () => step(-1); $("after").onclick = () => step(1);
  async function facts() {
    const id = open.items[open.i][0], got = await fetch(`${HOME}/about/${id}`).catch(() => null);
    if (!open || open.items[open.i][0] !== id) return;
    const rows = got && got.ok ? (await got.json()).rows : [["Details", "Not available right now"]];
    $("facts").replaceChildren(...rows.flatMap(([k, v]) => [make("dt", { textContent: k }), make("dd", { textContent: v })]));
    $("facts").hidden = false;
  }
  $("info").onclick = () => { const on = $("facts").hidden; $("info").setAttribute("aria-expanded", on); if (on) facts(); else $("facts").hidden = true; };

  // swipe sideways for the next, down to close. Pinching and moving around a pinched photo is left to the browser
  let start = null;
  stage.addEventListener("touchstart", e => { start = e.touches.length === 1 && (!window.visualViewport || visualViewport.scale < 1.05) ? [e.touches[0].clientX, e.touches[0].clientY] : null; }, { passive: true });
  stage.addEventListener("touchmove", e => { if (e.touches.length > 1) start = null; }, { passive: true });
  stage.addEventListener("touchend", e => {
    if (!start || e.target.tagName === "VIDEO" && e.changedTouches[0].clientY > innerHeight * .8) return;  // the video's own controls
    const x = e.changedTouches[0].clientX - start[0], y = e.changedTouches[0].clientY - start[1];
    start = null;
    if (Math.abs(x) > 50 && Math.abs(x) > 1.5 * Math.abs(y)) step(x < 0 ? 1 : -1);
    else if (y > 90 && y > 1.5 * Math.abs(x)) history.back();
  });
  const aim = e => { e.target.style.transformOrigin = `${100 * e.clientX / innerWidth}% ${100 * e.clientY / innerHeight}%`; };
  stage.addEventListener("click", e => {
    if (e.target.tagName !== "IMG" || !matchMedia("(hover:hover)").matches) return;
    aim(e); e.target.classList.toggle("near");
  });
  stage.addEventListener("mousemove", e => { if (e.target.classList.contains("near")) aim(e); });
  addEventListener("keydown", e => {
    if (e.key === "Escape") { if (open) history.back(); else if (body.classList.contains("picking")) pick(false); }
    if (!open || e.target.tagName === "VIDEO") return;
    if (e.key === "ArrowLeft") step(-1);
    if (e.key === "ArrowRight") step(1);
  });

  // ---- downloads. On a phone the share sheet can put a photo straight into Photos; a plain download would land in Files
  let ready = null;
  const phone = matchMedia("(pointer:coarse)").matches && !!navigator.canShare && navigator.canShare({ files: [new File(["x"], "x.jpg", { type: "image/jpeg" })] });
  const link = id => { const a = make("a", { href: `${HOME}/original/${id}`, download: "" }); body.append(a); a.click(); a.remove(); };
  async function fetchFile(id) {
    const got = await fetch(`${HOME}/original/${id}`);
    if (!got.ok) throw 0;
    const name = decodeURIComponent((got.headers.get("Content-Disposition") || "").split("''")[1] || "photo"), blob = await got.blob();
    return new File([blob], name, { type: blob.type });
  }
  // the phone only opens the share sheet right after a tap. If getting the photos took too long, the button asks for one more
  async function share(files, again) {
    try { await navigator.share({ files }); return true; } catch (e) {
      if (e.name === "AbortError") return true;
      if (e.name === "NotAllowedError") { ready = files; again(); return false; }
      throw e;
    }
  }
  $("save").onclick = async () => {
    const id = open.items[open.i][0], words = $("saving");
    if (!phone) return link(id);
    const again = () => { words.textContent = "Ready, tap to save"; };
    try {
      if (ready) { const files = ready; ready = null; if (await share(files, again)) words.textContent = ""; return; }
      words.textContent = "Getting it";
      const file = await fetchFile(id);
      if (!open || open.items[open.i][0] !== id) return;
      if (await share([file], again)) words.textContent = "";
    } catch { words.textContent = ""; say("Couldn't get that one. Try again."); }
  };

  // ---- picking several
  function pick(on) {
    body.classList.toggle("picking", on); $("picked").hidden = !on;
    if ($("pick")) $("pick").textContent = on ? "Cancel" : "Select";
    if (!on) { picked.clear(); document.querySelectorAll(".tile[aria-pressed]").forEach(t => t.removeAttribute("aria-pressed")); }
    many();
  }
  const many = () => { ready = null; $("many").textContent = picked.size ? `${picked.size.toLocaleString()} selected` : "Pick some photos"; $("get").disabled = !picked.size; $("get").lastChild.textContent = "Download"; };
  const mark = (id, on, tile) => { if (on) picked.add(id); else picked.delete(id); if (tile) { if (on) tile.setAttribute("aria-pressed", "true"); else tile.removeAttribute("aria-pressed"); } };
  let last = null;
  if ($("pick")) $("pick").onclick = () => pick(!body.classList.contains("picking"));
  $("never").onclick = () => pick(false);
  $("get").onclick = async () => {
    const ids = [...picked], words = $("get").lastChild, again = () => { words.textContent = "Ready, tap to save"; };
    if (!phone || ids.length > 20) {  // more than the share sheet likes: one zip
      if (ids.length === 1) link(ids[0]);
      else if (ids.length > 5000) return say("That's more than 5,000. Pick fewer at a time.");
      else { $("zip").elements.ids.value = ids.join(","); $("zip").submit(); say("Getting your photos ready. The zip starts downloading in a moment."); }
      return pick(false);
    }
    try {
      if (ready) { const files = ready; ready = null; if (await share(files, again)) pick(false); return; }
      const files = [];
      for (const id of ids) { words.textContent = `Getting ${files.length + 1} of ${ids.length}`; files.push(await fetchFile(id)); if (picked.size !== ids.length) return; }
      if (await share(files, again)) pick(false);
    } catch { many(); say("Couldn't get those. Try again."); }
  };
  document.addEventListener("click", async e => {
    const tile = e.target.closest(".tile"), whole = e.target.closest(".whole"), year = e.target.closest(".year");
    if (year) { const items = JSON.parse(year.dataset.items); return view(items, 0, null); }
    if (whole) {
      const g = whole.closest(".month").group, items = await load(g);
      if (!items) return;
      const on = !items.every(x => picked.has(x[0]));
      items.forEach((x, i) => mark(x[0], on, g.box.children[i]));
      return many();
    }
    if (!tile || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    const g = tile.closest(".month").group;
    if (!body.classList.contains("picking")) return view(g.items, tile.at, g);
    const on = !picked.has(g.items[tile.at][0]);
    const [a, b] = e.shiftKey && last && last.g === g ? [Math.min(last.at, tile.at), Math.max(last.at, tile.at)] : [tile.at, tile.at];
    for (let i = a; i <= b; i++) mark(g.items[i][0], on, g.box.children[i]);
    last = { g, at: tile.at }; many();
  });
  if (location.hash) history.replaceState(null, "", location.pathname + location.search);
})();
