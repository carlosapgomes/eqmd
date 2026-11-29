"""R6 (Django side): browser settings/fixture isolation guards."""

from django.conf import settings
from django.test import SimpleTestCase

from apps.labresults.tests.browser_fixture import (
    assert_owned_test_database,
    expected_browser_database_name,
)
from apps.labresults.tests.browser_settings import (
    ACCOUNT_EMAIL_VERIFICATION,
    ACCOUNT_LOGIN_METHODS,
    assert_browser_settings_safe,
)


class BrowserSafetyTests(SimpleTestCase):
    def test_browser_settings_do_not_point_to_dev_database(self):
        # In the browser run, DATABASES is overridden by browser_settings to
        # the exclusive test name; in the normal suite this guard documents
        # the contract by requiring an explicit non-dev name when the env
        # marker for a browser run is present.
        import os

        if os.environ.get("LAB_BROWSER_RUN") == "1":
            assert_browser_settings_safe()
            name = settings.DATABASES["default"]["NAME"]
            self.assertTrue(name.startswith("test_lab_browser_"))

    def test_owned_database_guard_rejects_dev_names(self):
        for name in ("eqmd_dev", "postgres", "test_eqmd_dev", "eqmd_prod"):
            with self.assertRaises(AssertionError):
                assert_owned_test_database(name)

    def test_owned_database_guard_accepts_exclusive_name(self):
        assert_owned_test_database("test_lab_browser_0123456789abcdef")

    def test_browser_login_uses_verified_email_method(self):
        # The app authenticates by email; the synthetic browser account must
        # be able to log in for real without a mail flow or force_login.
        self.assertEqual(ACCOUNT_LOGIN_METHODS, {"email"})
        # Default production policy is mandatory; the browser run must keep
        # it and rely on the fixture's verified synthetic EmailAddress.
        self.assertEqual(ACCOUNT_EMAIL_VERIFICATION, "mandatory")

    def test_browser_allowed_hosts_restricted_to_loopback(self):
        from apps.labresults.tests.browser_settings import ALLOWED_HOSTS

        self.assertNotIn("*", ALLOWED_HOSTS)
        for host in ALLOWED_HOSTS:
            self.assertIn(host, ("127.0.0.1", "localhost"))

    def test_exact_database_name_required(self):
        run_id = "01234567-89ab-cdef-0123-456789abcdef"
        expected = expected_browser_database_name(run_id)
        self.assertEqual(expected, "test_lab_browser_0123456789abcdef0123456789abcdef")
        assert_owned_test_database(expected, run_id)
        for wrong in (
            "test_lab_browser_0123456789abcdef0123456789abcde",  # prefix only
            "test_lab_browser_other",
            "eqmd_dev",
        ):
            with self.assertRaises(AssertionError):
                assert_owned_test_database(wrong, run_id)
