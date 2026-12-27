# Actual verification — 2026-12-27

Scope: isolated native-core source/work/branch lifecycle, not live deployment,
personal-memory pilot, model-backed recall efficacy or hardware power-loss guarantee.

- **50 new cases** across core/config, boundaries, runtime and owned-process tests.
- Python **3.11.15**: full **805 passed, 1 skipped**,87.73s.
- Python **3.14.9**: full **805 passed, 1 skipped**,94.27s in a new disposable venv
  with pytest8.4.2/MCP2.1.1. The runtime interpreter itself lacked pytest and was
  not modified. The existing native-host-only test remains skipped in both runs.
- Targeted feature REDs preceded implementation; reproduced privacy/coverage/
  projection defects, invalid-budget side effects and a425/424-byte CLI newline
  overrun were repaired through RED→GREEN. The process proof's4 positive cases
  first failed because the executable proof was absent, then passed. The two final
  concurrent-growth regressions reproduced mixed old-head/new-members views and
  passed after reads were moved into one verified SQLite snapshot. Both full
  suites and the8cross-version kill cases were rerun on that final code.

## Actual fresh-process proof

Real neutral native API writes create5standalone and5inline relations, through
canonical sources and the durable queue into one addressable branch. The harness
kills its own held subprocess at4boundaries:

1. Whole event retained before projection.
2. Projection committed before the acceptance call returns.
3. Verified branch acceptance before work acknowledgement.
4. Authored description projection committed before return.

All4cases ran with writer3.11→recovery3.14, then again writer3.14→recovery3.11:
**8 actual SIGKILL exits, each returncode-9**. Each recovered against its own
uninterrupted comparator using identical source bytes, identities and scheduling.
UUIDs differ between independently generated fixtures and are not compared as if
one source corpus.

All8cases verified:
- Same exact branch route and logical description/head as the comparator.
- Exact original10grounds plus the subsequently authored correction, preserving
  direction, relation wording, original IDs and routes.
- Accepted candidate retry adds **0 events** and leaves **0 pending links**.
- Description remains on structural revision1; the later internal correction
  produces **1 uncovered relation and0 new uncovered members**.
- A fresh CLI reads the same head; selected native original body is returned
  intact without its packet receipt.
- Source bytes stay unchanged across branch servicing/recovery; the explicit
  later native append is checked separately. Default-state canaries are unchanged.
- Owned children are killed/reaped by exact process handles and pipes are closed.

## Review

I performed focused spec, security, persistence and resource review without
subagents or model calls. Ignored SQLite member/relation counters, description
coverage and projection-head updates now fail before transaction commit/ack;
partial success cannot be reported as incorporated memory. Retained events and
originals survive failure for explicit recovery. Disclosure never walks an
unselected receipt merely to remove it later. Ordinary reads do not rebuild,
change authorial coverage or use a whole-branch size scan. No live paths/default
corpus, shell-evaluated input, inferred edges or destructive cleanup were added.

AST, changed-content whitespace and deterministic tests are checked separately
from optional linters; unavailable ruff/mypy are not claimed as executed.

## Still separate

Personal/conversation usefulness; automatic native post-write/scope servicing;
MCP/host exposure; external annotation-epoch propagation; brightness/feedback;
the known relation-only revision-cue blindspot. A readable, recoverable offline
branch is now exercised, not just planned, but no live organ was switched.
