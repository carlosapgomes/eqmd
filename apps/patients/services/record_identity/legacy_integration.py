"""Recognize proven historical integration references without changing identity."""

import re

from .normalization import trim_record_identity_whitespace

_FIREBASE_KEY = re.compile(r"-[A-Za-z0-9_-]{19}")
_IMPORT_REASONS = frozenset({
    "Firebase key (old registration number)",
    "Importação inicial - chave do sistema antigo",
})


def is_imported_firebase_reference(
    record_number: str, *, is_current: bool, change_reason: str
) -> bool:
    """Require historical state, push-key shape and exact import provenance."""
    return (
        not is_current
        and change_reason in _IMPORT_REASONS
        and _FIREBASE_KEY.fullmatch(
            trim_record_identity_whitespace(record_number)
        ) is not None
    )
