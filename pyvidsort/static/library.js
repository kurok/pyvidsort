"use strict";
const $ = (id) => document.getElementById(id);
const video = document.querySelector("video");
const token = location.hash.slice(1) || sessionStorage.getItem("token");
if (location.hash) {
  sessionStorage.setItem("token", token);
  history.replaceState(null, "", location.pathname);
}
let active,
  lastQuery,
  items = [],
  offset = 0,
  lastBatch,
  ticket,
  seq = 0,
  opening = 0,
  referenceRequest = 0,
  reconnectingAt;
const selected = new Set();
const fields = {
  project: "Project",
  client: "Client",
  location: "Location",
  camera: "Camera",
  subject: "Subject",
  shot_type: "Shot type",
};
function node(tag, text) {
  const e = document.createElement(tag);
  e.textContent = messageLines(text).join("\n");
  return e;
}
for (const [name, label] of Object.entries(fields)) {
  const l = node("label", label),
    input = document.createElement("input");
  input.id = name;
  input.maxLength = 250;
  l.append(input);
  $("fields").append(l);
}
const durationHelp =
  "Run a light scan. If the file records no duration, scan a remuxed copy.";
function notice(text = "") {
  $("status").hidden = !text;
  showMessage($("status"), text);
}
async function request(action, body = {}) {
  try {
    const r = await fetch("/api/library", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Review-Token": token },
      body: JSON.stringify({ action, ...body }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error);
    return data;
  } catch (e) {
    // A file can be gone or changed, or the server can be a new one.
    fullMatches.clear();
    throw e;
  }
}
// The status line reports what was saved. A problem of the player gets its own line below it.
function playbackNote(text = "") {
  $("playback").hidden = !text;
  showMessage($("playback"), text);
}
let rangePlayback = null;
$("pauseAtRangeEnd").onchange = () => {
  if (!$("pauseAtRangeEnd").checked) rangePlayback = null;
};
video.addEventListener("seeking", () => {
  if (rangePlayback && (video.currentTime < rangePlayback.start || video.currentTime > rangePlayback.end))
    rangePlayback = null;
});
video.addEventListener("pause", () => {
  if (video.paused) rangePlayback = null;
});
video.addEventListener("timeupdate", () => {
  if (!rangePlayback || video.seeking || (video.paused && !video.ended)) return;
  const { end } = rangePlayback;
  if (video.currentTime < end) return;
  rangePlayback = null;
  video.pause();
  if (video.currentTime > end) video.currentTime = end;
});
// Split at commas. Quotation marks around a keyword keep its comma, as in a CSV file. Curly ones
// count too, because macOS can insert them. At any other place they are a part of the keyword.
const splitWords = (id) =>
  Array.from(
    $(id).value.matchAll(/\s*(?:"((?:[^"]|"")*)"|[“„]([^“”„]*)[”“])\s*(?:,|$)|([^,]+)/g),
    ([, straight, curly, plain]) => ({
      word: (plain ?? curly ?? straight.replaceAll('""', '"')).trim(),
      quoted: plain === undefined,
    }),
  ).filter((entry) => entry.word);
const words = (id) => splitWords(id).map((entry) => entry.word);
$("pair").onclick = async () => {
  if (selected.size !== 2) return;
  rangePlayback = null;
  video.pause();
  try {
    const { cards } = await request("pair", { ids: [...selected] });
    window.inspectPair(cards, request, () => search(), $("volume").textContent);
  } catch (e) {
    notice(e.message);
  }
};
function updateSelection() {
  if (selected.size) ++rangeLabelSelection;
  groupReview();
  updateKeywordCorrection();
  updateRangeLabelButton();
  updateReconnect();
  $("pair").disabled = selected.size !== 2;
  $("editHeading").textContent = selected.size
    ? "Edit " + amount(selected.size, "checked clip")
    : "Edit this clip";
  $("editor").hidden = !selected.size && !active?.editable;
  $("handoff").hidden = $("editor").hidden;
  $("exportMatchingRanges").hidden = !matchingRangeSelection();
  const editable = items.filter((i) => i.editable).length;
  $("checkPage").disabled = !editable;
  $("checkPage").checked = !!editable && selected.size === editable;
  $("checkPage").indeterminate = !!selected.size && !$("checkPage").checked;
  $("clearChecked").disabled = !selected.size;
  const bytes = items.reduce((sum, i) => sum + (selected.has(i.id) ? (i.bytes || 0) : 0), 0);
  $("checkedCount").textContent = selected.size + " checked · " + formatSize(bytes);
  $("checkedCount").title = bytes.toLocaleString() + " bytes checked";
  $("range").hidden = !!selected.size;
  if (selected.size) for (const k of ["start", "end", "name"]) $(k).value = "";
}
function matchedRangeHint(item) {
  const hit = item.data.ranges[item.matched_range];
  if (!hit) return "";
  const span = hit.start + "–" + hit.end + " s";
  const count = item.matching_ranges?.length;
  const matches = count > 1 ? amount(count, "matching range") : "";
  return ["Match", span, hit.name, ...hit.keywords, matches].filter(Boolean).join(" · ");
}
function list() {
  updateSavedFrameBrowse();
  const entries = $("clips");
  entries.replaceChildren();
  if (!items.length) entries.append(node("p", "No matches. Try fewer filters."));
  if (!items.length && splitWords("filterTags").filter((entry) => !entry.quoted).length > 1)
    entries.append(
      node(
        "p",
        "A comma separates two keywords. Put one keyword that contains a comma in quotation marks, " +
          'for example "harbor, boat".',
      ),
    );
  for (const item of items) {
    const card = node("div", ""),
      check = document.createElement("input"),
      b = node("button", visibleText(item.path));
    card.className = "clip";
    card.dataset.active = item.id === active?.id;
    card.dataset.clipId = item.id;
    check.type = "checkbox";
    check.disabled = !item.editable;
    check.checked = selected.has(item.id);
    check.setAttribute("aria-label", "Select " + visibleText(item.path));
    check.onchange = () => {
      if (check.checked) selected.add(item.id);
      else selected.delete(item.id);
      updateSelection();
    };
    const sort = lastQuery?.sort;
    let sortFact = "";
    if (["largest", "smallest"].includes(sort) && item.bytes != null) {
      sortFact = formatSize(item.bytes);
    } else if (["longest", "shortest"].includes(sort) && item.duration) {
      sortFact = item.duration.toLocaleString(undefined, { maximumFractionDigits: 2 }) + " s";
    } else if (["newest", "oldest"].includes(sort) && item.created) {
      sortFact = item.created.slice(0, 10);
    }
    b.append(
      node(
        "small",
        [
          item.volume,
          !item.complete ? "Scan incomplete" : item.online === null ? "Did not answer" : item.online ? "Online" : "Offline",
          choiceName(item.data.choice),
          sortFact,
          item.protections.length ? "Protected" : "",
          item.data.rating ? "★ " + item.data.rating : "",
          item.data.ranges.length ? amount(item.data.ranges.length, "saved range") : "",
          item.pending ? amount(item.pending.length, "pending suggestion") : "",
        ]
          .filter(Boolean)
          .join(" · "),
      ),
    );
    const savedFrame = node("span", " · Saved frame");
    savedFrame.className = "savedFrame";
    savedFrame.hidden = !item.frame;
    b.firstElementChild.append(savedFrame);
    const match = matchedRangeHint(item);
    if (match) b.append(node("small", match));
    b.onclick = () => selectResult(item);
    card.append(check, b);
    entries.append(card);
  }
  updateSelection();
}
function mark(which) {
  if (!active?.editable || selected.size || !Number.isFinite(video.duration)) return;
  $("range").open = true;
  const at = Number(video.currentTime.toFixed(3));
  const end = active.duration || Infinity;
  // Rounding at the end can pass the recorded duration.
  $(which).value = Math.min(at, end);
  if (at - end > 0.1)
    notice("The catalog ends this clip at " + end + " s. The mark was moved back to that time.");
}
$("markIn").onclick = () => mark("start");
$("markOut").onclick = () => mark("end");
document.addEventListener("keydown", (e) => {
  if (
    e.ctrlKey ||
    e.altKey ||
    e.metaKey ||
    e.target.matches("input,select,textarea") ||
    document.querySelector("dialog[open]")
  )
    return;
  if (["i", "o"].includes(e.key.toLowerCase())) mark(e.key.toLowerCase() === "i" ? "start" : "end");
});
const momentPrompts = new Map([
  ["visible-mlx-v3", "v3"],
  ["visible-mlx-v4", "v4"],
  ["visible-mlx-v3+v4", "v3 + v4"],
]);
function momentLabel(moment, separator) {
  const label = moment.source.toUpperCase() + separator + moment.at.toFixed(2) + " s";
  const prompt = momentPrompts.get(moment.prompt);
  return prompt ? label + " · " + prompt : label;
}
function groupReview() {
  const groups = new Map();
  for (const item of items) {
    if (!selected.has(item.id)) continue;
    for (const p of item.pending || []) {
      if (!groups.has(p.label)) groups.set(p.label, []);
      groups.get(p.label).push({ clip: item.id, revision: item.revision, id: p.id });
    }
  }
  $("groupReview").hidden = !groups.size;
  if (!groups.size) return;
  const menu = $("groupTerm"),
    previous = menu.value;
  const terms = Array.from(groups.keys()).sort(
    (a, b) => groups.get(b).length - groups.get(a).length || a.localeCompare(b),
  );
  menu.replaceChildren(...terms.map((term) => new Option(term, term)));
  if (groups.has(previous)) menu.value = previous;
  const scope = () => {
    $("groupScope").textContent =
      "Suggested on " + groups.get(menu.value).length + " of " + amount(selected.size, "checked clip") +
      ". Review the file list before saving.";
  };
  menu.onchange = scope;
  scope();
  for (const decision of ["accept", "rename", "dismiss"]) {
    $(decision + "Group").onclick = async () => {
      const label = menu.value,
        targets = groups.get(label);
      const current = () =>
        menu.onchange === scope && menu.value === label && !$("groupReview").hidden;
      try {
        const answer = await suggest({ targets, label, decision }, label, current);
        if (!answer || !current()) return;
        const { plan, rename } = answer;
        const summary = $("summary");
        ticket = plan.ticket;
        const verb = decision === "dismiss" ? "Dismiss " : "Add ";
        summary.replaceChildren(
          node(
            "strong",
            verb + "“" + (rename || label) + "” on " + amount(targets.length, "clip") +
              (rename ? " in place of “" + label + "”" : ""),
          ),
        );
        if (selected.size > targets.length) {
          summary.append(node("p", "Checked clips without this suggestion will stay unchanged."));
        }
        for (const row of plan.proposals) {
          if (!row.evidence) {
            summary.append(node("div", row.path + LINE_END + "Damaged suggestion"));
            continue;
          }
          const { model, prompt, digest, moments } = row.evidence;
          const times = moments.map((moment) => momentLabel(moment, " "));
          summary.append(
            node("div", [row.path, times.join(" · "), [model, prompt, digest.slice(0, 12)].join(" · ")].join(LINE_END)),
          );
        }
        $("confirm").showModal();
      } catch (e) {
        notice(e.message);
      }
    };
  }
}
function showProposals(item, proposals) {
  $("suggestions").hidden = !proposals?.length;
  for (const p of proposals || []) {
    const line = node("div", "");
    line.className = "proposal";
    if (!p.evidence) {
      const advice = "Damaged suggestion. Run suggest-tags again for this clip.";
      line.append(node("strong", p.label), node("small", advice));
      $("proposals").append(line);
      continue;
    }
    const { model, prompt, digest, moments } = p.evidence;
    const heading = node("strong", p.label);
    line.append(heading, node("small", [p.category, model, prompt, digest.slice(0, 12)].join(" · ")));
    const controls = node("div", "");
    controls.className = "line";
    for (const moment of moments) {
      const jump = node("button", momentLabel(moment, " · "));
      jump.onclick = () => {
        rangePlayback = null;
        video.pause();
        video.currentTime = moment.at;
      };
      controls.append(jump);
    }
    for (const decision of ["accept", "rename", "dismiss"]) {
      const button = node("button", decision[0].toUpperCase() + decision.slice(1));
      button.className = "singleDecision";
      button.onclick = async () => {
        const current = () => line.isConnected && active?.id === item.id;
        try {
          const body = { clip: item.id, revision: item.revision, id: p.id, decision };
          const answer = await suggest(body, p.label, current);
          if (!answer || active?.id !== item.id) return;
          const { plan } = answer;
          ticket = plan.ticket;
          const suggestion = plan.proposals[0];
          $("summary").replaceChildren(
            node(
              "div",
              item.path +
                LINE_END +
                (decision === "dismiss"
                  ? "Dismiss " + suggestion.label
                  : "Add keyword " + suggestion.resolution),
            ),
          );
          $("confirm").showModal();
        } catch (e) {
          notice(e.message);
        }
      };
      controls.append(button);
    }
    line.append(controls);
    $("proposals").append(line);
  }
}
// Preview a decision. If the server refuses a new keyword, ask again with the typed text.
async function suggest(body, label, current) {
  if (body.decision !== "rename") return { plan: await request("suggest", { ...body, rename: null }) };
  let rename = label,
    refusal = "";
  for (;;) {
    rename = await promptLabel(label, rename, refusal);
    if (!rename && refusal) notice(refusal);
    if (!rename || !current()) return;
    try {
      return { plan: await request("suggest", { ...body, rename }), rename };
    } catch (e) {
      if (!current()) throw e;
      refusal = e.message;
    }
  }
}
function promptLabel(word, text = word, refusal = "") {
  const ask = "Keyword to add instead";
  // Ask again with the typed text until it is one keyword, or stop after a cancel.
  for (;;) {
    text = window.prompt(refusal ? messageLines(refusal).join("\n") + "\n" + ask : ask, text)?.trim();
    // Count like the server. The length of a string counts most emoji twice.
    const size = Array.from(text || "").length;
    // The main field splits on commas.
    if (text?.normalize("NFKC").includes(",")) refusal = "Enter one keyword without commas.";
    else if (size > 100) refusal = "A keyword can have up to 100 characters, not " + size + ".";
    else return text;
  }
}
// Suggestions use ASCII keywords. Fold sharp S as well as ordinary case.
const keywordKey = (value) => value.normalize("NFKC").toLowerCase().replaceAll("ß", "ss").trim();
// Resolve to a keyword, null after a cancel or the empty string for a removal.
// After a refusal by the server, start with the typed text and the reason.
function askKeyword({
  title, label, value, typed = value, refusal = "", unchanged, submit, remove,
}) {
  return new Promise((resolve) => {
    const dialog = node("dialog", "");
    dialog.setAttribute("aria-labelledby", "trialRenameTitle");
    const heading = node("h2", title);
    heading.id = "trialRenameTitle";

    const form = node("form", "");
    form.method = "dialog";
    form.noValidate = true;
    const caption = node("label", label);
    const input = node("input", "");
    input.value = typed;
    input.maxLength = 100;
    input.required = true;
    input.autofocus = true;
    const error = node("p", "");
    error.id = "trialRenameError";
    error.setAttribute("role", "alert");
    input.setAttribute("aria-describedby", error.id);
    input.oninput = () => {
      error.textContent = "";
      input.removeAttribute("aria-invalid");
    };
    form.onsubmit = (event) => {
      const replacement = keywordKey(input.value);
      // The main field splits on commas. One long keyword would look the same in a preview.
      const list = replacement.includes(",");
      if (replacement && !list && replacement !== keywordKey(value)) return;
      event.preventDefault();
      error.textContent = list
        ? "Enter one keyword without commas."
        : replacement ? unchanged : "Enter a replacement keyword.";
      input.setAttribute("aria-invalid", "true");
      input.focus();
    };
    caption.append(input);

    const actions = node("div", "");
    actions.className = "line";
    const cancel = node("button", "Cancel");
    cancel.type = "button";
    cancel.onclick = () => dialog.close();
    actions.append(cancel);
    if (remove) {
      const drop = node("button", remove);
      drop.type = "button";
      drop.onclick = () => dialog.close("remove");
      actions.append(drop);
    }
    const rename = node("button", submit);
    rename.type = "submit";
    rename.value = "rename";
    rename.className = "primary";
    actions.append(rename);
    form.append(caption, error, actions);
    dialog.append(heading, form);
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (dialog.returnValue === "remove") return resolve("");
      resolve(dialog.returnValue === "rename" ? input.value.trim() : null);
    }, { once: true });
    document.body.append(dialog);
    dialog.showModal();
    showMessage(error, refusal);
  });
}
let labelClipOpen = false, correctionPending = false, correction;
function updateKeywordCorrection() {
  for (const button of $("tags").querySelectorAll("button"))
    button.disabled = !labelClipOpen || !!selected.size;
}
function showKeywords(item) {
  const tags = $("tags");
  tags.replaceChildren();
  for (const word of item?.data.keywords ?? []) {
    const entry = node("div", "");
    entry.className = "keyword";
    entry.append(node("span", word));
    if (item.editable) {
      const button = node("button", "Correct");
      button.type = "button";
      button.setAttribute("aria-label", "Correct keyword " + visibleText(word));
      button.onclick = () => correctKeyword(item, word);
      entry.append(button);
    }
    tags.append(entry);
  }
  updateKeywordCorrection();
}
function correctionCurrent(item) {
  return (
    active?.editable &&
    active.id === item.id &&
    active.revision === item.revision &&
    !selected.size
  );
}
const staleCorrection = "The open clip or selection changed. Nothing was corrected. Try again.";
async function correctKeyword(item, word) {
  if (!correctionCurrent(item) || !labelClipOpen || correctionPending) return;
  correctionPending = true;
  try {
    const answer = await askKeyword({
      title: "Correct saved keyword",
      label: "Replace with",
      value: word,
      unchanged: "Change the keyword, remove it or cancel.",
      submit: "Preview correction",
      remove: "Preview removal",
    });
    if (answer === null) return;
    if (!correctionCurrent(item)) return notice(staleCorrection);
    const plan = await request("preview", {
      ids: { [item.id]: item.revision },
      correct: { keyword: word, replacement: answer || null },
    });
    if (!correctionCurrent(item)) return notice(staleCorrection);
    if (document.querySelector("dialog[open]")) return;
    if (!plan.changed) return notice(nothingToChange);
    ticket = plan.ticket;
    correction = { ticket, item };
    const words = plan.items[0].data.keywords;
    const change = answer
      ? "Replace " + visibleText(word) + " with " + visibleText(answer)
      : "Remove " + visibleText(word);
    $("summary").replaceChildren(
      node("div", visibleText(item.path) + LINE_END + change),
      node("div", "Keywords after this change · " + (words.map(visibleText).join(", ") || "none")),
      node(
        "p",
        "This changes one whole-clip keyword. Saved ranges, other clips and pending suggestions stay as they are.",
      ),
      node(
        "p",
        answer
          ? "Any reviewed suggestion that supplied this keyword will use the replacement."
          : "Any reviewed suggestion that supplied this keyword will be dismissed.",
      ),
      node("p", "Unsaved editor changes are excluded. Saving refreshes and clears the editor."),
    );
    $("confirm").showModal();
  } catch (e) {
    notice(correctionCurrent(item) ? e.message : staleCorrection);
  } finally {
    correctionPending = false;
  }
}
const rangeLabelDialog = $("rangeLabelDialog");
const rangeLabelTarget = $("rangeLabelTarget");
const rangeLabelName = $("rangeLabelName");
const rangeLabelKeywords = $("rangeLabelKeywords");
const rangeLabelNotes = $("rangeLabelNotes");
const previewRangeLabels = $("previewRangeLabels");
let rangeLabelSelection = 0, rangeLabelDraft, rangeLabelPreview;
const staleRangeLabels = "The open clip or selection changed. Reopen Edit range labels.";

function updateRangeLabelButton() {
  const button = $("editRangeLabels");
  button.hidden = !active?.data.ranges.length;
  button.disabled = !active?.editable || !labelClipOpen || !!selected.size;
}

function rangeLabelCurrent(draft) {
  return (
    labelClipOpen &&
    correctionCurrent(draft.item) &&
    opening === draft.opening &&
    seq === draft.search &&
    rangeLabelSelection === draft.selection
  );
}

function rangeLabelTitle(range, index) {
  return ["Range " + (index + 1), range.start + "–" + range.end + " s", range.name]
    .filter(Boolean)
    .join(" · ");
}

function rangeLabelError(text = "") {
  const error = $("rangeLabelError");
  error.hidden = !text;
  showMessage(error, text);
}

rangeLabelTarget.onchange = () => {
  const range = rangeLabelDraft.item.data.ranges[Number(rangeLabelTarget.value)];
  rangeLabelName.value = range.name;
  rangeLabelKeywords.value = range.keywords.join("\n");
  rangeLabelNotes.value = range.notes;
  rangeLabelError();
};
$("editRangeLabels").onclick = () => {
  if ($("editRangeLabels").disabled || previewRangeLabels.disabled) return;
  rangeLabelDraft = { item: active, opening, search: seq, selection: rangeLabelSelection };
  rangeLabelTarget.replaceChildren(
    ...active.data.ranges.map((range, index) =>
      new Option(visibleText(rangeLabelTitle(range, index)), String(index)),
    ),
  );
  rangeLabelTarget.onchange();
  rangeLabelDialog.showModal();
};
$("cancelRangeLabels").onclick = () => rangeLabelDialog.close();

function rangeLabelSummary(heading, range) {
  const quote = (value) => JSON.stringify(visibleText(value));
  return node(
    "div",
    [
      heading,
      "Name · " + (range.name ? quote(range.name) : "none"),
      "Keywords · " + (range.keywords.map(quote).join(", ") || "none"),
      "Notes · " + (range.notes ? quote(range.notes) : "none"),
    ].join(LINE_END),
  );
}

$("rangeLabelForm").onsubmit = async (event) => {
  event.preventDefault();
  if (previewRangeLabels.disabled) return;
  const draft = rangeLabelDraft;
  if (!rangeLabelCurrent(draft)) return rangeLabelError(staleRangeLabels);
  const index = Number(rangeLabelTarget.value);
  const current = draft.item.data.ranges[index];
  const edit = {
    index,
    name: rangeLabelName.value,
    // Keep each nonblank line for server validation. trim() would remove a saved U+FEFF.
    keywords: rangeLabelKeywords.value.split("\n").filter((word) => /\P{White_Space}/u.test(word)),
    notes: rangeLabelNotes.value,
  };
  const inputs = [rangeLabelTarget, rangeLabelName, rangeLabelKeywords, rangeLabelNotes, previewRangeLabels];
  for (const input of inputs) input.disabled = true;
  rangeLabelError();
  try {
    const plan = await request("preview", {
      ids: { [draft.item.id]: draft.item.revision },
      range_labels: edit,
    });
    if (!rangeLabelDialog.open || rangeLabelDraft !== draft) return;
    if (!rangeLabelCurrent(draft)) return rangeLabelError(staleRangeLabels);
    if (!plan.changed) return rangeLabelError("These range labels already match the saved labels.");
    ticket = plan.ticket;
    rangeLabelPreview = { ticket, draft };
    $("summary").replaceChildren(
      node("div", draft.item.path + LINE_END + rangeLabelTitle(current, index)),
      rangeLabelSummary("Saved labels", current),
      rangeLabelSummary("Proposed labels", plan.items[0].data.ranges[index]),
      node("p", "This edit applies to the name, keywords and notes of this one saved range."),
      node("p", "Saving refreshes the library and clears unsaved editor changes."),
    );
    rangeLabelDialog.close();
    $("confirm").showModal();
  } catch (e) {
    if (rangeLabelDialog.open && rangeLabelDraft === draft)
      rangeLabelError(rangeLabelCurrent(draft) ? e.message : staleRangeLabels);
  } finally {
    for (const input of inputs) input.disabled = false;
  }
};
// A search also calls choose(). Only an explicit result click requests a preview.
function selectResult(item) {
  choose(item);
  if ($("previewOnSelect").checked && item.online === false && item.frame) {
    queueSavedPreview(item, () => {
      if ($("previewOnSelect").checked) return showReference();
    });
  }
}

let pendingPreview, loadingPreview = false;
async function queueSavedPreview(item, open) {
  // One cache read at a time. A new selection replaces any waiting preview.
  pendingPreview = { item, open, version: opening };
  if (loadingPreview) return;
  loadingPreview = true;
  try {
    while (pendingPreview) {
      const next = pendingPreview;
      pendingPreview = undefined;
      if (next.version === opening && next.item === active) await next.open();
    }
  } finally {
    loadingPreview = false;
  }
}

function clearReference() {
  const canvas = $("still");
  canvas.hidden = true;
  canvas.width = canvas.height = 0;
  $("currentFrame").hidden = true;
  $("currentFrameName").textContent = "";
  $("pinStill").hidden = true;
}
function updateSavedFrame(id, available) {
  const item = items.find((entry) => entry.id === id);
  if (item) item.frame = available;
  const badge = $("clips").querySelector(`[data-clip-id="${CSS.escape(id)}"] .savedFrame`);
  if (badge) badge.hidden = !available;
  if (active?.id === id) {
    active.frame = available;
    $("readStill").hidden = !available;
  }
  updateSavedFrameBrowse();
}
async function decodeReference(jpeg) {
  if (!jpeg) return null;
  try {
    const raw = Uint8Array.from(atob(jpeg), (c) => c.charCodeAt(0));
    return await createImageBitmap(new Blob([raw], { type: "image/jpeg" }));
  } catch {
    return null;
  }
}
$("pinStill").onclick = () => {
  const canvas = $("still");
  if (!active || canvas.hidden || !$("currentFrame").contains(canvas)) return;
  const pinned = $("pinnedStill");
  pinned.width = canvas.width;
  pinned.height = canvas.height;
  pinned.getContext("2d").drawImage(canvas, 0, 0);
  $("pinnedName").textContent = $("currentFrameName").textContent;
  $("pinnedFrame").hidden = false;
  $("pinStill").textContent = "Replace pinned frame";
};
$("unpinStill").onclick = () => {
  const pinned = $("pinnedStill");
  pinned.width = pinned.height = 0;
  $("pinnedName").textContent = "";
  $("pinnedFrame").hidden = true;
  $("pinStill").textContent = "Pin saved frame";
  if (!$("pinStill").hidden) $("pinStill").focus();
};
async function showReference(save = false) {
  const item = active,
    version = opening,
    attempt = ++referenceRequest;
  if (!item) return;
  const current = () => version === opening && attempt === referenceRequest;
  clearReference();
  const label = $("referenceState");
  label.textContent = save ? "Decoding one original frame…" : "Opening the saved frame…";
  try {
    let message = "Saved frame · the clip can have changed since";
    if (save) {
      const at = video.currentTime;
      const result = await request("save-reference", { id: item.id, at });
      updateSavedFrame(item.id, true);
      if (!current()) return;
      message =
        "Saved at " +
        result.at.toFixed(3) +
        " s · the picture cache uses " +
        formatSize(result.cache_bytes);
    }
    const r = await request("reference", { id: item.id });
    if (!current()) return;
    const image = await decodeReference(r.image);
    try {
      if (!current()) return;
      if (!image) {
        // Somebody can remove it while this page is open.
        updateSavedFrame(item.id, false);
        label.textContent = "The saved frame is gone or damaged. Save it again.";
        return;
      }
      updateSavedFrame(item.id, true);
      const canvas = $("still");
      canvas.width = image.width;
      canvas.height = image.height;
      canvas.getContext("2d").drawImage(image, 0, 0);
      canvas.hidden = false;
      // The guided lookup moves this canvas into its own comparison.
      if ($("currentFrame").contains(canvas)) {
        $("currentFrameName").textContent = visibleText(item.volume + " · " + item.path);
        $("pinStill").hidden = $("currentFrame").hidden = false;
      }
      label.textContent = message;
    } finally {
      image?.close();
    }
  } catch (e) {
    if (current()) showMessage(label, e.message);
  }
}
$("storeStill").onclick = () => showReference(true);
$("readStill").onclick = () => queueSavedPreview(active, () => showReference());
const frameGroupSize = 9;
const frameSheet = $("savedFrameSheet");
const frameGrid = $("frameSheetGrid");
let frameSheetItems = [],
  frameGroup = 0,
  frameSheetRequest = 0,
  loadingFrameGroup = false,
  pendingFrameGroup;

function updateSavedFrameBrowse() {
  // The guided lookup moves the library's canvas into its own comparison.
  const regular = $("currentFrame").contains($("still"));
  $("browseSavedFrames").hidden = !regular || !items.some((item) => item.frame);
  const available = items.some((item) => item.frame && item.online === false);
  $("previewPreference").hidden = !regular || (!available && !$("previewOnSelect").checked);
}
function clearFrameSheetImages() {
  for (const canvas of frameGrid.querySelectorAll("canvas")) canvas.width = canvas.height = 0;
  frameGrid.replaceChildren();
}
function closeFrameSheet() {
  if (!frameSheet.open) return;
  ++frameSheetRequest;
  pendingFrameGroup = undefined;
  frameSheetItems = [];
  clearFrameSheetImages();
  $("frameSheetStatus").textContent = "";
  frameSheet.close();
}
function frameTile(item, index) {
  const tile = node("button", "");
  const picture = node("span", "Loading…");
  const caption = node("span", visibleText(item.volume + " · " + item.path));
  const match = matchedRangeHint(item);
  const rangeCount = item.data.ranges.length;
  const hint = node("small", match || (rangeCount ? amount(rangeCount, "saved range") : ""));
  tile.type = "button";
  tile.disabled = true;
  tile.className = "frameTile";
  picture.className = "frameTilePicture";
  caption.className = "frameTileCaption";
  caption.dir = "auto";
  caption.id = "frameTileCaption" + index;
  picture.id = "frameTilePicture" + index;
  hint.id = "frameTileHint" + index;
  tile.setAttribute("aria-labelledby", caption.id);
  tile.setAttribute("aria-describedby", hint.textContent ? hint.id + " " + picture.id : picture.id);
  tile.append(picture, caption);
  if (hint.textContent) tile.append(hint);
  tile.onclick = () => {
    selectResult(item);
    $("clips").querySelector(`[data-clip-id="${CSS.escape(item.id)}"] button`)?.focus();
  };
  frameGrid.append(tile);
  return picture;
}
function renderFrameGroup(group) {
  frameGroup = group;
  const attempt = ++frameSheetRequest;
  const current = () => frameSheet.open && frameSheetRequest === attempt;
  const start = group * frameGroupSize;
  const entries = frameSheetItems.slice(start, start + frameGroupSize);
  clearFrameSheetImages();
  frameGrid.scrollTop = 0;
  $("prevFrameGroup").disabled = group === 0;
  $("nextFrameGroup").disabled = start + entries.length >= frameSheetItems.length;
  const position = entries.length === 1
    ? "Frame " + (start + 1)
    : "Frames " + (start + 1) + "–" + (start + entries.length);
  $("frameSheetStatus").textContent = position + " of " + frameSheetItems.length;
  const pictures = entries.map(frameTile);
  pendingFrameGroup = () => loadFrameGroup(entries, pictures, current);
  loadFrameGroups();
}
async function loadFrameGroups() {
  if (loadingFrameGroup) return;
  loadingFrameGroup = true;
  try {
    // The catalog accepts one job at a time. Only the latest visible group waits.
    while (pendingFrameGroup) {
      const load = pendingFrameGroup;
      pendingFrameGroup = undefined;
      await load();
    }
  } finally {
    loadingFrameGroup = false;
  }
}
async function loadFrameGroup(entries, pictures, current) {
  let images;
  try {
    ({ images } = await request("reference-sheet", { ids: entries.map((item) => item.id) }));
  } catch {
    if (current()) $("frameSheetStatus").textContent = "Unable to load this group of saved frames.";
  }
  if (!current()) return;
  await Promise.all(entries.map(async (item, index) => {
    const image = await decodeReference(images?.[item.id]);
    try {
      if (!current()) return;
      const picture = pictures[index];
      if (!image) {
        picture.textContent = "Frame unavailable";
        return;
      }
      const scale = Math.min(1, 320 / image.width, 180 / image.height);
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(image.width * scale));
      canvas.height = Math.max(1, Math.round(image.height * scale));
      canvas.setAttribute("aria-hidden", "true");
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      picture.replaceChildren(canvas);
    } finally {
      image?.close();
    }
  }));
  if (current()) {
    for (const picture of pictures) picture.parentElement.disabled = false;
  }
}
$("browseSavedFrames").onclick = () => {
  if ($("browseSavedFrames").hidden || frameSheet.open) return;
  frameSheetItems = items.filter((item) => item.frame);
  if (!frameSheetItems.length) return;
  frameSheet.showModal();
  renderFrameGroup(0);
};
$("closeFrameSheet").onclick = closeFrameSheet;
frameSheet.oncancel = (event) => {
  event.preventDefault();
  closeFrameSheet();
};
for (const [id, step] of [["prevFrameGroup", -1], ["nextFrameGroup", 1]]) {
  $(id).onclick = () => {
    renderFrameGroup(frameGroup + step);
    if ($(id).disabled) {
      $(step < 0 ? "nextFrameGroup" : "prevFrameGroup").focus();
    }
  };
}
let evidenceRequest = 0;
async function inspectClip(options) {
  if (!active?.editable) return;
  const version = ++evidenceRequest;
  const item = active;
  const target = $("findings");
  target.textContent = "Checking two short windows…";
  try {
    const report = await request("evidence", { id: item.id, ...options });
    if (version !== evidenceRequest || active?.id !== item.id) return;
    if (report.score === null) {
      showMessage(target, "Unscored · " + report.reason);
      return;
    }
    const sample = report.coverage;
    target.replaceChildren(
      node(
        "p",
        "Technical score v" +
          report.scoring_version +
          " · " +
          report.score +
          "/100 · " +
          Object.keys(report.sources).join(", ") +
          " · " +
          amount(sample.frames, "frame") +
          " in " +
          amount(sample.windows, "window") +
          " · " +
          report.sampled_seconds +
          " s sampled · other moments unchecked.",
      ),
    );
    if (sample.motion_windows < sample.windows)
      target.append(node("p", "Motion could not be measured in every window."));
    const listen = (time, text) => {
      const b = node("button", text + " · " + time.toFixed(3) + " s");
      b.onclick = () => {
        rangePlayback = null;
        video.currentTime = time;
        video.play().catch(() => playbackNote("Playback failed. Check the original in another player."));
      };
      return b;
    };
    const audio = report.sound;
    target.append(node("p", "Sound · " + audio.status));
    for (const s of audio.samples) target.append(listen(s.start, s.status));
    for (const f of report.flags) {
      const row = node("div", "");
      row.className = "finding";
      row.append(
        node(
          "strong",
          f.signal +
            " · " +
            f.observations.length +
            " of " +
            amount(sample.windows, "window") +
            (f.dismissed ? " · dismissed" : ""),
        ),
        node("p", f.advice),
      );
      for (const o of f.observations) row.append(listen(o.start, "−" + o.points + " pts"));
      const act = node("button", f.dismissed ? "Restore flag" : "Dismiss flag");
      act.onclick = () => inspectClip({ [f.dismissed ? "restore" : "dismiss"]: f.id });
      row.append(act);
      target.append(row);
    }
  } catch (e) {
    if (version === evidenceRequest) showMessage(target, e.message);
  }
}
$("checkPicture").onclick = () => inspectClip({});
$("checkSound").onclick = () => inspectClip({ audio: true });
$("keywordSources").ontoggle = async () => {
  if (!$("keywordSources").open || !active) return;
  const id = opening;
  const target = $("origins");
  const names = {
    manual: "Manual",
    xmp: "XMP sidecar",
    embedded: "Embedded metadata",
    imported: "Imported tags",
    "confirmed suggestion": "Approved model suggestion",
    "earlier version": "Earlier version of this clip",
    unknown: "Unknown source",
  };
  target.replaceChildren(node("li", "Reading keyword history…"));
  try {
    const result = await request("origins", { id: active.id, revision: active.revision });
    if (id !== opening) return;
    target.replaceChildren();
    for (const entry of result.keyword_origins) {
      const revision = entry.revision == null ? "" : " · revision " + entry.revision;
      target.append(node("li", entry.keyword + " · " + names[entry.origin] + revision));
    }
  } catch (error) {
    if (id === opening) target.replaceChildren(showMessage(node("li"), error.message));
  }
};
let shotButtons = [];
function updateReconnect() {
  const disabled = !!selected.size || reconnectingAt === opening;
  $("reconnect").disabled = disabled;
  $("reconnectRange").disabled = disabled;
  updateOfflineShotButtons();
}
function shotReconnectValue(item, index) {
  if (!item.duration || $("reconnect").hidden || $("reconnectPosition").hidden) return null;
  const range = item.data.ranges[index];
  if (range.end > item.duration) return null;
  return index === item.matched_range && range.start === item.seek ? "" : String(index);
}
function updateOfflineShotButtons() {
  if (!active || active.editable) return;
  const focused = !$("matchingShotView").hidden && $("matchingShotsOnly").checked;
  const menu = $("reconnectRange");
  const matches = focused ? new Set(active.matching_ranges) : null;
  const choices = new Set(Array.from(menu.options, (option) => option.value));
  shotButtons.forEach((button, index) => {
    const value = matches?.has(index) ? shotReconnectValue(active, index) : null;
    const eligible = choices.has(value);
    button.disabled = !eligible || menu.disabled || $("reconnect").disabled;
    if (!eligible) button.removeAttribute("aria-pressed");
    else button.setAttribute("aria-pressed", value === menu.value);
  });
}
function showShotButtons() {
  const matches = active?.matching_ranges;
  const view = $("matchingShotView");
  const available = lastQuery?.same_range && matches?.length && !view.inert;
  view.hidden = !available;
  const toggle = $("matchingShotsOnly");
  if (!available) toggle.checked = false;
  $("selects").replaceChildren(...(toggle.checked ? matches.map((index) => shotButtons[index]) : shotButtons));
  let status = available ? amount(matches.length, "matching shot") : "";
  if (toggle.checked && !active.online) {
    const searchPositionOnly =
      matches.length === 1 &&
      $("reconnectRange").length === 1 &&
      active.data.ranges[matches[0]].end <= active.duration;
    if (!$("reconnectPosition").hidden) status += ". Select a shot to set Start after reconnect.";
    else if (searchPositionOnly) status += ". Reconnect opens at the matching shot.";
    else status += ". Reconnect start is unavailable for this clip.";
  }
  $("matchingShotStatus").textContent = status;
  updateOfflineShotButtons();
}
$("matchingShotsOnly").onchange = showShotButtons;
$("reconnectRange").onchange = updateOfflineShotButtons;
function reconnectPositions(item) {
  const menu = $("reconnectRange");
  menu.replaceChildren();
  $("reconnectPosition").hidden = true;
  if (!item?.duration || item.data.choice === "unknown") return;
  const matches = new Set(item.matching_ranges);
  const searchPosition = "Search position · " + item.seek + " s";
  menu.add(new Option(searchPosition + (matches.has(item.matched_range) ? " · Match" : ""), ""));
  item.data.ranges.forEach((range, index) => {
    const match = matches.has(index);
    if (range.end > item.duration) return;
    if (range.start === item.seek && (!match || index === item.matched_range)) return;
    const span = range.start + "–" + range.end + " s";
    const label = visibleText(
      [match ? "Match" : "", span, range.name, ...range.keywords].filter(Boolean).join(" · "),
    );
    menu.add(new Option(label.length > 120 ? label.slice(0, 119) + "…" : label, String(index)));
  });
  $("reconnectPosition").hidden = menu.length < 2;
}
async function choose(item, reconnecting = false) {
  closeFrameSheet();
  ++evidenceRequest;
  $("findings").replaceChildren();
  $("technical").hidden = !item?.editable;
  $("technical").open = false;
  playbackNote();
  $("openPlayer").hidden = true;
  $("openPlayer").onclick = null;
  $("storeStill").hidden = !item?.editable;
  $("storeStill").disabled = true;
  $("readStill").hidden = !item?.frame;
  $("referenceState").textContent = "";
  clearReference();
  const id = ++opening;
  active = item;
  shotButtons = [];
  labelClipOpen = false;
  rangePlayback = null;
  video.pause();
  video.removeAttribute("src");
  video.load();
  $("editor").reset();
  $("range").open = false;
  list();
  showKeywords(item);
  $("keywordSources").open = false;
  $("keywordSources").hidden = !item?.data.keywords.length;
  $("origins").replaceChildren();
  $("selects").replaceChildren();
  $("rangeEndPreference").hidden = !item?.editable || !item.data.ranges.length;
  $("suggestions").hidden = true;
  $("proposals").replaceChildren();
  $("facts").textContent = "";
  $("title").textContent = item ? visibleText(item.path) : "No matching clips";
  $("drive").textContent = item?.volume || "";
  $("state").textContent = item ? choiceName(item.data.choice) : "";
  $("offline").hidden = !!item?.editable;
  const canReconnect = item?.complete && !item.online && item.volume === $("volume").textContent;
  $("reconnect").hidden = !canReconnect;
  reconnectPositions(canReconnect ? item : null);
  $("offline").textContent = !item
    ? "Change your search to see more clips."
    : item.data.choice === "unknown"
      ? "Damaged labels. Put back review.sqlite from your backup to play or edit this clip."
    : !item.complete
      ? "Reconnect " + item.volume + ", finish a scan and restart its library session to play or edit."
      : item.online === null
        ? item.volume + " did not answer. Check its drive or network share, then " +
          (canReconnect ? "use Reconnect selected clip." : "search again.")
      : canReconnect
        ? "Connect " + item.volume + ", then use Reconnect selected clip to return to this shot."
        : "Connect " + item.volume + " and start its library session to play or edit this clip.";
  if (!item) {
    showShotButtons();
    return true;
  }
  const d = item.data;
  $("facts").textContent = [
    item.duration ? item.duration.toFixed(2) + " s" : "",
    item.created ? item.created + " · " + (item.creation_source || "recorded date") : "",
    item.width ? item.width + " × " + item.height : "",
    item.bytes == null ? "" : formatSize(item.bytes),
    item.protections.includes("probe failed or changed")
      ? "Video unavailable · damaged, unsupported, not readable or changed since scan"
      : "",
    item.protections.length ? "Protected · " + item.protections.join(", ") : "",
    d.favorite ? "Favorite" : "",
    d.rating ? "★ " + d.rating : "",
    d.project_hold ? "Project hold" : "",
    d.range_hold ? "Protected by a saved range" : "",
    ...Object.keys(fields).map((k) => d[k]),
    d.notes,
  ]
    .filter(Boolean)
    .join(" · ");
  const matches = new Set(item.matching_ranges);
  let seek = reconnecting ? (item.resume_at ?? item.seek) : item.seek;
  shotButtons = d.ranges.map((s, index) => {
    const b = node(
      "button",
      [s.start + "–" + s.end + " s", s.name, ...s.keywords, s.notes].filter(Boolean).join(" · "),
    );
    if (matches.has(index)) b.prepend(node("strong", "Match"), " · ");
    b.disabled = true;
    b.onclick = () => {
      if (id !== opening || b.disabled) return;
      if (!item.editable) {
        const value = shotReconnectValue(item, index);
        if (value !== null && !$("reconnect").disabled && !$("reconnectRange").disabled) {
          $("reconnectRange").value = value;
          updateOfflineShotButtons();
        }
        return;
      }
      const boundary = $("pauseAtRangeEnd").checked ? { start: s.start, end: s.end } : null;
      rangePlayback = boundary;
      seek = s.start;
      video.currentTime = seek;
      video.play().catch((e) => {
        if (id !== opening || rangePlayback !== boundary) return;
        rangePlayback = null;
        if (e.name !== "AbortError") playbackNote(e.message);
      });
    };
    return b;
  });
  showShotButtons();
  if (!item.editable) return true;
  try {
    const r = await request("open", {
      id: item.id,
      ...(reconnecting ? { revision: item.revision } : {}),
    });
    if (id !== opening) return false;
    // A scan in another tab can add a duration after the search.
    item.duration = r.card.duration || null;
    if (r.card.duration) {
      $("openPlayer").hidden = false;
      $("openPlayer").onclick = () => {
        rangePlayback = null;
        video.pause();
        const startAt = video.readyState ? video.currentTime : seek;
        window.inspectPair([{ ...r.card, startAt }], request, () => search(), item.volume);
      };
    }
    video.onloadedmetadata = () => {
      if (id === opening) {
        video.currentTime = seek;
        $("storeStill").disabled = false;
      }
    };
    video.onerror = () => {
      rangePlayback = null;
      playbackNote(
        r.card.duration
          ? "This browser cannot play the original. Choose Inspect clip for a compatible preview."
          : "Unable to play. Check the source. " + durationHelp,
      );
    };
    video.src = "/media/" + r.media + "/original";
    for (const button of shotButtons) button.disabled = false;
    showProposals(item, r.proposals);
    labelClipOpen = true;
    updateKeywordCorrection();
    updateRangeLabelButton();
    return true;
  } catch (e) {
    if (id === opening) playbackNote(e.message);
    return false;
  }
}
async function reconnectSelected() {
  const item = active;
  if (!item || item.online || !item.complete || selected.size || !lastQuery) return false;
  const version = opening;
  reconnectingAt = version;
  updateReconnect();
  try {
    return await search(undefined, item);
  } finally {
    if (reconnectingAt === version) {
      reconnectingAt = undefined;
      updateReconnect();
    }
  }
}
$("reconnect").onclick = reconnectSelected;
function updateSaveSearch() {
  const sameRange = $("sameRange").checked;
  $("rangeFilters").hidden = !sameRange;
  $("rangeKeywordStatus").disabled = !sameRange;
  $("minRangeSeconds").disabled = $("maxRangeSeconds").disabled = !sameRange;
  $("save").disabled =
    $("pendingOnly").checked ||
    sameRange ||
    $("savedFrameFilter").value !== "any" ||
    $("keywordStatus").value !== "any";
}
function addKeywordFilter(keyword) {
  const input = $("filterTags");
  if (!words("filterTags").includes(keyword)) {
    const quoted = '"' + keyword.replaceAll('"', '""') + '"';
    input.value = input.value ? quoted + ", " + input.value : quoted;
    input.setSelectionRange(quoted.length, quoted.length);
  }
  input.focus();
}
function showKeywordCounts(counts, filtered) {
  const panel = $("keywordCountPanel");
  const status = $("keywordCountStatus");
  const list = $("keywordCountItems");
  panel.hidden = !$("keywordCounts").checked;
  list.replaceChildren();
  list.hidden = panel.hidden || !counts?.items.length;
  if (panel.hidden) {
    status.textContent = "";
  } else if (!counts) {
    status.textContent = "Select Find to show keyword counts.";
  } else {
    const shown = counts.items.length;
    status.textContent =
      amount(counts.total, filtered ? "matching saved keyword" : "saved keyword") +
      " in results" +
      (shown < counts.total ? " · Showing " + shown : "");
    for (const { keyword, clips } of counts.items) {
      const button = node("button", keyword + " · " + clips);
      button.type = "button";
      button.setAttribute("aria-label", messageLines(keyword).join(" ") + ", " + amount(clips, "clip"));
      button.onclick = () => addKeywordFilter(keyword);
      list.append(button);
    }
  }
}
async function search(save, resume, page, done, fragment = lastQuery?.keyword_counts_containing) {
  closeFrameSheet();
  const id = ++seq, version = opening;
  updateSaveSearch();
  notice();
  try {
    let query = {
      search: $("search").value,
      tags: words("filterTags"),
      exclude: words("omitTags"),
      min_width: $("minWidth").valueAsNumber,
      min_height: $("minHeight").valueAsNumber,
      min_duration: $("fromSeconds").valueAsNumber,
      max_duration: $("toSeconds").valueAsNumber,
      camera: $("searchCamera").value.trim(),
      project: $("searchProject").value.trim(),
      since: $("since").value,
      until: $("until").value,
      offline: $("offlineOnly").checked,
      same_range: $("sameRange").checked,
      pending: $("pendingOnly").checked,
      saved_frame: $("savedFrameFilter").value,
      keyword_status: $("keywordStatus").value,
      choice: $("decisionFilter").value,
      any: $("match").value === "Any",
      favorite: $("fav").checked,
      rating: Number($("stars").value),
      all: $("all").checked,
      sort: $("sort").value,
      offset,
      collection: $("collection").value,
    };
    // Reconnect and paging reuse the filters and sort of the displayed results.
    if (resume) query = { ...lastQuery, offline: false };
    else if (page !== undefined) query = { ...lastQuery, offset: page };
    else if (query.same_range) {
      const status = $("rangeKeywordStatus").value;
      if (status !== "any") query.range_keyword_status = status;
      for (const [key, input] of [
        ["min_range_seconds", $("minRangeSeconds")],
        ["max_range_seconds", $("maxRangeSeconds")],
      ]) {
        if (!input.validity.valid || (input.value !== "" && !Number.isFinite(input.valueAsNumber))) {
          throw new Error("Enter finite, nonnegative saved-shot lengths in seconds.");
        }
        if (input.value !== "") query[key] = input.valueAsNumber;
      }
    }
    const keywordCounts = $("keywordCounts").checked;
    query.keyword_counts_containing = keywordCounts && fragment?.trim() ? fragment : undefined;
    const body = { ...query, save, keyword_counts: keywordCounts };
    if (resume) {
      body.resume = { id: resume.id, revision: resume.revision, seek: resume.seek };
      const choice = $("reconnectRange").value;
      if (choice !== "") {
        const index = Number(choice);
        const { start, end } = resume.data.ranges[index];
        body.resume.range = { index, start, end };
      }
    }
    const r = await request("find", body);
    if (seq !== id || (resume && (version !== opening || selected.size))) return false;
    const match = r.items.find((i) => i.id === active?.id);
    if (resume) {
      if (
        !match?.editable ||
        match.revision !== resume.revision ||
        match.seek !== resume.seek ||
        match.resume_at !== body.resume.range?.start
      ) {
        notice("This clip or range changed. Search again.");
        return false;
      }
      $("offlineOnly").checked = false;
    }
    lastQuery = query;
    $("volume").textContent = r.volume;
    $("archiveOrder").hidden = $("archive").hidden = !r.archive;
    const collection = $("collection").value;
    $("collection").replaceChildren(
      new Option("All collections", ""),
      ...r.collections.map((n) => new Option(n, n)),
    );
    // Another program can rename or delete a collection while this page is open.
    $("collection").value = r.collections.includes(collection) ? collection : "";
    offset = r.offset;
    $("pendingFilter").hidden = !r.pending_clips && !$("pendingOnly").checked;
    $("groupHint").hidden = $("pendingOnly").checked || !r.pending_clips;
    $("pendingCount").textContent = amount(r.pending_clips, "clip");
    $("count").textContent = r.files;
    $("matchingBytes").textContent =
      (r.files === 1 ? " clip" : " clips") + " · " + formatSize(r.bytes);
    $("matchSummary").title = r.bytes.toLocaleString() + " matching bytes";
    showKeywordCounts(r.keyword_counts, Boolean(body.keyword_counts_containing));
    $("prev").disabled = offset === 0;
    $("next").disabled = offset + 100 >= r.files;
    selected.clear();
    items = r.items;
    for (const item of items) item.frame = r.saved_frames.includes(item.id);
    const opened = await choose(match || items[0], !!resume);
    if (seq !== id) return false;
    // The list is fresh even if the clip that it shows first does not open.
    if (save) notice("Collection filters saved. Sort applies to the current library view.");
    else if (done) notice(done);
    else if (r.warnings.length) notice(r.warnings.join(" "));
    return opened;
  } catch (e) {
    if (seq === id && (!resume || opening === version)) notice(e.message);
    return false;
  }
}
$("pendingOnly").onchange = () => {
  offset = 0;
  search();
};
$("savedFrameFilter").onchange = updateSaveSearch;
$("keywordStatus").onchange = updateSaveSearch;
$("sameRange").onchange = updateSaveSearch;
$("keywordCounts").onchange = () => showKeywordCounts();
$("sort").onchange = () => {
  offset = 0;
  search();
};
$("checkPage").onchange = () => {
  selected.clear();
  if ($("checkPage").checked) for (const i of items) if (i.editable) selected.add(i.id);
  list();
};
$("clearChecked").onclick = () => {
  selected.clear();
  list();
};
$("save").onclick = () => {
  const name = prompt("Name this dynamic collection");
  if (name) search(name);
};
$("searchForm").onsubmit = (e) => {
  e.preventDefault();
  offset = 0;
  search(undefined, undefined, undefined, undefined, $("keywordCountsContaining").value);
};
$("prev").onclick = () => {
  search(undefined, undefined, Math.max(0, offset - 100));
};
$("next").onclick = () => {
  search(undefined, undefined, offset + 100);
};
const nothingToChange = "Nothing to change. The clips already have these values.";
$("merge").onclick = async () => {
  const choices = selected.size ? items.filter((i) => selected.has(i.id)) : [active];
  const rename = [$("oldKeyword").value.trim(), $("newKeyword").value.trim()];
  if (!rename.every(Boolean)) return notice("Enter the old and new spellings.");
  try {
    const result = await request("preview", {
      ids: Object.fromEntries(choices.map((i) => [i.id, i.revision])),
      rename,
    });
    if (!result.changed) return notice(nothingToChange);
    ticket = result.ticket;
    $("summary").replaceChildren(
      node(
        "p",
        "Merge " + rename.join(" → ") + " on clips and ranges. Other unsaved edits are excluded.",
      ),
    );
    for (const item of result.items)
      if (item.changed) $("summary").append(node("div", visibleText(item.path)));
    $("confirm").showModal();
  } catch (e) {
    notice(e.message);
  }
};
$("editor").onsubmit = async (e) => {
  e.preventDefault();
  const choices = selected.size ? items.filter((i) => selected.has(i.id)) : [active];
  const payload = {
    ids: Object.fromEntries(choices.map((i) => [i.id, i.revision])),
    fields: {},
    keep: $("keeper").checked,
    tags: words("keywords"),
  };
  if (payload.tags.some((tag) => tag.includes(",")))
    return notice(
      "A new keyword cannot contain a comma. Remove the quotation marks to enter two keywords.",
    );
  for (const k of [...Object.keys(fields), "notes"])
    if ($(k).value.trim()) payload.fields[k] = $(k).value.trim();
  if ($("rating").value !== "") payload.fields.rating = Number($("rating").value);
  for (const k of ["favorite", "project_hold"]) if ($(k).checked) payload.fields[k] = true;
  if ($("start").value !== "" || $("end").value !== "" || $("name").value) {
    if (!$("start").value || !$("end").value) return notice("Set both an in point and an out point.");
    payload.start = Number($("start").value);
    payload.end = Number($("end").value);
    if (!active.duration) return notice("This clip has no duration. " + durationHelp);
    if (payload.end > active.duration)
      return notice("This clip ends at " + active.duration + " s. Set an earlier out point.");
    if (payload.start >= payload.end) return notice("Set the out point after the in point.");
    payload.name = $("name").value;
  }
  try {
    const plan = await request("preview", payload);
    if (!plan.changed) return notice(nothingToChange);
    ticket = plan.ticket;
    $("summary").replaceChildren();
    if (plan.changed < plan.files)
      $("summary").append(
        node(
          "p",
          "Clips that have these values already and stay as they are: " +
            (plan.files - plan.changed) + " of " + plan.files + ".",
        ),
      );
    for (const i of plan.items) {
      const lines = [
        i.path,
        ...Object.entries(payload.fields).map(([k, v]) => (fields[k] || k) + " · " + v),
      ];
      if (payload.keep) lines.push("Mark the whole clip Keep");
      const cleared = plan.cleared_reasons?.find((x) => x.id === i.id);
      if (cleared) lines.push("Clear the reason of the earlier choice · " + visibleText(cleared.reason));
      if (payload.tags.length) lines.push(["Keywords", ...payload.tags].join(" · "));
      if (payload.start !== undefined)
        lines.push(
          "Saved range · " +
            [payload.start + "–" + payload.end + " s", payload.name].filter(Boolean).join(" · ") +
            " · protects the clip from cleanup",
        );
      $("summary").append(node("div", lines.join(LINE_END)));
    }
    $("confirm").showModal();
  } catch (e) {
    notice(e.message);
  }
};
$("cancel").onclick = () => $("confirm").close();
$("apply").onclick = async () => {
  $("confirm").close();
  const target = correction && correction.ticket === ticket ? correction.item : undefined;
  const rangeDraft = rangeLabelPreview?.ticket === ticket ? rangeLabelPreview.draft : undefined;
  correction = undefined;
  rangeLabelPreview = undefined;
  if (target && !correctionCurrent(target)) return notice(staleCorrection);
  if (rangeDraft && !rangeLabelCurrent(rangeDraft)) return notice(staleRangeLabels);
  try {
    const data = await request("apply", { ticket });
    // Without a batch nothing was saved, and the undo of the edit before still works.
    if (data.batch) {
      lastBatch = data.batch;
      $("undo").disabled = false;
    }
    const saved = data.changed ?? data.files;
    const done = data.batch ? "Saved changes to " + amount(saved, "clip") + "." : nothingToChange;
    return await search(undefined, undefined, undefined, done);
  } catch (e) {
    notice(e.message);
  }
};
$("undo").onclick = async () => {
  try {
    await request("undo", { batch: lastBatch });
    $("undo").disabled = true;
    return await search(undefined, undefined, undefined, "Last change undone.");
  } catch (e) {
    notice(e.message);
  }
};
function handoffSelection() {
  const choices = selected.size ? items.filter((i) => selected.has(i.id)) : [active];
  return { ids: Object.fromEntries(choices.map((i) => [i.id, i.revision])) };
}
function matchingRangeSelection() {
  if (!lastQuery?.same_range) return null;
  const choices = selected.size ? items.filter((i) => selected.has(i.id)) : [active];
  if (
    choices.length !== (selected.size || 1) ||
    !choices.every((i) => i?.editable && i.matching_ranges?.length)
  ) return null;
  return {
    ids: Object.fromEntries(choices.map((i) => [i.id, i.revision])),
    range_indices: Object.fromEntries(choices.map((i) => [i.id, i.matching_ranges])),
  };
}
async function downloadSelects(action, selection, filename) {
  try {
    const { csv } = await request(action, selection);
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch {
    notice("No exportable ranges. Check this selection and refresh the library.");
  }
}
$("exportSelects").onclick = () => downloadSelects("selects", handoffSelection(), "selects.csv");
$("exportMatchingRanges").onclick = () => {
  const selection = matchingRangeSelection();
  if (selection) return downloadSelects("selects-matching", selection, "matching-selects.csv");
};
let copyTicket;
$("archive").onclick = async () => {
  try {
    const plan = await request("archive", {
      ...handoffSelection(), layout: $("archiveLayout").value,
    });
    if (plan.errors.length) return notice(joinMessages(plan.errors.map((e) => e.error), " · "));
    copyTicket = plan.ticket;
    $("archiveStats").textContent = [
      plan.destination,
      formatSize(plan.required_bytes) + " to copy",
      formatSize(plan.free_bytes) + " free",
    ].join(" · ");
    $("archiveStats").title = plan.required_bytes.toLocaleString() + " bytes to copy";
    $("archiveList").replaceChildren(
      ...plan.warnings.map((text) => showMessage(node("p"), text)),
      ...plan.members.map((m) => node("div", m.action + " · " + m.output)),
    );
    $("doCopy").disabled = true;
    $("archiveText").value = "";
    $("archiveDialog").showModal();
  } catch (e) {
    notice(e.message);
  }
};
$("archiveText").oninput = () => {
  $("doCopy").disabled = $("archiveText").value !== "COPY";
};
$("dismissArchive").onclick = () => $("archiveDialog").close();
$("doCopy").onclick = async () => {
  $("doCopy").disabled = true;
  $("archiveDialog").close();
  notice("Copying and verifying the clips. Keep both drives connected.");
  try {
    const r = await request("copy", { ticket: copyTicket, confirm: $("archiveText").value });
    notice(
      joinMessages(
        [
          r.verified + " of " + amount(r.files, "file") + " verified",
          r.errors[0]?.error,
          ...r.warnings,
          r.unconfirmed,
          "Manifest " + r.manifest,
        ].filter(Boolean),
        " · ",
      ),
    );
  } catch (e) {
    notice(e.message);
  }
};
search();
