import unittest
from html.parser import HTMLParser
from unittest.mock import patch
from apps.native import notes_preview as preview
from apps.native.notes_preview import safe_preview_html


class PreviewTests(unittest.TestCase):
    def test_keeps_safe_structure_and_typography(self):
        source = '''<!DOCTYPE html><html><head><style>body {color:red}</style></head>
<body style="color:red"><h1>한글 😀</h1><p><span style="font-weight:700;font-style:italic;color:#123456">Bold &amp; italic</span></p><ul><li>Item</li></ul><p style="margin-left:40px;-qt-block-indent:1">Quote</p><pre><span style="font-family:'Fixed Font';white-space:pre-wrap">x &lt; y</span></pre></body></html>'''
        output = safe_preview_html(source, "Fixed Font")
        self.assertIn('<h1>한글 😀</h1>', output)
        self.assertIn('<span style="font-weight:bold;font-style:italic">Bold &amp; italic</span>', output)
        self.assertIn('<ul><li>Item</li></ul>', output)
        self.assertIn('margin-left:40px;-qt-block-indent:1', output)
        self.assertIn('<pre><span style="font-family:monospace;white-space:pre-wrap">x &lt; y</span></pre>', output)
        self.assertNotIn('color:', output)
        self.assertNotIn('<style', output)

    def test_strips_resources_and_links_even_from_malformed_html(self):
        source = '''<html><head><link href="file:///private"><style>@import url(https://example.invalid)</style></head><body>
<a href="javascript:alert(1)" name="anchor">link</a><img src="file:///private" alt="&lt;img src=x&gt;"><img src="https://example.invalid/pixel"/><img src="data:image/png;base64,abc"><iframe src="file:///private">bad</iframe><object data="file:///private">bad</object><script>alert(1)</script><svg><image href="file:///private"/></svg>
<p onclick="evil()" style="background-image:url(file:///private);font-weight:700; font-family:evil; margin-left:999999px">text</p></body></html>'''
        output = safe_preview_html(source)
        self.assertIn('link', output)
        self.assertIn('[이미지: &lt;img src=x&gt;]', output)
        self.assertEqual(output.count('[이미지'), 3)
        self.assertIn('<p style="font-weight:bold">text</p>', output)
        for forbidden in ('<a ', '<img ', '<script', '<iframe', '<object', '<svg', 'href=', 'file://', 'https://', 'javascript:', 'data:image', 'onclick=', 'url(', '999999'):
            self.assertNotIn(forbidden, output)

    def test_literal_markup_is_escaped_and_unrecognized_tags_have_no_attributes(self):
        output = safe_preview_html('<body><p>&lt;img src="a"&gt; &amp; &#x1f600;</p><custom src="x">keep</custom><table background="x"><tr><td colspan="2">cell</td></tr></table></body>')
        self.assertIn('&lt;img src="a"&gt; &amp; 😀', output)
        self.assertIn('keep', output)
        self.assertIn('<table><tr><td>cell</td></tr></table>', output)
        self.assertNotIn('background=', output)
        self.assertNotIn('<custom', output)

    def test_only_fixed_styles_are_emitted(self):
        output = safe_preview_html('<body><span style="font-weight:600;font-size:x-large;font-style:italic;text-decoration:line-through underline;white-space:pre-wrap;font-family:\'Fixed Font\';margin-left:12px;">x</span><span style="font-weight:700\\evil; font-size:999999pt; font-style:italic url(x); text-decoration:underline; font-family:other; margin-left:-20px;">y</span></body>', 'Fixed Font')
        self.assertIn('font-weight:bold;font-size:x-large;font-style:italic;text-decoration:line-through underline;white-space:pre-wrap;font-family:monospace;margin-left:12px', output)
        self.assertIn('<span style="text-decoration:underline">y</span>', output)

    def test_ignores_outside_body_and_dangerous_nested_content(self):
        self.assertEqual(safe_preview_html('<head><style>x</style></head>outside<body><script>secret</script><object><p>hidden</p></object><p>safe<br/>line</p></body>after'), '<p>safe<br>line</p>')

    def test_task_markers_are_literal_and_other_classes_are_ignored(self):
        output = safe_preview_html('<body><ul><li class="unchecked">first</li><li class="checked">done</li><li class="checked malicious" onclick="evil()">plain</li><li>normal</li></ul></body>')
        self.assertEqual(output, '<ul><li>☐ first</li><li>☑ done</li><li>plain</li><li>normal</li></ul>')

    def test_output_contains_only_allowlisted_elements_and_attributes(self):
        class Check(HTMLParser):
            def handle_starttag(self, tag, attrs):
                assert tag in {'p', 'span', 'table', 'tr', 'td', 'br', 'h1', 'ul', 'li'}, tag
                assert all(key == 'style' for key, _ in attrs), attrs
        output = safe_preview_html('<body><h1 id=x>h</h1><ul><li style="background:url(a)">x</li></ul><form action=x><input type=x><p>text</p></form><a href=x><span style="font-style:italic">label</span></a><img src=x><table><tr><td style="background-image:url(x)">c<br></td></tr></table></body>')
        Check().feed(output)

    def test_long_documents_are_refused_before_the_markdown_parse(self):
        from apps.native.notes_preview import MAX_PREVIEW_LINES, render_preview
        from apps.native.notes_store import NotesError
        # Qt's Markdown reader is quadratic in list items: 16,384 bullet lines
        # (a 64 KiB note) took about 8 s to parse and as long again to lay
        # out, on the GUI thread. The refusal needs no Qt, so it runs here.
        for body in ("- a\n" * (MAX_PREVIEW_LINES + 1), "\n" * MAX_PREVIEW_LINES + "tail"):
            with self.assertRaises(NotesError) as refused:
                render_preview(body)
            self.assertEqual(refused.exception.code, "preview-limit")

    def test_preview_line_endings_share_the_same_limit(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from apps.native.notes_preview import MAX_PREVIEW_LINES, render_preview
        from apps.native.notes_store import MAX_BODY, NotesError

        class Document:
            MarkdownFeature = SimpleNamespace(MarkdownDialectGitHub=1, MarkdownNoHTML=2)
            setLayoutEnabled = Mock()
            setMarkdown = Mock()

            def toHtml(self):
                return '<body><p>fixture</p></body>'

        qt = {
            'PySide6.QtCore': SimpleNamespace(QByteArray=bytes),
            'PySide6.QtGui': SimpleNamespace(QTextDocument=Document, QFontDatabase=SimpleNamespace(
                SystemFont=SimpleNamespace(FixedFont=0),
                systemFont=lambda _: SimpleNamespace(family=lambda: 'monospace'))),
        }
        with patch.dict(sys.modules, qt):
            for ending in ('\n', '\r\n', '\r', '\n\r\r\n'):
                with self.subTest(ending=repr(ending)):
                    Document.setMarkdown.reset_mock()
                    breaks = ending.replace('\r\n', '\n').replace('\r', '\n').count('\n')
                    body = ('- 한글 😀' + ending) * (MAX_PREVIEW_LINES // breaks + 1)
                    with self.assertRaises(NotesError) as refused:
                        render_preview(body)
                    self.assertEqual(refused.exception.code, 'preview-limit')
                    Document.setMarkdown.assert_not_called()
            for ending in ('\n', '\r\n', '\r'):
                with self.subTest(accepted=repr(ending)):
                    Document.setMarkdown.reset_mock()
                    body = ('- 한글 😀' + ending) * (MAX_PREVIEW_LINES - 1) + 'tail'
                    self.assertEqual(render_preview(body), '<p>fixture</p>')
                    Document.setMarkdown.assert_called_once_with(
                        ('- 한글 😀\n') * (MAX_PREVIEW_LINES - 1) + 'tail', 3)
            Document.setMarkdown.reset_mock()
            with self.assertRaises(NotesError):
                render_preview('x' * MAX_BODY + '\r\n')
            Document.setMarkdown.assert_not_called()


class PreviewStyleCacheTests(unittest.TestCase):
    def test_repeated_safe_and_rejected_styles_are_reused(self):
        paragraph = ('<p style="margin-top:12px;font-weight:600;color:red">한글 &amp; 😀</p>'
                     '<span style="background-image:url(file:///private)">text</span><br>')
        expected = ('<p style="margin-top:12px;font-weight:bold">한글 &amp; 😀</p>'
                    '<span>text</span><br>')
        with patch.object(preview, '_safe_style', wraps=preview._safe_style) as sanitize:
            self.assertEqual(preview.safe_preview_html('<body>' + paragraph * 200 + '</body>'), expected * 200)
            self.assertEqual(sanitize.call_count, 2)

    def test_styles_do_not_cross_preview_or_font_boundaries(self):
        source = '<body><span style="font-family:Custom Font">text</span></body>'
        self.assertEqual(preview.safe_preview_html(source, 'Custom Font'), '<span style="font-family:monospace">text</span>')
        self.assertEqual(preview.safe_preview_html(source, 'Other Font'), '<span>text</span>')

    def test_many_distinct_styles_still_pass_through_allowlist(self):
        fragments = [f'<p style="font-weight:700;background-image:url(file:///{i})">{i}</p>'
                     for i in range(300)]
        expected = ''.join(f'<p style="font-weight:bold">{i}</p>' for i in range(300))
        with patch.object(preview, '_safe_style', wraps=preview._safe_style) as sanitize:
            self.assertEqual(preview.safe_preview_html('<body>' + ''.join(fragments) + fragments[0] + '</body>'),
                             expected + '<p style="font-weight:bold">0</p>')
            self.assertEqual(sanitize.call_count, 301)


class PreviewTagReuseTests(unittest.TestCase):
    def test_only_attributed_allowed_tags_allocate_attribute_maps(self):
        from builtins import dict as real_dict
        source = ('<body><p>text<br/></p><ul><li>plain</li>'
                  '<li class="checked" style="font-weight:700">done</li></ul>'
                  '<img/><img alt="&lt;private&gt;"/><script>hidden</script></body>')
        with patch.object(preview, 'dict', wraps=real_dict, create=True) as attrs:
            self.assertEqual(safe_preview_html(source),
                             '<p>text<br></p><ul><li>plain</li><li style="font-weight:bold">☑ done</li></ul>'
                             '[이미지][이미지: &lt;private&gt;]')
            self.assertEqual(attrs.call_count, 2)

    def test_duplicate_attributes_keep_last_value_and_never_emit_resources(self):
        source = ('<body><li class="checked" class="unchecked" style="font-style:italic" '
                  'style="background-image:url(file:///private)">todo</li>'
                  '<img alt="first" alt="&lt;last&gt;" src="file:///private"/>'
                  '<li class="checked" class>plain</li></body>')
        self.assertEqual(safe_preview_html(source),
                         '<li>☐ todo</li>[이미지: &lt;last&gt;]<li>plain</li>')

    def test_all_allowed_tags_preserve_void_and_closing_rules(self):
        for tag in preview.TAGS:
            with self.subTest(tag=tag):
                expected = f'<{tag}>한글' + ('' if tag in preview.VOID else f'</{tag}>')
                self.assertEqual(safe_preview_html(f'<body><{tag}>한글</{tag}></body>'), expected)
