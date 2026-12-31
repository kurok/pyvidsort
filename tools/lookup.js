// This task appears only in the disposable Playwright browser. The library never loads it.
async ({ picture, duration, group, preview_on_select, show_progress }) => {
  const make = (tag, text, id) => {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (id) element.id = id;
    return element;
  };
  const dialog = make("dialog");
  dialog.oncancel = (e) => e.preventDefault();
  document.body.append(dialog);
  const start = make("button", "Start lookup", "beginLookup");
  start.className = "primary";
  const privacy = make(
    "p",
    "The timer stops when you choose a clip or give up. Only the result, time and the aids you select are reported. Close this window to cancel.",
  );
  const intro = make("form");
  const introHeading = make("h2", "Find a B-roll shot offline", "lookupDialogHeading");
  dialog.setAttribute("aria-labelledby", introHeading.id);
  intro.append(
    introHeading,
    make(
      "p",
      "Match a reference frame to one of the library clips while the test volume is offline. The test will reconnect the copies for playback.",
    ),
    privacy,
    start,
  );
  start.type = "button";
  dialog.append(intro);
  dialog.showModal();
  document.querySelector("main").hidden = true;

  start.disabled = true;
  const raw = Uint8Array.from(atob(picture), (c) => c.charCodeAt(0));
  const bitmap = await createImageBitmap(new Blob([raw], { type: "image/jpeg" }));
  const target = make("canvas", "", "targetFrame");
  const scale = Math.min(1, 224 / bitmap.width, 126 / bitmap.height);
  target.width = Math.round(bitmap.width * scale);
  target.height = Math.round(bitmap.height * scale);
  target.getContext("2d").drawImage(bitmap, 0, 0, target.width, target.height);
  bitmap.close();
  target.setAttribute("aria-label", "Frame to find");

  const finish = make("button", "Choose this clip", "confirmLookup");
  const giveUp = make("button", "Can't find it", "missLookup");
  finish.disabled = true;
  finish.className = "primary";
  const prompt = make("div");
  prompt.tabIndex = -1;
  prompt.append(
    make("p", "Keyword “" + group + "” · about " + duration + " s"),
    make(
      "div",
      preview_on_select
        ? "Click a clip name to view its saved frame. Compare both pictures and choose the matching clip."
        : "Click a clip name, then View saved frame. Compare both pictures and choose the matching clip.",
    ),
    make("small", "To narrow the list, enter the keyword in “Keywords, comma separated” and click Find."),
  );
  const spacer = make("span");
  spacer.className = "spacer";
  const bar = make("header", "", "lookupBar");
  bar.hidden = true;
  bar.style.flexWrap = "wrap";
  bar.append(prompt, spacer, giveUp);
  document.querySelector("header").after(bar);
  document.getElementById("save").hidden = true;
  $("previewPreference").hidden = true;
  const reconnect = document.getElementById("reconnect");
  if (reconnect) reconnect.style.display = "none";
  // The guided task verifies the search result at its assigned position.
  $("reconnectPosition").style.display = "none";
  $("matchingShotView").hidden = $("matchingShotView").inert = true;
  const aside = document.querySelector("main aside");
  aside.style.maxHeight = "none";
  aside.querySelector("footer").hidden = true;
  const player = document.getElementById("player");
  player.hidden = true;
  const readStill = $("readStill");
  const saved = $("still");
  const comparison = make("div");
  Object.assign(comparison.style, {
    display: "grid",
    gridTemplateColumns: "repeat(2, minmax(0, 1fr))",
    gap: "12px",
    marginBlock: "12px",
  });
  function framedFrame(title, canvas) {
    const figure = make("figure");
    figure.style.margin = "0";
    canvas.style.display = "block";
    canvas.style.maxWidth = "100%";
    figure.append(make("figcaption", title), canvas);
    return figure;
  }
  const savedFrame = framedFrame("Saved frame", saved);
  comparison.append(framedFrame("Frame to find", target), savedFrame);
  $("referenceControls").after(comparison);
  const instruction = make("p", "", "lookupChoice");
  instruction.setAttribute("role", "status");
  const actions = make("div");
  actions.append(instruction, finish);
  comparison.after(actions);
  const progress = make("div");
  const tally = make("span");
  tally.setAttribute("role", "status");
  const advance = make("button", "Next unseen frame");
  advance.type = "button";
  advance.disabled = true;
  progress.style.display = "flex";
  progress.style.flexWrap = "wrap";
  progress.style.alignItems = "center";
  progress.style.gap = "8px";
  progress.append(tally, advance);
  if (show_progress) $("referenceControls").after(progress);
  const main = document.querySelector("main");
  start.disabled = false;
  let started;
  let previewed;
  let lookupSearch = 0;
  const viewed = new Set();
  const visibleUnseen = () =>
    items.filter((item) => item.online === false && item.frame && !viewed.has(item.id));
  function updateProgress() {
    if (!show_progress || started == null) return;
    const seen = items.filter((item) => viewed.has(item.id)).length;
    const unseen = visibleUnseen().length;
    const text = seen + " of " + (seen + unseen) + " saved frames viewed";
    if (tally.textContent !== text) tally.textContent = text;
    advance.disabled = $("clips").inert || loadingPreview || !unseen;
    $("clips").querySelectorAll(".clip").forEach((row) => {
      row.querySelector(".lookupViewed").hidden = !viewed.has(row.dataset.clipId);
    });
  }
  const canChoose = () =>
    started != null && previewed === opening && active?.complete && !active.online;
  const chooseClip = choose;
  const renderList = list;
  const searchClips = search;
  // The library normally opens the first result. Only a clip-name click opens one in the trial.
  choose = (item, explicit = false) => {
    if (started == null) return chooseClip(item, explicit);
    previewed = null;
    finish.disabled = true;
    savedFrame.hidden = true;
    const chosen = explicit && item?.online === false ? item : undefined;
    const result = chooseClip(chosen);
    readStill.disabled = false;
    if (!chosen) $("title").textContent = "Select a clip";
    instruction.textContent = chosen
      ? "View the saved frame to compare this clip."
      : "Click a clip name to inspect it.";
    return result;
  };
  list = () => {
    renderList();
    if (started == null) return;
    $("clips").querySelectorAll(".clip button").forEach((button, index) => {
      const item = items[index];
      button.setAttribute("aria-pressed", String(item === active));
      if (show_progress) {
        const marker = make("small", "Saved frame viewed");
        marker.className = "lookupViewed";
        button.firstChild.after(marker);
      }
      button.onclick = () => {
        choose(item, true);
        if (preview_on_select && item === active && item.frame) {
          $("clips").querySelector('.clip button[aria-pressed="true"]')?.focus();
          requestPreview();
        } else {
          readStill.focus();
        }
      };
    });
    updateProgress();
  };
  search = async (save, resume) => {
    if (started == null) return searchClips(save, resume);
    const current = ++lookupSearch;
    $("clips").inert = true;
    choose();
    try {
      return await searchClips(save);
    } finally {
      if (current === lookupSearch) {
        $("clips").inert = false;
        updateProgress();
      }
    }
  };
  async function requestPreview() {
    if (!active?.frame || started == null) return;
    const pending = queueSavedPreview(active, compareSavedFrame);
    updateProgress();
    await pending;
    updateProgress();
  }
  advance.onclick = () => {
    if (advance.disabled || started == null) return;
    const item = visibleUnseen()[0];
    if (!item) return;
    choose(item, true);
    $("clips").querySelector('.clip button[aria-pressed="true"]')?.focus();
    requestPreview();
  };
  async function compareSavedFrame() {
    if (!active?.frame || started == null) return;
    const version = opening;
    previewed = null;
    finish.disabled = true;
    readStill.disabled = true;
    saved.hidden = savedFrame.hidden = true;
    instruction.textContent = "View the saved frame to compare this clip.";
    await showReference();
    if (version !== opening || started == null) return;
    readStill.disabled = false;
    if (!saved.hidden) {
      previewed = version;
      savedFrame.hidden = false;
      if (show_progress) {
        viewed.add(active.id);
        updateProgress();
      }
      instruction.textContent = "If both pictures show the same shot, choose this clip.";
      finish.disabled = !canChoose();
      actions.scrollIntoView({ block: "nearest" });
    }
  }
  readStill.onclick = requestPreview;
  start.onclick = () => {
    dialog.close();
    bar.hidden = main.hidden = false;
    started = performance.now();
    choose();
    prompt.focus();
  };
  const stop = (choice) => {
    if (started == null || (choice && !canChoose())) return;
    const elapsed = (performance.now() - started) / 1000;
    started = null;
    progress.remove();
    const selected = choice ? active.id : null;
    const form = make("form");
    const options = [
      ["keyword", "Keyword"],
      ["filter", "Filters"],
      ["thumbnail", "Saved frame"],
      ["notes", "Notes"],
      ["other", "Other"],
    ];
    form.append(
      make("h2", "What helped you?", introHeading.id),
      make("p", "Choose any that helped. Leave all blank if none did."),
    );
    for (const [value, title] of options) {
      const label = make("label"),
        check = make("input");
      check.type = "checkbox";
      check.name = "aid";
      check.value = value;
      label.append(check, title);
      form.append(label);
    }
    const send = make("button", choice ? "Reconnect and check" : "Finish lookup", "finishLookup");
    send.className = "primary";
    form.append(send);
    form.onsubmit = (e) => {
      e.preventDefault();
      const helped = new FormData(form).getAll("aid");
      dialog.close();
      bar.hidden = true;
      player.hidden = false;
      main.inert = true;
      comparison.hidden = actions.hidden = true;
      window.lookupAnswer = { selected, elapsed, helped };
    };
    dialog.replaceChildren(form);
    dialog.showModal();
  };
  window.showLookupResult = ({
    correct_clip, replayed_in_range, selected, offline_seconds, replay_first_frame_seconds,
  }) => {
    const done = make("button", "Close trial", "endLookup");
    done.type = "button";
    done.className = "primary";
    const hasFrame = Number.isFinite(replay_first_frame_seconds);
    let text;
    if (!selected) text = "No clip selected";
    else if (!correct_clip) text = "Different clip selected";
    else if (replayed_in_range) text = "Matching shot replayed";
    else if (hasFrame) text = "Matching clip selected, replay outside target range";
    else text = "Matching clip selected, no frame observed";
    const heading = make("h2", text, introHeading.id);
    heading.tabIndex = -1;
    const group = make("div");
    const time = (value) => Number.isFinite(value) ? value + " seconds" : "unavailable";
    group.append(
      heading,
      make("p", "Offline lookup time · " + time(offline_seconds)),
      make("p", "Reconnect to first observed frame · " + time(replay_first_frame_seconds)),
    );
    if (replayed_in_range) group.append(player);
    group.append(make("p", "Click Close trial to record the result and close the window."), done);
    main.hidden = true;
    done.onclick = () => {
      window.lookupDone = true;
    };
    dialog.replaceChildren(group);
    dialog.showModal();
    heading.focus();
  };
  finish.onclick = () => stop(true);
  giveUp.onclick = () => stop(false);
};
