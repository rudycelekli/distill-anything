"""Render the packaged demo for terminals and offline sharing."""
from html import escape
import json

LABELS = {
    "ticket_extraction": "Ticket extraction",
    "repository_inventory": "Repository records",
    "text_normalization": "Text normalization",
}
ARMS = ("baseline", "candidate", "direct")
ARM_NAMES = {"baseline": "Original", "candidate": "Compiled", "direct": "Direct"}
_SCOPE = "Synthetic fixtures and local timings. Production quality and cost savings remain unverified."


def _workload_name(name):
    return LABELS.get(name, name.replace("_", " ").capitalize())


def _acceptance(record, arm):
    return f"{record['holdout_accepted'][arm]}/{record['holdout_cases']}"


def _microseconds(record, arm):
    return f"{record['holdout_median_ns'][arm] / 1_000:.2f} µs"


def render_text(summary):
    """Produce a compact terminal summary without ANSI or extra dependencies."""
    lines = ["Distill Anything Workflows", "",
             f"{sum(row['cases'] for row in summary['families'].values())} offline cases across "
             f"{len(summary['families'])} workflows · {summary['decision']}",
             f"{'Workload':<24} {'Compiled':>9} {'Direct':>9} {'Compiled median':>17} {'Direct median':>15}"]
    for name, row in summary["families"].items():
        lines.append(f"{_workload_name(name):<24} {_acceptance(row, 'candidate'):>9} "
                     f"{_acceptance(row, 'direct'):>9} {_microseconds(row, 'candidate'):>17} "
                     f"{_microseconds(row, 'direct'):>15}")
    lines.extend(["", _SCOPE])
    if summary["evidence_directory"] is not None:
        lines.append(f"Report  {summary['evidence_directory']}/report.html")
    return "\n".join(lines) + "\n"


_STYLE = """
:root{color-scheme:light;--ink:#192639;--muted:#455a71;--line:#cbd8e4;--paper:#f3f6fb;--accent:#174e81}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.58 system-ui,sans-serif}
main{width:min(1030px,calc(100% - 36px));margin:clamp(32px,7vw,74px) auto}
h1,h2{font-family:Georgia,serif;font-weight:400;line-height:1.12}
h1{font-size:clamp(2.5rem,8vw,5rem);letter-spacing:-.05em;margin:0 0 14px}h2{font-size:1.7rem;margin:0 0 12px}
p{margin:0 0 14px}.muted{color:var(--muted)}header{border-bottom:1px solid var(--line);margin-bottom:21px}
.table-scroll{border:1px solid var(--line);border-radius:11px;background:white;overflow:auto}
table{border-collapse:collapse;min-width:615px;width:100%;text-align:left}th,td{padding:12px 16px;border-bottom:1px solid var(--line)}
thead th{color:var(--accent);background:#edf2f8;font-weight:650}
tbody tr:last-child>*{border-bottom:0}td{font-variant-numeric:tabular-nums;white-space:nowrap}
section{margin:24px 0}details{margin:10px 0;border:1px solid var(--line);border-radius:8px;background:white;padding:10px 16px}
summary{cursor:pointer;font-weight:650;color:var(--accent)}summary:focus-visible{outline:3px solid #865016;outline-offset:3px}
pre{overflow:auto;background:#eef3f8;padding:12px;border-radius:6px;white-space:pre-wrap}
footer{border-top:1px solid var(--line);padding-top:13px}
@media(max-width:650px){th,td{padding:10px 12px}main{width:calc(100% - 26px)}}
"""


def render_html(summary):
    """Render a standalone, escaped HTML report without remote assets or scripts."""
    rows, examples = [], []
    count = sum(record["cases"] for record in summary["families"].values())
    for name, record in summary["families"].items():
        title = escape(_workload_name(name))
        cells = "".join(
            f"<td>{_acceptance(record, arm)} · {_microseconds(record, arm)}</td>" for arm in ARMS
        )
        rows.append(f'<tr><th scope="row">{title}</th>{cells}</tr>')
        sample = escape(json.dumps(record["example"]["value"], ensure_ascii=False, indent=2))
        passes = escape(", ".join(record["passes"]))
        examples.append(f"<details><summary>{title}</summary><p>{passes}</p><pre>{sample}</pre></details>")
    heads = "".join(f'<th scope="col">{label}</th>' for label in ARM_NAMES.values())
    decision = escape(summary["decision"])
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Distill Anything Workflows demo</title>
<style>{_STYLE}</style>
</head>
<body>
<main>
<header>
<h1>Distill Anything Workflows</h1>
<p>{count} offline cases across {len(rows)} workflows · Qualification {decision}</p>
</header>
<section aria-labelledby="comparison">
<h2 id="comparison">Held-out results</h2>
<p class="muted">Each cell shows accepted cases and median local execution time. Direct is the hand-written Python control.</p>
<div class="table-scroll" role="region" aria-label="Workflow comparison" tabindex="0">
<table><thead><tr><th scope="col">Workflow</th>{heads}</tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</div>
</section>
<section aria-labelledby="examples">
<h2 id="examples">Example outputs</h2>
{''.join(examples)}
</section>
<footer><p class="muted">{_SCOPE}</p></footer>
</main>
</body>
</html>
"""
