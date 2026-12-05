"""Shared patient record-number identity: parsing, SQL, and audit."""

from apps.patients.services.record_identity.invalidation import (
    correct_current_assignment,
    invalidate_assignment,
)
from apps.patients.services.record_identity.normalization import (
    ParsedRecordNumber,
    parse_record_number,
)
from apps.patients.services.record_identity.transitions import (
    classify_new_assignment,
)

__all__ = [
    "ParsedRecordNumber",
    "classify_new_assignment",
    "correct_current_assignment",
    "invalidate_assignment",
    "parse_record_number",
]
