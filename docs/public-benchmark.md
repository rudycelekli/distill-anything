# Public workload benchmark

This benchmark exercises the Python workflow compiler on three pinned public
datasets. Each case has an expected result established from an upstream
table or canonical source text. The benchmark also runs a direct Python
control over the same inputs. The data is public, and the workload design,
split assignments and labels are visible to the compiler authors.

| Workload | Input and reference label | Split grouping |
| --- | --- | --- |
| SPDX license inventory | All 680 summary records from SPDX License List 3.26.0. Copy the display name as published and translate uppercase ASCII in the identifier to lowercase for lookup. The lookup key is an internal key and the published SPDX identifier retains its original case in source data. | Identifier family prefix before the first hyphen |
| Unicode lowercase | Single Unicode 14.0 characters with a nonidentity lowercase mapping. Labels come from the Unicode lowercase field, with unconditional full lowercase mappings from SpecialCasing taking precedence. | Unicode 14.0 blocks |
| Python documentation newlines | Canonical excerpts from 132 Python 3.13.0 standard-library reference pages. Each passage has LF and re-encoded CRLF inputs with the same expected content. Source clips use complete lines within the first 1,000 characters and exclude explicit author fields and email-like strings. | Source module page |

One authored critical case per workload probes duplicate-key refusal,
contextual final sigma and mixed-newline normalization respectively. The
combined suite has **2,380 cases**, including those three critical cases.
The benchmark assigns development, regression and public holdout splits by
the fixed hash of each cluster. Variants from a source document cannot cross
splits. The Unicode corpus retains strong within-block correlation and the
number of blocks is much smaller than the number of characters.

## Reproduce

Run from the checkout root on Python 3.11 or newer. The first command fetches
five versioned files from three public sources, including the Python source
archive. The benchmark checks all expected SHA-256 digests before evaluating.
The second command uses the verified local copies and can run offline.

```sh
python -m examples.public_benchmark artifacts/public-first \
  --sources artifacts/public-corpus-input --fetch
python -m examples.public_benchmark artifacts/public-replay \
  --sources artifacts/public-corpus-input
```

Use a new output directory for each run. The index commits to the source
file digests and the labeler code, suites, compiled artifacts and reports.
Each workload directory has its workflow, a development-only example input,
capture trace, compiled artifact, exact-label suite, paired results, and
cold CLI measurements. The warm evaluation runs the original serialized
workflow, compiled candidate, direct Python control, no-fallback variant
and available pass ablations. Candidate and original outcomes use the
same labels. The cold comparison executes candidate and rollback in fresh
Python processes for a reproducibly selected holdout case. Both processes
use the same CLI, local files and OS page cache. It measures process startup
and file input as well as workload execution. Direct Python timings are
measured only in-process.

Public holdout counts depend on the cluster assignment, so compare
confidence bounds using clusters. The measured corpus has 187 SPDX cases
across 98 holdout clusters, 421 Unicode cases across seven holdout blocks,
and 68 Python documentation variants across 34 holdout pages. These cluster
definitions give diagnostic groupings. Independence of all clusters in a
real production workload remains unverified. The recorded measurements
cover a single machine, bounded local data and no external provider calls.
There are no billed-cost or fully loaded savings measurements.

## Source provenance

The benchmark source contains the URLs, revisions and exact checksums.
Upstream datasets and raw generated suites stay outside Git and the package.
Use the respective upstream notices for any separate distribution of data.

- SPDX License List Data release 3.26.0 at commit
  `8a04f0303d95c4f932210b118588c662665bd383`. This workload uses
  generated summary metadata only, excluding full license texts.
  [SPDX data repository at the pinned revision](https://github.com/spdx/license-list-data/tree/8a04f0303d95c4f932210b118588c662665bd383)
- Unicode Character Database 14.0.0. The workload reads three versioned
  table files and follows the Unicode data terms.
  [Unicode 14.0 release](https://www.unicode.org/versions/Unicode14.0.0/) · [Unicode data license](https://www.unicode.org/license.txt)
- CPython 3.13.0 XZ source release. The workload reads regular files under
  `Doc/library` from the checksum-verified archive and extracts no files
  onto the filesystem. [CPython 3.13.0 release](https://www.python.org/downloads/release/python-3130/) · [Python documentation license](https://docs.python.org/3.13/license.html)
