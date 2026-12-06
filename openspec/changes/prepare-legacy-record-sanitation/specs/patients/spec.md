# Patients sanitation preparation

## ADDED Requirements

### Requirement: Informational historical integration reference inventory

The audit SHALL treat a non-current legacy reference as informational only when
its Firebase push-key shape and exact known import provenance both match. It
SHALL preserve raw values, reservations, collisions and cache checks. Unknown
formats and current integration-shaped values SHALL remain actionable. Output
SHALL retain aggregate privacy and the audit SHALL remain strictly read-only.

#### Scenario: Proven historical Firebase reference

- **GIVEN** a non-current Firebase-shaped value with a known import reason
- **WHEN** the audit runs
- **THEN** it is counted as informational integration inventory
- **AND** it does not create an unexpected-format finding or modify any row

#### Scenario: Unproven or current lookalike

- **GIVEN** missing provenance, an invalid key shape, or a current reference
- **WHEN** the audit runs
- **THEN** the legacy value remains an actionable unexpected-format finding

#### Scenario: Informational references do not hide other findings

- **GIVEN** informational references and a collision or cache inconsistency
- **WHEN** the audit runs
- **THEN** the independent findings still make it exit with status 1

### Requirement: Owner-only generated temporary correction destination

The active-superuser correction operation SHALL allow an explicitly selected,
server-generated TMP destination. It SHALL preserve CSRF, mandatory reason,
atomic invalidation/replacement/cache/audit and original clinical history.
Manual TMP input SHALL NOT become an ordinary hospital-number bypass.

#### Scenario: Replace a mistaken current number with a temporary

- **GIVEN** an active superuser and a current assignment
- **WHEN** temporary correction is confirmed with a nonblank reason
- **THEN** the server generates a fresh TMP assignment as current
- **AND** the old assignment is invalidated without rewriting its raw value
- **AND** cache, actor/reason and admin audit agree in one transaction

#### Scenario: Unauthorized or invalid correction

- **WHEN** staff, inactive or anonymous users attempt correction, CSRF is absent,
  the reason is blank, or the destination mode is unknown or contradictory
- **THEN** no assignment or cache change occurs

#### Scenario: Failure and repeated confirmation

- **WHEN** the audit write fails or an already applied decision is repeated
- **THEN** failure rolls back completely and repetition preserves the first
  decision without creating another current TMP assignment
