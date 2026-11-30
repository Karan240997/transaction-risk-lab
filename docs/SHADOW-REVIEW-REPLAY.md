# Shadow review capacity: deadline replay

## Operational problem

A frozen score cutoff controls a statistical error budget, not how many cases
analysts see during a burst. A hard arrival-order cap protects staffing but can
use all slots before important reviews surface. A daily top-three query is a
useful counterfactual, but it cannot serve decisions and may credit a case that
expired hours ago. This deterministic harness is a shadow decision tool; it
neither changes the measured release gates nor enqueues real reviews.

## Decision contract

The workload spans one synthetic day, minutes 0 through 1439, with no rollover.
A timed dispatcher reserves one opportunity per scheduled minute 4, 6, and 8.
It chooses the highest eligible score, breaking ties by stable source sequence,
subject to three total slots. An attempt is eligible only when it arrived, its
score is visible, and its inclusive deadline has not passed. Exact redelivery
does not consume another slot; conflicting input under the same ID is rejected.
The chronological comparator instead consumes available slots as qualifying
scores become visible. The score floor (60 of 100) is a fixture parameter, not
a probability or the production model threshold. Labels do not feed dispatch.
The evaluator joins a separate, already-matured label view and reports unknown
labels separately instead of treating them as negative.

## Recorded local result

| Policy | Selected | Mature positive | Mature negative | Capacity |
| --- | --- | ---: | ---: | --- |
| Immediate threshold only | H, A, B, C, D, E, F | 4 | 3 | 7 of 3, exceeds budget |
| Chronological hard cap | H, A, B | 1 | 2 | 3 of 3 |
| Online timed dispatch | D, E, F | 3 | 0 | 3 of 3 |
| Hindsight rank, not deployable | H, D, E | 3 | 0 | 3 of 3 |

At minute 4, H's score of 99 is no longer actionable (deadline 2). D
qualifies exactly at minute 4 and takes the slot. Delay D's visibility to
minute 5 and minute 4 records `score_not_visible`; the dispatcher selects C
instead and D is expired by minute 6. This revised path selects C, E, F.
An exact D redelivery leaves the selected IDs, reasons and capacity unchanged.
The replay emits a per-tick eligibility reason, selected IDs and remaining
capacity. It omits not-yet-arrived attempts from the online trace.

## Reviewer checks and limits

Run `python review_replay.py` from the root and inspect
`results.delayed_score.timed.trace` against `results.on_time.timed.trace`.
Five executable tests cover all four policy outcomes, the inclusive deadline,
late visibility, duplicate contracts, ties, capacity, valid day bounds and
unavailable labels. Neither equality of aggregate counts nor deterministic
in-memory replay proves durable exactly-once review. A multi-day candidate
would need timezone and carryover policies, a measured deadline distribution,
an atomic decision-and-slot invariant, and replay of the same tick after
crash. Fixed slots can go unused or allow urgent cases to expire, as H shows.
Evaluate those trade-offs on a separately frozen, matured workload before
changing staffing policy; the eight examples establish semantics only.
