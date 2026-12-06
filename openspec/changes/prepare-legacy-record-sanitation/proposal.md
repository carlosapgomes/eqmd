# Prepare legacy record sanitation

## Why

The deployed S1–S3 tools identify retained integration references as unexpected
hospital formats, and cannot yet replace a mistaken current assignment with a
server-generated temporary number. The owner approved both preparation changes
before separately reviewed production sanitation and S4.

## What Changes

- Count proven historical Firebase references as informational audit inventory.
- Add an explicit owner-only audited current correction to generated TMP.
- Preserve existing identifiers, reservations, events, authorization and rollback.

## Scope and non-goals

One vertical slice delivers both preparation adjustments. No data migration,
clinical correction, patient deletion/merge, production access, S4 constraint,
collector activation, dependency installation or commit is authorized.

## Capabilities

Modified capability: patients. Existing S1–S3 implementation is the prerequisite;
S4 remains blocked until the owner separately approves sanitation and audit.
