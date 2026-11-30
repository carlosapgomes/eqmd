"""Provisioning of the technical laboratory identity (design D2)."""

from django.contrib.auth import get_user_model
from django.db import transaction

from apps.labresults.models import LaboratoryIntegration

TECHNICAL_USERNAME = "system-laboratory"
TECHNICAL_DISPLAY_NAME = "Sistema — Laboratório"
INTEGRATION_KEY = "hgproxy"

User = get_user_model()


class TechnicalIdentityConflict(ValueError):
    """The reserved identity exists without the integration link, or a linked
    identity gained interactive/privileged access."""


def _validate_linked_user(user) -> None:
    problems = []
    if user.is_active:
        problems.append("active")
    if user.has_usable_password():
        problems.append("usable password")
    if user.is_staff:
        problems.append("staff")
    if user.is_superuser:
        problems.append("superuser")
    if user.profession_type is not None:
        problems.append("profession")
    if user.groups.exists():
        problems.append("groups")
    if user.user_permissions.exists():
        problems.append("permissions")
    # Design D2: no team/specialty memberships either. Refuse without
    # removing or altering the existing membership row.
    if user.user_specialties.exists():
        problems.append("specialty memberships")
    if problems:
        raise TechnicalIdentityConflict(
            "Technical laboratory identity has forbidden access: " + ", ".join(problems)
        )


def get_laboratory_integration() -> LaboratoryIntegration | None:
    """Read-only lookup and validation of the technical identity, without writes."""
    integration = (
        LaboratoryIntegration.objects.select_related("technical_user")
        .filter(key=INTEGRATION_KEY)
        .first()
    )
    if integration is not None:
        _validate_linked_user(integration.technical_user)
        return integration
    if User.objects.filter(username=TECHNICAL_USERNAME).exists():
        raise TechnicalIdentityConflict(
            "Reserved technical username belongs to an unlinked account"
        )
    return None


@transaction.atomic
def ensure_laboratory_integration() -> LaboratoryIntegration:
    """Idempotently provision/validate the technical identity and its link.

    Never adopts, disables or alters an unrelated account that already owns
    the reserved username, and never silently strips privileges from a
    linked identity.
    """
    integration = (
        LaboratoryIntegration.objects.select_related("technical_user")
        .filter(key=INTEGRATION_KEY)
        .first()
    )
    if integration is not None:
        _validate_linked_user(integration.technical_user)
        return integration

    user = User.objects.filter(username=TECHNICAL_USERNAME).first()
    if user is not None:
        raise TechnicalIdentityConflict(
            "Reserved technical username belongs to an unlinked account"
        )

    # create_user is provided by the custom user manager; django-stubs
    # are disabled in Phase 0, so mypy cannot see it on the base manager.
    user = User.objects.create_user(  # type: ignore[attr-defined]
        username=TECHNICAL_USERNAME,
        email="",
        password=None,
        first_name=TECHNICAL_DISPLAY_NAME,
        last_name="",
        profession_type=None,
        is_active=False,
        is_staff=False,
        is_superuser=False,
        password_change_required=False,
    )
    user.set_unusable_password()
    user.save(update_fields=["password"])
    return LaboratoryIntegration.objects.create(
        key=INTEGRATION_KEY, technical_user=user
    )
