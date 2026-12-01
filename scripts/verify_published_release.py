"""Verify exact public release bytes and PyPI publisher signatures."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import urlopen

if __package__:
    from .verify_release_assets import verify_assets
else:
    from verify_release_assets import verify_assets


PROJECT = "distill-anything-workflows"
REPOSITORY = "rudycelekli/distill-anything"
WORKFLOW = "publish-pypi.yml"
MAX_ARTIFACT_BYTES = 32 * 1024 * 1024


def _download(url, limit):
    with urlopen(url, timeout=30) as response:
        if urlsplit(response.geturl()).scheme != "https":
            raise ValueError("release downloads must use HTTPS")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("release download exceeds its size limit")
    return data


def _verify_attestation(raw, name, checksum, tag, commit):
    from pypi_attestations import AttestationType, Distribution, GitHubPublisher, Provenance
    from sigstore.verify import policy

    origin = Provenance.model_validate_json(raw)
    distribution = Distribution(name=name, digest=checksum)
    identity = policy.AllOf([
        policy.Identity(identity=f"https://github.com/{REPOSITORY}/.github/workflows/{WORKFLOW}@refs/tags/{tag}",
                        issuer="https://token.actions.githubusercontent.com"),
        policy.OIDCSourceRepositoryDigest(commit),
    ])
    publisher = GitHubPublisher(repository=REPOSITORY, workflow=WORKFLOW, environment="pypi")
    for bundle in origin.attestation_bundles:
        if bundle.publisher != publisher:
            continue
        for attestation in bundle.attestations:
            predicate, _ = attestation.verify(identity, distribution)
            if predicate == AttestationType.PYPI_PUBLISH_V1:
                return
    raise ValueError(f"{name} has no verified publish attestation from the expected workflow")


def verify(tag, commit):
    """Require the expected public tag, commit, byte hashes, and signed publisher."""
    if re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+)?", tag) is None:
        raise ValueError("expected an exact release tag such as v0.5.0a5")
    if re.fullmatch("[0-9a-f]{40}", commit) is None:
        raise ValueError("expected the trusted full release commit SHA")
    version = tag[1:]
    prefix = PROJECT.replace("-", "_") + "-" + version
    expected = {prefix + "-py3-none-any.whl", prefix + ".tar.gz"}
    registry = json.loads(_download(f"https://pypi.org/pypi/{PROJECT}/{version}/json", 2 * 1024 * 1024))
    if {entry["filename"] for entry in registry["urls"]} != expected or len(registry["urls"]) != len(expected):
        raise ValueError("PyPI release files differ from the expected distributions")
    github = f"https://github.com/{REPOSITORY}/releases/download/{tag}"
    results = {}
    with TemporaryDirectory(prefix="distill-public-verification-") as tmp:
        directory = Path(tmp)
        (directory / "SHA256SUMS").write_bytes(_download(github + "/SHA256SUMS", 8192))
        for entry in registry["urls"]:
            name, url = entry["filename"], urlsplit(entry["url"])
            if url.scheme != "https" or url.netloc != "files.pythonhosted.org" or not url.path.endswith("/" + name):
                raise ValueError("PyPI returned an unexpected distribution URL")
            if entry["yanked"]:
                raise ValueError(f"{name} is yanked")
            data = _download(url.geturl(), MAX_ARTIFACT_BYTES)
            checksum = sha256(data).hexdigest()
            if checksum != entry["digests"]["sha256"] or checksum != sha256(
                _download(f"{github}/{name}", MAX_ARTIFACT_BYTES)
            ).hexdigest():
                raise ValueError(f"public release bytes differ for {name}")
            (directory / name).write_bytes(data)
            provenance = _download(f"https://pypi.org/integrity/{PROJECT}/{version}/{name}/provenance",
                                   2 * 1024 * 1024)
            _verify_attestation(provenance, name, checksum, tag, commit)
            results[name] = {"sha256": checksum, "publish_attestation": "verified"}
        verify_assets(directory, expected)
    return {"version": 1, "project": PROJECT, "repository": REPOSITORY, "tag": tag,
            "commit": commit, "workflow": WORKFLOW, "distributions": results, "status": "verified"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--commit", required=True, help="trusted full Git commit SHA for the tag")
    args = parser.parse_args()
    print(json.dumps(verify(args.tag, args.commit), sort_keys=True))
