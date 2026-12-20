// The assistant's chat, live. Texts arrive in the background (EventSource), which browsers don't show as the tab loading.
// Texts are only ever put on the page as plain text (text nodes), never as HTML, so a text can't run anything. Web
// addresses in them become links, built element by element.
"use strict";
const box = document.getElementById("live"), log = document.getElementById("log"), typing = document.getElementById("typing");
const note = document.getElementById("live-note");
box.hidden = false;
const source = new EventSource("/chat/events?since=" + encodeURIComponent(box.dataset.since));
source.onopen = () => { note.textContent = ""; };
source.onmessage = (message) => {
  const op = JSON.parse(message.data);
  if (op.reset) {
    log.replaceChildren();
  } else if (op.typing !== undefined) {
    typing.hidden = !op.typing;
  } else if (op.hide) {
    const gone = document.getElementById(op.hide);
    if (gone) gone.remove();
  } else if (op.show) {
    const p = document.createElement("p");
    p.id = op.show;
    p.className = op.side === "me" ? "me" : "bot";
    p.dir = "auto";
    p.append(...linked(op.text));
    if (op.event) p.append(rater(op.event));
    log.append(p);
  } else if (op.rate) {
    const p = document.getElementById(op.rate);
    if (p && p.lastChild && p.lastChild.className && p.lastChild.className.startsWith("rate")) show(p.lastChild, op.value);
  }
};

// text with its web addresses as links. Every piece goes in as plain text; only http(s) addresses become links
const LINK = /https?:\/\/[^\s<>"'`]+[^\s<>"'`.,;:!?)\]}]/g;
function linked(text) {
  const parts = [];
  let at = 0;
  for (const m of text.matchAll(LINK)) {
    parts.push(document.createTextNode(text.slice(at, m.index)));
    const a = document.createElement("a");
    a.href = m[0];
    a.textContent = m[0];
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    parts.push(a);
    at = m.index + m[0].length;
  }
  parts.push(document.createTextNode(text.slice(at)));
  return parts;
}

// a quiet + and − after each of the assistant's texts. Pressing one again takes it back
function show(span, value) {
  span.dataset.value = value;
  span.className = value ? "rate on" : "rate";
  for (const b of span.children) b.setAttribute("aria-pressed", String(b.dataset.value === value));
}

function rater(event) {
  const span = document.createElement("span");
  for (const [value, mark, label] of [["up", "+", "Good reply"], ["down", "\u2212", "Bad reply"]]) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = value;
    b.dataset.value = value;
    b.textContent = mark;
    b.setAttribute("aria-label", label);
    b.addEventListener("click", () => {
      const before = span.dataset.value || "";
      const after = before === value ? "" : value;
      show(span, after);
      fetch("/chat/rate", {method: "POST", body: new URLSearchParams({event: event, value: after})})
        .then((r) => { if (!r.ok) throw new Error(); })
        .catch(() => { show(span, before); note.textContent = "Couldn't save that rating."; });
    });
    span.append(b);
  }
  show(span, "");
  return span;
}
source.onerror = () => {
  // it reconnects by itself; if it can't (signed out), say so
  note.textContent = source.readyState === EventSource.CLOSED ? "Disconnected. Reload the page." : "Reconnecting…";
};
