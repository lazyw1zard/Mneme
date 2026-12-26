# Offline collector verification — 2026-12-26

Scope: isolated `experiment/automatic-entry-candidates` worktree, based on `d082c2c`. No live store, ingress, host hooks or model-backed worker was enabled.

## Real execution

- Initial RED: 33 new cases failed for the missing collector before production implementation.
- Core GREEN: 33 passed. One initial test expectation was corrected to charge a repeated mirror incidence as work, not as another unique ground, in accordance with the declared budget contract.
- Second RED: 6 new cases exposed the absent CLI/checkpoint publisher and two input-boundary failures. After implementation: **39 focused cases passed**.
- Full suite: **619 passed, 1 pre-existing skip**, 0 failures/errors, CPython3.11.15 with pytest8.4.2 and MCP SDK2.1.1 in a separate disposable test environment. The child stdio tests require explicit isolated-worktree `PYTHONPATH`; no live environment was changed.
- The CLI was actually called in **7 separate small-budget processes** on the supplied chain/fork fixture, budget3 each. Distinct grounds progressed through 1, 2, 4, 6, 7, 8, 10. Every slice spent at most3 units.
- The final result was `ready` with10 unique retained grounds, **`has_uninspected=true`**, not a claim that the entire component was read.
- Serialized/resumed result and cursor equalled a sufficiently budgeted single pass. A CPython3.14 CLI run produced the same cursor.
- Existing checkpoint hashes remained unchanged; an attempted replacement was refused. An isolated known item returned completed `insufficient` with zero links and one empty-page work unit.
- A deliberately supplied default-state canary directory remained untouched. CLI outputs were written only to explicit disposable paths. No model/wake or live integration was launched.

## Bound checks in the focused suite

The high-degree source contains10,000 retained links, but a budget3 collection reads exactly3 incident entries after the explicit offline indexing step. Tests also cover chain/fork shape, retained directions, duplicate receipts, deterministic input reordering/replay, no repeated-prefix resume, changed snapshot/request, corruption, malformed pages, unknown/nonliteral routes, write failure, replacement refusal and input immutability.

## Limits of this evidence

This does not establish a deployed MemoryBranch mechanism, production database paging, adaptive feedback, branch registry idempotence, durable branch-event/projection recovery, head persistence or automatic lifecycle behavior. The pure collector's goal/budget are not the unchosen accumulation measure or automatic-build threshold. A matching local result is not proof of semantic usefulness or an engram.
