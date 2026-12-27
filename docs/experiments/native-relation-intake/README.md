# Native relation intake — isolated working slice

This connects the [durable local queue](../durable-branch-work/README.md) to both
existing canonical write formats: standalone `MnionConnection` JSONL and inline
connections in micro-consolidation review receipts. “Native” here means the
actual existing core writers, **not** live Hermes/MCP/host activation.

## What works

`DurableBranchWork` accepts an optional explicit `review_path`. A format2 root
pins both source files; origin-bound byte-range receipts reconstruct independent
intake offsets into one shared incremental graph/queue. There is no normalized
second corpus, body rewrite, new semantic event, model call or automatic discovery.
Old format1 roots and their original receipt shape remain supported.

```python
work = DurableBranchWork.create(
    NEW_owned_work_root, source_path=connection_ledger,
    review_path=review_receipts, scopes=[known_exact_route],
)
# Explicit service steps, never ordinary read/append side effects:
work.reconcile(max_rows=32)  # one bounded origin; default round-robin
work.reconcile(origin='reviews', max_rows=16)  # optional exact origin
work.step(verifying_sink, budget=3)
```

Both files must already exist as explicit standalone regular inputs (empty files
are fine in a new owned sandbox). The caller still supplies known scope routes;
these are not automatic branch-membership decisions or a branch registry. A fresh
process uses `open(..., review_path=...)`, then explicit bounded `recover()` before
intake/service. Adding `review_path` does not silently migrate an old root.

- Only committed physical LF-framed records advance intake. Unicode separators
  inside JSON strings remain original text. A partial tail or a too-small payload
  budget remains pending, not proof of no relations.
- Native blank lines and legacy/zero-link/no-item review receipts advance only
  technical intake. They do not create fake nodes, queue work or memory bodies.
  Existing standalone item retrieval remains independent of branch formation.
- Inline source routes must appear in that receipt's declared item routes; exact
  source/target/direction/wording/recording fields survive. This reader does not
  re-author or certify the semantic truth/materialization of original bodies.
- `ingested_rows` counts physical source rows, `ingested_connections` decoded
  relation records; neither is a claim of distinct new grounds. Existing index
  deduplication and pending coverage govern distinct changes.
- Reads/intake do not traverse the graph, load whole review/connection corpora or
  repair SQLite. Existing native writers can do their own pre-existing projection
  work; this slice does not establish their end-to-end latency.
- Existing pending snapshot/cursor, late-arrival handling and exact packet/key
  retry remain shared across both origins. Technical acknowledgement is not a
  semantic branch event/head or authorial description coverage.

## Bounds and source assumptions

At most two origins are configured. A slice accepts at most the requested row and
payload budget, capped at 1 MiB; standalone physical lines remain 64 KiB, review
lines may reach 1 MiB. Extracted relations and native inline relations are bounded.
Reported payload budgets exclude fixed small metadata and at most one bounded
recent-range witness per changed origin, as in the underlying recovery contract.

Pinned/nonblocking descriptors, distinct source files, exact metadata types,
protected-path separation and source-range checks fail closed without modifying
canonical bytes. Null/unknown origins cannot choose a different source during
replay. A checksum is accidental-integrity evidence, not authentication. Coordinated
append-only input remains a caller precondition; arbitrary hostile historical
mutation is not detected by a full-corpus scan on each hot call.

The review writer currently closes its append without fsync. The neutral crash
probe explicitly fsyncs its own source files before its claimed boundary; it does
not upgrade production durability by implication. Process crashes are exercised,
not hardware power loss. Source-file appearance/rotation, automatic host servicing
and production configuration remain later scoped integration.

## Reproduce

From the selected checkout with dependencies, Python3.11+ / POSIX:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -B docs/experiments/native-relation-intake/probe.py --output-dir /chosen/NEW-proof
```

Optional `--case source|pending|output`; `--recovery-python` selects another explicit
interpreter for the new recovery child. The probe creates neutral native reviews
and standalone connections through real core functions, uses an isolated allowlisted
child environment and kills only its owned waiting child. Default-state directory
closure, canonical bytes, literal original fields, source-matched uninterrupted
candidate bytes, graph work, accepted output inode/mtime and idle receipts are checked.
Different independent native runs generate different UUIDs/timestamps: compare each
recovered output against **its own identical-source baseline**, not unrelated runs.

See [actual results](RESULTS.md) and [implementation plan](../../plans/2026-12-27-native-relation-intake.md).
