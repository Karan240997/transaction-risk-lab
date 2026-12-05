# Experiment 004: spending unused review slots before a deadline

Freeze before running seed 907. Use the experiment 003 seed-904 training recipe, threshold, ordinary-delivery timing, 35-day evaluation window (absolute days 665–699), maturity cutoff day 735, and alternating three/four daily staffing slots. Seed 907 contains disjoint synthetic IDs. Do not retune the model or any policy on this cohort.

Compare score priority with earliest-deadline priority, crossed with two staffing rules. A fixed slot can dispatch at its scheduled tick only. A banked slot can be spent at the tick or a later case visibility event that day; unspent tokens lapse at midnight. Accrue a slot before considering cases at its timestamp. A ticket is eligible only after visibility and through its inclusive deadline. Earliest deadline breaks ties by descending score, visibility, then ID. Score priority follows the existing ordering. Drain all spendable tokens at each event.

Report mature positives, false alarms, unknown outcomes, total reviews, daily unused slots and capacity violations. Use the original scheduler as a reference for the fixed score variant. Include the first differing case in each comparison. Policies receive no labels. Results support a shadow staffing decision only. Keep the model on hold.
