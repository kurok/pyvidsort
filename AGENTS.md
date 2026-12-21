# Working on pyvidsort

- Include documentation and architecture decision maintenance with every update.
  Follow CONTRIBUTING.md and docs/decisions/README.md. Record the effect on
  current decisions even when no replacement ADR is needed.
- Keep footage, private test manifests, catalog files, personal paths and
  extracted media outside the repository. Use synthetic inputs for automated tests.
- Keep analysis read-only with respect to source media. Scoring and similarity
  results are evidence for review and never authorize a file operation.
- Run the relevant tests and describe untested environments in the handoff.
