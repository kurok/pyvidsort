// Injected by the local trial only. Keep the library's real preview, apply and undo actions.
(mode) => {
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
    await choose(item);
    $("detail").scrollTop = 0;
  };
  for (const id of ["apply", "undo"]) {
    const edit = $(id).onclick;
    $(id).onclick = async () => {
      if (done.disabled) return;
      done.disabled = true;
      try {
        await edit();
        if (id === "undo") {
          const restored = await reopened();
          if (restored) await show(restored);
        }
      } catch {
        notice("Could not verify the edit. Review the clips again before finishing.");
      } finally {
        done.disabled = false;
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
