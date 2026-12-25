"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  drive: "M3 14 6 5h12l3 9M3 14h18v5H3zM16 16.5h1m-10 0h2",
  keys: "M2 5h20v14H2zM6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15.5h8",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  search: "M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Zm-2 6 5 5",
  layers: "m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
  left: "m15 6-6 6 6 6",
  right: "m9 6 6 6-6 6",
  compare: "M3 4h18v16H3zM12 4v16",
  play: "M7 4 20 12 7 20Z",
  pause: "M7 5h3v14H7zM14 5h3v14h-3z",
  back: "M3 11a9 9 0 1 1 2 7M3 5v6h6m5-2h-3v3h3v3h-3",
  forward: "M21 11a9 9 0 1 0-2 7m2-13v6h-6m-1-2h-3v3h3v3h-3",
  speaker: "M3 9h4l5-4v14l-5-4H3zM16 8q4 4 0 8m3-11q7 7 0 14",
  mute: "M3 9h4l5-4v14l-5-4H3zM16 9l6 6m0-6-6 6",
  loop: "M4 11V8q0-2 2-2h13m-3-3 3 3-3 3m4 4v3q0 2-2 2H5m3 3-3-3 3-3",
  expand: "M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6",
  undo: "M4 5v6h6m-6 0c3-6 13-8 16 0 2 6-3 10-9 9",
  check: "m4 12 5 5L20 6",
  cut: "M10 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Zm0 10a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0ZM9 9l12 11M9 15 21 4",
  bin: "M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3m-5 4v7m4-7v7",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3",
  hold: "M6 4v16m12-16v16",
  quality: "M12 3 2 21h20ZM12 10v4m0 3h.1",
};
function icon(key, size = 17) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [n, v] of Object.entries({
    viewBox: "0 0 24 24",
    width: size,
    height: size,
    fill: ["play", "pause"].includes(key) ? "currentColor" : "none",
    stroke: "currentColor",
    "stroke-width": 1.8,
    "stroke-linejoin": "round",
    "stroke-linecap": "round",
    "aria-hidden": true,
  }))
    svg.setAttribute(n, v);
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", paths[key]);
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach((i) => i.append(icon(i.dataset.icon)));
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = visibleText(text);
  return n;
}
function blockedNote(cls, path, reason) {
  const [first, ...rest] = messageLines(reason);
  const note = el("p", cls, path + " · " + first);
  for (const line of rest) note.append(el("br"), line);
  return note;
}
function time(t, fraction = false) {
  const ms = Math.round(t * 1000),
    p = (n) => String(n).padStart(2, "0");
  return (
    (ms >= 3600000 ? Math.floor(ms / 3600000) + ":" : "") +
    p(Math.floor(ms / 60000) % 60) +
    ":" +
    p(Math.floor(ms / 1000) % 60) +
    (fraction ? "." + String(ms % 1000).padStart(3, "0") : "")
  );
}
const bytes = formatSize;
const about = (n) => (n ? "About " : "") + bytes(n);
const filename = (c) => visibleText(c.path.split("/").pop());
const shortname = (c) => filename(c).replace(/^DJI_\d{14}_/, "");
const labels = {
  repeat: "Visual match",
  hold: "Low change",
  quality: "Quality issue",
  keep: "Keep",
  trim: "Trim",
  delete: "Delete",
};
const token = location.hash.slice(1) || sessionStorage.getItem("token");
if (location.hash) {
  sessionStorage.setItem("token", token);
  history.replaceState(null, "", location.pathname);
}
let data,
  active,
  visible = [],
  players = [],
  running = false,
  at = 0,
  limit = 0,
  loop = false,
  muted = false;
let sideBySide = true,
  pending = false,
  animation = 0,
  generation = 0,
  confirmChoice,
  undo = [];
const url = (card, mode) => "/media/" + card.id + "/" + mode;
function message(id, text) {
  showMessage($(id), text);
  $(id).hidden = !text;
}
async function api(action, body) {
  // Cleanup moves files, and its lists can name files that changed.
  let trusted = false;
  try {
    const response = await fetch("/api/" + action, {
      method: body ? "POST" : "GET",
      headers: { "X-Review-Token": token || "", "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Could not open the review session.");
    trusted = ["inspect", "queue", "mark", "progress"].includes(action);
    return result;
  } finally {
    if (!trusted) fullMatches.clear();
  }
}
const thumbs = new IntersectionObserver(
  (entries) => {
    for (const { target, isIntersecting } of entries) {
      if (isIntersecting) {
        target.src = target.dataset.src;
        thumbs.unobserve(target);
      }
    }
  },
  { root: $("queue"), rootMargin: "80px" },
);
function includeRow(x) {
  const c = x.cards[0],
    match = $("agreement").value,
    whole = $("wholeFilter").value;
  const includes = (text, id) => text.toLowerCase().includes($(id).value.trim().toLowerCase());
  return (
    (!match || (match === "none" ? x.agreement == null : x.agreement >= Number(match))) &&
    (!whole || c.choice === whole) &&
    c.size >= Number($("minimum").value) * 1048576 &&
    includes(x.reasons.join(" "), "reasonFilter") &&
    includes([c.project, ...c.tags].join(" "), "projectFilter")
  );
}
for (const k of ["agreement", "wholeFilter", "minimum", "projectFilter", "reasonFilter"])
  $(k).oninput = () => {
    if (data) filter();
  };
function list() {
  const q = $("search").value.trim().normalize().toLowerCase(),
    kind = $("kind").value,
    state = $("state").value;
  visible = data.items.filter(
    (x) =>
      includeRow(x) &&
      (!q || x.cards.some((c) => c.path.normalize().toLowerCase().includes(q))) &&
      (!kind || x.kind === kind || (kind === "speech" && x.audio_seconds.speech)) &&
      (!state || (x.decision.choice || "none") === state),
  );
  const done = data.items.filter((x) => x.decision.choice).length;
  $("count").textContent = visible.length;
  $("completion").max = data.items.length || 1;
  $("completion").value = done;
  $("progress").textContent = done + " / " + data.items.length + " reviewed";
  const queue = $("queue");
  thumbs.disconnect();
  queue.replaceChildren();
  for (const item of visible) {
    const card = item.cards[0],
      btn = el("button", "entry");
    btn.id = "row-" + item.rank;
    btn.title = visibleText(card.path);
    btn.setAttribute("aria-current", String(item === active));
    const thumb = el("div", "thumb"),
      img = el("img");
    img.alt = "";
    img.dataset.src = url(card, "poster");
    img.onerror = () => (img.hidden = true);
    thumb.append(img, el("small", null, "#" + item.rank));
    const info = el("span", "info"),
      tag = el("span", "tag");
    tag.append(icon(item.kind === "repeat" ? "compare" : item.kind, 13), labels[item.kind]);
    if (item.decision.choice) tag.append(" · " + labels[item.decision.choice]);
    info.append(
      el("b", null, shortname(card)),
      el("span", "mono", card.interval.map((t) => time(t)).join(" – ")),
      tag,
    );
    btn.append(thumb, info, el("span", "grade" + (item.score >= 55 ? " high" : ""), item.score));
    btn.onclick = () => choose(item, true);
    queue.append(btn);
    thumbs.observe(img);
  }
  if (!visible.length) queue.append(el("p", "none", "No matching segments."));
}
function release() {
  stop();
  generation++;
  for (const p of players) {
    p.v.onerror = null;
    p.v.removeAttribute("src");
    p.v.load();
  }
  players = [];
  $("players").replaceChildren();
}
function stop() {
  running = false;
  cancelAnimationFrame(animation);
  for (const p of players) p.v.pause();
  if (active && players[0]?.card === active.cards[0]) position();
  $("play").replaceChildren(icon("play"));
  $("play").setAttribute("aria-label", "Play");
}
function position() {
  $("time").textContent = time(active.cards[0].interval[0] + at, true);
  $("end").textContent = "/ " + time(active.cards[0].interval[0] + limit, true);
  $("seek").value = at;
}
function audioSettings() {
  const audible = players.filter((p) => p.card.audio);
  const current = $("audio").value;
  $("audio").replaceChildren();
  audible.forEach((p) => $("audio").add(new Option(p.role + " audio", p.card.id)));
  if (audible.some((p) => p.card.id === current)) $("audio").value = current;
  if (!audible.length) $("audio").add(new Option("No audio", ""));
  $("audio").disabled = audible.length < 2;
  $("mute").disabled = !audible.length;
  for (const p of players) p.v.muted = muted || p.card.id !== $("audio").value;
  $("mute").replaceChildren(icon(muted || !audible.length ? "mute" : "speaker"));
}
function syncTarget(p) {
  return p.mode === "clip" ? at - p.chunk * data.chunk : p.card.interval[0] + at;
}
function label(p) {
  const v = p.v;
  const mode =
    p.mode === "lrf"
      ? "LRF"
      : p.mode === "clip"
        ? (p.card.preview ? "LRF preview" : "Preview") + (p.track ? " · Track " + p.track : "")
        : "Original";
  const format = v.videoWidth ? v.videoWidth + "×" + v.videoHeight : "Loading…";
  p.meta.textContent =
    (p.role === "Reference" ? time(p.card.interval[0]) + " · " : "") + mode + " · " + format;
  p.meta.title =
    visibleText(p.card.path) +
    " · " +
    bytes(p.card.size) +
    " · " +
    (p.card.codec || "unknown").toUpperCase() +
    " · " +
    p.card.interval.map((t) => time(t, true)).join(" – ");
}
function load(p, mode) {
  const version = generation;
  p.mode = mode;
  p.ready = false;
  p.loadedAt = at;
  p.chunk = Math.floor(Math.min(at, Math.max(0, limit - 0.001)) / data.chunk);
  const v = p.v;
  v.onloadedmetadata = () => {
    if (version !== generation) return;
    if (
      mode === "lrf" &&
      (v.duration + 0.25 < p.card.interval[1] || (p.card.audio && v.audioTracks?.length === 0))
    ) {
      load(p, "original");
      return;
    }
    label(p);
    p.ready = true;
    v.currentTime = syncTarget(p);
    v.playbackRate = Number($("speed").value);
    if (running) start();
  };
  v.onerror = () => {
    if (version !== generation) return;
    fullMatches.check(p.card);
    stop();
    if (mode === "lrf") {
      message("problem", "Preview unavailable. Trying the original file.");
      load(p, "original");
    } else if (mode === "original") {
      message(
        "problem",
        "Direct playback unavailable. Preparing a short compatible preview with original sound.",
      );
      load(p, "clip");
    } else
      message(
        "problem",
        "Playback failed. Check that the media is connected, then rescan and restart review.",
      );
  };
  v.oncanplay = () => {
    if (version === generation && players.every((x) => x.ready)) message("problem", "");
  };
  v.onended = () => {
    if (!running || version !== generation) return;
    if (mode === "clip" && (p.chunk + 1) * data.chunk < limit) seek((p.chunk + 1) * data.chunk);
    else finish();
  };
  const suffix = p.track ? "/track/" + p.track : "";
  v.src = url(p.card, mode === "clip" ? "clip/" + p.chunk + suffix : mode);
  v.load();
}
function mount(initial = 0) {
  release();
  message("problem", "");
  const cards = active.cards,
    dual = cards.length === 2 && sideBySide;
  at = initial;
  limit = Math.min(...cards.map((c) => c.interval[1] - c.interval[0]));
  $("seek").max = limit;
  $("players").classList.toggle("dual", dual);
  $("inspect").hidden = $("compare").hidden = cards.length === 1;
  $("compare").setAttribute("aria-pressed", String(dual));
  $("compare").querySelector("span").textContent = dual ? "Side by side" : "Show comparison";
  $("match").textContent =
    cards.length > 1
      ? (active.agreement * 100).toFixed(1) + "% visual match"
      : time(cards[0].interval[0]) + " – " + time(cards[0].interval[1]);
  const order = dual ? [1, 0] : [0];
  for (const i of order) {
    const card = cards[i],
      pane = el("div", "pane"),
      pic = el("div", "picture"),
      v = el("video"),
      badge = el("div", "badge"),
      caption = el("div", "caption"),
      meta = el("span", null, "Loading…");
    const role = i ? "Reference" : "Review",
      letter = i ? "A" : "B";
    badge.append(el("b", null, dual ? letter : ""), role);
    caption.append(el("b", null, filename(card)), meta);
    caption.title = visibleText(card.path);
    v.playsInline = true;
    v.preload = "metadata";
    v.disableRemotePlayback = true;
    v.setAttribute("aria-label", role + " video");
    pic.append(v, badge);
    pic.onclick = toggle;
    pane.append(pic, caption);
    $("players").append(pane);
    const p = { card, role, v, meta, track: 0 };
    const picker = window.trackSelector(card, role, (number) => {
      stop();
      p.track = number;
      $("audio").value = card.id;
      muted = false;
      audioSettings();
      load(p, number ? "clip" : preferredSource(p));
    });
    if (picker) pane.append(picker);
    players.push(p);
  }
  players.reverse();
  audioSettings();
  position();
  for (const p of players) load(p, preferredSource(p));
}
function preferredSource(p) {
  return $("source").value === "auto" ? (p.card.preview ? "lrf" : "original") : $("source").value;
}
function seek(t) {
  if (!active) return;
  at = Math.max(0, Math.min(t, limit));
  position();
  const next = Math.floor(Math.min(at, Math.max(0, limit - 0.001)) / data.chunk);
  for (const p of players) {
    if (p.mode === "clip" && p.chunk !== next) load(p, "clip");
    else if (p.ready) p.v.currentTime = syncTarget(p);
  }
}
function finish() {
  if (loop) {
    seek(0);
    start();
  } else {
    stop();
    seek(limit);
  }
}
let lastPaint = 0;
function tick(now = performance.now()) {
  if (!running) return;
  const main = players[0];
  if (players.every((p) => p.ready)) {
    at =
      main.mode === "clip"
        ? main.chunk * data.chunk + main.v.currentTime
        : main.v.currentTime - main.card.interval[0];
    at = Math.max(0, at);
    if (at >= limit - 0.012) {
      finish();
      return;
    }
    for (const other of players.slice(1)) {
      const target = syncTarget(other);
      if (!other.v.seeking && Math.abs(other.v.currentTime - target) > 0.15)
        other.v.currentTime = target;
    }
    if (now - lastPaint > 65) {
      for (const p of players) {
        // Chromium may accept a video even when its audio track is missing.
        if (
          p.card.audio &&
          !p.v.muted &&
          p.mode !== "clip" &&
          at - p.loadedAt > 0.75 &&
          p.v.webkitAudioDecodedByteCount === 0
        ) {
          for (const other of players) other.v.pause();
          load(p, p.mode === "lrf" ? "original" : "clip");
          return;
        }
      }
      position();
      lastPaint = now;
    }
  }
  animation = requestAnimationFrame(tick);
}
async function start() {
  if (!active) return;
  const version = generation;
  if (at >= limit - 0.025) seek(0);
  running = true;
  $("play").replaceChildren(icon("pause"));
  $("play").setAttribute("aria-label", "Pause");
  if (!players.every((p) => p.ready)) return;
  try {
    const pendingPlay = players.map((p) => p.v.play());
    await Promise.all(pendingPlay);
    if (version !== generation || !running) return;
    cancelAnimationFrame(animation);
    tick();
  } catch (e) {
    if (version !== generation || !running || e.name === "AbortError") return;
    stop();
    message("problem", "Playback paused. Press Play to resume or select Compatible preview.");
  }
}
function toggle() {
  if (running) stop();
  else start();
}
function evidence() {
  const x = active,
    card = x.cards[0];
  $("category").textContent = "Rank " + x.rank + "  /  " + labels[x.kind];
  $("name").textContent = filename(card);
  $("name").title = visibleText(card.path);
  $("score").textContent = x.score;
  $("reason").textContent = x.reasons.join(" ");
  $("points").replaceChildren();
  for (const [k, v] of Object.entries(x.components))
    if (v)
      $("points").append(
        el("span", "chip" + (v < 0 ? " negative" : ""), k + " " + (v > 0 ? "+" : "") + v),
      );
  $("sizeLabel").textContent = x.kind === "repeat" ? "Version estimate" : "Quiet edit estimate";
  $("bytes").textContent = bytes(x.version_bytes || x.potential_bytes);
  $("sizeNote").textContent = x.version_bytes
    ? "If the grade is replaceable"
    : bytes(x.visual_bytes) + " before audio";
  $("regions").replaceChildren();
  for (const r of x.audio_regions) {
    const marker = el("i", r.kind);
    marker.style.flexGrow = r.end - r.start;
    marker.title = time(r.start, true) + " · " + (r.cue || r.kind);
    marker.onclick = () => seek(r.start - card.interval[0]);
    $("regions").append(marker);
  }
}
let lastClip,
  recordingBusy = false;
const inspectRequest = (action, fields) => api("inspect", { ...fields, action });
async function refreshClip() {
  const current = active?.key;
  data = await api("queue");
  const rows = new Map(data.items.map((x) => [x.key, x]));
  undo = undo.filter((entry) => rows.has(entry.item.key));
  for (const entry of undo) entry.item = rows.get(entry.item.key);
  list();
  choose(visible.find((i) => i.key === current) || visible[0]);
}
// A saved choice stays true if the list does not load again. Show it on every segment of the clip.
async function showSaved(clips) {
  try {
    await refreshClip();
    return "";
  } catch (e) {
    for (const { path, choice, held, revision } of clips)
      for (const { cards } of data.items)
        for (const card of cards)
          if (card.path === path) Object.assign(card, { choice, held, revision });
    list();
    if (active) decision();
    return "The list on this page is not up to date. Reload the page. " + e.message;
  }
}
$("inspect").onclick = () => {
  if (!active || active.cards.length !== 2) return;
  stop();
  const cards = [...active.cards].reverse();
  window.inspectPair(
    cards,
    inspectRequest,
    async () => {
      const problem = await showSaved(cards);
      if (problem) message("notice", problem);
    },
    data.volume,
    data.chunk,
  );
};
// "same" is what the question said about a verified copy.
async function whole(choice, clip, same) {
  if (pending || recordingBusy) return;
  recordingBusy = true;
  $("clipConfirm").disabled = true;
  stop();
  try {
    const undoing = lastClip;
    const result =
      choice === "undo"
        ? await inspectRequest("undo-choice", { batch: undoing.batch })
        : await inspectRequest("choice", {
            tokens: [clip.id],
            revision: clip.revision,
            choice,
            unique: choice === "reject" && !same,
          });
    // Without a batch the clip had this choice before, and the last undo still works.
    if (choice === "undo") lastClip = null;
    else if (result.batch) lastClip = { batch: result.batch, clip, choice: clip.choice, held: clip.held };
    $("undoClip").disabled = !lastClip;
    const saved =
      choice === "undo"
        ? { path: undoing.clip.path, choice: undoing.choice, held: undoing.held }
        : { path: clip.path, choice, held: choice !== "reject" };
    const problem = await showSaved(
      result.batch ? [{ ...saved, revision: result.items[0].revision }] : [],
    );
    message(
      "notice",
      problem || (result.batch ? "" : "Nothing to change. The clip already has this choice."),
    );
    // A filter can put another clip on the screen now, so name the one that changed.
    if (choice === "undo")
      $("saved").textContent =
        "Undone. " + shortname(undoing.clip) + " is " + choiceName(undoing.choice) + " again.";
    else if (result.batch)
      $("saved").textContent =
        shortname(clip) + " is saved as " + choiceName(choice) + "." + reasonNote(result);
  } catch (e) {
    message("notice", e.message);
  } finally {
    recordingBusy = false;
    $("clipConfirm").disabled = false;
    $("clipChoice").close();
  }
}
$("clipCancel").onclick = () => $("clipChoice").close();
$("undoClip").onclick = () => whole("undo");
for (const [key, choice] of [
  ["protect", "protected"],
  ["keep", "keep"],
  ["later", "later"],
  ["reject", "reject"],
]) {
  $(key + "Clip").onclick = () => {
    if (!active || pending || recordingBusy) return;
    stop();
    const c = active.cards[0];
    const same = fullMatches.has(active.cards);
    $("clipHeading").textContent = {
      protected: "Protect this clip?",
      keep: "Keep this clip?",
      later: "Decide about this clip later?",
      reject: "Reject this clip?",
    }[choice];
    $("clipPrompt").textContent =
      visibleText(c.path) +
      "\n\n" +
      {
        protected:
          "Cleanup leaves the whole clip alone. You can undo this until you leave this page. After that, only the terminal can end the protection.",
        keep: "Cleanup leaves the whole clip alone.",
        later: "Cleanup leaves the whole clip alone until you decide.",
        reject:
          copyNote(c, active.cards[1]) +
          "\n\nThis is about the whole clip, not only this segment. No file moves now. Cleanup is a separate step.",
      }[choice] +
      (choice === "reject" ? "" : " Your segment marks stay saved.");
    $("clipConfirm").textContent =
      choice === "reject" ? (same ? "Reject clip" : "Reject even if unique") : "Save as " + choiceName(choice);
    $("clipConfirm").onclick = () => whole(choice, c, same);
    // The page can learn of a missing copy while this question is open.
    fullMatches.changed = () => {
      if (choice !== "reject" || !same || !$("clipChoice").open) return;
      $("clipChoice").close();
      // During a save, only the answer of the server says if the choice was saved.
      message(
        "notice",
        "The verified copy can be gone or changed. " +
          (recordingBusy ? "Wait for the answer of the server." : "Nothing was saved. Choose again."),
      );
    };
    $("clipChoice").showModal();
    $("clipCancel").focus();
  };
}
function decision() {
  const card = active.cards[0];
  $("wholeState").textContent = "Whole clip · " + choiceName(card.choice) + (card.held ? " · held" : "");
  $("rejectClip").disabled = card.held;
  $("laterClip").disabled = $("keepClip").disabled = card.choice === "protected";
  const d = active.decision;
  $("mark").textContent = d.choice
    ? labels[d.choice] + (d.trim ? " " + d.trim.map((t) => time(t, true)).join("–") : "")
    : "Unmarked";
  $("clear").disabled = !d.choice || pending;
  $("undo").disabled = !undo.length || pending;
  for (const choice of ["keep", "trim", "delete"]) {
    $(choice).disabled = pending;
    $(choice).setAttribute("aria-pressed", String(d.choice === choice));
  }
}
function choose(item, scroll = false) {
  active = item;
  $("review").hidden = !item;
  $("empty").hidden = !!item;
  if (!item) {
    release();
    $("empty").textContent = data.items.length
      ? "No matching segments. Try another filter."
      : "No ranked segments. Check your light scan and source files.";
    return;
  }
  sessionStorage.setItem("cursor", item.key);
  for (const row of $("queue").children)
    row.setAttribute("aria-current", String(row.id === "row-" + item.rank));
  const i = visible.indexOf(item);
  updateNavigation(i);
  $("saved").textContent = "";
  evidence();
  decision();
  mount();
  if (scroll && matchMedia("(max-width:860px)").matches) $("review").scrollIntoView();
  if (matchMedia("(min-width:861px)").matches)
    $("row-" + item.rank)?.scrollIntoView({ block: "nearest" });
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden && running) stop();
  if (document.hidden) audition?.video.pause();
});
function change(step) {
  const x = visible[visible.indexOf(active) + step];
  if (x) choose(x);
}
function updateNavigation(i) {
  $("position").textContent = i + 1 + " / " + visible.length;
  $("prev").disabled = i <= 0;
  $("next").disabled = i >= visible.length - 1;
}
function filter() {
  const prior = active;
  list();
  if (!visible.includes(prior)) choose(visible[0]);
  else updateNavigation(visible.indexOf(active));
}
async function save(item, choice, trim = null, undoing = false) {
  if (!item || pending) return;
  stop();
  const prior = item.decision;
  pending = true;
  $("cleanup").disabled = true;
  decision();
  message("notice", "");
  try {
    const saved = await api("mark", { key: item.key, revision: prior.revision, choice, trim });
    if (undoing) undo.pop();
    else undo.push({ item, prior });
    item.decision = saved;
    list();
    if (!visible.includes(item)) {
      $("state").value = "";
      list();
    }
    if (!visible.includes(item)) {
      $("kind").value = "";
      $("search").value = "";
      list();
    }
    if (active !== item) choose(item);
    else {
      updateNavigation(visible.indexOf(item));
      if (matchMedia("(min-width:861px)").matches)
        $("row-" + item.rank)?.scrollIntoView({ block: "nearest" });
    }
    $("saved").textContent = undoing ? "Undone" : "Saved locally";
  } catch (e) {
    message("notice", e.message);
  } finally {
    pending = false;
    $("cleanup").disabled = false;
    if (active) decision();
  }
}
function confirmMark(choice) {
  if (!active || pending) return;
  stop();
  confirmChoice = choice;
  const trim = choice === "trim",
    c = active.cards[0],
    bounds = c.interval;
  $("confirmTitle").textContent = trim ? "Mark a trim" : "Mark segment for deletion?";
  $("confirmText").textContent =
    filename(c) +
    " · " +
    bounds.map((t) => time(t, true)).join(" – ") +
    (trim ? ". Choose the portion to remove." : " Only this time range will be marked.");
  $("trimTools").hidden = !trim;
  $("saveMark").textContent = trim ? "Save trim" : "Mark delete";
  $("saveMark").classList.toggle("danger", !trim);
  const [a, b] = active.decision.trim || active.quiet_ranges[0] || bounds;
  for (const [id, v] of [
    ["from", a],
    ["to", b],
  ]) {
    const input = $(id);
    input.disabled = !trim;
    input.min = bounds[0];
    input.max = bounds[1];
    input.value = v;
    input.setCustomValidity("");
  }
  $("trimInfo").textContent = "Current playhead · " + time(bounds[0] + at, true);
  $("confirm").showModal();
  if (!trim) $("cancel").focus();
}
$("confirmForm").onsubmit = (e) => {
  e.preventDefault();
  let trim = null;
  if (confirmChoice === "trim") {
    trim = [$("from").valueAsNumber, $("to").valueAsNumber];
    if (!(trim[0] < trim[1])) {
      $("to").setCustomValidity("End must follow start.");
      $("to").reportValidity();
      return;
    }
  }
  $("confirm").close();
  save(active, confirmChoice, trim);
};
document.querySelectorAll("[data-current]").forEach(
  (b) =>
    (b.onclick = () => {
      $(b.dataset.current).value = Math.min(
        active.cards[0].interval[1],
        +(active.cards[0].interval[0] + at).toFixed(4),
      );
      $("to").setCustomValidity("");
    }),
);
$("from").oninput = $("to").oninput = () => $("to").setCustomValidity("");
$("cancel").onclick = () => $("confirm").close();
$("keep").onclick = () => save(active, "keep");
$("trim").onclick = () => confirmMark("trim");
$("delete").onclick = () => confirmMark("delete");
$("clear").onclick = () => save(active, null);
$("undo").onclick = () => {
  const last = undo.at(-1);
  if (last) save(last.item, last.prior.choice, last.prior.trim, true);
};
$("prev").onclick = () => change(-1);
$("next").onclick = () => change(1);
$("search").oninput =
  $("state").onchange =
  $("kind").onchange =
    () => {
      if (data) filter();
    };
$("compare").onclick = () => {
  sideBySide = !sideBySide;
  mount(at);
};
$("source").onchange = () => mount(at);
$("play").onclick = toggle;
$("seek").oninput = () => seek(+$("seek").value);
$("back").onclick = () => seek(at - 5);
$("forward").onclick = () => seek(at + 5);
$("mute").onclick = () => {
  muted = !muted;
  audioSettings();
};
$("audio").onchange = () => {
  muted = false;
  audioSettings();
};
$("loop").onclick = () => {
  loop = !loop;
  $("loop").setAttribute("aria-pressed", String(loop));
};
$("speed").onchange = () => players.forEach((p) => (p.v.playbackRate = Number($("speed").value)));
$("expand").onclick = () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.querySelector(".viewer").requestFullscreen?.();
};
$("export").onclick = async () => {
  try {
    const latest = await api("queue");
    const marks = latest.items
      .filter((x) => x.decision.choice)
      .map((x) => ({
        path: x.cards[0].path,
        interval: x.cards[0].interval,
        reference: x.cards[1]?.path,
        score: x.score,
        key: x.key,
        ...x.decision,
      }));
    const url = URL.createObjectURL(
      new Blob([JSON.stringify({ volume: latest.volume, marks }, null, 2)], {
        type: "application/json",
      }),
    );
    const a = el("a");
    a.href = url;
    a.download = "pyvidsort-marks.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) {
    message("notice", e.message);
  }
};
const shortcuts = {
  Space: "Play or pause",
  "← / →": "Seek five seconds",
  "↑ / ↓": "Previous or next segment",
  C: "Toggle comparison",
  I: "Compare full clips",
  "P / H / R": "Protect, hold for later or reject whole clip",
  M: "Mute or unmute",
  L: "Loop",
  F: "Full screen",
  "K / T / D": "Keep, trim or delete mark",
  "⌘ / Ctrl Z": "Undo decision",
  "?": "Show shortcuts",
};
for (const [key, text] of Object.entries(shortcuts)) {
  const row = el("div");
  row.append(el("span", null, text), el("kbd", null, key));
  $("keys").append(row);
}
$("shortcuts").onclick = () => $("help").showModal();
document.addEventListener("keydown", (e) => {
  if (
    !active ||
    e.repeat ||
    document.querySelector("dialog[open]") ||
    e.target.matches("input,select,textarea") ||
    e.altKey
  )
    return;
  const key = e.key.toLowerCase();
  if (e.metaKey || e.ctrlKey) {
    if (key !== "z") return;
    e.preventDefault();
    $("undo").click();
    return;
  }
  if (key === " " && e.target.matches("button:not(.entry)")) return;
  const id = {
    " ": "play",
    arrowleft: "back",
    arrowright: "forward",
    arrowup: "prev",
    arrowdown: "next",
    k: "keep",
    t: "trim",
    d: "delete",
    l: "loop",
    m: "mute",
    f: "expand",
    "?": "shortcuts",
    c: "compare",
    i: "inspect",
    p: "protectClip",
    h: "laterClip",
    r: "rejectClip",
  }[key];
  if (id && !$(id).hidden) {
    e.preventDefault();
    $(id).click();
  }
});
async function init() {
  data = await api("queue");
  $("volume").textContent = data.volume;
  $("driveSpace").textContent = bytes(data.free) + " free of " + bytes(data.total);
  document.title = data.volume + " · pyvidsort";
  if (data.purge_only) return initPurge();
  $("scope").textContent =
    amount(data.analyzed, "clip") +
    " · " +
    amount(data.excluded, "excluded range") +
    " · " +
    data.skipped.toLocaleString() +
    " skipped";
  if (!data.complete)
    message(
      "notice",
      "Partial ranking. " +
        amount(data.errors, "error") +
        " and " +
        amount(data.warnings, "warning") +
        ". " + (data.review_hint || "Check the source and rerun analysis."),
    );
  $("cleanup").disabled = false;
  if (data.restore_only) {
    $("empty").textContent = "Recovery session. Open Cleanup to restore a clip.";
    $("scope").textContent = "Restore only";
    $("cleanup").click();
    return;
  }
  $("export").disabled = false;
  list();
  if (location.pathname === "/cleanup") {
    $("empty").textContent = "Review saved decisions or restore a clip from quarantine.";
    $("cleanup").click();
    return;
  }
  const key = sessionStorage.getItem("cursor");
  choose(visible.find((x) => x.key === key) || visible.find((x) => !x.decision.choice) || visible[0]);
}
init().catch((e) => {
  showMessage($("empty"), e.message);
  message("notice", "Review unavailable. Open the current link from the terminal.");
});

// Cleanup is a separate, server-authorized operation. Marks alone never apply a cut.
let proposed,
  applying = false,
  refreshTimer,
  planRequest = 0;
// Audition the edit in the original timeline without writing even a temporary output.
let audition;
function endAudition() {
  if (!audition) return;
  const { panel, video, trigger } = audition;
  audition = null;
  video.pause();
  video.removeAttribute("src");
  video.load();
  panel.remove();
  trigger.textContent = "Play retained ranges";
}
function previewEdit(row, trigger) {
  const closing = audition?.trigger === trigger;
  endAudition();
  if (closing) return;
  const source = data.items.find((item) => item.rank === row.marks[0].rank).cards[0];
  const panel = el("div", "audition"),
    video = el("video"),
    status = el("div", "muted");
  audition = { panel, video, trigger };
  trigger.textContent = "Close playback";
  trigger.before(panel);
  panel.append(video, status);
  video.controls = true;
  video.playsInline = true;
  video.disableRemotePlayback = true;
  const proxy = source.preview && !source.audio;
  status.textContent = "Loading retained ranges…";
  video.onloadedmetadata = () => {
    if (audition?.video !== video) return;
    status.textContent =
      (proxy ? "LRF" : "Original") + " · Approximate playback. The player skips the marked cuts.";
    video.currentTime = row.retain[0][0];
    video.play().catch(() => {});
  };
  video.onerror = () => {
    if (audition?.video === video)
      status.textContent =
        "Source format unavailable in this browser. Use the Review links to inspect individual cuts.";
  };
  function align() {
    if (audition?.video !== video || video.seeking) return;
    const t = video.currentTime;
    const span = row.retain.find(([, end]) => t < end);
    if (!span) {
      video.pause();
      video.currentTime = row.retain[0][0];
    } else if (t < span[0]) video.currentTime = span[0];
  }
  video.onseeked = align;
  video.ontimeupdate = align;
  video.onended = () => {
    video.currentTime = row.retain[0][0];
  };
  video.src = url(source, proxy ? "lrf" : "original");
}
function planButton(label, row, action) {
  const button = el("button", "outline", label);
  button.type = "button";
  button.onclick = () => {
    endAudition();
    const applyingEdit = action === "APPLY";
    proposed = { ticket: row.ticket, confirm: action };
    $("authorizeTitle").textContent = applyingEdit
      ? "Apply to this clip?"
      : "Restore this clip?";
    $("authorizePath").textContent = visibleText(row.restore_target || row.path);
    $("authorizeInfo").textContent = applyingEdit
      ? (row.output
          ? "Create an edited MP4 and move the original into quarantine. "
          : "Move this whole clip into quarantine. ") +
        (row.survivor
          ? "An exact copy stays in place: " + visibleText(row.survivor) + "."
          : "The original may be your only copy.") +
        " This frees no space. Keep the drive connected until the operation finishes."
      : "Return the original to the displayed destination without overwriting other files. Any generated edit moves to quarantine and still uses space.";
    $("confirmLabel").textContent = "Type " + action + " to confirm";
    $("confirmation").value = "";
    $("confirmAction").textContent = label;
    $("confirmAction").disabled = true;
    $("authorize").showModal();
    $("confirmation").focus();
  };
  return button;
}
const spanLabel = ([a, b]) => time(a, true) + " – " + time(b, true);
function filePanel(row) {
  const card = el("article", "planCard");
  const top = el("div", "line");
  top.append(
    el("h3", null, row.path),
    el("span", "spacer"),
    el("strong", "amount", about(row.potential_bytes) + " less after a purge"),
  );
  card.append(top);
  const bar = el("div", "cutBar");
  bar.setAttribute("aria-label", "Retained and removed ranges");
  for (const [a, b] of row.cuts) {
    const cut = el("span");
    cut.style.left = (100 * a) / row.duration + "%";
    cut.style.width = (100 * (b - a)) / row.duration + "%";
    cut.title = "Remove " + spanLabel([a, b]);
    bar.append(cut);
  }
  card.append(bar);
  for (const mark of row.marks) {
    const line = el("div", "line plannedCut");
    const jump = el("button", "jump", "Review #" + mark.rank);
    jump.onclick = () => {
      const item = data.items.find((x) => x.rank === mark.rank);
      $("basket").close();
      $("kind").value = "";
      $("state").value = "";
      $("search").value = "";
      list();
      choose(item, true);
      seek(mark.range[0] - item.cards[0].interval[0]);
    };
    line.append(
      el("b", null, labels[mark.choice]),
      el("span", "mono", spanLabel(mark.range)),
      el("span", "spacer"),
      jump,
    );
    card.append(line);
    if (mark.reference) card.append(el("div", "muted", "Reference · " + mark.reference));
  }
  card.append(
    el(
      "div",
      "retained",
      row.retain.length
        ? "Keep · " + row.retain.map(spanLabel).join("  /  ")
        : "The whole clip goes to quarantine",
    ),
  );
  if (row.lrf) card.append(el("div", "muted", "LRF stays in place · " + row.lrf));
  if (row.survivor) card.append(el("p", null, "Verified exact survivor · " + row.survivor));
  const detail = el("details");
  detail.append(el("summary", null, "Paths and review evidence"));
  if (row.output)
    detail.append(
      el("p", null, "Edited copy · " + row.output + " (about " + bytes(row.extra_bytes) + ")"),
    );
  detail.append(el("p", null, "Quarantine · " + row.archive));
  for (const mark of row.marks) detail.append(el("p", null, "#" + mark.rank + " · " + mark.reason));
  card.append(detail);
  if (row.output) {
    const play = el("button", "outline", "Play retained ranges");
    play.onclick = () => previewEdit(row, play);
    card.append(play);
  }
  if (row.ticket)
    card.append(planButton(row.output ? "Apply cuts" : "Quarantine clip", row, "APPLY"));
  return card;
}
function planTile(label, value, detail) {
  const cell = el("div");
  cell.append(el("span", "muted", label), el("strong", null, value), el("span", "muted", detail));
  return cell;
}
function quarantineTile(q) {
  const plain = !q.edits && !q.previews;
  const size =
    q.damaged === q.files
      ? "Size unknown"
      : bytes(q.bytes) +
        (q.damaged ? " without " + amount(q.damaged, "damaged entry", "damaged entries") : "");
  return planTile(
    "In quarantine",
    amount(q.files, plain ? "clip" : "file"),
    q.files ? size + " · this space is not free yet" : "Nothing to restore",
  );
}
function planTiles(plan) {
  const totals = el("div", "planMetrics");
  if (plan.restore_only) {
    totals.append(quarantineTile(plan.quarantine));
    return totals;
  }
  const { rejected, cuts } = plan;
  totals.append(
    planTile(
      "Rejected clips",
      rejected ? amount(rejected.files, "clip") : "Unknown",
      !rejected
        ? "Could not be counted"
        : rejected.files
          ? bytes(rejected.bytes) + " · not in quarantine yet"
          : "None waiting",
    ),
    planTile(
      "Cuts inside clips",
      cuts === null ? "Unknown" : amount(cuts, "clip"),
      cuts === null
        ? "Could not be counted"
        : plan.files.length
          ? about(plan.potential_bytes) +
            " less, only after a purge · needs " +
            bytes(plan.extra_bytes) +
            " more until then"
          : cuts
            ? "None can be applied now"
            : "None waiting",
    ),
    quarantineTile(plan.quarantine),
  );
  return totals;
}
function planSteps(plan) {
  const steps = [];
  const note = (text, cls = "modeNote") => steps.push(showMessage(el("p", cls), text));
  const { rejected, cuts, trouble = [], quarantine: q } = plan;
  for (const text of trouble) note(text);
  if (q.interrupted)
    note(
      amount(q.interrupted, "earlier operation") +
        " did not finish. A file can be missing from quarantine, and no other file can move there until this is solved. See Recovery history below.",
    );
  if (q.damaged)
    note(
      amount(q.damaged, "entry", "entries") +
        " under Recovery history cannot be read in full. Follow the note there.",
    );
  if (rejected?.blocked_files) {
    note(amount(rejected.blocked_files, "rejected clip") + " cannot move to quarantine now:");
    const list = el("ul", "planList");
    for (const row of rejected.blocked)
      list.append(showMessage(el("li"), row.path + " · " + row.blocked));
    const more = rejected.blocked_files - rejected.blocked.length;
    if (more) list.append(el("li", null, "And " + more.toLocaleString() + " more"));
    steps.push(list);
  }
  const ready = rejected ? rejected.files - rejected.blocked_files : 0;
  const batch = plan.enabled || ["/cleanup", "/review"].includes(location.pathname);
  // The notes above say what to do first. Nearly all of these stop every batch.
  if (ready && !trouble.length && !q.interrupted && !q.damaged)
    note(
      amount(ready, "rejected clip") +
        (ready === 1 ? " waits" : " wait") +
        " for your check. " +
        (!batch
          ? "This session cannot check or move whole clips."
          : plan.enabled
            ? "Use the button below, then move to quarantine what you approve."
            : "Use the button below to see what would move. This session moves nothing."),
      "planCopy",
    );
  if (cuts > plan.files.length + plan.blocked.length)
    note(
      "Some saved cuts belong to clips outside this review. " +
        (batch ? "The button below lists them too." : "They are not listed here."),
      "planCopy",
    );
  if (batch) steps.push(batchButton());
  if (q.files) {
    const text = ["Files in quarantine still use the drive."];
    if (q.previews) text.unshift("The files include " + amount(q.previews, "LRF preview") + ".");
    if (q.edits)
      text.unshift(
        amount(q.edits, "edited copy", "edited copies") + " of restored clips stayed in quarantine.",
      );
    if (plan.enabled && q.files > q.edits + q.damaged)
      text.push("To get a clip back, choose Undo cleanup under Recovery history.");
    // A damaged entry stops every purge on the volume, and a last copy cannot be purged.
    const last = q.last_copies;
    if (plan.enabled && !q.damaged && q.files > last.length)
      text.push(
        "To remove " +
          (last.length ? "the other files" : "files") +
          " for good and free the space, stop this session and start web with --allow-purge instead.",
      );
    if (last.length)
      text.push(
        amount(last.length, "clip") +
          (last.length === 1 ? " was" : " were") +
          " moved as a possible last copy and cannot be purged: " +
          last.slice(0, 5).join(", ") +
          (last.length > 5 ? " and " + (last.length - 5).toLocaleString() + " more" : "") +
          ". To free that space, first restore the clip and put an exact copy of it on this drive. Then scan, reject it again and move it to quarantine again.",
      );
    note(text.join(" "), "planCopy");
  }
  if (!plan.enabled)
    note(
      "Preview only. Start web with --allow-cleanup for individually approved edits or reviewed batches.",
    );
  return steps;
}
// The terminal prints the words of the journal. The cleanup guide lists both.
const states = {
  prepared: ["Move not finished", "Move started"],
  applied: ["In quarantine", "Moved to quarantine"],
  restoring: ["Restore not finished", "Restore started"],
  restored: ["Restored", "Restored"],
  purging: ["Purge not finished", "Purge started"],
  purged: ["Permanently removed", "Permanently removed"],
  missing: ["Missing", "Found missing"],
};
const stateName = (state) => states[state]?.[0] ?? (state || "Unknown state");
const eventName = (state) =>
  states[state]?.[1] ?? String(state || "Unknown event").replace(/^./, (c) => c.toUpperCase());
function displayPlan(plan) {
  const area = $("basketBody");
  area.replaceChildren();
  $("access").textContent =
    plan.volume +
    " / " +
    (plan.restore_only ? "Restore only" : plan.enabled ? "Writes enabled" : "Dry run");
  area.append(planTiles(plan));
  if (!plan.restore_only) {
    area.append(...planSteps(plan));
    if (plan.files.length || plan.blocked.length) {
      const overview = el("div", "line overview");
      overview.append(
        el(
          "h3",
          null,
          amount(plan.files.length, "clip") +
            " to cut · " +
            time(plan.removed_seconds, true) +
            " to remove",
        ),
      );
      area.append(overview);
    }
    if (plan.files.length)
      area.append(
        el(
          "p",
          "planCopy",
          "Originals stay in quarantine for Undo. Sizes are estimated from duration. Edited copies use the first original video and audio tracks, re-encoded as H.264/AAC. Color and metadata may change.",
        ),
      );
    else if (
      plan.rejected?.files === 0 &&
      plan.cuts === 0 &&
      !plan.blocked.length &&
      !plan.trouble.length
    )
      area.append(
        el(
          "p",
          "muted",
          "Nothing waits for cleanup. Reject a clip, or mark a segment Trim or Delete, and it appears here. Keep marks never schedule a change.",
        ),
      );
    for (const row of plan.files) area.append(filePanel(row));
    for (const blocked of plan.blocked)
      area.append(blockedNote("modeNote", blocked.path, blocked.reason));
    const left = [
      plan.excluded ? amount(plan.excluded, "range") + " excluded by ranking" : "",
      plan.skipped ? amount(plan.skipped, "skipped clip") : "",
      bytes(plan.free_bytes) + " free on this drive now",
    ];
    area.append(el("p", "muted", left.filter(Boolean).join(" · ")));
  }
  if (plan.history.length || plan.restore_only) {
    area.append(el("h3", null, "Recovery history"));
    if (!plan.history.length) area.append(el("p", "muted", "No cleanup operations on this volume."));
    if (!plan.enabled && !plan.restore_only)
      area.append(
        el(
          "p",
          "modeNote",
          "Start web with --restore-only for Undo or --allow-purge to verify permanent removal separately.",
        ),
      );
    for (const entry of plan.history) {
      const card = el("article", "planCard");
      card.append(
        el("span", "eyebrow", stateName(entry.state)),
        el("h3", null, entry.path || "Unknown file"),
        el("div", "muted", entry.archive),
      );
      if (entry.damaged) card.append(showMessage(el("p", "modeNote"), entry.damaged));
      if (entry.restore_target)
        card.append(el("p", null, "Recovery destination · " + entry.restore_target));
      if (entry.paired_path) {
        card.append(
          el(
            "p",
            "muted",
            "Separate recovery entry for " + entry.paired_path + ". Undo here restores this file only.",
          ),
        );
      }
      if (entry.purge) {
        card.append(
          el(
            "p",
            "muted",
            entry.state === "purged"
              ? "Permanently removed. Survivor · " + entry.purge.survivor
              : entry.state === "missing"
                ? "Missing after an interrupted purge. Survivor · " + entry.purge.survivor
                : "Interrupted purge. Inspect in a new purge session.",
          ),
        );
      } else if (entry.output)
        card.append(
          el(
            "div",
            "muted",
            "Edit · " +
              bytes(entry.edited_bytes) +
              " · " +
              (entry.state === "restored" ? "retained in quarantine" : entry.output),
          ),
        );
      if (entry.events?.length) {
        const details = el("details");
        details.append(el("summary", null, "Operation history · UTC"));
        for (const event of entry.events) {
          const text = event.created_utc + " · " + eventName(event.state);
          details.append(showMessage(el("p", "muted"), text));
        }
        card.append(details);
      }
      if (entry.ticket) card.append(planButton("Undo cleanup", entry, "RESTORE"));
      area.append(card);
    }
  }
}
async function previewPlan(notice = "") {
  endAudition();
  const request = ++planRequest;
  clearTimeout(refreshTimer);
  $("basketBody").replaceChildren();
  message("planNotice", notice || "Checking your marks and source files…");
  try {
    const plan = await api("cleanup");
    if (request !== planRequest || !$("basket").open) return;
    if (plan.busy) {
      message("planNotice", plan.busy + "…");
      if (plan.batch) $("basketBody").append(pauseBatch(plan.batch));
      refreshTimer = setTimeout(() => previewPlan(), 1000);
      return;
    }
    message("planNotice", notice);
    displayPlan(plan);
  } catch (e) {
    message("planNotice", e.message);
  }
}
$("cleanup").onclick = () => {
  if (active) stop();
  $("basket").showModal();
  previewPlan();
};
$("basket").onclose = () => {
  if (!applying && $("basketBody").querySelector(".batchApproval"))
    api("batch", { action: "cancel" }).catch(() => {});
  endAudition();
  clearTimeout(refreshTimer);
  planRequest++;
};
$("basket").oncancel = (e) => {
  if (applying) e.preventDefault();
};
$("closePlan").onclick = () => $("basket").close();
$("refreshPlan").onclick = async () => {
  if ($("basketBody").querySelector(".batchApproval")) {
    try {
      await api("batch", { action: "cancel" });
    } catch (e) {
      message("planNotice", e.message);
      return;
    }
  }
  await previewPlan();
};
$("cancelAction").onclick = () => $("authorize").close();
$("confirmation").oninput = () => {
  $("confirmAction").disabled = $("confirmation").value !== proposed.confirm;
};
$("authorizeForm").onsubmit = async (e) => {
  e.preventDefault();
  if (applying || $("confirmation").value !== proposed.confirm) return;
  applying = true;
  $("authorize").close();
  $("closePlan").disabled = $("refreshPlan").disabled = true;
  $("basketBody").replaceChildren();
  message("planNotice", "Checking the confirmed plan…");
  const timer = setInterval(async () => {
    try {
      const status = await api("progress");
      if (applying && status.busy) message("planNotice", status.busy + "…");
    } catch {}
  }, 900);
  let notice;
  try {
    const result = await api("cleanup", proposed);
    notice =
      (result.state === "applied" ? "Applied. The original is in quarantine." : "Original restored.") +
      " " +
      bytes(result.free_bytes) +
      " free. Rescan and restart review before using changed files.";
    message("notice", notice);
    undo = [];
    if (active) decision();
  } catch (error) {
    notice = joinMessages([error.message, "Refresh recovery history before retrying."]);
  } finally {
    clearInterval(timer);
    applying = false;
    $("closePlan").disabled = $("refreshPlan").disabled = false;
    await previewPlan(notice);
  }
};
