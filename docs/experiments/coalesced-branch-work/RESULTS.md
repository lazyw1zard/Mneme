# Verification — coalesced work, 2026-12-27

Scope: isolated `experiment/automatic-entry-candidates`, base `84cc1d0`; no live host/store/config change, no extra model or subagent.

## Tests actually run

- Initial24RED: incremental source and coalescing implementation missing. Then24GREEN plus the previous39collector cases.
- Sink14RED: absent directory sink/bound constant; then all corresponding cases GREEN.
- Real-process probe: positive case RED for the missing executable, then all3process cases GREEN. The two rejection cases initially passed only because the executable was missing; they were rerun with the functioning probe and verified the intended rejection behavior.
- Additional20boundary cases exercised already implemented invariants without adding new behavior: strict counts, invalid scopes/capacity, exact covered-only removal, cancellation/fairness, high-degree lookup bounds and evidence aliases.
- **61 new cases** in the work/probe files. Full suite: **680 passed, 1 pre-existing optional native-Hermes skip**, 681total, no failures/errors. The skipped case requires explicitly selected native host paths; no live/model validation was enabled to remove that skip.

## Real process/file evidence

The neutral probe was executed in separate CPython3.11.15 and3.14.9 processes, with explicit scratch output and isolated default-state/config paths.

- Ten accepted relation signals queued before servicing: one pending scope, **one output packet in one work step**.
- The same ten relations serviced individually: **ten packets / ten steps**. Both cases covered the exact same input ground IDs, once each. This demonstrates coalescing mechanics, not semantic equivalence of independently formed memory branches.
- Initial small-budget work plus a late internal relation:13steps, each at most3incident units, two packets; the late relation survived and appeared as an actual retained edge in its candidate.
- An actual file was published/verified, then acknowledgement was deliberately interrupted. Retry kept **one file with identical bytes/inode** and performed zero further graph inspection.
- Each process produced14candidate files across the cases. All14file names and SHA-256 values matched across Python versions.
- The explicit default-state canary remained unchanged. This was not a live corpus test and did not invoke a model.

## Index-component profile (same run, neutral chains)

Five updates after each initial graph; medians in milliseconds:

- Base1,000links: reconstructing the old full in-memory index66.591566ms; appending the same single-node/single-relation delta0.096026ms.
- Base10,000links: full index690.640551ms; incremental delta0.107866ms.

The final exact incident records agreed between the rebuilt and incrementally updated sources. These timings **exclude canonical relation persistence, queue servicing, result fsync, host/read latency, concurrent load and production p95**. They demonstrate the removed full-reindex component, not a submillisecond end-to-end memory SLA. Do not copy these numbers as a hardware-independent performance guarantee.

## Reviewed boundaries

Literal routes/records, whole-batch prevalidation before projection mutation, bounded queue/backpressure, no full graph scan/hash on intake/read, pinned old snapshot plus retained late changes, no repeated old ready-prefix hiding a new edge, no removal beyond actual delivered coverage, deterministic in-process retry and explicit no-follow/alias-safe file readback.

Known limits: one owning process/thread, caller-known scope routing, non-durable queue/cursors, append-only updates, and trusted local sink protocol. No production queue crash recovery, branch registry/reuse, durable branch-event/projection ordering, stored head/description, source discovery or native automatic ingress is claimed. Checksums/identity do not authenticate arbitrary caller-created data.
