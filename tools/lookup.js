// This task appears only in the disposable Playwright browser. The library never loads it.
async ({ picture, duration, group }) => {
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
  intro.append(
    make("h2", "Find a B-roll shot offline"),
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
  finish.className = "primary";
  const prompt = make("div");
  prompt.append(
    make("h3", "Find this frame"),
    make("p", "Keyword “" + group + "” · about " + duration + " s"),
    make("small", "Try a filter or View saved frame."),
  );
  const spacer = make("span");
  spacer.className = "spacer";
  const bar = make("header", "", "lookupBar");
  bar.hidden = true;
  bar.append(target, prompt, spacer, giveUp, finish);
  document.querySelector("header").after(bar);
  document.getElementById("save").hidden = true;
  const player = document.getElementById("player");
  player.hidden = true;
  const main = document.querySelector("main");
  start.disabled = false;
  let started;
  start.onclick = () => {
    dialog.close();
    bar.hidden = main.hidden = false;
    started = performance.now();
  };
  const stop = (choice) => {
    if (!started || (choice && (!active || active.online || !active.complete))) return;
    const elapsed = (performance.now() - started) / 1000;
    started = null;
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
      make("h2", "What helped you?"),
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
      window.lookupAnswer = { selected, elapsed, helped };
    };
    dialog.replaceChildren(form);
    dialog.showModal();
  };
  window.showLookupResult = ({ correct_clip, replayed_in_range, selected, offline_seconds }) => {
    const done = make("button", "Close trial", "endLookup");
    const text = !selected
      ? "No clip selected"
      : !correct_clip
        ? "Different clip selected"
        : replayed_in_range
          ? "Matching shot replayed"
          : "Clip found, replay unverified";
    const group = make("form");
    group.append(
      make("h2", text),
      make("p", "Lookup time • " + offline_seconds + " seconds"),
      make("p", "No changes were made to your library."),
      done,
    );
    group.onsubmit = (e) => {
      e.preventDefault();
      window.lookupDone = true;
    };
    dialog.replaceChildren(group);
    dialog.showModal();
  };
  finish.onclick = () => stop(true);
  giveUp.onclick = () => stop(false);
};
