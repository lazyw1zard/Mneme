"""Bounds/late-arrival regressions on neutral in-process data."""
from dataclasses import FrozenInstanceError
import math

import pytest

from mnion.branch_collection import _digest
from test_branch_work import api, chain, drain, edge, route, Sink


@pytest.mark.parametrize('bad', [True, 0, -1, 257, '10'])
def test_invalid_local_goal_rejected(bad):
    with pytest.raises(ValueError):
        api().CoalescingCollector(minimum_links=bad)


@pytest.mark.parametrize('bad', [True, 0, 4097, '3'])
def test_bad_step_budget_does_not_consume_queue(bad):
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    with pytest.raises(ValueError):
        work.step(sink, budget=bad)
    assert work.status()['pending_links'] == 1
    assert work.step(sink)['status'] == 'delivered'


def test_unknown_scope_rejects_delta_before_index_change():
    work = api().CoalescingCollector()
    r, e = chain(count=1)
    before = work.index.snapshot().revision
    with pytest.raises(ValueError):
        work.accept([route(999)], item_routes=r, connections=e)
    assert work.index.snapshot().revision == before


def test_scope_capacity_backpressure_preserves_source():
    work = api().CoalescingCollector(max_scopes=1)
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    before = work.index.snapshot().revision
    r, e = chain(start=10, count=1)
    with pytest.raises(ValueError):
        work.accept([route(10)], item_routes=r, connections=e)
    assert work.index.snapshot().revision == before
    assert not work.index.snapshot().has_item(route(10))


def test_explicit_multiple_targets_each_receive_same_change():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1), route(2)], item_routes=r, connections=e)
    drain(work, sink)
    assert len(sink.packets) == 2
    assert {p['scope'] for p in sink.packets.values()} == {route(1), route(2)}
    assert all(p['covered_changes'] == [e[0].id] for p in sink.packets.values())


def test_only_actually_returned_changes_are_removed():
    work, sink = api().CoalescingCollector(minimum_links=2), Sink()
    r, e = chain(count=8)
    work.accept([route(1)], item_routes=r, connections=e)
    first = work.step(sink)
    assert first['covered_changes'] == 2
    assert work.status()['pending_links'] == len(e)-2
    drain(work, sink)
    covered = [x for p in sink.packets.values() for x in p['covered_changes']]
    assert sorted(covered) == sorted(x.id for x in e)
    assert len(covered) == len(set(covered))


def test_cancellation_keeps_exact_pending_output_retryable():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    def interrupted(key, packet):
        sink(key, packet)
        raise KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        work.step(interrupted)
    assert not work.status()['active']
    assert work.status()['pending_links'] == 1
    assert work.step(sink)['status'] == 'delivered'
    assert len(sink.packets) == 1


def test_failed_scope_does_not_starve_other_scope():
    work, sink = api().CoalescingCollector(), Sink()
    for i in (1, 30):
        r, e = chain(start=i, count=1)
        work.accept([route(i)], item_routes=r, connections=e)
    def fail(key, packet):
        raise OSError('fixture delivery failure')
    assert work.step(fail)['scope'] == route(1)
    assert work.step(sink)['scope'] == route(30)
    assert work.step(sink)['scope'] == route(1)


def test_input_overflow_or_generator_is_not_consumed():
    index = api().IncrementalLinkIndex()
    def forbidden_generator():
        raise AssertionError('Unbounded input must not be iterated')
        yield route(1)
    with pytest.raises(ValueError):
        index.apply_batch(forbidden_generator(), [])
    with pytest.raises(ValueError):
        index.apply_batch([route(1)] * 8193, [])
    assert index.stats()['items'] == 0


def test_retained_input_and_snapshot_are_immutable():
    index = api().IncrementalLinkIndex()
    r, e = chain(count=1)
    index.apply_batch(r, e)
    snapshot = index.snapshot()
    with pytest.raises((FrozenInstanceError, AttributeError)):
        snapshot.cutoff = 0
    assert snapshot.connection(e[0].id) == e[0]


def test_high_degree_page_uses_logarithmic_version_boundary():
    mod = api()
    index = mod.IncrementalLinkIndex()
    for start in range(2, 10002, 1000):
        nodes = [route(1)] + [route(i) for i in range(start, start+1000)]
        links = [edge(i, 1, i) for i in range(start, start+1000)]
        index.apply_batch(nodes, links)
    old = index.snapshot()
    index.apply_batch([route(10002)], [edge(10002, 1, 10002)])
    original = index._adj_versions[route(1)]
    class Probe:
        def __init__(self):
            self.accesses = 0
        def __len__(self):
            return len(original)
        def __getitem__(self, i):
            self.accesses += 1
            return original[i]
    probe = Probe()
    index._adj_versions[route(1)] = probe
    page = old.incident_page(route(1), 9997, 3)
    assert len(page.links) == 3
    assert page.next_offset is None
    assert probe.accesses <= math.ceil(math.log2(len(original))) + 1


def test_changed_output_root_is_rejected(tmp_path):
    mod = api()
    root = tmp_path / 'root'
    root.mkdir()
    sink = mod.DirectoryCandidateSink(root)
    root.rename(tmp_path / 'preserved')
    root.mkdir()
    value = {'neutral': True}
    with pytest.raises(ValueError):
        sink(_digest(value), value)
    assert list(root.iterdir()) == []


def test_ambiguous_prior_json_is_not_accepted(tmp_path):
    mod = api()
    value = {'neutral': True}
    path = tmp_path / ('candidate_' + _digest(value) + '.json')
    path.write_text('{"neutral":false,"neutral":true}')
    before = path.read_bytes()
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(tmp_path)(_digest(value), value)
    assert path.read_bytes() == before
