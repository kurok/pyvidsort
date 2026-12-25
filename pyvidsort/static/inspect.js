"use strict";

// Pairs that the server compared in full while this page was open. A clip ID belongs to one
// version of a file, so a changed file never counts. Without an ID there is no match.
window.fullMatches = {
  pairs: new Set(),
  key: (ids) => [...ids].sort().join(" "),
  add(ids) {
    if (ids.length === 2 && ids.every(Boolean)) this.pairs.add(this.key(ids));
    this.changed?.();
  },
  has(cards) {
    return cards.length === 2 && this.pairs.has(this.key(cards.map((card) => card.clip)));
  },
  forget(cards) {
    this.pairs.delete(this.key(cards.map((card) => card.clip)));
    this.changed?.();
  },
  // After an error nobody knows which file is gone or changed, so no pair counts any more.
  clear() {
    this.pairs.clear();
    this.changed?.();
  },
  // A player does not say why it failed. Ask the server if the checked file is still there.
  async check(card) {
    const reply = await fetch("/media/" + card.id + "/original", { method: "HEAD" }).catch(() => null);
    if (!reply?.ok) this.clear();
  },
};
// The browser can show an old page again without loading it.
addEventListener("pageshow", (e) => {
  if (e.persisted) fullMatches.clear();
});

// Only a full comparison of both files takes this warning away. Missing data never does.
window.copyNote = (card, other) =>
  !other || !fullMatches.has([card, other])
    ? "It may be the only copy."
    : other.choice === "reject"
      ? "Its verified copy " + visibleText(other.path) + " is rejected too. One of them must stay."
      : "It has a verified copy: " + visibleText(other.path) + ".";

// Numbered tracks are one-based audio ordinals in the checked original.
window.trackSelector = function (card, side, change) {
  if (card.tracks.length < 2) return null;
  const select = document.createElement("select");
  select.className = "trackPicker";
  select.setAttribute("aria-label", side + " soundtrack");
  select.add(new Option("Default audio", "0"));
  card.tracks.forEach((t, index) => {
    const language = t.tags?.language;
    const label = [
      "Track " + (index + 1),
      language === "und" ? "" : language,
      t.channels && t.channels + " ch",
      t.codec_name,
    ]
      .filter(Boolean)
      .join(" · ");
    select.add(new Option(label, String(index + 1)));
  });
  select.onchange = () => change(Number(select.value));
  return select;
};

// Both the ranked queue and library supply checked media IDs. No filesystem paths are sent.
window.inspectPair = function (cards, request, onClose, volume, chunk = 12) {
  const make = (name, text, cls) => {
    const item = document.createElement(name);
    if (text !== undefined) item.textContent = visibleText(text);
    if (cls) item.className = cls;
    return item;
  };
  function button(text, click) {
    const b = make("button", text);
    b.onclick = click;
    return b;
  }
  const modal = make("dialog", undefined, "pairReview");
  const solo = cards.length === 1;
  const heading = solo ? "Inspect clip" : "Compare full clips";
  modal.setAttribute("aria-label", heading);
  modal.classList.toggle("solo", solo);
  const bar = make("div", undefined, "pairBar"),
    panes = make("div", undefined, "pairPanes"),
    feedback = make("p", "", "pairFeedback"),
    offset = make("input"),
    mode = make("select"),
    sound = make("select"),
    sync = !solo && cards.every((c) => c.interval),
    initial = sync ? cards[1].interval[0] - cards[0].interval[0] : 0;
  feedback.setAttribute("role", "status");
  mode.setAttribute("aria-label", "Playback link");
  mode.add(new Option("Linked", "linked"));
  mode.add(new Option("Independent", "separate"));
  mode.add(new Option("Play A · hold B", "A"));
  mode.add(new Option("Play B · hold A", "B"));
  mode.value = solo ? "A" : sync ? "linked" : "separate";
  sound.setAttribute("aria-label", "Pair audio");
  for (const ch of solo ? ["A", "Mute"] : ["A", "B", "Mute"])
    sound.add(new Option(ch === "Mute" ? ch : ch + " audio", ch));
  offset.type = "number";
  offset.step = "0.01";
  offset.value = initial.toFixed(3);
  offset.setAttribute("aria-label", "B minus A in seconds");
  const title = make("div", undefined, "pairBar");
  title.append(
    make("h2", heading),
    button("Close", () => modal.close()),
  );
  const note = make(
    "p",
    solo
      ? cards[0].tracks.length > 1
        ? "Choose a soundtrack to hear that track in short compatible previews."
        : "If the original does not play, choose Compatible for short previews."
      : sync
        ? "A is the reference. Protection, sound and duration set the order. Watch both endings and listen before you choose what to keep."
        : "The two clips are not lined up. Move both to the same moment, then choose Align here.",
  );
  let started = false,
    frame,
    turning = 0,
    busy = false,
    dirty = false;
  const play = button("Play", toggle);
  const linked = () => mode.value === "linked";
  const chosen = () => views.filter((s) => mode.value.length > 1 || mode.value === s.letter);
  function pause() {
    turning++;
    started = false;
    cancelAnimationFrame(frame);
    for (const s of views) s.video.pause();
    play.textContent = "Play";
  }
  function audio() {
    for (const s of views) s.video.muted = sound.value !== s.letter;
  }
  function jump(s, t) {
    pause();
    if (linked()) {
      const left = t - (s === views[0] ? 0 : Number(offset.value));
      views[0].seek(left);
      views[1].seek(left + Number(offset.value));
      if (
        left < 0 ||
        left > cards[0].duration ||
        left + Number(offset.value) < 0 ||
        left + Number(offset.value) > cards[1].duration
      ) {
        mode.value = "separate";
        feedback.textContent = "One clip has no picture at this time. The two now play independently.";
      }
    } else s.seek(t);
  }
  function tick() {
    if (!started) return;
    if (linked()) {
      const [a, b] = views,
        goal = a.now() + Number(offset.value);
      if (goal < 0 || goal > b.card.duration) return pause();
      if (!b.video.seeking && Math.abs(goal - b.now()) > 0.15) b.seek(goal);
    }
    frame = requestAnimationFrame(tick);
  }
  async function toggle() {
    if (started) return pause();
    const version = ++turning;
    started = true;
    play.textContent = "Pause";
    try {
      await Promise.all(chosen().map((s) => s.video.play()));
      if (version === turning) tick();
    } catch {
      if (version === turning) {
        pause();
        feedback.textContent = "Playback failed. Check the drive, or choose Compatible.";
      }
    }
  }
  function align() {
    if (!Number.isFinite(offset.valueAsNumber)) return;
    mode.value = "linked";
    jump(views[0], views[0].now());
  }
  mode.onchange = () => {
    pause();
    if (linked()) align();
    if (mode.value.length === 1) {
      sound.value = mode.value;
      audio();
    }
  };
  offset.onchange = align;
  sound.onchange = audio;
  const verify = button("Verify bytes", async () => {
    pause();
    if (!confirm("Read and compare both files in full? Limited to 16 GiB in total and 60 seconds.")) return;
    feedback.textContent = "Comparing every byte…";
    verify.disabled = true;
    // An older answer does not count while the files are read again, or if that fails.
    fullMatches.forget(cards);
    try {
      const result = await request("verify", { tokens: cards.map((c) => c.id) });
      if (result.identical && !result.same_file) fullMatches.add(cards.map((card) => card.clip));
      feedback.textContent = !result.identical
        ? "The files differ. They are not exact copies."
        : result.same_file
          ? "Both names belong to one file. There is no second copy."
          : "Every byte is the same. A and B are verified copies. No file moved.";
    } catch (e) {
      showMessage(feedback, e.message);
    } finally {
      verify.disabled = false;
    }
  });
  bar.append(
    play,
    mode,
    sound,
    make("span", "B − A (s)"),
    offset,
    button("Align here", () => {
      offset.value = (views[1].now() - views[0].now()).toFixed(3);
      align();
    }),
    button("Reset", () => {
      pause();
      offset.value = initial.toFixed(3);
      mode.value = sync ? "linked" : "separate";
      for (const s of views) s.seek(s.card.interval?.[0] || 0);
    }),
    verify,
  );
  if (solo) bar.replaceChildren(play, sound);
  const libraryReview = !!document.getElementById("storageReview");
  let lastChoice;
  const undo = button("Undo clip choice", async () => {
    if (busy || !lastChoice) return;
    pause();
    busy = true;
    try {
      const result = await request("undo-choice", { batch: lastChoice.batch });
      const restored = lastChoice.restore(result.items[0].revision);
      lastChoice = null;
      undo.disabled = true;
      feedback.textContent = "Undone. " + restored + " again.";
    } catch (e) {
      showMessage(feedback, e.message);
    } finally {
      busy = false;
      if (!modal.open && dirty) onClose();
    }
  });
  undo.disabled = true;
  if (libraryReview) bar.append(undo);
  function view(card, i) {
    const letter = i ? "B" : "A",
      name = solo ? "This clip" : letter,
      other = cards[1 - i],
      otherLetter = i ? "A" : "B",
      box = make("div", undefined, "pairPane"),
      video = make("video"),
      meter = make("input"),
      readout = make("output"),
      source = make("span"),
      status = make("small"),
      controls = make("div", undefined, "pairBar");
    const start = card.startAt ?? card.interval?.[0] ?? 0;
    let track = 0,
      preview = false,
      base = 0,
      target = start,
      waiting = true;
    const path = "/media/" + card.id + "/";
    video.playsInline = true;
    video.disableRemotePlayback = true;
    video.setAttribute("aria-label", "Full clip " + letter);
    meter.type = "range";
    meter.min = 0;
    meter.max = card.duration;
    meter.step = "0.001";
    meter.setAttribute("aria-label", "Position " + letter);
    const fps = (card.fps || "").split("/").map(Number);
    const rate = fps[0] / fps[1];
    const now = () => (waiting ? target : base + video.currentTime);
    function show() {
      meter.value = now();
      readout.textContent = now().toFixed(3) + " / " + card.duration.toFixed(3) + " s";
    }
    function load() {
      waiting = true;
      base = preview
        ? Math.floor(Math.min(target, Math.max(0, card.duration - 0.001)) / chunk) * chunk
        : 0;
      source.textContent = preview ? "Loading compatible preview…" : "Loading original…";
      const suffix = track ? "/track/" + track : "";
      video.src = path + (preview ? "context/" + Math.round(base / chunk) + suffix : "original");
      video.load();
      show();
    }
    function seek(t) {
      target = Math.min(card.duration, Math.max(0, t));
      if (preview && (target < base || target >= base + chunk)) load();
      else if (!waiting) video.currentTime = target - base;
      show();
    }
    const s = { card, letter, seek, now, video };
    video.onloadedmetadata = () => {
      waiting = false;
      video.currentTime = Math.max(0, target - base);
      source.textContent =
        (preview ? "Compatible · " : "Original · ") +
        video.videoWidth +
        "×" +
        video.videoHeight +
        (track ? " · Original track " + track : "");
      show();
    };
    video.ontimeupdate = show;
    video.onended = () => {
      if (!started) return;
      if (preview && base + chunk < card.duration - 0.01) {
        target = base + chunk;
        load();
        video.play().catch(() => pause());
      } else pause();
    };
    video.onerror = () => {
      pause();
      fullMatches.check(card);
      if (!preview) {
        preview = true;
        compatible.textContent = "Use original";
        load();
      } else source.textContent = "Playback failed. Check the drive and the file.";
    };
    video.onclick = () => {
      if (mode.value === "separate") {
        pause();
        mode.value = letter;
        sound.value = letter;
        audio();
      }
      toggle();
    };
    meter.oninput = () => jump(s, meter.valueAsNumber);
    const steps = [-1, 1].map((n) =>
      button(n === 1 ? "Next frame" : "Prev frame", () => jump(s, now() + n / (preview ? 24 : rate))),
    );
    for (const b of steps) {
      b.disabled = !Number.isFinite(rate) || rate <= 0;
      b.title = "Approximate step at average frame rate";
    }
    const compatible = button("Compatible", () => {
      pause();
      target = now();
      preview = !preview;
      track = 0;
      if (picker) picker.value = "0";
      compatible.textContent = preview ? "Use original" : "Compatible";
      load();
    });
    const picker = window.trackSelector(card, solo ? "Clip" : letter, (number) => {
      pause();
      target = now();
      track = number;
      preview = track > 0;
      compatible.textContent = preview ? "Use original" : "Compatible";
      sound.value = letter;
      if (mode.value.length === 1) mode.value = letter;
      audio();
      load();
    });
    controls.append(...steps, compatible);
    if (picker) controls.append(picker);
    const gaps = make("div", undefined, "pairGaps");
    s.renderMatch = () => {
      const same = fullMatches.has(cards);
      gaps.replaceChildren();
      if (same)
        gaps.append(
          make("small", "Verified copy of " + otherLetter + ". Every byte is the same.", "observed"),
        );
      if (card.interval) {
        const [l, r] = card.interval;
        for (const [a, b, text] of [
          [0, l, same ? "Start" : "Unchecked start"],
          [l, r, "Visual match"],
          [r, card.duration, same ? "End" : "Unchecked end"],
        ]) {
          if (b <= a) continue;
          const go = button(text + " · " + a.toFixed(2) + "–" + b.toFixed(2) + " s", () => {
            if (a !== l) mode.value = "separate";
            jump(s, a);
          });
          go.className = same || a === l ? "observed" : "unchecked";
          gaps.append(go);
        }
      } else if (!solo && !same) gaps.append(make("small", "Whole timeline unchecked"));
    };
    s.renderMatch();
    const tracks = card.tracks
      .map((t) =>
        [
          t.codec_name,
          t.channels ? t.channels + " ch" : "",
          t.tags?.language === "und" ? "" : t.tags?.language,
        ]
          .filter(Boolean)
          .join(" "),
      )
      .join(", ");
    const facts = make(
      "p",
      [
        volume,
        card.project,
        card.location,
        card.width + "×" + card.height,
        card.codec,
        Number.isFinite(rate) ? rate.toFixed(2) + " fps" : "fps unknown",
        formatSize(card.size),
        amount(card.tracks.length, "audio track"),
        tracks,
        ...card.tags,
      ]
        .filter(Boolean)
        .join(" · "),
    );
    const actions = make("div", undefined, "pairBar");
    const controlsByChoice = new Map();
    function renderChoice() {
      status.textContent = choiceName(card.choice) + (card.held ? " · held" : "");
      for (const [value, control] of controlsByChoice) {
        control.disabled = card.choice === "protected" || card.choice === value ||
          (value === "reject" && card.held);
      }
    }
    async function chooseClip(choice) {
      if (busy) return;
      pause();
      const path = visibleText(card.path);
      // For a verified copy the server compares again, and refuses if the other file is gone.
      const same = fullMatches.has(cards);
      if (choice === "reject" && !confirm(
        "Reject the whole clip " + path + "?\n\n" + copyNote(card, other) + "\n\nNo file moves now. Cleanup is a separate step."
      )) return;
      if (choice === "protected" && !confirm(
        "Protect " + path + " from cleanup?\n\nAfter you close this window, only the terminal can end the protection."
      )) return;
      busy = true;
      try {
        const result = await request("choice", {
          tokens: [card.id], revision: card.revision, choice, unique: choice === "reject" && !same,
        });
        if (!result.batch) {
          feedback.textContent = "Nothing to change. The clip already has this choice.";
          return;
        }
        dirty = true;
        const previous = { choice: card.choice, held: card.held };
        lastChoice = {
          batch: result.batch,
          restore(revision) {
            Object.assign(card, previous, { revision });
            renderChoice();
            return name + " is " + choiceName(card.choice);
          },
        };
        undo.disabled = false;
        Object.assign(card, { revision: result.items[0].revision, choice, held: choice !== "reject" });
        renderChoice();
        feedback.textContent =
          name + " is saved as " + choiceName(choice) + ". " + {
            keep: "Cleanup leaves it alone.",
            later: "Cleanup leaves it alone until you decide.",
            protected: "Cleanup leaves it alone. After you close this window, only the terminal can end the protection.",
            reject: "No file moved. Cleanup is a separate step.",
          }[choice] + reasonNote(result) + (solo ? "" : " " + otherLetter + " is unchanged.");
      } catch (e) {
        showMessage(feedback, e.message);
      } finally {
        busy = false;
        if (!modal.open && dirty) onClose();
      }
    }
    const options = [["keep", solo ? "Keep clip" : "Keep " + letter]];
    if (libraryReview) options.push(["later", "Later"], ["protected", "Protect"], ["reject", "Reject"]);
    for (const [value, label] of options) {
      const control = button(label, () => chooseClip(value));
      controlsByChoice.set(value, control);
      actions.append(control);
    }
    renderChoice();
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", solo ? "Clip" : "Clip " + letter);
    box.append(
      make("h3", solo ? card.path : letter + " · " + card.path),
      video,
      source,
      readout,
      meter,
      controls,
      gaps,
      facts,
      status,
      actions,
    );
    panes.append(box);
    load();
    return s;
  }
  const views = cards.map(view);
  fullMatches.changed = () => {
    for (const s of views) s.renderMatch();
  };
  audio();
  const hidden = () => {
    if (document.hidden) pause();
  };
  document.addEventListener("visibilitychange", hidden);
  modal.onclose = () => {
    pause();
    fullMatches.changed = null;
    document.removeEventListener("visibilitychange", hidden);
    for (const { video } of views) {
      video.onerror = video.onloadedmetadata = video.onended = null;
      video.removeAttribute("src");
      video.load();
    }
    modal.remove();
    if (!busy && dirty) onClose();
  };
  modal.append(title, note, bar, panes, feedback);
  document.body.append(modal);
  modal.showModal();
};
