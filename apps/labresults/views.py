"""Read-only laboratory release detail (design D4, D7)."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render

from apps.core.permissions.utils import can_access_patient
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)
from apps.labresults.services.presentation import (
    ItemGroup,
    group_items,
    render_horizontal_line,
    render_release_lines,
    uses_horizontal_layout,
)


def _load_release_results(release: LaboratoryRelease) -> QuerySet[LaboratoryResult]:
    return (
        LaboratoryResult.objects.filter(release=release)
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


def _release_detail_context(
    event: LaboratoryReleaseEvent,
    groups: list[ItemGroup],
    results: list[LaboratoryResult],
) -> dict[str, object]:
    horizontal_layout = uses_horizontal_layout(results)
    horizontal_text = render_horizontal_line(results) if horizontal_layout else ""
    return {
        "event": event,
        "release": event.release,
        "results": results,
        "groups": groups,
        "show_group_headers": len(groups) > 1,
        "copy_text": "\n".join(
            render_release_lines(results, event.release.released_at)
        ),
        "horizontal_layout": horizontal_layout,
        "horizontal_text": horizontal_text,
    }


@login_required
def release_detail(request: HttpRequest, pk: object) -> HttpResponse:
    """Authenticated, patient-authorized detail with observed history."""
    event = get_object_or_404(
        LaboratoryReleaseEvent.objects.select_related("release", "patient"),
        pk=pk,
    )
    if not can_access_patient(request.user, event.patient):
        raise PermissionDenied("Sem acesso a este paciente.")
    groups = group_items(_load_release_results(event.release))
    results = [item for group in groups for item in group.items]
    context = _release_detail_context(event, groups, results)
    return render(request, "labresults/release_detail.html", context)
