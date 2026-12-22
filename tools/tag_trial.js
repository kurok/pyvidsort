// Injected by the local trial only. Keep the library's real preview, apply and undo actions.
(mode) => {
  // Playwright dismisses native prompts. Use a page dialog in the guided trial.
  if (mode === "Assisted") {
    // Model suggestions use ASCII keywords. Fold sharp S as well as ordinary case.
    const keywordKey = (value) => value.normalize("NFKC").toLowerCase().replaceAll("ß", "ss").trim();
    promptLabel = (word) => new Promise((resolve) => {
      const dialog = node("dialog", "");
      dialog.setAttribute("aria-labelledby", "trialRenameTitle");
      const title = node("h2", "Rename suggestion");
      title.id = "trialRenameTitle";

      const form = node("form", "");
      form.method = "dialog";
      form.noValidate = true;
      const label = node("label", "Keyword to add instead");
      const input = node("input", "");
      input.value = word;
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
        if (replacement && replacement !== keywordKey(word)) return;
        event.preventDefault();
        error.textContent = replacement
          ? "Use Accept to keep the suggested keyword."
          : "Enter a replacement keyword.";
        input.setAttribute("aria-invalid", "true");
        input.focus();
      };
      label.append(input);

      const actions = node("div", "");
      actions.className = "line";
      const cancel = node("button", "Cancel");
      cancel.type = "button";
      cancel.onclick = () => dialog.close();
      const rename = node("button", "Preview rename");
      rename.type = "submit";
      rename.value = "rename";
      rename.className = "primary";
      actions.append(cancel, rename);
      form.append(label, error, actions);
      dialog.append(title, form);
      dialog.addEventListener("close", () => {
        dialog.remove();
        resolve(dialog.returnValue === "rename" ? input.value.trim() : null);
      }, { once: true });
      document.body.append(dialog);
      dialog.showModal();
    });
  }
  const hide = (element) => {
    const wrapper = node("div", "");
    wrapper.hidden = true;
    element.before(wrapper);
    wrapper.append(element);
  };
  for (const id of ["pair", "handoff", "referenceControls", "technical", "groupHint"])
    hide($(id));
  hide(document.querySelector("aside footer"));
  for (const child of Array.from($("searchForm").children)) hide(child);
  for (const child of Array.from($("editor").children)) {
    if (!child.contains($("keywords")) && child.id !== "preview") hide(child);
  }
  hide($("rating").parentElement);
  $("keywords").closest(".grid").classList.remove("grid");
  $("keywords").placeholder = "Separate keywords with commas";
  $("suggestions").querySelector("p").textContent =
    "Check the sampled moment on this copy. Apply each decision before confirming the clip.";
  // This trial counts whole-clip words. Suppress the library's range shortcuts.
  document.addEventListener("keydown", (e) => {
    if (["i", "o"].includes(e.key.toLowerCase())) e.stopImmediatePropagation();
  }, true);
  const heading = node("h1", mode === "Reference" ? "Reference keywords" : mode + " tagging");
  const help = node("p",
    "Watch each clip. " +
    (mode === "Assisted" ? "Accept, rename or dismiss every suggestion. " : "") +
    "Add any keywords you need, then preview and apply. Confirm each clip, even if it needs no tags."
  );
  const done = node("button", "Confirm this clip");
  done.type = "button";
  done.className = "primary";
  done.id = "reviewed";
  const count = node("strong", "");
  const bar = node("div", "");
  bar.className = "line";
  bar.append(count, node("span", ""), done);
  bar.children[1].className = "spacer";
  const retry = node("button", "Retry refresh");
  retry.type = "button";
  retry.hidden = true;
  bar.insertBefore(retry, done);
  $("searchForm").append(heading, help, bar);
  const checked = new Map();
  const current = (item) => checked.get(item.id) === item.revision;
  const refresh = () => {
    const left = items.filter((i) => !current(i)).length;
    count.textContent = (items.length - left) + " of " + items.length + " reviewed";
    done.textContent = left === 1 && !current(active) ? "Finish this pass" : "Confirm this clip";
    for (const [i, card] of document.querySelectorAll(".clip").entries()) {
      card.querySelector("input").hidden = true;
      const label = card.querySelector("small");
      const marker = label.querySelector(".reviewed");
      if (!current(items[i])) marker?.remove();
      else if (!marker) {
        const prefix = node("span", "Reviewed · ");
        prefix.className = "reviewed";
        label.prepend(prefix);
      }
    }
  };
  new MutationObserver(refresh).observe($("clips"), { childList: true });
  refresh();
  for (const id of ["clips", "proposals", "undo"]) {
    $(id).addEventListener("click", (e) => {
      if ($("keywords").value.trim()) {
        e.stopImmediatePropagation();
        notice("Apply your keywords first, or clear the input.");
      }
    }, true);
  }
  // Undoing a dismissal restores a pending proposal without changing the tag
  // revision. Recheck the whole trial, including clips no longer on screen.
  const reopened = async () => {
    if (mode !== "Assisted") return;
    const result = await request("find", { pending: true });
    const pending = new Set(result.items.map((item) => item.id));
    if (items.filter((item) => pending.has(item.id)).length !== result.pending_clips)
      throw new Error("Incomplete trial roster");
    const restored = items.find((item) => checked.has(item.id) && pending.has(item.id));
    for (const id of pending) checked.delete(id);
    return restored;
  };
  const show = async (item) => {
    if (!await choose(item)) throw new Error("Could not open the trial clip");
    $("detail").scrollTop = 0;
  };
  const verifyEdit = async (id) => {
    if (id === "undo") {
      const restored = await reopened();
      if (restored) await show(restored);
    }
  };
  const needsRefresh = (message = "") => {
    const needed = !!message;
    for (const id of ["clips", "detail", "undo"]) $(id).inert = needed;
    retry.hidden = !needed;
    done.disabled = needed;
    if (needed) notice(message);
  };
  for (const id of ["apply", "undo"]) {
    const edit = $(id).onclick;
    $(id).onclick = async () => {
      if (done.disabled) return;
      done.disabled = true;
      let uncertain = true;
      try {
        const updated = await edit();
        // The library returns a refresh result only after it receives the write response.
        uncertain = updated === undefined;
        if (!updated) throw new Error("Trial refresh failed");
        await verifyEdit(id);
        done.disabled = false;
      } catch {
        if (uncertain) {
          ticket = undefined;
          lastBatch = undefined;
          $("undo").disabled = true;
        }
        const retryMessage = uncertain
          ? "The edit outcome is unknown. Select Retry refresh, then inspect the clip."
          : "Could not refresh the saved changes. Select Retry refresh to continue.";
        needsRefresh(retryMessage);
        retry.onclick = async () => {
          retry.disabled = true;
          try {
            if (!await search()) throw new Error("Trial refresh failed");
            await verifyEdit(id);
            needsRefresh();
            notice(uncertain ? "The edit outcome is unknown. Inspect the refreshed clip before confirming." : "");
            done.focus();
          } catch {
            needsRefresh(retryMessage);
          } finally {
            retry.disabled = false;
            if (!retry.hidden) retry.focus();
          }
        };
        retry.focus();
      }
    };
  }
  done.onclick = async () => {
    if (!active?.editable || video.readyState < 2 || video.error)
      return notice("Wait for a playable frame before confirming.");
    if ($("keywords").value.trim())
      return notice("Preview and apply the typed keywords before confirming.");
    if (!$("suggestions").hidden)
      return notice("Review every pending suggestion on this clip.");
    if ($("start").value || $("end").value)
      return notice("This trial accepts only whole-clip keywords.");
    if (mode === "Reference" && !items.some((item) => item.data.keywords.length) &&
        items.every((item) => current(item) || item.id === active.id))
      return notice("The reference set needs at least one keyword to test search.");
    video.pause();
    const submitted = active;
    checked.set(submitted.id, submitted.revision);
    done.disabled = true;
    try {
      const next = items.find((i) => !current(i)) || (await reopened());
      if (next) return await show(next);
      window.tagTrial = Object.fromEntries(checked);
      document.querySelector("main").hidden = true;
    } catch {
      checked.delete(submitted.id);
      refresh();
      notice("Could not verify pending suggestions. Confirm " + submitted.path + " again to retry.");
    } finally {
      done.disabled = !!window.tagTrial;
    }
  };
}
