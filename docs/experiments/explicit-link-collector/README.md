# Bounded explicit-link collection (offline slice)

This executable slice inspects a connected local set of **already retained authored relations**. It does not create a MemoryBranch, merge existing branches, synthesize shortcuts, summarize originals or modify live memory. The fixture is synthetic and contains no exported personal corpus.

## Outcomes and bounds

- `ready`: the configured local minimum of distinct explicit grounds was reached. It is a candidate for later handling, not mandatory branch creation or a complete connected component. `has_uninspected` remains honest.
- `pending`: the work budget ended with an unfinished frontier. Resume the returned cursor without requiring another edge. This is not evidence that the source has insufficient material.
- `insufficient`: the inspected small reachable set was actually exhausted below the local minimum. Its mnions remain accessible independently of any branch.

Every incident entry costs one work unit, including a link seen again from its other endpoint or a repeated ground. Empty pages cost one. A source must implement cheap revision/item lookup and bounded incident pages; the collector never asks it for all graph links.

The local minimum defaults to 10 and is caller-configurable. Reissued receipts with the same literal `(source, target, kind, summary)` count once; their timestamps or receipt IDs do not create new grounds. Directions, relation types, summaries and exact original routes remain intact. Distinct grounds/types are not replaced with inferred paths.

Engineering limits for this slice: minimum `1..256`, work budget `1..4096`, default budget 32. The bound is O(local minimum + slice budget), including cursor restore/return. These limits are not semantic maturity scores, a first-branch exemption, a production configuration change or the still-open automatic-build threshold.

## API

`mnion.branch_collection.collect_slice(source, seed, budget=32, minimum_links=10, cursor=None)` returns a local candidate and technical progress. The source protocol exposes `revision`, `has_item` and `incident_page`; pages contain native `MnionConnection` records and an exact next offset.

Cursor integrity covers the seed, minimum, snapshot revision, collected original records and frontier. Resume rejects corruption, a changed source or a different request. The checksum detects accidental damage; it is **not authentication** of caller-created checkpoints. No authorial coverage or successful host processing is inferred from this technical cursor.

`IndexedLinkSource` is an explicit offline adapter. It validates and indexes the supplied export once, sorting source identities deterministically. This costs O(V log V + E log E). Each separate CLI invocation repeats that explicit input/index work. **Do not describe the whole offline CLI as an O(budget) live database adapter.** A production paged adapter and changing-snapshot integration are later work.

## Reproduce with explicit files

Use a project interpreter with the declared dependencies. Never modify a managed host interpreter for this probe. Set `PYTHONPATH` explicitly so child processes use the same isolated worktree:

```sh
export PYTHONPATH="$PWD/src"
python -m pytest -o addopts='' -q tests/test_branch_collection.py tests/test_branch_collection_cli.py
```

Choose a new private scratch directory as `OUT` and keep old checkpoints:

```sh
python -m mnion.branch_collection   --input docs/experiments/explicit-link-collector/fixture.json   --seed review_00000000000000000000000000000001:mnion:1   --budget 3 --output "$OUT/step-1.json"

python -m mnion.branch_collection   --input docs/experiments/explicit-link-collector/fixture.json   --seed review_00000000000000000000000000000001:mnion:1   --budget 3 --cursor "$OUT/step-1.json" --output "$OUT/step-2.json"
```

Continue with a new output name until `ready` or `insufficient`; do not loop an already ready local goal to traverse the rest. The POSIX writer publishes complete JSON using a same-directory temporary file, fsync and an exclusive hard link; existing files/symlinks are never replaced. Inputs are explicit format-1 JSON (`item_routes`, `connections`), capped at 16 MiB per file. No network, model, daemon, default corpus or `MNEME_STATE_DIR` discovery is used.

## Not implemented here

Branch registry/reuse, durable branch events and projection recovery, stored head/description and their coverage, source-growth adaptation, automatic check-due/build scheduling, brightness and reinforcement remain outside this slice. Automatic candidate grounds are not silently promoted to authored relations; they need a separate status-preserving adapter.

See [actual results](RESULTS.md), [implementation plan](../../plans/2026-12-26-bounded-explicit-link-collector.md), and the [branch contract](../../drafts/memory-branch.md).
