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
    build_pol_exam_details,
    detail_title,
    format_modality,
    format_release_instant,
    group_items,
    is_pol_v1_release,
    laboratory_sublabel,
    pol_exam_sort_key,
    render_horizontal_line,
    render_pol_horizontal_line,
    render_release_lines,
    subtype_header,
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
    release = event.release
    released_at_display = format_release_instant(
        release.released_at, release.released_at_precision
    )
    creator_display = f"Sistema — {release.get_category_display()}"

    if is_pol_v1_release(results, release):
        ordered = sorted(results, key=pol_exam_sort_key)
        category = release.category
        modality = next((item.modality for item in ordered if item.modality), None)
        pol_exams = build_pol_exam_details(ordered, release)
        horizontal_text = (
            render_pol_horizontal_line(ordered) if category == "laboratory" else ""
        )
        return {
            "event": event,
            "release": release,
            "results": ordered,
            "groups": [],
            "show_group_headers": False,
            "is_pol_v1": True,
            "page_title": detail_title(category, modality),
            "subtype_header": subtype_header(category, modality),
            "modality_label": format_modality(modality)
            if category == "imaging"
            else None,
            "lab_sublabel": laboratory_sublabel(ordered, category),
            "released_at_display": released_at_display,
            "creator_display": creator_display,
            "pol_exams": pol_exams,
            "single_exam": pol_exams[0] if pol_exams else None,
            "copy_text": "\n".join(
                render_release_lines(
                    ordered,
                    release.released_at,
                    category=category,
                    released_at_precision=release.released_at_precision,
                )
            ),
            "horizontal_layout": bool(horizontal_text),
            "horizontal_text": horizontal_text,
        }

    horizontal_layout = uses_horizontal_layout(results)
    horizontal_text = render_horizontal_line(results) if horizontal_layout else ""
    return {
        "event": event,
        "release": release,
        "results": results,
        "groups": groups,
        "show_group_headers": len(groups) > 1,
        "is_pol_v1": False,
        "page_title": "Resultados Laboratoriais",
        "subtype_header": "",
        "modality_label": None,
        "lab_sublabel": None,
        "released_at_display": released_at_display,
        "creator_display": creator_display,
        "pol_exams": [],
        "single_exam": None,
        "copy_text": "\n".join(render_release_lines(results, release.released_at)),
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
    raw_results = list(_load_release_results(event.release))
    groups = group_items(raw_results)
    results = [item for group in groups for item in group.items]
    context = _release_detail_context(event, groups, results)
    return render(request, "labresults/release_detail.html", context)
