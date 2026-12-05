"""Transition classification for new record-number assignments (D1).

Business logic for choosing ``change_kind`` on new rows. Legacy rows keep
``legacy_unknown`` via the model/migration default; this module never
infers a cause for existing rows.
"""

from apps.patients.services.record_identity.normalization import (
    KIND_TEMPORARY,
    parse_record_number,
)

LEGACY_UNKNOWN = "legacy_unknown"
INITIAL = "initial"
TEMPORARY_REGULARIZATION = "temporary_regularization"
HOSPITAL_UPDATE = "hospital_update"
ERROR_CORRECTION = "error_correction"

CHANGE_KIND_CHOICES = (
    (LEGACY_UNKNOWN, "Desconhecida (legada)"),
    (INITIAL, "Inicial"),
    (TEMPORARY_REGULARIZATION, "Regularização de temporário"),
    (HOSPITAL_UPDATE, "Atualização hospitalar"),
    (ERROR_CORRECTION, "Correção de erro"),
)


def classify_new_assignment(previous_record_number: str | None) -> str:
    """Classify a new assignment from the previous current number.

    No previous number means an initial assignment. A previous temporary
    (``TMP-`` namespace) means a temporary regularization. Any other
    previous hospital/legacy number means a hospital update.
    """
    if not previous_record_number:
        return INITIAL
    if parse_record_number(previous_record_number).kind == KIND_TEMPORARY:
        return TEMPORARY_REGULARIZATION
    return HOSPITAL_UPDATE
