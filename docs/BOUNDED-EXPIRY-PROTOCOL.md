# Bounded near-expiry queue priority

Use four previously unmeasured synthetic cohorts, seeds 1911–1914. Lock the seed-904 models, raw graph and velocity thresholds, maturity lag, near-tie event fixture, eligibility rules and four-hour expiry from the movable-slot study. Use its later clock (morning slot plus two hours, capped at 11:00, then 12:00, 18:00 and 24:00) under both rules; use ordinary score priority with no merchant preference as the control.

The challenger considers only the three highest-ranked eligible alerts at each slot. Among those with at most 60 minutes left, serve the earliest expiry. Break expiry ties by ordinary score rank. If no such candidate exists, serve rank one. Keep the original strict availability boundary and inclusive expiry boundary; never use mature labels in selection.

Report raw cutoff counts and operating-limit failures per cohort, staffed and unused slots, overrides by original score rank and seconds remaining, paired fraud and legitimate reviews gained/lost and all served counts. Compare graph and velocity separately. An observed queue benefit requires more gained than displaced fraud reviews for that scorer. Any raw-limit breach retains the existing release hold. This synthetic comparison provides no deployment authorization.
