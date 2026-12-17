"""Render the recorded synthetic report as a dependency-free offline dashboard."""
import argparse
import json
from pathlib import Path
from html import escape
from shadow_panel import render as render_shadow
from cap_panel import render_manifest_recovery, render_manifest_revisions
from cap_panel import render as render_cap, render_cold_path, render_deferred, render_merchant_holdout, render_merchant_shift, render_merchant_volume, render_sparse_monitor, render_late_close

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report", type=Path, default=Path("artifacts/report.json"))
parser.add_argument("--output", type=Path, default=Path("build/risk-desk.html"))
parser.add_argument("--reassessment", type=Path, default=Path("artifacts/reassessment.json"))
parser.add_argument('--shadow', type=Path, default=Path('artifacts/shadow_queue.json'))
parser.add_argument("--chronological-cap", type=Path, default=Path("artifacts/chronological-cap.json"))
parser.add_argument("--deferred-reviews", type=Path, default=Path("artifacts/deferred-reviews.json"))
parser.add_argument("--cold-path", type=Path, default=Path("artifacts/cold-path.json"))
parser.add_argument("--merchant-volume", type=Path, default=Path("artifacts/merchant-volume.json"))
parser.add_argument("--merchant-holdout", type=Path, default=Path("artifacts/merchant-holdout.json"))
parser.add_argument("--merchant-shift", type=Path, default=Path("artifacts/merchant-volume-shift.json"))
parser.add_argument("--sparse-monitor", type=Path, default=Path("artifacts/sparse-monitor.json"))
parser.add_argument("--late-close", type=Path, default=Path("artifacts/late-close.json"))
parser.add_argument("--manifest-recovery", type=Path, default=Path("artifacts/manifest-recovery.json"))
parser.add_argument("--manifest-revisions", type=Path, default=Path("artifacts/manifest-revisions.json"))
args = parser.parse_args()
report = json.loads(args.report.read_text())
assert report["schema_version"] == 1 and report["fixture_type"] == "synthetic"
template = Path(__file__).with_name("risk_desk.html").read_text()
safe_json = json.dumps(report, separators=(",", ":")).replace("<", "\\u003c")
assert template.count("__REPORT__") == 1
args.output.parent.mkdir(parents=True, exist_ok=True)
followup = json.loads(args.reassessment.read_text())
assert followup["protocol_commit"] and followup["decision"] in {"hold", "replicate"}
parts = [f"<p>Decision: <strong>{escape(followup['decision'].upper())}</strong>.</p>"]
if followup["selection"] is None:
    parts.append("<p>No development threshold satisfied the review budget.</p>")
else:
    graph = followup["graph_policy"]
    test = graph["test"]
    rule = followup["velocity_rule"]["test"]
    parts.append(f"<p>Fresh seed {int(followup['fresh_seed'])} · {test['n']:,} mature held-out purchases. "
                 f"The graph model caught {test['tp']} positives and flagged {test['fp']} legitimate purchases. "
                 f"The velocity rule caught {rule['tp']} and flagged {rule['fp']}. "
                 f"The graph policy reached {test['fpr']:.3%} FPR (limit 0.500%) and "
                 f"{test['alerts_per_10000']:.2f} alerts per 10,000 (limit 75).</p>")
    case = graph["first_false_alarm"]
    if case:
        parts.append(f"<p>False alarm: {escape(case['id'])}, day {case['day']}. "
                     f"Score {case['score']:.4f} crossed {case['threshold']:.4f}. "
                     "The matured outcome was negative.</p>")
assert template.count("__FOLLOWUP__") == 1
assert template.count("__SHADOW__") == 1
shadow = render_shadow(json.loads(args.shadow.read_text()))
assert template.count("__COLD_CAP__") == 1
cap = render_cap(json.loads(args.chronological_cap.read_text()))
cap += render_deferred(json.loads(args.deferred_reviews.read_text()))
cap += render_cold_path(json.loads(args.cold_path.read_text()))
cap += render_merchant_volume(json.loads(args.merchant_volume.read_text()))
cap += render_merchant_holdout(json.loads(args.merchant_holdout.read_text()))
cap += render_merchant_shift(json.loads(args.merchant_shift.read_text()))
cap += render_sparse_monitor(json.loads(args.sparse_monitor.read_text()))
cap += render_late_close(json.loads(args.late_close.read_text()))
cap += render_manifest_recovery(json.loads(args.manifest_recovery.read_text()))
cap += render_manifest_revisions(json.loads(args.manifest_revisions.read_text()))
page = template.replace("__REPORT__", safe_json).replace("__FOLLOWUP__", "".join(parts))
args.output.write_text(page.replace("__SHADOW__", shadow).replace("__COLD_CAP__", cap))
print(args.output)
