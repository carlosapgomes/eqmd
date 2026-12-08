"""R1/R2: shared record-identity parser and PostgreSQL expression parity."""

import importlib
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from types import ModuleType
from unittest import mock

from django.apps import apps as global_apps
from django.db import OperationalError, close_old_connections, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from apps.events.models import RecordNumberChangeEvent
from apps.patients.models import Patient, PatientRecordNumber

from ..services.record_identity.expressions import (
    record_identity_key_expression,
    record_kind_expression,
    record_remote_record_expression,
)
from ..services.record_identity.normalization import (
    HOSPITAL_SEPARATORS,
    TRIM_CHARS,
    parse_record_number,
    record_identity_key,
    record_remote_record,
)
from .test_patient_record_constraint_database import (
    CONSTRAINT_NAME,
    _create_doctor,
    _create_invalidated_record,
    _create_patient,
    _create_record,
)

NBSP = "\u00a0"


class ParserContractTests(TestCase):
    """D2 parsing distinguishes namespaces before any digit extraction."""

    def test_trim_set_is_exactly_the_d2_five_characters(self):
        self.assertEqual(TRIM_CHARS, " \t\r\n\u00a0")

    def test_hospital_separators_are_only_the_sync_accepted_set(self):
        self.assertEqual(set(HOSPITAL_SEPARATORS), {" ", ".", "-", "/", "\t", NBSP})
        self.assertNotIn("\r", HOSPITAL_SEPARATORS)
        self.assertNotIn("\n", HOSPITAL_SEPARATORS)

    def test_slash_and_leading_zero_variants_share_hospital_identity(self):
        slash = parse_record_number("0012345/6")
        plain = parse_record_number("123456")
        self.assertEqual(slash.kind, "hospital")
        self.assertEqual(slash.identity_key, "hospital:123456")
        self.assertEqual(plain.identity_key, slash.identity_key)
        self.assertEqual(slash.remote_record, "00123456")
        self.assertEqual(plain.remote_record, "123456")
        self.assertEqual(slash.transport_record, "123456")
        self.assertEqual(plain.transport_record, "123456")

    def test_remote_record_preserves_leading_zeros(self):
        self.assertEqual(record_remote_record("000123"), "000123")
        self.assertEqual(parse_record_number("000123").transport_record, "123")
        self.assertEqual(record_identity_key("000123"), "hospital:123")
        self.assertNotEqual(record_identity_key("000123"), record_remote_record("000123"))

    def test_supported_separators_are_removed_for_hospital_identity(self):
        for raw in ("123 456", "123.456", "123-456", "123/456", "123\t456", f"123{NBSP}456"):
            with self.subTest(raw=repr(raw)):
                parsed = parse_record_number(raw)
                self.assertEqual(parsed.kind, "hospital")
                self.assertEqual(parsed.identity_key, "hospital:123456")
                self.assertEqual(parsed.remote_record, "123456")

    def test_tab_and_nbsp_external_hospital_whitespace_is_accepted(self):
        parsed = parse_record_number(f"\t0012345/6{NBSP}")
        self.assertEqual(parsed.kind, "hospital")
        self.assertEqual(parsed.identity_key, "hospital:123456")
        self.assertEqual(parsed.remote_record, "00123456")

    def test_cr_lf_are_not_numeric_separators(self):
        for raw in ("\r123456\n", "123\r456", "123\n456", "\n123456"):
            with self.subTest(raw=repr(raw)):
                parsed = parse_record_number(raw)
                self.assertEqual(parsed.kind, "legacy")
                self.assertIsNone(parsed.remote_record)
                self.assertIsNone(parsed.transport_record)
                self.assertTrue(parsed.identity_key.startswith("legacy:"))

    def test_internal_prefixes_are_case_insensitive_and_trimmed_by_d2_set(self):
        for raw in ("\t\r\n TMP-AbC123 \u00a0", "tmp-abc123", "TmP-X9"):
            with self.subTest(raw=repr(raw)):
                parsed = parse_record_number(raw)
                self.assertEqual(parsed.kind, "temporary")
                self.assertIsNone(parsed.remote_record)
                self.assertIsNone(parsed.transport_record)
        self.assertEqual(
            parse_record_number("\t\r\n TMP-AbC123 \u00a0").identity_key,
            "temporary:tmp-abc123",
        )

    def test_dup_prefix_is_case_insensitive(self):
        parsed = parse_record_number(" Dup-0001 ")
        self.assertEqual(parsed.kind, "duplicate")
        self.assertEqual(parsed.identity_key, "duplicate:dup-0001")
        self.assertIsNone(parsed.remote_record)
        self.assertIsNone(parsed.transport_record)

    def test_void_marker_is_case_insensitive_and_never_a_hospital_number(self):
        for raw in ("123456::voided::plan:XYZ", "123456::VOIDED::plan:xyz", "TMP-ABC::Voided::p"):
            with self.subTest(raw=raw):
                parsed = parse_record_number(raw)
                self.assertEqual(parsed.kind, "voided")
                self.assertIsNone(parsed.remote_record)
                self.assertIsNone(parsed.transport_record)
                self.assertTrue(parsed.identity_key.startswith("voided:"))

    def test_internal_and_voided_digits_are_not_extracted_as_remote(self):
        self.assertIsNone(record_remote_record("TMP-123456"))
        self.assertIsNone(record_remote_record("DUP-123456"))
        self.assertIsNone(record_remote_record("123456::voided::plan"))

    def test_all_zero_legacy_is_hospital_zero_but_flagged(self):
        parsed = parse_record_number("0000")
        self.assertEqual(parsed.kind, "hospital")
        self.assertEqual(parsed.identity_key, "hospital:0")
        self.assertEqual(parsed.remote_record, "0000")
        self.assertIsNone(parsed.transport_record)
        self.assertTrue(parsed.is_all_zero)
        self.assertFalse(parse_record_number("0001").is_all_zero)

    def test_non_numeric_legacy_keeps_lowercase_trimmed_reservation(self):
        parsed = parse_record_number("  ABC-123 ")
        self.assertEqual(parsed.kind, "legacy")
        self.assertEqual(parsed.identity_key, "legacy:abc-123")
        self.assertIsNone(parsed.remote_record)
        self.assertIsNone(parsed.transport_record)

    def test_overlong_and_non_ascii_digit_values_are_legacy(self):
        self.assertEqual(parse_record_number("1" * 51).kind, "legacy")
        self.assertEqual(parse_record_number("١٢٣٤٥٦").kind, "legacy")
        self.assertEqual(parse_record_number("").kind, "legacy")
        self.assertEqual(parse_record_number("   ").kind, "legacy")

    def test_leading_zero_only_is_not_a_separator_finding_by_itself(self):
        parsed = parse_record_number("000123")
        self.assertEqual(parsed.kind, "hospital")
        self.assertFalse(parsed.has_separator)

    def test_transport_record_parity_with_remote_and_identity_key(self):
        cases = (
            "0012345/6",
            "000123",
            "123456",
            "0000",
            "TMP-123456",
            "DUP-0001",
            "123456::voided::plan:XYZ",
            "  ABC-123 ",
        )
        for raw in cases:
            with self.subTest(raw=raw):
                parsed = parse_record_number(raw)
                if parsed.kind == "hospital" and not parsed.is_all_zero:
                    assert parsed.remote_record is not None
                    self.assertEqual(
                        parsed.transport_record, parsed.remote_record.lstrip("0")
                    )
                    self.assertEqual(
                        parsed.identity_key, f"hospital:{parsed.transport_record}"
                    )
                else:
                    self.assertIsNone(parsed.transport_record)


class SqlParityTests(TestCase):
    """PostgreSQL annotations must agree with the Python parser."""

    def setUp(self):
        self.user = _create_doctor()
        self.patient = _create_patient(self.user)

    def _sql_parsed(self, raw: str):
        record = _create_record(self.patient, raw, self.user, is_current=False)
        try:
            row = (
                PatientRecordNumber.objects.annotate(
                    sql_identity=record_identity_key_expression(),
                    sql_kind=record_kind_expression(),
                    sql_remote=record_remote_record_expression(),
                )
                .get(pk=record.pk)
            )
            return row.sql_identity, row.sql_kind, row.sql_remote
        finally:
            PatientRecordNumber.objects.filter(pk=record.pk).delete()

    def test_sql_and_python_agree_over_the_d2_matrix(self):
        cases = [
            "0012345/6",
            "123456",
            " 123 456 ",
            f"\t0012345/6{NBSP}",
            "\r123456\n",
            "123\r456",
            "\t\r\n TMP-AbC123 \u00a0",
            "tmp-abc123",
            " Dup-0001 ",
            "123456::voided::plan:XYZ",
            "123456::VOIDED::plan:xyz",
            "0000",
            "000123",
            "  ABC-123 ",
        ]
        for raw in cases:
            with self.subTest(raw=repr(raw)):
                parsed = parse_record_number(raw)
                sql_identity, sql_kind, sql_remote = self._sql_parsed(raw)
                self.assertEqual(sql_identity, parsed.identity_key)
                self.assertEqual(sql_kind, parsed.kind)
                self.assertEqual(sql_remote, parsed.remote_record)

    def test_sql_expression_groups_slash_and_zero_variants_together(self):
        first = _create_record(self.patient, "0012345/6", self.user, is_current=False)
        second = _create_invalidated_record(self.patient, "123456", self.user)
        try:
            identities = list(
                PatientRecordNumber.objects.filter(pk__in=[first.pk, second.pk])
                .annotate(sql_identity=record_identity_key_expression())
                .order_by("record_number")
                .values_list("sql_identity", flat=True)
            )
            self.assertEqual(identities, ["hospital:123456", "hospital:123456"])
        finally:
            PatientRecordNumber.objects.filter(pk__in=[first.pk, second.pk]).delete()


MIGRATION_NAME = "0008_patientrecordnumber_canonical_identity"


def _load_s4_migration() -> ModuleType:
    """Return the S4 migration module Django's executor loads."""
    return importlib.import_module(f"apps.patients.migrations.{MIGRATION_NAME}")


def _migrate_patients(target: str) -> None:
    """Run the patients migration graph to ``target``."""
    executor = MigrationExecutor(connection)
    executor.migrate([("patients", target)])
    executor.loader.build_graph()


def _index_definition() -> str | None:
    """Return the installed lifetime index definition, if any."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname = %s",
            [CONSTRAINT_NAME],
        )
        row = cursor.fetchone()
    return row[0] if row else None


def _raw_snapshot() -> dict:
    """Raw assignment, cache, and event values that migration must preserve."""
    records = PatientRecordNumber.objects.order_by("pk").values(
        "pk", "record_number", "previous_record_number", "is_current"
    )
    patients = Patient.all_objects.order_by("pk").values("pk", "current_record_number")
    events = RecordNumberChangeEvent.objects.order_by("pk").values(
        "pk", "record_change_id", "new_record_number", "old_record_number"
    )
    return {"records": list(records), "patients": list(patients), "events": list(events)}


def _assert_aggregate_abort(test, error, *forbidden: str) -> None:
    """The preflight message carries counts and no values or identifiers."""
    message = str(error).lower()
    test.assertIn("1 canonical record-number collision group(s)", message)
    test.assertIn("involving 2 row(s)", message)
    for value in forbidden:
        test.assertNotIn(value.lower(), message)


@contextmanager
def _share_lock_holder(table: str) -> Iterator[None]:
    """Hold ACCESS SHARE on ``table`` from a separate connection."""
    locked, release = threading.Event(), threading.Event()

    def hold() -> None:
        close_old_connections()
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(f'LOCK TABLE "{table}" IN ACCESS SHARE MODE')
                locked.set()
                release.wait(10)
        finally:
            close_old_connections()

    thread = threading.Thread(target=hold)
    thread.start()
    assert locked.wait(5)
    try:
        yield
    finally:
        release.set()
        thread.join()


def _writer_waits_on_lock(pids: list[int]) -> bool:
    """True when the writer's backend is blocked on a relation lock."""
    if not pids:
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid = %s",
            [pids[0]],
        )
        row = cursor.fetchone()
    return bool(row and row[0])


class CanonicalActivationPreflightTests(TestCase):
    """R2: locks precede preflight, dirty data aborts, timeout is safe."""

    def test_activation_locks_before_any_preflight_query(self):
        migration = _load_s4_migration()
        original = migration.preflight_canonical_activation
        observed: dict[str, bool] = {}

        def checking_preflight(apps):
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT c.relname, bool_or(l.mode = 'AccessExclusiveLock') "
                    "FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
                    "WHERE l.pid = pg_backend_pid() AND l.granted "
                    "AND c.relname IN ('patients_patient', "
                    "'patients_patientrecordnumber') GROUP BY c.relname"
                )
                observed.update(dict(cursor.fetchall()))
            original(apps)

        with mock.patch.object(
            migration, "preflight_canonical_activation", checking_preflight
        ), transaction.atomic():
            migration.activate_canonical_identity_constraint(
                global_apps, connection.schema_editor()
            )
        self.assertEqual(
            observed,
            {
                "patients_patient": True,
                "patients_patientrecordnumber": True,
            },
        )


class CanonicalMigrationExecutorTests(TransactionTestCase):
    """R2/R3: real executor dirty/clean paths and raw-data preservation."""

    def _restore_canonical_schema(self) -> None:
        PatientRecordNumber.objects.all().delete()
        Patient.all_objects.update(current_record_number="")
        _migrate_patients(MIGRATION_NAME)

    def test_executor_timeout_rolls_back_and_excludes_writers(self) -> None:
        self.addCleanup(self._restore_canonical_schema)
        _migrate_patients("0007_patientrecordnumber_invalidation")
        migration, before = _load_s4_migration(), _index_definition()
        with (
            _share_lock_holder("patients_patientrecordnumber"),
            mock.patch.object(migration, "LOCK_TIMEOUT", "100ms"),
            self.assertRaises(OperationalError),
        ):
            _migrate_patients(MIGRATION_NAME)
        self.assertEqual(_index_definition(), before)
        applied = MigrationExecutor(connection).loader.applied_migrations
        self.assertNotIn(("patients", MIGRATION_NAME), applied)

        user = _create_doctor()
        patient = _create_patient(user, "Writer Blocked")
        entered, release = threading.Event(), threading.Event()
        original = migration.preflight_canonical_activation

        def paused_preflight(apps) -> None:
            original(apps)
            entered.set()
            release.wait(10)

        outcomes: list[str] = []
        writer_pids: list[int] = []

        def write_record() -> None:
            close_old_connections()
            try:
                connection.ensure_connection()
                writer_pids.append(connection.connection.get_backend_pid())
                _create_record(patient, "LOCKED001", user)
                outcomes.append("created")
            except Exception as error:  # noqa: BLE001 - report writer outcome
                outcomes.append(repr(error))
            finally:
                close_old_connections()

        with mock.patch.object(
            migration, "preflight_canonical_activation", paused_preflight
        ):
            path = threading.Thread(target=_migrate_patients, args=(MIGRATION_NAME,))
            path.start()
            self.assertTrue(entered.wait(10))
            writer = threading.Thread(target=write_record)
            writer.start()
            deadline = time.monotonic() + 5
            while (
                not _writer_waits_on_lock(writer_pids)
                and time.monotonic() < deadline
            ):
                time.sleep(0.05)
            self.assertTrue(_writer_waits_on_lock(writer_pids))
            release.set()
            path.join()
            writer.join()
        self.assertEqual(outcomes, ["created"])

    def test_dirty_abort_then_clean_activation_preserves_raw_data(self):
        self.addCleanup(self._restore_canonical_schema)
        _migrate_patients("0007_patientrecordnumber_invalidation")
        user = _create_doctor()
        first_patient = _create_patient(user, "Dirty Alpha")
        second_patient = _create_patient(user, "Dirty Beta")
        first = _create_record(first_patient, "0012345/6", user)
        second = _create_record(second_patient, "123456", user)
        dirty_snapshot = _raw_snapshot()

        with self.assertRaises(RuntimeError) as ctx:
            _migrate_patients(MIGRATION_NAME)
        _assert_aggregate_abort(
            self,
            ctx.exception,
            "0012345/6",
            str(first_patient.pk),
            str(second_patient.pk),
            first_patient.name,
            second_patient.name,
        )
        self.assertEqual(_raw_snapshot(), dirty_snapshot)
        self.assertNotIn("btrim", (_index_definition() or "").lower())

        PatientRecordNumber.objects.filter(pk__in=[first.pk, second.pk]).delete()
        clean_patient = _create_patient(user, "Clean Legacy")
        clean = _create_record(clean_patient, "0012345/6", user)
        clean.previous_record_number = "000-123"
        clean.save(update_fields=["previous_record_number"])
        clean_snapshot = _raw_snapshot()
        _migrate_patients(MIGRATION_NAME)
        self.assertEqual(_raw_snapshot(), clean_snapshot)
        self.assertEqual(len(clean_snapshot["events"]), 1)
        self.assertIn("btrim", (_index_definition() or "").lower())

    def test_cache_inconsistency_aborts_before_schema_change(self):
        self.addCleanup(self._restore_canonical_schema)
        _migrate_patients("0007_patientrecordnumber_invalidation")
        user = _create_doctor()
        patient = _create_patient(user, "Cache Drift")
        Patient.all_objects.filter(pk=patient.pk).update(
            current_record_number="999999"
        )
        before = _index_definition()

        with self.assertRaises(RuntimeError) as ctx:
            _migrate_patients(MIGRATION_NAME)
        message = str(ctx.exception).lower()
        self.assertIn("cache inconsistency", message)
        self.assertNotIn("999999", message)
        self.assertNotIn(str(patient.pk), message)
        self.assertEqual(_index_definition(), before)
