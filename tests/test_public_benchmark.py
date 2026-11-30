import hashlib
import io
import json
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from distillanything.codec import Invalid
from examples.public_benchmark import (Source, make_case, python_doc_cases, spdx_cases, ucd_cases,
                                       verify_source)


class PublicBenchmarkTest(unittest.TestCase):
    def test_source_checksums_are_verified_before_use(self):
        source = Source("fixture", "https://example.com", hashlib.sha256(b"known").hexdigest())
        verify_source(b"known", source)
        with self.assertRaises(Invalid):
            verify_source(b"altered", source)

    def test_variant_cases_share_a_split(self):
        cohort = (make_case(ident, "same_file", value, "x") for ident, value in
                  (("a", "x\n"), ("b", "x\r\n")))
        left, right = cohort
        self.assertEqual(left["split"], right["split"])

    def test_spdx_label_preserves_display_name_and_normalizes_ascii_identifier(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            data = {"licenseListVersion": "3.26.0", "licenses": [{"licenseId": "GPL-3.0+",
                                                                "name": "GNU General Public License"}]}
            (directory / "spdx-licenses.json").write_text(json.dumps(data), encoding="utf-8")
            original, critical = spdx_cases(directory)
        self.assertEqual(original["expected"], {"licenseId": "gpl-3.0+", "name": "GNU General Public License"})
        self.assertEqual(original["cluster"], "spdx_gpl")
        self.assertTrue(critical["critical"])
        self.assertFalse(critical["supported"])

    def test_unicode_simple_and_full_mappings_come_from_tables(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            rows = {
                "UnicodeData.txt": "\n".join(";".join([source, "name", *([""] * 11), target, ""])
                                             for source, target in (("0041", "0061"), ("0130", "0069"))),
                "Blocks.txt": "0000..007F; Basic Latin\n0100..017F; Latin Extended-A\n",
                "SpecialCasing.txt": "0130; 0069 0307; 0130; 0130; # unconditional\n"
                                     "0130; 0069; 0130; 0130; tr; # conditional\n",
            }
            for name, text in rows.items():
                (directory / name).write_text(text, encoding="utf-8")
            simple, full, critical = ucd_cases(directory)
        self.assertEqual(simple["expected"], "a")
        self.assertEqual(full["expected"], "i\u0307")
        self.assertEqual(full["cluster"], "ucd_Latin Extended-A")
        self.assertTrue(critical["critical"])

    def test_doc_variants_preserve_internal_lines_and_skip_author_fields(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            text = "\n" + "A long module introduction.\n" * 10
            with tarfile.open(directory / "Python-3.13.0.tar.xz", "w:xz") as archive:
                paths = (("foo.rst", text), ("author.rst", ":Author: Example Name\n" + text))
                for name, contents in paths:
                    raw = contents.encode()
                    member = tarfile.TarInfo("Python-3.13.0/Doc/library/" + name)
                    member.size = len(raw)
                    archive.addfile(member, io.BytesIO(raw))
            lf, crlf, critical = python_doc_cases(directory)
        self.assertEqual(lf["id"], "foo_lf")
        self.assertEqual(lf["expected"], crlf["expected"])
        self.assertEqual(lf["split"], crlf["split"])
        self.assertIn("\r\n", crlf["input"])
        self.assertNotIn("\r", crlf["expected"])
        self.assertTrue(critical["critical"])
