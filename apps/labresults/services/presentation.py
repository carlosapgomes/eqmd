"""Presentation helpers: copy text and bounded timeline prefetch (design D7)."""

from collections.abc import Iterable
from operator import attrgetter

from django.db.models import Prefetch
from django.utils import timezone

from apps.events.models import Event
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)

COPY_HEADER = "Resultados laboratoriais"


def format_release_instant(moment) -> str:
    """Display a release instant preserving non-null seconds/microseconds.

    Design D7: never round or truncate distinct instants that share a
    minute; a whole minute keeps the short ``DD/MM/AAAA HH:mm`` form.
    """
    local = timezone.localtime(moment)
    text = local.strftime("%d/%m/%Y %H:%M")
    if local.second or local.microsecond:
        text += local.strftime(":%S")
    if local.microsecond:
        text += f".{local.microsecond:06d}"
    return text


def copy_header(released_at) -> str:
    return f"{COPY_HEADER} — {format_release_instant(released_at)}"


def _ordered_results(release: LaboratoryRelease) -> list[LaboratoryResult]:
    return sorted(
        LaboratoryResult.objects.filter(release=release),
        key=lambda result: (result.current_name, str(result.external_result_id)),
    )


def build_copy_text(release: LaboratoryRelease) -> str:
    """Full plain-text copy: header plus one ``name: value`` line per item."""
    lines = [copy_header(release.released_at)]
    lines.extend(
        f"{result.current_name}: {result.current_value}"
        for result in _ordered_results(release)
    )
    return "\n".join(lines)


def attach_lab_presentation(events: Iterable[Event]) -> None:
    """Attach lab presentation to type-4 events with a bounded query count.

    Sets ``is_laboratory_release`` and, for lab events, ``lab_copy_text``,
    ``lab_items`` and ``lab_release``. Costs at most three queries for any
    number of cards, independent of the card count.
    """
    events = list(events)
    lab_ids = [event.pk for event in events if getattr(event, "event_type", None) == 4]
    links = list(
        LaboratoryReleaseEvent.objects.filter(pk__in=lab_ids).select_related("release")
    )
    releases = {link.release_id: link.release for link in links}
    event_release = {link.pk: link.release_id for link in links}
    results_by_release: dict = {}
    if releases:
        results = (
            LaboratoryResult.objects.filter(release_id__in=releases)
            .prefetch_related(
                Prefetch(
                    "revisions",
                    queryset=LaboratoryResultRevision.objects.order_by("revision"),
                )
            )
            .order_by("current_name", "external_result_id")
        )
        for result in results:
            # FK attname: django-stubs are disabled in Phase 0, so mypy
            # cannot see release_id on the model class.
            release_id = attrgetter("release_id")(result)
            results_by_release.setdefault(release_id, []).append(result)

    for event in events:
        is_lab = event.pk in event_release
        event.is_laboratory_release = is_lab
        if not is_lab:
            event.lab_copy_text = ""
            event.lab_items = []
            event.lab_release = None
            continue
        release = releases[event_release[event.pk]]
        event.lab_release = release
        event.lab_items = results_by_release.get(release.pk, [])
        # Reuse the ordered in-memory items instead of re-querying.
        lines = [copy_header(release.released_at)]
        lines.extend(
            f"{result.current_name}: {result.current_value}"
            for result in event.lab_items
        )
        event.lab_copy_text = "\n".join(lines)
