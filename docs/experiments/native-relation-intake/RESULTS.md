# Actual results — 2026-12-27

**Scope:** real core writers in a neutral isolated store -> bounded two-source
intake -> existing shared queue -> candidate delivery/restart. No personal corpus,
model/subagent, live host/MCP change or branch registry/head activation.

## Verification

- 15 native feature cases first failed because the two-source API was absent;
  then passed with the implemented source reader/delegation.
- Boundary review reproduced a real null-origin replay defect: metadata `origin=null`
  could invoke automatic source selection rather than fail. RED observed, strict
  literal origin validation repaired it; source/unknown bytes remain preserved.
- Boundary coverage also exercises aliases/protected namespace, malformed review
  or inline source, byte limits, no-item/multi-mnion review, no whole-corpus loader,
  and a genuinely committed connection whose later native projection failed.
- Three executable-proof cases initially failed because the probe was missing;
  after implementation all four process/no-overwrite cases passed.
- **35 new cases; complete isolated regression:755 passed,1 skipped in72.95s.**
  Existing skip:`test_native_connected_ingress`, native Hermes source/interpreter
  paths not supplied. It was not silently enabled or claimed as host validation.

## Actual mixed-source process proof

Six actual owned SIGKILL cases: the three boundaries below in both directions,
**native writer3.11.15 -> recovery3.14.9** and **writer3.14.9 -> recovery3.11.15**.
Recovery versions were read from the new child results, not inferred from defaults.

Each case used 10 actual original relations:5 standalone and5 inline. All original
IDs, exact fields and Unicode text survived in one shared ready candidate; zero
pending links remained. Source bytes and the complete isolated default-state
file closure were unchanged by intake/recovery.

- **Source commit before signal:** new process recovered both previously unaccepted
  tails;18 graph-inspection units, one candidate.
- **Persisted pending cursor:**3 units before crash +15 after =18 uninterrupted
  units, not a restart from the beginning.
- **Verified output before acknowledgement:**18 before crash, **0 new graph units**
  on retry; exact bytes/inode/mtime preserved and no duplicate candidate.

Every recovered candidate matched its same-source, same-budget uninterrupted
baseline byte-for-byte, including cross-version recovery. Independent runs have
random native IDs/timestamps; equality between unrelated runs was not claimed.
An additional reopen verified original records, zero pending work and no new idle
receipts. Each paused process actually returned -9/SIGKILL and was reaped.

## Legacy and review boundaries

Six real pre-change format1 fixture stores from the prior recovery proof were
opened/replayed with the refactored reader. They reached their acknowledged state
and every fixture file byte remained unchanged; this was not only a new-root test.
The existing recovery regressions, including descriptor/FIFO race rejection,
missing/corrupt work evidence, exact pending/cached output and resource limits,
remain in the full passing suite.

No new dependencies or canonical writer changes. The bridge does not add a graph
walk/full loader/SQLite repair to intake or ordinary reads; it does not measure a
production startup SLA, native writer latency or hardware crash durability.
Append-only source semantics, known scopes and explicit service remain caller
obligations. Registry/reuse, semantic branch increments/projection, stored
head/description/coverage and the later personal-memory pilot are not declared
complete by these mechanics.
