from collections import Counter
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from django.views.decorators.http import require_http_methods
from django.views.generic import ListView

from apps.core.permissions.utils import (
    can_access_patient,
    can_cancel_discharge,
    can_delete_event,
    can_discharge_patient,
    can_edit_admission_data,
    can_edit_discharge_data,
    can_edit_event,
)
from apps.dischargereports.services.permissions import (
    can_delete_discharge_report,
    can_edit_discharge_report,
)
from apps.patients.models import Patient
from apps.pdf_forms.services.duplication import can_duplicate_pdf_submission

from .models import Event
from .services import tag_audit_presentation

User = get_user_model()


@login_required
def patient_events_list(request, patient_id):
    """
    Display a list of events for a specific patient with pagination.
    """
    patient = get_object_or_404(Patient, id=patient_id)
    events_list = Event.objects.filter(patient=patient).select_subclasses()

    paginator = Paginator(events_list, 10)
    page_number = request.GET.get("page")
    events = paginator.get_page(page_number)
    tag_audit_presentation.attach_tag_audit_presentations(events, viewer=request.user)

    return render(
        request,
        "events/patient_events_list.html",
        {
            "patient": patient,
            "events": events,
        },
    )


@login_required
def user_events_list(request):
    """
    Display a list of events created or updated by the current user with pagination.
    """
    events_list = Event.objects.filter(
        Q(created_by=request.user) | Q(updated_by=request.user)
    ).distinct()

    paginator = Paginator(events_list, 10)
    page_number = request.GET.get("page")
    events = paginator.get_page(page_number)
    tag_audit_presentation.attach_tag_audit_presentations(events, viewer=request.user)

    return render(
        request,
        "events/user_events_list.html",
        {
            "events": events,
        },
    )


def get_pdf_batch_info(events):
    """Bulk batch download info for timeline PDF form cards (S3).

    Returns ``{event_pk: {"batch_id": str, "count": int}}`` for final PDF
    form events whose ``batch_id`` has at least two final submissions (the
    card's own final siblings). Costs exactly one grouped query per call,
    never one per card; returns ``{}`` without touching the database when
    no card carries a ``batch_id``.
    """
    from apps.pdf_forms.models import PDFFormSubmission

    candidates = {}
    for event in events:
        if getattr(event, "event_type", None) != Event.PDF_FORM_EVENT:
            continue
        if getattr(event, "is_draft", False):
            continue
        batch_id = (getattr(event, "form_data", None) or {}).get("batch_id")
        if batch_id:
            candidates[event.pk] = str(batch_id)
    if not candidates:
        return {}
    counts = Counter(
        PDFFormSubmission.objects.filter(
            form_data__batch_id__in=sorted(set(candidates.values()))
        ).values_list("form_data__batch_id", flat=True)
    )
    return {
        pk: {"batch_id": batch_id, "count": counts[batch_id]}
        for pk, batch_id in candidates.items()
        if counts[batch_id] >= 2
    }


class PatientEventsTimelineView(ListView):
    """
    Optimized timeline view with caching and performance enhancements.
    """

    model = Event
    template_name = "events/patient_timeline.html"
    context_object_name = "events"
    paginate_by = 15
    paginate_orphans = 5

    def _get_timeline_base_queryset(self):
        """Base timeline queryset with finalized events and human drafts.

        Uses ``with_drafts()`` (active events, drafts included) instead of
        ``all_objects``: the patient timeline must never surface soft-deleted
        events (soft-delete retention contract). Human drafts stay visible for
        every user with patient access (design D9); bot drafts keep their own
        promotion path and stay out of the timeline (design D3).
        """
        return (
            Event.objects.with_drafts()
            .filter(patient=self.patient)
            .filter(Q(is_draft=False) | Q(draft_created_by_bot=""))
        )

    def get_queryset(self):
        """Optimized queryset with prefetch and select_related."""
        self.patient = get_object_or_404(Patient, pk=self.kwargs["patient_id"])

        # Permission check
        if not can_access_patient(self.request.user, self.patient):
            raise PermissionDenied(
                "You don't have permission to view this patient's events."
            )

        # Optimized base queryset
        queryset = (
            self._get_timeline_base_queryset()
            .select_subclasses()
            .select_related(
                "created_by",
                "updated_by",
                "patient",
                # Approver FKs rendered in the card footer: the promotion
                # metadata and the discharge report's own finalizer, so a
                # promoted card costs no extra query.
                "draft_promoted_by",
                "dischargereport__finalized_by",
            )
            .prefetch_related("created_by__groups")
            .order_by("-created_at")
        )

        # Apply filters with indexing considerations
        queryset = self._apply_optimized_filters(queryset)

        return queryset

    def _apply_optimized_filters(self, queryset):
        """Apply filtering with database optimization considerations."""

        # Event type filter (uses index)
        event_types = self.request.GET.getlist("types")
        if event_types:
            queryset = queryset.filter(event_type__in=event_types)

        # Date range filters (uses created_at index)
        date_from = self.request.GET.get("date_from")
        date_to = self.request.GET.get("date_to")

        if date_from:
            try:
                date_from = date.fromisoformat(date_from)
                queryset = queryset.filter(created_at__date__gte=date_from)
            except ValueError:
                pass

        if date_to:
            try:
                date_to = date.fromisoformat(date_to)
                queryset = queryset.filter(created_at__date__lte=date_to)
            except ValueError:
                pass

        # Quick date filters (optimized for common patterns)
        quick_filter = self.request.GET.get("quick_date")
        if quick_filter:
            now = timezone.now()
            if quick_filter == "24h":
                queryset = queryset.filter(created_at__gte=now - timedelta(hours=24))
            elif quick_filter == "7d":
                queryset = queryset.filter(created_at__gte=now - timedelta(days=7))
            elif quick_filter == "30d":
                queryset = queryset.filter(created_at__gte=now - timedelta(days=30))

        # Drafts-only filter (human drafts are the only drafts in the base
        # queryset; bot drafts never reach it)
        if self.request.GET.get("drafts_only"):
            queryset = queryset.filter(is_draft=True)

        # Creator filter (uses created_by index)
        creator_id = self.request.GET.get("creator")
        if creator_id:
            try:
                creator_id = int(creator_id)
                queryset = queryset.filter(created_by_id=creator_id)
            except ValueError:
                pass

        return queryset

    def get_context_data(self, **kwargs):
        """Add cached context data for improved performance."""
        context = super().get_context_data(**kwargs)
        context["patient"] = self.patient

        # Current requester-visible tags for the header badges (design D4/D7).
        from apps.patients.services import tag_projection

        context["patient_tags"] = tag_projection.patient_tag_badges(
            self.request.user, self.patient
        )

        # Cache filter options for 5 minutes
        cache_key = f"timeline_filters_{self.patient.pk}"
        filter_data = cache.get(cache_key)

        if filter_data is None:
            filter_data = {
                "event_type_choices": Event.EVENT_TYPE_CHOICES,
                "available_creators": self._get_cached_creators(),
                "event_counts_by_type": self._get_event_counts_by_type(),
            }
            cache.set(cache_key, filter_data, 300)  # 5 minutes

        context.update(filter_data)

        # Add permission context for events (bulk check)
        events_with_permissions = self._bulk_permission_check(context["events"])
        context["events_with_permissions"] = events_with_permissions

        # Add current filter values
        context["current_filters"] = {
            "types": self.request.GET.getlist("types"),
            "date_from": self.request.GET.get("date_from", ""),
            "date_to": self.request.GET.get("date_to", ""),
            "quick_date": self.request.GET.get("quick_date", ""),
            "creator": self.request.GET.get("creator", ""),
            "drafts_only": self.request.GET.get("drafts_only", ""),
        }

        # Add counts (cached)
        counts_cache_key = f"event_counts_{self.patient.pk}"
        counts = cache.get(counts_cache_key)
        if counts is None:
            counts = {
                "total_events": self._get_timeline_base_queryset().count(),
                "filtered_count": self.get_queryset().count(),
            }
            cache.set(counts_cache_key, counts, 60)  # 1 minute

        context.update(counts)

        return context

    def _event_permissions(self, event):
        """Return ``(can_edit, can_delete)`` for one timeline event.

        Discharge-report events dispatch to the discharge-report service
        predicate (design D2); every other event type keeps the generic
        event rules.
        """
        if event.event_type == Event.DISCHARGE_REPORT_EVENT:
            return (
                can_edit_discharge_report(self.request.user, event),
                can_delete_discharge_report(self.request.user, event),
            )
        return (
            can_edit_event(self.request.user, event),
            can_delete_event(self.request.user, event),
        )

    def _bulk_permission_check(self, events):
        """Bulk permission checking to avoid N+1 queries."""
        events_with_permissions = []
        batch_info_map = get_pdf_batch_info(events)
        tag_audit_presentation.attach_tag_audit_presentations(
            events, viewer=self.request.user
        )
        from apps.labresults.services.presentation import attach_lab_presentation

        attach_lab_presentation(events)

        # Pre-calculate edit permissions for all events
        edit_permissions = {}
        delete_permissions = {}
        for event in events:
            can_edit, can_delete = self._event_permissions(event)
            edit_permissions[event.pk] = can_edit
            delete_permissions[event.pk] = can_delete

        for event in events:
            event_data = {
                "event": event,
                "can_edit": edit_permissions.get(event.pk, False),
                "can_delete": delete_permissions.get(event.pk, False),
                "excerpt": event.get_excerpt(150),
                "tag_audit": event.get_tag_audit_presentation(),
                "batch_info": batch_info_map.get(event.pk),
                "lab_copy_text": getattr(event, "lab_copy_text", ""),
                "lab_items": getattr(event, "lab_items", []),
                "is_laboratory_release": getattr(
                    event, "is_laboratory_release", False
                ),
            }

            # Add PDF form duplicate permission for PDF form events
            if event.event_type == Event.PDF_FORM_EVENT and hasattr(
                event, "form_template"
            ):
                event_data["can_duplicate_pdf_submission"] = (
                    can_duplicate_pdf_submission(self.request.user, event)
                )
            else:
                event_data["can_duplicate_pdf_submission"] = False

            # Add admission-specific permissions for admission/discharge events
            if hasattr(event, "admission") and event.admission:
                admission = event.admission
                event_data["admission_permissions"] = {
                    "can_edit_admission": can_edit_admission_data(
                        self.request.user, admission
                    ),
                    "can_edit_discharge": can_edit_discharge_data(
                        self.request.user, admission
                    ),
                    "can_cancel_discharge": can_cancel_discharge(
                        self.request.user, admission
                    ),
                    "can_discharge": can_discharge_patient(
                        self.request.user, admission
                    ),
                }

            events_with_permissions.append(event_data)

        return events_with_permissions

    def _get_cached_creators(self):
        """Get creators list with caching."""
        cache_key = f"event_creators_{self.patient.pk}"
        creators = cache.get(cache_key)

        if creators is None:
            creator_ids = (
                self._get_timeline_base_queryset()
                .values_list("created_by_id", flat=True)
                .distinct()
            )
            creators = list(
                User.objects.filter(id__in=creator_ids)
                .values("id", "first_name", "last_name", "profession_type")
                .order_by("first_name", "last_name")
            )
            # Add full name
            for creator in creators:
                creator["full_name"] = (
                    f"{creator['first_name']} {creator['last_name']}".strip()
                )

            cache.set(cache_key, creators, 300)  # 5 minutes

        return creators

    def _get_event_counts_by_type(self):
        """Get event counts by type with caching."""
        cache_key = f"event_type_counts_{self.patient.pk}"
        counts = cache.get(cache_key)

        if counts is None:
            counts = dict(
                self._get_timeline_base_queryset()
                .values_list("event_type")
                .annotate(count=Count("id"))
                .order_by("event_type")
            )
            cache.set(cache_key, counts, 300)  # 5 minutes

        return counts


# Add method decorator for view-level caching
@method_decorator(cache_page(60), name="get")  # Cache for 1 minute
class OptimizedPatientEventsTimelineView(PatientEventsTimelineView):
    pass


@login_required
@require_http_methods(["GET"])
def event_api_detail(request, pk):
    """
    API endpoint for event details (used by modal).
    Returns JSON data for quick event viewing.
    """
    event = get_object_or_404(Event, pk=pk)

    # Permission check
    if not can_access_patient(request.user, event.patient):
        return JsonResponse({"error": "Permission denied"}, status=403)

    presentation = tag_audit_presentation.project_tag_audit_event(
        event, viewer=request.user
    )
    if presentation is not None:
        event.tag_audit_presentation = presentation

    # Prepare response data
    data = {
        "id": str(event.pk),
        "event_type": event.event_type,
        "event_type_display": event.get_event_type_display(),
        "content": getattr(event, "content", None),
        "description": event.get_display_description(),
        "created_at": event.created_at.isoformat(),
        "created_at_formatted": event.created_at.strftime("%d/%m/%Y %H:%M"),
        "updated_at": event.updated_at.isoformat(),
        "updated_at_formatted": event.updated_at.strftime("%d/%m/%Y %H:%M"),
        "created_by_name": event.created_by.get_full_name(),
        "created_by_profession": getattr(event.created_by, "profession", ""),
        "can_edit": can_edit_event(request.user, event),
        "can_delete": can_delete_event(request.user, event),
        "detail_url": reverse("events:event_detail", args=[event.pk]),
        "edit_url": reverse("events:event_edit", args=[event.pk])
        if can_edit_event(request.user, event)
        else None,
    }

    if presentation is not None:
        data["tag_audit"] = tag_audit_presentation.tag_audit_payload(presentation)

    return JsonResponse(data)
