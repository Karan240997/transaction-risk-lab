# Failure drill: freshness and threshold drift

1. Run `python -m unittest discover -s tests -v`. The test for future and same-timestamp peers recomputes the prefix after appending new records. A future relationship may not alter any previously scored feature vector.
2. Follow the delayed-edge test: the same shared-device observation is absent at second 60 and visible at 61. The label suite separately demonstrates that an outcome arriving after a fit cutoff is omitted, not treated as a negative.
3. Run `./demo.sh` and open `build/risk-desk.html`. Select the graph model and read validation and held-out false-positive rates together. Compare confusion counts with the velocity rule, then replay a false positive or false negative.
4. **Release decision:** hold automation if the held-out fixed threshold crosses budget. Investigate changes in prevalence and legitimate shared-access patterns; if considering a revised threshold, evaluate on an untouched later release cohort. Confirm review capacity and the cost of missed fraud before assigning a score policy.

The evidence comes from a synthetic chronological replay. A stronger live release requires separately measured feature availability, guardrails by cohort, upstream drift alarms, and rollback controls.
