"""PDF generator for reports with letterhead, page breaks, and signature section."""

from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import PageBreak, Paragraph, Spacer

from apps.core.services.markdown_pipeline import parse_markdown
from apps.core.services.markdown_pipeline.pdf_renderer import (
    render_markdown_pdf_flowables,
)
from apps.pdfgenerator.services.pdf_generator import HospitalLetterheadGenerator

from ..services.renderer import PAGE_BREAK_TOKEN


class ReportPDFGenerator(HospitalLetterheadGenerator):
    """PDF generator for reports with letterhead, page breaks, and signature section."""

    def __init__(self):
        super().__init__()
        self._document_date = None

    def _format_document_date(self, document_date):
        """Format document date in Portuguese."""
        month_names = [
            "janeiro",
            "fevereiro",
            "março",
            "abril",
            "maio",
            "junho",
            "julho",
            "agosto",
            "setembro",
            "outubro",
            "novembro",
            "dezembro",
        ]
        month_name = month_names[document_date.month - 1]
        return f"{document_date.day} de {month_name} de {document_date.year}"

    def _build_location_line(self, document_date):
        """Build location line with city, state, and date."""
        city = (self.hospital_config.get("city") or "").strip()
        state = (self.hospital_config.get("state_full") or "").strip()
        date_text = self._format_document_date(document_date)

        if city and state:
            return f"{city} - {state}, {date_text}"
        if city:
            return f"{city}, {date_text}"
        return date_text

    def _create_signature_section(self, doctor_info):
        """Create signature section for the PDF."""
        from django.utils import timezone

        document_date = self._document_date
        if document_date is None:
            document_date = timezone.localdate()

        content = [Spacer(1, 12)]
        location_line = self._build_location_line(document_date)

        date_style = ParagraphStyle(
            name="ReportDate",
            parent=self.styles["PatientInfo"],
            alignment=TA_LEFT,
            spaceBefore=6,
            spaceAfter=12,
        )
        content.append(Paragraph(location_line, date_style))
        content.append(Spacer(1, 12))
        content.append(Paragraph("_" * 60, self.styles["Signature"]))

        doctor_name = (
            doctor_info.get("name", "Médico Responsável")
            if doctor_info
            else "Médico Responsável"
        )
        profession = (
            doctor_info.get("profession", "Médico") if doctor_info else "Médico"
        )
        registration_number = (
            doctor_info.get("registration_number", "") if doctor_info else ""
        )
        crm_field = registration_number if registration_number else "_______________"

        content.append(
            Paragraph(
                f"<b>{doctor_name}</b><br/>{profession} - CRM: {crm_field}<br/><b>Assinatura e Carimbo</b>",
                self.styles["Signature"],
            )
        )

        return content

    def generate_from_report(self, report):
        """Generate PDF from a report instance."""
        content_elements = []

        # Split content by page break token
        parts = report.content.split(PAGE_BREAK_TOKEN)
        for index, part in enumerate(parts):
            part = part.strip()
            if part:
                doc = parse_markdown(part)
                content_elements.extend(render_markdown_pdf_flowables(doc, self.styles))
            if index < len(parts) - 1:
                content_elements.append(PageBreak())

        patient_data = {}

        doctor = report.created_by
        doctor_info = {
            "name": doctor.get_full_name() or doctor.username,
            "profession": getattr(doctor, "profession", "Médico"),
            "registration_number": getattr(
                doctor, "professional_registration_number", ""
            ),
        }

        document_title = (report.title or "").strip()

        self._document_date = report.document_date
        return self.generate_pdf(
            content_elements=content_elements,
            document_title=document_title,
            patient_data=patient_data,
            doctor_info=doctor_info,
        )
