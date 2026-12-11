"""Render the recorded cold-start admission comparison without ML dependencies."""
from html import escape


def render(report):
    summary = report["summary"]
    totals = summary["admission_totals"]
    rows = []
    for key, title in (("graph", "Graph only"), ("uncapped", "Amount fallback"), ("capped", "Capped fallback")):
        policy = summary["pooled"][key]
        cold, overall = policy["cold"], policy["overall"]
        failures = len(summary["global_limit_failures"][key])
        rows.append(f'<tr><th scope="row">{title}</th><td>{cold["tp"]} / {cold["frauds"]}</td>'
                    f'<td>{overall["fp"]:,}</td><td>{failures}</td></tr>')
    attempts = summary["pooled"]["graph"]["overall"]["attempts"]
    decision = escape(summary["capped_decision"].upper())
    return (f'<p>Across {attempts:,} mature synthetic attempts, one additional review slot became available '
            f'every {report["arrivals_per_credit"]:,} arrivals. Capped policy decision: <strong>{decision}</strong>.</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th scope="col">Policy</th>'
            '<th scope="col">Cold frauds flagged / observed</th><th scope="col">All false alarms</th>'
            '<th scope="col">Cohorts over a global limit</th></tr></thead><tbody>' + "".join(rows) +
            f'</tbody></table></div><p>The cap admitted {totals["admitted"]} additional alerts. '
            f'It denied {totals["before_first_credit"]} before the first slot and {totals["credits_spent"]} '
            f'after earlier slots were spent. The denied groups contained {totals["before_first_credit_fraud"]} '
            f'and {totals["credits_spent_fraud"]} frauds respectively. '
            f'{totals["unused_credits"]} slots remained unused at close across all cohorts.</p>')
