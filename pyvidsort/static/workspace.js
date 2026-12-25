"use strict";

const $ = (id) => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem("token");
if (location.hash) {
  sessionStorage.setItem("token", token);
  history.replaceState(null, "", location.pathname);
}

const numbers = new Intl.NumberFormat();
const sizes = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const units = ["B", "KB", "MB", "GB", "TB", "PB"];
const states = {
  new: "Online · new",
  online: "Online",
  offline: "Offline",
  incomplete: "Incomplete",
};
const progressLabels = { scan: "Scanning for clips…", rank: "Analyzing segments…" };
let current;
let loading = false;
let failed = false;
let requested = "";
let poll;

function size(bytes) {
  let unit = 0;
  while (bytes >= 1000 && unit < units.length - 1) {
    bytes /= 1000;
    unit += 1;
  }
  return `${sizes.format(bytes)} ${units[unit]}`;
}

function setText(id, text) {
  const node = $(id);
  if (node.textContent !== text) node.textContent = text;
}

function message(id, text) {
  setText(id, text || "");
  $(id).hidden = !text;
}

function enableLink(id, enabled) {
  const link = $(id);
  link.setAttribute("aria-disabled", String(!enabled));
  link.tabIndex = enabled ? 0 : -1;
  if (enabled) link.href = link.dataset.href;
  else link.removeAttribute("href");
}

function nextStep(data) {
  if (data.state === "offline") {
    return ["Reconnect your drive", "The saved inventory is available in Library."];
  }
  if (data.state === "incomplete") {
    return ["Complete the drive inventory", "Check the drive connection and repeat the scan. The saved inventory is available in Library."];
  }
  if (data.ranked) {
    if (!data.segments) return ["No ranked segments", "Browse the library or review exact copies instead."];
    const segments = numbers.format(data.segments);
    return ["Review ranked segments", `${segments} ${data.segments === 1 ? "segment is" : "segments are"} ready for review.`];
  }
  if (data.files && data.rank_needs) {
    return ["Browse the library or review storage", data.rank_needs];
  }
  if (data.files) {
    return ["Analyze segments", "Prepare a segment review using the cataloged footage."];
  }
  return ["Build your inventory", "Scan this drive and its subfolders to add clips to the library."];
}

function render() {
  $("retry").disabled = loading || Boolean(current?.busy && !failed);
  if (!current) return;

  const data = current;
  const online = data.state === "online" || data.state === "new";
  const idle = !data.busy && !loading;
  const editable = online && idle && !failed;
  const scannable = (online || data.state === "incomplete") && data.can_scan;
  const hasCapacity = data.free !== null && data.total > 0;
  const [title, hint] = nextStep(data);
  setText("volume", data.volume);
  $("driveState").dataset.state = failed ? "loading" : data.state;
  setText("driveState", failed ? "Status unavailable" : states[data.state]);
  message("driveHint", online ? "" : "Showing the last saved catalog for this drive.");
  setText("free", hasCapacity ? `${size(data.free)} free` : "—");
  $("usage").hidden = !hasCapacity;
  if (hasCapacity) {
    const used = Math.max(0, data.total - data.free);
    $("usage").value = (used / data.total) * 100;
    setText("total", `${size(used)} used of ${size(data.total)}`);
  } else {
    setText("total", "Space information unavailable");
  }
  setText("footage", size(data.bytes));
  setText("files", `${numbers.format(data.files)} ${data.files === 1 ? "clip" : "clips"}`);
  for (const id of ["keep", "reject", "undecided", "held", "later", "rejected", "cuts", "quarantined"]) {
    setText(id, data[id] === null ? "Unknown" : numbers.format(data[id]));
  }

  message("damaged", data.damaged);

  setText("nextTitle", title);
  message("nextHint", hint);
  $("scanForm").hidden = !scannable;
  $("scan").disabled = !idle || !scannable || failed;
  $("scan").classList.toggle("primary", !data.files && !data.ranked);
  setText("scan", data.files ? "Rescan drive" : "Scan drive");
  $("scanProfile").disabled = $("scan").disabled;
  $("rank").hidden = !online || !data.files || (data.ranked && !data.error);
  setText("rank", data.ranked ? "Retry analysis" : "Analyze segments");
  $("rank").disabled = !editable || Boolean(data.rank_needs);
  $("library").classList.toggle("primary", Boolean(data.files && data.rank_needs && !data.ranked));
  $("review").hidden = !online || !data.ranked || !data.segments;
  enableLink("review", editable && data.ranked && data.segments > 0);
  $("scanHelp").hidden = data.state === "offline" || data.can_scan;

  setText("libraryHint", data.archive && online
    ? "Browse and tag footage, and copy reviewed keepers to the archive."
    : "Browse clips, sort footage, and organize it with tags.");
  $("archiveHelp").hidden = !online || data.archive;
  $("cleanupHelp").hidden = !online || data.allow_cleanup;
  setText("cleanupLabel", data.allow_cleanup ? "Open cleanup" : "Preview cleanup");
  enableLink("library", idle && data.state !== "new");
  enableLink("storage", editable && data.files > 0);
  enableLink("cleanup", editable && (data.files > 0 || data.quarantined > 0 || data.cuts !== 0));

  const activity = data.busy || (loading && requested);
  $("progress").hidden = !activity;
  const status = activity ? progressLabels[activity] : data.message;
  message("message", status);
  $("activity").hidden = !activity && !status;
}

async function refresh(body) {
  if (loading) return;
  clearTimeout(poll);
  loading = true;
  if (body) requested = body.action;
  render();

  try {
    const response = await fetch("/api/workspace", {
      method: body ? "POST" : "GET",
      headers: { "X-Review-Token": token || "", "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
    const result = await response.json();
    if (!response.ok && !result.state) {
      throw Error(result.error || "Could not open the workspace session.");
    }
    current = result;
    failed = false;
    message("error", result.error);
    if (result.busy) {
      poll = setTimeout(refresh, 1200);
    } else {
      const openReview = requested === "rank" && result.ranked && result.segments && result.state === "online";
      requested = "";
      if (openReview) location.assign("/review");
    }
  } catch (error) {
    failed = true;
    message("error", error.message || "Could not refresh workspace status.");
    setText("driveState", "Status unavailable");
    if (!current) setText("nextTitle", "Could not load the workspace");
    if (requested || current?.busy) {
      poll = setTimeout(refresh, 2500);
    }
  } finally {
    loading = false;
    render();
  }
}

$("scanForm").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!$("scan").disabled) refresh({ action: "scan", profile: $("scanProfile").value });
});
$("rank").addEventListener("click", () => refresh({ action: "rank" }));
$("retry").addEventListener("click", () => refresh());
window.addEventListener("pageshow", (event) => {
  if (event.persisted) refresh();
});

refresh();
