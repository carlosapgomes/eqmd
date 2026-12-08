"""R1/R2: materialization, uniqueness and technical identity (S1)."""

from datetime import UTC, timedelta

from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.events.models import Event
from apps.labresults.contracts import LabRevisionConflictError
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
from apps.labresults.services.releases import (
    materialize_release,
    materialize_release_with_stats,
)
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    make_items,
    make_patient,
    make_user,
)
from apps.patients.models import Patient


class MaterializationTests(TestCase):
    doctor: EqmdCustomUser
    patient: Patient

    @classmethod
    def setUpTestData(cls) -> None:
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

    def test_existing_release_reconciles_additional_item(self) -> None:
        from django.core.cache import cache

        base_items = make_items(1, "A")
        first, first_stats = materialize_release_with_stats(
            self.patient, RELEASED_AT, base_items
        )
        self.assertEqual(first_stats.created_releases, 1)
        self.assertIsNone(first.last_content_update_at)
        keys = self._prime_timeline_caches()
        extra = make_items(1, "B")
        with self.captureOnCommitCallbacks(execute=True):
            second, stats = materialize_release_with_stats(
                self.patient, RELEASED_AT, base_items + extra
            )
        self.assertEqual(second.pk, first.pk)
        self.assertEqual(LaboratoryRelease.objects.count(), 1)
        self.assertEqual(LaboratoryReleaseEvent.objects.count(), 1)
        self.assertEqual(LaboratoryResult.objects.count(), 2)
        self.assertEqual(
            (stats.created_releases, stats.updated_releases, stats.created_items),
            (0, 1, 1),
        )
        self.assertEqual((stats.updated_items, stats.unchanged_items), (0, 1))
        self.assertIsNotNone(second.last_content_update_at)
        for key in keys:
            self.assertIsNone(cache.get(key), key)

    def test_existing_release_reconciles_newer_revision(self) -> None:
        from django.core.cache import cache

        items = make_items(1, "Hb")
        first = materialize_release(self.patient, RELEASED_AT, items)
        keys = self._prime_timeline_caches()
        updated = [{**items[0], "revision": 2, "value": "12.5"}]
        with self.captureOnCommitCallbacks(execute=True):
            second, stats = materialize_release_with_stats(
                self.patient, RELEASED_AT, updated
            )
        self.assertEqual(second.pk, first.pk)
        self.assertEqual(
            (stats.updated_releases, stats.updated_items, stats.unchanged_items),
            (1, 1, 0),
        )
        self.assertEqual(LaboratoryResult.objects.get().current_value, "12.5")
        self.assertEqual(LaboratoryResultRevision.objects.count(), 2)
        self.assertIsNotNone(second.last_content_update_at)
        for key in keys:
            self.assertIsNone(cache.get(key), key)

    def test_out_of_order_and_same_value_revisions_do_not_mark_updated(self) -> None:
        from django.core.cache import cache

        items = [{**make_items(1, "Hb")[0], "revision": 2, "value": "13.0"}]
        release = materialize_release(self.patient, RELEASED_AT, items)
        keys = self._prime_timeline_caches()
        older = [{**items[0], "revision": 1, "value": "11.0"}]
        same_val = [{**items[0], "revision": 3, "value": "13.0"}]
        for batch in (older, same_val):
            with self.captureOnCommitCallbacks(execute=True):
                release, stats = materialize_release_with_stats(
                    self.patient, RELEASED_AT, batch
                )
            self.assertEqual(
                (stats.updated_releases, stats.updated_items, stats.unchanged_items),
                (0, 0, 1),
            )
            self.assertIsNone(release.last_content_update_at)
            for key in keys:
                self.assertEqual(cache.get(key), "stale", key)
        self.assertEqual(LaboratoryResult.objects.get().current_value, "13.0")
        self.assertEqual(LaboratoryResultRevision.objects.count(), 3)

    def test_revision_payload_conflict_rejected_without_partial_write(self) -> None:
        items = make_items(1, "A")
        release = materialize_release(self.patient, RELEASED_AT, items)
        conflict = [{**items[0], "value": "divergente"}] + make_items(1, "Novo")
        with self.assertRaises(LabRevisionConflictError) as ctx:
            materialize_release_with_stats(self.patient, RELEASED_AT, conflict)
        self.assertEqual(ctx.exception.code, "revision_payload_conflict")
        self.assertEqual(LaboratoryResult.objects.count(), 1)
        self.assertEqual(LaboratoryResultRevision.objects.count(), 1)
        release.refresh_from_db()
        self.assertIsNone(release.last_content_update_at)

    def test_immutable_association_conflict_on_existing_and_new_release(self) -> None:
        items_a = make_items(1, "A")
        items_b = make_items(1, "B")
        materialize_release(self.patient, RELEASED_AT, items_a)
        r2_at = RELEASED_AT + timedelta(hours=1)
        materialize_release(self.patient, r2_at, items_b)
        with self.assertRaises(LabRevisionConflictError) as existing_exc:
            materialize_release_with_stats(self.patient, r2_at, items_b + items_a)
        self.assertEqual(existing_exc.exception.code, "immutable_association_conflict")
        self.assertEqual(
            LaboratoryResult.objects.filter(release__released_at=r2_at).count(), 1
        )

        r3_at = RELEASED_AT + timedelta(hours=2)
        with self.assertRaises(LabRevisionConflictError) as new_exc:
            materialize_release_with_stats(self.patient, r3_at, items_a)
        self.assertEqual(new_exc.exception.code, "immutable_association_conflict")
        self.assertEqual(LaboratoryRelease.objects.count(), 2)
        self.assertEqual(LaboratoryReleaseEvent.objects.count(), 2)

        other = make_patient(self.doctor)
        with self.assertRaises(LabRevisionConflictError) as other_exc:
            materialize_release_with_stats(other, RELEASED_AT, items_a)
        self.assertEqual(other_exc.exception.code, "immutable_association_conflict")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=other).count(), 0)

    def test_identical_replay_preserves_existing_update_timestamp(self) -> None:
        from django.core.cache import cache

        items = make_items(1, "Hb")
        materialize_release(self.patient, RELEASED_AT, items)
        updated = [{**items[0], "revision": 2, "value": "12.0"}]
        release, _ = materialize_release_with_stats(self.patient, RELEASED_AT, updated)
        first_update_ts = release.last_content_update_at
        self.assertIsNotNone(first_update_ts)
        keys = self._prime_timeline_caches()
        with self.captureOnCommitCallbacks(execute=True):
            replayed, stats = materialize_release_with_stats(
                self.patient, RELEASED_AT, updated
            )
        self.assertEqual(
            (stats.created_releases, stats.updated_releases, stats.unchanged_items),
            (0, 0, 1),
        )
        self.assertEqual(replayed.last_content_update_at, first_update_ts)
        for key in keys:
            self.assertEqual(cache.get(key), "stale", key)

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
