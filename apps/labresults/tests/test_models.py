"""R1/R2: materialization, uniqueness and technical identity (S1)."""

from datetime import UTC, timedelta

from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.events.models import Event
from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)
from apps.labresults.services.actors import (
    TechnicalIdentityConflict,
    ensure_laboratory_integration,
)
from apps.labresults.services.releases import materialize_release
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    make_items,
    make_patient,
    make_user,
)


class MaterializationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = make_user("lab-doctor")
        cls.patient = make_patient(cls.doctor)

    def test_two_items_one_card_unique_ids(self):
        release = materialize_release(self.patient, RELEASED_AT, make_items(2))
        self.assertEqual(LaboratoryRelease.objects.count(), 1)
        self.assertEqual(LaboratoryReleaseEvent.objects.count(), 1)
        self.assertEqual(LaboratoryResult.objects.count(), 2)
        self.assertEqual(LaboratoryResultRevision.objects.count(), 2)
        event = release.event
        self.assertEqual(event.event_type, Event.EXAM_RESULT_EVENT)
        self.assertEqual(event.event_datetime, RELEASED_AT)
        self.assertEqual(event.patient, self.patient)
        self.assertFalse(event.is_draft)
        self.assertIsNone(release.last_content_update_at)
        self.assertEqual(event.get_absolute_url(), f"/labresults/release/{event.pk}/")

    def test_equivalent_offsets_same_group(self):
        utc = RELEASED_AT.astimezone(UTC)
        minus_three = utc.astimezone(timezone.get_fixed_timezone(timedelta(hours=-3)))
        items = make_items(1, "A")
        first = materialize_release(self.patient, utc, items)
        second = materialize_release(self.patient, minus_three, items)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(LaboratoryRelease.objects.count(), 1)
        self.assertEqual(LaboratoryReleaseEvent.objects.count(), 1)

    def test_identical_redelivery_is_noop(self):
        items = make_items(2)
        first = materialize_release(self.patient, RELEASED_AT, items)
        created_at = first.event.created_at
        second = materialize_release(self.patient, RELEASED_AT, items)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(LaboratoryReleaseEvent.objects.count(), 1)
        self.assertEqual(LaboratoryResult.objects.count(), 2)
        self.assertEqual(LaboratoryResultRevision.objects.count(), 2)
        second.event.refresh_from_db()
        self.assertEqual(second.event.created_at, created_at)
        self.assertIsNone(second.last_content_update_at)

    def test_different_instant_is_separate_group(self):
        materialize_release(self.patient, RELEASED_AT, make_items(1, "A"))
        materialize_release(
            self.patient, RELEASED_AT + timedelta(hours=1), make_items(1, "B")
        )
        self.assertEqual(LaboratoryRelease.objects.count(), 2)
        self.assertEqual(LaboratoryReleaseEvent.objects.count(), 2)

    def test_conflicting_payload_rejected_in_s1(self):
        materialize_release(self.patient, RELEASED_AT, make_items(1, "A"))
        with self.assertRaises(ValueError):
            materialize_release(self.patient, RELEASED_AT, make_items(1, "B"))

    def test_unique_group_constraint(self):
        materialize_release(self.patient, RELEASED_AT, make_items(1, "A"))
        integration = ensure_laboratory_integration()
        with self.assertRaises(IntegrityError), transaction.atomic():
            LaboratoryRelease.objects.create(
                integration=integration,
                patient=self.patient,
                released_at=RELEASED_AT,
            )

    def test_naive_datetime_rejected(self):
        with self.assertRaises(ValueError):
            materialize_release(
                self.patient, RELEASED_AT.replace(tzinfo=None), make_items(1)
            )

    def test_empty_items_rejected(self):
        with self.assertRaises(ValueError):
            materialize_release(self.patient, RELEASED_AT, [])

    def test_duplicate_external_id_in_batch_rejected(self):
        items = make_items(2)
        items[1]["external_result_id"] = items[0]["external_result_id"]
        with self.assertRaises(ValueError):
            materialize_release(self.patient, RELEASED_AT, items)

    def test_initial_revision_retained_without_fabrication(self):
        items = make_items(1)
        items[0]["revision"] = 3
        release = materialize_release(self.patient, RELEASED_AT, items)
        revisions = LaboratoryResultRevision.objects.filter(result__release=release)
        self.assertEqual(revisions.count(), 1)
        self.assertEqual(revisions.get().revision, 3)

    def _prime_timeline_caches(self):
        from django.core.cache import cache

        keys = [
            f"timeline_filters_{self.patient.pk}",
            f"event_counts_{self.patient.pk}",
            f"event_creators_{self.patient.pk}",
            f"event_type_counts_{self.patient.pk}",
        ]
        for key in keys:
            cache.set(key, "stale", timeout=300)
        return keys

    def test_cache_invalidated_on_commit_only_on_creation(self):
        from django.core.cache import cache

        keys = self._prime_timeline_caches()
        items = make_items(1, "C")
        with self.captureOnCommitCallbacks(execute=True):
            materialize_release(self.patient, RELEASED_AT, items)
        for key in keys:
            self.assertIsNone(cache.get(key), key)
        # Replay is a no-op: prime again and confirm no invalidation.
        for key in keys:
            cache.set(key, "stale", timeout=300)
        with self.captureOnCommitCallbacks(execute=True):
            materialize_release(self.patient, RELEASED_AT, items)
        for key in keys:
            self.assertEqual(cache.get(key), "stale", key)

    def test_cache_not_invalidated_on_rollback(self):
        from django.core.cache import cache

        keys = self._prime_timeline_caches()
        with (
            self.captureOnCommitCallbacks(execute=True),
            self.assertRaises(ValueError),
            transaction.atomic(),
        ):
            materialize_release(self.patient, RELEASED_AT, make_items(1, "R"))
            raise ValueError("boom")
        for key in keys:
            self.assertEqual(cache.get(key), "stale", key)

    def test_published_at_preserved_distinct_from_imported_at(self):
        published = RELEASED_AT - timedelta(hours=2, minutes=3, seconds=4)
        items = make_items(1)
        items[0]["published_at"] = published
        release = materialize_release(self.patient, RELEASED_AT, items)
        revision = LaboratoryResultRevision.objects.get(result__release=release)
        self.assertEqual(revision.published_at, published)
        self.assertIsNotNone(revision.imported_at)
        self.assertNotEqual(revision.published_at, revision.imported_at)

    def test_published_at_absent_is_none_not_invented(self):
        release = materialize_release(self.patient, RELEASED_AT, make_items(1))
        revision = LaboratoryResultRevision.objects.get(result__release=release)
        self.assertIsNone(revision.published_at)

    def test_history_user_is_technical_identity(self):
        # Effective audit: a HistoricalLaboratoryReleaseEvent row must exist
        # (inherited simple_history on the MTI subclass) whose history_user
        # is the technical identity set via _history_user before save; the
        # immutable revision row carries the same actor explicitly.
        release = materialize_release(self.patient, RELEASED_AT, make_items(1))
        actor = ensure_laboratory_integration().technical_user
        revision = LaboratoryResultRevision.objects.get(result__release=release)
        self.assertEqual(revision.actor, actor)
        self.assertEqual(release.event.created_by, actor)
        history = LaboratoryReleaseEvent.history.filter(id=release.event.pk)
        self.assertEqual(history.count(), 1)
        self.assertEqual(history.get().history_user, actor)


class TechnicalIdentityTests(TestCase):
    def test_provisioning_shape(self):
        integration = ensure_laboratory_integration()
        user = integration.technical_user
        self.assertEqual(user.username, "system-laboratory")
        self.assertEqual(user.get_full_name(), "Sistema — Laboratório")
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertIsNone(user.profession_type)
        self.assertFalse(user.groups.exists())
        self.assertFalse(user.user_permissions.exists())
        self.assertEqual(LaboratoryIntegration.objects.count(), 1)

    def test_provisioning_idempotent(self):
        first = ensure_laboratory_integration()
        second = ensure_laboratory_integration()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.technical_user.pk, second.technical_user.pk)

    def test_existing_unlinked_account_not_adopted(self):
        squatter = make_user("system-laboratory")
        with self.assertRaises(TechnicalIdentityConflict):
            ensure_laboratory_integration()
        squatter.refresh_from_db()
        self.assertTrue(squatter.is_active)
        self.assertEqual(LaboratoryIntegration.objects.count(), 0)

    def test_linked_identity_with_privileges_fails(self):
        integration = ensure_laboratory_integration()
        user = integration.technical_user
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        with self.assertRaises(TechnicalIdentityConflict):
            ensure_laboratory_integration()

    def test_linked_identity_with_group_fails(self):
        integration = ensure_laboratory_integration()
        group = Group.objects.create(name="lab-group")
        integration.technical_user.groups.add(group)
        with self.assertRaises(TechnicalIdentityConflict):
            ensure_laboratory_integration()

    def test_linked_identity_with_specialty_link_fails_and_link_kept(self):
        from apps.accounts.models import MedicalSpecialty, UserSpecialty

        integration = ensure_laboratory_integration()
        specialty = MedicalSpecialty.objects.create(
            name="Equipe Lab", abbreviation="LABX"
        )
        membership = UserSpecialty.objects.create(
            user=integration.technical_user, specialty=specialty, is_active=True
        )
        with self.assertRaises(TechnicalIdentityConflict):
            ensure_laboratory_integration()
        self.assertTrue(UserSpecialty.objects.filter(pk=membership.pk).exists())

    def test_release_authorship_is_technical(self):
        doctor = make_user("lab-author-doctor")
        patient = make_patient(doctor)
        release = materialize_release(patient, RELEASED_AT, make_items(1))
        actor = ensure_laboratory_integration().technical_user
        self.assertEqual(release.event.created_by, actor)
        self.assertEqual(release.event.updated_by, actor)
        self.assertIsNone(release.event.draft_promoted_by)
        revision = LaboratoryResultRevision.objects.get(result__release=release)
        self.assertEqual(revision.actor, actor)
