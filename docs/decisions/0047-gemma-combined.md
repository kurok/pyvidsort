# 0047 · Recheck selected v3 pictures with the terrain prompt

Status — Accepted

## Context

In the [terrain comparison](../guide/local-tags.md#water-trail-and-landscape)
for [#30](https://github.com/kurok/pyvidsort/issues/30), replacing v3
with v4 changed the choice of 31B reviews and displaced useful words.
The three-subject limit meant that adding water could cost a vehicle
or building. The two prompts also disagreed about scenic framing.

## Decision

Offer `clip-combined-v5` for `gemma4-auto`. Keep v3 as the general
default. Use v3 for E4B and for any 31B review selected by the
[existing checks](0043-gemma-coverage.md). Only the final producer
can recheck its own pictures. Reuse the same JPEG and timestamp.
The [frame selection rules](../guide/local-tags.md#combined-terrain-review)
depend only on the v3 terms for that picture.

Keep all v3 suggestions except unconfirmed landscape moments. V4 can
add water and trail. V3 wins when both prompts supply the same
subject at the same time. A landscape needs both prompts at that
time. Exclude a moment when v3 supplies all three of bicycle,
cycling and point of view. In an initial 20-clip test, agreement
alone retained all seven incorrect landscape matches. Both prompts
can mistake scenery behind a rider for the subject of the shot.
Require all three cues in the same v3 picture so a bicycle alone
cannot exclude a wide view. No action, setting, person, vehicle or
other shot description from v4 can enter the result. No label
implies another.

Bind the policy, combined identifier, both prompt versions and both
installed model identities to the completion fingerprint. Keep the
earlier fingerprints intact. A combined proposal records its single
model and the prompt behind each moment. The full scorers validate
the source of each word and enforce three labels per category per
request. An agreed landscape counts against both limits. A combined
frame can have up to five subjects. The scorers check the reported
number of additional pictures against visible evidence. This is a
lower bound because some calls add nothing and the catalog can
already contain approved terms.

Keep up to two rendered prompts in each worker. Retain a pristine
grammar processor for the latest schema only. Use a fresh clone for
each request, or rebuild after use if no independent clone is available.
The worker never reuses generated text or image state. The existing
deadline, memory checks and isolated process boundary apply to both
passes. Finish verification and publication in the existing transaction
for each clip. A failed recheck leaves its old proposals available.

## Alternatives and consequences

Merging two complete policy runs can change the producer and add
unrelated v4 errors. Asking for more subjects in one request changes
v3 itself. A selective second pass costs inference time but preserves
the other v3 terms for the same inputs. The frame filter can miss
scenes without a cue. The agreement and cycling filters can remove
a valid vista, and either prompt can suggest an incorrect water or
trail match.
[Human review](0018-local-proposals.md) still controls indexing.

## Verification

Run the [combined checks](../development/testing.md#combined-gemma-checks)
and compare the [three policies](../guide/local-tags.md#combined-terrain-review)
on identical previews. Check producer, timestamps and complete offline
result sets separately from agreement with independent reviewers.
