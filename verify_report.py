"""Validate cross-cutting invariants of a completed full release artifact."""
import argparse
import hashlib
import json
from pathlib import Path

EXPECTED = {"velocity", "xgboost_base", "xgboost_graph", "pytorch_sequence"}


def verify(report):
    assert report["fixture_type"] == "synthetic"
    assert report["fixture_size"] == 100_000
    assert report["maturity_days"] == 30
    assert EXPECTED == set(report["models"])
    assert report["selection"] in EXPECTED
    for name, item in report["models"].items():
        test = item["test"]
        assert test["n"] == 17_500, name
        assert test["tp"] + test["fp"] + test["tn"] + test["fn"] == test["n"], name
        assert item["validation"]["fpr"] <= report["validation_fpr_cap"], name
        assert item["test_account_cluster_bootstrap"]["unique_accounts"] > 1, name
    for row in report["illustrative_cases"]:
        assert 165 <= row["day"] < 200 and len(row["visible_sequence"]) == 8
        for name, decision in row["decisions"].items():
            assert decision["review"] == (decision["score"] >= report["models"][name]["threshold"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    content = args.path.read_bytes()
    verify(json.loads(content))
    print("PASS full release report sha256", hashlib.sha256(content).hexdigest())
