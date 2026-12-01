"""Reproduce the wheel and source distribution from a clean Git revision."""
import argparse
from gzip import GzipFile
from hashlib import file_digest
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
import tarfile
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import zlib

if __package__:
    from .verify_release_assets import verify_assets
else:
    from verify_release_assets import verify_assets


REQUIRED_SOURCE_FILES = {
    "distillanything/webhook-template.json",
    "docs/developer-trial.md",
    "examples/workflows/webhook-scaffold.json",
    "experiments/native-webhook-py/Cargo.lock",
    "experiments/native-webhook/src/parser.rs",
    "native/line-normalization/Cargo.toml",
    "native/line-normalization/src/main.rs",
    "results/webhook/extension-holdout.json",
    "schemas/workflow-v1.schema.json",
    "schemas/webhook-scaffold-v1.schema.json",
    "scripts/verify_release_assets.py",
}


def _sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _check_source(archive):
    with tarfile.open(archive, "r:gz") as source:
        files = {str(PurePosixPath(*PurePosixPath(entry.name).parts[1:]))
                 for entry in source if entry.isfile()}
    missing = REQUIRED_SOURCE_FILES - files
    if missing:
        raise ValueError("source distribution omitted " + ", ".join(sorted(missing)))
    for name in files:
        parts = PurePosixPath(name).parts
        if {"target", "artifacts", ".git", ".research", "DistillAnything_Success_Criteria.docx"} & set(parts):
            raise ValueError(f"source distribution contains a local-only file: {name}")


def _archive_path(name):
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or "\\" in name or ":" in name or ".." in path.parts or str(path) != name:
        raise ValueError(f"invalid distribution member path: {name!r}")
    return path


def _archive_contents(path):
    """Commit to file paths, executable bits, and contents, independent of compression."""
    entries = {}
    seen = set()
    total = 0

    def add(name, directory, size, mode, open_member):
        nonlocal total
        name = str(_archive_path(name.removesuffix("/") if directory else name))
        if name in seen:
            raise ValueError(f"duplicate distribution member: {name}")
        seen.add(name)
        total += size
        if len(seen) > 20_000 or total > 128 * 1024 * 1024:
            raise ValueError("distribution exceeds inspection limits")
        if directory:
            entries[name] = None
        else:
            with open_member() as stream:
                entries[name] = (mode & 0o111, file_digest(stream, "sha256").hexdigest())

    if path.suffix == ".whl":
        with ZipFile(path) as archive:
            for info in archive.infolist():
                mode = info.external_attr >> 16
                if (mode & 0o170000) not in (0, 0o040000 if info.is_dir() else 0o100000):
                    raise ValueError("wheel contains a non-regular entry")
                add(info.filename, info.is_dir(), info.file_size, mode, lambda: archive.open(info))
    else:
        with tarfile.open(path, "r|gz") as archive:
            for info in archive:
                if not (info.isdir() or info.isfile()):
                    raise ValueError("source distribution contains a non-regular entry")
                add(info.name, info.isdir(), info.size, info.mode, lambda: archive.extractfile(info))
    return entries


def _normalize_source(source, directory, epoch):
    """Write the same source payload with canonical tar and gzip metadata."""
    _archive_contents(source)
    directory.mkdir()
    target = directory / source.name
    with (tarfile.open(source, "r:gz") as original, target.open("xb") as raw,
          GzipFile(filename="", mode="wb", fileobj=raw, mtime=epoch) as compressed,
          tarfile.open(fileobj=compressed, mode="w|", format=tarfile.PAX_FORMAT) as normalized):
        for member in sorted(original.getmembers(), key=lambda entry: entry.name):
            entry = tarfile.TarInfo(member.name)
            entry.mtime = epoch
            if member.isdir():
                entry.type = tarfile.DIRTYPE
                entry.mode = 0o755
                normalized.addfile(entry)
            else:
                entry.mode = 0o644 | (member.mode & 0o111)
                entry.size = member.size
                with original.extractfile(member) as payload:
                    normalized.addfile(entry, payload)
    return target


def _match_assets(directory, wheel, source, *, exact=False):
    verify_assets(directory, {wheel.name, source.name})
    for built in (wheel, source):
        existing = directory / built.name
        if exact and _sha256(built) != _sha256(existing):
            raise ValueError(f"bytes of {built.name} do not match the Git build")
        if not exact and _archive_contents(built) != _archive_contents(existing):
            raise ValueError(f"contents of {built.name} do not match the Git build")


def _export(directory, wheel, source):
    directory.mkdir()
    for built in (wheel, source):
        copyfile(built, directory / built.name)
    manifest = "".join(f"{_sha256(built)}  {built.name}\n" for built in (wheel, source))
    (directory / "SHA256SUMS").write_text(manifest, encoding="ascii", newline="\n")


def reproduce(repo, revision, *, assets=None, exact=False, export=None):
    if exact and assets is None:
        raise ValueError("exact comparison requires release assets")
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"], cwd=repo, text=True
    ).strip()
    epoch = subprocess.check_output(["git", "show", "-s", "--format=%ct", commit], cwd=repo, text=True).strip()
    env = dict(os.environ, SOURCE_DATE_EPOCH=epoch)
    with TemporaryDirectory(prefix="distill-package-replay-") as temp:
        root = Path(temp)
        checkout, direct, rebuilt = (root / name for name in ("checkout", "direct", "rebuilt"))
        snapshot = subprocess.check_output(["git", "archive", "--format=tar", commit], cwd=repo)
        with tarfile.open(fileobj=BytesIO(snapshot)) as snapshot_archive:
            snapshot_archive.extractall(checkout, filter="data")
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--sdist", "--wheel",
                        "--outdir", str(direct), str(checkout)],
                       cwd=root, env=env, stdout=sys.stderr, check=True)
        source, = direct.glob("*.tar.gz")
        wheel, = direct.glob("*.whl")
        source = _normalize_source(source, root / "normalized", int(epoch))
        _check_source(source)
        subprocess.run([sys.executable, "-m", "pip", "--disable-pip-version-check", "--no-cache-dir", "wheel", "--no-deps",
                        "--no-build-isolation", str(source), "--wheel-dir", str(rebuilt)],
                       cwd=root, env=env, stdout=sys.stderr, check=True)
        rebuilt_wheel, = rebuilt.glob("*.whl")
        wheel_sha256 = _sha256(wheel)
        if rebuilt_wheel.name != wheel.name or _sha256(rebuilt_wheel) != wheel_sha256:
            raise ValueError("building the source distribution did not reproduce the checkout wheel")
        if assets is not None:
            _match_assets(assets, wheel, source, exact=exact)
        if export is not None:
            _export(export, wheel, source)
        return {"commit": commit, "source_date_epoch": int(epoch), "python": platform.python_version(),
                "platform": platform.system(), "zlib": zlib.ZLIB_RUNTIME_VERSION,
                "build": version("build"), "setuptools": version("setuptools"),
                "source": {"name": source.name, "sha256": _sha256(source)},
                "wheel": {"name": wheel.name, "sha256": wheel_sha256}, "status": "match",
                **({"release_asset_contents": "match", "release_asset_bytes": "match" if exact else None}
                   if assets is not None else {})}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD", help="Git revision to build")
    parser.add_argument("--assets", type=Path, help="verify existing release assets against the Git build")
    parser.add_argument("--exact", action="store_true", help="require byte-for-byte matches with --assets")
    parser.add_argument("--export", type=Path, help="export checked distributions and checksums to a new directory")
    args = parser.parse_args()
    print(json.dumps(reproduce(Path(__file__).resolve().parents[1], args.revision,
                               assets=args.assets, exact=args.exact, export=args.export), sort_keys=True))
