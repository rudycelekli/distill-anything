"""Check that a Git revision and its source distribution build the same wheel."""
import argparse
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
from tempfile import TemporaryDirectory
import zlib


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


def reproduce(repo, revision):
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
        _check_source(source)
        subprocess.run([sys.executable, "-m", "pip", "--disable-pip-version-check", "--no-cache-dir", "wheel", "--no-deps",
                        "--no-build-isolation", str(source), "--wheel-dir", str(rebuilt)],
                       cwd=root, env=env, stdout=sys.stderr, check=True)
        rebuilt_wheel, = rebuilt.glob("*.whl")
        wheel_sha256 = _sha256(wheel)
        if rebuilt_wheel.name != wheel.name or _sha256(rebuilt_wheel) != wheel_sha256:
            raise ValueError("building the source distribution did not reproduce the checkout wheel")
        return {"commit": commit, "source_date_epoch": int(epoch), "python": platform.python_version(),
                "platform": platform.system(), "zlib": zlib.ZLIB_RUNTIME_VERSION,
                "build": version("build"), "setuptools": version("setuptools"),
                "source": {"name": source.name, "sha256": _sha256(source)},
                "wheel": {"name": wheel.name, "sha256": wheel_sha256}, "status": "match"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD", help="Git revision to build")
    args = parser.parse_args()
    print(json.dumps(reproduce(Path(__file__).resolve().parents[1], args.revision), sort_keys=True))
