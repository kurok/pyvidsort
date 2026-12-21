# 0001 · Keep inventory local and source access read-only

Status — Accepted

## Context

A nearly full USB drive may be removed during a scan. A second library,
persistent proxy collection or a database written to the camera card would
consume space and complicate recovery.

## Decision

Run a Python CLI with one sequential worker per catalog. Store a SQLite
database on the computer. Track root identity and file stat fingerprints
under relative paths. Keep incomplete scans distinguishable from an empty
drive. Use explicit profiles for expensive probes and check limits between
operations. Separate source analysis from the original copy command.

## Alternatives and consequences

A stateless scan would repeat probing. Per-folder metadata files would write
into the source tree. SQLite enables checkpointing and reuse but the local
catalog contains private paths. POSIX descriptor and locking APIs limit
platform support. Coarse timestamps and ambiguous remounts require rechecks.
CPU throttling is cooperative.

## Verification

[Inventory tests](../../test_inventory.py) cover unsupported catalog versions,
cache pruning, root moves, links, read-only inputs and interrupted scans.
