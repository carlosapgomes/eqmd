"""Cohesive admin handlers for audited record-number invalidation (D5).

Confirmation views for the two explicit operations. Authorization is
enforced server-side (active superuser) in addition to the admin site;
CSRF comes from Django middleware. All mutations go through
``services.record_identity.invalidation``.
"""

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from .models import PatientRecordNumber
from .services.record_identity.invalidation import (
    correct_current_assignment,
    invalidate_assignment,
)


def _require_active_superuser(request: object) -> None:
    user = getattr(request, "user", None)
    if not (
        getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
        and getattr(user, "is_superuser", False)
    ):
        raise PermissionDenied("Apenas superusuário ativo pode corrigir atribuições.")


def _scoped_changelist_url(record: PatientRecordNumber) -> str:
    """Accessible changelist scoped to the operated assignment's patient.

    The operated assignment is now invalidated, so its own change page
    returns 403; the scoped changelist stays reachable for soft-deleted
    owners as well and never falls back to an unfiltered listing.
    """
    changelist = reverse("admin:patients_patientrecordnumber_changelist")
    return f"{changelist}?patient__id__exact={record.patient_id}"


def _reason_from(request: object) -> str:
    return (request.POST.get("invalidation_reason") or "")  # type: ignore[attr-defined]


def _context(request: object, record: PatientRecordNumber, **extra: object) -> dict:
    context = {
        **admin.site.each_context(request),  # type: ignore[arg-type]
        "record": record,
        "opts": record._meta,
        "title": "Confirmar operação de prontuário",
    }
    context.update(extra)
    return context


def invalidate_view(request: HttpRequest, object_id: str) -> HttpResponse:
    """Confirm historical invalidation (no replacement)."""
    _require_active_superuser(request)
    record = get_object_or_404(PatientRecordNumber, pk=object_id)
    if request.method == "POST":  # type: ignore[attr-defined]
        reason = _reason_from(request)
        try:
            invalidate_assignment(record, actor=request.user, reason=reason)  # type: ignore[attr-defined]
        except ValidationError as exc:
            return render(
                request,  # type: ignore[arg-type]
                "admin/patients/patientrecordnumber/confirm_invalidate.html",
                _context(request, record, error=" ".join(exc.messages)),
                status=400,
            )
        messages.success(request, "Atribuição invalidada com auditoria.")  # type: ignore[attr-defined]
        return HttpResponseRedirect(_scoped_changelist_url(record))
    return render(
        request,  # type: ignore[arg-type]
        "admin/patients/patientrecordnumber/confirm_invalidate.html",
        _context(request, record),
    )


def correct_view(request: HttpRequest, object_id: str) -> HttpResponse:
    """Confirm current correction with hospital or generated internal target."""
    _require_active_superuser(request)
    record = get_object_or_404(PatientRecordNumber, pk=object_id)
    if request.method == "POST":  # type: ignore[attr-defined]
        reason = _reason_from(request)
        replacement_type = request.POST.get("replacement_type") or "hospital"  # type: ignore[attr-defined]
        try:
            correct_current_assignment(
                record,
                actor=request.user,  # type: ignore[attr-defined]
                reason=reason,
                new_record_number=(
                    request.POST.get("new_record_number")  # type: ignore[attr-defined]
                    if replacement_type == "hospital"
                    else None
                ),
                replacement_type=replacement_type,
            )
        except ValidationError as exc:
            return render(
                request,  # type: ignore[arg-type]
                "admin/patients/patientrecordnumber/confirm_correct.html",
                _context(request, record, error=" ".join(exc.messages)),
                status=400,
            )
        messages.success(request, "Correção aplicada com auditoria.")  # type: ignore[attr-defined]
        return HttpResponseRedirect(_scoped_changelist_url(record))
    return render(
        request,  # type: ignore[arg-type]
        "admin/patients/patientrecordnumber/confirm_correct.html",
        _context(request, record),
    )
