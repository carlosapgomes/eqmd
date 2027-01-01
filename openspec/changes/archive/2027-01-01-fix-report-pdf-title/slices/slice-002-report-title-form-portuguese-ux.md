# Slice 002: Localize report title label and accessible help text to Portuguese

## Identity

- **Slice:** 002 — Localize report title label and accessible help text to
  Portuguese
- **Change:** `fix-report-pdf-title`
- **Task:** `../tasks.md` -> S2

## Objective

Present the optional report `title` field with Portuguese label `"Título"`,
visible Portuguese help text bound to `id="id_title_helptext"`, and without the
misleading `required-field` marker across create, update, and duplicate forms,
with zero database migrations.

## Read first

- `AGENTS.md`
- `PROJECT_CONTEXT.md`
- `openspec/changes/fix-report-pdf-title/design.md` — Decision 3
- `openspec/changes/fix-report-pdf-title/specs/reports/spec.md` — ADDED
  requirement `Report title form presentation in Portuguese`
- `apps/reports/forms.py` — `ReportUpdateForm`, `ReportCreateForm`,
  `ReportDuplicateForm`
- `apps/reports/templates/reports/report_create_form.html`
- `apps/reports/templates/reports/report_update_form.html`
- `apps/reports/templates/reports/report_duplicate_form.html`
- `apps/reports/tests/test_report_create_view.py` — `ReportCreateViewTests`
- `apps/reports/tests/test_report_edit_delete_views.py` —
  `ReportUpdateViewTests`
- `apps/reports/tests/test_report_duplicate_view.py` —
  `ReportDuplicateViewTests`

## Requirements

- **R1** `ReportCreateForm.__init__` (inherited by `ReportDuplicateForm`) and
  `ReportUpdateForm.__init__` in `apps/reports/forms.py` set
  `self.fields["title"].label = "Título"` and
  `self.fields["title"].help_text = "Título opcional exibido no documento PDF
e na linha do tempo"`, keep `self.fields["title"].required is False`, and do
  not modify `apps/reports/models.py` (zero pending migrations).
- **R2** `report_create_form.html`, `report_update_form.html`, and
  `report_duplicate_form.html` render
  `<label for="{{ form.title.id_for_label }}" class="form-label">` (without
  `required-field`) displaying `"Título"`, and render
  `<div id="{{ form.title.id_for_label }}_helptext" class="form-text">`
  containing `{{ form.title.help_text }}` when `form.title.help_text` is set,
  resolving Django's `aria-describedby="id_title_helptext"` on
  `<input id="id_title">`.
- **R3** Optional submission semantics remain intact: manual creation on
  `/reports/create/<patient_id>/` with `title=""` succeeds (HTTP 302) and saves
  `Report.title == ""`; template-based creation with `title=""` succeeds
  (HTTP 302) and defaults `Report.title` to `template.name`; update and
  duplicate flows preserve existing validation and persistence.

## Requirement -> Evidence Matrix

| Req | Primary evidence                        | Secondary evidence         |
| --- | --------------------------------------- | -------------------------- |
| R1  | Create/update/duplicate form/view tests | `makemigrations --check`   |
| R2  | GET HTML checks on all 3 report forms   | `rg` checks on 3 templates |
| R3  | POST blank manual & template fallback   | Existing suites green      |

## Expected blast radius

```yaml
expected_files:
  - apps/reports/forms.py
  - apps/reports/templates/reports/report_create_form.html
  - apps/reports/templates/reports/report_update_form.html
  - apps/reports/templates/reports/report_duplicate_form.html
  - apps/reports/tests/test_report_create_view.py
  - apps/reports/tests/test_report_edit_delete_views.py
  - apps/reports/tests/test_report_duplicate_view.py
out_of_scope:
  - apps/reports/models.py
  - apps/reports/migrations/
  - apps/reports/services/pdf_generator.py
  - apps/pdfgenerator/
  - apps/reports/views/report_views.py
```

Preserved behavior: `document_date`, `template`, and `content` labels,
validation, and widgets; `ReportCreateForm.clean()` fallback to `template.name`;
`ReportDuplicateForm` exclusion of `template`; 24-hour edit/delete permissions;
`Event.description` behavior; no migrations created.

## Failing-before plan

- **Surface:** TDD (`./scripts/test.sh`)
- **Target:** new failing tests in `ReportCreateViewTests`,
  `ReportUpdateViewTests`, and `ReportDuplicateViewTests`
- **Expected failure:** GET responses render `"Title"` instead of `"Título"`,
  include `required-field` on the `for="id_title"` `<label>`, and omit
  `id="id_title_helptext"` with the Portuguese help text.

## Implementation constraints

- Configure `title` label and help text in `forms.py` `__init__` (matching the
  existing `content` pattern), not on `Report` model fields.
- Keep `required-field` intact on `document_date` and `content` labels.
- Global engineering and quality policies follow `AGENTS.md`.

## Structural checks

- Run:

  ```bash
  rg -n 'for="\{\{ form\.title\.id_for_label \}\}".*required-field' \
    apps/reports/templates/reports/
  ```

  Pass: 0 matches. Fail: any match.

- Run:

  ```bash
  rg -n 'id="\{\{ form\.title\.id_for_label \}\}_helptext"' \
    apps/reports/templates/reports/
  ```

  Pass: exactly 3 matches (`report_create_form.html`, `report_update_form.html`,
  `report_duplicate_form.html`). Fail: any other count.

- Run:

  ```bash
  docker exec eqmd_dev python manage.py makemigrations --check --dry-run
  ```

  Pass: exit 0. Fail: non-zero.

## Validation

- **Focused:**

  ```bash
  ./scripts/test.sh \
    apps.reports.tests.test_report_create_view \
    apps.reports.tests.test_report_edit_delete_views \
    apps.reports.tests.test_report_duplicate_view
  ```

- **Project gates:** per `AGENTS.md`.
- **Runtime / UI verification:** covered by Django `TestCase` client GET/POST
  HTML assertions against all three rendered templates.

## Acceptance criteria

- [ ] R1 passes with tests verifying `form.fields["title"].label == "Título"`,
      Portuguese `help_text`, `required is False`, and
      `makemigrations --check --dry-run` exiting 0.
- [ ] R2 passes with GET HTML assertions on create, update, and duplicate routes
      plus structural `rg` checks confirming 0 `required-field` occurrences on
      `title` and 3 matching `id="id_title_helptext"` elements.
- [ ] R3 passes with POST tests confirming blank manual title saves `""` and
      blank template title falls back to `template.name`, with no regression in
      existing form and view tests.
- [ ] Focused tests and `AGENTS.md` gates are green.
- [ ] Worker finishes strictly with `READY_FOR_REVIEW` (with collected evidence)
      or `BLOCKED_NEEDS_DECISION`, without updating `tasks.md` or committing.

## Escalation conditions

Stop and return `BLOCKED_NEEDS_DECISION` if a test or template relies on
`"Title"` or `required-field` for `title`, if changing model `verbose_name`
(and adding a migration) appears required, or if scope expands beyond
`expected_files`.
