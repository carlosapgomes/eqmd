# Design

## D1 — Informational imported references, not a numeric bypass

Recognize only non-current legacy references matching the Firebase push-key
shape `-[A-Za-z0-9_-]{19}` with an exact known import provenance reason:
`Firebase key (old registration number)` or
`Importação inicial - chave do sistema antigo`.
Use the existing explicit D2 external whitespace trim. Do not ignore current
values, arbitrary alphanumeric history, or lookalikes without provenance.
Keep raw values, legacy namespace reservation, collision detection and cache
checks unchanged. Add a separate informational count; unknown formats remain
findings. Aggregate output must not reveal names, keys or identifiers. Audit
transaction remains REPEATABLE READ READ ONLY, without external network calls.

## D2 — Explicit generated temporary correction

Extend only the active-superuser admin correction flow with destination
`temporary`. The server reuses generate_temporary_record_number; posted manual
TMP text is never authoritative. Existing hospital/DUP choices and direct
service callers remain compatible. Resolve destination mode in the service;
unknown or contradictory modes fail before writes. Do not infer temporary
intent from leading zeros or automatically select any patient.

Create the new current TMP assignment with error_correction, retain the old
number and original metadata, invalidate the old claim, update cache and write
LogEntry in the same transaction. Patient deletion state and existing clinical
events remain unchanged. Failure rolls back; repetition preserves the first
decision. Normal manual TMP entry remains forbidden. Keep CSRF and active
superuser checks on GET and POST.

## D3 — Bounded brownfield integration

Put provenance recognition in a small record_identity helper. Audit delegates
its classification only; its SQL identity expression stays unchanged. Add an
explicit destination-mode keyword while preserving the existing duplicate flag
for old callers, rather than introducing another behavioral boolean. Keep admin
changes as transport and template options only. No broad refactor or migration.

## D4 — Delivery and rollback

Verify synthetic PostgreSQL cases and actual dev browser confirmation before a
single final full suite. Existing deployment remains untouched. App rollback
removes these options/classification changes; no schema rollback is needed.
Any later production TMP corrections need separate owner decisions; they remain
normal S3 audited history, not a reversible data migration.
