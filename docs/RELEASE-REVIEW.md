# Release review: authorization risk

## Decision and ownership

The decision boundary is **send to manual review**, not authorize, decline or
automatically change a transaction. A risk-model owner selects a candidate on
development; a separately reviewed release gate evaluates it on independently
generated, mature labels. An operations owner owns review capacity and can
disable shadow output. These are proposed roles, not a deployed workflow.

| Gate | Locked graph, fresh cohort | Interpretation |
| --- | ---: | --- |
| Review capacity, at most 75 / 10,000 | 79.43 / 10,000 | Fail |
| False-positive rate, at most 0.50% | 98 / 17,292 = 0.567% | Fail |
| Recall at least the locked rule | 41 / 208 vs 31 / 208 | Pass |

A policy can beat the rule on this cohort and still exceed Operations'
capacity and the error budget. Re-tuning on this cohort would consume it as
development evidence. Three cold-start positives are insufficient for a
credible cohort promotion decision.

## What the implementation must preserve

- The snapshot admits strictly earlier events whose history availability is
  no later than the decision timestamp. Current request fields arrive
  synchronously; a peer at the same event timestamp is excluded.
- Hour and week lower time bounds are inclusive. Account age still uses
  previously visible history older than the feature windows. A null device
  creates neither a graph edge nor a shared identity.
- Outcomes are handled separately and must mature by the cohort's reporting
  cutoff. An unavailable outcome is not converted to a negative outcome.
- Thresholds and score ties are resolved on development. Reports publish
  false alarms among negative outcomes and total review load among all
  attempts, rather than using either as a substitute for the other.

The fast snapshot builder shares state across decisions. An independent
full-scan reference deliberately avoids its queues and heap, reconstructs all
13 tabular values and all eight sequence slots, and compares 392 snapshots:
384 deterministically shuffled events with timestamp ties, multi-day delay
and missing devices, plus eight explicit boundaries. The suite separately
checks null fallback and label maturity. Results establish parity on these
fixtures, not unbounded streaming or feature-store parity.

```sh
python -m unittest discover -s tests -p test_snapshot_oracle.py -v
```

## What a rollout would require

1. **Shadow first.** Tag the feature definition, model, policy and event IDs.
   Compare online point-in-time materialization with offline recomputation.
   Track history-arrival lag, completeness, null devices, scores, and
   projected alerts per 10,000. No customer-facing change.
2. **Wait for labels.** Report review load immediately; publish FPR and recall
   only over mature outcome cohorts, with counts and grouped uncertainty.
   Compare delay and missing-label rates by cohort to detect feedback bias.
3. **Require explicit promotion.** Predeclare the new evaluation population
   and capacity; review the trade-off with Operations. Freeze the proposed
   threshold before reading its evaluation labels. Do not promote if
   material cohorts are underpowered or the review queue cannot absorb it.
4. **Rollback, then diagnose.** If alert load, feature parity, or delayed
   evaluation exceeds an agreed bound, disable candidate output and return to
   an existing approved workflow. Preserve policy versions, decision time
   and trace IDs for analysis. Nothing in this lab deploys that mechanism.

The local estimator timing excludes online feature retrieval and transport.
A shared or missing device is an ambiguous signal; the synthetic experiment
does not establish that the graph or sequence model generalizes to real
accounts, merchants, or abuse patterns.
