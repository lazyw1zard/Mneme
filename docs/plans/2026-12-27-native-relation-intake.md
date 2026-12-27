# Native relation intake — bounded implementation plan

> I implement and review this slice myself; no subagents/models/live activation.

**Verified result:** [README](../experiments/native-relation-intake/README.md) / [RESULTS](../experiments/native-relation-intake/RESULTS.md).35new cases/full755PASS+1existing skip; six actual owned SIGKILL/cross-version cases. No live activation.

**Goal:** take already-written relations from the real standalone connection ledger and micro-consolidation review receipts into the same durable incremental work queue, without copying a second canonical corpus or rebuilding during reads/writes.

**Architecture:** optional explicit `review_path` extends `DurableBranchWork` with a pinned two-source manifest and origin-bound range receipts. A small retained-source reader owns file identity, offsets, framing, bounded decoding and range witnesses. The existing graph, coalescing, pending cursor, prepared packet and ack lifecycle stay shared. Legacy single-source roots remain supported and retain their original manifest/payload shape.

**Stack:** Python/stdlb/POSIX and existing core writers; no new dependencies, semantic memory tiers, worker, model or MCP/config change.

## My pass and useful stopping point

I save an interpretation through existing Mneme writers. I should not have to remember another manual queue signal: bounded intake can find either retained tail, preserve its actual relation IDs/grounds and make the known scope eligible. Returning after a crash must not invent a relation or repeat already acknowledged work. I need this path to be inspectable and recoverable before trying it on my memory and our conversation.

The stopping point of this slice is a reproducible sandbox path: real core writes from both sources -> explicit bounded intake -> shared candidate output -> actual process interruption/recovery with exact original fields and no duplicates. This is not yet a pilot of my personal memory or a claim that registry/head/branch presentation are implemented. Denis's later pilot direction is accepted; no personal history is silently selected as test material.

## Before a later personal pilot

A good stopping version must also have stable branch identity/reuse, retained
relation grounds, recoverable semantic increments/head and bounded branch disclosure.
Technical receipts alone do not satisfy that point. The pilot should be a selected
meaningful scope with reversible activation, unchanged originals and a clear way
to inspect what I actually recalled. Brightness/reinforcement/Dream/new workers
are not mandatory prerequisites and must not inflate this MVP. No personal corpus
is selected or activated by this plan.

## Contract

- `DurableBranchWork.create/open(root, source_path=..., review_path=..., scopes=[...])`; scopes stay explicit known routes, not automatic branch membership/selection.
- Both canonical source files are explicit existing standalone regular files. Callers create empty files in the sandbox before the first write. Missing-source lifecycle/native scheduling is not silently implemented here.
- New two-source roots use manifest format2 with pinned `source` and `review_source`; existing format1 roots remain readable. Each native ingest receipt names `origin=connections|reviews`, a bounded source byte range and its digest; offsets/witnesses reconstruct independently.
- No normalized duplicate corpus: canonical source ranges remain evidence. Review bodies are parsed only within a bounded physical JSONL record; only retained `connections` feed the graph. Legacy/zero-connection/no-item reviews advance technical intake but do not manufacture nodes/edges/work.
- Preserve literal IDs, direction, wording and recording metadata. A relation in a review must identify a real source item from that receipt; unknown/malformed inline fields fail before publishing progress. Blank physical lines accepted by native sources do not become semantic records. Physical LF only; Unicode separators remain text.
- `reconcile` accepts an optional exact origin; otherwise bounded round-robin picks one source per call. Explicit intake/replay only, never on `status`, `snapshot`, native append or ordinary agent ingress. Document per-call payload budgets separately from fixed metadata/witness validation overhead.
- Keep source ranges, review-line bytes, extracted relation count and source count bounded. Default scope routing is unchanged; not a new scan to discover all graph components. No all-receipt loader or SQLite repair inside the bridge.
- Source/protected namespace overlap and cross-source aliases must reject before mkdir/writes. Open descriptors are pinned/nonblocking; corrupt/missing/truncated/replaced source evidence is preserved, not repaired/deleted. Reads do not await writer locks.
- Existing native writers can rebuild their own projection; that is pre-existing work, NOT a latency guarantee of this new bridge. The bridge adds no graph walk to those write paths.
- `apply_micro_consolidation_review` currently closes its file but does not fsync. Tests explicitly fsync owned fixture sources before claiming an fsync/crash boundary. Do not silently advertise a stronger production writer durability guarantee or change live writers in this slice.

## TDD steps

1. Write failing native mixed-source tests before touching core: both-source union, independent cursors, legacy compatibility, physical LF/Unicode, empty/partial review, fairness/explicit origin, idle/no-hot-build and restart/cached output.
2. Add the retained-source reader and minimally delegate the durable core's source-specific operations; keep existing queue/delivery implementation. Run existing recovery regressions after each change.
3. Write boundary RED cases for alias/protected destination, unrecognized review/inline source, malformed origin/counts, corruption after intake and bounded lines/records. Fix only reproduced gaps.
4. Exercise true `apply_micro_consolidation_review` and `append_connection` in a wholly isolated store with neutral authored fixture input, not a mock host or invented API response.
5. Add a runnable neutral process proof: actual native writes; fsync fixture sources; persisted pending work/prepared delivery; kill only an owned waiting child; NEW-process replay; exact bytes/IDs and unchanged source/canary. Repeat3.11/3.14 and full regression.
6. Self spec/security/resource review; README/actual RESULTS/overview, Agentboard existing parent, verified commit/push/readback, procedural lesson/state. No live switch, no changed next queue.

Numbers and binary receipt details are engineering choices; registry/reuse, semantic branch events/projection and persisted description/head/coverage remain separate agreed stages.
