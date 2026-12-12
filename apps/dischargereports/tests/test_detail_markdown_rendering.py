"""Integration tests for Markdown rendering on the discharge report detail page."""

import re
from datetime import date

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.dischargereports.models import DischargeReport
from apps.patients.models import Patient

User = get_user_model()


class DischargeReportDetailMarkdownRenderingTests(TestCase):
    """Verify ``dischargereport_detail.html`` renders medical fields with ``|markdown``."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="detailmd_doctor",
            email="detailmd@example.com",
            password="testpass123",
            profession_type=User.MEDICAL_DOCTOR,
            password_change_required=False,
            terms_accepted=True,
        )
        cls.patient = Patient.objects.create(
            name="Paciente Markdown",
            birthday=date(1988, 3, 15),
            gender=Patient.GenderChoices.FEMALE,
            created_by=cls.user,
            updated_by=cls.user,
        )

    def setUp(self):
        self.client = Client()
        self.client.login(username="detailmd_doctor", password="testpass123")

    def _create_report(self, **field_overrides) -> DischargeReport:
        defaults = {
            "patient": self.patient,
            "created_by": self.user,
            "updated_by": self.user,
            "event_datetime": timezone.now(),
            "admission_date": date(2024, 5, 1),
            "discharge_date": date(2024, 5, 5),
            "medical_specialty": "Clínica Médica",
            "problems_and_diagnosis": "- HAS",
            "admission_history": "Admitido por dor torácica.",
            "exams_list": "- ECG normal",
            "procedures_list": "1. Acesso venoso",
            "inpatient_medical_history": "Evolução estável.",
            "discharge_status": "Alta em bom estado.",
            "discharge_recommendations": "- Retorno ambulatorial",
        }
        defaults.update(field_overrides)
        return DischargeReport.objects.create(**defaults)

    def _get_detail_html(self, report: DischargeReport) -> str:
        url = reverse(
            "apps.dischargereports:dischargereport_detail",
            kwargs={"pk": report.pk},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    @staticmethod
    def _extract_markdown_sections(html: str) -> list[str]:
        return re.findall(
            r'<div class="markdown-content">(.*?)</div>',
            html,
            flags=re.DOTALL,
        )

    def test_detail_renders_all_seven_medical_fields_inside_markdown_content(self):
        report = self._create_report(
            problems_and_diagnosis="- **HAS** compensada\n- DM2",
            admission_history="### Motivo\nDor abdominal",
            exams_list="1. Hemograma\n2. Ureia",
            procedures_list="- Paracentese diagnóstica",
            inpatient_medical_history="Boa resposta clínica.\n\n### Conduta\nManter analgesia",
            discharge_status="Paciente **afebril** e estável.",
            discharge_recommendations="1. Dipirona se dor\n2. Retorno em 7 dias",
        )

        html = self._get_detail_html(report)
        sections = self._extract_markdown_sections(html)

        self.assertEqual(len(sections), 7)
        joined = "\n".join(sections)
        self.assertIn("<strong>HAS</strong>", joined)
        self.assertIn("<h3>Motivo</h3>", joined)
        self.assertIn("<ol>", joined)
        self.assertIn("<ul>", joined)
        self.assertIn("<h3>Conduta</h3>", joined)
        self.assertIn("<strong>afebril</strong>", joined)
        self.assertIn("<li>Retorno em 7 dias</li>", joined)
        self.assertNotIn("### Conduta", joined)

    def test_detail_sanitizes_xss_payloads_in_markdown_fields(self):
        report = self._create_report(
            problems_and_diagnosis=(
                '- HAS <script>alert("xss")</script>\n'
                "- [Link suspeito](javascript:alert(1))\n"
                '- <img src="x" onerror="alert(1)">'
            ),
            inpatient_medical_history="Texto seguro <script>evil()</script> fim.",
        )

        html = self._get_detail_html(report)
        sections = self._extract_markdown_sections(html)
        self.assertEqual(len(sections), 7)
        joined = "\n".join(sections)

        self.assertNotIn("<script>", joined)
        self.assertNotIn("</script>", joined)
        self.assertNotIn("javascript:", joined)
        self.assertNotIn("onerror=", joined)
        self.assertIn("HAS", joined)
        self.assertIn("Texto seguro", joined)

    def test_detail_preserves_copy_text_and_action_buttons(self):
        report = self._create_report(
            problems_and_diagnosis="- HAS\n- DM2",
            inpatient_medical_history="### Conduta\nAlta hospitalar",
        )

        html = self._get_detail_html(report)

        self.assertIn("copy-content-btn", html)
        self.assertIn("pdf-download-btn", html)
        self.assertIn("PROBLEMAS E DIAGNÓSTICOS:", html)
        self.assertIn("### Conduta", html)
