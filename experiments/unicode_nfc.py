"""Run the frozen externally seeded NFC conformance cost comparison."""
import argparse
import hashlib
import json
import platform
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from statistics import median
from time import monotonic_ns, process_time_ns
from unicodedata import normalize, unidata_version
from urllib.request import urlopen

from distillanything.codec import Invalid, digest, load, write_new
from distillanything.compiler import prepare_artifact
from distillanything.runtime import Outcome, check_input

SOURCE = "https://www.unicode.org/Public/14.0.0/ucd/NormalizationTest.txt"
SOURCE_SHA256 = "7cb30cc2abe6c29c292b99095865d379ce1213045c78c4ff59c7e9391bbe2331"
CHAIN = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"
GENESIS, PERIOD = 1692803367, 3
RELAYS = ("https://api.drand.sh", "https://api2.drand.sh", "https://api3.drand.sh")
RATE_SOURCE = "https://docs.github.com/en/billing/reference/actions-runner-pricing"
SHADOW_NANOS_PER_MINUTE = 6_000_000
CASES, SHIFT_CASES, BLOCKS, BATCH_PASSES = 512, 128, 11, 216


def _read(url, limit):
    with urlopen(url, timeout=20) as response:
        result = response.read(limit + 1)
    if len(result) > limit:
        raise ValueError("oversized published input")
    return result


def beacon(round_number):
    answers = []
    for relay in RELAYS:
        try:
            pulse = json.loads(_read(f"{relay}/{CHAIN}/public/{round_number}", 4096))
            signature = bytes.fromhex(pulse["signature"])
            expected = hashlib.sha256(signature).hexdigest()
            if pulse["round"] != round_number or len(signature) != 48 or expected != pulse["randomness"]:
                raise ValueError("invalid published beacon round")
            answers.append((relay, expected, pulse["signature"]))
        except OSError:
            continue
    if len(answers) < 2 or any(answer[1:] != answers[0][1:] for answer in answers):
        raise ValueError("two drand relays must agree on the pinned round")
    return {"round": round_number, "chain": CHAIN, "randomness": answers[0][1],
            "signature": answers[0][2], "relays": [answer[0] for answer in answers],
            "verification": "HTTPS relay agreement and signature digest"}


def _text(field):
    return "".join(chr(int(codepoint, 16)) for codepoint in field.split())


def _cases(raw, randomness):
    """Choose label clusters after code freeze. The Unicode reference supplies both labels."""
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("Unicode source checksum mismatch")
    groups = defaultdict(list)
    part = None
    for index, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        datum = line.partition("#")[0].strip()
        if datum.startswith("@"):
            part = datum
        elif datum:
            source, nfc, nfd, _, _, trailing = datum.split(";")
            if trailing.strip() or part is None:
                raise ValueError("unexpected Unicode normalization source record")
            # Canonically equivalent rows share one cluster. Keep one per NFC label.
            label = _text(nfc)
            groups[label].append((index, _text(source), _text(nfd), part))
    ordered = sorted(groups, key=lambda label: digest([randomness, label]))
    holdout = []
    for label in ordered[:CASES]:
        index, value, _, part = min(groups[label], key=lambda entry: digest([randomness, entry[0]]))
        holdout.append((index, value, label, part))
    shift = []
    for label in ordered[CASES:]:
        eligible = [entry for entry in groups[label] if entry[2] != label]
        if not eligible:
            continue
        index, _, decomposed, part = min(eligible, key=lambda entry: digest([randomness, entry[0]]))
        shift.append((index, decomposed, label, part))
        if len(shift) == SHIFT_CASES:
            break
    if len(holdout) != CASES or len(shift) != SHIFT_CASES:
        raise ValueError("insufficient independently sampled Unicode label clusters")
    return holdout, shift


def direct_nfc(text):
    """CPython's native NFC call with the same input and output contract."""
    try:
        check_input(text)
    except Invalid as error:
        return Outcome("inconclusive", reason=str(error))
    return Outcome("ok", normalize("NFC", text))


def ticks():
    return monotonic_ns(), process_time_ns()


def elapsed(start):
    return dict(zip(("wall_ns", "cpu_ns"), (stop - begin for stop, begin in zip(ticks(), start))))


def _prepare(freeze, package):
    started = ticks()
    trace = load(package / "trace.json")
    artifact = load(package / "artifact.json")
    candidate = prepare_artifact(artifact, expected_sha256=freeze["artifact_sha256"], trace=trace)
    candidate_setup = elapsed(started)
    started = ticks()
    baseline = direct_nfc
    baseline_setup = elapsed(started)
    return (("baseline", baseline), ("candidate", candidate)), {
        "baseline": baseline_setup, "candidate": candidate_setup,
    }


def _normalize_batch(runner, inputs):
    return [runner(text) for text in inputs]


def _verify_labels(outcomes, labels):
    return sum(outcome.status == "ok" and type(outcome.value) is str and outcome.value == label
               for outcome, label in zip(outcomes, labels, strict=True))


def measure(runners, holdout, shift):
    inputs = [r[1] for r in holdout + shift]
    labels = [r[2] for r in holdout + shift]
    results = {name: [] for name, _ in runners}
    safety = ("a" * 65537, "\ud800")
    safety_results = {name: [runner(text).status for text in safety] for name, runner in runners}
    for block in range(BLOCKS):
        for name, runner in (runners if block % 2 == 0 else runners[::-1]):
            runtime = {"cpu_ns": 0, "wall_ns": 0}
            verification = runtime.copy()
            accepted = 0
            failed = 0
            fallback = 0
            for _ in range(BATCH_PASSES):
                start = ticks()
                outcomes = _normalize_batch(runner, inputs)
                timing = elapsed(start)
                start = ticks()
                passed = _verify_labels(outcomes, labels)
                fallback += sum(result.fallback for result in outcomes)
                timing_verify = elapsed(start)
                for key in runtime:
                    runtime[key] += timing[key]
                    verification[key] += timing_verify[key]
                accepted += passed
                failed += len(labels) - passed
            results[name].append({"runtime": runtime, "verification": verification,
                                  "accepted": accepted, "nonaccepted": failed, "fallbacks": fallback})
    return results, safety_results


def _priced(records, setup):
    accepted = sum(record["accepted"] for record in records)
    execution_ns = sum(record["runtime"]["wall_ns"] for record in records) + setup["wall_ns"]
    verification_ns = sum(record["verification"]["wall_ns"] for record in records)
    measured = Fraction((execution_ns + verification_ns) * SHADOW_NANOS_PER_MINUTE, 60_000_000_000)
    return {"accepted": accepted, "execution_wall_ns_with_one_setup": execution_ns,
            "verification_wall_ns": verification_ns, "cash_runner_charge_nanos": None,
            "reference_rate_prorated_nanos": str(measured),
            "reference_rate_nanos_per_accepted": str(measured / accepted) if accepted else None,
            "fully_loaded_nanos_per_accepted": None,
            "median_runtime_block_wall_ns": median(record["runtime"]["wall_ns"] for record in records)}


def run(freeze, package, source, pulse, output):
    if unidata_version != "14.0.0":
        raise ValueError("experiment requires a Python runtime with Unicode 14.0.0 tables")
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != freeze["reference_sha256"]:
        raise ValueError("evaluation driver does not match the frozen reference")
    if (freeze["schema"] != 1 or pulse["round"] != freeze["round"] or pulse["chain"] != CHAIN
            or freeze["source_sha256"] != SOURCE_SHA256):
        raise ValueError("experiment freeze and evidence do not match")
    holdout, shift = _cases(source, pulse["randomness"])
    runners, setup = _prepare(freeze, package)
    samples, safety = measure(runners, holdout, shift)
    runner_account = {name: _priced(samples[name], setup[name]) for name, _ in runners}
    expected = (CASES + SHIFT_CASES) * BLOCKS * BATCH_PASSES
    direct = runner_account["baseline"]
    candidate = runner_account["candidate"]
    runtime_factor = Fraction(str(candidate["median_runtime_block_wall_ns"])) / Fraction(
        str(direct["median_runtime_block_wall_ns"])
    )
    rate_factor = (Fraction(candidate["reference_rate_nanos_per_accepted"])
                   / Fraction(direct["reference_rate_nanos_per_accepted"])) if direct["accepted"] and candidate["accepted"] else None
    for name, metric in runner_account.items():
        if any(t != "inconclusive" for t in safety[name]):
            raise ValueError("critical input refusal failed")
        if metric["accepted"] != expected:
            raise ValueError("Unicode conformance failed")
    report = {"schema": 1, "decision": "INCONCLUSIVE",
              "protocol_sha256": digest(freeze), "artifact_sha256": freeze["artifact_sha256"],
              "reference_sha256": freeze["reference_sha256"], "source": SOURCE, "source_sha256": SOURCE_SHA256,
              "beacon": pulse, "holdout_groups": len(holdout), "shift_groups": len(shift),
              "holdout_commitment": digest(holdout), "shift_commitment": digest(shift), "safety": safety,
              "platform": {"python": platform.python_version(), "machine": platform.machine(),
                           "system": platform.system(), "unidata_version": unidata_version},
              "rate_basis": {"source": RATE_SOURCE, "shadow_nanos_per_minute": SHADOW_NANOS_PER_MINUTE,
                             "exclusions": ["development", "human oversight", "maintenance", "production overhead"],
                             "scope": "prorated experiment wall time, not a bill"},
              "setup": setup, "samples": samples, "cost_summary": runner_account,
              "median_candidate_over_direct_runtime": str(runtime_factor),
              "priced_candidate_over_direct_per_accepted": str(rate_factor) if rate_factor is not None else None,
              "scope": "externally selected public conformance data; operator review outstanding"}
    write_new(output, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("freeze", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path, help="optional offline Unicode source")
    args = parser.parse_args()
    freeze = load(args.freeze)
    source = args.source.read_bytes() if args.source else _read(SOURCE, 4 * 1024 * 1024)
    run(freeze, args.freeze.parent, source, beacon(freeze["round"]), args.output)


if __name__ == "__main__":
    main()
