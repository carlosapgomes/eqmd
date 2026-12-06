"""Slice 004 database-constraint tests for the record-number lifetime rule."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import (
    IntegrityError,
    close_old_connections,
    connection,
    transaction,
)
from django.db.models import Q, UniqueConstraint
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.accounts.tests.helpers import create_navigation_user

from ..models import Patient, PatientRecordNumber
from ..services import patient_identity
from ..services.patient_identity import is_record_constraint_violation
from ..services.record_identity.expressions import record_identity_key_expression
from ..services.record_identity.normalization import record_identity_key

CONSTRAINT_NAME = "unique_patient_record_number_lifetime"
BIRTHDAY = timezone.now().date() - timedelta(days=365 * 30)


def _create_doctor(username: str = "recorddoc"):
    """Create a doctor with full patient record-tracking permissions."""
    user = create_navigation_user(
        username=username,
        email=f"{username}@example.com",
        password="testpassword",
        profession_type=EqmdCustomUser.MEDICAL_DOCTOR,
    )
    for model in (Patient, PatientRecordNumber):
        content_type = ContentType.objects.get_for_model(model)
        user.user_permissions.add(*Permission.objects.filter(content_type=content_type))
    return user


def _create_patient(user, name: str = "Reservation Patient") -> Patient:
    """Create a plain patient row without a record assignment."""
    return Patient.objects.create(
        name=name,
        birthday=BIRTHDAY,
        created_by=user,
        updated_by=user,
    )


def _create_record(
    patient: Patient, record_number: str, user, is_current: bool = True
) -> PatientRecordNumber:
    """Create a persisted record assignment directly (out-of-band)."""
    return PatientRecordNumber.objects.create(
        patient=patient,
        record_number=record_number,
        is_current=is_current,
        created_by=user,
        updated_by=user,
    )


def _create_invalidated_record(patient: Patient, record_number: str, user) -> PatientRecordNumber:
    """Create a historical assignment already invalidated by the owner."""
    return PatientRecordNumber.objects.create(
        patient=patient,
        record_number=record_number,
        is_current=False,
        invalidated_at=timezone.now(),
        invalidated_by=user,
        invalidation_reason="erro sintetico",
        created_by=user,
        updated_by=user,
    )


def _lifetime_constraint() -> UniqueConstraint:
    """Return the model's lifetime constraint (shared identity expression)."""
    constraint = next(item for item in PatientRecordNumber._meta.constraints if item.name == CONSTRAINT_NAME)
    assert isinstance(constraint, UniqueConstraint)
    return constraint


@contextmanager
def _canonical_constraint_disabled(*dirty_numbers: str) -> Iterator[None]:
    """Suspend the canonical index for an intentional dirty fixture.

    The drop happens only in the runner-created PostgreSQL test database and
    the model's actual partial constraint is restored on exit. ``dirty_numbers``
    are owned synthetic values removed before restoration; pass none when the
    caller owns cleanup.
    """
    constraint = _lifetime_constraint()
    with connection.cursor() as cursor:
        cursor.execute(f'DROP INDEX IF EXISTS "{CONSTRAINT_NAME}"')
    try:
        yield
    finally:
        if dirty_numbers:
            PatientRecordNumber.objects.filter(record_number__in=dirty_numbers).delete()
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        with connection.schema_editor() as editor:
            editor.add_constraint(PatientRecordNumber, constraint)
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_indexes WHERE indexname = %s", [CONSTRAINT_NAME])
            if cursor.fetchone() is None:
                raise AssertionError(f"canonical index {CONSTRAINT_NAME} was not restored")


@dataclass(frozen=True)
class _ContestedInsertRace:
    """Shared context and outcome sink for one contested-insert race."""

    user: object
    contested_number: str
    barrier: threading.Barrier
    lock: threading.Lock
    outcomes: list[str]


def _attempt_contested_insert(
    patient: Patient, race: _ContestedInsertRace, number: str | None = None
) -> None:
    """Insert the contested number from this thread's own connection."""
    close_old_connections()
    try:
        race.barrier.wait()
        _create_record(patient, number or race.contested_number, race.user)
    except IntegrityError as error:
        outcome = (
            "duplicate"
            if is_record_constraint_violation(error)
            else "unknown-integrity-error"
        )
    else:
        outcome = "created"
    finally:
        close_old_connections()
    with race.lock:
        race.outcomes.append(outcome)


@dataclass(frozen=True)
class _ServiceRace:
    """Shared context for two service-level record changes."""

    user: object
    patient_ids: tuple[object, object]
    numbers: tuple[str, str]
    barrier: threading.Barrier
    lock: threading.Lock
    outcomes: list[tuple[object, str]]


def _attempt_service_change(
    patient_id: object, number: str, race: _ServiceRace
) -> None:
    """Change one patient's current number from its own connection."""
    close_old_connections()
    try:
        race.barrier.wait()
        patient = Patient.objects.get(pk=patient_id)
        patient.update_current_record_number(number, race.user, "race")
    except ValidationError:
        outcome = "domain-conflict"
    except IntegrityError:
        outcome = "integrity-error"
    else:
        outcome = "created"
    finally:
        close_old_connections()
    with race.lock:
        race.outcomes.append((patient_id, outcome))


class LifetimeConstraintDatabaseTests(TestCase):
    """Slice 004 R1/R2: the database reserves canonical numbers for ORM writes."""

    def setUp(self):
        self.user = _create_doctor()
        self.patient = _create_patient(self.user, name="Holder Alpha")
        self.other = _create_patient(self.user, name="Holder Beta")

    def test_direct_orm_duplicate_across_patients_is_rejected(self):
        _create_record(self.patient, "REC800", self.user)
        with (
            self.assertRaises(IntegrityError) as ctx,
            transaction.atomic(),
        ):
            _create_record(self.other, "REC800", self.user)
        self.assertIn(CONSTRAINT_NAME, str(ctx.exception))

    def test_case_and_whitespace_equivalents_are_rejected(self):
        _create_record(self.patient, " REC800 ", self.user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            _create_record(self.other, "rec800", self.user)

    def test_slash_and_zero_variants_collide_across_patients(self):
        _create_record(self.patient, "0012345/6", self.user)
        with self.assertRaises(IntegrityError) as ctx, transaction.atomic():
            _create_record(self.other, "123456", self.user)
        self.assertIn(CONSTRAINT_NAME, str(ctx.exception))

    def test_slash_and_zero_variants_collide_within_same_patient(self):
        _create_record(self.patient, "0012345/6", self.user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            _create_record(self.patient, "123456", self.user, is_current=False)

    def test_bulk_create_rejects_canonical_variant(self):
        _create_record(self.patient, "0012345/6", self.user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientRecordNumber.objects.bulk_create(
                [
                    PatientRecordNumber(
                        patient=self.other,
                        record_number="123456",
                        is_current=True,
                        created_by=self.user,
                        updated_by=self.user,
                    )
                ]
            )

    def test_soft_deleted_owner_variant_keeps_number_reserved(self):
        _create_record(self.patient, "0012345/6", self.user)
        self.patient.delete(deleted_by=self.user, reason="constraint test")
        with self.assertRaises(IntegrityError), transaction.atomic():
            _create_record(self.other, "123456", self.user)

    def test_invalidated_claim_does_not_reserve_canonical_variant(self):
        _create_invalidated_record(self.patient, "0012345/6", self.user)
        released = _create_record(self.other, "123456", self.user)
        self.assertEqual(released.record_number, "123456")

    def test_internal_namespaces_remain_distinct_from_hospital(self):
        _create_record(self.patient, "TMP-123456", self.user, is_current=False)
        _create_record(self.other, "DUP-123456", self.user, is_current=False)
        hospital = _create_record(self.patient, "123456", self.user)
        self.assertEqual(hospital.record_number, "123456")

    def test_same_patient_repeat_is_rejected(self):
        self.patient.update_current_record_number("810810", self.user, "Initial")
        with self.assertRaises(IntegrityError), transaction.atomic():
            _create_record(self.patient, "810810", self.user)

    def test_same_patient_historical_repeat_is_rejected(self):
        self.patient.update_current_record_number("820820", self.user, "Initial")
        self.patient.update_current_record_number("820821", self.user, "Transfer")
        with self.assertRaises(IntegrityError), transaction.atomic():
            _create_record(self.patient, "820820", self.user, is_current=False)

    def test_soft_deleted_owner_keeps_number_reserved(self):
        _create_record(self.patient, "REC830", self.user)
        self.patient.delete(deleted_by=self.user, reason="constraint test")
        with self.assertRaises(IntegrityError), transaction.atomic():
            _create_record(self.other, "REC830", self.user)

    def test_distinct_numbers_remain_allowed(self):
        _create_record(self.patient, "REC840", self.user)
        _create_record(self.other, "REC841", self.user)
        self.assertEqual(PatientRecordNumber.objects.count(), 2)


class RecordConstraintStateTests(TestCase):
    """Slice 004 R1/R4: model state and applied schema carry both constraints."""

    def test_model_state_uses_shared_canonical_expression(self):
        constraints = PatientRecordNumber._meta.constraints
        names = {constraint.name for constraint in constraints}
        self.assertIn("unique_current_record_per_patient", names)
        lifetime = _lifetime_constraint()
        self.assertEqual(lifetime.condition, Q(invalidated_at__isnull=True))
        self.assertFalse(lifetime.fields)
        self.assertEqual(
            str(lifetime.expressions[0]), str(record_identity_key_expression())
        )

    def test_applied_database_has_canonical_partial_unique_index(self):
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(
                cursor, PatientRecordNumber._meta.db_table
            )
            cursor.execute(
                "SELECT indexdef FROM pg_indexes WHERE indexname = %s",
                [CONSTRAINT_NAME],
            )
            row = cursor.fetchone()
        lifetime = constraints.get(CONSTRAINT_NAME)
        self.assertIsNotNone(lifetime)
        assert lifetime is not None
        self.assertTrue(lifetime["unique"])
        self.assertIsNotNone(row)
        definition = row[0].lower()
        for fragment in ("btrim", "translate", "hospital:", "invalidated_at is null"):
            self.assertIn(fragment, definition)


class ConcurrentAssignmentTests(TransactionTestCase):
    """Slice 004 R5: two real transactions produce exactly one winner."""

    def test_concurrent_same_canonical_number_has_exactly_one_winner(self):
        user = _create_doctor()
        patients = [
            _create_patient(user, name="Concurrent Alpha"),
            _create_patient(user, name="Concurrent Beta"),
        ]
        race = _ContestedInsertRace(
            user=user,
            contested_number="REC990",
            barrier=threading.Barrier(len(patients), timeout=10),
            lock=threading.Lock(),
            outcomes=[],
        )
        threads = [
            threading.Thread(target=_attempt_contested_insert, args=(patient, race))
            for patient in patients
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(sorted(race.outcomes), ["created", "duplicate"])
        self._assert_single_canonical_row(race.contested_number)

    def _assert_single_canonical_row(self, contested: str) -> None:
        winner_count = PatientRecordNumber.objects.annotate(
            canonical_number=record_identity_key_expression()
        ).filter(canonical_number=record_identity_key(contested)).count()
        self.assertEqual(winner_count, 1)

    def test_concurrent_slash_and_zero_variants_have_one_winner(self):
        user = _create_doctor()
        patients = [
            _create_patient(user, name="Variant Alpha"),
            _create_patient(user, name="Variant Beta"),
        ]
        race = _ContestedInsertRace(
            user=user,
            contested_number="123456",
            barrier=threading.Barrier(len(patients), timeout=10),
            lock=threading.Lock(),
            outcomes=[],
        )
        threads = [
            threading.Thread(
                target=_attempt_contested_insert,
                args=(patients[0], race, "0012345/6"),
            ),
            threading.Thread(
                target=_attempt_contested_insert, args=(patients[1], race)
            ),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(sorted(race.outcomes), ["created", "duplicate"])
        self._assert_single_canonical_row(race.contested_number)


class ConcurrentServiceAssignmentTests(TransactionTestCase):
    """Slice 004 R4: equivalent service writes have one domain winner."""

    def test_equivalent_variants_have_one_winner_and_loser_keeps_current(self):
        """Both real prechecks return no conflict before either insert; the
        loser's domain error is the translated lifetime-constraint violation,
        not a serialized precheck.
        """
        user = _create_doctor()
        first = _create_patient(user, name="Service Alpha")
        second = _create_patient(user, name="Service Beta")
        previous = {first.pk: "700001", second.pk: "700002"}
        for patient, number in ((first, "700001"), (second, "700002")):
            patient.update_current_record_number(number, user, "initial")

        race = _ServiceRace(
            user=user, patient_ids=(first.pk, second.pk),
            numbers=("00123456", "123456"),
            barrier=threading.Barrier(2, timeout=10), lock=threading.Lock(),
            outcomes=[],
        )
        precheck_barrier = threading.Barrier(2, timeout=10)
        precheck_results: list[object] = []
        precheck_lock = threading.Lock()
        original_precheck = patient_identity.find_record_number_conflict

        def synchronized_precheck(number: str):
            conflict = original_precheck(number)
            with precheck_lock:
                precheck_results.append(conflict)
            precheck_barrier.wait()
            return conflict

        threads = [
            threading.Thread(
                target=_attempt_service_change,
                args=(patient_id, number, race),
            )
            for patient_id, number in zip(race.patient_ids, race.numbers)
        ]
        with mock.patch.object(
            patient_identity, "find_record_number_conflict", synchronized_precheck
        ):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(precheck_results, [None, None])
        outcomes = sorted(outcome for _, outcome in race.outcomes)
        self.assertEqual(outcomes, ["created", "domain-conflict"])
        loser_id = next(
            pid for pid, outcome in race.outcomes if outcome == "domain-conflict"
        )
        loser = Patient.objects.get(pk=loser_id)
        self.assertEqual(loser.current_record_number, previous[loser_id])
        self.assertEqual(PatientRecordNumber.objects.filter(patient_id=loser_id, is_current=True).count(), 1)
        self.assertTrue(
            PatientRecordNumber.objects.filter(
                patient_id=loser_id, record_number=previous[loser_id], is_current=True
            ).exists()
        )
