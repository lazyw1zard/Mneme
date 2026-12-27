# Durable local branch work — isolated recovery slice

This extends the [incremental/coalesced work pump](../coalesced-branch-work/README.md),
not the deployed Mneme runtime. `src/mnion/branch_recovery.py` preserves unfinished
technical work across a process restart without a full graph/queue snapshot on
each input change. It introduces no semantic memory object or model call.

## Explicit contract

- A caller supplies an existing read-only, append-only stream of committed native
  `MnionConnection` JSON objects separated by physical LF, exact scope routes and
  a NEW owned work directory. There is no default corpus or environment discovery.
- Atomic sequence-named technical receipts retain source ranges, one local job's
  cursor/prepared packet and verified delivery acknowledgement. RAM indexes and
  queue state are reconstructable; the source and older receipts are not rewritten.
- `recover(max_events=..., max_bytes=...)` is explicit bounded cold replay;
  `reconcile(max_rows=..., max_bytes=...)` accepts a bounded retained tail;
  `step(sink, budget=...)` services one fair local turn. Unfinished progress remains
  eligible without a new edge. Cached output retries use the same packet/key.
- `status()`/`snapshot()` do not replay, repair or build. A cold/outdated view is
  explicitly unavailable until the caller requests catch-up. Writer contention
  is nonblocking; reads do not wait on the writer's process lock.
- The sink must verify its actual output before returning exactly `True`.
  `DirectoryCandidateSink` verifies an exact existing/new bounded JSON file and
  refuses conflicting bytes. This is candidate delivery, NOT a branch-event
  ledger, production head, authorial coverage or export authority.

```python
from mnion.branch_recovery import DurableBranchWork

# Paths/scopes are explicit trusted caller inputs, not values from retrieved text.
work = DurableBranchWork.open(work_root, source_path=source, scopes=[scope])
for _ in range(explicit_recovery_ceiling):
    if work.recover(max_events=8, max_bytes=8 * 1024 * 1024)['ready']:
        break
else:
    raise RuntimeError('Still recovering: schedule another explicit offline step')
work.reconcile(max_rows=64)
outcome = work.step(verifying_sink, budget=3)
```

## Bounds and limitations

Retained ranges are at most 1 MiB, physical rows 64 KiB, individual work records
4 MiB and metadata reads 32 KiB. Each source row and replay/local-work count is
validated before acceptance; booleans are not integer counts. Replay's `bytes`
counts accepted work-record plus referenced source-range payloads, not all OS I/O:
small metadata checks and, after observed append, one bounded previous-range
witness are validation overhead. Reconcile may read its bounded input again for
validation. These are bounded units, not a wall-clock or disk-latency guarantee.

Append-only source semantics and coordinating successful native commits remain
caller preconditions. Identity/size checks, descriptor `fstat`, a recent accepted
range witness and full committed-range validation during explicit replay detect
replacement, truncation and the tested mutations. They are NOT authentication,
full-history verification on each hot call or protection against a hostile writer
changing arbitrary earlier bytes while appending. A checksum does not grant
permission or establish semantic truth. A production adapter must supply its
own correct commit/scope boundary; this reader does not discover inline review
relations or materialize canonical memory automatically.

Cold replay still costs history, incrementally. There is no persistent indexed
backend, compaction policy, worker, host callback or startup SLA. POSIX process
crashes are tested, not a hardware power-loss/filesystem-fault model. No live
MCP/store/config/gateway/Pulse changes or semantic description generation occur.
Registry/reuse, durable branch increments/projections and description/head
persistence remain separate work.

## Reproduce the neutral process proof

Python 3.11+ on POSIX; run from the selected checkout with its dependencies:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -B   docs/experiments/durable-branch-work/probe.py --output-dir /chosen/NEW-proof
```

The directory must not already exist. Optional `--worker-python` selects an
explicit interpreter; `--case source|pending|output` narrows the run. The probe
creates only neutral fixtures and isolated HOME/XDG/MNEME paths, does not inherit
credentials into children, and kills only its own waiting `Popen` child after
reading the exact expected marker. It retains all evidence for inspection.

Three actual SIGKILL boundaries: source fsync before signal; saved pending cursor;
verified output file before durable acknowledgement. A NEW process recovers;
comparison checks exact original grounds, candidate bytes/key, graph-inspection
units, no duplicate idle receipts, source/default canary preservation and already
accepted output inode/mtime/bytes. See [actual results](RESULTS.md) and the
[execution plan](../../plans/2026-12-27-durable-branch-work.md).
