"""Pure, snapshot-bound local collection of already retained authored links.

This does not create branches, infer relations, load a live memory store or run
an agent. Unfinished inspection remains resumable rather than becoming evidence
that the memory contains too few links.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import datetime
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Protocol

from .annotations import is_valid_exact_item_route
from .connections import MnionConnection, _validate

DEFAULT_MINIMUM_LINKS = 10
MAX_LOCAL_LINKS = 256
MAX_SLICE_WORK = 4096
_LINK_FIELDS = set(MnionConnection.__dataclass_fields__)
_CURSOR_FIELDS = {'version', 'source_revision', 'seed', 'minimum_links',
                  'seen_nodes', 'frontier', 'links', 'inspections', 'checksum'}


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _positive(value, ceiling, name):
    if type(value) is not int or not 1 <= value <= ceiling:
        raise ValueError(f'{name} must be an integer in 1..{ceiling}')


def _route(value):
    if not isinstance(value, str) or len(value) > 128 or not is_valid_exact_item_route(value):
        raise ValueError('Use a literal exact item route, not a hint or repaired route')
    return value


def _link(value) -> MnionConnection:
    if isinstance(value, MnionConnection):
        record = value
    elif isinstance(value, dict) and set(value) == _LINK_FIELDS:
        record = MnionConnection(**value)
    else:
        raise ValueError('Expected the exact retained MnionConnection fields')
    _route(record.source_review_id)
    _route(record.target_review_id)
    _validate(record.source_review_id, record.target_review_id,
              record.relation_kind, record.relation_summary)
    if not isinstance(record.id, str) or not re.fullmatch(r'connection_[0-9a-f]{32}', record.id):
        raise ValueError('Use a literal connection identity')
    if record.created_by != 'agent' or not isinstance(record.created_at, str) or len(record.created_at) > 64:
        raise ValueError('Invalid retained connection provenance')
    try:
        datetime.fromisoformat(record.created_at.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('Invalid retained connection timestamp') from exc
    return record


def _signature(record: MnionConnection):
    # Reissued receipts do not manufacture a different explicit ground.
    return (record.source_review_id, record.target_review_id,
            record.relation_kind, record.relation_summary)


@dataclass(frozen=True)
class LinkPage:
    links: tuple[MnionConnection, ...]
    next_offset: int | None


class LinkSource(Protocol):
    """Immutable indexed source. These operations must not enumerate its graph."""
    @property
    def revision(self) -> str: ...
    def has_item(self, item_route: str) -> bool: ...
    def incident_page(self, item_route: str, offset: int, limit: int) -> LinkPage: ...


class IndexedLinkSource:
    """Offline adapter: explicit O(V log V + E log E) indexing, not slice work.

    Never pass an implicitly discovered live corpus here. A future database
    adapter must implement the paged source contract without rebuilding this
    index on every collection call.
    """
    def __init__(self, item_routes, connections):
        self._items = frozenset(_route(x) for x in item_routes)
        records = {}
        for value in connections:
            record = _link(value)
            if record.source_review_id not in self._items or record.target_review_id not in self._items:
                raise ValueError('A retained link has an unknown endpoint')
            previous = records.get(record.id)
            if previous is not None and previous != record:
                raise ValueError('Conflicting records for the same connection identity')
            records[record.id] = record
        ordered = tuple(records[key] for key in sorted(records))
        adjacent = defaultdict(list)
        for record in ordered:
            adjacent[record.source_review_id].append(record)
            adjacent[record.target_review_id].append(record)
        self._adjacent = {node: tuple(values) for node, values in adjacent.items()}
        self._revision = _digest({'items': sorted(self._items),
                                  'connections': [asdict(x) for x in ordered]})

    @property
    def revision(self):
        return self._revision

    def has_item(self, item_route):
        return item_route in self._items

    def incident_page(self, item_route, offset, limit):
        _positive(limit, MAX_SLICE_WORK, 'page limit')
        if type(offset) is not int or offset < 0 or not self.has_item(item_route):
            raise ValueError('Invalid page request')
        adjacent = self._adjacent.get(item_route, ())
        if offset > len(adjacent):
            raise ValueError('Invalid page offset')
        values = adjacent[offset:offset + limit]
        following = offset + len(values)
        return LinkPage(values, following if following < len(adjacent) else None)


def _seal(payload):
    return {**payload, 'checksum': _digest(payload)}


def _restore(source, seed, minimum_links, cursor):
    revision = source.revision
    if not isinstance(revision, str) or not revision or len(revision) > 256:
        raise ValueError('Invalid source revision')
    if cursor is None:
        return {'version': 1, 'source_revision': revision, 'seed': seed,
                'minimum_links': minimum_links, 'seen_nodes': [seed],
                'frontier': [{'route': seed, 'offset': 0}], 'links': [], 'inspections': 0}
    if not isinstance(cursor, dict) or set(cursor) != _CURSOR_FIELDS:
        raise ValueError('Invalid continuation fields')
    # The local goal bounds this validation/copy as well as traversal output.
    if (type(cursor['links']) is not list or len(cursor['links']) > minimum_links or
        type(cursor['seen_nodes']) is not list or len(cursor['seen_nodes']) > 2 * minimum_links + 1 or
        type(cursor['frontier']) is not list or len(cursor['frontier']) > 2 * minimum_links + 1):
        raise ValueError('Continuation exceeds the local request bound')
    # Reject oversized/malformed content before serializing it for integrity.
    _route(cursor['seed'])
    _positive(cursor['minimum_links'], MAX_LOCAL_LINKS, 'continuation minimum_links')
    if not isinstance(cursor['source_revision'], str) or len(cursor['source_revision']) > 256:
        raise ValueError('Invalid continuation source revision')
    checked_records = [_link(value) for value in cursor['links']]
    for node in cursor['seen_nodes']:
        _route(node)
    for position in cursor['frontier']:
        if not isinstance(position, dict) or set(position) != {'route', 'offset'}:
            raise ValueError('Invalid continuation frontier')
        _route(position['route'])
        if type(position['offset']) is not int or not 0 <= position['offset'] <= 2**63 - 1:
            raise ValueError('Invalid continuation frontier offset')
    payload = {k: v for k, v in cursor.items() if k != 'checksum'}
    if _digest(payload) != cursor['checksum']:
        raise ValueError('Continuation checksum mismatch; do not repair it')
    if payload['source_revision'] != revision:
        raise ValueError('Continuation source revision changed')
    if payload['seed'] != seed or payload['minimum_links'] != minimum_links:
        raise ValueError('Continuation request changed')
    if type(payload['version']) is not int or payload['version'] != 1:
        raise ValueError('Invalid continuation version')
    if type(payload['inspections']) is not int or payload['inspections'] < 0:
        raise ValueError('Invalid continuation inspection counter')
    known, known_set, identities, signatures = [seed], {seed}, set(), set()
    for record in checked_records:
        signature = _signature(record)
        if record.id in identities or signature in signatures:
            raise ValueError('Duplicate continuation ground')
        if record.source_review_id not in known_set and record.target_review_id not in known_set:
            raise ValueError('Disconnected continuation ground')
        identities.add(record.id)
        signatures.add(signature)
        for node in (record.source_review_id, record.target_review_id):
            if node not in known_set:
                known_set.add(node)
                known.append(node)
    if payload['seen_nodes'] != known:
        raise ValueError('Invalid continuation discovered nodes')
    queued = set()
    for position in payload['frontier']:
        if not isinstance(position, dict) or set(position) != {'route', 'offset'}:
            raise ValueError('Invalid continuation frontier')
        node, offset = position['route'], position['offset']
        if node not in known_set or node in queued or type(offset) is not int or offset < 0:
            raise ValueError('Invalid continuation frontier position')
        queued.add(node)
    # Do not mutate a caller's last successful checkpoint if this slice fails.
    return json.loads(json.dumps(payload, ensure_ascii=False))


def _checked_page(source, node, offset, limit):
    page = source.incident_page(node, offset, limit)
    if not isinstance(page, LinkPage) or type(page.links) is not tuple or len(page.links) > limit:
        raise ValueError('Invalid source page size/type')
    following = page.next_offset
    if following is not None and (type(following) is not int or
                                   not page.links or following != offset + len(page.links)):
        raise ValueError('Invalid source page continuation')
    for value in page.links:
        if not isinstance(value, MnionConnection):
            raise ValueError('Invalid source page retained record type')
        try:
            record = _link(value)
        except ValueError as exc:
            raise ValueError('Invalid source page retained record') from exc
        if (node not in (record.source_review_id, record.target_review_id) or
            not source.has_item(record.source_review_id) or not source.has_item(record.target_review_id)):
            raise ValueError('Invalid source page endpoints')
    return page


def collect_slice(source: LinkSource, seed: str, *, budget: int = 32,
                  minimum_links: int = DEFAULT_MINIMUM_LINKS, cursor=None) -> dict:
    """Return a local candidate or an honest, bounded technical continuation.

    Work counts all incident entries, including repeats; an empty page costs one.
    Restoring/returning the cursor costs O(local goal), not O(source graph).
    Checksums detect accidental corruption, not untrusted-caller forgery. A cursor
    is caller-owned technical progress, never authority to alter live memory.
    """
    _positive(budget, MAX_SLICE_WORK, 'budget')
    _positive(minimum_links, MAX_LOCAL_LINKS, 'minimum_links')
    _route(seed)
    if not source.has_item(seed):
        raise ValueError('Unknown seed item')
    state = _restore(source, seed, minimum_links, cursor)
    frontier = deque(state['frontier'])
    known = set(state['seen_nodes'])
    records = [_link(x) for x in state['links']]
    identities = {record.id: record for record in records}
    signatures = {_signature(record) for record in records}
    work, calls = 0, 0
    while frontier and len(records) < minimum_links and work < budget:
        position = frontier[0]
        node, offset = position['route'], position['offset']
        limit = min(budget - work, minimum_links - len(records))
        page = _checked_page(source, node, offset, limit)
        calls += 1
        work += max(1, len(page.links))
        for record in page.links:
            previous = identities.get(record.id)
            if previous is not None and previous != record:
                raise ValueError('Source changed a retained identity')
            signature = _signature(record)
            if signature in signatures:
                continue
            identities[record.id] = record
            signatures.add(signature)
            records.append(record)
            state['links'].append(asdict(record))
            for endpoint in (record.source_review_id, record.target_review_id):
                if endpoint not in known:
                    known.add(endpoint)
                    state['seen_nodes'].append(endpoint)
                    frontier.append({'route': endpoint, 'offset': 0})
        if page.next_offset is None:
            frontier.popleft()
        else:
            position['offset'] = page.next_offset
    if source.revision != state['source_revision']:
        raise ValueError('Source revision changed during inspection')
    state['inspections'] += work
    state['frontier'] = list(frontier)
    ready = len(records) >= minimum_links
    pending = bool(frontier)
    return {'status': 'ready' if ready else ('pending' if pending else 'insufficient'),
            'unique_links': len(records), 'links': [asdict(x) for x in records],
            'member_routes': list(state['seen_nodes']), 'work_used': work,
            'source_calls': calls, 'has_uninspected': pending,
            'inspection_complete': not pending, 'cursor': _seal(state)}


def write_checkpoint(destination, result):
    """Publish a new complete artifact, never replace an older checkpoint.

    The POSIX offline CLI uses a same-directory temporary file and an exclusive
    hard link. A reader cannot observe a partly written published artifact.
    """
    destination = Path(destination)
    fd, temporary = tempfile.mkstemp(prefix='.collector-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(result, stream, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, destination)  # Existing files/symlinks fail closed.
        directory = os.open(destination.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.unlink(temporary)


def _read_explicit_json(path):
    maximum = 16 * 1024 * 1024
    with Path(path).open('rb') as stream:
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError('Explicit offline JSON input exceeds 16 MiB')
    return json.loads(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, help='Explicit neutral/export JSON; no default corpus')
    parser.add_argument('--seed', required=True, help='Literal exact item route')
    parser.add_argument('--output', required=True, type=Path, help='New checkpoint path; parent must exist')
    parser.add_argument('--cursor', type=Path, help='Prior complete CLI result; never overwrite it')
    parser.add_argument('--budget', type=int, default=32)
    parser.add_argument('--minimum-links', type=int, default=DEFAULT_MINIMUM_LINKS)
    args = parser.parse_args(argv)
    try:
        export = _read_explicit_json(args.input)
        if (not isinstance(export, dict) or set(export) != {'format', 'item_routes', 'connections'} or
            type(export['format']) is not int or export['format'] != 1 or
            not isinstance(export['item_routes'], list) or not isinstance(export['connections'], list)):
            raise ValueError('Expected format=1, item_routes and retained connections')
        source = IndexedLinkSource(export['item_routes'], export['connections'])
        cursor = None
        if args.cursor:
            previous = _read_explicit_json(args.cursor)
            if not isinstance(previous, dict) or 'cursor' not in previous:
                raise ValueError('Expected a previous collector result containing a cursor')
            cursor = previous['cursor']
        result = collect_slice(source, args.seed, budget=args.budget,
                               minimum_links=args.minimum_links, cursor=cursor)
        write_checkpoint(args.output, result)
    except (ValueError, OSError, TypeError) as exc:
        # Do not echo possibly private input fields into an error log.
        parser.exit(2, f'collector failed ({type(exc).__name__}); no existing checkpoint replaced\n')
    print(json.dumps({key: result[key] for key in ('status', 'unique_links', 'work_used', 'source_calls',
                                                  'has_uninspected', 'inspection_complete')}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
