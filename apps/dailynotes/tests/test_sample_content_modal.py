"""Rendering contract of the "Templates" modal on the daily note create form.

The modal lists the sample contents of the event type being created as a
Bootstrap accordion: collapsed by default, one item open at a time, and the
markdown source shown verbatim so the author can see the blank lines that
will be inserted into the editor.
"""

import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from apps.events.models import Event
from apps.patients.models import Patient
from apps.sample_content.models import SampleContent

User = get_user_model()

# Two blank lines between every section, as the clinical template requires.
TEMPLATE_WITH_BLANK_LINES = (
    "# Especialidade #\n\n\n### Lista de problemas:\n\n\n### Conduta:"
)


class SampleContentModalRenderingTests(TestCase):
    """GET of the create page renders the templates modal as an accordion."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user(
            username="doctor",
            email="doctor@test.com",
            password="testpass123",
            profession_type=User.MEDICAL_DOCTOR,
            first_name="Dr.",
            last_name="Test",
            password_change_required=False,
            terms_accepted=True,
        )
        cls.doctor.user_permissions.set(Permission.objects.filter(codename="add_event"))
        cls.patient = Patient.objects.create(
            name="Patient One",
            birthday="1980-01-01",
            status=Patient.Status.INPATIENT,
            bed="101",
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )
        cls.first = SampleContent.objects.create(
            title="Modelo A",
            content=TEMPLATE_WITH_BLANK_LINES,
            event_type=Event.DAILY_NOTE_EVENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )
        cls.second = SampleContent.objects.create(
            title="Modelo B",
            content="Outro modelo de evolução.",
            event_type=Event.DAILY_NOTE_EVENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )
        # Same table, another event type: must not leak into this modal.
        SampleContent.objects.create(
            title="Modelo de outro tipo",
            content="Não deve aparecer aqui.",
            event_type=Event.SIMPLE_NOTE_EVENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )

    def setUp(self):
        self.client.login(username="doctor", password="testpass123")
        self.response = self.client.get(
            reverse(
                "dailynotes:patient_dailynote_create",
                kwargs={"patient_pk": self.patient.pk},
            )
        )
        self.html = self.response.content.decode("utf-8")

    def test_only_templates_of_the_event_type_are_listed(self):
        self.assertEqual(self.response.status_code, 200)
        self.assertContains(self.response, "Modelo A")
        self.assertContains(self.response, "Modelo B")
        self.assertNotContains(self.response, "Modelo de outro tipo")

    def test_templates_are_rendered_as_collapsed_accordion_items(self):
        self.assertEqual(self.html.count("accordion-item sample-content-item"), 2)
        # Collapsed by default, one open at a time (data-bs-parent).
        self.assertEqual(self.html.count('class="accordion-button collapsed'), 2)
        # Collapsed buttons only (the base layout has its own aria-expanded).
        self.assertEqual(
            len(
                re.findall(
                    r'aria-expanded="false"\s+'
                    r'aria-controls="sampleContentCollapse-\d+"',
                    self.html,
                )
            ),
            2,
        )
        self.assertEqual(self.html.count('data-bs-parent="#sampleContentList"'), 2)
        for index in (1, 2):
            self.assertContains(
                self.response,
                f'data-bs-target="#sampleContentCollapse-{index}"',
            )
            self.assertContains(self.response, f'id="sampleContentCollapse-{index}"')

    def test_content_keeps_line_breaks_and_blank_lines(self):
        # Shown verbatim inside <pre>: the blank lines are visible to the
        # author before inserting, with no truncation collapsing them.
        self.assertContains(
            self.response,
            '<pre class="sample-content-content mb-0">' + TEMPLATE_WITH_BLANK_LINES,
        )
        self.assertNotContains(self.response, "sample-content-preview")

    def test_insert_button_carries_the_verbatim_content(self):
        self.assertContains(
            self.response,
            f'data-content="{TEMPLATE_WITH_BLANK_LINES}"',
        )
        # Two buttons; the modal script also mentions the class in a selector.
        self.assertEqual(
            self.html.count(
                'class="btn btn-sm btn-medical-primary insert-sample-content'
            ),
            2,
        )
