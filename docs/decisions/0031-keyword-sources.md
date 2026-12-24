# 0031 · Derive keyword sources from local revision history

Status — Accepted

## Context

[#26](https://github.com/kurok/pyvidsort/issues/26) requires distinguishing
manual labels, approved metadata and machine proposals. The existing
history has one origin per change. A clip may acquire several terms
from different sources and keep them through later edits.

## Decision

Use the revisions in [0012](0012-creator-library.md) for an opt-in
`find --origins` lookup and a browser disclosure on one clip. Check the
browser revision before returning results. Use local data on disconnected
volumes. Track each normalized label's first introduction while present.
When a merge introduces a genuinely new term, its source is the manual
edit. A term that already existed keeps its earlier credit. Undo is
permitted against the immediately preceding version, so replay keeps
the previous attribution map as well as the current one.

Use only local edit origins for new labels. Preserve an approved model
source after proposal clearing under [0018](0018-local-proposals.md).
Treat missing evidence as unknown. Leave range origins and the portable
metadata schema from [0013](0013-batches-and-exchange.md) unchanged.

## Alternatives and consequences

A second table keyed by clip and keyword would add writes, migrations
and a second undo path. Replay takes time proportional to the requested
clips' history. The default search avoids that work. An import establishes
a local source and cannot attest to how a keyword was originally created
on another machine. No attribution grants permission to change footage.

## Verification

[Keyword attribution checks](../results/test-history.md#keyword-attribution) include
a duplicate Unicode spelling, independent imported terms, an approved
correction, merge, undo, proposal clearing, disconnected search, stale
revisions, browser display and unchanged media.
