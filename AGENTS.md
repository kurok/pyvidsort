# Working on pyvidsort

## Delegate work on every task

- The lead agent always uses subagents for pyvidsort, including small edits,
  status checks, pull request monitoring and merges. This responsibility
  belongs to the lead. Subagents can complete their assignments directly.
- Match assignments to complexity. For a small change, delegate a focused
  check. For larger tasks, divide implementation, testing and review among
  agents with distinct responsibilities. Name one writer for each file.
  For cleanup and recovery, have an independent reviewer check failure
  paths and preservation of protected files. Use successive groups when
  the available slots are limited.
- Assign a subagent to watch active pull requests for new commits, checks,
  review requests, unresolved threads and conflicts. Report blockers and
  recheck changes before integration. The lead reconciles findings and
  verifies the combined result.
- When the user authorizes a merge, designate one agent to perform it.
  Check the current source and target commits, required reviews and tests.
  Respect dependencies and branch rules. Have a subagent verify the merged
  result on the target branch and follow stacked changes through to `main`.
  Delegation alone grants no permission to merge or to change media.

## Protect media and document changes

- Include documentation and architecture decision maintenance with every update.
  Follow [CONTRIBUTING.md](CONTRIBUTING.md#keep-changes-and-decisions-together)
  and [the decision index](docs/decisions/README.md). Record the effect on
  current decisions in the [applicability log](docs/decisions/applicability-log.md)
  even when no replacement ADR is needed. Add a
  [changelog](CHANGELOG.md) entry when a user can notice the change.
- Keep footage, private test manifests, catalog files, personal paths and
  extracted media outside the repository. Use synthetic inputs for automated tests.
- Keep analysis read-only with respect to source media. Scoring and similarity
  results are evidence for review and never authorize a file operation.
- Run [the checks for a pull request](CONTRIBUTING.md#before-opening-a-pull-request)
  and the relevant tests. Describe untested environments in the handoff.
