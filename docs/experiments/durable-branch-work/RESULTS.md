# Actual verification — 2026-12-27

Scope: neutral offline local work recovery, not production MemoryBranch deployment.
No models/subagents or live activation were used.

## Tests

- Initial core 12 RED and boundaries 19 RED: missing recovery implementation.
- Manual review reproduced four additional RED failures: Python bool/int metadata
  equality, changed accepted range plus append, source replacement between path
  check and open, and internally consistent output metadata claiming false full
  inspection. Each received a regression and a minimal fix.
- Real process tests initially had three missing-proof RED failures; after the
  executable was implemented all four process/no-overwrite cases passed. A final
  regular-file-to-FIFO open-race probe reproduced an actual 3-second hang (RED);
  nonblocking descriptor open fixed it before receipt publication (GREEN).
- 40 new cases; complete isolated regression: **720 passed, 1 skipped in 61.91s**.
  The existing skip is `test_native_connected_ingress`: native Hermes source and
  interpreter paths must be supplied for that optional integration. They were not
  silently enabled. Earlier pre-FIFO-regression full runs passed 719/1.
- No new third-party dependencies, SQLite stores, services or model transports.

## Real process evidence, independently repeated under both interpreters

Parent/worker Python **3.11.15** and **3.14.9** each completed all three cases.
Every owned paused child actually terminated with return code **-9 / SIGKILL**;
recovery ran in a new child, followed by another independent reopen after ack.

- **Source commit before signal:** one original relation recovered, one exact
  `insufficient` candidate delivered; graph work 0 before crash +2 after recovery.
- **Persisted pending cursor:** 10 original relations retained; graph work 3 before
  crash +16 after recovery =19 uninterrupted inspection units, not restart-from-zero.
- **Verified output before acknowledgement:** 10 relations /19 graph units before
  crash; retry used **0 new graph units**, preserved the accepted file's exact
  bytes/inode/mtime, then saved acknowledgement without a duplicate candidate.

All six paired candidate files (three resumed outputs + three uninterrupted
baselines per interpreter) matched byte-for-byte across Python versions. Every
case ended with zero pending links; exact native fields/Unicode separators,
source bytes, isolated default-state canary and idle receipt counts were checked.
Candidate `ready` still does not promise complete component inspection.

## Safety/resource review

- Source gap, stable old snapshot + late arrivals, repeated IDs/aliases, partial
  physical tail, Unicode LF framing and exact cached-output retry are exercised.
- Source replacement/truncation/range change, committed missing/corrupt records,
  head publication gaps, unpublished temporary files and invalid counts/budgets
  fail without silently repairing or deleting unknown bytes.
- Source/protected namespace overlap, root symlink, file aliases and competing
  process writers are covered. An opened source descriptor is identity-checked.
- Hot reads do not replay/reconcile/build or acquire the writer lock. Ingest stores
  only a bounded range reference; progress one bounded job, not a whole-graph dump.
- Replay remains explicitly incremental history reconstruction; fixed metadata /
  previous-range validation overhead is distinct from reported payload budgets.
- Scope routing and append-only commits are explicit caller obligations. This is
  not source authentication, arbitrary hostile-prefix mutation detection on every
  call, live latency measurement or a hardware crash-consistency certificate.
- Source/docs/public fixtures are neutral. Runtime config, actual memories,
  credentials, other profiles and personal process traces are excluded.

Still separate: native post-write/scope routing, automatic host servicing,
registry/reuse, branch events/projection and persisted description/head/coverage.
The technical work receipt must not be presented as one of those semantic steps.
