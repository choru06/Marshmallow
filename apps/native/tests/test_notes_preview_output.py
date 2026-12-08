"""Bound sanitized HTML before handing it to the Qt rich text renderer."""
import unittest
from unittest.mock import patch

from apps.native import notes_preview as preview
from apps.native.notes_store import NotesError


class PreviewOutputTests(unittest.TestCase):
    def test_escape_expansion_is_bounded(self):
        source = '<body>' + '&' * (preview.MAX_HTML // 4) + '</body>'
        self.assertLess(len(source), preview.MAX_HTML)
        with self.assertRaisesRegex(NotesError, 'preview-limit'):
            preview.safe_preview_html(source)

    def test_self_closing_tag_expansion_is_bounded(self):
        source = '<body>' + '<p/>' * (preview.MAX_HTML // 5) + '</body>'
        self.assertLess(len(source), preview.MAX_HTML)
        with self.assertRaisesRegex(NotesError, 'preview-limit'):
            preview.safe_preview_html(source)

    def test_expanded_output_at_boundary_is_accepted(self):
        # Source is 13 + 20 = 33 characters; emitted text is 100 characters.
        source = '<body>' + '&' * 20 + '</body>'
        with patch.object(preview, 'MAX_HTML', 100):
            self.assertEqual(preview.safe_preview_html(source), '&amp;' * 20)
        with patch.object(preview, 'MAX_HTML', 99):
            with self.assertRaisesRegex(NotesError, 'preview-limit'):
                preview.safe_preview_html(source)

    def test_all_fragments_share_one_budget(self):
        source = '<body>' + '<p/>' * 20 + '</body>'
        with patch.object(preview, 'MAX_HTML', 140):
            self.assertEqual(preview.safe_preview_html(source), '<p></p>' * 20)
        with patch.object(preview, 'MAX_HTML', 139):
            with self.assertRaisesRegex(NotesError, 'preview-limit'):
                preview.safe_preview_html(source)

    def test_limit_is_per_render_and_skipped_content_stays_ignored(self):
        with patch.object(preview, 'MAX_HTML', 100):
            with self.assertRaisesRegex(NotesError, 'preview-limit'):
                preview.safe_preview_html('<body>' + '&' * 21 + '</body>')
            self.assertEqual(preview.safe_preview_html('<body><object>' + '&' * 30 + '</object><p>한글 😀</p></body>'),
                             '<p>한글 😀</p>')
            self.assertEqual(preview.safe_preview_html('<body><ul><li class="checked">완료</li></ul></body>'),
                             '<ul><li>☑ 완료</li></ul>')

    def test_source_limit_still_applies_even_when_output_would_be_small(self):
        with patch.object(preview, 'MAX_HTML', 100):
            with self.assertRaisesRegex(NotesError, 'preview-limit'):
                preview.safe_preview_html('<body><object>' + 'x' * 100 + '</object></body>')
