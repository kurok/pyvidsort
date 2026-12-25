"use strict";

// This view is only reachable in the separately enabled purge server.
async function initPurge() {
  const shell = document.querySelector(".workspace");
  shell.className = "purgeShell";
  const panel = el("main", "purgePanel");
  shell.replaceChildren(panel);
  for (const id of ["cleanup", "export", "shortcuts"]) $(id).hidden = true;
  document.title = data.volume + " · Permanent purge";
  const heading = el("div", "line");
  heading.append(icon("bin", 23), el("h1", null, "Permanent purge"));
  const steps = el("div", "eyebrow");
  const intro = el("p", "planCopy");
  const entries = el("div");
  const note = el("div", "modeNote");
  note.setAttribute("role", "status");
  note.hidden = true;
  panel.append(steps, heading, intro, note, entries);
  // A rounded size is easy to read. The title and a screen reader give the exact number.
  const size = (n, text = bytes(n)) => {
    const node = el("span", null, text);
    if (Number.isFinite(n)) {
      node.title = n.toLocaleString() + " bytes";
      node.append(el("span", "spoken", " (" + node.title + ")"));
    }
    return node;
  };
  const delta = (n) => size(n, (n < 0 ? "−" : n > 0 ? "+" : "") + bytes(Math.abs(n)));
  const line = (tag, cls, ...parts) => {
    const node = el(tag, cls);
    node.append(...parts.map((part) => (part instanceof Node ? part : visibleText(part))));
    return node;
  };
  const button = (text, action, cls = "outline") => {
    const b = el("button", cls, text);
    b.type = "button";
    b.onclick = action;
    return b;
  };
  const phase = (n, name, text) => {
    steps.textContent = data.volume + " / " + n + " · " + name;
    intro.textContent = text;
    entries.replaceChildren();
    note.hidden = true;
    shell.scrollTop = 0;
  };
  function warn(text) {
    showMessage(note, text);
    note.hidden = false;
  }
  async function request(action, body, wait) {
    entries.replaceChildren();
    warn(wait);
    try {
      const result = await api(action, body);
      note.hidden = true;
      return result;
    } catch (error) {
      warn(joinMessages([error.message, "Check history before retrying."]));
      entries.append(button("Reload history", showList));
      return null;
    }
  }
  async function showList() {
    phase(
      "01",
      "Select",
      "Only checked quarantine entries will be reviewed. Verify the survivors before deciding. Purging ends Undo permanently.",
    );
    const list = await request("purge", null, "Loading local history…");
    if (!list) return;
    const checks = [];
    const goal = el("input");
    goal.id = "purgeGoal";
    goal.type = "number";
    goal.min = "0";
    goal.max = String(Math.floor(Number.MAX_SAFE_INTEGER / 1048576));
    goal.placeholder = "Optional";
    const goalLabel = el("label", "muted", "Space to reclaim in MiB · reporting only");
    goalLabel.append(goal);
    if (list.entries.some((row) => row.eligible)) entries.append(goalLabel);
    const verify = button(
      "Verify survivors",
      async () => {
        if (!goal.reportValidity()) return;
        const ids = checks.filter((c) => c.checked).map((c) => c.value);
        const result = await request(
          "purge/preview",
          { ids, goal_bytes: Number(goal.value) * 1048576 },
          "Reading the selected files and checking survivor contents…",
        );
        if (result) showProof(result);
      },
      "verifySelection",
    );
    verify.disabled = true;
    const count = el("span", "muted", "0 selected");
    if (!list.entries.length) entries.append(el("p", "planCard", "Quarantine is empty on this volume."));
    for (const row of list.entries) {
      const card = el("label", "planCard purgeRow");
      const check = el("input");
      check.type = "checkbox";
      check.value = row.id;
      check.disabled = !row.eligible;
      check.onchange = () => {
        const n = checks.filter((c) => c.checked).length;
        count.textContent = n + " of 32 selected";
        verify.disabled = !n || n > 32;
      };
      checks.push(check);
      const text = el("div");
      const isEdit = row.state === "restored" || row.purge?.prior === "restored";
      text.append(el("b", null, isEdit && row.output ? row.output : row.path || "Unknown file"));
      const label = row.damaged
        ? showMessage(el("span"), row.damaged)
        : row.state === "purging"
          ? "Interrupted · verify before retrying"
          : row.state === "purged"
            ? [
                "Purged · measured change ",
                delta(row.purge.delta_bytes),
                " · survivor " + row.purge.survivor,
              ]
            : row.state === "missing"
              ? "Missing after an interrupted purge · survivor " + row.purge.survivor
              : row.waiting_for_master
                ? "LRF · separate review after master purge"
                : !row.eligible
                  ? "Unavailable for purge"
                  : isEdit
                    ? "Archived edit · original restored"
                    : "Quarantined original";
      text.append(line("div", "muted", ...[label].flat()), el("div", "mono muted", row.id));
      card.append(check, text);
      entries.append(card);
    }
    const bar = el("div", "line purgeActions");
    bar.append(count, el("span", "spacer"), button("Refresh", showList), verify);
    entries.append(bar);
  }
  function showProof(plan) {
    phase(
      "02",
      "Verify",
      "Check each file and what will remain. Only the listed quarantined media will be removed. Space gained may differ from the file sizes.",
    );
    const totals = el("div", "planMetrics");
    for (const [title, value] of [
      ["Selected", plan.items.length],
      ["Logical size", size(plan.logical_bytes)],
      ["Allocated", size(plan.allocated_bytes)],
    ]) {
      const cell = el("div");
      cell.append(el("span", "muted", title), line("strong", null, value));
      totals.append(cell);
    }
    entries.append(totals);
    if (plan.goal_bytes) {
      entries.append(
        line("p", "muted", "Space goal · ", size(plan.goal_bytes), " · selection stays fixed"),
      );
    }
    const acks = [];
    for (const row of plan.items) {
      const card = el("article", "planCard");
      card.append(
        el("h3", null, row.path),
        line("div", "removePath", "Remove · " + row.target + " · ", size(row.logical_bytes)),
        line(
          "div",
          "keepPath",
          "Verified " + row.kind + " · " + row.survivor + " · ",
          size(row.survivor_bytes),
        ),
      );
      if (row.exact_original)
        card.append(el("div", "keepPath", "Verified exact original · " + row.exact_original));
      for (const text of row.earlier_marks) card.append(el("p", "modeNote", "Check first. " + text));
      if (row.ack) {
        const loss = el("div", "modeNote");
        loss.append(
          el("b", null, "The retained edit is not a backup of the original."),
          el(
            "p",
            null,
            "Original quality, metadata and these ranges may be lost forever · " +
              row.cuts.map(spanLabel).join(" / "),
          ),
        );
        if (!plan.blocked.length) {
          const label = el("label", null, "Type " + row.ack + " to accept this loss");
          const input = el("input", "ackLoss");
          input.autocomplete = "off";
          input.spellcheck = false;
          input.dataset.expected = row.ack;
          label.append(input);
          loss.append(label);
          acks.push(input);
        }
        card.append(loss);
      }
      entries.append(card);
    }
    if (plan.blocked.length) {
      warn("Batch blocked. Nothing was removed. Resolve the conflict or select a different subset.");
      for (const b of plan.blocked) entries.append(blockedNote("planCard", b.path, b.error));
      entries.append(button("Back to selection", showList));
      return;
    }
    const form = el("form", "purgeConfirm");
    const phrase = el("code", null, plan.phrase);
    phrase.id = "purgePhrase";
    const prompt = el("label", null, "To permanently remove this selection, type ");
    const typed = el("input");
    typed.id = "purgeConfirmation";
    typed.autocomplete = "off";
    typed.spellcheck = false;
    prompt.append(phrase, typed);
    const cancel = button("Cancel", async () => {
      if (await request("purge/cancel", { ticket: plan.ticket }, "Cancelling…")) await showList();
    });
    const submit = el("button", "purgeSubmit", "Permanently purge " + plan.items.length);
    submit.disabled = true;
    const update = () =>
      (submit.disabled =
        typed.value !== plan.phrase || acks.some((a) => a.value !== a.dataset.expected));
    for (const input of [...acks, typed]) input.oninput = update;
    const bar = el("div", "line purgeActions");
    bar.append(cancel, el("span", "spacer"), submit);
    form.append(
      prompt,
      el("p", "muted", "This approval expires in five minutes. There is no Undo."),
      bar,
    );
    form.onsubmit = async (e) => {
      e.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      const result = await request(
        "purge/confirm",
        { ticket: plan.ticket, confirm: typed.value, acknowledgments: acks.map((a) => a.value) },
        "Rechecking survivors and processing approved files. Keep this drive connected…",
      );
      if (result) showResult(result, plan.goal_bytes);
    };
    entries.append(form);
  }
  function showResult(result, goal) {
    phase(
      "03",
      "Results",
      result.removed.length + " permanently removed · " + result.not_attempted + " not attempted",
    );
    if (result.errors.length)
      warn("Stopped · " + joinMessages(result.errors.map((e) => e.id + " · " + e.error)));
    const card = el("article", "planCard");
    card.append(
      line("h2", null, "Measured free space change · ", delta(result.delta_bytes)),
      line("p", null, "Before ", size(result.before_bytes), " · After ", size(result.after_bytes)),
      line("p", "muted", "Logical bytes removed · ", size(result.logical_bytes)),
    );
    if (goal) {
      card.append(
        line("p", null, "Remaining goal · ", size(result.remaining_bytes), " of ", size(goal)),
      );
    }
    for (const row of result.removed) card.append(el("p", "keepPath", "Survivor · " + row.survivor));
    entries.append(card, button("View history", showList));
  }
  await showList();
}
