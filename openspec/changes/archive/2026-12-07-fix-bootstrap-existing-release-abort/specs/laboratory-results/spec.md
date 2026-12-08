# Laboratory results delta: initial import of a new context over an existing card

## MODIFIED Requirements

### Requirement: Corrections update the original card

The system SHALL apply newer revisions and additional items to the existing
release card, retaining its identifier, original release instant and creation
time, regardless of whether the item arrives through incremental catch-up or
through the initial import of a new admission/record context. A real
post-creation change SHALL display “Atualizado em…”; identical redelivery
SHALL NOT create a new card or refresh this indicator.

#### Scenario: Corrected value

- **GIVEN** a card contains an imported value at revision 1
- **WHEN** revision 2 changes that value
- **THEN** the same card displays revision 2 and an update timestamp
- **AND** its original release instant and creation time are unchanged
- **AND** no second timeline event is created for the correction

#### Scenario: Additional item in an existing release

- **WHEN** a newly published item belongs to an already imported release
- **THEN** the same card gains the item and indicates an actual update

#### Scenario: Additional item arrives through a new context's initial import

- **GIVEN** a card was imported under a previous admission/record context
- **WHEN** a new context's initial import re-delivers the same release with an
  additional item
- **THEN** the same card gains the item and indicates an actual update
- **AND** no second card or release is created for the same release instant

#### Scenario: Initial group contains several items

- **WHEN** a group is first created with several items in the same import unit
- **THEN** it is not labeled as corrected merely because several items were saved

#### Scenario: Replay is not another clinical update

- **WHEN** the same result revision and payload are received again
- **THEN** the displayed values, event count and update timestamp remain unchanged
