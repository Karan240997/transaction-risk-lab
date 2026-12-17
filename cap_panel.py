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


def render_cold_path(report):
    gates = report["upstream"]["fraud"]
    frauds = sum(gates.values())
    ceiling = gates["graph_hit"] + gates["amount_eligible"]
    support = report["device_support"]
    rows = []
    for field, label in (("missing_device", "Device missing"), ("present_no_visible_link", "No visible device link"),
                         ("present_visible_link", "Prior device link visible")):
        rows.append(f'<tr><th scope="row">{label}</th><td>{support["fraud"][field]:,}</td>'
                    f'<td>{support["legitimate"][field]:,}</td></tr>')
    return (f'<h3>Where cold-start fraud missed review</h3><p>Across {report["historical_cohorts"]} historical '
            f'synthetic cohorts, {gates["amount_ineligible"]} of {frauds} cold frauds fell below or exactly '
            f'at the fallback amount cutoff after the graph model left them unflagged. '
            f'Even with unlimited review slots, the two gates could flag at most {ceiling} of {frauds}.</p>'
            '<p>The latest 24 cohorts were reconstructed from raw events. This table covers only cold '
            'transactions excluded by the amount gate. A prior link requires an earlier device transaction '
            'visible at decision time within seven days.</p><div style="overflow-x:auto"><table><thead><tr>'
            '<th scope="col">Device evidence at authorization</th><th scope="col">Mature frauds</th>'
            '<th scope="col">Mature legitimate attempts</th></tr></thead><tbody>' + "".join(rows) +
            '</tbody></table></div>')


def render_merchant_volume(report):
    rows = []
    for key, title in (("calibration", "Calibration"), ("verification", "Later development")):
        w = report[key]
        counts = w["alert_counts"]
        rows.append(f'<tr><th scope="row">{title}</th><td>{w["attempts"]:,}</td>'
                    f'<td>{w["supported"]} / {w["target"]}</td><td>{counts["merchant_extra"]}</td>'
                    f'<td>{counts["graph_plus_merchant"]}</td><td>{counts["stacked_extra"]}</td></tr>')
    return ('<h3>How often is merchant transaction history available?</h3>'
            '<p>The audit compares each target amount with the median of at least 20 visible amounts at '
            'the same merchant in the preceding seven days. Target requests have no account history or '
            'visible device link and would pass both existing gates.</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th scope="col">Window</th>'
            '<th scope="col">Attempts</th><th scope="col">History available / target</th>'
            '<th scope="col">Merchant alerts</th><th scope="col">Graph + merchant alerts</th>'
            '<th scope="col">Extra alerts using both fallbacks</th></tr></thead><tbody>' + "".join(rows) +
            '</tbody></table></div><p>The locked merchant cutoff used only development alert volume. '
            'Fraud detection and false alarms require a future outcome-based evaluation.</p>')


def render_merchant_holdout(report):
    result = report["summary"]
    table = []
    for key, title in (("graph", "Graph alone"), ("amount", "Graph + amount"), ("merchant", "Graph + merchant")):
        group = result["pooled"][key]
        full, cold = group["overall"], group["cold"]
        table.append(f'<tr><th scope="row">{title}</th><td>{full["tp"]:,}</td><td>{full["fp"]:,}</td>'
                     f'<td>{cold["tp"]} / {cold["frauds"]}</td><td>{len(result["global_failures"][key])}</td></tr>')
    n = len(report["cohorts"])
    return (f'<h3>How did the locked merchant rule perform on mature cohorts?</h3><p>{n} fresh synthetic '
            'populations were scored before joining mature outcomes. Each policy saw the same authorizations.</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th scope="col">Policy</th>'
            '<th scope="col">Frauds flagged</th><th scope="col">False alarms</th>'
            '<th scope="col">Cold frauds flagged / observed</th><th scope="col">Cohorts over a global limit</th>'
            '</tr></thead><tbody>' + "".join(table) + '</tbody></table></div>'
            f'<p>The merchant fallback exceeded five extra alerts per 10,000 in '
            f'{len(result["extra_failures"]["merchant"])} cohorts. At least one merchant operating or coverage '
            f'limit failed in {len(result["merchant_failed_seeds"])} of {n}. '
            f'Decision: <strong>{escape(result["next_step"].upper())}</strong>.</p>')


def render_merchant_shift(report):
    from fractions import Fraction

    before, after = report["development"], report["holdout"]
    contributions = report["comparison"]["contributions_per_10000"]
    rows = []
    for key, title in (("target_prevalence", "Targets / attempts"), ("history_coverage", "Supported / targets"),
                       ("crossing_rate", "Alerts / supported")):
        b = float(Fraction(before["factors"][key]))
        a = float(Fraction(after["factors"][key]))
        effect = float(Fraction(contributions[key]))
        rows.append(f'<tr><th scope="row">{title}</th><td>{b:.2%}</td><td>{a:.2%}</td><td>{effect:+.3f}</td></tr>')
    change = float(Fraction(report["comparison"]["change_per_10000"]))
    return (f'<h3>Why did merchant alerts rise?</h3><p>Demand increased by {change:.3f} alerts per 10,000 '
            'attempts between later development and the 24 holdouts. The last column allocates this '
            'difference across the three observed rates, averaging over all six replacement orders.</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th scope="col">Rate</th>'
            '<th scope="col">Later development</th><th scope="col">Holdout</th>'
            '<th scope="col">Change in alerts / 10,000</th></tr></thead><tbody>' + "".join(rows) +
            '</tbody></table></div><p>The development rate rests on two alerts. The comparison is descriptive.</p>')


def render_sparse_monitor(report):
    rows = []
    for name, title in (("daily", "Daily budget"), ("evidence", "Seven-day evidence")):
        s = report["summary"][name]
        rows.append(f'<tr><th scope="row">{title}</th><td>{s["control_flag_days"]:,}</td>'
                    f'<td>{s["control_episodes"]}</td><td>{s["detected"]} / {s["detected"] + s["missed"]}</td>'
                    f'<td>{s["median_delay"]}</td><td>{s["p95_delay"]}</td></tr>')
    return ('<h3>When does a sparse workload trigger an alarm?</h3>'
            '<p>Each of 64 paired simulations ran for 42 days. The expected alert rate rose from four '
            'to sixteen per 10,000 attempts during a 14-day injection. Both monitors evaluated counts at day close.</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th>Monitor</th><th>Control days flagged / 2,688</th>'
            '<th>Control episodes</th><th>Injections detected</th><th>Median delay (days)</th>'
            '<th>P95 delay (days)</th></tr></thead><tbody>' + "".join(rows) +
            '</tbody></table></div><p>Delay is measured among detected shifts. The seven-day rule also requires '
            '50 eligible requests and has no verdict during initial or insufficient-exposure windows.</p>')


def render_late_close(report):
    rows = []
    for rule, title in (("daily", "Daily budget"), ("evidence", "Seven-day evidence")):
        for feed, label in (("on_time", "On time"), ("late", "Delayed")):
            s = report["summary"][feed][rule]
            rows.append(f'<tr><th scope="row">{title}</th><td>{label}</td><td>{s["control_page_days"]}</td>'
                        f'<td>{s["control_episodes"]}</td><td>{s["detected"]} / {s["streams"]}</td>'
                        f'<td>{s["median_delay_days"]} / {s["p95_delay_days"]}</td></tr>')
    return ('<h3>What changed when a daily feed arrived late?</h3>'
            '<p>Five delayed feeds per stream held decisions for up to two days. '
            'Multiple alarms released at the same close counted as one page day.</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th>Monitor</th><th>Feed</th>'
            '<th>Control page days</th><th>Control episodes</th><th>Detected shifts</th>'
            '<th>Median / p95 delay (days)</th></tr></thead><tbody>' + "".join(rows) +
            '</tbody></table></div><p>Final decisions matched on-time processing for every source day. '
            'Pages and detection delays use the day a complete verdict actually became available.</p>')


def render_manifest_recovery(report):
    counts = report["baseline"]
    rows = []
    for key, label in (("before_commit", "Before input commit"), ("after_commit", "After input commit"),
                       ("sink_before_ack", "After receipt, before acknowledgment")):
        case = report["scenarios"][key]
        rows.append(f'<tr><th scope="row">{label}</th><td>{int(case["checkpoint"])}</td>'
                    f'<td>{int(case["inputs_remaining"])}</td></tr>')
    return ('<h3>What survived an abrupt worker restart?</h3>'
            f'<p>The local receiver retained {int(counts["notifications"])} unique notifications. '
            f'All {int(counts["matched_verdicts"])} final verdicts matched the uninterrupted replay.</p>'
            '<table><thead><tr><th>Process exit</th><th>Durable input offset</th>'
            '<th>Input records remaining</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>')


def render_manifest_revisions(report):
    changes = report["changes"]
    return ('<h3>Which desks received a corrected verdict?</h3>'
            f'<p>{int(changes["daily"])} daily decisions changed for the risk desk and '
            f'{int(changes["evidence"])} seven-day decisions changed for the monitoring desk. '
            f'The receiver recorded {int(report["unique_corrections"])} corrections linked to the original '
            f'notifications and retained all {int(report["original_receipts"])} original receipts.</p>')
