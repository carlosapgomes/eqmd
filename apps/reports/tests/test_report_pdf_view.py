"""
Tests for report PDF download view.
"""

import io
from datetime import date

import pypdf
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import EqmdCustomUser
from apps.patients.models import Patient
from apps.reports.models import Report
from apps.reports.services.renderer import PAGE_BREAK_TOKEN


class ReportPDFViewTests(TestCase):
    """Tests for report PDF download view."""

    def setUp(self):
        """Set up test users, patient, and report."""
        self.doctor = EqmdCustomUser.objects.create_user(
            username="doctor",
            email="doctor@test.com",
            password="testpass123",
            profession_type=EqmdCustomUser.MEDICAL_DOCTOR,
            password_change_required=False,
            terms_accepted=True,
            first_name="Dr.",
            last_name="Smith",
        )
        self.other_user = EqmdCustomUser.objects.create_user(
            username="otheruser",
            email="other@test.com",
            password="testpass123",
            password_change_required=False,
            terms_accepted=True,
        )

        self.patient = Patient.objects.create(
            name="Test Patient",
            birthday=date(1990, 1, 1),
            gender=Patient.GenderChoices.MALE,
            created_by=self.doctor,
            updated_by=self.doctor,
            current_record_number="REC12345",
        )

        self.report = Report.objects.create(
            patient=self.patient,
            created_by=self.doctor,
            updated_by=self.doctor,
            description="Test Report",
            content="# Test Report\n\nPatient: Test Patient\nRecord: REC12345",
            document_date=date(2024, 1, 15),
            title="Test Report",
        )

    def test_report_pdf_requires_login(self):
        """PDF download view requires authentication."""
        url = reverse("reports:report_pdf", kwargs={"pk": self.report.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("/accounts/login/"))

    def test_report_pdf_requires_access(self):
        """PDF download view allows authenticated users to access."""
        self.client.login(username="otheruser", password="testpass123")
        url = reverse("reports:report_pdf", kwargs={"pk": self.report.pk})
        response = self.client.get(url)
        # Authenticated users can access all patients
        self.assertEqual(response.status_code, 200)

    def test_report_pdf_returns_pdf_content_type(self):
        """PDF download view returns PDF content type."""
        self.client.login(username="doctor", password="testpass123")
        url = reverse("reports:report_pdf", kwargs={"pk": self.report.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")

    def test_report_pdf_returns_attachment_disposition(self):
        """PDF download view returns as attachment with safe filename."""
        self.client.login(username="doctor", password="testpass123")
        url = reverse("reports:report_pdf", kwargs={"pk": self.report.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        disposition = response.get("Content-Disposition", "")
        self.assertIn("attachment", disposition)
        self.assertIn(".pdf", disposition)

    def test_report_pdf_content_not_empty(self):
        """PDF download view returns non-empty PDF content."""
        self.client.login(username="doctor", password="testpass123")
        url = reverse("reports:report_pdf", kwargs={"pk": self.report.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.content), 0)

    def test_report_pdf_renders_trimmed_title_before_body_and_sets_metadata(self):
        """Trimmed report title appears before Markdown body and matches /Title metadata."""
        report = Report.objects.create(
            patient=self.patient,
            created_by=self.doctor,
            updated_by=self.doctor,
            description="Relatório Clínico",
            content="# Seção Principal\n\nCorpo único do relatório.",
            document_date=date(2024, 1, 15),
            title="  Relatório Clínico  ",
        )
        self.client.login(username="doctor", password="testpass123")
        url = reverse("reports:report_pdf", kwargs={"pk": report.pk})
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        reader = pypdf.PdfReader(io.BytesIO(response.content))
        page_text = reader.pages[0].extract_text() or ""

        self.assertIn("Relatório Clínico", page_text)
        self.assertIn("Seção Principal", page_text)
        self.assertIn("Corpo único do relatório.", page_text)
        self.assertLess(
            page_text.index("Relatório Clínico"),
            page_text.index("Seção Principal"),
        )
        self.assertLess(
            page_text.index("Seção Principal"),
            page_text.index("Corpo único do relatório."),
        )
        self.assertEqual(reader.metadata.get("/Title"), "Relatório Clínico")

    def test_report_pdf_omits_blank_and_whitespace_titles(self):
        """Blank or whitespace-only report titles keep /Title empty and render content, page breaks, and signature."""
        for blank_title in ("", "   \n\t  "):
            with self.subTest(blank_title=blank_title):
                report = Report.objects.create(
                    patient=self.patient,
                    created_by=self.doctor,
                    updated_by=self.doctor,
                    description="Sem título",
                    content=(
                        "## Primeira Página\n\nTexto página um."
                        + PAGE_BREAK_TOKEN
                        + "## Segunda Página\n\nTexto página dois."
                    ),
                    document_date=date(2024, 1, 15),
                    title=blank_title,
                )
                self.client.login(username="doctor", password="testpass123")
                url = reverse("reports:report_pdf", kwargs={"pk": report.pk})
                response = self.client.get(url)

                self.assertEqual(response.status_code, 200)
                reader = pypdf.PdfReader(io.BytesIO(response.content))
                full_text = "\n".join(
                    page.extract_text() or "" for page in reader.pages
                )

                self.assertEqual(reader.metadata.get("/Title"), "")
                self.assertGreaterEqual(len(reader.pages), 2)
                self.assertIn("Texto página um.", full_text)
                self.assertIn("Texto página dois.", full_text)
                self.assertIn("Assinatura", full_text)

    def test_report_pdf_escapes_xml_special_characters_and_tags_in_title(self):
        """XML special characters and tag-like titles render literally without error and stay unescaped in /Title."""
        titles = [
            "Cirurgia Cabeça & Pescoço < 24h",
            "<b>Avaliação</b> \"urgente\" & 'controle'",
        ]
        for raw_title in titles:
            with self.subTest(raw_title=raw_title):
                report = Report.objects.create(
                    patient=self.patient,
                    created_by=self.doctor,
                    updated_by=self.doctor,
                    description="Título especial",
                    content="Conteúdo após título.",
                    document_date=date(2024, 1, 15),
                    title=raw_title,
                )
                self.client.login(username="doctor", password="testpass123")
                url = reverse("reports:report_pdf", kwargs={"pk": report.pk})
                response = self.client.get(url)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "application/pdf")
                disposition = response.get("Content-Disposition", "")
                self.assertIn("Relatorio_Test Patient_20240115.pdf", disposition)

                reader = pypdf.PdfReader(io.BytesIO(response.content))
                page_text = reader.pages[0].extract_text() or ""

                self.assertIn(raw_title, page_text)
                self.assertEqual(reader.metadata.get("/Title"), raw_title)
                for entity in ("&amp;", "&lt;", "&gt;", "&quot;", "&#x27;"):
                    self.assertNotIn(entity, reader.metadata.get("/Title"))
