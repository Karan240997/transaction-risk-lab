"""Render the recorded synthetic report as a dependency-free offline dashboard."""
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report", type=Path, default=Path("artifacts/report.json"))
parser.add_argument("--output", type=Path, default=Path("build/risk-desk.html"))
args = parser.parse_args()
report = json.loads(args.report.read_text())
assert report["schema_version"] == 1 and report["fixture_type"] == "synthetic"
template = Path(__file__).with_name("risk_desk.html").read_text()
safe_json = json.dumps(report, separators=(",", ":")).replace("<", "\\u003c")
assert template.count("__REPORT__") == 1
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(template.replace("__REPORT__", safe_json))
print(args.output)
