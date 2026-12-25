"use strict";

function pauseBatch(revision) {
  const pause = el("button", "outline", "Pause after current clip");
  pause.onclick = async () => {
    pause.disabled = true;
    try {
      await api("batch", { action: "pause", revision });
      pause.textContent = "Pause requested";
    } catch (e) {
      message("planNotice", e.message);
    }
  };
  return pause;
}
function batchButton() {
  const open = el("button", "outline", "Review batch and whole-clip rejects");
  open.onclick = () => browseBatch({ action: "list" });
  return open;
}
async function browseBatch(payload) {
  const version = ++planRequest;
  endAudition();
  const area = $("basketBody");
  area.replaceChildren();
  message(
    "planNotice",
    payload.action === "preview"
      ? "Verifying clips, holds and survivors…"
      : "Loading reviewed decisions…",
  );
  try {
    const data = await api("batch", payload);
    if (version !== planRequest || !$("basket").open) return;
    message("planNotice", "");
    const cancel = el("button", "outline", "Cancel batch");
    cancel.onclick = async () => {
      cancel.disabled = true;
      try {
        await api("batch", { action: "cancel" });
        await previewPlan("Batch canceled. No files moved.");
      } catch (e) {
        message("planNotice", e.message);
      }
    };
    if (payload.action === "list") {
      const boxes = [];
      area.append(
        el("h3", null, "Reviewed clips · " + data.volume),
        el(
          "p",
          "planCopy",
          data.rows.length
            ? "Choose up to 32 clips. Verification reads the selected originals, references and possible survivors."
            : "No rejected clips or cuts are waiting.",
        ),
      );
      const check = el("button", "primary", "Verify selected");
      check.disabled = true;
      for (const [action, title] of [
        ["Whole recording", "Rejected clips"],
        ["Segment edits", "Cuts inside clips"],
      ]) {
        const rows = data.rows.filter((row) => row.action === action);
        if (rows.length) area.append(el("h3", null, title));
        for (const row of rows) {
          const box = el("input"),
            label = el("label", "batchEntry");
          box.type = "checkbox";
          box.value = row.id;
          box.disabled = !!row.blocked;
          box.onchange = () => {
            const count = boxes.filter((b) => b.checked).length;
            check.disabled = count < 1 || count > 32;
            check.textContent = "Verify selected · " + count + " / 32";
          };
          boxes.push(box);
          label.append(
            box,
            showMessage(
              el("span"),
              row.path +
                " · " +
                bytes(row.bytes) +
                (row.blocked ? " · " + row.blocked : ""),
            ),
          );
          area.append(label);
        }
      }
      const paired = el("input");
      paired.type = "checkbox";
      if (data.rows.some((row) => !row.blocked && row.action === "Whole recording")) {
        const option = el("label", "batchEntry");
        option.append(
          paired,
          el(
            "span",
            null,
            "Also move the LRF files. Select only exact copies whose survivor has an identical LRF file.",
          ),
        );
        area.append(option);
      }
      check.onclick = () =>
        browseBatch({
          action: "preview",
          ids: boxes.filter((b) => b.checked).map((b) => b.value),
          with_lrf: paired.checked,
        });
      area.append(check, cancel);
      (boxes.find((b) => !b.disabled) || cancel).focus();
    } else {
      area.append(
        el("h3", null, "Quarantine · " + data.volume + " · " + amount(data.recordings.length, "clip")),
        el(
          "p",
          "planCopy",
          "Same-drive quarantine frees 0 bytes. " +
            bytes(data.free_bytes) +
            " free now · " +
            bytes(data.extra_bytes) +
            " estimated staging · " +
            bytes(data.projected_bytes) +
            " projected only after separate purge. Verify edited playback and keep a backup.",
        ),
      );
      const form = el("form", "batchApproval"),
        fields = new Map();
      const submit = el("button", "primary", "Quarantine selected");
      submit.type = "submit";
      submit.disabled = true;
      function requirePhrase(target, id, phrase) {
        const label = el("label", "batchPrompt"),
          input = el("input");
        input.autocomplete = "off";
        input.spellcheck = false;
        label.append("Type ", el("code", null, phrase), input);
        fields.set(id, { input, phrase });
        input.oninput = () => {
          submit.disabled = ![...fields.values()].every((x) => x.input.value === x.phrase);
        };
        target.append(label);
      }
      for (const row of data.recordings) {
        const card = el("div", "planCard");
        card.append(
          el("h3", null, row.path + " · " + bytes(row.original_bytes)),
          el("p", null, "Quarantine · " + row.archive),
        );
        if (row.reason) card.append(el("p", null, row.reason));
        if (row.output) {
          card.append(
            el("p", null, "Edited copy · " + row.output),
            el("p", null, "Remove · " + row.cuts.map(spanLabel).join(", ")),
            el("p", null, "Retain · " + row.retain.map(spanLabel).join(", ")),
          );
        }
        for (const path of row.references) card.append(el("p", null, "Reference · " + path));
        if (row.paired_lrf) {
          card.append(
            el("p", null, "Also quarantine · " + row.companion + " · " + bytes(row.paired_lrf.bytes)),
            el("p", null, "LRF destination · " + row.paired_lrf.archive),
            el("p", null, "Verified LRF survivor · " + row.paired_lrf.survivor),
            el(
              "p",
              "modeNote",
              "The master and LRF have separate recovery entries. Review the LRF again after master purge.",
            ),
          );
        } else if (row.companion) card.append(el("p", null, "LRF remains in place · " + row.companion));
        if (row.survivor) card.append(el("p", null, "Verified exact survivor · " + row.survivor));
        if (row.last_copy) {
          card.append(
            el(
              "p",
              "modeNote",
              "Possible last copy. It will leave the source folder. Restore remains available. Purge is blocked.",
            ),
          );
          if (row.unread_copies)
            card.append(
              showMessage(el("p", "modeNote"), "A copy does not count. " + row.unread_copies),
            );
          if (!data.preview_only) requirePhrase(card, row.id, "ISOLATE " + row.id.slice(0, 8));
        }
        form.append(card);
      }
      if (data.unmatched.length)
        form.append(
          el(
            "p",
            "modeNote",
            "These files look like parts of the clips, but their names do not match. They stay in place · " +
              data.unmatched.join(" · "),
          ),
        );
      if (data.preview_only) {
        form.append(el("p", "modeNote", "Preview only. No files moved. Start a workspace with --allow-cleanup to apply a reviewed plan."));
        area.append(form, cancel);
        area.scrollTop = 0;
        return;
      }
      form.append(
        el(
          "p",
          "planCopy",
          "Confirmation expires in five minutes. Pause takes effect between clips.",
        ),
      );
      requirePhrase(form, "job", "QUARANTINE " + data.revision.slice(0, 8));
      form.append(submit);
      form.onsubmit = (e) => {
        e.preventDefault();
        if (applying || submit.disabled) return;
        const unique = Object.fromEntries(
          [...fields.entries()].filter(([id]) => id !== "job").map(([k, v]) => [k, v.input.value]),
        );
        commitBatch({
          action: "apply",
          revision: data.revision,
          confirm: fields.get("job").input.value,
          unique,
        });
      };
      area.append(form, cancel);
      area.scrollTop = 0;
    }
  } catch (e) {
    message("planNotice", e.message);
    area.append(batchButton());
  }
}
async function commitBatch(payload) {
  applying = true;
  $("closePlan").disabled = $("refreshPlan").disabled = true;
  const pause = pauseBatch(payload.revision);
  $("basketBody").replaceChildren(pause);
  pause.focus();
  message("planNotice", "Rechecking the batch…");
  const timer = setInterval(async () => {
    try {
      const state = await api("progress");
      if (applying && state.busy) message("planNotice", state.busy + "…");
    } catch {}
  }, 650);
  let note;
  try {
    const result = await api("batch", payload);
    const moved =
      (result.paused ? "Paused. Review the remaining clips again. " : "") +
      result.entries.length +
      " quarantined. " +
      bytes(result.free_bytes) +
      " free.";
    note = joinMessages([
      moved,
      ...result.errors.map((x) => x.path + " · " + x.error),
    ]);
    undo = [];
    if (active) decision();
    message("notice", joinMessages([note, "Check recovery history. Rescan before using changed files."]));
  } catch (e) {
    note = joinMessages([e.message, "Check recovery history before retrying."]);
  } finally {
    clearInterval(timer);
    applying = false;
    $("closePlan").disabled = $("refreshPlan").disabled = false;
    await previewPlan(note);
  }
}
