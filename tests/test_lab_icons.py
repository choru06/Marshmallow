#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Pure local-icon tests, plus explicitly optional QtSvg pixel tests."""
from __future__ import annotations

import base64
import binascii
import gzip
import importlib.util
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.lab import icon_renderer as icons

PALETTE = {"paper": "#FFF8F8", "card": "#FFF0F0", "tint": "#F5D1D8", "berry": "#934358", "ink": "#493239", "secondary": "#7B5D66"}
LOGO = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="20" height="40" fill="#ff0000"/><rect x="20" width="20" height="40" fill="#0000ff"/></svg>'


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data) & 0xFFFFFFFF)


def png(width=2, height=2, *, raw=None, metadata=False, interlace=0):
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, interlace)
    if raw is None:
        raw = (b'\0' + b'\xff\0\0\xff' * width) * height
    return icons.PNG_SIGNATURE + chunk(b"IHDR", header) + (chunk(b"tEXt", b"Comment\0private original path") if metadata else b"") + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class LocalIconTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.source_path = self.directory / "brand.svg"
        self.source_path.write_bytes(LOGO)

    def tearDown(self):
        self.temporary.cleanup()

    def assertIconError(self, code, callable, *args, **kwargs):
        with self.assertRaises(icons.IconError) as result:
            callable(*args, **kwargs)
        self.assertEqual(result.exception.code, code)

    def source(self, value, suffix=".svg"):
        path = self.directory / ("fixture" + suffix)
        path.write_bytes(value)
        return icons.load_icon(path, allowed_roots=[self.directory])

    def test_three_styles_are_self_contained_and_leave_originals_unchanged(self):
        source = icons.load_icon(self.source_path, allowed_roots=[self.directory])
        for style in icons.STYLES:
            rendered = icons.render_icon(source, "Brand", PALETTE, style, size=256)
            root = ET.fromstring(rendered)
            self.assertEqual(root.get("width"), "256")
            self.assertEqual(root.get("height"), "256")
            self.assertEqual(root.get("viewBox"), "0 0 64 64")
            self.assertEqual(len(list(root.iter(f"{{{icons.SVG}}}svg"))), 1, "QtSvg must never receive a skipped nested viewport")
            self.assertNotIn(str(self.directory).encode(), rendered)
            self.assertNotIn(b"file:", rendered)
        self.assertEqual(self.source_path.read_bytes(), LOGO)
        self.assertEqual(list(self.directory.iterdir()), [self.source_path])

    def test_file_url_symlinks_and_catalog_roots(self):
        self.assertEqual(icons.load_icon(self.source_path.as_uri()).kind, "svg")
        link = self.directory / "alias.svg"
        link.symlink_to(self.source_path)
        self.assertEqual(icons.load_icon(link, allowed_roots=[self.directory]).data, icons.load_icon(self.source_path).data)
        outside = self.directory / "approved"
        outside.mkdir()
        escape = outside / "escape.svg"
        escape.symlink_to(self.source_path)
        self.assertIconError("outside-root", icons.load_icon, escape, allowed_roots=[outside])
        for path in ("relative.svg", "https://example.test/logo.svg", "file://server/logo.svg", "file:///tmp/logo.svg?source=remote"):
            with self.subTest(path=path):
                self.assertIconError("invalid-path", icons.load_icon, path)

    def test_source_format_file_and_byte_limits(self):
        directory = self.directory / "folder.svg"
        directory.mkdir()
        self.assertIconError("invalid-file", icons.load_icon, directory)
        self.assertIconError("unreadable-source", icons.load_icon, self.directory / "missing.svg")
        other = self.directory / "legacy.xpm"
        other.write_text("/* XPM */")
        self.assertIconError("unsupported-format", icons.load_icon, other)
        large = self.directory / "large.svg"
        large.write_bytes(b"x" * (icons.MAX_SOURCE_BYTES + 1))
        self.assertIconError("source-too-large", icons.load_icon, large)

    def test_svgz_decompression_is_bounded(self):
        source = self.source(gzip.compress(LOGO), ".svgz")
        self.assertEqual(source.kind, "svg")
        self.assertEqual(source.width, 40)
        with self.assertRaises(icons.IconError) as result:
            self.source(gzip.compress(b" " * (icons.MAX_SOURCE_BYTES + 1)), ".svgz")
        self.assertEqual(result.exception.code, "source-too-large")

    def test_svg_external_references_and_active_content_are_rejected(self):
        samples = [
            b'<!DOCTYPE svg [<!ENTITY read SYSTEM "file:///etc/passwd">]><svg width="2" height="2">&read;</svg>',
            b'<?xml-stylesheet href="https://example.test/icon.css"?><svg width="2" height="2"/>',
            b'<svg width="2" height="2"><script>alert(1)</script></svg>',
            b'<svg width="2" height="2" onload="alert(1)"/>',
            b'<svg width="2" height="2"><foreignObject/></svg>',
            b'<svg width="2" height="2"><animate attributeName="fill"/></svg>',
            b'<svg width="2" height="2"><image href="file:///tmp/private.png"/></svg>',
            b'<svg width="2" height="2"><image href="https://example.test/a.png"/></svg>',
            b'<svg width="2" height="2"><use href="&#104;ttps://example.test/a.svg#id"/></svg>',
            b'<svg width="2" height="2"><style>@import "https://example.test/a.css";</style></svg>',
            b'<svg width="2" height="2"><path style="fill:u\\72l(https://example.test)"/></svg>',
            b'<svg width="2" height="2"><path fill="url( https://example.test/a )"/></svg>',
            b'<svg width="2" height="2" xml:base="file:///etc/"/>',
            b'<svg width="2" height="2"><image href="data:image/svg+xml;base64,PHN2Zy8+"/></svg>',
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                with self.assertRaises(icons.IconError):
                    self.source(sample)

    def test_local_gradients_css_and_unicode_identifiers_are_isolated(self):
        original = b'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="32" height="32">
        <defs><linearGradient id="gradient"><stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/></linearGradient><path id="shape" d="M0 0h20v20H0z"/></defs>
        <style>.color{fill:url(#gradient)} #main{stroke:#112233;stroke-width:1}</style>
        <use id="main" class="color" xlink:href="#shape"/>
        </svg>'''
        source = self.source(original)
        root = ET.fromstring(source.data)
        ids = {node.get("id") for node in root.iter() if node.get("id")}
        self.assertEqual(ids, {"logo-0", "logo-1", "logo-2"})
        self.assertIn(b"url(#logo-0)", source.data)
        self.assertIn(b"stroke:#112233", source.data)
        self.assertNotIn(b"<style", source.data, "source CSS must not restyle the generated frame")
        self.assertIn(b'href="#logo-1"', source.data)
        unicode_svg = '<svg width="32" height="32"><path id="로고" d="M0 0h20v20H0z"/><use href="#로고"/></svg>'.encode()
        self.assertIn(b'href="#logo-0"', self.source(unicode_svg).data)

    def test_editor_metadata_is_removed_without_losing_geometry(self):
        original = b'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="20mm" height="20mm" viewBox="0 0 20 20" inkscape:export-filename="/private/author.png">
        <metadata>private author</metadata><inkscape:namedview/><path d="M0 0h20v20H0z" style="fill:#00ff00;-inkscape-stroke:none"/></svg>'''
        source = self.source(original)
        self.assertNotIn(b"private", source.data)
        self.assertNotIn(b"inkscape", source.data)
        self.assertIn(b"#00ff00", source.data)

    def test_recursive_deep_and_exponentially_expanding_svg_are_rejected(self):
        samples = [
            b'<svg width="2" height="2"><g id="a"><use href="#a"/></g></svg>',
            b'<svg width="2" height="2"><g id="a"><use href="#b"/></g><g id="b"><use href="#a"/></g></svg>',
            b'<svg width="2" height="2">' + b'<g>' * 40 + b'<path/>' + b'</g>' * 40 + b'</svg>',
            b'<svg width="2" height="2"><path d="M1e999 2"/></svg>',
        ]
        for sample in samples:
            with self.subTest(sample=sample[:100]):
                with self.assertRaises(icons.IconError) as result:
                    self.source(sample)
                self.assertEqual(result.exception.code, "svg-complexity")
        definitions = '<path id="a0" d="M0 0h1v1H0z"/>'
        definitions += ''.join(f'<g id="a{i}"><use href="#a{i - 1}"/><use href="#a{i - 1}"/></g>' for i in range(1, 16))
        with self.assertRaises(icons.IconError) as result:
            self.source(f'<svg width="2" height="2"><defs>{definitions}</defs><use href="#a15"/></svg>'.encode())
        self.assertEqual(result.exception.code, "svg-complexity")

    def test_stylesheet_expansion_is_bounded(self):
        rules = ''.join(f'.c{index}{{fill:#ff0000}}' for index in range(257))
        self.assertIconError("svg-complexity", self.source, f'<svg width="20" height="20"><style>{rules}</style><path d="M0 0h20v20z"/></svg>'.encode())

    def test_unterminated_stylesheet_cannot_exhaust_the_worker_deadline(self):
        path = self.directory / "unterminated.svg"
        path.write_bytes(b'<svg width="40" height="40"><style>' + b'a' * 131072
                         + b'</style><path d="M0 0h1v1z"/></svg>')
        code = ("import sys\nfrom apps.lab import icon_renderer as icons\n"
                "try:\n    icons.load_icon(sys.argv[1])\n"
                "except icons.IconError as error:\n    print(error.code)\n")
        # Use a subprocess so a pathological parser is killed instead of
        # wedging this entire regression suite or relying on timing ratios.
        result = subprocess.run([sys.executable, "-B", "-c", code, str(path)],
                                cwd=ROOT, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "unsupported-svg")

    def test_malformed_urls_and_comments_cannot_exhaust_the_worker_deadline(self):
        samples = (
            ('<path fill="' + 'url(' * 32768 + '"/>', "external-reference"),
            ('<path fill="url(' + ' ' * 131068 + '"/>', "external-reference"),
            ('<path style="' + '/*a' * 40000 + '"/>', "invalid-svg"),
            ('<style>' + '/*a' * 40000 + '</style>', "invalid-svg"),
        )
        paths = []
        for index, (body, _) in enumerate(samples):
            path = self.directory / f"malformed-{index}.svg"
            path.write_text('<svg width="40" height="40">' + body + '</svg>', encoding="utf-8")
            paths.append(str(path))
        code = ("import sys\nfrom apps.lab import icon_renderer as icons\n"
                "for path in sys.argv[1:]:\n"
                "    try:\n        icons.load_icon(path)\n"
                "    except icons.IconError as error:\n        print(error.code)\n")
        result = subprocess.run([sys.executable, "-B", "-c", code, *paths],
                                cwd=ROOT, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [code for _, code in samples])

    def test_svg_reference_depth_does_not_depend_on_definition_order(self):
        for tag in ("linearGradient", "use"):
            for reverse in (False, True):
                for edges in (icons.MAX_DEPTH, icons.MAX_DEPTH + 1):
                    definitions = ['<path id="a0" d="M0 0h1v1z"/>' if tag == "use"
                                   else '<linearGradient id="a0"><stop stop-color="#ff0000"/></linearGradient>']
                    definitions.extend(f'<{tag} id="a{i}" href="#a{i - 1}"/>'
                                       for i in range(1, edges + 1))
                    if reverse:
                        definitions.reverse()
                    drawing = (f'<use href="#a{edges}"/>' if tag == "use" else
                               f'<rect width="40" height="40" fill="url(#a{edges})"/>')
                    source = ('<svg width="40" height="40"><defs>' + ''.join(definitions)
                              + '</defs>' + drawing + '</svg>').encode()
                    with self.subTest(tag=tag, reverse=reverse, edges=edges):
                        if edges > icons.MAX_DEPTH:
                            self.assertIconError("svg-complexity", self.source, source)
                        else:
                            self.assertEqual(self.source(source).kind, "svg")

    def test_saved_svg_reference_depth_uses_the_generated_icon_budget(self):
        definitions = '<linearGradient id="a0"><stop stop-color="#ff0000"/></linearGradient>'
        definitions += ''.join(f'<linearGradient id="a{i}" href="#a{i - 1}"/>'
                               for i in range(1, icons.MAX_DEPTH + 6))
        rendered = ('<svg width="256" height="256" viewBox="0 0 64 64"><defs>' + definitions
                    + f'</defs><rect width="64" height="64" fill="url(#a{icons.MAX_DEPTH + 5})"/></svg>').encode()
        self.assertIconError("svg-complexity", icons.validate_rendered_svg, rendered)

    def test_numeric_limits_apply_to_attributes_inline_styles_and_stylesheets(self):
        for property_name in ("stroke-width", "font-size", "stroke-dasharray"):
            for value in ("1e999", "-1e999", "1000001"):
                samples = (
                    f'<svg width="40" height="40"><path {property_name}="{value}" d="M0 0h20v20z"/></svg>',
                    f'<svg width="40" height="40"><path style="{property_name}:{value}" d="M0 0h20v20z"/></svg>',
                    f'<svg width="40" height="40"><style>.logo{{{property_name}:{value}}}</style><path class="logo" d="M0 0h20v20z"/></svg>',
                )
                for sample in samples:
                    with self.subTest(property=property_name, value=value, source=sample):
                        self.assertIconError("svg-complexity", self.source, sample.encode())
        self.assertIn(b"stroke-width:10", self.source(
            b'<svg width="40" height="40"><style>.logo{stroke-width:10}</style><path class="logo" style="stroke-dasharray:1e1 2.5" d="M0 0h20v20z"/></svg>'
        ).data)

    def test_fitting_extreme_viewports_rejects_nonfinite_or_unbounded_transforms(self):
        for viewbox in ("0 0 1e-320 1e-320", "100000 100000 1e-12 1e-12"):
            with self.subTest(viewbox=viewbox):
                source = self.source(f'<svg viewBox="{viewbox}"><path d="M0 0h1v1z"/></svg>'.encode())
                self.assertIconError("source-dimensions", icons.render_icon, source, "Tiny", PALETTE)
        source = self.source(b'<svg viewBox="0 0 0.001 0.002"><rect width="0.001" height="0.002" fill="#ff0000"/></svg>')
        rendered = icons.render_icon(source, "Small", PALETTE)
        self.assertNotIn(b"nan", rendered)
        self.assertNotIn(b"inf", rendered)

    def test_viewport_and_engraving_resources_are_bounded_isolated_and_deterministic(self):
        original = b'''<svg viewBox="0 0 40 20"><defs>
            <linearGradient id="marshmallow-logo-viewport"><stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/></linearGradient>
            <path id="marshmallow-engraving" d="M0 0h40v20H0z"/></defs>
            <use href="#marshmallow-engraving" fill="url(#marshmallow-logo-viewport)"/></svg>'''
        source = self.source(original)
        for style in ("badge", "engraved"):
            rendered = icons.render_icon(source, "Brand", PALETTE, style)
            self.assertEqual(rendered, icons.render_icon(source, "Brand", PALETTE, style))
            root = ET.fromstring(rendered)
            ids = [node.get("id") for node in root.iter() if node.get("id")]
            self.assertEqual(len(ids), len(set(ids)))
            viewport = root.find(f'.//{{{icons.SVG}}}mask[@id="marshmallow-logo-viewport"]')
            self.assertEqual(viewport.get("maskUnits"), "userSpaceOnUse")
            self.assertEqual(tuple(viewport.get(key) for key in ("x", "y", "width", "height")), ("12", "21", "40", "20"))
            if style == "engraved":
                effect = root.find(f'.//{{{icons.SVG}}}filter[@id="marshmallow-engraving"]')
                self.assertEqual(effect.get("filterUnits"), "userSpaceOnUse")
                self.assertEqual(tuple(effect.get(key) for key in ("x", "y", "width", "height")), ("12", "11", "40", "40"))
            # A subsequent PNG export performs this validation again. Generated
            # resources and remapped original IDs must still resolve correctly.
            icons._clean_svg(rendered, limit=icons.MAX_RENDER_BYTES)
        self.assertEqual((self.directory / "fixture.svg").read_bytes(), original)

    def test_generated_icon_validation_preserves_bytes_and_rejects_forged_content(self):
        source = icons.load_icon(self.source_path)
        for style in icons.STYLES:
            rendered = icons.render_icon(source, "Brand", PALETTE, style)
            before = bytes(rendered)
            self.assertIsNone(icons.validate_rendered_svg(rendered))
            self.assertEqual(rendered, before)
        forged = (
            b'<svg width="40" height="40"><script>unsafe()</script></svg>',
            b'<svg width="40" height="40"><image href="file:///private/source.png"/></svg>',
            b'<svg width="40" height="40"><image href="https://example.test/source.png"/></svg>',
            b'<svg width="40" height="40"><metadata><script>unsafe()</script></metadata></svg>',
            b'<svg width="40" height="40" xmlns:i="http://www.inkscape.org/namespaces/inkscape"><i:metadata><script>unsafe()</script></i:metadata></svg>',
        )
        for content in forged:
            with self.subTest(content=content):
                with self.assertRaises(icons.IconError):
                    icons.validate_rendered_svg(content)
        self.assertIconError("source-too-large", icons.validate_rendered_svg, b"x" * (icons.MAX_RENDER_BYTES + 1))
        for width, height, viewbox in ((100000, 100000, "0 0 64 64"), (32, 100000, "0 0 64 64"),
                                      (256, 256, "0 0 100000 100000"), (256, 256, "-100 0 64 64")):
            with self.subTest(width=width, height=height, viewbox=viewbox):
                forged = f'<svg width="{width}" height="{height}" viewBox="{viewbox}"><rect width="64" height="64"/></svg>'.encode()
                self.assertIconError("source-dimensions", icons.validate_rendered_svg, forged)

    def test_generated_validation_has_wrapper_headroom_without_relaxing_source_limits(self):
        deep = b'<svg width="40" height="40">' + b'<g>' * (icons.MAX_DEPTH - 2) + b'<path d="M0 0h1v1z"/>' + b'</g>' * (icons.MAX_DEPTH - 2) + b'</svg>'
        wide = b'<svg width="40" height="40">' + b'<path d="M0 0h1v1z"/>' * (icons.MAX_NODES - 1) + b'</svg>'
        # Source expansion cost is 16,383 (one under the source budget).
        expanded = (b'<svg width="40" height="40"><defs><g id="shape">' + b'<path/>' * 14
                    + b'</g></defs>' + b'<use href="#shape"/>' * 1022 + b'<path/>' * 14 + b'</svg>')
        for content in (deep, wide, expanded):
            source = self.source(content)
            for style in ("badge", "engraved"):
                with self.subTest(source_size=len(content), style=style):
                    self.assertIsNone(icons.validate_rendered_svg(icons.render_icon(source, "Bounded", PALETTE, style)))
        too_deep = deep.replace(b'<path d="M0 0h1v1z"/>', b'<g><path d="M0 0h1v1z"/></g>')
        too_wide = wide.replace(b'</svg>', b'<path/></svg>')
        for content in (too_deep, too_wide):
            self.assertIconError("svg-complexity", self.source, content)

    def test_png_validation_and_metadata_removal_preserve_pixels(self):
        original = png(metadata=True)
        source = self.source(original, ".png")
        self.assertEqual((source.kind, source.width, source.height), ("png", 2, 2))
        self.assertNotIn(b"private original path", source.data)
        self.assertEqual(source.data, png())
        rendered = icons.render_icon(source, "Raster", PALETTE)
        root = ET.fromstring(rendered)
        image = root.find(f"{{{icons.SVG}}}image")
        self.assertEqual(base64.b64decode(image.get(f"{{{icons.XLINK}}}href").split(",", 1)[1]), png())
        interlaced = self.source(png(1, 1, raw=b'\0\xff\0\0\xff', interlace=1), ".png")
        self.assertEqual(interlaced.width, 1)

    def test_png_bombs_corruption_and_animation_are_rejected(self):
        damaged = bytearray(png())
        damaged[-1] ^= 1
        samples = [bytes(damaged), png(raw=b"\0" * 1000000), png(raw=b"\x05" + b"\0" * 17), png() + b"extra"]
        animated = png()
        animated = animated[:33] + chunk(b"acTL", struct.pack(">II", 2, 0)) + animated[33:]
        for sample in samples + [animated]:
            with self.subTest(size=len(sample)):
                with self.assertRaises(icons.IconError):
                    self.source(sample, ".png")
        with self.assertRaises(icons.IconError) as result:
            self.source(png(2049, 1), ".png")
        self.assertEqual(result.exception.code, "source-dimensions")

    def test_embedded_png_is_verified_and_references_stay_internal(self):
        original = b'<svg width="20" height="20"><image width="20" height="20" href="data:image/png;base64,' + base64.b64encode(png(metadata=True)) + b'"/></svg>'
        source = self.source(original)
        self.assertNotIn(base64.b64encode(b"private original path"), source.data)
        self.assertIn(base64.b64encode(png()), source.data)
        self.assertIconError("invalid-png", self.source, b'<svg width="2" height="2"><image href="data:image/png;base64,AAAA"/></svg>')

    def test_render_settings_and_caller_created_source_are_validated(self):
        source = icons.load_icon(self.source_path)
        for size in (0, 31, 513, True, 128.5):
            self.assertIconError("invalid-size", icons.render_icon, source, "Brand", PALETTE, size=size)
        for radius in (float("nan"), 3, 25, True):
            self.assertIconError("invalid-radius", icons.render_icon, source, "Brand", PALETTE, radius=radius)
        self.assertIconError("invalid-style", icons.render_icon, source, "Brand", PALETTE, "remote")
        self.assertIconError("missing-source", icons.render_icon, None, "Brand", PALETTE)
        self.assertIconError("invalid-palette", icons.render_icon, source, "Brand", {**PALETTE, "berry": "url(https://example.test)"})
        self.assertIconError("invalid-name", icons.render_icon, None, "", PALETTE, "monogram")
        malicious = icons.SourceIcon(b'<svg width="2" height="2" onload="attack()"/>', "svg", 2, 2)
        self.assertIconError("unsafe-svg", icons.render_icon, malicious, "Brand", PALETTE)

    def test_monograms_are_explicit_escaped_and_support_korean(self):
        for name, expected in (("Open Studio", "OS"), ("Blender", "BL"), ("마시멜로", "마"), ("🎨", "?")):
            with self.subTest(name=name):
                root = ET.fromstring(icons.render_icon(None, name, PALETTE, "monogram"))
                self.assertEqual(root.find(f"{{{icons.SVG}}}text").text, expected)
        result = icons.render_icon(None, '</title><script>name</script>', PALETTE, "monogram")
        self.assertNotIn(b"<script>", result)
        self.assertIn(b"&lt;script&gt;", result)

    def test_full_catalog_name_limit_remains_available_in_every_style(self):
        source = icons.load_icon(self.source_path)
        for style in icons.STYLES:
            value = icons.render_icon(source, "A" * 256, PALETTE, style)
            self.assertTrue(ET.fromstring(value).find(f"{{{icons.SVG}}}title").text.startswith("A" * 160))
        self.assertIconError("invalid-name", icons.render_icon, source, "A" * 257, PALETTE)


try:
    HAS_QT = importlib.util.find_spec("PySide6.QtSvg") is not None
except ModuleNotFoundError:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "Optional pixel verification needs PySide6.QtSvg; pure SVG tests remain available.")
class OptionalQtRendererTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QImage
        cls.QImage = QImage
        cls.source = icons.SourceIcon(LOGO, "svg", 40, 40)

    def image(self, style="badge", size=128, source=None, name="Open Studio"):
        svg = icons.render_icon(source or self.source, name, PALETTE, style, size=size)
        data = icons.rasterize_svg(svg, size=size)
        return self.QImage.fromData(data, "PNG")

    def test_png_output_has_requested_size_transparency_and_actual_logo_pixels(self):
        for size in (32, 64, 256, 512):
            with self.subTest(size=size):
                image = self.image(size=size)
                self.assertEqual((image.width(), image.height()), (size, size))
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                self.assertEqual(image.pixelColor(round(size * 20 / 64), round(size * 31 / 64)).name(), "#ff0000")
                self.assertEqual(image.pixelColor(round(size * 44 / 64), round(size * 31 / 64)).name(), "#0000ff")

    def test_engraving_retains_logo_detail_in_a_theme_ink_range(self):
        badge, engraved = self.image(), self.image("engraved")
        left, right = engraved.pixelColor(40, 62), engraved.pixelColor(88, 62)
        self.assertNotEqual(left.name(), right.name(), "luminance detail must survive recoloring")
        self.assertNotEqual(left.name(), "#ff0000")
        self.assertNotEqual(right.name(), "#0000ff")
        self.assertEqual(left.alpha(), 255)
        self.assertGreater(left.red(), right.red())
        self.assertEqual(engraved.pixelColor(16, 62), badge.pixelColor(16, 62), "the effect only recolors the original logo")

    def test_png_original_and_monogram_both_draw_inside_the_surface(self):
        source = icons.SourceIcon(png(), "png", 2, 2)
        image = self.image(source=source)
        self.assertEqual(image.pixelColor(64, 62).name(), "#ff0000")
        monogram = self.image("monogram")
        ink_pixels = sum(monogram.pixelColor(x, y).name() == PALETTE["berry"].lower() for x in range(32, 96) for y in range(32, 96))
        self.assertGreater(ink_pixels, 50, "the monogram must draw text, not only its background")

    def test_negative_non_square_viewbox_keeps_aspect_ratio_and_position(self):
        logo = b'<svg viewBox="-10 -5 40 20"><rect x="-10" y="-5" width="40" height="20" fill="#00ff00"/></svg>'
        image = self.image(source=icons.SourceIcon(logo, "svg", 40, 20))
        self.assertEqual(image.pixelColor(64, 62).name(), "#00ff00")
        self.assertEqual(image.pixelColor(64, 30).name(), PALETTE["card"].lower())

    def test_source_stylesheet_cannot_recolor_the_generated_badge(self):
        logo = b'<svg width="40" height="40"><style>rect{fill:#00ff00}</style><rect width="40" height="40"/></svg>'
        image = self.image(source=icons.SourceIcon(logo, "svg", 40, 40))
        self.assertEqual(image.pixelColor(64, 62).name(), "#00ff00")
        self.assertEqual(image.pixelColor(16, 62).name(), PALETTE["card"].lower())

    def test_svg_viewport_contains_overflow_in_badge_and_engraved_output(self):
        # Artwork outside the original viewBox must not cover the new frame,
        # the letterbox area of a non-square logo, or the transparent corners.
        logo = b'<svg viewBox="0 0 40 20"><rect x="-50" y="-50" width="140" height="120" fill="#00ff00"/></svg>'
        source = icons.SourceIcon(logo, "svg", 40, 20)
        for style in ("badge", "engraved"):
            with self.subTest(style=style):
                image = self.image(style, source=source)
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                self.assertEqual(image.pixelColor(16, 62).name(), PALETTE["card"].lower())
                self.assertEqual(image.pixelColor(64, 30).name(), PALETTE["card"].lower())
                self.assertEqual(image.pixelColor(64, 62).alpha(), 255)
                if style == "badge":
                    self.assertEqual(image.pixelColor(64, 62).name(), "#00ff00")
                else:
                    self.assertNotEqual(image.pixelColor(64, 62).name(), "#00ff00")


if __name__ == "__main__":
    unittest.main()
