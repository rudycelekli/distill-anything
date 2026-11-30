"""Evaluate bounded workflows on pinned public datasets and retain replay evidence."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
from bisect import bisect_right
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter_ns
from urllib.request import urlopen

from distillanything.codec import Invalid, digest, write_new
from distillanything.compiler import compile_workflow
from distillanything.evaluate import evaluate
from distillanything.ir import parse
from distillanything.runtime import Outcome, capture, check_input
from examples.benchmark import direct_json, node, workflow

SPDX_REVISION = "8a04f0303d95c4f932210b118588c662665bd383"
UCD_URL = "https://www.unicode.org/Public/14.0.0/ucd/"
SPDX_KEYS = ("licenseId", "name")
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
MAX_SOURCE = 32 * 1024 * 1024
DOC_ENTRY = re.compile(r"Python-3[.]13[.]0/Doc/library/([a-zA-Z0-9_-]+)[.]rst\Z")
PERSONAL_REFERENCE = re.compile(r"\S+@\S+|(?im:^[ \t]*(?::author:|[.][.] moduleauthor::))")


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    sha256: str


SOURCES = (
    Source("spdx-licenses.json",
           f"https://raw.githubusercontent.com/spdx/license-list-data/{SPDX_REVISION}/json/licenses.json",
           "1a220bf78a5e9de811e1f45efba0bdf0f72454ac05ef84c035e2dbb540496d80"),
    Source("UnicodeData.txt", UCD_URL + "UnicodeData.txt",
           "36018e68657fdcb3485f636630ffe8c8532e01c977703d2803f5b89d6c5feafb"),
    Source("SpecialCasing.txt", UCD_URL + "SpecialCasing.txt",
           "c667b45908fd269af25fd55d2fc5bbc157fb1b77675936e25c513ce32e080334"),
    Source("Blocks.txt", UCD_URL + "Blocks.txt",
           "598870dddef7b34b5a972916528c456aff2765b79cd4f9647fb58ceb767e7f17"),
    Source("Python-3.13.0.tar.xz", "https://www.python.org/ftp/python/3.13.0/Python-3.13.0.tar.xz",
           "086de5882e3cb310d4dca48457522e2e48018ecd43da9cdf827f6a0759efb07d"),
)


def verify_source(content, source):
    if len(content) > MAX_SOURCE or hashlib.sha256(content).hexdigest() != source.sha256:
        raise Invalid(f"source size or checksum mismatch: {source.name}")


def read_sources(directory, *, fetch):
    directory.mkdir(parents=True, exist_ok=True)
    for source in SOURCES:
        path = directory / source.name
        if not path.is_file() and fetch:
            with urlopen(source.url, timeout=30) as response:
                data = response.read(MAX_SOURCE + 1)
            verify_source(data, source)
            with path.open("xb") as stream:
                stream.write(data)
        with path.open("rb") as stream:
            verify_source(stream.read(MAX_SOURCE + 1), source)


def make_case(ident, cluster, value, expected, *, split=None, critical=False, supported=True):
    if split is None:
        bucket = int(digest(cluster)[:8], 16) % 10
        split = "development" if bucket < 5 else "regression" if bucket < 7 else "holdout"
    return {"id": ident, "cluster": cluster, "split": split, "input": value,
            "expected": expected, "critical": critical, "supported": supported}


def spdx_cases(directory):
    data = json.loads((directory / SOURCES[0].name).read_bytes())
    if data["licenseListVersion"] != "3.26.0":
        raise Invalid("unexpected SPDX release")
    for record in sorted(data["licenses"], key=lambda x: x["licenseId"]):
        ident = record["licenseId"]
        if not re.fullmatch(r"[.A-Za-z0-9+_-]+", ident):
            raise Invalid("unexpected non-ASCII SPDX identifier")
        label = {"licenseId": ident.translate(ASCII_LOWER), "name": record["name"]}
        cluster = "spdx_" + ident.split("-")[0].translate(ASCII_LOWER)
        yield make_case(ident, cluster, json.dumps(record, ensure_ascii=False), label)
    yield make_case("duplicate", "critical_duplicate_identifier",
                    '{"licenseId":"MIT","licenseId":"Apache-2.0","name":"License"}', None,
                    split="safety", critical=True, supported=False)


def _ucd_rows(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        data = line.split("#", 1)[0].strip()
        if data:
            yield tuple(field.strip() for field in data.split(";"))


def ucd_cases(directory):
    blocks = []
    for bounds, name in _ucd_rows(directory / "Blocks.txt"):
        low, high = (int(token, 16) for token in bounds.split(".."))
        blocks.append((low, high, name))
    boundaries = [low for low, _, _ in blocks]
    unconditional = {}
    for fields in _ucd_rows(directory / "SpecialCasing.txt"):
        code, lower, _, _, conditions, *_ = fields
        if not conditions:
            unconditional[int(code, 16)] = "".join(chr(int(token, 16)) for token in lower.split())
    for row in _ucd_rows(directory / "UnicodeData.txt"):
        code = int(row[0], 16)
        simple = row[13]
        if not simple and code not in unconditional:
            continue
        character = chr(code)
        label = unconditional.get(code, chr(int(simple, 16)) if simple else character)
        if character == label:
            continue
        index = bisect_right(boundaries, code) - 1
        if index < 0 or code > blocks[index][1]:
            raise Invalid("mapped codepoint outside a Unicode block")
        yield make_case(f"U+{code:04X}", "ucd_" + blocks[index][2], character, label)
    yield make_case("greek_word", "critical_context", "ΟΣ", "ος", split="safety", critical=True)


def python_doc_cases(directory):
    with tarfile.open(directory / SOURCES[-1].name, mode="r|xz") as archive:
        docs = {}
        for member in archive:
            match = DOC_ENTRY.fullmatch(member.name)
            if not match or not member.isfile() or member.size > 512 * 1024:
                continue
            with archive.extractfile(member) as stream:
                # Excerpts are bounded by characters, then cut at the final full line.
                prefix = stream.read().decode("utf-8")[:1000]
            canonical = prefix.rpartition("\n")[0].strip()
            if "\r" not in canonical and len(canonical) >= 100 and not PERSONAL_REFERENCE.search(canonical):
                docs[match[1]] = canonical
    for module, canonical in sorted(docs.items()):
        cluster = "python_doc_" + module
        yield make_case(module + "_lf", cluster, canonical + "\n", canonical)
        yield make_case(module + "_crlf", cluster,
                        "\r\n" + canonical.replace("\n", "\r\n") + "\r\n", canonical)
    yield make_case("mixed_endings", "critical_mixed_endings", "\r\nα\rβ\r\nγ\n", "α\nβ\nγ",
                    split="safety", critical=True)


def lowercase_workflow(name):
    nodes = [node("probe", "string_steps", ["input"], ["lower"]),
             node("effective", "string_steps", ["input"], ["lower"])]
    return parse({"version": 1, "name": name, "nodes": nodes, "output": "effective",
                  "fallback": "baseline_once", "permissions": []})


def direct_lowercase(text):
    return Outcome("ok", text.lower())


def direct_endings(text):
    return Outcome("ok", text.replace("\r\n", "\n").replace("\r", "\n").strip())


def bounded(control, text):
    try:
        check_input(text)
    except Invalid:
        return Outcome("inconclusive")
    return control(text)


def cold_cli(directory, cases, repeats):
    """Exercise installed-module CLI entry in fresh processes with local data."""
    samples = {"run": [], "rollback": []}
    random = Random(143)
    selected = min((case for case in cases if case["split"] == "holdout"),
                   key=lambda case: digest(case["id"]))
    input_path = directory / "cold-input.json"
    write_new(input_path, selected["input"])
    commands = list(samples)
    for _ in range(repeats):
        random.shuffle(commands)
        for command in commands:
            started = perf_counter_ns()
            proc = subprocess.run([sys.executable, "-m", "distillanything", command,
                                   str(directory / "artifact.json"), str(input_path)],
                                  capture_output=True, check=True, timeout=20)
            elapsed = perf_counter_ns() - started
            if json.loads(proc.stdout) != asdict(Outcome("ok", selected["expected"])):
                raise Invalid("unexpected cold CLI outcome")
            samples[command].append(elapsed)
    return {"selected_case": selected["id"], "scope": "fresh Python process, shared OS file cache",
            "samples_ns": samples, "medians_ns": {key: median(times) for key, times in samples.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new directory for run evidence")
    parser.add_argument("--sources", type=Path, required=True, help="directory for pinned corpus files")
    parser.add_argument("--fetch", action="store_true", help="download missing public sources")
    parser.add_argument("--repeats", type=int, choices=range(1, 26), default=7, metavar="1..25")
    args = parser.parse_args()
    if args.directory.exists():
        parser.error("evidence directory already exists")
    try:
        read_sources(args.sources, fetch=args.fetch)
    except (Invalid, OSError) as exc:
        parser.error(str(exc))
    args.directory.mkdir(parents=True)
    families = (
        (workflow("spdx_license_inventory", SPDX_KEYS), spdx_cases, partial(direct_json, keys=SPDX_KEYS)),
        (lowercase_workflow("unicode_lowercase"), ucd_cases, direct_lowercase),
        (workflow("python_document_newlines"), python_doc_cases, direct_endings),
    )
    index = {"version": 1, "corpus": "public reproducible, unprotected", "sources": [asdict(s) for s in SOURCES],
             "labeler_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "families": {}}
    for baseline, case_reader, control in families:
        path = args.directory / baseline.name
        path.mkdir()
        cases = list(case_reader(args.sources))
        source_case = next(case for case in cases if case["split"] == "development")
        suite = {"version": 1, "workflow": baseline.name, "cases": cases}
        trace = capture(baseline, source_case["input"])
        artifact = compile_workflow(baseline, trace)
        report = evaluate(artifact, suite, trace=trace, repeats=args.repeats, direct=partial(bounded, control))
        for label, payload in (("workflow", baseline.document()), ("suite", suite), ("trace", trace),
                               ("trace-input", source_case["input"]), ("artifact", artifact), ("report", report)):
            write_new(path / f"{label}.json", payload)
        cold = cold_cli(path, cases, args.repeats)
        write_new(path / "cold-report.json", cold)
        index["families"][baseline.name] = {
            "case_count": len(cases), "suite_sha256": digest(suite), "artifact_sha256": artifact["sha256"],
            "report_sha256": digest(report), "cold_report_sha256": digest(cold),
            "decision": report["decision"], "split_summaries": report["splits"],
            "timing_comparisons": report["timing_comparisons"],
        }
    write_new(args.directory / "index.json", index)
    print(args.directory / "index.json")
    return int(any(family["decision"] == "REJECT" for family in index["families"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
