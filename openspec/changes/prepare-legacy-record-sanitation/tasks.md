# Tasks

## 1. Audited sanitation preparation

- [x] 1.1 Implement and verify the single vertical slice: provenance-limited
  informational Firebase audit plus explicit generated TMP admin correction.
  Contract: [slice](slices/slice-001-preparation.md).

## Verification

Focused suite70 and full suite4542 passed (60 skipped). Final dedicated tests24
and real dev browser29 checks passed with certified fixture cleanup. Ruff,
scoped mypy, migration checks, Markdown, strict OpenSpec and diff checks passed.
Evidence: /tmp/eqmd-legacy-sanitation-prep.6npepz. Implementation is ready for
review; no independent review or production deployment is claimed here.

## Operational gates

Production deployment, clinical decisions/corrections, patient deletion and S4
remain outside this change execution. No commits by the agent.
