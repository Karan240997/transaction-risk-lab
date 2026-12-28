# Independent replication of merchant abstention

Lock synthetic seeds 1891–1894 before scoring. Use the prior study's 500-day event-time offset, isolated entity namespaces, 52/48 burst and identity swap, three visible whole days of history, ten-arrival minimum, four daily service slots and four-hour expiration. Reuse seed 904 for fitting and the two existing raw score cutoffs. Compare immediate versus abstention on identical holdout requests and mature labels.

For each scorer and cohort, partition reviewed fraud IDs into both arms, gained only under abstention and lost only under abstention. Publish sorted synthetic gained and lost IDs, counts in both, reviewed fraud and legitimate attempts, missed mature fraud and unused slots. Reconcile gains minus losses to the difference in reviewed fraud. Report raw alerts and false alarms independently of routing.

Describe the prior positive graph direction as repeated on these seeds only if aggregate gains exceed losses. A tie or negative difference does not repeat it. Report each seed even if the aggregate direction is positive. Use descriptive counts without pooling the new sample with the earlier study. If any raw operating limit fails, retain the hold.
