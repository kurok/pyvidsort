# 0071 · Count tag errors that survive review

Status — Accepted

## Context

[Issue #30](https://github.com/kurok/pyvidsort/issues/30) asks how many
wrong and missed tags remain after assistance. An unchanged error count
can hide a correction offset by a new mistake. A reviewer can also
dismiss a suggestion and enter the same keyword independently.

## Decision

After [validating the trial](0030-tag-trials.md), compare the reference,
the original proposed terms and the final assisted whole-clip export.
Use the same normalized keyword and clip identity throughout. Count
which correct suggestions remain, which missed terms were recovered
and which wrong proposals disappeared. Count unexpected terms new to
the export separately. Publish only [aggregate counts](../results/tagging.md#check-which-tag-errors-remain).

Leave decision totals intact. Saved ranges still count for [retrieval](0064-measuring-trial-passes.md).
They cannot repair a whole-clip omission. A manual baseline, an
inference-only report or a scripted check cannot supply this comparison.

## Alternatives and consequences

Inferring corrections from the rename count would miss new keywords
entered by hand. Counting each action could give several edits credit
for the same final word. Comparing sets avoids both problems. The
result depends on the organizer's vocabulary and cannot establish
editorial usefulness or a time saving. No new inference, scan or
stored catalog data is required.

## Verification

Use the [tag workflow tests](../../tests/test_tag_workflow.py) with
in-memory proposals and exports. Check exchanged mistakes, normalized
terms and saved ranges. Keep [creator observations](0054-unverified-closure.md)
separate from these fixtures.
