# Addressable MemoryBranch — isolated functional MVP

A branch has a repeatable exact route, retained relation grounds and semantic
history. Its entrance is the last authorial description **plus uncovered growth**,
not a replacement body for its mnions. It is already usable without a description.

## Exercised passage

```text
native standalone + inline review relations
  -> origin-bound durable work / coalesced local candidate
  -> immutable selected grounds -> whole branch event
  -> verified SQLite projection -> work acknowledgement
  -> description + covered structure revision
  -> bounded head/map/changes -> individually selected original
```

`src/mnion/branches.py` provides `BranchStore` and `service_branches`. Callers supply
NEW owned roots, explicit sources/scopes and the existing parsed config. The
`[memory_branch] minimum_links = 10` default is strict integer 1..256; bools,
numeric strings and unknown fields are rejected. Work and registry must use the
same creation minimum. There is no live config edit or first-branch exemption.

Routing reuses existing branches, admits a one-sided linked candidate, and retains
cross-branch grounds without merging histories or copying their members. A reasoned
separate history can share originals. Exact packet retry returns its accepted result;
no duplicate event or inferred transitive semantic edge is created.

## Compact return

- `get_head(route)`: description, covered revision, uncovered counts and up to
  recent3/junction3 exact members, deduplicated. Ties use insertion position/route.
- `get_map(route, max_bytes=32768)`: stored incremental cost decides fit **before**
  member/edge traversal; otherwise returns the bounded route/head. Final UTF-8
  serialization is checked. No whole-branch aggregate to discover its size.
- `changes(route, after=..., limit=16)`: bounded retained directed grounds with
  structure revision/position and an honest continuation. Maximum page64.
- `disclose(route, item_route, reader=...)`: intact selected semantic body, with
  necessary source metadata; never the unrelated packet receipt/grouped IDs.
  Oversized bodies are explicitly withheld, not truncated. No coverage write.
- `describe(route, text, through_revision=...)`: explicit authored text and one
  actual non-regressing structure basis; late arrivals remain uncovered. Default
  preview/retry/replay never authors or advances that basis.

The deliberate revision cue is the accepted v1: at least2 recent exact IDs absent
from the last description's recent group. Relation-only changes remain visible in
uncovered growth but need not trigger this cue; strengthening it is separate work.
Hints are labelled retained projection snapshots with per-member source versions;
explicit `update_hint` updates all affected memberships and costs. Automatic external
annotation invalidation/host delivery is **not** implemented.

## Explicit CLI

```sh
python -m mnion.branches --root NEWLY_CREATED_BRANCH_ROOT head --branch EXACT_BRANCH_ROUTE
python -m mnion.branches --root NEWLY_CREATED_BRANCH_ROOT map --branch EXACT_BRANCH_ROUTE --max-bytes 32768
python -m mnion.branches --root NEWLY_CREATED_BRANCH_ROOT changes --branch EXACT_BRANCH_ROUTE --limit 16
python -m mnion.branches --root NEWLY_CREATED_BRANCH_ROOT original --branch EXACT_BRANCH_ROUTE --route EXACT_ITEM_ROUTE --item-db EXPLICIT_NATIVE_INDEX
python -m mnion.branches --root NEWLY_CREATED_BRANCH_ROOT describe --branch EXACT_BRANCH_ROUTE --through 1 --text 'An explicitly authored entrance.'
```

The placeholders identify an already created owned store, not permission to create
one over a corpus. CLI `map/changes/original` budgets include the printed newline.
Reads use one verified read-only SQLite snapshot per view and never repair/replay. `recover(max_events=8)` is an explicit,
bounded cold operation. A missing owned projection can be rebuilt; an unknown or
corrupt existing DB is preserved/refused, not silently deleted. Writers use a
nonblocking exclusive lock and reads a short SQLite timeout.

## Verification and limits

[Actual results](RESULTS.md), [implementation contract](../../plans/2026-12-27-addressable-branch-mvp.md).
Run the neutral proof with a NEW `--output-dir`, an isolated HOME/XDG/MNEME/config
and absolute checkout `PYTHONPATH`, using `probe.py --case all`; optional
`--recovery-python` selects the fresh recovery interpreter. Never run fixtures
against live memory. The proof uses real native writers and kills only children
owned by its `Popen` handles at event/projection/ack/description boundaries.

Budgets are operation/output bounds, not a production latency SLA: candidate256
grounds, membership fanout16, head at most6, native intake64rows/source/service
step, explicit work budget and bounded cold replay. SQLite and journals are
internal substrate, not agent-facing ontology. Checksums provide integrity,
**not authentication or export permission**. Native writer fsync guarantees are
unchanged; process-crash proof is not hardware power-loss proof.

No model, background worker, MCP/host registration, ingress switch, brightness,
reinforcement or automatic personal-corpus selection was added. This is the useful
offline stopping version before a separately selected meaningful personal pilot;
neutral mechanics do not establish that pilot, semantic coherence or recall efficacy.
