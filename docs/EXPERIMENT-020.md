# Experiment 020 — variable exposure and late close revisions

Frozen before stream generation. This experiment investigates alert delivery only. The fraud model remains on hold.

## Population and locked rules

Use Python random.Random(seed) for each of 64 new seeds 1165–1228. Generate 42 event days, repeating attempt counts [100, 250, 500, 800, 1000, 650, 200] from day 1. At each attempt draw eligibility and crossing uniforms in that order, even on ineligible attempts. Eligibility is <0.02. Control crossings are <0.02 among eligible; paired injection crossings use <0.08 on days 15–28 inclusive and <0.02 otherwise. Reuse Experiment 019's strict daily limit (>5/10,000) and seven-complete-day evidence rule (at least 50 eligible and exact upper binomial tail <=0.05 at p=1/2000).

## Arrival and observable decisions

Compare complete on-time feeds with exactly the same source counts delivered late on source days 9 (+1 day), 16 (+2), 25 (+1), 36 (+2), and 42 (+1). Other days finalize at their own close. Every expected day has an explicit completeness manifest. Ignore partial counts until complete. Treat a missing close as unavailable, including days that eventually finalize with zero alerts. The first six evidence closes are warm-up even during outages. Later evidence closes wait for all seven source-day manifests. A complete window below 50 eligible is low exposure. For each rule/arm/source day preserve the initial status and first final status plus release day. Re-evaluate unresolved closes at each processing-day close including the final drain. A revision occurs only when an initial incomplete status becomes final. Verified final statuses must equal the on-time counterfactual source-day by source-day.

## Scoring and evidence

A flag is emitted on its first final release. Multiple flags from one rule and arm released the same day count as one page day. For each monitor report control page days and episodes across processing days 1–43 (consecutive page days form an episode), first detection of an injected-window source-day flag actually emitted on processing days 15–28 (inclusive; delay = processing day minus 14), detections / 64 and nearest-rank median/p95 among detections. Flags for pre-shift source days cannot satisfy detection. Report late revisions, initially incomplete closes, completed low-exposure closes, revision waits in days including maximum, and final parity; keep per-seed metrics and one full replay trace for seed 1165. Timing is simulated day-close latency. Measure local end-to-end CLI runtime separately. No observed cloud throughput or fraud-effectiveness inference.
