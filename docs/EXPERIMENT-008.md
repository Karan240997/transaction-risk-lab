# Experiment 008 · Review duration uncertainty

Frozen before scoring. On the same synthetic cohorts, seeds 908 through 910, preserve every recorded input and the carryover and feasible admission schedules from experiment 007 at the 60-minute forecast. Evaluate two single-worker FIFO queues on paired realized durations. The scheduler continues to use the fixed forecast even after prior work overruns. Realized durations are hidden from admission.

- Calibration control: every case takes 60 minutes. Require exact reproduction of the per-cohort counts and fixture hashes from experiment 007.
- Primary: assign 30 or 90 minutes per case with the low bit of the first byte of SHA-256 over UTF-8 `seed:case_id` (even = 30). The same case keeps its duration across policies.
- Stress: use the same split with durations 60 and 120 minutes.
- Record admissions, on-time fraud, on-time false alarms, unknown outcomes, late completions, in-service and waiting cases at close, and unused slots. Report the distribution of assigned service times for admitted cases per policy. Preserve the existing end-of-day cutoff and tie order.
- Report both policies for every scenario and cohort. If the candidate misses any deadlines or has unfinished work under the primary scenario, test observed workload feedback next. Otherwise test a wider duration distribution. Model release remains on hold regardless of the scheduling result.

These synthetic sensitivity scenarios do not estimate the distribution of analyst handling times. Reused cohorts support paired comparisons only.
