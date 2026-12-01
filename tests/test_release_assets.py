from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.verify_release_assets import verify_assets


class ReleaseAssetsTest(unittest.TestCase):
    def test_manifest_must_bind_exactly_both_uploaded_files(self):
        wheel, source = "pkg-0.1a1-py3-none-any.whl", "pkg-0.1a1.tar.gz"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / wheel).write_bytes(b"wheel")
            (root / source).write_bytes(b"source")
            manifest = root / "SHA256SUMS"
            a = f"{sha256(b'wheel').hexdigest()}  {wheel}\n"
            b = f"{sha256(b'source').hexdigest()}  {source}\n"
            for content in (a, b, a + b + a, a + b + f"{'0' * 64}  unexpected.whl\n",
                            a + b.replace(source, "../" + source)):
                with self.subTest(content=content):
                    manifest.write_text(content, encoding="ascii")
                    with self.assertRaises(ValueError):
                        verify_assets(root, {wheel, source})
            manifest.write_text(a + b, encoding="ascii")
            verify_assets(root, {wheel, source})
            extra = root / "extra.whl"
            extra.write_bytes(b"extra")
            with self.assertRaisesRegex(ValueError, "release directory"):
                verify_assets(root, {wheel, source})
            extra.unlink()
            (root / source).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "SHA-256 does not match"):
                verify_assets(root, {wheel, source})
