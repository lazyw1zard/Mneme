# Bounded explicit-link collector — implementation plan

> Execute directly with TDD and local self-review. No subagents or model-backed reviews for this isolated slice. This overrides the generic delegation template.

**Goal:** Inspect a connected local set of explicitly retained links without mistaking unfinished inspection for lack of material, and resume the same inspection after serialization.

**Architecture:** A pure collector consumes a snapshot-bound paged incident-link source. It stops at a configured local candidate minimum or at a work budget, returning the original directed relation records and a technical continuation. An offline adapter builds an index from an explicitly supplied neutral export; that one-time export/index cost is separate from the per-slice traversal bound.

**Tech stack:** Python standard library, existing MnionConnection and exact-route validation, pytest in a separate disposable test environment.

## Consumer passage

I enter with a seed and already retained grounds, not a demand to invent a memory. I can distinguish a local candidate, a completed small inspection with insufficient links, and work that remains uninspected. I can continue the latter without a new edge or repeating every earlier page. A technical cursor is not a new semantic memory object or an authorial coverage anchor.

## Scope and engineering choices

- Add `src/mnion/branch_collection.py`; do not change core/MCP/host hooks or the deployed runtime.
- Reuse the native authored connection shape. Do not generate similarity links, shortcuts, engrams, descriptions or persistent branch IDs. Automatic candidate grounds need a later adapter retaining their status; this slice must not silently promote them to authored relations.
- Default local candidate minimum is 10 distinct explicit links. The caller may configure it; no special first-branch exemption or automatic increase. Distinct receipt IDs for the same literal endpoints/kind/summary do not inflate the minimum.
- Deterministic breadth-first local collection, source pages in connection-ID order. Count every inspected incident entry, including repeats, against the work budget; empty pages cost one unit. No source-wide enumeration inside a slice.
- A ready local candidate is NOT a complete connected component and does not force branch creation. Retain the remaining frontier and label it uninspected. A repeat at the same completed local goal does not traverse further.
- Technical continuation binds the literal seed, goal and immutable source revision. Include an integrity checksum for accidental corruption, not authentication. Fail closed on incompatible revisions/arguments. Do not advance authorial coverage.
- Bound the isolated cursor by a local goal ceiling (256 links) and each work slice by 4096 inspection units; defaults 10 and 32. These are execution limits, not semantic maturity or production configuration changes. Complexity is bounded by the local goal plus the slice budget, independent of total graph size after indexing.
- CLI input, seed and output paths must be explicit. No network, model, daemon, live-store discovery, environment-derived memory paths or default corpus. Publish a new checkpoint file without replacing an earlier one.

## Task 1 — accepted description opportunity (docs)

Update `docs/drafts/branch-head-and-brightness.md` and link it from the broad plan. A missing first description may be offered in the existing agent pass after branch creation/growth caused by that pass, or after deliberate original-body expansion. No automatic authoring/model launch; defer remains valid. Existing revision-v1 is unchanged.

## Task 2 — initial RED

Create `tests/test_branch_collection.py` with neutral exact routes and retained connection fixtures. Start with executable assertions for a chain, below-minimum completion, budget exhaustion and serialized resume. Run the new tests and record the real missing-feature failure before writing production code.

## Task 3 — GREEN and adversarial additions

Implement the minimum paged source/collector/checkpoint API. Add failing cases before each further behavior: forks and direction preservation, duplicate receipts, high-degree bounds, no whole-source scan, unchanged input, deterministic retries, cursor corruption/source changes, wrong pages, empty isolated seeds, stable input reordering and configured minimum. Never substitute budget exhaustion with an insufficient result.

## Task 4 — actual offline use

Provide a neutral export under `docs/experiments/explicit-link-collector/`. Exercise multiple small-budget CLI calls using newly written checkpoint files; compare the final local candidate with one sufficiently budgeted run. Verify no file outside explicit scratch outputs changes and the CLI refuses output replacement. Do not confuse this adapter's full explicit-input indexing cost with a production paged database adapter.

## Task 5 — regression, review and preservation

Run focused and full existing suites using an isolated project interpreter. Review bounds, failure behavior, literal route preservation, absence of hidden live/network/model paths, and neutral publication scope. Document actual results and remaining boundaries, comment the existing Agentboard card without closing the larger MemoryBranch task, then commit/push this verified slice and read back the exact remote branch.

## Explicitly not completed by this slice

Production branch registry/reuse, durable branch-event/projection recovery, head/description persistence, authorial coverage, branch-growth adaptation across changed snapshots, and automatic check-due/build lifecycle remain later slices. The accumulation measure and automatic-build threshold are not selected here and are not the 10-link branch-creation minimum. None of these omissions blocks testing the pure collector.
