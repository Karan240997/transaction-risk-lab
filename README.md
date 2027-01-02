# Transaction Risk Lab

A synthetic authorization experiment for one decision: **which cases should a risk analyst review under a 0.5% validation false-positive budget?** Reconstruct what was knowable at authorization time, compare two ML representations to velocity baselines, and inspect what failed after the threshold was locked.

**Release decision: hold.** On a fresh 17,500-attempt synthetic cohort, the locked graph model identified 41 of 208 labeled frauds versus 31 for the rule. It still exceeded both deployment gates: 0.567% false positives (limit 0.50%) and 79.43 alerts per 10,000 attempts (limit 75). This is a reproducible policy evaluation, not a production or customer-impact claim.

| Reviewer path | Read or run |
| --- | --- |
| Decision and audited counts | [Fresh-cohort scorecard](artifacts/reassessment.json) and [prespecified evaluation](docs/EXPERIMENT-002.md) |
| Data integrity and fault handling | [Point-in-time design](docs/ADR-001-point-in-time.md), [failure drill](docs/FAILURE-DRILL.md), and [independent snapshot oracle](tests/test_snapshot_oracle.py) |
| Trade-offs, rollout, and monitoring | [Release review](docs/RELEASE-REVIEW.md) |
| Reproduce the original model comparison | Launch the offline case desk below |

## Deadline priority and unused staffing slots

On fresh synthetic seed 907, each policy saw the same 17,500 authorizations, including 187 mature positives. The 35 days supplied 122 analyst slots. A slot that arrived before any eligible case could either lapse immediately or be saved until another score became visible that day. All four policies respected staffing every day.

| Slot policy / priority | Reviewed | Fraud caught | False alarms | Unused slots |
|---|---:|---:|---:|---:|
| Fixed / score | 63 | 28 | 35 | 59 |
| Fixed / earliest deadline | 64 | 27 | 37 | 58 |
| Carry within day / score | 66 | 30 | 36 | 56 |
| Carry within day / earliest deadline | 66 | 29 | 37 | 56 |

Reproduce with `python staffing_study.py --output build/staffing.json` and `python -m unittest discover -s tests -p test_staffing_study.py`. [Frozen protocol](docs/EXPERIMENT-004.md) · [Daily staffing and first changed decisions](artifacts/staffing.json). The two additional frauds versus fixed score priority came with one additional false alarm. This is a single-seed shadow study with instantaneous review service and ordinary score delivery. The model release stays **HOLD**.

## Two-minute walkthrough

```sh
# Python 3.12 on Linux x86-64; CPU-only. No secrets or service accounts.
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-linux-cpu.lock
PYTHON=.venv/bin/python ./demo.sh
```

Open `build/risk-desk.html` in a browser. Pick each model, compare validation FPR with held-out FPR, then replay illustrative cases from the held-out fixture. No HTTP server is needed. To view the recorded run without installing ML dependencies, use `python3 demo.py` from this checkout and open the same file.

## What was observed

Seed 904 generated 100,000 authorizations. Held-out 17,500 included 218 mature positives and 17,282 negatives. All models met the limit in validation (0.499% FPR); the unchanged thresholds yielded these **test** values:

| Model | TP | FP | Recall | FPR |
|---|---:|---:|---:|---:|
| Velocity rule | 38 | 87 | 17.431% | 0.503% |
| XGBoost account + amount | 30 | 91 | 13.761% | 0.527% |
| XGBoost plus graph summaries | 52 | 106 | 23.853% | 0.613% |
| PyTorch account sequence GRU | 39 | 89 | 17.890% | 0.515% |

**Decision: hold rollout.** Validation picked the graph model on recall at the cap. On test it caught 14 additional positives versus the rule but flagged 19 more legitimate attempts, and all four observed FPR point estimates exceed 0.5%. Report confidence intervals rather than treating small differences as proof of drift. Do not tune on test. Compare a revised policy on a new mature cohort before allocating review capacity.

## Fresh-cohort threshold reassessment

[Experiment 002](docs/EXPERIMENT-002.md) fixed three development candidates, a review capacity of 75 alerts per 10,000 and an independent 30-day-matured evaluation before running the new seed. A 0.40% development target passed the validation gate. On the 17,500 fresh held-out attempts, graph XGBoost caught 41 of 208 frauds with 98 false alarms, versus 31 frauds and 106 false alarms for the original velocity policy. The graph policy produced 79.43 alerts per 10,000 and 0.567% FPR. The preregistered decision is **hold**. Only three positives occurred in the 445 cold-start attempts, so this segment is particularly uncertain.

Run `python reassess.py --output build/reassessment.json` and `python demo.py --reassessment build/reassessment.json`. The [recorded report](artifacts/reassessment.json) includes the input hashes, frozen candidate selection, cold-start denominators and 200 independent account resamples per model. The original scorecard and thresholds remain available above.

## Shadow review capacity: deadline replay

A high score does not help when it becomes visible after the review deadline. An
end-of-day ranking can hide this failure even when its aggregate counts match an
online policy. [The design and incident trace](docs/SHADOW-REVIEW-REPLAY.md) compare
four policies on the same eight synthetic attempts. **The release decision stays
HOLD.** This is a bounded operations fixture, not a new model evaluation.

```sh
python review_replay.py
python -m unittest discover -s tests -p test_review_replay.py -v
```

## Multi-day shadow staffing on fresh model scores

The [frozen protocol](docs/EXPERIMENT-003.md) compares three review policies on each identical workload over 35 UTC days. On 17,500 ordinary synthetic attempts, the raw cutoff selected 127 cases (36 positives) and exceeded staffing capacity on 16 days. A hard arrival-order cap selected 85 (22 positives); scheduled score ranking selected 77 (21 positives). Neither capped policy exceeded the daily budget. Holding back early scores on every fifth day changed seven scheduled decisions and lowered scheduled positive yield to 19. In the 6,155-attempt cold-start mix, both capped policies caught nine positives.

The staffing cadence can leave slots unused. During the first disruption, a high score reached the dispatcher one second after a scheduled slot and expired before the next. The projected queue respects the staffing limit, but recovered fewer positives than the immediate threshold. **The graph model remains on hold.** These are simulated UTC review slots and invented outcomes.

```sh
python shadow_queue.py --output build/shadow_queue.json
python verify_shadow.py artifacts/shadow_queue.json build/shadow_queue.json
python demo.py --shadow build/shadow_queue.json
```

Expand the staffing scenarios in the offline desk, or inspect [the raw report](artifacts/shadow_queue.json) for review counts, per-day overruns, declining eligibility, mature outcomes and account cohorts. The model threshold and original scorecards stay fixed.

## The architecture

```mermaid
flowchart LR
    A[Authorization stream] --> B[Point-in-time history]
    B --> C[Rule, XGBoost, GRU]
    D[Separate outcomes] --> E[Maturity-filtered cohorts]
    E --> F[Fit and lock on development]
    C --> F
    F --> G[Fresh cohort and review gates]
    G --> H[Hold and inspect evidence]
```


- **Authorizations** carry invented account, device and merchant tokens, event time, history-availability time, and integer minor-unit amount. The authorized request is visible immediately for its own decision; its later visibility to other requests is modeled separately. **Outcomes** are a separate timestamped table. Generator burst flags and identifiers never enter model matrices.
- **Feature cut** admits only prior events already observed in the historical store. A missing device uses empty graph signals plus a missingness indicator, not an invented shared identity. A 7-day device/identity view coexists with 1-hour transaction velocity. The GRU receives the last eight available same-account attempts within seven days, including padded masks.
- **Time cohorts** use days `[0,70)` for training (outcomes visible by day 100), `[100,135)` for validation (by 165), and `[165,200)` for test (by 235). Intervening unlabeled authorizations can supply previously observed history but never fit the model. Missing and late outcomes are omitted, not relabeled. All comparisons use the same cohorts. Validation selection uses recall at a locked FPR cap, with ties favoring the simpler model.
- **Evidence** includes confusion counts, alerts per 10,000, average precision (as the PR-AUC summary), new vs established account counts, 200 account-cluster bootstrap replicates for fixed-threshold recall/FPR, estimator artifact size, and raw single-row CPU prediction timings. Prediction timing excludes feature retrieval, transport, and request serialization.

[Architecture decision](docs/ADR-001-point-in-time.md) · [Failure drill](docs/FAILURE-DRILL.md) · [Recorded scorecard](artifacts/report.json) · [Timing samples and machine](artifacts/benchmark.json) · [Source and artifact hashes](artifacts/manifest.json)

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python verify_report.py build/report.json
```

The optional offline Chromium regression uses `python tests/browser_smoke.py`
after generating the HTML and installing Playwright/Chromium. It covers model
switching, keyboard selection, and case replay at desktop and mobile widths.

## Limits

Synthetic labels and device relationships show how the method behaves, not how any real payment network performs. The GRU ablation changes both representation and classifier family; it is not a pure causal estimate for the sequence. No pretrained/frozen encoder, GNN, feature store, live data, or production SLA is claimed. No calibrated fraud probability, automated rejection, or real customer decision. The separate holdout is reused for reporting only. A real review workflow also needs drift, cohort impact, label quality and audit controls.

## Does same-day slot carryover replicate?

With the same score cutoff and 366 available review slots, carryover caught 84 of 653 mature frauds across three fresh synthetic cohorts. Fixed dispatch caught 70. Carryover also issued 10 more false alarms (131 versus 121), consuming 24 more review slots. Both policies stayed within capacity on all 105 days. The rule advances to a **finite service-time simulation** under the [frozen gate](docs/EXPERIMENT-005.md). The model release stays on hold. These simulated slots assume instant review and grant no unused capacity across days.

Run `python staffing_replication.py` for the per-seed scorecard. The [replay artifact](artifacts/staffing-replication.json) records the fixture hashes, denominators, and mature outcome for each case selected by only one policy. On seed 910, carryover added two caught frauds and four false alarms; the pooled improvement hides this less favorable trade-off.

## Can admitted reviews finish by their deadlines?

The staffing replication counted admissions. [Experiment 006](docs/EXPERIMENT-006.md) keeps its exact dispatch decisions and replays them through one synthetic FIFO reviewer per 24-hour day. The reviewer starts empty at midnight. There is no overnight handoff. The 60- and 180-minute service assumptions are sensitivity settings. We have no observed analyst duration data.

| Policy | Minutes per review | Admitted | On-time fraud / false alarms | Finished late | In service / waiting at midnight |
|---|---:|---:|---:|---:|---:|
| Fixed slots | 0 | 191 | 70 / 121 | 0 | 0 / 0 |
| Carryover | 0 | 215 | 84 / 131 | 0 | 0 / 0 |
| Fixed slots | 60 | 191 | 46 / 82 | 7 | 56 / 0 |
| Carryover | 60 | 215 | 63 / 100 | 4 | 44 / 4 |
| Fixed slots | 180 | 191 | 44 / 75 | 16 | 56 / 0 |
| Carryover | 180 | 215 | 55 / 92 | 12 | 48 / 8 |

These are the same 653 mature frauds in 52,500 attempts from seeds 908–910. The frozen daily schedule releases its final slot one second before midnight. A review admitted then cannot finish a positive-minute service before the same-day cutoff. This boundary accounts for some losses and warrants testing a last feasible start time. The model stays on hold.

Run `python service_replay.py` and compare `build/service-replay.json` to the [recorded scorecard](artifacts/service-replay.json). Each cohort includes the first missed carryover deadline at 60 minutes with admission, start, finish (if observed) and close timestamps.

## Which reviews can finish before their deadlines?

Run `python feasible_admission.py` to replay the frozen carryover admissions against a schedule that checks the time a reviewer needs before spending a slot. If the highest-scoring case cannot finish in time, the scheduler can use the slot for another eligible case. Both policies see the same scores and visibility times.

At an assumed 60 minutes per case, three previously studied synthetic cohorts contained 52,500 attempts and 653 mature frauds. The control admitted 215 cases: 163 finished on time, four finished late, and 48 were unfinished at midnight. The candidate admitted 166 and finished all 166 on time. On-time fraud reviews increased from 63 to 65, and on-time false alarms from 100 to 101. The candidate admitted two different case IDs and excluded 51 control admissions. It used 49 fewer slots. The slot budget and score threshold were identical.

The known-duration feasibility check accounts for the absence of late candidate completions. The final slot opens one second before midnight. The next experiment varies the difference between expected and actual service times. The underlying model release stays on hold. See the [prospective protocol](docs/EXPERIMENT-007.md) and the [per-cohort scorecard and changed case IDs](artifacts/feasible-admission.json).

## When review duration is uncertain

The [duration uncertainty study](docs/EXPERIMENT-008.md) freezes admission at a 60-minute forecast and pairs each synthetic case with the same realized duration under both policies. On the same 52,500 attempts as the previous study, the deadline-aware candidate used 166 slots and carryover used 215.

| Realized minutes per case | Candidate on-time fraud / false alarms | Carryover on-time fraud / false alarms | Candidate late / unfinished at close |
| --- | --- | --- | --- |
| 60 | 65 / 101 | 63 / 100 | 0 / 0 |
| 30 or 90 | 63 / 101 | 61 / 102 | 1 / 1 |
| 60 or 120 | 62 / 100 | 60 / 99 | 3 / 1 |

With 30- or 90-minute reviews, two candidate admissions missed their deadlines. The next study will test whether incorporating actual completions into scheduling improves the decision. The assigned durations are synthetic and all three cohorts were previously studied. The model release remains on hold.

Run `python duration_uncertainty.py` and compare `build/duration-uncertainty.json` with the [frozen scorecard](artifacts/duration-uncertainty.json).

### Scheduling with observed reviewer availability

[Experiment 009](docs/EXPERIMENT-009.md) starts a case only when the reviewer is idle, using completions to reconsider cases that have become visible. At the fixed 60-minute forecast and simulated 30/90-minute service times, the feedback policy completed 64 fraud reviews and 100 false alarms on time. Forecast-based admission completed 63 and 101. Each policy admitted 166 cases, finished one late and left one unfinished across 52,500 synthetic attempts. In the 60/120-minute stress test, each policy missed four on-time completions. The primary decision rule required fewer misses, so the forecast baseline remains the reference and the model stays on hold.

Run `python availability_feedback.py` and compare `build/availability-feedback.json` to the [frozen scorecard](artifacts/availability-feedback.json). It contains the first changed decision in each scenario and cohort. All three cohorts were previously studied. These synthetic service times assume a single reviewer and immediate completion signals.

### Fresh threshold and queue evaluation

The [preregistered population](docs/EXPERIMENT-010.md) contains 17,500 synthetic authorizations, including 198 mature frauds. It shares zero authorization, account, device or merchant keys with development. The frozen graph cutoff flagged 40 frauds and 62 legitimate payments, yielding 20.20% recall, 0.358% FPR and 58.29 alerts per 10,000. The forecast queue admitted 47 of those 102 alerts. With simulated 30/90-minute service, it completed 18 fraud reviews and 28 false alarms on time and left one review unfinished at close.

Release-burst visibility produced the same aggregate counts. In the 6,224-request cold-start mix, the cutoff flagged 18 frauds and 19 legitimate payments. Both operating limits held across the three paired views of this single seed. The decision is to replicate on an independent population. Historical model promotion remains on hold.

Generate the [scorecard](artifacts/fresh-shift-audit.json) with `python fresh_shift_audit.py`, then compare it with `cmp artifacts/fresh-shift-audit.json build/fresh-shift-audit.json`. It includes both confusion matrices and 200-replicate account-bootstrap intervals for the raw threshold.

### Replicating the frozen threshold across populations

[Experiment 011](docs/EXPERIMENT-011.md) fixed 16 disjoint seeds before evaluation. Across 280,000 mature synthetic authorizations, the cutoff flagged 650 of 3,274 frauds and 1,200 of 276,726 legitimate payments (19.85% recall, 0.434% FPR, 66.07 alerts per 10,000). Two seeds exceeded the 0.50% FPR limit. Seed 933 also exceeded the 75-alert budget. The release decision is **hold**, even though the pooled rates meet both limits. The earlier failed seed 905 and passing seed 921 remain separate historical comparisons.

The cutoff flagged no requests among 7,210 with no previously visible account history. Those requests included 24 frauds spread across 11 seeds, below the prespecified 30-positive minimum. Every seed had zero cold true positives, so every defined whole-cohort bootstrap resample also had zero recall. Its empirical interval of [0, 0] cannot bound recall in an unseen population.

Run `python cohort_replication.py`, then `cmp artifacts/cohort-replication.json build/cohort-replication.json`. The [scorecard](artifacts/cohort-replication.json) lists each fixture digest and each cold and established confusion matrix before the pooled results. The model and cutoff were trained and selected on earlier data. This study uses the same synthetic generator throughout.

### Cold-start fallback with a separate review budget

[Experiment 012](docs/EXPERIMENT-012.md) fixed a five-per-10,000 additional alert budget and 24 new independent synthetic seeds before evaluation. Using only the development validation window, the policy selected a strict amount cutoff of 21,846 minor units for requests without visible account history that the graph model would otherwise pass. Eight of 17,500 development attempts qualified.

Across 420,000 mature synthetic holdout attempts, 10,716 were cold and 31 of those were frauds. The fallback caught two additional frauds and flagged 232 additional legitimate attempts. Cold recall rose from 0/31 to 2/31 (6.45%). The descriptive 95% seed-bootstrap interval for the gain spans 0–18.18 percentage points. Nineteen seeds contained a cold fraud.

The 234 extra alerts amounted to 5.57 per 10,000 overall. Eighteen seeds exceeded the separate five-alert limit. Nine exceeded a combined global limit, compared with two for the graph-only baseline. A development-calibrated amount threshold does not guarantee a future workload cap. Keep both the fallback and model on hold.

Run `python cold_fallback.py` and compare `build/cold-fallback.json` against the [published scorecard](artifacts/cold-fallback.json). It includes calibration, both policies' per-seed counts, fixture digests and all failed seeds. Historical experiments, including failures on seeds 905, 933 and 936, remain separate. This offline test measures alert demand with one synthetic generator.

### Can a hard cap preserve the value of cold-start alerts?

The graph model and amount cutoff were fixed before evaluation. The capped fallback earned one additional review slot per 2,000 actual arrivals, started with zero slots, and spent slots in arrival order. Across 420,000 new mature synthetic authorizations, 10,685 had no visible account history and 37 of those were fraud.

| Policy | All frauds flagged / 4,880 | False alarms / 415,120 legitimate | Cold frauds / 37 | Cohorts exceeding a global limit / 24 |
| --- | ---: | ---: | ---: | ---: |
| Graph alone | 977 | 1,738 | 0 | 1 |
| Graph + uncapped amount fallback | 978 | 1,965 | 1 | 7 |
| Graph + capped amount fallback | 977 | 1,884 | 0 | 3 |

Every arrival prefix met the separate five-per-10,000 budget. All 146 admitted fallback alerts were legitimate. Of 82 denied opportunities, 28 arrived before any credit accrued and 54 after accrued credits had been spent. On seed 997, arrival 2,155 used the first slot on a legitimate authorization. Arrival 2,671 was fraud and could not be admitted. Across all cohorts, 46 slots were still unused at close. Information about eventual outcomes was available only during evaluation.

**Decision: hold.** The cap removed 81 false alarms relative to the uncapped fallback and also removed its only additional true positive. The empirical interval for incremental cold recall versus the graph was [0, 0] because all 24 observed gains were zero. Future recall remains uncertain. These results measure alert decisions on ordinary synthetic traffic.

Open the cold-start panel in the offline risk desk with `python demo.py`. Reproduce the full [scorecard and arrival ledger](artifacts/chronological-cap.json) with `python chronological_cap.py` and `cmp artifacts/chronological-cap.json build/chronological-cap.json`. The [preregistered protocol](docs/EXPERIMENT-013.md) fixes the cohort identities, budget, eligibility and decision criteria.

### Does giving a denied review time to wait recover fraud?

[Experiment 014](docs/EXPERIMENT-014.md) let an eligible request wait for the next earned review slot, for at most six hours or until its original deadline. Slots still accrued once per 2,000 arrivals. A FIFO queue held at most four requests and gave pending work priority over the current request.

On 420,000 fresh mature synthetic authorizations, immediate expiry and deferral each flagged 1,028 of 4,994 frauds, including 1 of 41 cold-start frauds. False alarms rose from 1,968 to 1,970. Of 225 eligible fallback requests, 77 entered the queue. Five received a slot, 72 expired, and none encountered a full queue. Peak pending occupancy was two. Across all eligible requests the median decision wait was zero and p95 was six hours. Among queued requests, median, p95 and maximum were each six hours (nearest-rank percentiles).

Deferral added five reviews and displaced three that immediate expiry would have admitted. All eight were legitimate authorizations. Every incremental credit and time bound held, but both policies breached at least one global operating limit in the same 11 of 24 cohorts. **Hold.** Recorded waits are simulated shadow-review time. No payment authorization was delayed.

Generate the [cohort scorecard and decision ledger](artifacts/deferred-reviews.json) with `python deferred_reviews.py`, then run `cmp artifacts/deferred-reviews.json build/deferred-reviews.json`. Open the cold-start panel with `python demo.py` to compare operating limits, wait and displacement.

### Why most cold-start fraud never reached a queue

[Diagnostic 015](docs/DIAGNOSTIC-015.md) traces 72 previously studied synthetic cohorts through the frozen graph and amount gates. Across 1,260,000 authorizations, 32,135 had no visible account history. Among their 109 mature frauds, the graph raised zero alerts and 105 fell at or below the amount cutoff. Only four qualified for discretionary review. Reviewing every qualifying request without a capacity or time constraint could therefore have caught at most 4/109 (3.67%) on these historical populations. The same gate also qualified 683 of 32,026 legitimate cold authorizations.

| Historical policy | Cold frauds | Amount-ineligible | Denied after credit was spent | Admitted | Expired or overflowed |
| --- | ---: | ---: | ---: | ---: | ---: |
| 012 · Uncapped amount rule | 31 | 29 | 0 | 2 | 0 |
| 013 · Immediate expiry | 37 | 36 | 1 | 0 | 0 |
| 014 · Immediate expiry | 41 | 40 | 0 | 1 | 0 |
| 014 · Bounded wait (same 41 frauds) | 41 | 40 | 0 | 1 | 0 |

For the latest 24 cohorts, raw reconstruction matched each published fixture digest and gate count. Among 40 amount-ineligible frauds, one had no device, 34 had a device with no visible account link in the preceding seven days, and five had a visible link. Among 10,469 amount-ineligible legitimate attempts, the same three counts were 367, 8,542 and 1,560. Device presence alone leaves most missed frauds without prior linkage. A new eligibility study would need to evaluate an authorization-time signal that covers this population, check its legitimate-alert demand on development data, and freeze it before testing new cohorts. Historical device availability establishes neither predictive benefit nor rollout readiness.

Run `python cold_path.py` and `cmp artifacts/cold-path.json build/cold-path.json`. The [diagnostic report](artifacts/cold-path.json) contains per-seed cold fraud and legitimate paths, source and fixture digests, and point-in-time device availability. Open the offline desk with `python demo.py`. The model remains on hold.

### Does merchant context offer enough coverage at an affordable review volume?

[Audit 016](docs/AUDIT-016.md) measured historical merchant context where both account history and device links were unavailable, the graph raised no alert, and the current amount passed the old cutoff. For each target, the new signal compares its amount with the median of at least 20 earlier amounts at the same merchant, visible at authorization within the preceding seven days. The original graph retained its training on seed 904. Neither development window supplied outcome labels to this audit.

| Seed-904 development window | All attempts | Merchant history / targets | Graph only | Original amount extras | Merchant extras | Graph + merchant |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Days 100–119 · calibration | 10,000 | 199 / 207 | 71 | 5 | 5 | 76 |
| Days 120–134 · later workload | 7,500 | 158 / 165 | 44 | 3 | 2 | 46 |

The [strict cutoff of 6731/1406](https://github.com/Karan240997/transaction-risk-lab/issues/1#issuecomment-7644991514) was recorded before measuring the later window. Eight calibration targets and seven later targets lacked sufficient history; each supplied a merchant ID. The later replacement generated 2.67 additional alerts per 10,000 attempts and 61.33 total with the graph. Keeping both fallbacks would generate 6.67 extra per 10,000, exceeding the five-alert limit. Calibration graph-plus-merchant demand was 76 per 10,000, above the reference limit of 75. Only later-window demand was a preregistered workload gate.

**Decision:** carry the replacement cutoff forward for prospective preregistration. Coverage and workload are development measurements from one seed. Cold-fraud recall, false-positive rate and production demand remain unmeasured for this candidate. Model release stays on hold.

Run `python merchant_volume.py` and `cmp artifacts/merchant-volume.json build/merchant-volume.json`. The [scorecard](artifacts/merchant-volume.json) lists all selected IDs, device strata, eligibility denominators and separate combined budgets. To regenerate the original calibration prefix alone, use `python merchant_volume.py --calibration-only --output build/merchant-calibration.json`. View the comparison in the offline desk with `python demo.py`.

### Did the locked merchant replacement catch more fraud?

[Experiment 017](docs/EXPERIMENT-017.md) fixed 24 new populations and both workload limits before evaluation. Across 420,000 synthetic authorizations with mature outcomes, 4,913 were fraud and 415,087 were legitimate. Of 10,820 cold requests, 36 were fraud, spread across 22 cohorts.

| Policy | All frauds flagged | All false alarms | Cold frauds flagged / observed | Alerts / 10,000 | Cohorts over a global limit |
| --- | ---: | ---: | ---: | ---: | ---: |
| Graph alone | 975 | 1,775 | 0 / 36 | 65.48 | 5 |
| Graph + original amount rule | 977 | 2,000 | 2 / 36 | 70.88 | 9 |
| Graph + merchant replacement | 975 | 1,994 | 0 / 36 | 70.69 | 11 |

The merchant signal had sufficient history for 8,628 of 8,915 targeted requests, including 30 of 31 targeted frauds. All 219 merchant alerts were legitimate. The replacement lost the two cold detections from the original amount rule and raised six fewer false alarms overall. Extra merchant demand rose from 2.67 per 10,000 in later development to 5.21 on the fresh populations. Eighteen cohorts exceeded the five-extra-alert limit and 19 exceeded at least one operating limit. All 24 passed the coverage requirement.

**Decision: hold.** Cold recall fell 5.56 percentage points relative to the amount rule, with a paired whole-cohort empirical 95% interval from −14.81 to 0 points. The change versus the graph was zero in every cohort. Sparse positive outcomes and one synthetic generator limit extrapolation. Run `python merchant_holdout.py` and `cmp artifacts/merchant-holdout.json build/merchant-holdout.json`. The [scorecard](artifacts/merchant-holdout.json) includes each failed seed, changed request IDs, subgroup denominators and account-bootstrap intervals. Run `python demo.py` and open `build/risk-desk.html` to compare the policies.

### Why did the locked merchant rule generate more alerts on the holdout?

Later development produced 2 alerts from 7,500 attempts (2.667 per 10,000). The 24 historical holdouts produced 219 from 420,000 attempts (5.214 per 10,000). The alert rate is the product of three proportions. The final column allocates the **+2.548 alerts per 10,000** difference by averaging each factor's contribution across all six possible orders of replacement.

| Factor | Later development | Pooled holdout | Contribution in alerts per 10,000 |
| --- | ---: | ---: | ---: |
| Target requests / attempts | 165/7,500 (2.20%) | 8,915/420,000 (2.12%) | −0.142 |
| Supported merchant histories / targets | 158/165 (95.76%) | 8,628/8,915 (96.78%) | +0.042 |
| Cutoff crossings / supported histories | 2/158 (1.27%) | 219/8,628 (2.54%) | +2.647 |

The higher crossing rate accounted for the increase, while a lower share of target requests partially offset it. The calibration window had 5 crossings in 199 supported histories (2.51%). Omitting one holdout seed at a time left a difference of +2.377 to +2.725 alerts per 10,000. Changing the later development count by one alert would put the difference between +1.214 and +3.881. These sensitivity ranges describe the influence of the observed counts. The source data do not identify a cause of the higher crossing rate. The model stays on hold.

Reproduce the [exact per-seed decomposition](artifacts/merchant-volume-shift.json) with `python merchant_volume_shift.py` and `cmp artifacts/merchant-volume-shift.json build/merchant-volume-shift.json`. This calculation uses only the two pinned scorecards and the Python standard library. [Diagnostic plan](docs/DIAGNOSTIC-018.md).

### Monitoring a sparse review stream

[Experiment 019](docs/EXPERIMENT-019.md) compares two alarms at daily close. A daily budget alarm triggers above five incremental alerts per 10,000 attempts. A seven-day alarm requires 50 eligible requests and a one-sided binomial tail probability of at most 0.05. For 3,500 attempts that requires five alerts. Both alarms see only counts available by that close.

Each of 64 paired synthetic streams ran for 42 days with 500 attempts per day. Control traffic had an expected rate of four alerts per 10,000 attempts. The paired injection raised it to sixteen for days 15–28, then restored the control process.

| Monitor | Control days flagged / 2,688 | Control episodes | Injections detected / 64 | Median / p95 detection delay | Flagged days after shift / 896 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Daily budget | 480 | 410 | 64 | 1 / 3 days | 161 |
| Seven-day evidence | 38 | 15 | 61 | 5 / 11 days | 143 |

The seven-day monitor reduced noisy control flags but missed three injected shifts. It lacked sufficient history or exposure on 393 control days, including the first six days of every stream. Delay counts completed shift days among detections. The daily alarm was active on the previous close for six first-day detections. Overlapping windows mean the per-window tail cutoff provides no stream-level false-alarm guarantee. These simulated operating characteristics leave the fraud policy on hold.

Run `python sparse_monitor.py` and `cmp artifacts/sparse-monitor.json build/sparse-monitor.json` for the [complete paired daily counts and decisions](artifacts/sparse-monitor.json). Run `python demo.py` to open the comparison in the offline desk.

### What did late data change for the operator?

The same two monitors processed 64 new paired synthetic streams with 100–1,000 attempts per day. Five feeds per stream arrived one or two days late. Each monitor waited for the complete counts it required, retained its initial close status, and released any revised alarm on the day the data arrived.

| Monitor | Feed | Control page days | Control episodes | Detected shifts / 64 | Median / p95 days to detect |
| --- | --- | ---: | ---: | ---: | ---: |
| Daily budget | On time | 476 | 365 | 64 | 2 / 5 |
| Daily budget | Delayed | 468 | 366 | 64 | 3 / 5 |
| Seven-day evidence | On time | 51 | 15 | 58 | 5 / 12 |
| Seven-day evidence | Delayed | 45 | 23 | 58 | 5 / 12 |

Several alarms can arrive on the same day. Counting each operator page day once reduced the apparent number of page days after a delay, even as the seven-day alarms broke into more episodes. Per arm, the daily monitor revised 320 incomplete verdicts and the seven-day monitor revised 448. The seven-day control had four complete closes with too little exposure and 384 warm-up closes. All final source-day decisions matched the complete feed. Detection delay counts elapsed shift days among detections. These streams simulate count arrival and paging, without fraud labels or production traffic. The model remains on hold.

Run `python late_close.py` and `cmp artifacts/late-close.json build/late-close.json` to reproduce the [per-seed measurements and first stream’s close history](artifacts/late-close.json). Open `build/risk-desk.html` after `python demo.py` to view the comparison. [Frozen protocol](docs/EXPERIMENT-020.md).

### Does a worker restart duplicate a manifest notification?

A local SQLite worker processed 1,536 deliveries from 16 synthetic streams. It accepted 672 final manifests, recognized 672 identical redeliveries, and quarantined 96 distinct conflicting payloads from 192 contradictory deliveries. Every accepted manifest produced one durable notification. The 1,344 final daily and seven-day verdicts matched the complete-feed monitors.

The worker records counts, verdicts, outbox and input offset in one transaction. Killing its process immediately before committing input 257 left the cursor at 256. Killing it immediately after left the cursor at 257. A separate receiver persisted its first receipt before the dispatcher died without acknowledging it. On restart the dispatcher retried that receipt against the same persistent identity. All nine recovery runs converged to the uninterrupted ledger and 672 distinct receipts.

Run `python manifest_drill.py`, then `cmp artifacts/manifest-recovery.json build/manifest-recovery.json`. The CLI prints local subprocess recovery timings separately from the [deterministic scorecard](artifacts/manifest-recovery.json). The offline desk includes the checkpoint comparison. This tests a single immutable fixed-width log, first final revisions, a single worker, and an idempotent SQLite receiver. The model stays on hold. [Frozen drill protocol](docs/EXPERIMENT-021.md).

### What happens when an approved count changes a released verdict?

Across 16 synthetic streams, 64 authorized revisions changed 44 daily decisions and 368 seven-day decisions. The worker grouped those 412 changes into 380 corrections by recipient and original notification. The two simulated desks retained all 672 original receipts. After restoring the original counts, every verdict matched its original value. Three abrupt dispatcher exits after the receiver's first correction commit recovered all 380 unique corrections with matching payloads.

Run `python revision_drill.py` and `cmp artifacts/manifest-revisions.json build/manifest-revisions.json`. The CLI prints recovery times from process restart through dispatch completion. In the existing worker command, `--approvals FILE` enables successors against an operator-supplied JSON list of exact `[stream, day, revision, attempts, eligible, alerts]` entries. Protect that file separately from the delivery log. The local simulation uses two fixed recipients and a SQLite receiver that enforces durable identities. The model remains on hold. [Protocol](docs/EXPERIMENT-022.md) · [Scorecard](artifacts/manifest-revisions.json).

### Can a healthy review desk receive corrections while its peer is down?

The bounded correction dispatcher polls the two desks independently. Each poll attempts up to 16 receipts per desk, in creation order. A transient connection failure blocks that desk's first unacknowledged correction until a durable deadline. Delays grow from one to eight logical ticks. A successful delivery resets backoff. Receipt collisions and missing originals raise errors.

Run `python outage_drill.py` to exercise both outage directions on the approved-revision fixture. Across 15 polls during each outage, the unavailable desk received four attempts. The healthy desk consumed 240 monitoring corrections or all 44 daily corrections, depending on which desk remained available. After restart and recovery, both receipt sequences matched uninterrupted dispatch, including reversals. See [local observations](artifacts/recipient-outage.json) and the [pre-run protocol](https://github.com/Karan240997/transaction-risk-lab/issues/1#issuecomment-7830794428).

This opt-in Python dispatcher assumes a single owner, a stable SQLite queue, previously delivered originals, and nondecreasing logical ticks supplied by the caller. The simulated connection fails immediately. The timings cover local queue drain after service restoration and exclude outage time, network latency and process startup. The model remains on hold.

### Can the second desk commit corrections while a receiver hangs?

Run `python deadline_drill.py` to start two disposable loopback TCP receivers and an ordered queue of 16 synthetic corrections per desk. The opt-in `deadline_delivery.poll_loopback` opens one queue connection per desk and applies one wall-clock deadline across connect, send and acknowledgment for each correction. One poller owns the queue. A receiver must first durably apply the correction by its existing identity, then respond with the three bytes `OK\n`. The sender treats connection loss and timeouts as retryable. A partial acknowledgment cannot extend the deadline.

In both [local trials](artifacts/receiver-deadline.json), all 16 healthy-desk corrections committed while its peer was still waiting. At the 400 ms deadline the sender disconnected. The stalled desk had persisted zero receipts in the pre-commit arm and one in the post-commit arm. Each retry restored the full 32 ordered receipts across both desks. The latter arm verified that the receiver could commit successfully even though the sender saw a timeout.

The trial uses trusted loopback endpoints, a single queue owner, in-order local SQLite writes and a fixed receipt set. The observed stall is receiver-side elapsed time from reading a request to observing disconnection. It excludes queue waiting and covers one observation per arm. Scheduler delays can extend observed wall time. A poll returns once both desk batches finish. This experiment measures notification delivery. The existing model release decision remains on hold.

### Do frozen graph and velocity thresholds meet the same merchant-cohort limits?

Run `python merchant_threshold_study.py` with the pinned CPU dependencies and compare
`build/merchant-threshold-study.json` with the [published scorecard](artifacts/merchant-threshold-study.json).
The [prospective protocol](https://github.com/Karan240997/transaction-risk-lab/issues/1#issuecomment-7880813385)
fixed eight fresh, disjoint populations, the estimator training recipe, both thresholds, label cutoff,
segments, uncertainty calculation and operating gates before evaluation.

| Mature synthetic cohort | Attempts | Frauds | Graph caught / false alarms | Velocity caught / false alarms | Paired recall gain (95% cohort-bootstrap interval) |
| --- | ---: | ---: | ---: | ---: | --- |
| All | 140,000 | 1,638 | 373 / 628 | 228 / 718 | +8.85 percentage points (7.30 to 10.19) |
| Top 12 prior-volume merchants per seed | 14,029 | 159 | 35 / 69 | 22 / 77 | +8.18 points (3.72 to 13.67) |
| Cold accounts | 3,667 | 11 | 0 / 0 | 0 / 0 | Sparse: 11 positives across five seeds |

The graph policy caught 250 frauds missed by velocity and missed 105 caught by velocity.
It sent 71.50 alerts per 10,000 attempts with a 0.454% pooled false-positive rate. Velocity sent
67.57 alerts per 10,000 with a 0.519% false-positive rate. The graph policy breached at least
one operating gate on one seed and velocity on five. Both remain on hold under the requirement
to pass every cohort. The segments may overlap. Merchant ranks use only historical rows visible
before the evaluation window. Merchant IDs in this generator are sampled uniformly, so a top-volume
rank here measures realized historical traffic. The intervals resample eight synthetic populations.

### Can a shared review desk keep up when one merchant's traffic arrives early?

Run `python merchant_capacity_study.py` in the pinned CPU environment. Compare
`build/merchant-capacity-study.json` with the [published scorecard](artifacts/merchant-capacity-study.json).
The [prospective protocol](docs/MERCHANT-CAPACITY-PROTOCOL.md) locked four fresh seeds and both
thresholds before outcome analysis. Each traffic arm contains the same 70,000 attempts and
797 mature frauds. In the stress arm, 34,849 attempts belong to one merchant per cohort
and arrive during the first hour of their respective day. Scoring uses the shifted
point-in-time history. Each policy gets one shared FIFO review slot per six-hour interval.

| Traffic | Threshold | Raw alerts | Reviewed fraud / false alerts | Dropped fraud / false alerts | Reviewed frauds / all frauds |
| --- | --- | ---: | ---: | ---: | ---: |
| Ordinary | Graph | 472 | 69 / 125 | 106 / 172 | 69 / 797 |
| Ordinary | Velocity | 410 | 50 / 195 | 44 / 121 | 50 / 797 |
| Concentrated | Graph | 602 | 54 / 111 | 132 / 305 | 54 / 797 |
| Concentrated | Velocity | 787 | 25 / 178 | 74 / 510 | 25 / 797 |

Under concentration the graph policy flagged 186 frauds; the desk had capacity to review
54 of them. Its raw false-positive rate was 0.601% and demand was 86.0 alerts per 10,000.
Velocity reached 0.994% and 112.43 alerts per 10,000. Each policy breached at least one
raw operating limit in all four concentrated cohorts. The model stays on hold.
The ledger includes each merchant's attempts, demand, reviewed and dropped outcomes,
yield and effective recall; the column names are in `merchant_columns`. Slots expire
at bucket end. The paired stress combines merchant reassignment and clock compression,
holds outcomes fixed, and models one synthetic service discipline.

### Does score priority improve review at the same capacity?

Run `python pending_priority.py` and compare `build/pending-priority.json` with
the [published scorecard](artifacts/pending-priority.json). The
[protocol](docs/PENDING-PRIORITY-PROTOCOL.md) fixed four fresh synthetic seeds,
the earlier graph and velocity thresholds, and one review per six-hour bucket.
Both schedulers choose at bucket close. Alerts more than four hours old expire.
FIFO chooses the earliest eligible alert; priority chooses the highest eligible
score with chronological tie-breaking. Labels are used only for evaluation.

Each traffic arm contains the same 70,000 attempts and 839 mature frauds.
Counts below sum four separate cohort queues.

| Traffic | Score | Occupied slots per scheduler | FIFO fraud / false | Priority fraud / false | Frauds expired |
| --- | --- | ---: | ---: | ---: | ---: |
| Ordinary | Graph | 151 | 59 / 92 | 62 / 89 | 47 |
| Concentrated | Graph | 62 | 25 / 37 | 24 / 38 | 149 |
| Ordinary | Velocity | 195 | 43 / 152 | 46 / 149 | 36 |
| Concentrated | Velocity | 74 | 22 / 52 | 25 / 49 | 95 |

Under ordinary graph scoring, 24 frauds were reviewed only by score priority
and 21 only by FIFO. Under concentration those counts fell to two and three.
The concentrated arm moves traffic into the first hour of the day. At the first
six-hour service boundary those requests have already exceeded their four-hour
deadline. The scorecard records each merchant's served counts, queue and served
wait totals in simulated seconds, and per-cohort raw false-positive rates and
review demand. Both thresholds breached an operating limit in all four concentrated
cohorts. The model remains on hold. Capacity and patience are fixed assumptions.

### What changes if one staffed review moves to the merchant peak?

The [study protocol](docs/PEAK-SLOT-PROTOCOL.md) fixed both service clocks before
measurement. Both use four slots a day, the same scores, and the same four-hour
expiry. One moves the 06:00 UTC slot to 01:00 UTC, the end of the generator's
known merchant burst. At each slot the scheduler takes the highest-scoring
eligible alert. Run `python peak_slot_study.py` and compare
`build/peak-slot-study.json` with the [published scorecard](artifacts/peak-slot-study.json).

Four paired synthetic cohorts contained 70,000 attempts and 811 mature frauds
in each traffic arm. Each table entry sums four independent queues with 560
staffed slots in total. False reviews are legitimate transactions sent to review.

| Traffic | Score | Even clock, fraud / false reviews | Peak clock, fraud / false reviews |
| --- | --- | ---: | ---: |
| Ordinary | Graph | 55 / 97 | 59 / 92 |
| Concentrated | Graph | 21 / 37 | 55 / 112 |
| Ordinary | Velocity | 42 / 148 | 41 / 131 |
| Concentrated | Velocity | 14 / 49 | 35 / 152 |

For concentrated graph alerts, 37 frauds were reviewed only on the peak clock
and three only on the even clock. Outside the dominant merchant, frauds reviewed
rose from 21 to 22. Under velocity scoring that count fell from 14 to nine.
The graph threshold breached a raw operating limit in three of four concentrated
cohorts, and velocity did so in all four. The model stays on hold. The peak time
is known by construction. These simulated queues measure review allocation
under fixed patience and staffing, without measuring fraud losses or analyst speed.

### Can staffing follow a changed merchant peak using only past arrivals?

Run `python prior_arrival_clock.py`. The [frozen protocol](docs/PRIOR-ARRIVAL-PROTOCOL.md)
selects one movable slot from the prior three days of available authorizations.
Three other slots and the graph and velocity thresholds stay fixed. Four fresh
synthetic cohorts contained 70,000 attempts and 783 mature frauds in total.
After an eight-hour shift, each adaptive clock moved from 01:00 to 09:00 UTC
after two complete days at the new peak.

| Policy and schedule | Staffed slots | Frauds reviewed | Legitimate reviews | Frauds reviewed outside dominant merchant |
| --- | ---: | ---: | ---: | ---: |
| Graph, fixed | 560 | 36 | 67 | 15 |
| Graph, adaptive | 560 | 58 | 106 | 14 |
| Velocity, fixed | 560 | 14 | 106 | 7 |
| Velocity, adaptive | 560 | 26 | 205 | 8 |

Graph remained inside both raw operating limits on these four cohorts.
Velocity breached a limit on each. Earlier cohorts and the drop in graph
coverage outside the dominant merchant support retaining the hold.
This study measures review allocation under a sustained synthetic shift.
[Daily clocks, fixture hashes and complete scorecard](artifacts/prior-arrival-clock.json)

### What does a movable slot reserved for other merchants buy?

Run `python merchant_coverage.py` and compare `build/merchant-coverage.json`
with the [scorecard](artifacts/merchant-coverage.json). The
[protocol](docs/MERCHANT-COVERAGE-PROTOCOL.md) fixed four unseen synthetic
cohorts and two week-long displacements of the main merchant's burst.
Both schedules select the same four service times daily. At the movable slot,
coverage prefers a visible alert outside that merchant when available.

Across 70,000 attempts with 833 mature fraud outcomes, each policy had 560
staffed slots. Counts below show frauds reviewed / legitimate reviews.

| Score and allocation | Dominant merchant | Other merchants | Total |
| --- | ---: | ---: | ---: |
| Graph, standard priority | 22 / 63 | 20 / 31 | 42 / 94 |
| Graph, coverage preference | 20 / 60 | 20 / 36 | 40 / 96 |
| Velocity, standard priority | 20 / 129 | 9 / 35 | 29 / 164 |
| Velocity, coverage preference | 20 / 114 | 11 / 48 | 31 / 162 |

The graph preference overrode five slot decisions. It reviewed five more
legitimate transactions outside the dominant merchant and found the same
20 frauds there. Velocity gained two frauds there with 13 more legitimate
reviews. Raw threshold limits were breached in one graph cohort and all four
velocity cohorts. Retain the model hold. These results use a known synthetic
dominant merchant, fixed staffing and delayed mature labels.

### Can the review queue track a new dominant merchant?

Run `python merchant_rotation.py` and compare `build/merchant-rotation.json`
with the [published scorecard](artifacts/merchant-rotation.json). Four fresh
synthetic cohorts covered 70,000 authorizations with 799 mature fraud labels.
After swapping merchant identities, the three-day arrival estimator identified
the new dominant merchant after two completed days in all four cohorts.
Each allocation had 560 staffed slots across the entire holdout.

| Post-rotation reviews | Fixed preference, fraud / legitimate | Inferred preference, fraud / legitimate |
| --- | ---: | ---: |
| Graph, outside current dominant merchant | 5 / 13 | 6 / 17 |
| Graph, inside current dominant merchant | 20 / 47 | 20 / 42 |
| Velocity, outside current dominant merchant | 5 / 20 | 5 / 30 |
| Velocity, inside current dominant merchant | 14 / 68 | 8 / 64 |

Raw graph alerts included 367 false alarms among 535 alerts. Three of four
graph cohorts and all four velocity cohorts breached a raw operating limit.
The release stays on hold. The [preregistered protocol](docs/MERCHANT-ROTATION-PROTOCOL.md)
covers one abrupt identity swap with a fixed burst hour and a fixed review budget.

### Does requiring a minimum lead help identify near-tied merchants?

Run `python merchant_lead.py` and compare `build/merchant-lead.json` with
the [scorecard](artifacts/merchant-lead.json). Two synthetic merchants split
burst traffic with fixed 52/48 generating probabilities. Their roles swap
after 14 holdout days. The daily estimator uses only three completed days of
visible arrivals. One version switches to the count leader immediately. The
other requires a lead of ten arrivals. Both have 560 staffed slots across four
fresh cohorts with 70,000 synthetic authorizations and 874 mature frauds.

| Metric | Immediate | Ten-arrival lead |
| --- | ---: | ---: |
| Identity switches | 22 | 20 |
| Switches to the wrong designated merchant | 9 | 8 |
| Days with the wrong estimate out of 140 | 33 | 36 |
| First correct post-rotation estimate, days by cohort | 1, 3, 2, 2 | 1, 3, 2, 3 |
| Post-rotation graph fraud / legitimate reviews outside designated merchant | 22 / 42 | 22 / 40 |

The lead prevented one incorrect switch, but total wrong days rose by three.
Both frozen scoring policies breached a raw operating limit in every cohort.
The graph model produced 640 raw alerts including 424 false alarms. Retain
the release hold. The designated identity describes the generator's underlying
share, which can differ from the busiest merchant observed on any one day.
[Preregistered protocol](docs/MINIMUM-LEAD-PROTOCOL.md)

### What happens when the review desk abstains near a merchant tie?

At the movable daily slot the desk ordinarily prefers an eligible alert
outside the busiest merchant. When the two highest visible counts over the
prior three completed days differed by fewer than ten arrivals, the new arm
served the highest-priority eligible alert regardless of merchant. It did
this on 29 of 140 movable slots. Both arms offered 560 slots overall.

| Frozen scorer and routing | Fraud reviewed | Legitimate reviewed | Mature fraud missed | Unused slots |
| --- | ---: | ---: | ---: | ---: |
| Graph, immediate preference | 35 | 119 | 815 | 406 |
| Graph, abstain near a tie | 37 | 117 | 813 | 406 |
| Velocity, immediate preference | 20 | 164 | 830 | 376 |
| Velocity, abstain near a tie | 20 | 164 | 830 | 376 |

Four fresh synthetic cohorts contained 70,000 authorizations and 850 mature
frauds. Both frozen scorers exceeded a raw operating limit in all four. The
graph cutoff generated 630 alerts including 441 false alarms, independent
of how the queue was served. Retain the release hold. These counts describe
one margin, one traffic split and a four-hour queue expiry.

Run `python merchant_abstention.py` and
`cmp build/merchant-abstention.json artifacts/merchant-abstention.json`.
See the [protocol](docs/MERCHANT-ABSTENTION-PROTOCOL.md) and
[daily counts and cohort outcomes](artifacts/merchant-abstention.json).
The shared fixture uses a 500-day time offset and a distinct merchant
namespace for each seed.

### Did the graph result repeat on independent cohorts?

No. The first study found two additional frauds in the graph review queue
when the desk abstained near a merchant tie. With four fresh synthetic
cohorts, the same routing rule lost one graph fraud and gained none.
Both arms reviewed 142 graph alerts. They shared 49 fraud IDs. Abstention
routed 15 of 140 movable slots by ordinary priority.

| Cohort seed | Graph fraud IDs gained / lost | Velocity fraud IDs gained / lost |
| --- | ---: | ---: |
| 1891 | 0 / 1 | 0 / 0 |
| 1892 | 0 / 0 | 1 / 0 |
| 1893 | 0 / 0 | 0 / 0 |
| 1894 | 0 / 0 | 1 / 0 |

These cohorts contain 70,000 authorizations and 768 mature frauds. The graph
scorer produced 353 false alarms in 501 raw alerts and exceeded a raw
operating limit on two cohorts. Velocity exceeded a limit on all four.
The few changed fraud IDs do not establish a reliable routing benefit.
Retain the release hold.

Run `python abstention_replication.py` and
`cmp build/abstention-replication.json artifacts/abstention-replication.json`.
The [protocol](docs/ABSTENTION-REPLICATION-PROTOCOL.md) fixes the positive-direction
test before measurement. The [scorecard](artifacts/abstention-replication.json)
lists the paired IDs and reconciles review yield and missed fraud for each cohort.

### Why did three fraud cases change review status?

Each case had exactly one eligible staffed slot before its four-hour expiry.
In the graph queue, the merchant preference selected the second-ranked
alert. Abstaining sent the first-ranked alert to review and the fraud expired.
In both velocity cases the fraud ranked first. Abstaining sent it to review
while merchant preference selected a different alert.

| Seed / scorer | Eligible alerts | Fraud rank | Arm serving fraud | Seconds from expiry to next slot |
| --- | ---: | ---: | --- | ---: |
| 1891 / graph | 4 | 2 | Immediate preference | 28,052 |
| 1892 / velocity | 8 | 1 | Abstention | 26,064 |
| 1894 / velocity | 5 | 1 | Abstention | 25,892 |

All three differences were permanent within the replay. In the two velocity
cohorts, earlier slots had already diverged three and eighteen days before
the target's only review opportunity. The audit reconciles all eight
scorer/cohort comparisons against the published replication, including
the cohort with no discordant fraud IDs. It adds no independent observations
and leaves the release hold in place.

Run `python slot_divergence.py` and
`cmp build/slot-divergence.json artifacts/slot-divergence.json`.
The [case timelines](artifacts/slot-divergence.json) record availability,
priority rank, winning IDs and expiry. The [audit protocol](docs/SLOT-DIVERGENCE-PROTOCOL.md)
defines permanent displacement and right-censored cases.

### Can a later review slot reach more fraud alerts before they expire?

Across four fresh synthetic cohorts, delaying the movable daily slot gave
11 additional graph fraud alerts and five additional velocity fraud alerts
a review opportunity. Neither scorer lost an opportunity. Actual graph fraud
reviews fell from 54 to 53; velocity fraud reviews rose from 30 to 32.

| Scorer and clock | Expired before any slot, fraud / legitimate | Eligible but unserved, fraud / legitimate | Reviewed, fraud / legitimate |
| --- | ---: | ---: | ---: |
| Graph, original | 21 / 48 | 94 / 203 | 54 / 104 |
| Graph, later | 10 / 30 | 106 / 221 | 53 / 104 |
| Velocity, original | 13 / 92 | 56 / 446 | 30 / 145 |
| Velocity, later | 8 / 58 | 59 / 481 | 32 / 144 |

There were 70,000 attempts and 785 mature frauds. Both arms offered 560
slots. Only the movable slot changed, on all 140 cohort-days; the later
clock added two hours, capped at 11:00. Both arms used the same merchant
preference and four-hour expiry. More alerts were eligible to compete for the
same slots. At frozen cutoffs graph generated 355 false alarms among 524
alerts, breaching a raw operating limit on three cohorts. Velocity breached
on all four. Retain the hold.

Run `python movable_slot_expiry.py` and
`cmp build/movable-slot-expiry.json artifacts/movable-slot-expiry.json`.
The [prespecified protocol](docs/MOVABLE-SLOT-EXPIRY-PROTOCOL.md) defines the
end-of-observation rule. The [scorecard](artifacts/movable-slot-expiry.json)
includes paired gains and losses by label and cohort.

### Did merchant preference keep newly reachable graph fraud out of review?

On the previously measured four cohorts, each of the 11 newly reachable
frauds competed at just one later slot. Both routing rules served the case
ranked first. Merchant preference additionally served cases ranked third and
fifth. Ordinary priority served no additional case. The remaining eight
ranked second through tenth and lost under both rules.

| Service clock | Merchant preference, fraud / legitimate reviewed | Ordinary priority, fraud / legitimate reviewed |
| --- | ---: | ---: |
| Original | 54 / 104 | 52 / 106 |
| Later | 53 / 104 | 49 / 108 |

The table covers the full graph queue, with 560 staffed slots per cell. Moving
the slot reduced total fraud reviews by one with preference and by three with
ordinary priority. All 11 targets gained eligibility on the later clock under
both routing rules. This retrospective replay explains the prior study;
the raw scoring thresholds and release hold still apply.

Run `python clock_contention.py` and
`cmp build/clock-contention.json artifacts/clock-contention.json`.
The [case traces](artifacts/clock-contention.json) pair the original and later
slots with ranked candidates and competing winner IDs. The
[audit protocol](docs/CLOCK-PREFERENCE-CONTENTION-PROTOCOL.md) fixes cohort
selection and the four comparisons.

### Does promoting near-expiry alerts improve fraud review yield?

Across four fresh synthetic cohorts, the queue promoted the earliest-expiring
alert among the top three eligible candidates when it had no more than one
hour left. The graph queue changed five selections, gaining one fraud review
and displacing two. The velocity queue changed one selection, gaining one
fraud review and displacing one legitimate review.

| Scorer | Ordinary reviews, fraud / legitimate | Promotion reviews, fraud / legitimate | Fraud gained / displaced | Unused slots per arm |
| --- | ---: | ---: | ---: | ---: |
| Graph | 46 / 109 | 45 / 110 | 1 / 2 | 405 |
| Velocity | 32 / 151 | 33 / 150 | 1 / 0 | 377 |

The trial covered 70,000 authorizations and 808 mature frauds, with 560
staffed slots per arm. The clock, raw thresholds and four-hour expiry were
fixed. Graph generated 410 false alarms among 569 raw alerts and exceeded
a raw operating limit on three cohorts. Velocity exceeded a limit on all four.
The small, opposite changes in review yield leave the release hold in place.

Run `python bounded_expiry.py` and
`cmp build/bounded-expiry.json artifacts/bounded-expiry.json`. The
[trial protocol](docs/BOUNDED-EXPIRY-PROTOCOL.md) defines the promotion window
and tie rules. The [scorecard](artifacts/bounded-expiry.json) lists each
overridden winner, its replacement, original rank and seconds to expiry.

### Which bound limited near-expiry promotion?

The one-hour window limited more decisions than the top-three rank bound
on the recorded queues. Removing the time bound changed the local winner
in 56 of 103 contested graph slots and 92 of 137 contested velocity slots.
Removing the rank bound alone changed one graph winner and no velocity winners.

| Recorded queue | Staffed / nonempty / contested slots | Eligible candidate appearances | Within one hour, rank 4+ | Over one hour, ranks 1–3 |
| --- | ---: | ---: | ---: | ---: |
| Graph | 560 / 155 / 103 | 543 | 1 | 319 |
| Velocity | 560 / 183 / 137 | 721 | 0 | 422 |

An alert can appear at multiple slots. There were 536 distinct eligible
graph alerts and 718 distinct eligible velocity alerts across the four original
cohorts. Each comparison fixes the candidate list at that slot; measuring
downstream fraud gained or displaced requires a separate policy replay.
The release remains on hold.

Run `python expiry_bound_support.py` and
`cmp build/expiry-bound-support.json artifacts/expiry-bound-support.json`.
The [scorecard](artifacts/expiry-bound-support.json) separates the first-ranked
candidate from ranks two and three for each seed. The
[protocol](docs/EXPIRY-BOUND-SUPPORT-PROTOCOL.md) defines all denominators.
