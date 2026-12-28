"""Shared synthetic fixtures and fake hgproxy transport for labresults tests."""

import json
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import HttpResponse
from apps.patients.models import Patient, PatientAdmission, PatientRecordNumber

RELEASED_AT = timezone.now().replace(microsecond=0) - timedelta(days=1)
_UNSET: Any = object()


def make_user(
    username: str,
    profession_type: int | None = EqmdCustomUser.MEDICAL_DOCTOR,
    password: str = "testpass123",
) -> EqmdCustomUser:
    """Create a synthetic clinical user for tests."""
    return EqmdCustomUser.objects.create_user(  # type: ignore[attr-defined]
        username=username,
        email=f"{username}@example.com",
        password=password,
        password_change_required=False,
        terms_accepted=True,
        profession_type=profession_type,
        first_name="Clínico",
        last_name=username,
    )


def make_patient(user: Any, *, status: int = Patient.Status.INPATIENT) -> Patient:
    """Create a synthetic patient without admission/record setup (S1 compat)."""
    return Patient.objects.create(
        name="Paciente Sintético",
        birthday=date(1990, 1, 1),
        gender=Patient.GenderChoices.MALE,
        status=status,
        created_by=user,
        updated_by=user,
    )


def make_items(
    count: int = 2, prefix: str = "Item", **extra: Any
) -> list[dict[str, Any]]:
    """Build synthetic release item dicts for S1 materialization tests."""
    return [
        {
            "external_result_id": uuid.uuid4(),
            "name": f"{prefix} {index}",
            "value": f"valor-{index}",
            "revision": 1,
            **extra,
        }
        for index in range(count)
    ]


def make_admitted_patient(
    user: Any,
    *,
    name: str = "Paciente Internado",
    record_number: str | None = "001234",
    admission_datetime: datetime | None = None,
    status: int = Patient.Status.INPATIENT,
) -> tuple[Patient, PatientAdmission]:
    """Create a synthetic patient with an active admission and optional record."""
    started_at = admission_datetime or (
        timezone.now().replace(microsecond=0) - timedelta(days=2)
    )
    patient = make_patient(user, status=Patient.Status.OUTPATIENT)
    patient.name = name
    if record_number is not None:
        PatientRecordNumber.objects.create(
            patient=patient,
            record_number=record_number,
            is_current=True,
            effective_date=started_at - timedelta(days=1),
            created_by=user,
            updated_by=user,
        )
        patient.current_record_number = record_number
    patient.save(update_fields=["name", "current_record_number", "updated_at"])
    admission = patient.admit_patient(
        admission_datetime=started_at,
        admission_type=PatientAdmission.AdmissionType.SCHEDULED,
        user=user,
        initial_bed="101",
    )
    if status != Patient.Status.INPATIENT:
        patient.status = status
        patient.save(update_fields=["status", "updated_at"])
    return patient, admission


class FakeHttpTransport:
    """In-memory programmable transport; zero real network calls."""

    def __init__(
        self,
        responder: Callable[[str, Mapping[str, str], float], HttpResponse],
    ) -> None:
        self._responder = responder
        self.calls: list[dict[str, Any]] = []

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout_seconds: float,
    ) -> HttpResponse:
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers),
                "timeout_seconds": timeout_seconds,
            }
        )
        return self._responder(url, headers, timeout_seconds)


def json_response(
    payload: Mapping[str, Any], *, status_code: int = 200
) -> HttpResponse:
    """Encode a JSON mapping into a synthetic HttpResponse."""
    return HttpResponse(
        status_code=status_code,
        body=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Cache-Control": "no-store"},
    )


def err_response(code: str, *, status_code: int) -> HttpResponse:
    """Encode an hgproxy ErrorEnvelope JSON response."""
    return json_response(
        {"error": {"code": code, "message": code, "request_id": "req-1"}},
        status_code=status_code,
    )


def make_meta_payload(
    *,
    record: str,
    data_state: str = "available",
    covered_from: datetime | None = None,
    covered_before: datetime | None = None,
    eligible_for_collection: bool = True,
    current_admission_ready: bool = True,
    admission_id: str | None = None,
) -> dict[str, Any]:
    """Build a valid LaboratoryMeta JSON payload matching hgproxy OpenAPI."""
    coverage: dict[str, str | None] | None = None
    if covered_from is not None or covered_before is not None:
        coverage = {
            "from": covered_from.astimezone(UTC).isoformat() if covered_from else None,
            "before": (
                covered_before.astimezone(UTC).isoformat() if covered_before else None
            ),
        }
    return {
        "record": record,
        "laboratory": {
            "data_state": data_state,
            "current_admission_ready": current_admission_ready,
            "eligible_for_collection": eligible_for_collection,
            "admission_id": admission_id,
            "last_attempt_at": None,
            "last_attempt_state": "succeeded" if data_state == "available" else "never",
            "last_successful_at": None,
            "next_due_at": None,
            "stale": data_state != "available",
            "reason_code": None if data_state == "available" else "never_collected",
            "coverage": coverage,
        },
    }


def make_revision_payload(
    *,
    record: str,
    exam_name: str,
    value_text: str,
    released_at: datetime,
    revision: int = 1,
    result_id: uuid.UUID | None = None,
    admission_id: uuid.UUID | None = None,
    published_at: datetime | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a valid RevisionPayload JSON dict matching hgproxy OpenAPI."""
    obs = released_at.astimezone(UTC).isoformat()
    pub = (published_at or released_at).astimezone(UTC).isoformat()
    return {
        "id": str(result_id or uuid.uuid4()),
        "revision": revision,
        "record": record,
        "admission_id": str(admission_id or uuid.uuid4()),
        "exam_name": exam_name,
        "value_text": value_text,
        "released_at": obs,
        "released_at_precision": "minute",
        "unit": None,
        "reference_range": None,
        "material": None,
        "source_result_id": None,
        "identity_mode": "natural-v1",
        "first_observed_at": obs,
        "observed_at": obs,
        "published_at": pub,
        **extra,
    }


def make_analyte_payload(
    *,
    section: str | None = "ERITROGRAMA",
    name: str = "Hemoglobina",
    short_name: str = "Hb",
    value_text: str = "12,4",
    unit: str | None = "g/dL",
    reference_range: str | None = "13,0 - 17,0",
    group: str = "hemograma",
    order: int = 1,
) -> dict[str, Any]:
    """Build a valid pol-v1 analyte JSON dict."""
    return {
        "section": section,
        "name": name,
        "short_name": short_name,
        "value_text": value_text,
        "unit": unit,
        "reference_range": reference_range,
        "group": group,
        "order": order,
    }


def make_pol_revision_payload(
    *,
    record: str,
    exam_name: str = "HEMOGRAMA COMPLETO",
    released_at: datetime = RELEASED_AT,
    revision: int = 1,
    result_id: uuid.UUID | None = None,
    admission_id: uuid.UUID | None = None,
    category: str = "laboratory",
    modality: str | None = None,
    source_key: str = "90001001_6",
    solicitation_id: str = "90001001",
    item_seq: int = 6,
    service_unit: str = "BANCADA HEMATOLOGIA",
    material: str | None = "SANGUE",
    status: str = "LI",
    origin: str | None = "Internação",
    order_date: Any = _UNSET,
    received_at: datetime | None = None,
    released_at_precision: str = "minute",
    analytes: Any = _UNSET,
    report_text: str = "HEMOGRAM COMPLETO ...",
    diagnostic_impression: str | None = None,
    notes: str | None = None,
    reported_by: str | None = "BIOQUIMICA EXEMPLO - CRF: 0000",
    content_hash: Any = _UNSET,
    published_at: datetime | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a valid pol-v1 RevisionPayload JSON dict matching hgproxy OpenAPI."""
    obs = released_at.astimezone(UTC).isoformat()
    pub = (published_at or released_at).astimezone(UTC).isoformat()
    default_analytes = [make_analyte_payload()] if category == "laboratory" else []
    return {
        "id": str(result_id or uuid.uuid4()),
        "revision": revision,
        "record": record,
        "admission_id": str(admission_id or uuid.uuid4()),
        "identity_mode": "pol-v1",
        "source_key": source_key,
        "solicitation_id": solicitation_id,
        "item_seq": item_seq,
        "category": category,
        "modality": modality,
        "exam_name": exam_name,
        "service_unit": service_unit,
        "material": material,
        "status": status,
        "origin": origin,
        "order_date": (
            released_at.astimezone(UTC).date().isoformat()
            if order_date is _UNSET
            else order_date
        ),
        "received_at": (
            received_at.astimezone(UTC).isoformat() if received_at is not None else None
        ),
        "released_at": obs,
        "released_at_precision": released_at_precision,
        "first_observed_at": obs,
        "observed_at": obs,
        "published_at": pub,
        "analytes": default_analytes if analytes is _UNSET else analytes,
        "report_text": report_text,
        "diagnostic_impression": diagnostic_impression,
        "notes": notes,
        "reported_by": reported_by,
        "content_hash": ("a" * 64) if content_hash is _UNSET else content_hash,
        **extra,
    }


def make_pol_feed_change(
    *,
    record: str,
    sequence: int,
    change_type: str,
    released_at: datetime = RELEASED_AT,
    revision: int = 1,
    result_id: uuid.UUID | None = None,
    published_at: datetime | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a valid pol-v1 ChangeEvent JSON dict."""
    rid = result_id or uuid.uuid4()
    pub = published_at or released_at
    return {
        "id": str(uuid.uuid4()),
        "sequence": sequence,
        "change_type": change_type,
        "result_id": str(rid),
        "revision": revision,
        "published_at": pub.astimezone(UTC).isoformat(),
        "result": make_pol_revision_payload(
            record=record,
            released_at=released_at,
            revision=revision,
            result_id=rid,
            published_at=pub,
            **extra,
        ),
    }


def make_snapshot_payload(
    *,
    record: str,
    results: list[dict[str, Any]],
    next_cursor: str | None = None,
    changes_cursor: str | None = "cur-changes-1",
    count: int | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a ResultPage JSON payload matching hgproxy OpenAPI."""
    return {
        "count": len(results) if count is None else count,
        "results": results,
        "next_cursor": next_cursor,
        "changes_cursor": changes_cursor,
        "meta": meta or make_meta_payload(record=record),
    }


def make_feed_payload(
    *,
    record: str,
    changes: list[dict[str, Any]],
    next_cursor: str | None,
    has_more: bool,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a ChangePage JSON payload matching hgproxy OpenAPI."""
    return {
        "changes": changes,
        "next_cursor": next_cursor,
        "has_more": has_more,
        "meta": meta or make_meta_payload(record=record),
    }


def rev_item(
    rec: str,
    name: str,
    val: str,
    at: datetime,
    rid: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Concise revision payload builder for bootstrap tests."""
    return make_revision_payload(
        record=rec, exam_name=name, value_text=val, released_at=at, result_id=rid
    )


def snap_page(
    rec: str,
    results: list[dict[str, Any]] | None = None,
    *,
    next_cursor: str | None = None,
    changes_cursor: str = "cur-cut",
    count: int | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Concise snapshot payload builder for bootstrap tests."""
    return make_snapshot_payload(
        record=rec,
        results=results or [],
        next_cursor=next_cursor,
        changes_cursor=changes_cursor,
        count=count,
        meta=meta,
    )


def make_feed_change(
    *,
    record: str,
    sequence: int,
    change_type: str,
    exam_name: str,
    value_text: str,
    released_at: datetime,
    revision: int = 1,
    result_id: uuid.UUID | None = None,
    published_at: datetime | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a valid ChangeEvent JSON dict matching hgproxy OpenAPI."""
    rid = result_id or uuid.uuid4()
    pub = published_at or released_at
    return {
        "id": str(uuid.uuid4()),
        "sequence": sequence,
        "change_type": change_type,
        "result_id": str(rid),
        "revision": revision,
        "published_at": pub.astimezone(UTC).isoformat(),
        "result": make_revision_payload(
            record=record,
            exam_name=exam_name,
            value_text=value_text,
            released_at=released_at,
            revision=revision,
            result_id=rid,
            published_at=pub,
            **extra,
        ),
    }


def bootstrap_ready_context(
    patient: Patient,
    record: str,
    boundary: datetime,
    *,
    items: list[dict[str, Any]] | None = None,
    changes_cursor: str = "cur-0",
) -> Any:
    """Bootstrap a patient context to READY phase for S3 tests."""
    from apps.labresults.contracts import HgproxyClientConfig
    from apps.labresults.services.bootstrap import bootstrap_patient_context
    from apps.labresults.services.client import HgproxyLaboratoryClient
    from apps.labresults.services.selection import select_inpatient_contexts

    cfg = HgproxyClientConfig(
        base_url="https://hgproxy.internal",
        api_key="test-key",
        attempts=2,
        max_pages_per_patient=50,
    )
    ctx = select_inpatient_contexts(patient_id=patient.pk).selected[0]
    meta = make_meta_payload(
        record=record,
        data_state="available",
        covered_from=boundary - timedelta(hours=1),
        covered_before=boundary + timedelta(minutes=10),
    )
    snap = snap_page(record, items or [], changes_cursor=changes_cursor, meta=meta)
    client = HgproxyLaboratoryClient(
        cfg, transport=FakeHttpTransport(lambda *_: json_response(snap))
    )
    outcome = bootstrap_patient_context(client, ctx)
    assert outcome.status in ("imported", "empty_ready"), outcome
    return ctx


def fc(
    rec: str,
    seq: int,
    typ: str,
    name: str,
    val: str,
    at: datetime,
    *,
    rev: int = 1,
    rid: uuid.UUID | None = None,
    pub: datetime | None = None,
) -> dict[str, Any]:
    """Concise ChangeEvent builder for command tests."""
    return make_feed_change(
        record=rec,
        sequence=seq,
        change_type=typ,
        exam_name=name,
        value_text=val,
        released_at=at,
        revision=rev,
        result_id=rid,
        published_at=pub,
    )


def _build_command_browser_responder(
    record: str,
    released_at: datetime,
    glicose_id: uuid.UUID,
    potassio_id: uuid.UUID,
    creatinina_id: uuid.UUID,
    stage: dict[str, str],
) -> Callable[[str, Mapping[str, str], float], HttpResponse]:
    r0, r2 = released_at - timedelta(hours=4), released_at + timedelta(hours=2)
    boot = snap_page(
        record,
        [
            rev_item(record, "Ureia", "18-omitida", r0),
            rev_item(record, "Glicose", "98", released_at, glicose_id),
            rev_item(record, "Potássio", "4.1", released_at, potassio_id),
        ],
        changes_cursor="cur-cmd-b0",
    )
    enrich = snap_page(
        record,
        [rev_item(record, "Creatinina", "1.1", r2, creatinina_id)],
        changes_cursor="cur-cmd-enrich",
    )
    inc1 = make_feed_payload(
        record=record,
        has_more=False,
        next_cursor="cur-cmd-b1",
        changes=[fc(record, 1, "created", "Creatinina", "1.1", r2, rid=creatinina_id)],
    )
    inc2 = make_feed_payload(
        record=record,
        has_more=False,
        next_cursor="cur-cmd-b2",
        changes=[
            fc(
                record,
                2,
                "updated",
                "Glicose",
                "112",
                released_at,
                rev=2,
                rid=glicose_id,
                pub=released_at + timedelta(minutes=25),
            )
        ],
    )

    def responder(
        url: str, _headers: Mapping[str, str], _timeout: float
    ) -> HttpResponse:
        if stage["step"] == "boot":
            return json_response(boot)
        if stage["step"] == "new_release":
            return json_response(enrich if "/laboratory-results" in url else inc1)
        return json_response(inc2)

    return responder
