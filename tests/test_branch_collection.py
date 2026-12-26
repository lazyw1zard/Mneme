"""Neutral retained-link fixtures; never samples from the live memory corpus."""
import copy
import importlib
import json
from types import ModuleType

import pytest


def api() -> ModuleType:
    try:
        return importlib.import_module('mnion.branch_collection')
    except ModuleNotFoundError as exc:
        if exc.name != 'mnion.branch_collection':
            raise
        raise AssertionError('bounded explicit-link collector is not implemented yet') from exc


def route(n):
    return f'review_{n:032x}:mnion:1'


def link(n, a, b, summary=None):
    return {'id': f'connection_{n:032x}', 'source_review_id': route(a),
            'target_review_id': route(b), 'relation_kind': 'continues',
            'relation_summary': summary or f'Retained neutral ground {n}.',
            'created_at': '2026-01-01T00:00:00+00:00', 'created_by': 'agent'}


class CountingSource:
    def __init__(self, routes, records):
        self.inner = api().IndexedLinkSource(routes, records)
        self.requests = []

    @property
    def revision(self):
        return self.inner.revision

    def has_item(self, item_route):
        return self.inner.has_item(item_route)

    def incident_page(self, item_route, offset, limit):
        page = self.inner.incident_page(item_route, offset, limit)
        self.requests.append((item_route, offset, limit, len(page.links)))
        return page

    @property
    def all_links(self):
        raise AssertionError('collector must not enumerate the whole source')


def chain(size):
    records = [link(i, i, i + 1) for i in range(1, size + 1)]
    return CountingSource([route(i) for i in range(1, size + 2)], records), records


def test_chain_reaches_local_minimum_without_fabricated_shortcuts():
    source, records = chain(20)
    result = api().collect_slice(source, route(1), budget=128)
    assert result['status'] == 'ready'
    assert result['unique_links'] == 10
    originals = {x['id']: x for x in records}
    assert all(x == originals[x['id']] for x in result['links'])
    assert result['has_uninspected'] is True
    assert result['inspection_complete'] is False
    assert 'branch_id' not in result


def test_completed_small_inspection_is_insufficient_not_pending():
    source, records = chain(3)
    result = api().collect_slice(source, route(1), budget=128)
    assert result['status'] == 'insufficient'
    assert result['unique_links'] == 3
    assert result['inspection_complete'] is True
    assert result['has_uninspected'] is False
    assert source.has_item(route(2))  # No branch is required to retain the item.


def test_budget_exhaustion_retains_serializable_progress_without_new_edge():
    source, _ = chain(20)
    state = None
    observations = []
    result = None
    for _ in range(40):
        result = api().collect_slice(source, route(1), budget=2, cursor=state)
        assert 0 < result['work_used'] <= 2
        assert result['source_calls'] <= 2
        observations.append(result['unique_links'])
        state = json.loads(json.dumps(result['cursor']))
        if result['status'] == 'ready':
            break
        assert result['status'] == 'pending'
        assert result['has_uninspected'] is True
    assert result is not None and result['status'] == 'ready'
    # The second incidence is the same edge from its other endpoint; it still
    # spends work, but must not be counted as a second distinct explicit ground.
    assert observations[0] == 1
    assert observations[-1] == 10
    positions = [(n, offset) for n, offset, _, _ in source.requests]
    assert len(positions) == len(set(positions))  # Not the same prefix each time.


def test_high_degree_source_only_returns_budgeted_incident_entries():
    records = [link(i, 1, i + 1) for i in range(1, 10001)]
    source = CountingSource([route(i) for i in range(1, 10002)], records)
    result = api().collect_slice(source, route(1), budget=3)
    assert result['status'] == 'pending'
    assert result['unique_links'] == 3
    assert result['work_used'] == 3
    assert sum(n for _, _, _, n in source.requests) == 3
    assert all(limit <= 3 for _, _, limit, _ in source.requests)


def test_duplicate_logical_link_receipts_do_not_inflate_minimum():
    first = link(1, 1, 2, 'The same explicit ground.')
    second = dict(first, id=f'connection_{2:032x}', created_at='2026-01-02T00:00:00+00:00')
    source = CountingSource([route(1), route(2)], [first, second, first])
    result = api().collect_slice(source, route(1), budget=128, minimum_links=2)
    assert result['status'] == 'insufficient'
    assert result['unique_links'] == 1
    assert result['links'] == [first]


def test_configured_minimum_and_completed_goal_retry_are_stable():
    source, _ = chain(20)
    result = api().collect_slice(source, route(1), budget=128, minimum_links=3)
    assert result['status'] == 'ready' and result['unique_links'] == 3
    calls = len(source.requests)
    again = api().collect_slice(source, route(1), budget=1, minimum_links=3,
                                cursor=result['cursor'])
    assert again['cursor'] == result['cursor']
    assert again['links'] == result['links']
    assert again['work_used'] == 0
    assert len(source.requests) == calls


def test_same_input_replay_and_input_reordering_do_not_change_candidate():
    records = [link(i, i, i + 1) for i in range(1, 14)]
    routes = [route(i) for i in range(1, 15)]
    before = copy.deepcopy(records)
    left = CountingSource(routes, records)
    right = CountingSource(list(reversed(routes)), list(reversed(records)))
    a = api().collect_slice(left, route(1), budget=3)
    b = api().collect_slice(right, route(1), budget=3)
    assert a == b
    old = copy.deepcopy(a['cursor'])
    one = api().collect_slice(left, route(1), budget=4, cursor=old)
    two = api().collect_slice(left, route(1), budget=4, cursor=old)
    assert one == two
    assert old == a['cursor']
    assert records == before


def test_resume_rejects_a_different_snapshot_without_changing_checkpoint():
    source, records = chain(12)
    partial = api().collect_slice(source, route(1), budget=1)
    saved = copy.deepcopy(partial['cursor'])
    changed = CountingSource([route(i) for i in range(1, 14)],
                             records + [link(20, 2, 13)])
    with pytest.raises(ValueError, match='revision'):
        api().collect_slice(changed, route(1), budget=4, cursor=saved)
    assert saved == partial['cursor']


def test_fork_retains_original_direction_and_does_not_invent_cross_edges():
    records = [link(1, 2, 1), link(2, 2, 3), link(3, 2, 4)]
    source = CountingSource([route(i) for i in range(1, 5)], records)
    result = api().collect_slice(source, route(1), budget=128, minimum_links=3)
    assert result['status'] == 'ready'
    assert {x['id'] for x in result['links']} == {x['id'] for x in records}
    assert {tuple((x['source_review_id'], x['target_review_id'])) for x in result['links']} == {
        (route(2), route(1)), (route(2), route(3)), (route(2), route(4))}


def test_isolated_known_item_completes_after_one_empty_page():
    source = CountingSource([route(1)], [])
    result = api().collect_slice(source, route(1), budget=1)
    assert result['status'] == 'insufficient'
    assert result['work_used'] == 1 and result['source_calls'] == 1
    assert result['member_routes'] == [route(1)]


def test_corrupt_continuation_is_rejected_without_repair():
    source, _ = chain(12)
    first = api().collect_slice(source, route(1), budget=1)
    corrupt = copy.deepcopy(first['cursor'])
    corrupt['frontier'][0]['offset'] += 1
    with pytest.raises(ValueError, match='checksum'):
        api().collect_slice(source, route(1), budget=2, cursor=corrupt)


@pytest.mark.parametrize('which', ['seed', 'minimum'])
def test_continuation_cannot_be_rebound_to_a_different_request(which):
    source, _ = chain(12)
    first = api().collect_slice(source, route(1), budget=1)
    seed = route(2) if which == 'seed' else route(1)
    minimum = 5 if which == 'minimum' else 10
    with pytest.raises(ValueError, match='request'):
        api().collect_slice(source, seed, budget=3, minimum_links=minimum,
                            cursor=first['cursor'])


@pytest.mark.parametrize('kwargs', [{'budget': 0}, {'budget': -1}, {'budget': True},
                                  {'budget': 4097}, {'minimum_links': 0},
                                  {'minimum_links': True}, {'minimum_links': 257}])
def test_execution_limits_are_validated_without_silent_clamping(kwargs):
    source, _ = chain(12)
    args = {'budget': 3, **kwargs}
    with pytest.raises(ValueError):
        api().collect_slice(source, route(1), **args)


@pytest.mark.parametrize('bad', ['review_abc', ' '+route(1), route(1)+' ',
                                route(1).upper(), 'tag_not_a_mnion'])
def test_invalid_or_nonliteral_item_routes_are_not_normalized(bad):
    source, _ = chain(12)
    with pytest.raises(ValueError):
        api().collect_slice(source, bad, budget=3)


def test_unknown_seed_is_not_treated_as_an_empty_known_item():
    source, _ = chain(12)
    with pytest.raises(ValueError, match='seed'):
        api().collect_slice(source, route(99), budget=1)


def test_source_rejects_conflicting_identity_and_dangling_endpoints():
    cls = api().IndexedLinkSource
    one = link(1, 1, 2)
    with pytest.raises(ValueError):
        cls([route(1), route(2)], [one, dict(one, relation_summary='Changed same ID.')])
    with pytest.raises(ValueError):
        cls([route(1)], [one])


def test_read_failure_leaves_the_last_completed_checkpoint_unchanged():
    source, _ = chain(12)
    partial = api().collect_slice(source, route(1), budget=1)
    old = copy.deepcopy(partial['cursor'])
    class Broken(CountingSource):
        def incident_page(self, item_route, offset, limit):
            raise OSError('deliberate neutral source failure')
    broken = Broken([route(i) for i in range(1, 14)], [link(i, i, i+1) for i in range(1, 13)])
    with pytest.raises(OSError):
        api().collect_slice(broken, route(1), budget=3, cursor=old)
    assert old == partial['cursor']


@pytest.mark.parametrize('fault', ['oversize', 'nonprogress', 'unrelated', 'empty_continuation'])
def test_bad_pages_do_not_forge_inspection_progress(fault):
    module = api()
    source, _ = chain(12)
    class Bad:
        revision = source.revision
        has_item = source.has_item
        def incident_page(self, item_route, offset, limit):
            if fault == 'oversize':
                return module.LinkPage(tuple(module.MnionConnection(**link(i, 1, i+1)) for i in range(1, 4)), None)
            if fault == 'nonprogress':
                return module.LinkPage((module.MnionConnection(**link(1, 1, 2)),), offset)
            if fault == 'unrelated':
                return module.LinkPage((module.MnionConnection(**link(1, 2, 3)),), None)
            return module.LinkPage((), offset+1)
    with pytest.raises(ValueError, match='page'):
        module.collect_slice(Bad(), route(1), budget=1)


def test_offline_index_takes_a_snapshot_not_references_to_mutable_input():
    records = [link(1, 1, 2)]
    source = CountingSource([route(1), route(2)], records)
    revision = source.revision
    records[0]['relation_summary'] = 'Mutated after indexing.'
    result = api().collect_slice(source, route(1), budget=3, minimum_links=1)
    assert result['links'][0]['relation_summary'] == 'Retained neutral ground 1.'
    assert source.revision == revision
