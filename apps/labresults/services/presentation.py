"""Presentation helpers: clinical grouping, copy text and timeline prefetch (D4, D5)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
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
UNCLASSIFIED_LABEL = "Outros"
UNCLASSIFIED_ORDER = 999
CARD_INLINE_ITEM_LIMIT = 4
CARD_HORIZONTAL_CHAR_LIMIT = 110


@dataclass(frozen=True)
class ItemGroup:
    """One clinically ordered section of current laboratory results."""

    label: str
    items: tuple[LaboratoryResult, ...]


def format_release_instant(moment: datetime) -> str:
    """Display a release instant preserving non-null seconds/microseconds."""
    local = timezone.localtime(moment)
    text = local.strftime("%d/%m/%Y %H:%M")
    if local.second or local.microsecond:
        text += local.strftime(":%S")
    if local.microsecond:
        text += f".{local.microsecond:06d}"
    return text


def copy_header(released_at: datetime) -> str:
    """Format the leading plain-text copy header for a release."""
    return f"{COPY_HEADER} — {format_release_instant(released_at)}"


def _effective_group(result: LaboratoryResult) -> tuple[int, str]:
    raw_label = result.exam_group_label
    if not raw_label or not raw_label.strip():
        return UNCLASSIFIED_ORDER, UNCLASSIFIED_LABEL
    order = (
        UNCLASSIFIED_ORDER
        if result.exam_group_order is None
        else result.exam_group_order
    )
    return order, raw_label


def group_sort_key(result: LaboratoryResult) -> tuple[int, int, str, str]:
    """Return shared clinical ordering key for a laboratory result projection."""
    group_order, _ = _effective_group(result)
    item_order = (
        UNCLASSIFIED_ORDER if result.exam_item_order is None else result.exam_item_order
    )
    return (
        group_order,
        item_order,
        result.current_name,
        str(result.external_result_id),
    )


def group_items(items: Iterable[LaboratoryResult]) -> list[ItemGroup]:
    """Group and order results by ``(effective_order, effective_label)``."""
    buckets: dict[tuple[int, str], list[LaboratoryResult]] = {}
    for item in items:
        buckets.setdefault(_effective_group(item), []).append(item)
    return [
        ItemGroup(label=label, items=tuple(sorted(bucket, key=group_sort_key)))
        for (_, label), bucket in sorted(buckets.items(), key=lambda entry: entry[0])
    ]


def uses_horizontal_layout(items: Iterable[LaboratoryResult]) -> bool:
    """Horizontal only when every current item carries a short name."""
    rows = list(items)
    return bool(rows) and all(row.exam_short_name is not None for row in rows)


def result_label(result: LaboratoryResult) -> str:
    """Short name when it has a non-space character, else the full label."""
    short_name = result.exam_short_name
    if short_name is not None and short_name.strip():
        return short_name
    return result.current_name


def render_horizontal_line(items: Iterable[LaboratoryResult]) -> str:
    """Single ``label: value`` sequence joined by ``; `` and terminated by ``;``."""
    ordered = [item for group in group_items(items) for item in group.items]
    if not ordered:
        return ""
    return (
        "; ".join(f"{result_label(item)}: {item.current_value}" for item in ordered)
        + ";"
    )


def render_result_lines(items: Iterable[LaboratoryResult]) -> list[str]:
    """Render grouped plain-text lines without release header."""
    groups = group_items(items)
    show_headers = len(groups) > 1
    lines: list[str] = []
    for group in groups:
        if show_headers:
            lines.append(f"[{group.label}]")
        lines.extend(
            f"{item.current_name}: {item.current_value}" for item in group.items
        )
    return lines


def render_release_lines(
    items: Iterable[LaboratoryResult], released_at: datetime
) -> list[str]:
    """Render release header followed by items in the release layout."""
    rows = list(items)
    if uses_horizontal_layout(rows):
        return [copy_header(released_at), render_horizontal_line(rows)]
    return [copy_header(released_at), *render_result_lines(rows)]


def build_copy_text(release: LaboratoryRelease) -> str:
    """Full plain-text copy: header plus grouped ``name: value`` lines."""
    results = LaboratoryResult.objects.filter(release=release)
    return "\n".join(render_release_lines(results, release.released_at))


def _prefetch_release_results(
    releases: dict[int, LaboratoryRelease],
) -> dict[int, list[LaboratoryResult]]:
    results_by_release: dict[int, list[LaboratoryResult]] = {}
    if not releases:
        return results_by_release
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
    return results_by_release


def _clear_lab_event(event: Event) -> None:
    event.is_laboratory_release = False
    event.lab_copy_text = ""
    event.lab_horizontal = False
    event.lab_horizontal_text = ""
    event.lab_items = []
    event.lab_groups = []
    event.lab_collapsed = False
    event.lab_summary = ""
    event.lab_release = None


def _count_summary(total: int) -> str:
    noun = "resultado" if total == 1 else "resultados"
    return f"{total} {noun}"


def _build_lab_summary(total: int, groups: list[ItemGroup]) -> str:
    if not groups:
        return _count_summary(total)
    labels = ", ".join(group.label for group in groups)
    return f"{_count_summary(total)} · {labels}"


def _attach_lab_event(
    event: Event,
    release: LaboratoryRelease,
    raw_items: list[LaboratoryResult],
) -> None:
    groups = group_items(raw_items)
    ordered = [item for group in groups for item in group.items]
    event.is_laboratory_release = True
    event.lab_release = release
    event.lab_groups = groups
    event.lab_items = ordered
    horizontal = uses_horizontal_layout(ordered)
    event.lab_horizontal = horizontal
    event.lab_horizontal_text = render_horizontal_line(ordered) if horizontal else ""
    if horizontal:
        event.lab_collapsed = (
            len(event.lab_horizontal_text) > CARD_HORIZONTAL_CHAR_LIMIT
        )
        event.lab_summary = _count_summary(len(ordered))
    else:
        event.lab_collapsed = len(ordered) > CARD_INLINE_ITEM_LIMIT
        event.lab_summary = _build_lab_summary(len(ordered), groups)
    event.lab_copy_text = "\n".join(render_release_lines(ordered, release.released_at))


def attach_lab_presentation(events: Iterable[Event]) -> None:
    """Attach lab presentation to type-4 events with a bounded query count."""
    event_list = list(events)
    lab_ids = [
        event.pk for event in event_list if getattr(event, "event_type", None) == 4
    ]
    links = list(
        LaboratoryReleaseEvent.objects.filter(pk__in=lab_ids).select_related("release")
    )
    releases = {link.release_id: link.release for link in links}
    event_release = {link.pk: link.release_id for link in links}
    results_by_release = _prefetch_release_results(releases)
    for event in event_list:
        if event.pk not in event_release:
            _clear_lab_event(event)
            continue
        release = releases[event_release[event.pk]]
        _attach_lab_event(event, release, results_by_release.get(release.pk, []))
