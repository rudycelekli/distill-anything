"""Run the packaged synthetic benchmark and retain its detailed reports."""
import argparse
from pathlib import Path

from distillanything.demo import FAMILIES, direct_json, direct_text, make_suite, node, run_demo, workflow

__all__ = ["FAMILIES", "direct_json", "direct_text", "make_suite", "node", "workflow"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new directory for benchmark evidence")
    parser.add_argument("--repeats", type=int, choices=range(1, 26), default=11, metavar="1..25")
    args = parser.parse_args()
    result = run_demo(args.directory, repeats=args.repeats)
    print(args.directory / "index.json")
    return int(result["decision"] == "REJECT")


if __name__ == "__main__":
    raise SystemExit(main())
