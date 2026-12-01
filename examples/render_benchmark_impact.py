"""Render the README benchmark figure from the versioned JSON receipts.

Run from a checkout with Matplotlib 3.9.4 available:

    python -m examples.render_benchmark_impact
"""
import argparse
import json
from dataclasses import dataclass
from pathlib import Path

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
PYTHON = "#526B87"


@dataclass(frozen=True)
class Impact:
    hosted_ratios: tuple
    hosted_cases: int
    native_batch_ns: float
    native_direct_batch_ns: float
    native_cases: int
    native_rounds: int
    direct_p95_ns: float
    compiled_p95_ns: float
    python_cases: int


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

    native = load_report("webhook/native-holdout.json")
    native_arms = native["arms"]
    python = load_report("webhook/holdout.json")
    python_arms = python["arms"]
    for report in (native, python):
        expected = report["holdout"]["selected"]
        if any(arm["exact_cases"] != expected for arm in report["arms"].values()):
            raise ValueError("webhook receipts do not establish full observed parity")
    return Impact(
        tuple(ratios), sizes.pop(), native_arms["native_with_fallback"]["median_batch_ns"],
        min(native_arms[name]["median_batch_ns"] for name in ("frozen_direct", "direct_shared_codec")),
        native["holdout"]["selected"], native["rounds"], python_arms["direct"]["p95_per_case_median_ns"],
        python_arms["compiled"]["p95_per_case_median_ns"], python["holdout"]["selected"],
    )


def _panel(fig, y, title, metric, summary, sample, method, color):
    from matplotlib.patches import FancyBboxPatch

    fig.add_artist(FancyBboxPatch(
        (0.047, y), 0.906, 0.235, boxstyle="round,pad=0.008,rounding_size=0.014",
        transform=fig.transFigure, facecolor="white", edgecolor=BORDER, linewidth=0.9, zorder=-1,
    ))
    left = 0.073
    for offset, label, size, weight, text_color in (
        (0.194, title, 15.0, "bold", INK),
        (0.140, metric, 31.0, "bold", color),
        (0.103, summary, 12.5, "bold", INK),
        (0.064, sample, 11.5, "normal", MUTED),
        (0.035, method, 10.5, "normal", MUTED),
    ):
        fig.text(left, y + offset, label, fontsize=size, fontweight=weight, color=text_color, va="center")


def _bars(fig, y, title, rows, ticks, limit, label_format, baseline=None):
    from matplotlib.ticker import FixedLocator

    fig.text(0.580, y + 0.194, title, fontsize=11.5, fontweight="bold", color=INK, va="center")
    ax = fig.add_axes((0.580, y + 0.053, 0.338, 0.114))
    positions = list(range(len(rows) - 1, -1, -1))
    values = [value for _, value, _ in rows]
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=GRID, linewidth=0.85)
    ax.set_xlim(0, limit)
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
        ax.text(value + limit * 0.022, position, label_format(value), color=color,
                fontsize=10.1, fontweight="bold", va="center")


def render(impact, output):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    hosted = [ratio for _, ratio in impact.hosted_ratios]
    native_ratio = impact.native_direct_batch_ns / impact.native_batch_ns
    p95_reduction = (1 - impact.direct_p95_ns / impact.compiled_p95_ns) * 100
    fig = plt.figure(figsize=(13.8, 8.9), facecolor=PAPER)
    fig.text(0.062, 0.960, "DISTILL ANYTHING", color=RUST, fontsize=10.5,
             fontweight="bold", va="center")
    fig.text(0.061, 0.915, "Measured workflow performance", color=INK, fontsize=29.0,
             fontweight="bold", va="center")
    fig.text(0.063, 0.871, "Three measured comparisons with their own baselines and workloads.",
             color=MUTED, fontsize=11.5, va="center")

    _panel(fig, 0.597, "Hosted JSONL normalization", f"{min(hosted):.2f}–{max(hosted):.2f}×",
           "Rust throughput vs Python engine", f"{impact.hosted_cases:,} valid generated rows per round",
           "Fresh CLI processes and atomic file output", RUST)
    _bars(fig, 0.597, "Median throughput · Python engine = 1×",
          [(name, ratio, RUST) for name, ratio in impact.hosted_ratios],
          range(6), 6.1, lambda value: f"{value:.2f}×", baseline=1)

    _panel(fig, 0.329, "Native nested webhook", f"{native_ratio:.2f}×",
           "as fast as the strongest direct Python control",
           f"{impact.native_cases}/{impact.native_cases} exact matches in all {impact.native_rounds} rounds",
           "Warm Rust worker with Python fallback", RUST)
    _bars(fig, 0.329, "Median warm batch time · lower is better",
          [("Rust + fallback", impact.native_batch_ns / 1e6, RUST),
           ("Fastest direct Python", impact.native_direct_batch_ns / 1e6, DIRECT)],
          range(0, 31, 10), 35.6, lambda value: f"{value:.2f} ms")

    _panel(fig, 0.061, "Python-only nested webhook", f"{p95_reduction:.1f}%",
           "lower primary p95 with direct Python",
           f"{impact.python_cases}/{impact.python_cases} exact matches per arm",
           "Earlier holdout · p95 of per-case medians", DIRECT)
    _bars(fig, 0.061, "Primary warm p95 · lower is better",
          [("Direct Python", impact.direct_p95_ns / 1e3, DIRECT),
           ("Compiled Python", impact.compiled_p95_ns / 1e3, PYTHON)],
          range(0, 301, 100), 384, lambda value: f"{value:.1f} µs")

    fig.text(0.062, 0.019, "Sources  ·  Hosted Rust batch receipts at 7d598df and both archived webhook holdout reports.",
             color=MUTED, fontsize=9.5, va="center")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=160, facecolor=PAPER, metadata={
        "Title": "Distill Anything measured workflow performance",
        "Description": "Hosted Rust batch throughput relative to the Python engine, native webhook latency "
                       "relative to direct Python, and an earlier webhook p95 comparison led by direct Python.",
    })
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/assets/benchmark-impact.png")
    args = parser.parse_args()
    render(read_impact(), args.output)


if __name__ == "__main__":
    main()
