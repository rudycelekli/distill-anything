from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from scripts.reproduce_release import _archive_contents, _export, _match_assets
from scripts.verify_release_assets import verify_assets


class ReleaseAssetsTest(unittest.TestCase):
    def test_archive_check_rejects_rechecksummed_content_changes(self):
        def wheel_file(path, content, compression=ZIP_STORED):
            with ZipFile(path, "w", compression=compression) as archive:
                archive.writestr("module.py", content)

        def source_file(path, content):
            with tarfile.open(path, "w:gz") as archive:
                info = tarfile.TarInfo("pkg/module.py")
                info.size = len(content)
                archive.addfile(info, BytesIO(content))

        with TemporaryDirectory() as temp:
            root = Path(temp)
            wheel = root / "pkg-0.1-py3-none-any.whl"
            source = root / "pkg-0.1.tar.gz"
            wheel_file(wheel, b"original")
            source_file(source, b"original")
            for changed in (None, wheel, source):
                with self.subTest(changed=changed):
                    rel = root / ("repacked" if changed is None else changed.suffix)
                    rel.mkdir()
                    new_wheel, new_source = rel / wheel.name, rel / source.name
                    wheel_file(new_wheel, b"changed" if changed == wheel else b"original", ZIP_DEFLATED)
                    source_file(new_source, b"changed" if changed == source else b"original")
                    assets = rel / "assets"
                    _export(assets, new_wheel, new_source)
                    verify_assets(assets, {wheel.name, source.name})
                    if changed is None:
                        _match_assets(assets, wheel, source)
                    else:
                        with self.assertRaisesRegex(ValueError, "do not match the Git build"):
                            _match_assets(assets, wheel, source)

    def test_archive_member_must_have_an_unambiguous_path(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "candidate.whl"
            for name in ("../module.py", "/module.py", "pkg//module.py", "C:/module.py"):
                with self.subTest(name=name):
                    with ZipFile(path, "w") as archive:
                        archive.writestr(name, b"module")
                    with self.assertRaisesRegex(ValueError, "invalid distribution member path"):
                        _archive_contents(path)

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
