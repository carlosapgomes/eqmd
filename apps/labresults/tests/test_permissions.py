"""R5: human writes and generic admin are denied for laboratory events."""

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.permissions.utils import (
    can_delete_event,
    can_edit_event,
    is_laboratory_event,
)
from apps.events.admin import EventAdmin
from apps.events.models import Event
from apps.labresults.services.releases import materialize_release
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    make_items,
    make_patient,
    make_user,
)

User = get_user_model()
ADMIN_URL = "/admin/events/event/"


class PredicateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = make_user("lab-perm-doctor")
        cls.superuser = User.objects.create_superuser(
            username="lab-perm-root",
            email="root@example.com",
            password="testpass123",
            first_name="Root",
        )
        cls.patient = make_patient(cls.doctor)
        cls.release = materialize_release(cls.patient, RELEASED_AT, make_items(1))
        cls.event = cls.release.event
        cls.legacy = Event.objects.create(
            patient=cls.patient,
            event_datetime=RELEASED_AT,
            description="Legado tipo 4",
            event_type=Event.EXAM_RESULT_EVENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )
        cls.note = Event.objects.create(
            patient=cls.patient,
            event_datetime=RELEASED_AT,
            description="Nota comum",
            event_type=Event.SIMPLE_NOTE_EVENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )

    def test_is_laboratory_event_only_linked(self):
        self.assertTrue(is_laboratory_event(self.event))
        self.assertFalse(is_laboratory_event(self.legacy))
        self.assertFalse(is_laboratory_event(self.note))
        self.assertFalse(is_laboratory_event(None))

    def test_owner_and_superuser_cannot_edit_or_delete_lab(self):
        for actor in (self.doctor, self.superuser, self.event.created_by):
            self.assertFalse(can_edit_event(actor, self.event))
            self.assertFalse(can_delete_event(actor, self.event))

    def test_other_events_preserved(self):
        self.assertTrue(can_edit_event(self.doctor, self.note))
        self.assertTrue(can_delete_event(self.doctor, self.note))
        self.assertTrue(can_edit_event(self.doctor, self.legacy))


class AdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.create_superuser(
            username="lab-admin",
            email="admin@example.com",
            password="testpass123",
            first_name="Admin",
        )
        cls.doctor = make_user("lab-admin-doctor")
        cls.patient = make_patient(cls.doctor)
        cls.release = materialize_release(cls.patient, RELEASED_AT, make_items(1))
        cls.event = cls.release.event
        cls.note = Event.objects.create(
            patient=cls.patient,
            event_datetime=RELEASED_AT,
            description="Nota restaurável",
            event_type=Event.SIMPLE_NOTE_EVENT,
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )

    def setUp(self):
        self.client.force_login(self.admin_user)
        self.event_admin = admin.site._registry[Event]
        self.assertIsInstance(self.event_admin, EventAdmin)

    def _soft_delete(self, event):
        type(event).all_objects.filter(pk=event.pk).update(
            is_deleted=True, deleted_at=RELEASED_AT
        )
        event.refresh_from_db()

    def test_admin_change_delete_permissions_denied_for_lab(self):
        request = self._request()
        self.assertFalse(self.event_admin.has_change_permission(request, self.event))
        self.assertFalse(self.event_admin.has_delete_permission(request, self.event))
        self.assertTrue(self.event_admin.has_change_permission(request, self.note))

    def test_admin_save_and_delete_model_raise_for_lab(self):
        from django.core.exceptions import PermissionDenied

        with self.assertRaises(PermissionDenied):
            self.event_admin.save_model(self.admin_user, self.event, None, True)
        with self.assertRaises(PermissionDenied):
            self.event_admin.delete_model(self.admin_user, self.event)
        with self.assertRaises(PermissionDenied):
            self.event_admin.delete_queryset(
                self.admin_user, Event.all_objects.filter(pk=self.event.pk)
            )

    def test_restore_event_route_denied_for_lab(self):
        from django.core.exceptions import PermissionDenied

        self._soft_delete(self.event)
        with self.assertRaises(PermissionDenied):
            self.event_admin.restore_event(self._request(), str(self.event.pk))
        response = self.client.get(f"{ADMIN_URL}{self.event.pk}/restore/")
        self.assertIn(response.status_code, (302, 403))
        self.event.refresh_from_db()
        self.assertTrue(self.event.is_deleted)

    def test_restore_event_route_still_works_for_other(self):
        self._soft_delete(self.note)
        self.event_admin.restore_event(self._request(), str(self.note.pk))
        self.note.refresh_from_db()
        self.assertFalse(self.note.is_deleted)

    def test_restore_selected_skips_lab_in_mixed_batch(self):
        self._soft_delete(self.event)
        self._soft_delete(self.note)
        queryset = Event.all_objects.filter(pk__in=[self.event.pk, self.note.pk])
        self.event_admin.restore_selected(self._request(), queryset)
        self.event.refresh_from_db()
        self.note.refresh_from_db()
        self.assertTrue(self.event.is_deleted)
        self.assertFalse(self.note.is_deleted)

    def test_soft_delete_selected_skips_lab(self):
        queryset = Event.all_objects.filter(pk__in=[self.event.pk, self.note.pk])
        self.event_admin.soft_delete_selected(self._request(), queryset)
        self.event.refresh_from_db()
        self.note.refresh_from_db()
        self.assertFalse(self.event.is_deleted)
        self.assertTrue(self.note.is_deleted)

    def test_admin_create_raw_type4_denied(self):
        from django.core.exceptions import PermissionDenied

        candidate = Event(
            patient=self.patient,
            event_datetime=RELEASED_AT,
            description="Fabricado no admin",
            event_type=Event.EXAM_RESULT_EVENT,
            created_by=self.admin_user,
            updated_by=self.admin_user,
        )
        with self.assertRaises(PermissionDenied):
            self.event_admin.save_model(self._request(), candidate, None, False)
        self.assertFalse(
            Event.objects.filter(description="Fabricado no admin").exists()
        )

    def test_admin_create_other_type_preserved(self):
        candidate = Event(
            patient=self.patient,
            event_datetime=RELEASED_AT,
            description="Nota via admin",
            event_type=Event.SIMPLE_NOTE_EVENT,
            created_by=self.admin_user,
            updated_by=self.admin_user,
        )
        self.event_admin.save_model(self._request(), candidate, None, False)
        self.assertTrue(Event.objects.filter(description="Nota via admin").exists())

    def _request(self):
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.test import RequestFactory

        factory = RequestFactory()
        request = factory.post("/admin/events/event/")
        request.user = self.admin_user
        request.session = {}
        request._messages = FallbackStorage(request)
        return request
