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
job checks the tag, downloads and verifies the GitHub asset checksums, and
smoke-tests the installed demo outside the checkout. A separate job obtains
the short-lived PyPI publishing token. It uploads the same wheel and source
distribution verified in the first job. The workflow uses no repository API
token for PyPI.

```sh
gh workflow run publish-pypi.yml --ref v0.5.0a2
```

Confirm the published files match the GitHub checksums. Then install from
PyPI in a clean environment using the exact alpha version before updating
the install instructions.

```sh
python -m pip install 'distill-anything-workflows==0.5.0a2'
distill-workflows demo --output-dir demo-output
```
