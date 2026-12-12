"""Tests for prefilling discharge report creation from the latest DailyNote."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.dailynotes.models import DailyNote
from apps.dischargereports.models import DischargeReport
from apps.dischargereports.services.evolution_prefill import build_evolution_prefill
from apps.patients.models import Patient, PatientAdmission

User = get_user_model()


class EvolutionPrefillServiceTests(TestCase):
    """Unit and queryset tests for ``build_evolution_prefill``."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user(
            username="prefill_doctor",
            email="prefill_doctor@example.com",
            password="testpass123",
            profession_type=User.MEDICAL_DOCTOR,
            password_change_required=False,
            terms_accepted=True,
        )
        cls.patient = Patient.objects.create(
            name="Prefill Patient",
            birthday=date(1985, 5, 20),
            gender=Patient.GenderChoices.FEMALE,
            status=Patient.Status.INPATIENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )

    def _make_note(
        self,
        *,
        content: str,
        event_datetime: datetime | None = None,
        is_draft: bool = False,
        bot: str = "",
        note_id: UUID | None = None,
    ) -> DailyNote:
        kwargs = {
            "patient": self.patient,
            "event_datetime": event_datetime or timezone.now(),
            "content": content,
            "is_draft": is_draft,
            "draft_created_by_bot": bot,
            "created_by": self.doctor,
            "updated_by": self.doctor,
        }
        if note_id is not None:
            kwargs["id"] = note_id
        return DailyNote.objects.create(**kwargs)

    def test_returns_none_when_no_daily_notes_exist(self):
        self.assertIsNone(build_evolution_prefill(self.patient))

    def test_returns_none_when_latest_published_note_is_blank(self):
        self._make_note(content="   \n\t\n  ")
        self.assertIsNone(build_evolution_prefill(self.patient))

    def test_ignores_human_drafts_bot_drafts_and_soft_deleted_notes(self):
        older_time = timezone.now() - timedelta(hours=4)
        published = self._make_note(
            content="Evolução publicada válida.",
            event_datetime=older_time,
        )
        self._make_note(
            content="Rascunho humano mais recente.",
            event_datetime=older_time + timedelta(hours=1),
            is_draft=True,
        )
        self._make_note(
            content="Rascunho de bot mais recente.",
            event_datetime=older_time + timedelta(hours=2),
            is_draft=True,
            bot="bot-assistant",
        )
        deleted = self._make_note(
            content="Nota excluída mais recente.",
            event_datetime=older_time + timedelta(hours=3),
        )
        deleted.delete()

        prefill = build_evolution_prefill(self.patient)

        self.assertIsNotNone(prefill)
        self.assertEqual(
            prefill.inpatient_medical_history, "Evolução publicada válida."
        )
        self.assertEqual(prefill.source_datetime, published.event_datetime)

    def test_tie_breaks_by_created_at_and_pk_descending(self):
        same_event_dt = timezone.now() - timedelta(hours=2)
        first = self._make_note(
            content="Primeira nota",
            event_datetime=same_event_dt,
            note_id=UUID("00000000-0000-0000-0000-000000000001"),
        )
        second = self._make_note(
            content="Segunda nota (created_at maior)",
            event_datetime=same_event_dt,
            note_id=UUID("00000000-0000-0000-0000-000000000002"),
        )
        DailyNote.objects.filter(pk=first.pk).update(
            created_at=same_event_dt - timedelta(minutes=10)
        )
        DailyNote.objects.filter(pk=second.pk).update(
            created_at=same_event_dt - timedelta(minutes=5)
        )

        prefill = build_evolution_prefill(self.patient)
        self.assertEqual(
            prefill.inpatient_medical_history, "Segunda nota (created_at maior)"
        )

        # Now force equal created_at so -pk breaks the tie deterministically.
        DailyNote.objects.filter(pk__in=[first.pk, second.pk]).update(
            created_at=same_event_dt
        )
        third = self._make_note(
            content="Terceira nota (pk maior)",
            event_datetime=same_event_dt,
            note_id=UUID("ffffffff-ffff-ffff-ffff-ffffffffffff"),
        )
        DailyNote.objects.filter(pk=third.pk).update(created_at=same_event_dt)

        prefill = build_evolution_prefill(self.patient)
        self.assertEqual(prefill.inpatient_medical_history, "Terceira nota (pk maior)")

    def test_decomposes_sections_and_keeps_conduta_in_history(self):
        event_dt = datetime(2026, 6, 15, 17, 30, tzinfo=UTC)
        self._make_note(
            event_datetime=event_dt,
            content=(
                "Paciente em bom estado geral.\n\n"
                "### Lista de Problemas\n"
                "- Pneumonia comunitária\n"
                "Hipertensão arterial\n\n"
                "### Exames\n"
                "Hemograma normal\n"
                "1. RX tórax em melhora\n\n"
                "### Conduta\n"
                "Manter antibioticoterapia"
            ),
        )

        prefill = build_evolution_prefill(self.patient)

        self.assertIsNotNone(prefill)
        self.assertEqual(
            prefill.problems_and_diagnosis,
            "- Pneumonia comunitária\n- Hipertensão arterial",
        )
        self.assertEqual(
            prefill.exams_list,
            "- Hemograma normal\n1. RX tórax em melhora",
        )
        self.assertEqual(
            prefill.inpatient_medical_history,
            "Paciente em bom estado geral.\n### Conduta\nManter antibioticoterapia",
        )
        self.assertEqual(prefill.source_datetime, event_dt)

    def test_without_recognized_markers_goes_entirely_to_inpatient_history(self):
        content = "Evolução clínica sem cabeçalhos de lista.\n### Conduta\nAlta."
        self._make_note(content=content)

        prefill = build_evolution_prefill(self.patient)

        self.assertIsNotNone(prefill)
        self.assertEqual(prefill.problems_and_diagnosis, "")
        self.assertEqual(prefill.exams_list, "")
        self.assertEqual(prefill.inpatient_medical_history, content)
        self.assertEqual(
            prefill.to_initial_dict(),
            {"inpatient_medical_history": content},
        )

    def test_normalizes_unmarked_lines_and_preserves_existing_markers(self):
        self._make_note(
            content=(
                "### Lista de Problemas\n"
                "- Já com hífen\n"
                "* Já com asterisco\n"
                "+ Já com mais\n"
                "• Já com bullet unicode\n"
                "1. Ordenado com ponto\n"
                "2) Ordenado com parêntese\n"
                "  - Subitem indentado\n\n"
                "Linha simples sem marcador"
            )
        )

        prefill = build_evolution_prefill(self.patient)

        self.assertEqual(
            prefill.problems_and_diagnosis,
            "- Já com hífen\n"
            "* Já com asterisco\n"
            "+ Já com mais\n"
            "• Já com bullet unicode\n"
            "1. Ordenado com ponto\n"
            "2) Ordenado com parêntese\n"
            "  - Subitem indentado\n\n"
            "- Linha simples sem marcador",
        )


class DischargeReportCreateEvolutionPrefillViewTests(TestCase):
    """View and template integration tests for discharge report prefill."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user(
            username="prefill_view_doctor",
            email="prefill_view_doctor@example.com",
            password="testpass123",
            profession_type=User.MEDICAL_DOCTOR,
            password_change_required=False,
            terms_accepted=True,
        )
        cls.patient = Patient.objects.create(
            name="View Prefill Patient",
            birthday=date(1980, 3, 10),
            gender=Patient.GenderChoices.MALE,
            status=Patient.Status.INPATIENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )
        cls.admission = PatientAdmission.objects.create(
            patient=cls.patient,
            admission_datetime=timezone.now() - timedelta(days=4),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )

    def setUp(self):
        self.client = Client()
        self.client.login(username="prefill_view_doctor", password="testpass123")
        self.create_url = reverse(
            "apps.dischargereports:patient_dischargereport_create",
            kwargs={"patient_id": self.patient.pk},
        )

    def test_create_view_prefills_fields_and_renders_local_timestamp_banner(self):
        event_dt = datetime(2026, 6, 15, 17, 30, tzinfo=UTC)
        DailyNote.objects.create(
            patient=self.patient,
            event_datetime=event_dt,
            content=(
                "Evolução diária estável.\n\n"
                "### Lista de Problemas\n"
                "Insuficiência cardíaca\n\n"
                "### Exames\n"
                "- Ecocardiograma FE 45%\n\n"
                "### Conduta\n"
                "Otimizar diurético"
            ),
            created_by=self.doctor,
            updated_by=self.doctor,
        )

        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(
            form.initial["problems_and_diagnosis"], "- Insuficiência cardíaca"
        )
        self.assertEqual(form.initial["exams_list"], "- Ecocardiograma FE 45%")
        self.assertEqual(
            form.initial["inpatient_medical_history"],
            "Evolução diária estável.\n### Conduta\nOtimizar diurético",
        )
        # Existing admission/discharge/event_datetime defaults stay populated.
        self.assertTrue(form.fields["event_datetime"].initial)
        self.assertEqual(
            form.fields["admission_date"].initial,
            self.admission.admission_datetime.date().strftime("%Y-%m-%d"),
        )
        self.assertTrue(form.fields["discharge_date"].initial)

        expected_ts = timezone.localtime(event_dt).strftime("%d/%m/%Y %H:%M")
        self.assertContains(response, '<div class="alert alert-info" role="alert">')
        self.assertContains(
            response,
            f"Campos pré-preenchidos a partir da última evolução de {expected_ts}. "
            "Revise o conteúdo antes de salvar.",
        )

    def test_create_view_without_published_evolution_omits_banner(self):
        DailyNote.objects.create(
            patient=self.patient,
            event_datetime=timezone.now(),
            content="Rascunho não publicado",
            is_draft=True,
            created_by=self.doctor,
            updated_by=self.doctor,
        )

        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertNotIn("problems_and_diagnosis", form.initial)
        self.assertNotIn("exams_list", form.initial)
        self.assertNotIn("inpatient_medical_history", form.initial)
        self.assertNotContains(response, "Campos pré-preenchidos")
        self.assertNotContains(response, "Revise o conteúdo antes de salvar.")

    def test_invalid_post_preserves_submitted_edits(self):
        DailyNote.objects.create(
            patient=self.patient,
            event_datetime=timezone.now(),
            content=(
                "### Lista de Problemas\n"
                "Problema da evolução\n\n"
                "### Exames\n"
                "Exame da evolução\n\n"
                "Texto da evolução"
            ),
            created_by=self.doctor,
            updated_by=self.doctor,
        )

        response = self.client.post(
            self.create_url,
            {
                "event_datetime": timezone.now().strftime("%Y-%m-%dT%H:%M"),
                "admission_date": "2026-06-20",
                "discharge_date": "2026-06-10",  # Invalid: admission after discharge
                "medical_specialty": "Clínica Médica",
                "admission_history": "Admissão editada",
                "problems_and_diagnosis": "Problema editado pelo usuário",
                "exams_list": "Exame editado pelo usuário",
                "procedures_list": "",
                "inpatient_medical_history": "Histórico editado pelo usuário",
                "discharge_status": "Estável",
                "discharge_recommendations": "Retorno",
                "save_draft": "1",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Problema editado pelo usuário")
        self.assertContains(response, "Exame editado pelo usuário")
        self.assertContains(response, "Histórico editado pelo usuário")
        self.assertNotContains(response, "Problema da evolução")
        self.assertNotContains(response, "Exame da evolução")
        self.assertNotContains(response, "Texto da evolução")

    def test_duplicate_view_ignores_and_does_not_query_daily_notes(self):
        DailyNote.objects.create(
            patient=self.patient,
            event_datetime=timezone.now(),
            content="### Lista de Problemas\nDa evolução mais recente",
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        source = DischargeReport.objects.create(
            patient=self.patient,
            event_datetime=timezone.now() - timedelta(days=2),
            description="Relatório de Alta",
            admission_date=date(2026, 6, 1),
            discharge_date=date(2026, 6, 5),
            medical_specialty="Cardiologia",
            problems_and_diagnosis="Diagnóstico do relatório origem",
            exams_list="Exame do relatório origem",
            inpatient_medical_history="História do relatório origem",
            is_draft=False,
            finalized_at=timezone.now() - timedelta(days=2),
            finalized_by=self.doctor,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        dup_url = reverse(
            "apps.dischargereports:dischargereport_duplicate",
            kwargs={"pk": source.pk},
        )

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(dup_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Diagnóstico do relatório origem")
        self.assertNotContains(response, "Da evolução mais recente")
        self.assertNotContains(response, "Campos pré-preenchidos")
        dailynote_queries = [
            q["sql"] for q in queries if "dailynotes_dailynote" in q["sql"]
        ]
        self.assertEqual(dailynote_queries, [])
