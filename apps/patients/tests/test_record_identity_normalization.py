"""R1: shared record-identity parser and PostgreSQL expression parity."""

from django.test import TestCase

from apps.patients.models import PatientRecordNumber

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
    _create_doctor,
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

    def test_remote_record_preserves_leading_zeros(self):
        self.assertEqual(record_remote_record("000123"), "000123")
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
                self.assertTrue(parsed.identity_key.startswith("legacy:"))

    def test_internal_prefixes_are_case_insensitive_and_trimmed_by_d2_set(self):
        for raw in ("\t\r\n TMP-AbC123 \u00a0", "tmp-abc123", "TmP-X9"):
            with self.subTest(raw=repr(raw)):
                parsed = parse_record_number(raw)
                self.assertEqual(parsed.kind, "temporary")
                self.assertIsNone(parsed.remote_record)
        self.assertEqual(
            parse_record_number("\t\r\n TMP-AbC123 \u00a0").identity_key,
            "temporary:tmp-abc123",
        )

    def test_dup_prefix_is_case_insensitive(self):
        parsed = parse_record_number(" Dup-0001 ")
        self.assertEqual(parsed.kind, "duplicate")
        self.assertEqual(parsed.identity_key, "duplicate:dup-0001")
        self.assertIsNone(parsed.remote_record)

    def test_void_marker_is_case_insensitive_and_never_a_hospital_number(self):
        for raw in ("123456::voided::plan:XYZ", "123456::VOIDED::plan:xyz", "TMP-ABC::Voided::p"):
            with self.subTest(raw=raw):
                parsed = parse_record_number(raw)
                self.assertEqual(parsed.kind, "voided")
                self.assertIsNone(parsed.remote_record)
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
        self.assertTrue(parsed.is_all_zero)
        self.assertFalse(parse_record_number("0001").is_all_zero)

    def test_non_numeric_legacy_keeps_lowercase_trimmed_reservation(self):
        parsed = parse_record_number("  ABC-123 ")
        self.assertEqual(parsed.kind, "legacy")
        self.assertEqual(parsed.identity_key, "legacy:abc-123")
        self.assertIsNone(parsed.remote_record)

    def test_overlong_and_non_ascii_digit_values_are_legacy(self):
        self.assertEqual(parse_record_number("1" * 51).kind, "legacy")
        self.assertEqual(parse_record_number("١٢٣٤٥٦").kind, "legacy")
        self.assertEqual(parse_record_number("").kind, "legacy")
        self.assertEqual(parse_record_number("   ").kind, "legacy")

    def test_leading_zero_only_is_not_a_separator_finding_by_itself(self):
        parsed = parse_record_number("000123")
        self.assertEqual(parsed.kind, "hospital")
        self.assertFalse(parsed.has_separator)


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
        second = _create_record(self.patient, "123456", self.user, is_current=False)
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
