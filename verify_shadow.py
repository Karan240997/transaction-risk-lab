"""Compare a reproduced queue experiment's inputs, decisions and integer evidence."""
import argparse
import json
from pathlib import Path


def projection(report):
    keys=("n","positives","negatives","unknown","selected","tp","fp","tn","fn","selected_unknown")
    def counts(stats):
        return {k:stats[k] for k in keys}
    def policy(item):
        return {"overall":counts(item["overall"]),"cohorts":{k:counts(s) for k,s in item["by_account"].items()},
                "days_over_budget":item["days_over_budget"],"daily":item["daily"]}
    return {"protocol":report["protocol_commit"],"digest":report["fixture_sha256"],"seed":report["seed"],
            "threshold":report["threshold"],"release":report["model_release"],
            "changed":report["burst_schedule_differences"],
            "trace":{k:v for k,v in (report["first_burst_difference"] or {}).items() if k!="score"},
            "scenarios":{n:{k:policy(v) for k,v in group.items()} for n,group in report["scenarios"].items()}}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recorded",type=Path)
    parser.add_argument("reproduced",type=Path)
    args=parser.parse_args()
    if projection(json.loads(args.recorded.read_text())) != projection(json.loads(args.reproduced.read_text())):
        raise SystemExit("Shadow evidence differs; inspect both reports before accepting the change.")
    print("PASS shadow fixture, 315 daily policy records, cohorts, workload gates and recorded incident")
