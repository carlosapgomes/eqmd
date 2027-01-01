"""Shared assertions for Portuguese report title form presentation."""

import re

EXPECTED_TITLE_HELP = "Título opcional exibido no documento PDF e na linha do tempo"


def assert_portuguese_title_field_presentation(test_case, response) -> None:
    """Assert optional Portuguese title label, help text, and accessibility attrs."""
    form = response.context["form"]
    test_case.assertFalse(form.fields["title"].required)
    test_case.assertEqual(form.fields["title"].label, "Título")
    test_case.assertEqual(form.fields["title"].help_text, EXPECTED_TITLE_HELP)

    html = response.content.decode()
    test_case.assertRegex(
        html,
        r'<label for="id_title" class="form-label">\s*(?:<[^>]+>\s*)*Título\s*</label>',
    )
    test_case.assertNotRegex(html, r'<label for="id_title"[^>]*required-field')
    test_case.assertRegex(html, r'<label for="id_document_date"[^>]*required-field')
    test_case.assertRegex(html, r'<label for="id_content"[^>]*required-field')
    test_case.assertRegex(
        html,
        r'<input[^>]*id="id_title"[^>]*aria-describedby="id_title_helptext"'
        r'|<input[^>]*aria-describedby="id_title_helptext"[^>]*id="id_title"',
    )
    test_case.assertRegex(
        html,
        rf'<div id="id_title_helptext" class="form-text">\s*{re.escape(EXPECTED_TITLE_HELP)}\s*</div>',
    )
