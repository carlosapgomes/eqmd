"""Read-only laboratory release detail (design D7)."""

from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, render

from apps.core.permissions.utils import can_access_patient
from apps.labresults.models import (
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)


@login_required
def release_detail(request, pk):
    """Authenticated, patient-authorized detail with observed history."""
    event = get_object_or_404(
        LaboratoryReleaseEvent.objects.select_related("release", "patient"),
        pk=pk,
    )
    if not can_access_patient(request.user, event.patient):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied("Sem acesso a este paciente.")
    results = (
        LaboratoryResult.objects.filter(release=event.release)
        .prefetch_related(
            Prefetch(
                "revisions",
                queryset=LaboratoryResultRevision.objects.select_related(
                    "actor"
                ).order_by("revision"),
            )
        )
        .order_by("current_name", "external_result_id")
    )
    return render(
        request,
        "labresults/release_detail.html",
        {"event": event, "release": event.release, "results": results},
    )
