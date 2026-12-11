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


def render_deferred(report):
    summary = report["summary"]
    stats = summary["totals"]
    queue_wait = summary["queued_wait_seconds"]
    peak = summary["peak_pending"]
    added, displaced = summary["added"], summary["displaced"]
    attempts = summary["pooled"]["deferred"]["overall"]["attempts"]
    rows = []
    for policy, title in (("immediate", "Immediate expiry"), ("deferred", "Bounded FIFO wait")):
        result = summary["pooled"][policy]
        rows.append(f'<tr><th scope="row">{title}</th><td>{result["cold"]["tp"]} / {result["cold"]["frauds"]}</td>'
                    f'<td>{result["overall"]["fp"]:,}</td><td>{len(summary["global_limit_failures"][policy])}</td></tr>')
    wait = (f'Queued requests waited a median of {queue_wait["median"]:,} seconds and a maximum of '
            f'{queue_wait["maximum"]:,} seconds.' if queue_wait["n"] else "No request entered the queue.")
    return (f'<h3>Reconsidering cases before their deadlines</h3><p>On {attempts:,} new synthetic attempts, '
            f'{queue_wait["n"]} eligible requests entered a queue limited to {report["pending_limit"]} cases. '
            f'At its busiest it held {peak}. {stats["admitted_from_queue"]} queued requests received a slot, '
            f'{stats["expired"]} expired, and {stats["overflow"]} requests encountered a full queue. {wait}</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th scope="col">Policy</th>'
            '<th scope="col">Cold frauds flagged / observed</th><th scope="col">All false alarms</th>'
            '<th scope="col">Cohorts over a global limit</th></tr></thead><tbody>' + "".join(rows) +
            f'</tbody></table></div><p>Relative to immediate expiry, deferral added {added["n"]} reviews '
            f'({added["fraud"]} frauds) and displaced {displaced["n"]} ({displaced["fraud"]} frauds). '
            f'Decision: <strong>{escape(summary["deferred_decision"].upper())}</strong>.</p>')
