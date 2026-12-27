# Addressable memory branch — functional MVP plan

> I author implementation and review; no subagents/models/live activation.

**Goal:** native relations -> durable work -> retained grounds -> stable reusable branch -> persisted authorial description + uncovered continuation -> bounded read/disclosure -> same state after restart.

**Architecture:** one owned append-only semantic event journal and immutable selected relation-ground records; an internal reconstructable SQLite projection provides indexed membership, incremental counts/navigation costs, recent3/junction3 and paged growth. It is not a new semantic body or service. Existing native originals remain outside the branch store. The existing durable work queue acknowledges only after event and projection verification.

**Stack:** stdlib/POSIX/SQLite + current native-source/work pipeline. No worker, brightness, reinforcement, model-authored description or whole-dialogue ingestion.

## My pass

I need to return to a named history, see what its last authored entrance covers and what still changed, then open chosen originals without reconstructing the graph in conversation. A branch without a description must already be addressable. New internal corrections must remain visible after restart even when no new member arrived. That is the stopping version; its usefulness for me/our communication is a later selected reversible pilot, not established by neutral tests.

## Decisions translated to an engineering contract

- Add `[memory_branch] minimum_links=10` to the existing config loader, strict integer1..256, no bool/string coercion; default remains10. Use this same parsed setting in branch creation and work setup. No live config edit.
- `BranchStore` owns a NEW explicit root; known source/config/work directories can be supplied as protected. No default corpus/path. Unknown files/symlinks/hardlinks are preserved/refused.
- An accepted collector packet must have its exact key, bounded connected grounds and genuine source-snapshot records. Retain each native relation once under its ID before recording the accepted branch event. Event references remain replayable; no original mnion body is copied/rewritten.
- Normal deterministic bounded routing reuses existing memberships: shared internal grounds enter the common branches; one-sided links expand existing branches as candidates; disjoint existing branches retain cross-relations without merging/copying histories. Unassigned connected local sets create a stable branch only at the configured minimum. A deliberately separate history may be requested with an explicit reason; identical grounds still cannot create a duplicate. Shared items remain usable in several branches.
- Source-key retry returns the prior exact result, not a second event. Ground -> whole event -> SQLite transaction/readback -> processing acknowledgement. Projection failure leaves an explicit recovery boundary, never success.
- Semantic structure revisions, processed delivery keys and description coverage are different. Description accepts explicit text + an existing structure revision; later arrivals remain uncovered. No reads, preview/replay/retries advance authorial coverage. Description v1 cue: on deliberate access,2new exact recent IDs vs last accepted description's recent group; relation-only blindspot remains documented.
- Projection updates exact counts/costs on writes. Head selects recent3 + highest within-branch degree3 (dedup roles); no whole-branch traversal to decide fit. Full compact map only from conservative stored cost + final serialization guard; otherwise bounded head/pages. Shared hint updates affect all indexed memberships within a bounded fanout or refuse before writes. Original bodies are opened only through a supplied selected native read-only resolver.
- Navigation hints are retained projection snapshots, not a claim that external annotation edits automatically propagate; expose/invalidate a mismatched caller source epoch rather than silently rebuild. Automatic host hint/scope propagation remains outside sandbox MVP.
- Bounded explicit event replay; missing projection may be created only on explicit recovery in the owned root, unknown/corrupt existing projection is never overwritten. Ordinary reads fail unavailable/stale rather than repair. Writer lock nonblocking; read uses bounded read-only SQLite access.

## Verified stopping point

The isolated MVP is exercised:50new tests, full805PASS/1existing host skip under3.11.15 and3.14.9;8owned process kills at4boundaries with cross-version recovery, identical same-source logical head/grounds, retry0events and late internal correction remaining uncovered. [Executable proof and API](../experiments/addressable-branch-mvp/README.md), [actual results](../experiments/addressable-branch-mvp/RESULTS.md). No live activation/personal pilot occurred. The planned head tests are in test_branches.py and test_branch_store_boundaries.py, not a separate test_branch_head.py.

## Steps and files

1. RED config + `tests/test_branches.py`: new branch/minimum, native ground preservation, reuse/internal/one-sided/cross/shared membership, exact retry, no graph read effects. Implement `src/mnion/branches.py` and config shape minimally.
2. RED `tests/test_branch_head.py`: counts/fit/recent/junction overlap, old description basis + late arrival, link-only uncovered growth, first-description opportunity, revision v1, paged changes, original full disclosure and unchanged coverage. Add projection APIs; no body synthesis.
3. RED boundary/recovery cases: file alias/no effects, invalid IDs/packet/description basis, source mismatch, event after publish before projection, ignored insertion transaction rollback, restart/rebuild of missing projection and exact head.
4. Exercise native core writers + work queue + branch sink. NEW-process proof and actual owned child stop at event/projection/ack boundaries; persist description before late correction, recover exact head/routes/grounds. CLI read in a fresh process, cross3.11/3.14 and full regression.
5. Self spec/security/resource review; actual README/RESULTS/overview, existing Agentboard parent, verified public/private save and compact current-thread notes. Live personal pilot remains separate with selected meaningful scope and reversible activation.

No new semantic decisions are presumed beyond the agreed branch/head contract. Numeric operation limits, SQLite layout and API names are implementation choices; ambiguous fanout/oversize must remain explicit rather than consume or discard originals.
