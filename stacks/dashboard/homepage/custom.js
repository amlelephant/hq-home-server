// hq: dark from 6pm to 8am Central, like the rest of the site. Rechecked every minute, so it flips on its own.
(function () {
  function hour() {
    return Number(new Intl.DateTimeFormat("en-US", { timeZone: "America/Chicago", hour: "numeric", hourCycle: "h23" })
      .format(new Date()));
  }
  function apply() {
    var h = hour();
    document.documentElement.toggleAttribute("data-hq-dark", h >= 18 || h < 8);
  }
  apply();
  setInterval(apply, 60 * 1000);
})();

// Game servers: one word on each one's row, "On" or "Off". Pressing it flips that server (stopping asks first).
["Satisfactory", "Minecraft"].forEach(function (name) {
  var URL = location.protocol + "//" + location.hostname + ":8091/" + name.toLowerCase();
  var now = { state: "unknown", pending: null };

  function label() {
    if (now.pending) return now.pending === "on" ? "Starting…" : "Stopping…";
    if (now.state === "on" && typeof now.players === "number") return now.players ? "On, " + now.players + " playing" : "On, nobody on";
    return { on: "On", off: "Off" }[now.state] || "Unknown";
  }
  function button() {
    var row = document.querySelector('.service[data-name="' + name + '"] .service-title-text');
    if (!row) return null;
    var b = row.querySelector(".hq-switch");
    if (!b) {
      b = document.createElement("button");
      b.type = "button";
      b.className = "hq-switch";
      b.addEventListener("click", press);
      row.appendChild(b);
    }
    return b;
  }
  function show() {
    var b = button();
    if (!b) return;
    b.textContent = label();
    b.dataset.state = now.pending ? "busy" : now.state;
    b.disabled = !!now.pending || now.state === "unknown";
    b.title = now.state === "on" ? "Turn the server off" : now.state === "off" ? "Turn the server on" : "";
  }
  function check() {
    fetch(URL, { cache: "no-store" }).then(function (r) { return r.json(); })
      .then(function (d) { now = d; show(); }).catch(function () { now = { state: "unknown", pending: null }; show(); });
  }
  function press() {
    if (now.pending || now.state === "unknown") return;
    var want = now.state === "on" ? "off" : "on";
    if (want === "off" && !confirm("Turn the " + name + " server off? Anyone playing gets disconnected. It saves first.")) return;
    fetch(URL, { method: "POST", headers: { "X-HQ-Switch": "1" }, body: want })
      .then(function (r) { if (!r.ok) throw r; return r.json(); })
      .then(function (d) { now = d; show(); })
      .catch(function () { alert("Couldn't reach the switch. Nothing changed."); });
  }
  check();
  setInterval(check, 5000);
  setInterval(show, 1000);  // the page redraws its rows now and then; put the button back
});
