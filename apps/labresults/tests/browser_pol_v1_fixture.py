"""Pol-v1 stage helpers for the browser rehearsal fixture."""

import json
import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import (
    HgproxyClientConfig,
    JsonDict,
    SelectedPatientContext,
)
from apps.labresults.models import LaboratoryRelease, LaboratoryReleaseEvent
from apps.labresults.models.releases import compute_group_key
from apps.labresults.services.bootstrap import bootstrap_patient_context
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.services.selection import select_inpatient_contexts
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    FakeHttpTransport,
    json_response,
    make_analyte_payload,
    make_feed_payload,
    make_pol_feed_change,
    make_pol_revision_payload,
    make_snapshot_payload,
)
from apps.patients.models import Patient

BROWSER_TRANSPORT_RECORD = "777"
FAKE_CLIENT_CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="browser-synthetic-key",
    attempts=1,
    max_pages_per_patient=20,
)
_ANALYTE_SPEC: tuple[tuple[str, str, str, str | None, str, str, int], ...] = (
    ("Sódio", "Na", "138", "mEq/L", "135 - 145", "eletrolitos", 1),
    ("Hemoglobina", "Hb", "11,4", "g/dL", "13,0 - 17,0", "hemograma", 1),
    ("Hematócrito", "Ht", "34,2", "%", "38,0 - 50,0", "hemograma", 2),
    ("Creatinina", "Cr", "1,1", "mg/dL", "0,7 - 1,3", "funcao_renal", 1),
    ("PCR", "PCR", "12", None, "< 5", "outros", 1),
)
_FALLBACK_REPORT = 'Cultura parcial negativa.\n<script>alert("xss")</script> & estéril'
_IMG_REV2_REPORT = (
    "ACHADOS REV 2: Pequeno derrame pleural à direita.\n<b>laudo completo</b>"
)


@dataclass(frozen=True)
class _PolStageIds:
    lab_struct_id: uuid.UUID
    lab_fallback_id: uuid.UUID
    img_id: uuid.UUID


@dataclass(frozen=True)
class _PolStageMoments:
    lab_moment: datetime
    img_initial_at: datetime
    img_refined_at: datetime
    received_at: datetime
    pub_at: datetime


def _format_local_instant(moment: datetime) -> str:
    local = timezone.localtime(moment)
    text = local.strftime("%d/%m/%Y %H:%M")
    if local.second or local.microsecond:
        text += local.strftime(":%S")
    if local.microsecond:
        text += f".{local.microsecond:06d}"
    return text


def _build_analytes(hb_value: str = "11,4") -> list[JsonDict]:
    return [
        cast(
            JsonDict,
            make_analyte_payload(
                name=name,
                short_name=short_name,
                value_text=hb_value if name == "Hemoglobina" else value_text,
                unit=unit,
                reference_range=reference_range,
                group=group,
                order=order,
            ),
        )
        for name, short_name, value_text, unit, reference_range, group, order in _ANALYTE_SPEC
    ]


def _lab_struct_fields(
    moments: _PolStageMoments,
    analytes: list[JsonDict],
    *,
    report_text: str,
    content_hash: str,
) -> JsonDict:
    return {
        "exam_name": "HEMOGRAMA COMPLETO",
        "source_key": "90007001_1",
        "solicitation_id": "90007001",
        "item_seq": 1,
        "service_unit": "BANCADA HEMATOLOGIA",
        "received_at": moments.received_at,
        "released_at": moments.lab_moment,
        "released_at_precision": "date",
        "reported_by": "BIOQUIMICA EXEMPLO - CRF: 1234",
        "notes": "Amostra sem hemólise.",
        "report_text": report_text,
        "analytes": analytes,
        "content_hash": content_hash,
    }


def _imaging_fields(
    moments: _PolStageMoments,
    *,
    released_at: datetime,
    impression: str,
    report_text: str,
    content_hash: str,
) -> JsonDict:
    return {
        "category": "imaging",
        "modality": "ct",
        "exam_name": "TOMOGRAFIA DE TÓRAX",
        "source_key": "80001001_1",
        "solicitation_id": "80001001",
        "item_seq": 1,
        "service_unit": "TOMOGRAFIA",
        "material": None,
        "received_at": moments.received_at,
        "released_at": released_at,
        "released_at_precision": "minute",
        "analytes": [],
        "diagnostic_impression": impression,
        "notes": "Exame sem contraste.",
        "report_text": report_text,
        "reported_by": "DR. RADIOLOGISTA - CRM 4321",
        "content_hash": content_hash,
    }


def _build_snapshot(
    ids: _PolStageIds, moments: _PolStageMoments, initial_analytes: list[JsonDict]
) -> JsonDict:
    lab_struct = make_pol_revision_payload(
        record=BROWSER_TRANSPORT_RECORD,
        result_id=ids.lab_struct_id,
        **_lab_struct_fields(
            moments,
            initial_analytes,
            report_text="LAUDO ORIGINAL DO HEMOGRAMA",
            content_hash="1" * 64,
        ),
    )
    lab_fallback = make_pol_revision_payload(
        record=BROWSER_TRANSPORT_RECORD,
        result_id=ids.lab_fallback_id,
        exam_name="HEMOCULTURA AERÓBIA",
        source_key="90007001_2",
        solicitation_id="90007001",
        item_seq=2,
        service_unit="MICROBIOLOGIA",
        received_at=moments.received_at,
        released_at=moments.lab_moment,
        released_at_precision="date",
        reported_by=None,
        analytes=[],
        report_text=_FALLBACK_REPORT,
        notes="Nova leitura em 48h.",
        content_hash="2" * 64,
    )
    imaging = make_pol_revision_payload(
        record=BROWSER_TRANSPORT_RECORD,
        result_id=ids.img_id,
        **_imaging_fields(
            moments,
            released_at=moments.img_initial_at,
            impression="Sem derrame pleural (rev 1).",
            report_text="ACHADOS REV 1: Parênquima preservado.",
            content_hash="3" * 64,
        ),
    )
    return cast(
        JsonDict,
        make_snapshot_payload(
            record=BROWSER_TRANSPORT_RECORD,
            results=[lab_struct, lab_fallback, imaging],
            changes_cursor="cur-pol-0",
        ),
    )


def _build_revision_changes(
    ids: _PolStageIds, moments: _PolStageMoments, updated_analytes: list[JsonDict]
) -> list[JsonDict]:
    lab_change = make_pol_feed_change(
        record=BROWSER_TRANSPORT_RECORD,
        sequence=1,
        change_type="updated",
        revision=2,
        result_id=ids.lab_struct_id,
        published_at=moments.pub_at,
        **_lab_struct_fields(
            moments,
            updated_analytes,
            report_text="LAUDO ORIGINAL DO HEMOGRAMA REV 2",
            content_hash="4" * 64,
        ),
    )
    img_change = make_pol_feed_change(
        record=BROWSER_TRANSPORT_RECORD,
        sequence=2,
        change_type="updated",
        revision=2,
        result_id=ids.img_id,
        published_at=moments.pub_at,
        **_imaging_fields(
            moments,
            released_at=moments.img_refined_at,
            impression="Pequeno derrame pleural à direita (rev 2).",
            report_text=_IMG_REV2_REPORT,
            content_hash="5" * 64,
        ),
    )
    return [cast(JsonDict, lab_change), cast(JsonDict, img_change)]


def _sync_pol_bootstrap_and_update(
    pol_ctx: SelectedPatientContext,
    ids: _PolStageIds,
    moments: _PolStageMoments,
    initial_analytes: list[JsonDict],
    updated_analytes: list[JsonDict],
) -> list[JsonDict]:
    snap = _build_snapshot(ids, moments, initial_analytes)
    boot = bootstrap_patient_context(
        HgproxyLaboratoryClient(
            FAKE_CLIENT_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(snap)),
        ),
        pol_ctx,
    )
    if boot.status != "imported":
        raise AssertionError(f"Expected pol-v1 bootstrap imported, got {boot}")
    changes = _build_revision_changes(ids, moments, updated_analytes)
    feed = make_feed_payload(
        record=BROWSER_TRANSPORT_RECORD,
        changes=changes,
        next_cursor="cur-pol-1",
        has_more=False,
    )
    inc = sync_patient_context_incremental(
        HgproxyLaboratoryClient(
            FAKE_CLIENT_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(feed)),
        ),
        pol_ctx,
    )
    if inc.status != "updated":
        raise AssertionError(f"Expected pol-v1 incremental updated, got {inc}")
    return changes


def _replay_and_collect_events(
    pol_ctx: SelectedPatientContext,
    pol_patient: Patient,
    ids: _PolStageIds,
    moments: _PolStageMoments,
    changes: list[JsonDict],
) -> tuple[LaboratoryReleaseEvent, LaboratoryReleaseEvent, str, bool, bool]:
    lab_rel = LaboratoryRelease.objects.get(
        patient=pol_patient,
        group_key=compute_group_key("laboratory", moments.lab_moment),
    )
    img_rel = LaboratoryRelease.objects.get(
        patient=pol_patient,
        group_key=compute_group_key("imaging", moments.img_refined_at, ids.img_id),
    )
    assert lab_rel.last_content_update_at is not None
    assert img_rel.last_content_update_at is not None
    lab_ts = lab_rel.last_content_update_at.isoformat()
    img_ts = img_rel.last_content_update_at.isoformat()
    replay_feed = make_feed_payload(
        record=BROWSER_TRANSPORT_RECORD,
        changes=changes,
        next_cursor="cur-pol-2",
        has_more=False,
    )
    replay = sync_patient_context_incremental(
        HgproxyLaboratoryClient(
            FAKE_CLIENT_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(replay_feed)),
        ),
        pol_ctx,
    )
    lab_rel.refresh_from_db()
    img_rel.refresh_from_db()
    return (
        LaboratoryReleaseEvent.objects.get(release=lab_rel),
        LaboratoryReleaseEvent.objects.get(release=img_rel),
        replay.status,
        lab_rel.last_content_update_at.isoformat() == lab_ts,
        img_rel.last_content_update_at.isoformat() == img_ts,
    )


def _build_stage_payload(
    live_server_url: str,
    pol_patient: Patient,
    moments: _PolStageMoments,
    updated_analytes: list[JsonDict],
    event_data: tuple[LaboratoryReleaseEvent, LaboratoryReleaseEvent, str, bool, bool],
) -> JsonDict:
    lab_event, img_event, replay_status, lab_unchanged, img_unchanged = event_data
    local_received = _format_local_instant(moments.received_at)
    return {
        "timeline_url": f"{live_server_url}/patients/{pol_patient.pk}/timeline/",
        "lab_event_pk": str(lab_event.pk),
        "img_event_pk": str(img_event.pk),
        "replay_status": replay_status,
        "lab_ts_unchanged": lab_unchanged,
        "img_ts_unchanged": img_unchanged,
        "lab_header_local": timezone.localtime(moments.lab_moment).strftime("%d/%m/%Y"),
        "img_header_local": _format_local_instant(moments.img_refined_at),
        "received_local": local_received,
        "lab_old_hb": "11,4 g/dL",
        "lab_new_hb": "12,8 g/dL",
        "img_old_impression": "Sem derrame pleural (rev 1).",
        "img_new_impression": "Pequeno derrame pleural à direita (rev 2).",
        "lab_exams": [
            {
                "exam_name": "HEMOGRAMA COMPLETO",
                "solicitation_id": "90007001",
                "item_seq": 1,
                "analytes": updated_analytes,
                "notes": "Amostra sem hemólise.",
                "report_text": "LAUDO ORIGINAL DO HEMOGRAMA REV 2",
            },
            {
                "exam_name": "HEMOCULTURA AERÓBIA",
                "solicitation_id": "90007001",
                "item_seq": 2,
                "analytes": [],
                "notes": "Nova leitura em 48h.",
                "report_text": _FALLBACK_REPORT,
            },
        ],
        "img_exam": {
            "category": "imaging",
            "modality": "ct",
            "exam_name": "TOMOGRAFIA DE TÓRAX",
            "received_at_display": local_received,
            "diagnostic_impression": "Pequeno derrame pleural à direita (rev 2).",
            "notes": "Exame sem contraste.",
            "report_text": _IMG_REV2_REPORT,
            "reported_by": "DR. RADIOLOGISTA - CRM 4321",
        },
    }


def _write_atomic_json(path: str, payload: Mapping[str, object]) -> None:
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.replace(tmp_path, path)


def materialize_pol_v1_stage(
    doctor: EqmdCustomUser,
    live_server_url: str,
    done_json: str,
) -> None:
    """Materialize pol-v1 lab, imaging, date-precision, and rev+1 stages."""
    from apps.labresults.tests.helpers import make_admitted_patient

    pol_patient, _ = make_admitted_patient(
        doctor,
        name="Paciente Pol V1 Browser",
        record_number="00777",
        admission_datetime=RELEASED_AT - timedelta(days=2),
    )
    pol_ctx = select_inpatient_contexts(patient_id=pol_patient.pk).selected[0]
    img_initial_at = RELEASED_AT + timedelta(hours=1)
    img_refined_at = img_initial_at + timedelta(minutes=15)
    moments = _PolStageMoments(
        lab_moment=timezone.localtime(RELEASED_AT).replace(
            hour=0, minute=0, second=0, microsecond=0
        ),
        img_initial_at=img_initial_at,
        img_refined_at=img_refined_at,
        received_at=RELEASED_AT - timedelta(hours=3),
        pub_at=img_refined_at + timedelta(minutes=5),
    )
    ids = _PolStageIds(uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    initial_analytes = _build_analytes("11,4")
    updated_analytes = _build_analytes("12,8")
    changes = _sync_pol_bootstrap_and_update(
        pol_ctx, ids, moments, initial_analytes, updated_analytes
    )
    event_data = _replay_and_collect_events(pol_ctx, pol_patient, ids, moments, changes)
    payload = _build_stage_payload(
        live_server_url, pol_patient, moments, updated_analytes, event_data
    )
    _write_atomic_json(done_json, payload)
