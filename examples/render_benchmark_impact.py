"""Render the README benchmark figure from the versioned JSON receipts.

Run from a checkout with Matplotlib 3.9.4 available:

    python -m examples.render_benchmark_impact
"""
import argparse
import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from distillanything.codec import digest

ROOT = Path(__file__).resolve().parents[1]
HOSTED_PLATFORMS = (
    ("Linux x64", "linux"),
    ("macOS arm64", "macos"),
    ("Windows x64", "windows"),
)
INK = "#15253A"
MUTED = "#465A72"
PAPER = "#EDF2F7"
BORDER = "#C9D6E2"
GRID = "#DFE8EF"
RUST = "#12645E"
DIRECT = "#9A4D28"


@dataclass(frozen=True)
class Impact:
    hosted_ratios: tuple
    hosted_cases: int
    native_cases: int
    warm_p95_ns: tuple
    cold_ratios: tuple
    cpu_ns: tuple


def load_report(path):
    return json.loads((ROOT / "results" / path).read_text(encoding="utf-8"))


def read_impact():
    ratios, sizes = [], set()
    for name, slug in HOSTED_PLATFORMS:
        report = load_report(f"runtime/rust-batch-{slug}-7d598df.json")
        valid = report["suites"]["valid"]
        if not report["installed_cli"] or valid["refused_per_round"] or not valid["canonical_output_sha256"]:
            raise ValueError("hosted receipt does not describe verified valid JSONL")
        arms = valid["arms"]
        ratios.append((name, arms["rust"]["median_records_per_second"]
                       / arms["python"]["median_records_per_second"]))
        sizes.add(valid["accepted_per_round"])
    if len(sizes) != 1:
        raise ValueError("the hosted batch sizes differ")

    warm = load_report("webhook/extension-holdout.json")
    cases = warm["holdout"]["selected"]
    cold = load_report("webhook/extension-cold-start.json")
    cpu = load_report("webhook/extension-cpu.json")
    for report in (cold, cpu):
        if (report["reference_report_sha256"] != digest(warm) or report["holdout"] != warm["holdout"]
                or report["extension_sha256"] != warm["extension_sha256"]):
            raise ValueError("webhook replay receipts do not identify the same inputs and extension")
    if any(arm["exact_cases"] != cases for arm in warm["arms"].values()):
        raise ValueError("warm webhook receipt does not establish full observed parity")
    p95_key = "p95_per_case_median_ns"
    warm_arms = warm["arms"]
    direct_p95 = min(arm[p95_key] for name, arm in warm_arms.items() if name.endswith("_fixed_path"))
    cold_ratios = []
    for size in ("1", "32", "128", "256"):
        batch = cold["batch_sizes"][size]
        if batch["matched_attempts_per_arm"] != int(size) * cold["rounds"]:
            raise ValueError("cold receipt does not establish full observed parity")
        arms = batch["arms"]
        ratio = arms["in_process_rust"]["p95_wall_ns"] / arms[batch["lowest_p95_direct"]]["p95_wall_ns"]
        cold_ratios.append((size, ratio))
    authentic = cpu["scenarios"]["authentic"]
    if authentic["attempts_per_arm"] != authentic["accepted_per_arm"] or authentic["accepted_per_arm"] != cases * cpu["rounds"]:
        raise ValueError("CPU receipt does not establish full observed parity")
    cpu_arms = authentic["arms"]
    return Impact(tuple(ratios), sizes.pop(), cases,
                  (warm_arms["in_process_rust"][p95_key], direct_p95),
                  tuple(cold_ratios),
                  tuple(Fraction(cpu_arms[name]["cpu_ns_per_accepted"])
                        for name in ("in_process_rust", authentic["lowest_cpu_direct"])))


def _panel(fig, y, title, metric, summary, sample, method, color):
    from matplotlib.patches import FancyBboxPatch

    fig.add_artist(FancyBboxPatch(
        (0.047, y), 0.906, 0.184, boxstyle="round,pad=0.008,rounding_size=0.014",
        transform=fig.transFigure, facecolor="white", edgecolor=BORDER, linewidth=0.9, zorder=-1,
    ))
    left = 0.073
    for offset, label, size, weight, text_color in (
        (0.150, title, 15.0, "bold", INK),
        (0.107, metric, 27.0, "bold", color),
        (0.076, summary, 12.0, "bold", INK),
        (0.047, sample, 11.0, "normal", MUTED),
        (0.024, method, 10.0, "normal", MUTED),
    ):
        fig.text(left, y + offset, label, fontsize=size, fontweight=weight, color=text_color, va="center")


def _bars(fig, y, title, rows, ticks, limit, label_format, baseline=None, *, minimum=0):
    from matplotlib.ticker import FixedLocator

    fig.text(0.617, y + 0.150, title, fontsize=11.5, fontweight="bold", color=INK, va="center")
    ax = fig.add_axes((0.617, y + 0.038, 0.294, 0.090))
    positions = list(range(len(rows) - 1, -1, -1))
    values = [value for _, value, _ in rows]
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=GRID, linewidth=0.85)
    ax.set_xlim(minimum, limit)
    ax.set_ylim(-0.56, len(rows) - 0.44)
    ax.set_yticks(positions, labels=[label for label, _, _ in rows])
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.tick_params(axis="x", length=0, labelsize=8.0, pad=5, colors=MUTED)
    ax.tick_params(axis="y", length=0, labelsize=10.0, pad=9, colors=INK)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.barh(positions, values, color=[color for _, _, color in rows], height=0.40, zorder=2)
    if baseline is not None:
        ax.axvline(baseline, color=INK, lw=1.0, linestyle=(0, (3, 2)), zorder=3)
    for position, (_, value, color) in zip(positions, rows):
        padding = (limit - minimum) * 0.022
        x = value + (padding if value >= 0 else -padding)
        ax.text(x, position, label_format(value), color=color, fontsize=10.1,
                fontweight="bold", va="center", ha="left" if value >= 0 else "right")


def render(impact, output):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    hosted = [ratio for _, ratio in impact.hosted_ratios]
    warm_rust, warm_direct = impact.warm_p95_ns
    cpu_rust, cpu_direct = impact.cpu_ns
    fig = plt.figure(figsize=(14.5, 11.1), facecolor=PAPER)
    fig.text(0.062, 0.968, "DISTILL ANYTHING", color=RUST, fontsize=10.5,
             fontweight="bold", va="center")
    fig.text(0.061, 0.931, "Measured workflow performance", color=INK, fontsize=29.0,
             fontweight="bold", va="center")
    fig.text(0.063, 0.897, "Compare throughput, latency, and CPU usage under the measured workloads.",
             color=MUTED, fontsize=11.5, va="center")

    _panel(fig, 0.682, "Hosted JSONL normalization", f"{min(hosted):.2f}–{max(hosted):.2f}×",
           "Rust throughput vs Python engine", f"{impact.hosted_cases:,} valid generated rows per round",
           "Fresh CLI processes and atomic file output", RUST)
    _bars(fig, 0.682, "Median throughput · Python engine = 1×",
          [(name, ratio, RUST) for name, ratio in impact.hosted_ratios],
          range(6), 6.15, lambda value: f"{value:.2f}×", baseline=1)

    _panel(fig, 0.470, "Warm webhook latency", f"{(1 - warm_rust / warm_direct):.0%} lower",
           "p95 with the in-process Rust extension", f"{impact.native_cases}/{impact.native_cases} checked public cases matched",
           "macOS arm64 · Python already running", RUST)
    _bars(fig, 0.470, "Per-call p95 · lower is better",
          [("Rust extension", warm_rust / 1e3, RUST), ("Direct Python", warm_direct / 1e3, DIRECT)],
          range(0, 181, 40), 218, lambda value: f"{value:.1f} µs")

    _panel(fig, 0.258, "Fresh Python process", "Batch size matters",
           "Direct Python led at 1 and 32 records", "Rust led at 128 and 256 records",
           "Includes launch, imports, I/O, and exit", INK)
    _bars(fig, 0.258, "Rust p95 change vs direct Python (%)",
          [(f"{size} record" if size == "1" else f"{size} records",
            (ratio - 1) * 100, DIRECT if ratio > 1 else RUST) for size, ratio in impact.cold_ratios],
          [-10, -5, 0, 5, 10], 10.5, lambda value: f"{value:+.1f}%".replace("-", "−"),
          baseline=0, minimum=-12.5)

    _panel(fig, 0.046, "Warm CPU per accepted output", f"{float(1 - cpu_rust / cpu_direct):.0%} less",
           "CPU time with the Rust extension", f"{impact.native_cases} public events per round",
           "Process CPU time · billing and labor outside scope", RUST)
    _bars(fig, 0.046, "CPU time per accepted output",
          [("Rust extension", float(cpu_rust / 1000), RUST),
           ("Direct Python", float(cpu_direct / 1000), DIRECT)],
          range(0, 121, 30), 152, lambda value: f"{value:.1f} µs")

    fig.text(0.062, 0.019, "Sources  ·  Hosted JSONL measurements and pinned public webhook benchmark receipts.",
             color=MUTED, fontsize=9.5, va="center")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=160, facecolor=PAPER, metadata={
        "Title": "Distill Anything measured workflow performance",
        "Description": "Hosted JSONL throughput and warm latency, fresh-process latency, and CPU usage "
                       "for the experimental webhook extension against direct Python.",
    })
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/assets/benchmark-impact.png")
    args = parser.parse_args()
    render(read_impact(), args.output)


if __name__ == "__main__":
    main()
