# Alpha release process

Build from a clean tagged revision. Run the unit suite and install the wheel
in a separate environment outside the checkout. Exercise
`distill-workflows demo --output-dir demo-output` and verify a generated
artifact against its trace. Publish the wheel, source distribution, and
`SHA256SUMS` on the matching GitHub prerelease. The wheel contains the demo
and runs without provider credentials or runtime dependencies.

The distribution name is `distill-anything-workflows`. The shortened
`distill-anything` PyPI name belongs to an unrelated project. The repository
keeps the project title Distill Anything and provides `distill-workflows` as
the install command's companion CLI.

The current checkout prepares `0.5.0a6`. It includes offline recipes,
an installed webhook template, selector discovery and profiling, typed
scaffolding with defaults, raw JSONL input, saved suite checks, and cost
observation templates. The installation commands
for the published `0.5.0a5` are below. [Changelog](../CHANGELOG.md)

## Verify an unpublished candidate

Run **Verify release candidate** with the exact source commit. The build
job reproduces the wheel and source archive byte for byte and records
their digests. Nine jobs install the same verified wheel from that run
across Linux, macOS, and Windows with Python 3.11, 3.14, and 3.15. They
exercise the demo, recipe contribution, webhook scaffold, regression
check, and trial report outside the source checkout. They also check
p95 export and report-bound cost observations using a synthetic suite.
After the offline checks, each job installs the `mcp` extra from the same
hash-pinned wheel and exercises the server over stdio in isolated mode.

```sh
gh workflow run release-candidate.yml --ref main -f commit="$RELEASE_COMMIT"
```

The build proof and candidate distributions are available in the run's
artifacts. Use the completed matrix as installation evidence for those
exact bytes before a release.

## Verify the published wheel

The published `0.5.0a5` wheel was installed from PyPI in a clean
Python 3.14 environment using the GitHub wheel hash below. Its offline
demo generated the standalone HTML report. Both GitHub distributions
also passed exact checksum verification.

Run the install matrix with the released tag and the wheel's SHA-256 from
the release checksum file. Each runner installs that exact wheel with pip's
hash enforcement. The smoke check exercises the demo, batch input through
stdin, custody hash command, and historical artifact verification outside
the checkout on Linux, macOS, and Windows using Python 3.11, 3.14, and 3.15.

```sh
gh workflow run test.yml --ref main \
  -f release_tag=v0.5.0a5 \
  -f wheel_sha256=18b1487874b6ca079b4f7ec9e84edd62ec7434a249fce1f6159e23fa77d4dfc4
```

## Verify public bytes and publisher signatures

Run the read-only verification against a published tag and the full commit
SHA from a trusted release record. It checks both distributions against
the published registry digests, the GitHub release bytes, and the GitHub
checksum manifest. It also verifies PyPI's publish attestations against
the repository, publishing workflow, tag ref, and source commit. The tool
runs in a separate verification environment.
[PyPI attestation verification](https://docs.pypi.org/attestations/consuming-attestations/)

```sh
python -m pip install pypi-attestations==0.0.32 sigstore==4.6.0
python scripts/verify_published_release.py v0.5.0a5 \
  --commit eb7de8ff5d68e32f6cd67a3e3433f1cb8caeb50c
```

The same check is available as the **Verify published release** GitHub
workflow. It emits a JSON receipt only after both files verify. The
published alpha passed this check for both distributions.
[Public verification receipt](../results/releases/0.5.0a5-provenance.json)

## Rebuild from the source distribution

The Python 3.14 CI jobs on Linux, macOS, and Windows build both
distributions twice from the same clean Git snapshot. Each job checks
that both archives match byte for byte and that the source archive
rebuilds the same wheel. Builds use the commit timestamp as
`SOURCE_DATE_EPOCH`. The source archive also uses that timestamp for
tar members and gzip, with stable member order and ownership.
The source archive must contain the
authoring examples, editor schema, Rust sources and lockfiles, and
benchmark receipts. Local build targets and private artifacts are excluded.

To reproduce the check in a Python 3.14 build environment, run:

```sh
python -m pip install build==1.6.1 setuptools==82.0.1
python scripts/reproduce_release.py HEAD
```

Use `python scripts/reproduce_release.py REVISION --export NEW_DIRECTORY`
to retain the checked wheel, source distribution, and their checksum
manifest. Use `--assets DIRECTORY` to compare existing release assets with
the clean Git build. This checks member names, file contents, and executable
bits independently of ZIP and gzip compression. It also verifies the
exact uploaded bytes against `SHA256SUMS`.
Use `--assets DIRECTORY --exact` to require identical bytes on the same
build environment.

The JSON output records the revision, release filenames, tool versions,
and hashes. This comparison applies to both build paths on the same host
with the same Python and compression library.

## PyPI Trusted Publishing

Register a pending GitHub Trusted Publisher in
[PyPI account publishing settings](https://pypi.org/manage/account/publishing/).

| Setting | Value |
| --- | --- |
| PyPI project | `distill-anything-workflows` |
| Owner | `rudycelekli` |
| Repository | `distill-anything` |
| Workflow file | `publish-pypi.yml` |
| Environment | `pypi` |

Dispatch the publishing workflow against the released tag. The verification
job checks the tag, compares the downloaded GitHub assets with a build
from that commit, and smoke-tests the installed CLI outside the checkout.
A separate job obtains
the short-lived PyPI publishing token. It uploads the same wheel and source
distribution verified in the first job. The workflow uses no repository API
token for PyPI.

For future tags, the release verifier requires exactly one checksum entry
for the wheel and one for the source archive. It rejects missing, extra,
and duplicate entries before upload. The installed wheel also has to
scaffold a workflow, verify its artifact, check its saved suite, and extract
the expected record from a raw webhook event. To check files locally, run
`python scripts/verify_release_assets.py DIRECTORY WHEEL_FILENAME SDIST_FILENAME`.

```sh
gh workflow run publish-pypi.yml --ref "$RELEASE_TAG"
```

Confirm the published files match the GitHub checksums. Then install from
PyPI in a clean environment using the exact alpha version before updating
the install instructions.

```sh
python -m pip install 'distill-anything-workflows==0.5.0a5'
distill-workflows demo --output-dir demo-output
```
