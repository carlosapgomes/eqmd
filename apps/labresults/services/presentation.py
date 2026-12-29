"""Presentation helpers: clinical grouping, copy text and timeline prefetch (D4, D5)."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from operator import attrgetter
from typing import Any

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

POL_ANALYTE_GROUP_ORDER: dict[str, int] = {
    "hemograma": 10,
    "leucograma": 20,
    "coagulograma": 30,
    "eletrolitos": 40,
    "funcao_renal": 50,
    "perfil_hepatico": 60,
    "gasometria": 70,
    "bioquimica_outros": 80,
    "outros": UNCLASSIFIED_ORDER,
}

MODALITY_LABELS: dict[str, str] = {
    "usg": "USG",
    "ct": "TC",
    "xray": "RX",
    "mri": "RM",
    "echo": "ECO",
}

SUBTYPE_HEADERS: dict[str, str] = {
    "laboratory": "Laboratório",
    "imaging": "Bioimagem",
    "pathology": "Anatomia Patológica",
    "other": "Outros",
}

DETAIL_TITLES: dict[str, str] = {
    "laboratory": "Resultados Laboratoriais",
    "pathology": "Anatomia Patológica",
    "other": "Resultados de Exame",
}


@dataclass(frozen=True)
class ItemGroup:
    """One clinically ordered section of current laboratory results."""

    label: str
    items: tuple[LaboratoryResult, ...]


@dataclass(frozen=True)
class PolAnalyteView:
    """Ordered pol-v1 analyte projection with unit-aware formatted value."""

    section: str | None
    name: str
    short_name: str
    value_text: str
    unit: str | None
    reference_range: str | None
    group: str
    order: int
    compact_label: str
    formatted_value: str


@dataclass(frozen=True)
class PolExamFallback:
    """Unstructured pol-v1 laboratory exam rendered as preformatted text."""

    exam_name: str
    report_text: str
    notes: str | None


@dataclass(frozen=True)
class PolExamNote:
    """Clinical note attached to a structured pol-v1 laboratory exam."""

    exam_name: str
    text: str


@dataclass(frozen=True)
class PolRevisionDetail:
    """Immutable observed revision summary for pol-v1 detail history."""

    revision: int
    published_at: datetime | None
    imported_at: datetime
    actor_name: str
    released_at_display: str
    exam_name: str
    value: str
    analytes_summary: str
    analytes: tuple[PolAnalyteView, ...]
    report_text: str
    diagnostic_impression: str | None
    notes: str | None
    reported_by: str | None
    has_snapshot: bool


@dataclass(frozen=True)
class PolExamDetail:
    """Per-exam detail view model for pol-v1 releases."""

    result: LaboratoryResult
    exam_name: str
    received_at_display: str | None
    solicitation_id: str | None
    service_unit: str | None
    material: str | None
    reported_by: str | None
    analytes: tuple[PolAnalyteView, ...]
    report_text: str
    diagnostic_impression: str | None
    notes: str | None
    revisions: tuple[PolRevisionDetail, ...]


def format_modality(modality: str | None) -> str | None:
    """Normalize a remote modality code to its uppercase clinical abbreviation."""
    if not modality or not modality.strip():
        return None
    normalized = modality.strip().lower()
    return MODALITY_LABELS.get(normalized, normalized.upper())


def subtype_header(category: str, modality: str | None = None) -> str:
    """Return card/copy subtype header for a pol-v1 exam category."""
    if category == "imaging":
        modality_label = format_modality(modality)
        return f"Bioimagem — {modality_label}" if modality_label else "Bioimagem"
    return SUBTYPE_HEADERS.get(category, "Outros")


def detail_title(category: str, modality: str | None = None) -> str:
    """Return release detail page title/heading for a pol-v1 exam category."""
    if category == "imaging":
        return subtype_header(category, modality)
    return DETAIL_TITLES.get(category, "Resultados de Exame")


def format_release_instant(moment: datetime, precision: str = "minute") -> str:
    """Display a release instant respecting date vs minute precision."""
    local = timezone.localtime(moment)
    if precision == "date":
        return local.strftime("%d/%m/%Y")
    text = local.strftime("%d/%m/%Y %H:%M")
    if local.second or local.microsecond:
        text += local.strftime(":%S")
    if local.microsecond:
        text += f".{local.microsecond:06d}"
    return text


def format_release_datetime_attr(moment: datetime, precision: str = "minute") -> str:
    """Format HTML <time datetime=...> avoiding midnight time for date precision."""
    local = timezone.localtime(moment)
    if precision == "date":
        return local.strftime("%Y-%m-%d")
    return moment.isoformat()


_MICROBIOLOGY_UNIT_MARKERS = ("microbiolog", "bacteriolog", "micolog")


def _is_microbiology_item(item: LaboratoryResult) -> bool:
    """Return True when the item's service unit belongs to microbiology."""
    service_unit = (item.service_unit or "").strip().lower()
    return any(marker in service_unit for marker in _MICROBIOLOGY_UNIT_MARKERS)


def laboratory_sublabel(
    items: Sequence[LaboratoryResult], category: str = "laboratory"
) -> str | None:
    """Return secondary laboratory badge label when all items match."""
    if category != "laboratory" or not items:
        return None
    if all(_is_microbiology_item(item) for item in items):
        return "Microbiologia"
    return None


def copy_header(
    released_at: datetime,
    *,
    category: str = "laboratory",
    modality: str | None = None,
    precision: str = "minute",
    identity_mode: str = "natural-v1",
    sublabel: str | None = None,
) -> str:
    """Format the leading plain-text copy header for a release."""
    if identity_mode == "pol-v1":
        prefix = subtype_header(category, modality)
        if category == "laboratory" and sublabel:
            prefix = f"{prefix} — {sublabel}"
    else:
        prefix = COPY_HEADER
    return f"{prefix} — {format_release_instant(released_at, precision)}"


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


def is_pol_v1_release(
    items: Iterable[LaboratoryResult], release: LaboratoryRelease | None = None
) -> bool:
    """Return True when the release contains pol-v1 rows or non-lab categories."""
    if release is not None and release.category != "laboratory":
        return True
    return any(item.identity_mode == "pol-v1" for item in items)


def pol_exam_sort_key(result: LaboratoryResult) -> tuple[str, int, str, str]:
    """Deterministic ordering key for pol-v1 exams within a release."""
    return (
        result.solicitation_id or "",
        result.item_seq if result.item_seq is not None else UNCLASSIFIED_ORDER,
        result.current_name,
        str(result.external_result_id),
    )


def _build_analyte_view(entry: Mapping[str, Any]) -> PolAnalyteView:
    name = str(entry.get("name") or "")
    raw_short = str(entry.get("short_name") or "")
    compact_label = raw_short if raw_short.strip() else name
    value_text = str(entry.get("value_text") or "")
    raw_unit = entry.get("unit")
    unit = str(raw_unit) if isinstance(raw_unit, str) and raw_unit.strip() else None
    formatted_value = f"{value_text} {unit}" if unit else value_text
    raw_order = entry.get("order")
    order = (
        raw_order
        if isinstance(raw_order, int) and not isinstance(raw_order, bool)
        else UNCLASSIFIED_ORDER
    )
    raw_section = entry.get("section")
    section = str(raw_section) if isinstance(raw_section, str) and raw_section else None
    raw_ref = entry.get("reference_range")
    reference_range = str(raw_ref) if isinstance(raw_ref, str) and raw_ref else None
    group = str(entry.get("group") or "outros")
    return PolAnalyteView(
        section=section,
        name=name,
        short_name=raw_short,
        value_text=value_text,
        unit=unit,
        reference_range=reference_range,
        group=group,
        order=order,
        compact_label=compact_label,
        formatted_value=formatted_value,
    )


def order_pol_analytes(analytes: Sequence[Mapping[str, Any]]) -> list[PolAnalyteView]:
    """Order one exam's analytes by the closed 9-group clinical order."""
    indexed = [
        (
            POL_ANALYTE_GROUP_ORDER.get(view.group, UNCLASSIFIED_ORDER),
            view.order,
            view.name,
            idx,
            view,
        )
        for idx, entry in enumerate(analytes)
        for view in (_build_analyte_view(entry),)
    ]
    indexed.sort(key=lambda row: (row[0], row[1], row[2], row[3]))
    return [row[4] for row in indexed]


def collect_pol_lab_analytes(items: Iterable[LaboratoryResult]) -> list[PolAnalyteView]:
    """Collect and clinically order all analytes across a pol-v1 lab release."""
    ordered_exams = sorted(items, key=pol_exam_sort_key)
    combined: list[tuple[int, int, str, int, int, PolAnalyteView]] = []
    for exam_idx, exam in enumerate(ordered_exams):
        if not exam.analytes:
            continue
        for analyte_idx, entry in enumerate(exam.analytes):
            if not isinstance(entry, Mapping):
                continue
            view = _build_analyte_view(entry)
            combined.append(
                (
                    POL_ANALYTE_GROUP_ORDER.get(view.group, UNCLASSIFIED_ORDER),
                    view.order,
                    view.name,
                    exam_idx,
                    analyte_idx,
                    view,
                )
            )
    combined.sort(key=lambda row: (row[0], row[1], row[2], row[3], row[4]))
    return [row[5] for row in combined]


def _format_analyte_sequence(analytes: Sequence[PolAnalyteView]) -> str:
    if not analytes:
        return ""
    return (
        "; ".join(
            f"{analyte.compact_label}: {analyte.formatted_value}"
            for analyte in analytes
        )
        + ";"
    )


def render_pol_horizontal_line(items: Iterable[LaboratoryResult]) -> str:
    """Compact horizontal line for structured pol-v1 laboratory analytes."""
    return _format_analyte_sequence(collect_pol_lab_analytes(items))


def _pol_fallback_text(item: LaboratoryResult) -> str:
    """Return report_text, falling back to current_value for natural-v1 rows."""
    if item.report_text:
        return item.report_text
    if item.identity_mode == "natural-v1":
        return item.current_value
    return ""


def _render_pol_release_lines(
    ordered: list[LaboratoryResult],
    released_at: datetime,
    *,
    category: str | None = None,
    released_at_precision: str | None = None,
) -> list[str]:
    effective_category = category or (ordered[0].category if ordered else "laboratory")
    modality = next((row.modality for row in ordered if row.modality), None)
    if released_at_precision is not None:
        precision = released_at_precision
    elif ordered:
        precision = (
            "minute"
            if any(row.released_at_precision == "minute" for row in ordered)
            else "date"
        )
    else:
        precision = "minute"

    sublabel = laboratory_sublabel(ordered, effective_category)
    header = copy_header(
        released_at,
        category=effective_category,
        modality=modality,
        precision=precision,
        identity_mode="pol-v1",
        sublabel=sublabel,
    )
    lines = [header]
    if effective_category == "laboratory":
        horizontal = render_pol_horizontal_line(ordered)
        if horizontal:
            return [header, horizontal]
        for item in ordered:
            lines.append(f"[{item.current_name}]")
            fallback_text = _pol_fallback_text(item)
            if fallback_text:
                lines.append(fallback_text)
        return lines

    for item in ordered:
        lines.append(item.current_name)
        if item.received_at is not None:
            lines.append(f"Recebido em: {format_release_instant(item.received_at)}")
        if item.diagnostic_impression:
            lines.append(f"Impressão diagnóstica:\n{item.diagnostic_impression}")
        if item.notes:
            lines.append(f"Observações:\n{item.notes}")
        if item.report_text:
            lines.append(item.report_text)
        if item.reported_by:
            lines.append(f"Laudado por: {item.reported_by}")
    return lines


def render_release_lines(
    items: Iterable[LaboratoryResult],
    released_at: datetime,
    *,
    category: str | None = None,
    released_at_precision: str | None = None,
) -> list[str]:
    """Render release header followed by items in the release layout."""
    rows = list(items)
    if is_pol_v1_release(rows) or (category is not None and category != "laboratory"):
        ordered = sorted(rows, key=pol_exam_sort_key)
        return _render_pol_release_lines(
            ordered,
            released_at,
            category=category,
            released_at_precision=released_at_precision,
        )
    if uses_horizontal_layout(rows):
        return [copy_header(released_at), render_horizontal_line(rows)]
    return [copy_header(released_at), *render_result_lines(rows)]


def build_copy_text(release: LaboratoryRelease) -> str:
    """Full plain-text copy: header plus formatted items."""
    results = list(LaboratoryResult.objects.filter(release=release))
    return "\n".join(
        render_release_lines(
            results,
            release.released_at,
            category=release.category,
            released_at_precision=release.released_at_precision,
        )
    )


def _snapshot_released_at_display(
    snapshot: Mapping[str, Any], release: LaboratoryRelease
) -> str:
    precision = str(
        snapshot.get("released_at_precision") or release.released_at_precision
    )
    raw_released = snapshot.get("released_at")
    moment = release.released_at
    if isinstance(raw_released, str):
        try:
            parsed = datetime.fromisoformat(raw_released)
        except ValueError:
            parsed = None
        if parsed is not None and not timezone.is_naive(parsed):
            moment = parsed
    return format_release_instant(moment, precision)


def _build_pol_revision_detail(
    rev: LaboratoryResultRevision, release: LaboratoryRelease
) -> PolRevisionDetail:
    actor_name = rev.actor.get_full_name() or rev.actor.username
    snapshot = (
        rev.payload_snapshot if isinstance(rev.payload_snapshot, Mapping) else None
    )
    if snapshot is None:
        return PolRevisionDetail(
            revision=rev.revision,
            published_at=rev.published_at,
            imported_at=rev.imported_at,
            actor_name=actor_name,
            released_at_display=format_release_instant(
                release.released_at, release.released_at_precision
            ),
            exam_name=rev.name,
            value=rev.value,
            analytes_summary="",
            analytes=(),
            report_text="",
            diagnostic_impression=None,
            notes=None,
            reported_by=None,
            has_snapshot=False,
        )

    raw_analytes = snapshot.get("analytes")
    ordered_analytes = (
        tuple(order_pol_analytes(raw_analytes))
        if isinstance(raw_analytes, Sequence)
        and not isinstance(raw_analytes, str | bytes)
        else ()
    )
    raw_impression = snapshot.get("diagnostic_impression")
    raw_notes = snapshot.get("notes")
    raw_reported_by = snapshot.get("reported_by")
    return PolRevisionDetail(
        revision=rev.revision,
        published_at=rev.published_at,
        imported_at=rev.imported_at,
        actor_name=actor_name,
        released_at_display=_snapshot_released_at_display(snapshot, release),
        exam_name=str(snapshot.get("exam_name") or rev.name),
        value=rev.value,
        analytes_summary=_format_analyte_sequence(ordered_analytes),
        analytes=ordered_analytes,
        report_text=str(snapshot.get("report_text") or ""),
        diagnostic_impression=(
            str(raw_impression)
            if isinstance(raw_impression, str) and raw_impression
            else None
        ),
        notes=str(raw_notes) if isinstance(raw_notes, str) and raw_notes else None,
        reported_by=(
            str(raw_reported_by)
            if isinstance(raw_reported_by, str) and raw_reported_by
            else None
        ),
        has_snapshot=True,
    )


def build_pol_exam_details(
    items: Iterable[LaboratoryResult], release: LaboratoryRelease
) -> list[PolExamDetail]:
    """Build per-exam view models for pol-v1 detail pages using prefetched revisions."""
    details: list[PolExamDetail] = []
    for result in sorted(items, key=pol_exam_sort_key):
        raw_analytes = result.analytes if isinstance(result.analytes, list) else []
        ordered_analytes = tuple(order_pol_analytes(raw_analytes))
        revisions = tuple(
            _build_pol_revision_detail(rev, release) for rev in result.revisions.all()
        )
        details.append(
            PolExamDetail(
                result=result,
                exam_name=result.current_name,
                received_at_display=(
                    format_release_instant(result.received_at)
                    if result.received_at is not None
                    else None
                ),
                solicitation_id=result.solicitation_id or None,
                service_unit=result.service_unit or None,
                material=result.material or None,
                reported_by=result.reported_by or None,
                analytes=ordered_analytes,
                report_text=_pol_fallback_text(result),
                diagnostic_impression=result.diagnostic_impression or None,
                notes=result.notes or None,
                revisions=revisions,
            )
        )
    return details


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
    event.lab_is_pol_v1 = False
    event.lab_category = "laboratory"
    event.lab_subtype_header = ""
    event.lab_modality_label = None
    event.lab_sublabel = None
    event.lab_released_at_display = ""
    event.lab_released_at_attr = ""
    event.lab_fallback_exams = []
    event.lab_fallback_single_title = None
    event.lab_notes = []
    event.lab_single_exam = None


def _count_summary(
    total: int, singular: str = "resultado", plural: str = "resultados"
) -> str:
    noun = singular if total == 1 else plural
    return f"{total} {noun}"


def _build_fallback_summary(fallback_exams: Sequence[PolExamFallback]) -> str:
    if len(fallback_exams) == 1:
        return fallback_exams[0].exam_name
    names = "; ".join(exam.exam_name for exam in fallback_exams[:2])
    if len(fallback_exams) > 2:
        names = f"{names} (+{len(fallback_exams) - 2})"
    return f"{_count_summary(len(fallback_exams), 'exame', 'exames')} · {names}"


def _build_lab_summary(total: int, groups: list[ItemGroup]) -> str:
    if not groups:
        return _count_summary(total)
    labels = ", ".join(group.label for group in groups)
    return f"{_count_summary(total)} · {labels}"


def _attach_pol_lab_event(
    event: Event,
    release: LaboratoryRelease,
    ordered: list[LaboratoryResult],
) -> None:
    category = release.category
    modality = next((item.modality for item in ordered if item.modality), None)
    event.lab_is_pol_v1 = True
    event.lab_category = category
    event.lab_subtype_header = subtype_header(category, modality)
    event.lab_modality_label = (
        format_modality(modality) if category == "imaging" else None
    )
    event.lab_sublabel = laboratory_sublabel(ordered, category)
    event.lab_items = ordered
    event.lab_groups = []
    event.lab_fallback_single_title = None
    event.lab_copy_text = "\n".join(
        render_release_lines(
            ordered,
            release.released_at,
            category=category,
            released_at_precision=release.released_at_precision,
        )
    )
    if category == "laboratory":
        analytes = collect_pol_lab_analytes(ordered)
        horizontal_text = _format_analyte_sequence(analytes)
        event.lab_horizontal = bool(horizontal_text)
        event.lab_horizontal_text = horizontal_text
        event.lab_notes = []
        event.lab_single_exam = None
        if horizontal_text:
            event.lab_fallback_exams = []
            event.lab_collapsed = len(horizontal_text) > CARD_HORIZONTAL_CHAR_LIMIT
            event.lab_summary = _count_summary(len(analytes))
        else:
            fallback_exams = [
                PolExamFallback(
                    exam_name=item.current_name,
                    report_text=_pol_fallback_text(item),
                    notes=None,
                )
                for item in ordered
                if not item.analytes
            ]
            event.lab_fallback_exams = fallback_exams
            if len(fallback_exams) == 1:
                event.lab_fallback_single_title = fallback_exams[0].exam_name
            total_chars = sum(len(fb.report_text) for fb in fallback_exams)
            event.lab_collapsed = total_chars > CARD_HORIZONTAL_CHAR_LIMIT
            event.lab_summary = _build_fallback_summary(fallback_exams)
    else:
        event.lab_horizontal = False
        event.lab_horizontal_text = ""
        event.lab_fallback_exams = []
        event.lab_notes = []
        event.lab_collapsed = False
        event.lab_summary = ""
        event.lab_single_exam = ordered[0] if ordered else None


def _attach_lab_event(
    event: Event,
    release: LaboratoryRelease,
    raw_items: list[LaboratoryResult],
) -> None:
    event.is_laboratory_release = True
    event.lab_release = release
    event.lab_released_at_display = format_release_instant(
        release.released_at, release.released_at_precision
    )
    event.lab_released_at_attr = format_release_datetime_attr(
        release.released_at, release.released_at_precision
    )

    if is_pol_v1_release(raw_items, release):
        ordered = sorted(raw_items, key=pol_exam_sort_key)
        _attach_pol_lab_event(event, release, ordered)
        return

    groups = group_items(raw_items)
    ordered = [item for group in groups for item in group.items]
    event.lab_is_pol_v1 = False
    event.lab_category = "laboratory"
    event.lab_subtype_header = ""
    event.lab_modality_label = None
    event.lab_sublabel = None
    event.lab_fallback_exams = []
    event.lab_fallback_single_title = None
    event.lab_notes = []
    event.lab_single_exam = None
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
