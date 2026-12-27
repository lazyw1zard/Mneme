"""Isolated incremental projection and coalesced local work, not a live worker.

Inputs are explicitly supplied already-retained relations. This in-process
projection/queue does not replace canonical storage, a branch registry, durable
queue recovery, source discovery or authorial coverage. Use one owning thread.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict, deque
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import stat
import uuid

from .branch_collection import (
    MAX_LOCAL_LINKS, MAX_SLICE_WORK, LinkPage, _digest, _link, _positive,
    _route, _seal, _signature, collect_slice, write_checkpoint,
)
from .connections import MnionConnection

MAX_BATCH_LINKS = 4096
MAX_BATCH_ITEMS = 8192


def _batch(values, limit):
    if type(values) not in (list, tuple) or len(values) > limit:
        raise ValueError('Expected an explicitly bounded input batch')
    return values


@dataclass(frozen=True, slots=True)
class _Snapshot:
    index: IncrementalLinkIndex
    cutoff: int

    @property
    def revision(self):
        return f'append:{self.index._identity}:{self.cutoff}'

    def has_item(self, item_route):
        born = self.index._items.get(item_route)
        return born is not None and born <= self.cutoff

    def connection(self, identity):
        if not isinstance(identity, str) or not re.fullmatch(r'connection_[0-9a-f]{32}', identity):
            raise ValueError('Use a literal retained connection identity')
        entry = self.index._records.get(identity)
        return entry[1] if entry is not None and entry[0] <= self.cutoff else None

    def incident_page(self, item_route, offset, limit):
        _positive(limit, MAX_SLICE_WORK, 'page limit')
        if type(offset) is not int or offset < 0 or not self.has_item(item_route):
            raise ValueError('Invalid snapshot page request')
        versions = self.index._adj_versions.get(item_route, ())
        visible = bisect_right(versions, self.cutoff)
        if offset > visible:
            raise ValueError('Invalid snapshot page offset')
        following = min(visible, offset + limit)
        records = self.index._adjacent.get(item_route, ())
        return LinkPage(tuple(records[offset:following]), following if following < visible else None)


class IncrementalLinkIndex:
    """Append-only derived index; O(batch) updates and O(1) snapshot creation.

    Pages cost O(log incident-degree + returned page), not a whole-graph scan.
    Earlier cutoffs remain valid because records and incidence positions never
    change. Startup materialization and production crash recovery are separate.
    """
    def __init__(self, *, identity=None):
        if identity is not None and (not isinstance(identity, str) or
                                     not re.fullmatch(r'[0-9a-f]{32}', identity)):
            raise ValueError('Invalid explicit index identity')
        self._identity = identity if identity is not None else uuid.uuid4().hex
        self._sequence = 0
        self._items = {}
        self._records = {}
        self._grounds = {}
        self._adjacent = defaultdict(list)
        self._adj_versions = defaultdict(list)

    def snapshot(self):
        return _Snapshot(self, self._sequence)

    def stats(self):
        return {'items': len(self._items), 'records': len(self._records),
                'grounds': len(self._grounds), 'revision': self._sequence}

    def _prepare(self, item_routes, connections):
        nodes = dict.fromkeys(_route(x) for x in _batch(item_routes, MAX_BATCH_ITEMS))
        new_nodes = tuple(x for x in nodes if x not in self._items)
        records, new_grounds = {}, {}
        for value in _batch(connections, MAX_BATCH_LINKS):
            record = _link(value)
            if any(x not in self._items and x not in nodes for x in
                   (record.source_review_id, record.target_review_id)):
                raise ValueError('A retained relation has an unknown endpoint')
            previous = self._records.get(record.id)
            previous = previous[1] if previous is not None else records.get(record.id)
            if previous is not None:
                if previous != record:
                    raise ValueError('Conflicting retained identity')
                continue
            records[record.id] = record
            signature = _signature(record)
            if signature not in self._grounds:
                new_grounds.setdefault(signature, record)
        return new_nodes, tuple(records.values()), tuple(new_grounds.values())

    def _commit(self, plan):
        nodes, records, new_grounds = plan
        for node in nodes:
            self._sequence += 1
            self._items[node] = self._sequence
        for record in records:
            self._sequence += 1
            self._records[record.id] = (self._sequence, record)
            self._grounds.setdefault(_signature(record), record.id)
            for endpoint in (record.source_review_id, record.target_review_id):
                self._adjacent[endpoint].append(record)
                self._adj_versions[endpoint].append(self._sequence)
        return new_grounds

    def apply_batch(self, item_routes, connections):
        """Validate the entire explicit delta before changing its projection."""
        return self._commit(self._prepare(item_routes, connections))


@dataclass
class _Job:
    changes: dict[str, MnionConnection] = field(default_factory=dict)
    queued: bool = False
    snapshot: _Snapshot | None = None
    seed: str | None = None
    cursor: dict | None = None
    packet: dict | None = None
    key: str | None = None


class CoalescingCollector:
    """Model-free work pump: signal now, merge queued work, step explicitly.

    Scopes are caller-supplied known exact routes, not inferred components or
    proven branch memberships. Call accept only for successfully retained input;
    it does not persist canonical relations. The queue/cursors are process-local.
    """
    def __init__(self, index=None, *, minimum_links=10, max_scopes=1024,
                 max_pending_links=16384):
        _positive(minimum_links, MAX_LOCAL_LINKS, 'minimum_links')
        _positive(max_scopes, 65536, 'max_scopes')
        _positive(max_pending_links, 1048576, 'max_pending_links')
        self.index = index if index is not None else IncrementalLinkIndex()
        self.minimum_links = minimum_links
        self.max_scopes = max_scopes
        self.max_pending_links = max_pending_links
        self._jobs = {}
        self._queue = deque()
        self._pending_count = 0
        self._active = None

    def status(self):
        return {'pending_scopes': len(self._jobs), 'pending_links': self._pending_count,
                'active': self._active is not None}

    def _enqueue(self, scope, job):
        if not job.queued and self._active != scope:
            self._queue.append(scope)
            job.queued = True

    def accept(self, scopes, *, item_routes=(), connections=()):
        scopes = tuple(_route(x) for x in _batch(scopes, self.max_scopes))
        if not scopes or len(set(scopes)) != len(scopes):
            raise ValueError('Use distinct known scope routes')
        plan = self.index._prepare(item_routes, connections)
        nodes, _, changed = plan
        new_nodes = set(nodes)
        if any(s not in self.index._items and s not in new_nodes for s in scopes):
            raise ValueError('Unknown scope route')
        if changed:
            added_scopes = sum(s not in self._jobs for s in scopes)
            if len(self._jobs) + added_scopes > self.max_scopes:
                raise ValueError('Pending scope capacity reached')
            if self._pending_count + len(changed) * len(scopes) > self.max_pending_links:
                raise ValueError('Pending relation capacity reached')
        self.index._commit(plan)
        if changed:
            for scope in scopes:
                job = self._jobs.get(scope)
                if job is None:
                    job = self._jobs[scope] = _Job()
                for record in changed:
                    job.changes[record.id] = record
                self._pending_count += len(changed)
                self._enqueue(scope, job)
        return {'new_links': len(changed), 'new_items': len(nodes), **self.status()}

    def _start(self, job):
        # The actual unhandled relation is my anchor, not an old sufficient
        # prefix. This constant-time exact lookup does not infer a new edge.
        record = next(iter(job.changes.values()))
        snapshot = self.index.snapshot()
        if snapshot.connection(record.id) != record:
            raise ValueError('Changed relation is unavailable in its snapshot')
        seed = record.source_review_id
        payload = {'version': 1, 'source_revision': snapshot.revision,
                   'seed': seed, 'minimum_links': self.minimum_links,
                   'seen_nodes': [seed, record.target_review_id],
                   'frontier': [{'route': seed, 'offset': 0},
                                {'route': record.target_review_id, 'offset': 0}],
                   'links': [asdict(record)], 'inspections': 0}
        job.snapshot, job.seed, job.cursor = snapshot, seed, _seal(payload)

    def step(self, sink, *, budget=32):
        _positive(budget, MAX_SLICE_WORK, 'budget')
        if not callable(sink):
            raise ValueError('An explicit verifying result sink is required')
        if self._active is not None:
            raise RuntimeError('One owning step at a time')
        if not self._queue:
            return {'status': 'idle', 'work_used': 0, **self.status()}
        scope = self._queue.popleft()
        job = self._jobs[scope]
        job.queued, self._active = False, scope
        outcome = {'scope': scope, 'work_used': 0}
        try:
            if job.snapshot is None:
                self._start(job)
            assert job.snapshot is not None and job.seed is not None
            if job.packet is None:
                result = collect_slice(job.snapshot, job.seed, budget=budget,
                                       minimum_links=self.minimum_links, cursor=job.cursor)
                outcome['work_used'] = result['work_used']
                if result['status'] == 'pending':
                    job.cursor = result['cursor']
                    outcome['status'] = 'pending'
                else:
                    covered = [r['id'] for r in result['links'] if r['id'] in job.changes]
                    if not covered:
                        raise ValueError('A completed local result must cover its changed anchor')
                    job.packet = {'format': 1, 'scope': scope, 'seed': job.seed,
                                  'source_revision': job.snapshot.revision,
                                  'candidate': result, 'covered_changes': covered}
                    job.key = _digest(job.packet)
            if job.packet is not None:
                # A hostile/failing callback cannot rewrite my accepted packet.
                if sink(job.key, deepcopy(job.packet)) is not True:
                    raise ValueError('Result delivery did not acknowledge verification')
                covered = job.packet['covered_changes']
                outcome.update(status='delivered', output_key=job.key,
                               candidate_status=job.packet['candidate']['status'],
                               covered_changes=len(covered))
                for identity in covered:
                    del job.changes[identity]
                self._pending_count -= len(covered)
                job.snapshot = job.seed = job.cursor = job.packet = job.key = None
                if not job.changes:
                    del self._jobs[scope]
        except Exception as exc:
            # Keep source, continuation and exact output retryable; never echo
            # possibly private record text into an exception status packet.
            outcome.update(status='failed', error_type=type(exc).__name__)
        finally:
            self._active = None
            if scope in self._jobs:
                self._enqueue(scope, job)
        return {**outcome, **self.status()}


MAX_CANDIDATE_BYTES = 16 * 1024 * 1024


def _unique_object(pairs):
    value = {}
    for key, entry in pairs:
        if key in value:
            raise ValueError('Ambiguous existing candidate JSON')
        value[key] = entry
    return value


class DirectoryCandidateSink:
    """Explicit POSIX test delivery, not a branch ledger or export authority.

    This verifies bounded JSON packets from the local pump. A matching digest
    detects accidental differences; it does not authenticate caller provenance.
    The root must already be a caller-owned directory, never a default store.
    """
    def __init__(self, directory):
        self.directory = Path(directory)
        if (not hasattr(os, 'O_NOFOLLOW') or self.directory.is_symlink() or
            not self.directory.is_dir()):
            raise ValueError('Use an existing explicit POSIX output directory')
        current = self.directory.stat()
        self._root_identity = (current.st_dev, current.st_ino)

    def _readback(self, path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                info.st_size > MAX_CANDIDATE_BYTES):
                raise ValueError('Existing candidate is not a bounded standalone file')
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                raw = stream.read(MAX_CANDIDATE_BYTES + 1)
            if len(raw) > MAX_CANDIDATE_BYTES:
                raise ValueError('Existing candidate is too large')
            return json.loads(raw, object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError('Unknown existing candidate contents') from exc
        finally:
            os.close(fd)

    def __call__(self, key, packet):
        if (not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{64}', key) or
            type(packet) is not dict):
            raise ValueError('Invalid explicit candidate key/packet')
        # Match the existing complete publisher's serialized size before I/O.
        text = json.dumps(packet, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n'
        if len(text.encode('utf-8')) > MAX_CANDIDATE_BYTES:
            raise ValueError('Candidate exceeds the explicit output bound')
        if _digest(packet) != key:
            raise ValueError('Candidate key does not match its exact payload')
        info = self.directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or
            (info.st_dev, info.st_ino) != self._root_identity):
            raise ValueError('Output directory changed')
        path = self.directory / ('candidate_' + key + '.json')
        try:
            write_checkpoint(path, packet)
        except FileExistsError:
            pass  # Only an exact verified prior output may acknowledge a retry.
        if _digest(self._readback(path)) != key:
            raise ValueError('Conflicting existing candidate; preserve its bytes')
        return True
