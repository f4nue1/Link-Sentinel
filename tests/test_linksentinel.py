"""Unit and integration tests for LinkSentinel (run with: python -m unittest)."""
import io
import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from linksentinel import anchors, media, parser
from linksentinel.checker import Checker
from linksentinel.cli import main
from linksentinel.models import RefKind, Status
from linksentinel.report import grade_for, summarize


def valid_png() -> bytes:
    def chunk(typ, data):
        return struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00"))
            + chunk(b"IEND", b""))


class ParserTests(unittest.TestCase):
    def kinds(self, text):
        return [(r.kind, r.target) for r in parser.parse(text).references]

    def test_inline_link_and_image(self):
        refs = parser.parse("[a](page.md) and ![alt](img.png)").references
        self.assertEqual(refs[0].kind, RefKind.INLINE_LINK)
        self.assertEqual(refs[0].target, "page.md")
        self.assertEqual(refs[1].kind, RefKind.INLINE_IMAGE)
        self.assertTrue(refs[1].is_media)

    def test_link_with_title_and_angle_dest(self):
        refs = parser.parse('[a](page.md "t") [b](<has space.md>)').references
        self.assertEqual(refs[0].target, "page.md")
        self.assertEqual(refs[1].target, "has space.md")

    def test_autolink_and_email(self):
        refs = parser.parse("<https://x.com> and <me@x.com>").references
        self.assertEqual(refs[0].target, "https://x.com")
        self.assertEqual(refs[1].target, "me@x.com")
        self.assertTrue(all(r.kind == RefKind.AUTOLINK for r in refs))

    def test_reference_definition_and_usage(self):
        text = "Use [the api][api] here.\n\n[api]: guide/api.md"
        result = parser.parse(text)
        self.assertIn("api", result.definitions)
        self.assertEqual(result.definitions["api"], "guide/api.md")
        self.assertEqual(result.usages[0].label, "api")

    def test_collapsed_reference(self):
        result = parser.parse("[api][]\n\n[api]: x.md")
        self.assertEqual(result.usages[0].label, "api")

    def test_fenced_code_is_ignored(self):
        text = "```\n[x](broken.md)\n```\n[y](real.md)"
        targets = [r.target for r in parser.parse(text).references]
        self.assertEqual(targets, ["real.md"])

    def test_inline_code_is_ignored(self):
        targets = [r.target for r in parser.parse("`[x](broken.md)` [y](real.md)").references]
        self.assertEqual(targets, ["real.md"])

    def test_nested_badge_image(self):
        refs = parser.parse("[![alt](badge.svg)](target.md)").references
        targets = {r.target for r in refs}
        self.assertIn("badge.svg", targets)
        self.assertIn("target.md", targets)

    def test_html_tags(self):
        text = '<a href="page.md">x</a> <img src="pic.png">'
        kinds = {r.kind: r.target for r in parser.parse(text).references}
        self.assertEqual(kinds[RefKind.HTML_LINK], "page.md")
        self.assertEqual(kinds[RefKind.HTML_IMAGE], "pic.png")

    def test_line_numbers(self):
        refs = parser.parse("line one\n[a](b.md)\n").references
        self.assertEqual(refs[0].line, 2)


class AnchorTests(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(anchors.slugify("Hello World"), "hello-world")
        self.assertEqual(anchors.slugify("API & Config!"), "api--config")
        self.assertEqual(anchors.slugify("`code` *bold*"), "code-bold")

    def test_extract_and_dedupe(self):
        found = anchors.extract_anchors("# Title\n## Title\n### Setup Guide")
        self.assertIn("title", found)
        self.assertIn("title-1", found)
        self.assertIn("setup-guide", found)

    def test_explicit_id(self):
        found = anchors.extract_anchors("## Heading {#custom-id}")
        self.assertIn("custom-id", found)

    def test_setext_heading(self):
        found = anchors.extract_anchors("My Heading\n==========\n")
        self.assertIn("my-heading", found)

    def test_anchor_matches(self):
        a = {"installation"}
        self.assertTrue(anchors.anchor_matches("installation", a))
        self.assertTrue(anchors.anchor_matches("Installation", a))
        self.assertFalse(anchors.anchor_matches("nope", a))


class MediaTests(unittest.TestCase):
    def test_valid_png(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ok.png"
            p.write_bytes(valid_png())
            self.assertIsNone(media.validate_media(p))

    def test_corrupt_png(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.png"
            p.write_bytes(b"not a png")
            self.assertIsNotNone(media.validate_media(p))

    def test_empty_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "empty.png"
            p.write_bytes(b"")
            self.assertIn("empty", media.validate_media(p))

    def test_valid_svg(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.svg"
            p.write_text("<svg></svg>")
            self.assertIsNone(media.validate_media(p))


class CheckerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, content, binary=False):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if binary:
            p.write_bytes(content)
        else:
            p.write_text(content)
        return p

    def statuses(self, reports):
        return [(r.target, r.status) for rep in reports for r in rep.results]

    def test_local_file_ok_and_broken(self):
        self.write("target.md", "# Hi")
        self.write("index.md", "[ok](target.md) and [bad](missing.md)")
        reports = Checker(self.root).run([self.root])
        statuses = dict(self.statuses(reports))
        self.assertEqual(statuses["target.md"], Status.OK)
        self.assertEqual(statuses["missing.md"], Status.BROKEN)

    def test_anchor_validation(self):
        self.write("doc.md", "# Real Heading\n\n[good](#real-heading) [bad](#ghost)")
        reports = Checker(self.root).run([self.root])
        statuses = dict(self.statuses(reports))
        self.assertEqual(statuses["#real-heading"], Status.OK)
        self.assertEqual(statuses["#ghost"], Status.BROKEN)

    def test_cross_file_anchor(self):
        self.write("a.md", "# Top\n## Section One")
        self.write("b.md", "[x](a.md#section-one) [y](a.md#nope)")
        reports = Checker(self.root).run([self.root])
        statuses = dict(self.statuses(reports))
        self.assertEqual(statuses["a.md#section-one"], Status.OK)
        self.assertEqual(statuses["a.md#nope"], Status.BROKEN)

    def test_corrupt_media(self):
        self.write("logo.png", valid_png(), binary=True)
        self.write("bad.png", b"nope", binary=True)
        self.write("doc.md", "![ok](logo.png) ![bad](bad.png)")
        reports = Checker(self.root).run([self.root])
        statuses = dict(self.statuses(reports))
        self.assertEqual(statuses["logo.png"], Status.OK)
        self.assertEqual(statuses["bad.png"], Status.CORRUPT)

    def test_undefined_reference(self):
        self.write("doc.md", "See [the thing][missing-label].")
        reports = Checker(self.root).run([self.root])
        statuses = [r.status for r in reports[0].results]
        self.assertIn(Status.BROKEN, statuses)

    def test_external_skipped(self):
        self.write("doc.md", "[x](https://example.com) <https://y.com>")
        reports = Checker(self.root, check_external=False).run([self.root])
        statuses = [r.status for r in reports[0].results]
        self.assertTrue(all(s == Status.EXTERNAL for s in statuses))

    def test_email_autolink_is_external(self):
        self.write("doc.md", "Contact <support@example.com> please.")
        reports = Checker(self.root).run([self.root])
        statuses = dict(self.statuses(reports))
        self.assertEqual(statuses["support@example.com"], Status.EXTERNAL)

    def test_exclude_glob(self):
        self.write("keep.md", "[x](missing.md)")
        self.write("vendor/skip.md", "[y](alsomissing.md)")
        reports = Checker(self.root, excludes=["vendor/*"]).run([self.root])
        files = {Path(rep.file).name for rep in reports}
        self.assertIn("keep.md", files)
        self.assertNotIn("skip.md", files)


class ReportTests(unittest.TestCase):
    def test_grades(self):
        self.assertEqual(grade_for(100), "A")
        self.assertEqual(grade_for(88), "B")
        self.assertEqual(grade_for(72), "C")
        self.assertEqual(grade_for(55), "D")
        self.assertEqual(grade_for(10), "F")

    def test_summary_excludes_external_from_score(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / "doc.md").write_text(
            "[ext](https://example.com) [bad](missing.md) [ok](doc.md)")
        reports = Checker(root).run([root])
        summary = summarize(reports)
        self.assertEqual(summary.external, 1)
        # score considers only the 2 local refs (1 ok / 2) = 50%
        self.assertEqual(summary.score, 50.0)
        tmp.cleanup()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            code = main(args)
        finally:
            sys.stdout, sys.stderr = old_out, old_err
        return code, out.getvalue(), err.getvalue()

    def test_exit_nonzero_on_broken(self):
        (self.root / "doc.md").write_text("[bad](missing.md)")
        code, _, _ = self.run_cli([str(self.root), "--no-color"])
        self.assertEqual(code, 1)

    def test_exit_zero_when_clean(self):
        (self.root / "a.md").write_text("# Title")
        (self.root / "doc.md").write_text("[ok](a.md) [anchor](a.md#title)")
        code, _, _ = self.run_cli([str(self.root), "--no-color"])
        self.assertEqual(code, 0)

    def test_json_output(self):
        (self.root / "doc.md").write_text("[bad](missing.md)")
        code, out, _ = self.run_cli([str(self.root), "--json"])
        payload = json.loads(out)
        self.assertEqual(payload["summary"]["broken"], 1)
        self.assertEqual(payload["tool"], "linksentinel")

    def test_fail_under(self):
        (self.root / "a.md").write_text("# Title")
        (self.root / "doc.md").write_text("[ok](a.md) [bad](missing.md)")
        code, _, _ = self.run_cli([str(self.root), "--fail-under", "40", "--no-color"])
        self.assertEqual(code, 0)  # 50% >= 40
        code, _, _ = self.run_cli([str(self.root), "--fail-under", "60", "--no-color"])
        self.assertEqual(code, 1)  # 50% < 60

    def test_missing_path(self):
        code, _, err = self.run_cli(["/no/such/path/here"])
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
