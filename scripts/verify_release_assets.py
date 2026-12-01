"""Require an exact SHA256SUMS manifest for the distributions being published."""
import argparse
from hashlib import file_digest
from pathlib import Path
import re


_CHECKSUM = re.compile(r"([0-9a-f]{64}) [ *]([A-Za-z0-9_.+-]+)")


def verify_assets(directory, expected):
    manifest = directory / "SHA256SUMS"
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError("SHA256SUMS must be a regular file")
    checksums = {}
    with manifest.open("rb") as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError("SHA256SUMS exceeds the manifest size limit")
    for line in raw.decode("ascii").splitlines():
        entry = _CHECKSUM.fullmatch(line)
        if entry is None:
            raise ValueError("invalid SHA256SUMS entry")
        checksum, name = entry.groups()
        if name in checksums:
            raise ValueError(f"duplicate SHA256SUMS entry for {name}")
        checksums[name] = checksum
    if checksums.keys() != expected:
        raise ValueError("SHA256SUMS must cover exactly the release wheel and source distribution")
    if {entry.name for entry in directory.iterdir()} != expected | {"SHA256SUMS"}:
        raise ValueError("release directory must contain only the verified assets and SHA256SUMS")
    for name, checksum in checksums.items():
        path = directory / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"release asset {name} must be a regular file")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != checksum:
                raise ValueError(f"SHA-256 does not match for {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("wheel")
    parser.add_argument("sdist")
    args = parser.parse_args()
    if not args.wheel.endswith(".whl") or not args.sdist.endswith(".tar.gz"):
        parser.error("expected a wheel and a source distribution filename")
    try:
        verify_assets(args.directory, {args.wheel, args.sdist})
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
