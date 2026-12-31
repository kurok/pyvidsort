"use strict";

(() => {
  const pageSize = 12;
  // A longer list of problems starts closed, so that the queue stays in view.
  const openRows = 10;
  const modes = {
    exact: ["Exact copies", "Compare files byte for byte to verify copies."],
    auto: ["Automatic", "Check exact copies first. If they fall short, sample picture matches and technical concerns."],
    visual: ["Exact + visual", "Check exact copies and sample picture matches between versions."],
    all: ["All evidence", "Check exact copies, sample picture matches, and look for technical concerns in the remaining clips."],
  };
  const kinds = {
    exact: "Exact copy",
    version: "Possible version",
    technical: "Technical concern",
  };
  let report, page = 0, building = false, openingRow = false;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = window.visibleText(text);
    if (className) node.className = className;
    return node;
  }

  function button(text, onClick) {
    const control = element("button", text);
    control.type = "button";
    control.addEventListener("click", onClick);
    return control;
  }

  const modal = element("dialog", undefined, "storageReview");
  const title = element("h2", "Storage review");
  title.id = "storageReviewTitle";
  modal.setAttribute("aria-labelledby", title.id);
  const heading = element("div", undefined, "storageHeading");
  const volume = element("p", "", "storageVolume");
  const headerText = element("div");
  headerText.append(title, volume);
  heading.append(headerText, button("Close", () => modal.close()));

  const form = element("form");
  const controls = element("div", undefined, "storageControls");
  const amountLabel = element("label", "Storage goal");
  const amount = element("input");
  amount.type = "number";
  amount.min = "1";
  amount.step = "1";
  amount.value = "1";
  amount.required = true;
  amount.inputMode = "numeric";
  amount.autofocus = true;
  amountLabel.append(amount);
  const unitLabel = element("label", "Unit");
  const units = element("select");
  const goalLimits = { MiB: 2 ** 30, GiB: 2 ** 20, TiB: 2 ** 10 };
  for (const unit of Object.keys(goalLimits)) units.add(new Option(unit));
  units.value = "GiB";
  amount.max = goalLimits[units.value];
  units.addEventListener("change", () => {
    amount.max = goalLimits[units.value];
  });
  unitLabel.append(units);
  const evidenceLabel = element("label", "Evidence");
  const evidence = element("select");
  for (const [mode, [name]] of Object.entries(modes)) evidence.add(new Option(name, mode));
  evidence.value = "exact";
  evidenceLabel.append(evidence);
  const start = element("button", "Build queue", "primary");
  start.type = "submit";
  controls.append(amountLabel, unitLabel, evidenceLabel, start);
  const help = element("p", modes.exact[1], "storageHelp");
  help.id = "storageEvidenceHelp";
  evidence.setAttribute("aria-describedby", help.id);
  evidence.addEventListener("change", () => {
    help.textContent = modes[evidence.value][1];
  });
  amount.addEventListener("input", () => amount.setCustomValidity(""));
  form.append(controls, help);
  form.addEventListener("submit", buildQueue);

  const feedback = element("p", "", "storageFeedback");
  feedback.setAttribute("role", "status");
  feedback.hidden = true;

  const results = element("section", undefined, "storageResults");
  results.hidden = true;
  const figures = element("dl", undefined, "storageFigures");
  const totals = ["Verified copy bytes", "Review-only bytes", "Remaining to goal"].map((label) => {
    const tile = element("div");
    const value = element("dd");
    tile.append(element("dt", label), value);
    figures.append(tile);
    return value;
  });
  const meter = element("progress");
  meter.setAttribute("aria-label", "Verified copy bytes toward the storage goal");
  const progressCopy = element("p", "", "storageProgress");
  const coverage = element("div");
  const coverageSummary = element("p", "", "storageProgress");
  const jump = button("Jump to goal threshold", jumpToGoal);
  coverage.hidden = true;
  coverage.append(coverageSummary, jump);
  const updated = element("p", "Choices updated. Rebuild the queue to update its ranking and totals.", "storageProgress");
  updated.hidden = true;
  const limits = element("p", "", "storageLimits");
  const leftOut = element("div");
  const queueTitle = element("h3", "Review queue");
  queueTitle.id = "storageQueueTitle";
  queueTitle.tabIndex = -1;
  const rows = element("ol", undefined, "storageRows");
  rows.setAttribute("aria-labelledby", queueTitle.id);
  const empty = element("p", "No candidates found with this evidence.");
  const pager = element("div", undefined, "storagePager");
  const pageLabel = element("p");
  pageLabel.setAttribute("role", "status");
  const previous = button("Previous", () => movePage(-1));
  const next = button("Next", () => movePage(1));
  pager.append(pageLabel, previous, next);
  results.append(figures, meter, progressCopy, coverage, limits, leftOut, updated, queueTitle, empty, rows, pager);
  modal.append(heading, form, feedback, results);
  document.body.append(modal);

  function status(message = "", error = false) {
    window.showMessage(feedback, message);
    feedback.hidden = !message;
    feedback.classList.toggle("storageError", error);
  }

  function lockForm() {
    for (const control of [amount, units, evidence, start]) control.disabled = building || openingRow;
    jump.disabled = building || openingRow;
    previous.disabled = openingRow || page === 0;
    next.disabled = openingRow || !report || (page + 1) * pageSize >= report.queue.length;
    for (const control of rows.querySelectorAll("button")) {
      control.disabled = openingRow || control.dataset.unavailable === "true";
    }
  }

  async function buildQueue(event) {
    event.preventDefault();
    if (building || openingRow) return;
    if (!/^[0-9]+$/.test(amount.value) || !Number.isSafeInteger(amount.valueAsNumber)) {
      amount.setCustomValidity("Enter a positive whole number.");
      amount.reportValidity();
      return;
    }
    const goal = amount.valueAsNumber + units.value;
    building = true;
    report = null;
    updated.hidden = true;
    results.hidden = true;
    start.textContent = "Building queue…";
    status("Checking clips on the active volume. Sampling may take longer.");
    lockForm();
    fullMatches.clear();
    try {
      report = await request("storage", { goal, evidence: evidence.value });
      // This queue compared these pairs in full. The IDs belong to the versions it read. A
      // pair that the page forgets later must not come back when its row opens again.
      for (const { kind, survivor, clip } of report.queue)
        if (kind === "exact" && survivor) fullMatches.add([survivor.id, clip.id]);
      page = 0;
      renderReport();
      status();
      start.textContent = "Rebuild queue";
    } catch (error) {
      status(error.message || "Unable to build the storage queue. Try again.", true);
      start.textContent = "Retry";
    } finally {
      building = false;
      lockForm();
    }
  }

  function renderReport() {
    results.hidden = false;
    volume.textContent = "Active volume · " + report.volume;
    [report.verified_bytes, report.review_bytes, report.remaining_bytes].forEach((value, index) => {
      totals[index].textContent = formatSize(value);
      totals[index].title = value.toLocaleString() + " bytes";
    });
    meter.max = report.goal_bytes;
    meter.value = Math.min(report.verified_bytes, report.goal_bytes);
    progressCopy.textContent =
      "Goal " + formatSize(report.goal_bytes) + " · Only verified copies count toward the goal. Actual disk savings may differ.";
    renderGoalCoverage();
    limits.hidden = report.available_rows <= report.files;
    limits.textContent = report.files + " of " + report.available_rows + " candidates shown";
    leftOut.replaceChildren(
      ...[
        [report.errors, "problem during the check", "problems during the check", openRows],
        [report.warnings, "warning", "warnings", openRows],
        [report.excluded, "clip left out", "clips left out", 0],
      ].filter(([list]) => list.total).map((group) => listNotes(...group)),
    );
    if (report.excluded_not_compared) leftOut.append(compareNote(report.excluded_not_compared));
    renderPage();
  }

  function renderGoalCoverage() {
    const goal = report.goal_coverage;
    coverage.hidden = !goal;
    if (goal) {
      const copies = goal.rows === 1 ? "exact copy totals" : goal.rows.toLocaleString() + " exact copies total";
      const margin = goal.excess_bytes ? formatSize(goal.excess_bytes) + " above the goal" : "meeting the goal exactly";
      coverageSummary.textContent = "The first " + copies + " " + formatSize(goal.verified_bytes) +
        " of potential savings, " + margin + ".";
    } else {
      $("storageGoalThreshold")?.remove();
    }
  }

  function jumpToGoal() {
    const goal = report?.goal_coverage;
    if (!goal) return;
    page = Math.floor((goal.rows - 1) / pageSize);
    renderPage();
    $("storageGoalThreshold")?.parentElement.focus();
  }

  // The queue does not read a clip that it leaves out. Name the command that does.
  function compareNote(count) {
    const [clips, them] =
      count === 1 ? ["1 clip left out was", "it"] : [count.toLocaleString() + " clips left out were", "them"];
    const note = element("p", clips + " not compared with other files.", "storageCompare");
    if (report.compare_command) {
      note.append(" This command looks for identical copies of " + them + ": ", element("code", report.compare_command));
    }
    return note;
  }

  // Say what the queue does not cover. A closed list still shows its total.
  function listNotes({ total, rows }, singular, plural, limit) {
    const notes = element("details", undefined, "storageNotes");
    notes.open = total <= limit;
    notes.append(element("summary", window.amount(total, singular, plural)));
    const list = element("ul");
    for (const row of rows) {
      const entry = element("li");
      if (typeof row === "string") window.showMessage(entry, row);
      else {
        // An error without a clip ended the check of all others.
        entry.append(element("strong", row.path ?? "Checks incomplete"), window.showMessage(element("span"), " · " + row.reason));
      }
      list.append(entry);
    }
    notes.append(list);
    if (total > rows.length) {
      const more = element("p", "Showing " + rows.length + " of " + total.toLocaleString() + ". This command lists all of them: ");
      more.append(element("code", report.command));
      notes.append(more);
    }
    return notes;
  }

  function movePage(delta) {
    page += delta;
    renderPage();
    queueTitle.focus();
  }

  function hasDuration(item) {
    return Number.isFinite(item.duration) && item.duration > 0;
  }

  function choiceText(item) {
    return choiceName(item.choice || "undecided");
  }

  function renderPage() {
    const count = report.queue.length;
    rows.replaceChildren();
    empty.hidden = count > 0;
    pager.hidden = count <= pageSize;
    const first = page * pageSize;
    const end = Math.min(first + pageSize, count);
    rows.start = first + 1;
    pageLabel.textContent = "Showing " + (first + 1) + "–" + end + " of " + count;
    for (const row of report.queue.slice(first, end)) {
      const entry = element("li", undefined, "storageRow");
      const top = element("div", undefined, "storageRowHeading");
      const label = element("h4", kinds[row.kind]);
      if (row.rank === report.goal_coverage?.rows) {
        const marker = element("span", " · Storage goal threshold");
        marker.id = "storageGoalThreshold";
        label.tabIndex = -1;
        label.append(marker);
      }
      const choices = new Map();
      const inspect = button(row.survivor ? "Compare clips" : "Inspect clip", () =>
        openRow(row, choices, inspect),
      );
      const unavailable = !hasDuration(row.clip) || (row.survivor && !hasDuration(row.survivor));
      inspect.dataset.unavailable = String(Boolean(unavailable));
      inspect.disabled = Boolean(unavailable);
      top.append(label, inspect);
      entry.append(top);
      for (const [item, role] of [
        [row.survivor, "A · Reference"],
        [row.clip, row.survivor ? "B · Candidate" : "Candidate"],
      ]) {
        if (!item) continue;
        const recording = element("div", undefined, "storageRecording");
        const choice = element("span", choiceText(item));
        choices.set(item, choice);
        const fileSize = element("span", formatSize(item.bytes));
        fileSize.title = item.bytes.toLocaleString() + " bytes";
        recording.append(element("span", role), element("strong", item.path), fileSize, choice);
        entry.append(recording);
      }
      const reasons = element("ul", undefined, "storageReasons");
      for (const reason of row.reasons) reasons.append(element("li", reason));
      entry.append(reasons);
      if (unavailable) {
        entry.append(element("p", "Playback needs a clip duration. Run a light scan. If the file records no duration, scan a remuxed copy.", "storageUnavailable"));
      }
      rows.append(entry);
    }
    lockForm();
  }

  async function refreshAfterInspection(activeReport, choices, inspect) {
    if (report !== activeReport) return;
    report.goal_coverage = null;
    renderGoalCoverage();
    updated.textContent = "Choices updated. Rebuild the queue to update its ranking and totals.";
    updated.hidden = false;
    const refreshed = await search();
    for (const [item, choice] of choices) {
      const { card } = await request("open", { id: item.id });
      if (report !== activeReport) return;
      for (const row of report.queue) {
        for (const side of [row.clip, row.survivor]) {
          if (side?.id === item.id) side.choice = card.choice;
        }
      }
      choice.textContent = choiceText(item);
    }
    if (report === activeReport && !refreshed) {
      status("Could not refresh every current choice. Rebuild the queue to try again.", true);
    }
    if (modal.open && inspect.isConnected && (document.activeElement === modal || document.activeElement === document.body)) {
      inspect.focus();
    }
  }

  async function openRow(row, choices, inspect) {
    if (openingRow) return;
    const activeReport = report;
    openingRow = true;
    lockForm();
    status("Opening " + (row.survivor ? "clips…" : "clip…"));
    try {
      let cards;
      if (row.survivor) {
        ({ cards } = await request("pair", { ids: [row.survivor.id, row.clip.id] }));
        if (row.kind === "version" && row.evidence.length) {
          cards[0].startAt = row.evidence[0].reference_at;
          cards[1].startAt = row.seek;
        }
      } else {
        const { card } = await request("open", { id: row.clip.id });
        cards = [{ ...card, startAt: row.seek }];
      }
      if (!modal.open) return;
      if (!cards.every(hasDuration)) {
        throw new Error("Playback needs a clip duration. Run a light scan. If the file records no duration, scan a remuxed copy.");
      }
      const refresh = () => refreshAfterInspection(activeReport, choices, inspect).catch((error) => status(error.message, true));
      video.pause();
      window.inspectPair(cards, request, refresh, report.volume);
      status();
    } catch (error) {
      status(error.message || "Unable to open the clips. Try again.", true);
    } finally {
      openingRow = false;
      lockForm();
      if (modal.open && !document.querySelector("dialog.pairReview[open]")) inspect.focus();
    }
  }

  window.showStorageReview = () => {
    if (modal.open) return;
    if (report?.goal_coverage) {
      report.goal_coverage = null;
      renderGoalCoverage();
      updated.textContent = "Rebuild the queue to refresh its ranking and totals.";
      updated.hidden = false;
    }
    video.pause();
    const name = $("volume").textContent;
    volume.textContent = name ? "Active volume · " + name : "Active volume";
    modal.showModal();
  };
  $("storageReview")?.addEventListener("click", window.showStorageReview);
})();
