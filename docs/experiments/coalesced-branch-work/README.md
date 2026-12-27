# Coalesced local branch work — isolated slice

This extends the pure collector with an append-only **in-process projection** and explicit work pump. It is not a deployed worker, canonical memory writer, branch registry, durable queue or head implementation. Inputs and output directories are explicit; no model, default corpus, network or live-store discovery is used.

## Consumer contract

An already retained, distinct ground makes work eligible immediately. Repeated records or receipt aliases do not create new eligibility. Waiting signals for the same caller-known scope merge into one job rather than spawning work per transport call. No timer or mandatory batch-fill count delays an isolated change.

One `step` takes one scope with a caller work budget. Unfinished scope goes to the tail so other scopes can progress. New arrivals remain queued while an older snapshot/cursor finishes. An actual unhandled relation anchors the local candidate: an old already-sufficient prefix cannot hide a new internal chord. Only pending changes present in a verified delivered packet are removed.

`ready` is still a local candidate, not full component inspection or a branch creation command. `insufficient` closes only that completed small local inspection; mnions and retained edges remain available. Neither result advances authorial coverage or a production branch-event checkpoint.

## API

```python
from mnion.branch_work import CoalescingCollector, DirectoryCandidateSink

work = CoalescingCollector(minimum_links=10)
# exact_routes / retained_connections come from an already successful write.
# scope_route is an already known literal item route, not a component lookup.
work.accept([scope_route], item_routes=exact_routes,
            connections=retained_connections)

# Reading does not invoke work.step or wait for the queue.
snapshot = work.index.snapshot()

# explicit_output is an existing caller-owned private directory.
sink = DirectoryCandidateSink(explicit_output)
outcome = work.step(sink, budget=32)
```

Call `accept` to feed a committed delta into this projection **once**, addressing all intended known scopes in that batch. Low-level `index.apply_batch` is bootstrap/projection-only and does not send signals; do not pre-apply a delta there and expect a later duplicate `accept` to create work. Automatic scope discovery and native mutation-hook integration remain later work.

The queue is bounded (default1024scopes/16384pending scope-ground entries); accept validates the complete bounded input and capacity before changing its projection. Backpressure does not undo a caller's prior canonical commit: that caller must retain/retry its unprocessed delta rather than advance its own successful-processing marker.

## Index and version bounds

`IncrementalLinkIndex` validates and appends only the supplied delta, preserving original connection identities, direction, grounds and provenance. Snapshot construction and exact lookup are constant-time; incident pages cost O(log incident-degree + page size). The version boundary uses append positions, not a whole-graph hash or component scan. No old incidence position is reordered by an append.

A snapshot pins an earlier cutoff, so a pending cursor remains valid while the index grows. The normal index identity is newly generated. The explicit `identity` argument exists for reproducible fixtures/known reconstruction: it must never be reused for incompatible content as if a version string authenticated that content. Integrity checks are not authorization.

The work counter charges graph incidences, as in the original collector. Initial exact changed-anchor lookup is constant-time control overhead; restoring/validating/serializing a local candidate remains bounded by its configured goal. These are not end-to-end wall-time or live read-latency guarantees.

## Delivery and retry

The POSIX directory sink reuses complete exclusive checkpoint publication, verifies the literal payload-derived key, reads back the exact bounded file without following leaf symlinks, and acknowledges only a matching standalone regular file. Exact retry keeps its bytes/inode; conflicting/ambiguous/oversized files, aliases and a replaced output root fail without overwriting existing evidence.

The pump caches the exact output/key before delivery. A failure after a file was accepted but before acknowledgement retries that packet, without redoing graph work. This is a local candidate-delivery seam, **not** canonical branch-event persistence, cross-process queue recovery, recipient-bound export authorization or a semantic maturity verdict. Use one owning thread; reentrant intake is supported, concurrent/nested steps are not.

## Run the real neutral proof

Use a project interpreter with dependencies and a new path below an explicit scratch parent:

```sh
export PYTHONPATH="$PWD/src"
python -B docs/experiments/coalesced-branch-work/probe.py \
  --output-dir "$OUT" --profile
```

The probe refuses an existing output directory. It compares ten queued signals with immediate servicing of those same ten relations, checks late arrivals during a small-budget pass, and interrupts acknowledgement after actual file publication. `--profile` additionally compares the old full in-memory reindex with incremental index updates on neutral chains; it does not benchmark canonical writes, host latency or a production scheduler.

See [actual results](RESULTS.md), [implementation plan](../../plans/2026-12-27-coalesced-branch-work.md), and the [accepted hybrid refinement/history](../../plans/2026-12-26-branch-build-due.md).
