"use strict";

// Words, counts and sizes that all pages share. CONTRIBUTING.md has the list of words.

// A file name can hold line breaks and marks that reverse the text after them. Show their codes.
window.visibleText = (text) =>
  String(text ?? "").replace(
    /[\p{Cc}\p{Zl}\p{Zp}\p{Bidi_Control}\u200b\u2060\ufeff]/gu,
    (mark) => "\\u" + mark.charCodeAt(0).toString(16).padStart(4, "0"),
  );

// A message of the server can have a line for each command. The server ends such a line with this
// character. A line break in the text can come from a file name, so visibleText writes it out.
window.LINE_END = "\0";
window.messageLines = (text) => String(text ?? "").split(LINE_END).map(visibleText);
window.showMessage = (node, text) => {
  const shown = messageLines(text).join("\n");
  // A screen reader reads a status again after each change, so do not write the same text.
  if (node.textContent !== shown) node.textContent = shown;
  node.style.whiteSpace = "pre-line";
  return node;
};

// Nothing may follow a command on its line, because people copy the whole line. A message with
// one line can end with a command too.
window.joinMessages = (texts, between = " ") =>
  texts.join(texts.some((text) => /\0|\bpyvidsort /.test(text)) ? LINE_END : between);

// The units are those of the terminal and of the storage goal.
window.formatSize = (bytes) => {
  if (!Number.isFinite(bytes)) return "Unknown size";
  const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
  let value = bytes,
    unit = 0;
  // Four digits round 1023.9 KiB up to 1024. Show it as 1 MiB.
  while (Number(value.toPrecision(4)) >= 1024 && unit < units.length - 1) {
    value = Math.max(1, value / 1024);
    unit++;
  }
  return value.toLocaleString(undefined, { maximumSignificantDigits: 4 }) + " " + units[unit];
};

window.amount = (n, one, many = one + "s") => n.toLocaleString() + " " + (n === 1 ? one : many);

// The decision about a whole clip. A new word of the server stays visible.
window.choiceName = (choice) =>
  ({
    undecided: "Undecided",
    keep: "Keep",
    later: "Later",
    protected: "Protected",
    reject: "Reject",
    unknown: "Unknown",
  })[choice] ?? choice;

// A new choice does not take over the reason of the earlier one.
window.reasonNote = (result) =>
  result.cleared_reasons?.length
    ? " The reason of the earlier choice was removed. Undo brings it back."
    : "";
