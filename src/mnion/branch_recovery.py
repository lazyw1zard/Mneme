"""Explicit, model-free restart recovery for isolated local branch work.

A read-only committed native-connection stream is the retained input. Atomic
technical receipts preserve bounded intake, one job's progress and verified
output acknowledgement. RAM is reconstructable; no live hook, semantic memory
body, SQLite store, automatic discovery or hot-read repair is introduced.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from copy import copy, deepcopy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid

from .branch_collection import MAX_LOCAL_LINKS, MAX_SLICE_WORK, _digest, _link, _positive, _restore, _route, _seal, write_checkpoint
from .branch_work import CoalescingCollector, IncrementalLinkIndex, _Snapshot, _unique_object

META_BYTES = 32768
RECORD_BYTES = 4 * 1024 * 1024
SOURCE_BYTES = 1024 * 1024
LINE_BYTES = 65536
ZERO = '0' * 64


class RecoveryRequired(ValueError):
    pass


class SourceChanged(ValueError):
    pass


class StoreBusy(RuntimeError):
    pass


def _present(path):
    return path.exists() or path.is_symlink()


def _regular(path, maximum=None):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('Use a standalone regular owned/source file, not an alias')
    if maximum is not None and info.st_size > maximum:
        raise ValueError('Owned record exceeds its explicit byte bound')
    return info


def _read(path, maximum):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > maximum:
            raise ValueError('Expected bounded standalone evidence')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            data = stream.read(maximum + 1)
        if len(data) > maximum:
            raise ValueError('Evidence exceeds its explicit byte bound')
        return data
    finally:
        os.close(fd)


def _json(data):
    try:
        return json.loads(data, object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('Unrecognized owned/source JSON; preserve its bytes') from exc


def _unseal(value, fields):
    if type(value) is not dict or set(value) != set(fields) | {'checksum'}:
        raise ValueError('Unexpected owned record fields')
    core = {k: v for k, v in value.items() if k != 'checksum'}
    if not isinstance(value['checksum'], str) or _digest(core) != value['checksum']:
        raise ValueError('Owned record integrity mismatch')
    return core


def _integer(value):
    if type(value) is not int or not 0 <= value <= 2**63-1:
        raise ValueError('Expected a bounded nonnegative integer')
    return value


def _separate(root, source, protected):
    resolved = root.resolve()
    for value in (source, *protected):
        path = Path(value)
        target = path.resolve()
        if target == resolved or target.is_relative_to(resolved):
            raise ValueError('Work namespace overlaps protected source/data')
        if path.is_dir() and resolved.is_relative_to(target):
            raise ValueError('Work namespace is inside a protected directory')


def _sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class DurableBranchWork:
    """One owned writer; explicit bounded cold replay, never repair on reads.

    This is not a production source-commit watcher: callers coordinate committed
    input and route a scoped stream. Cold replay costs history, incrementally;
    each steady-state record contains only a delta or one bounded local job.
    """
    root: Path
    source: Path
    _manifest: dict
    config: dict
    _protected: tuple[Path, ...]
    _root_identity: tuple[int, int]
    _busy: bool
    _observed: tuple[int, int] | None

    @classmethod
    def create(cls, root, *, source_path, scopes, minimum_links=10, identity=None,
               max_pending_links=16384, protected_paths=()):
        root, source = Path(root), Path(source_path)
        _separate(root, source, protected_paths)
        info = _regular(source)
        if _present(root):
            raise FileExistsError('Refuse to replace an existing namespace')
        if type(scopes) not in (list, tuple) or not 1 <= len(scopes) <= 64:
            raise ValueError('Supply bounded known scope routes')
        scopes = [_route(x) for x in scopes]
        if len(set(scopes)) != len(scopes):
            raise ValueError('Duplicate scope route')
        _positive(minimum_links, MAX_LOCAL_LINKS, 'minimum_links')
        _positive(max_pending_links, 1048576, 'max_pending_links')
        identity = identity if identity is not None else uuid.uuid4().hex
        if not isinstance(identity, str) or not re.fullmatch(r'[0-9a-f]{32}', identity):
            raise ValueError('Invalid explicit fixture/store identity')
        manifest = _seal({'format': 1, 'kind': 'mneme-local-work', 'identity': identity,
                          'source': {'path': str(source.resolve()), 'device': info.st_dev,
                                     'inode': info.st_ino, 'initial_size': info.st_size},
                          'scopes': scopes, 'minimum_links': minimum_links,
                          'max_pending_links': max_pending_links})
        root.mkdir(mode=0o700)
        (root/'records').mkdir(mode=0o700)
        fd = os.open(root/'writer.lock', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        write_checkpoint(root/'manifest.json', manifest)
        write_checkpoint(root/'head.json', _seal({'format': 1, 'identity': identity,
                                                 'seq': 0, 'digest': ZERO}))
        _sync(root)
        return cls.open(root, source_path=source, scopes=scopes, protected_paths=protected_paths)

    @classmethod
    def open(cls, root, *, source_path, scopes, protected_paths=()):
        self = cls.__new__(cls)
        self.root, self.source = Path(root), Path(source_path)
        self._protected = tuple(Path(p) for p in protected_paths)
        _separate(self.root, self.source, self._protected)
        if self.root.is_symlink() or not self.root.is_dir():
            raise ValueError('Use an existing owned work directory')
        info = self.root.stat()
        self._root_identity = (info.st_dev, info.st_ino)
        self._manifest = _json(_read(self.root/'manifest.json', META_BYTES))
        config = _unseal(self._manifest, {'format','kind','identity','source','scopes',
                                         'minimum_links','max_pending_links'})
        if type(config['format']) is not int or config['format'] != 1 or config['kind'] != 'mneme-local-work':
            raise ValueError('Unknown work format')
        if not isinstance(config['identity'], str) or not re.fullmatch(r'[0-9a-f]{32}', config['identity']):
            raise ValueError('Invalid work identity')
        if (type(scopes) not in (list, tuple) or not 1 <= len(scopes) <= 64 or
            list(scopes) != config['scopes'] or len(set(scopes)) != len(scopes)):
            raise ValueError('Known scope routing does not match owned context')
        for route in scopes:
            _route(route)
        source_config = config['source']
        if (type(source_config) is not dict or set(source_config) != {'path','device','inode','initial_size'} or
            source_config['path'] != str(self.source.resolve())):
            raise ValueError('Explicit source does not match owned context')
        for key in ('device','inode','initial_size'):
            _integer(source_config[key])
        _positive(config['minimum_links'], MAX_LOCAL_LINKS, 'minimum_links')
        _positive(config['max_pending_links'], 1048576, 'max_pending_links')
        self.config = config
        self._busy = False
        self._observed = None
        self._reset()
        self._guard()
        return self

    def _reset(self):
        self._work = CoalescingCollector(IncrementalLinkIndex(identity=self.config['identity']),
            minimum_links=self.config['minimum_links'], max_scopes=64,
            max_pending_links=self.config['max_pending_links'])
        self._work.index.apply_batch(self.config['scopes'], [])
        self._applied, self._applied_hash = 0, ZERO
        self._offset, self._last_span, self._poison = 0, None, False
        self._verified_source_stamp = None

    def _path(self, sequence):
        return self.root/'records'/f'{sequence:020d}.json'

    def _source_stat(self):
        info = _regular(self.source)
        expected = self.config['source']
        if ((info.st_dev, info.st_ino) != (expected['device'], expected['inode']) or
            info.st_size < max(self._offset, expected['initial_size'])):
            raise SourceChanged('Retained source was replaced or truncated')
        stamp = (info.st_size, info.st_mtime_ns)
        if self._observed is not None:
            old_size, old_time = self._observed
            if info.st_size < old_size or (info.st_size == old_size and info.st_mtime_ns != old_time):
                raise SourceChanged('Unsupported in-place source change')
        self._observed = stamp
        return info

    def _head(self):
        value = _unseal(_json(_read(self.root/'head.json', META_BYTES)),
                        {'format','identity','seq','digest'})
        if (type(value['format']) is not int or value['format'] != 1 or
            value['identity'] != self.config['identity'] or
            not isinstance(value['digest'], str) or not re.fullmatch(r'[0-9a-f]{64}', value['digest'])):
            raise ValueError('Invalid owned head')
        _integer(value['seq'])
        return value

    def _guard(self):
        info = self.root.lstat()
        if (not stat.S_ISDIR(info.st_mode) or
            (info.st_dev, info.st_ino) != self._root_identity):
            raise ValueError('Owned directory changed')
        _separate(self.root, self.source, self._protected)
        if _digest(_json(_read(self.root/'manifest.json', META_BYTES))) != _digest(self._manifest):
            raise ValueError('Owned context changed')
        if (self.root/'records').is_symlink() or not (self.root/'records').is_dir():
            raise ValueError('Invalid owned records directory')
        _regular(self.root/'writer.lock', META_BYTES)
        self._source_stat()
        self._head()

    @contextmanager
    def _writer(self):
        if self._busy:
            raise StoreBusy('One owned mutation at a time')
        self._guard()
        fd = os.open(self.root/'writer.lock', os.O_RDONLY | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise StoreBusy('Work writer is busy') from exc
            self._busy = True
            self._guard()
            if self._last_span is not None and self._verified_source_stamp != self._observed:
                span = self._last_span
                self._source_bytes(span['start'], span['end'], span['digest'])
                self._verified_source_stamp = self._observed
            yield
        finally:
            self._busy = False
            os.close(fd)

    def status(self):
        self._guard()
        head = self._head()
        ready = (not self._poison and head['seq'] == self._applied and
                 head['digest'] == self._applied_hash and not _present(self._path(self._applied+1)))
        return {'ready': ready, 'applied_records': self._applied, 'source_offset': self._offset,
                'source_bytes_pending': self._source_stat().st_size > self._offset,
                **self._work.status()}

    def snapshot(self):
        current = self.status()
        if not current['ready'] or current['source_bytes_pending']:
            raise RecoveryRequired('Read is unavailable until explicit replay/intake catches up')
        return self._work.index.snapshot()

    def _ready(self):
        if not self.status()['ready']:
            raise RecoveryRequired('Explicit bounded recovery is required before mutation')

    def _write_head(self, event):
        old = self._head()
        if old['seq'] != self._applied or old['digest'] != self._applied_hash:
            raise ValueError('Head changed during owned operation')
        value = _seal({'format': 1, 'identity': self.config['identity'],
                       'seq': event['seq'], 'digest': event['checksum']})
        fd, temporary = tempfile.mkstemp(prefix='.head-', dir=self.root)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(value, stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            if self._head() != old:
                raise ValueError('Head changed before replacement')
            os.replace(temporary, self.root/'head.json')
            _sync(self.root)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _open_source(self):
        fd = os.open(self.source, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
        try:
            info = os.fstat(fd)
            expected = self.config['source']
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                (info.st_dev, info.st_ino) != (expected['device'], expected['inode'])):
                raise SourceChanged('Opened source identity does not match retained input')
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _source_bytes(self, start, end, digest):
        if self._source_stat().st_size < end:
            raise SourceChanged('Retained range is unavailable')
        fd = self._open_source()
        try:
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                stream.seek(start)
                raw = stream.read(end-start)
        finally:
            os.close(fd)
        if not raw.endswith(b'\n') or hashlib.sha256(raw).hexdigest() != digest:
            raise SourceChanged('Retained range content changed')
        return raw

    def _source_slice(self, payload):
        if type(payload) is not dict or set(payload) != {'start','end','digest'}:
            raise ValueError('Invalid retained range reference')
        start, end = _integer(payload['start']), _integer(payload['end'])
        if start != self._offset or not 0 < end-start <= SOURCE_BYTES:
            raise ValueError('Invalid contiguous retained range')
        raw = self._source_bytes(start, end, payload['digest'])
        lines = raw.split(b'\n')[:-1]  # Physical LF only; authored Unicode stays intact.
        if not 1 <= len(lines) <= MAX_SLICE_WORK or any(len(x)>LINE_BYTES for x in lines):
            raise ValueError('Invalid retained range bounds')
        records = [_link(_json(line)) for line in lines]
        nodes = [node for record in records for node in
                 (record.source_review_id, record.target_review_id)]
        plan = self._work.index._prepare(nodes, records)
        changed = plan[2]
        scopes = self.config['scopes']
        if changed and (self._work._pending_count + len(changed)*len(scopes) > self._work.max_pending_links):
            raise ValueError('Pending relation capacity reached; retry smaller intake after servicing')
        return nodes, records

    def _job_plan(self, payload):
        fields = {'scope','cutoff','seed','cursor','packet','key'}
        if type(payload) is not dict or set(payload) != fields:
            raise ValueError('Invalid bounded job continuation')
        scope = payload['scope']
        if not self._work._queue or self._work._queue[0] != scope:
            raise ValueError('Continuation does not name the current fair turn')
        job = self._work._jobs[scope]
        cutoff = _integer(payload['cutoff'])
        if cutoff > self._work.index._sequence:
            raise ValueError('Unknown snapshot generation')
        if ((job.snapshot is not None and job.snapshot.cutoff != cutoff) or
            (job.snapshot is None and cutoff != self._work.index._sequence)):
            raise ValueError('Pending/initial snapshot was replaced')
        snapshot = _Snapshot(self._work.index, cutoff)
        anchor = next(iter(job.changes.values()))
        if payload['seed'] != anchor.source_review_id:
            raise ValueError('Continuation lost its actual changed anchor')
        packet = payload['packet']
        candidate = None
        if packet is not None:
            if (type(packet) is not dict or set(packet) != {'format','scope','seed','source_revision','candidate','covered_changes'} or
                type(packet['format']) is not int or packet['format'] != 1 or
                packet['scope'] != scope or packet['seed'] != payload['seed'] or
                packet['source_revision'] != snapshot.revision or _digest(packet) != payload['key']):
                raise ValueError('Invalid exact prepared output')
            candidate = packet['candidate']
            candidate_fields = {'status','unique_links','links','member_routes','work_used',
                                'source_calls','has_uninspected','inspection_complete','cursor'}
            if type(candidate) is not dict or set(candidate) != candidate_fields:
                raise ValueError('Invalid prepared candidate')
            cursor = candidate['cursor']
        else:
            if payload['key'] is not None:
                raise ValueError('Unexpected output key without packet')
            cursor = payload['cursor']
        state = _restore(snapshot, payload['seed'], self.config['minimum_links'], cursor)
        for value in state['links']:
            record = _link(value)
            if snapshot.connection(record.id) != record:
                raise ValueError('Continuation relation is not retained in its snapshot')
        if not state['links'] or state['links'][0]['id'] != anchor.id:
            raise ValueError('Continuation does not preserve its changed relation')
        if job.cursor is not None and state['inspections'] < job.cursor['inspections']:
            raise ValueError('Continuation moved backwards')
        if packet is not None:
            assert candidate is not None
            pending = bool(state['frontier'])
            expected_status = ('ready' if len(state['links']) >= self.config['minimum_links']
                               else ('pending' if pending else 'insufficient'))
            if (candidate['links'] != state['links'] or candidate['member_routes'] != state['seen_nodes'] or
                type(candidate['unique_links']) is not int or candidate['unique_links'] != len(state['links']) or
                type(candidate['has_uninspected']) is not bool or candidate['has_uninspected'] != pending or
                type(candidate['inspection_complete']) is not bool or candidate['inspection_complete'] == pending or
                type(candidate['work_used']) is not int or not 0 <= candidate['work_used'] <= MAX_SLICE_WORK or
                type(candidate['source_calls']) is not int or not 0 <= candidate['source_calls'] <= candidate['work_used'] or
                expected_status == 'pending' or candidate['status'] != expected_status or
                packet['covered_changes'] != [r['id'] for r in state['links'] if r['id'] in job.changes]):
                raise ValueError('Prepared output coverage/content mismatch')
        elif not state['frontier'] or len(state['links']) >= self.config['minimum_links']:
            raise ValueError('Expected unfinished progress, not an implicit acknowledgement')
        return snapshot, cursor

    def _validate(self, event):
        core = _unseal(event, {'format','identity','seq','previous','kind','payload'})
        if (type(core['format']) is not int or core['format'] != 1 or
            core['identity'] != self.config['identity'] or type(core['seq']) is not int or
            core['seq'] != self._applied+1 or core['previous'] != self._applied_hash):
            raise ValueError('Work history identity/order mismatch')
        kind, payload = core['kind'], core['payload']
        if kind == 'ingest':
            return self._source_slice(payload)
        if kind == 'progress':
            return self._job_plan(payload)
        if kind in ('ack','rotate'):
            fields = {'scope','key','position'} if kind == 'ack' else {'scope'}
            if type(payload) is not dict or set(payload) != fields:
                raise ValueError('Invalid control acknowledgement')
            scope = payload['scope']
            if scope not in self._work._jobs:
                raise ValueError('Unknown pending acknowledgement')
            job = self._work._jobs[scope]
            if kind == 'ack':
                if (job.packet is None or payload['key'] != job.key or
                    payload['position'] not in ('head','tail')):
                    raise ValueError('Output acknowledgement mismatch')
                position = 0 if payload['position'] == 'head' else -1
                if self._work._queue[position] != scope:
                    raise ValueError('Acknowledgement changed its fair position')
            elif self._work._queue[0] != scope:
                raise ValueError('Invalid fair rotation')
            return None
        raise ValueError('Unknown technical work record')

    def _apply(self, event, plan):
        kind, payload = event['kind'], event['payload']
        if kind == 'ingest':
            nodes, records = plan
            self._work.accept(self.config['scopes'], item_routes=nodes, connections=records)
            self._offset, self._last_span = payload['end'], payload
            self._verified_source_stamp = self._observed
        elif kind == 'progress':
            scope = self._work._queue.popleft()
            job = self._work._jobs[scope]
            job.queued = False
            job.snapshot, job.cursor = plan
            job.seed, job.packet, job.key = payload['seed'], deepcopy(payload['packet']), payload['key']
            self._work._enqueue(scope, job)
        elif kind == 'rotate':
            self._work._queue.append(self._work._queue.popleft())
        else:
            scope = payload['scope']
            if payload['position'] == 'head':
                self._work._queue.popleft()
            else:
                self._work._queue.pop()
            job = self._work._jobs[scope]
            job.queued = False
            covered = job.packet['covered_changes']
            for identity in covered:
                del job.changes[identity]
            self._work._pending_count -= len(covered)
            job.snapshot = job.seed = job.cursor = job.packet = job.key = None
            if job.changes:
                self._work._enqueue(scope, job)
            else:
                del self._work._jobs[scope]
        self._applied, self._applied_hash = event['seq'], event['checksum']

    def _publish(self, kind, payload):
        self._ready()
        event = _seal({'format': 1, 'identity': self.config['identity'],
                       'seq': self._applied+1, 'previous': self._applied_hash,
                       'kind': kind, 'payload': payload})
        plan = self._validate(event)
        if len(json.dumps(event,ensure_ascii=False,sort_keys=True,indent=2).encode())+1 > RECORD_BYTES:
            raise ValueError('Work record exceeds its local bound')
        try:
            write_checkpoint(self._path(event['seq']), event)
            self._write_head(event)
            self._apply(event, plan)
        except BaseException:
            self._poison = True
            raise

    def recover(self, *, max_events=8, max_bytes=8*1024*1024):
        _positive(max_events, 4096, 'max_events')
        _positive(max_bytes, 64*1024*1024, 'max_bytes')
        with self._writer():
            if self._poison:
                self._reset()
            events = used = 0
            while events < max_events:
                head, path = self._head(), self._path(self._applied+1)
                if not _present(path):
                    if head['seq'] != self._applied or head['digest'] != self._applied_hash:
                        raise ValueError('A committed work record is missing')
                    break
                size = _regular(path, RECORD_BYTES).st_size
                if size > max_bytes-used:
                    break
                event = _json(_read(path, RECORD_BYTES))
                payload = event.get('payload', {}) if type(event) is dict else {}
                extra = 0
                if type(event) is dict and event.get('kind') == 'ingest':
                    if type(payload) is not dict or 'start' not in payload or 'end' not in payload:
                        raise ValueError('Invalid retained range metadata')
                    extra = _integer(payload['end']) - _integer(payload['start'])
                    if not 0 < extra <= SOURCE_BYTES:
                        raise ValueError('Retained range exceeds replay bounds')
                if size+extra > max_bytes-used:
                    break
                plan = self._validate(event)
                if head['seq'] < event['seq']:
                    self._write_head(event)
                self._apply(event, plan)
                events, used = events+1, used+size+extra
            return {'events': events, 'bytes': used, **self.status()}

    def reconcile(self, *, max_rows=64, max_bytes=SOURCE_BYTES):
        _positive(max_rows, MAX_SLICE_WORK, 'max_rows')
        _positive(max_bytes, SOURCE_BYTES, 'max_bytes')
        with self._writer():
            self._ready()
            fd = self._open_source()
            lines = []
            try:
                with os.fdopen(fd, 'rb', closefd=False) as stream:
                    stream.seek(self._offset)
                    used = 0
                    for _ in range(max_rows):
                        remaining = max_bytes-used
                        if remaining <= 0:
                            break
                        line = stream.readline(min(LINE_BYTES, remaining)+1)
                        if not line:
                            break
                        if len(line) > LINE_BYTES:
                            raise ValueError('Retained source row exceeds its explicit bound')
                        if len(line) > remaining or not line.endswith(b'\n'):
                            break
                        _link(_json(line))
                        lines.append(line)
                        used += len(line)
            finally:
                os.close(fd)
            if not lines:
                return {'ingested_rows': 0, **self.status()}
            raw = b''.join(lines)
            span = {'start': self._offset, 'end': self._offset+len(raw),
                    'digest': hashlib.sha256(raw).hexdigest()}
            self._publish('ingest', span)
            return {'ingested_rows': len(lines), **self.status()}

    def step(self, sink, *, budget=32):
        _positive(budget, MAX_SLICE_WORK, 'budget')
        if not callable(sink):
            raise ValueError('An explicit verifying sink is required')
        with self._writer():
            self._ready()
            if not self._work._queue:
                return {'status': 'idle', 'work_used': 0, **self.status()}
            scope = self._work._queue[0]
            job, used, position = self._work._jobs[scope], 0, 'head'
            if job.packet is None:
                # A shallow fork shares only immutable records/read-only pending
                # membership. Non-ack capture prepares output, never accepts it.
                fork = CoalescingCollector(self._work.index, minimum_links=self.config['minimum_links'])
                fork._jobs = {scope: copy(job)}
                fork._queue = deque([scope])
                fork._pending_count = len(job.changes)
                captured = []
                def prepare(key, packet):
                    captured.append((key, packet))
                    return False
                outcome = fork.step(prepare, budget=budget)
                used = outcome['work_used']
                if outcome['status'] == 'failed' and not captured:
                    return {**outcome, **self.status()}
                prepared = fork._jobs[scope]
                payload = {'scope': scope, 'cutoff': prepared.snapshot.cutoff,
                           'seed': prepared.seed, 'cursor': prepared.cursor if not captured else None,
                           'packet': prepared.packet if captured else None,
                           'key': prepared.key if captured else None}
                self._publish('progress', payload)
                job, position = self._work._jobs[scope], 'tail'
                if not captured:
                    return {'status': 'pending', 'scope': scope, 'work_used': used, **self.status()}
            packet, key = deepcopy(job.packet), job.key
            try:
                if sink(key, deepcopy(packet)) is not True:
                    raise ValueError('Output did not acknowledge verified delivery')
            except Exception as exc:
                if position == 'head':
                    self._publish('rotate', {'scope': scope})
                return {'status': 'failed', 'scope': scope, 'work_used': used,
                        'error_type': type(exc).__name__, **self.status()}
            self._publish('ack', {'scope': scope, 'key': key, 'position': position})
            return {'status': 'delivered', 'scope': scope, 'work_used': used,
                    'output_key': key, 'candidate_status': packet['candidate']['status'],
                    'covered_changes': len(packet['covered_changes']), **self.status()}
